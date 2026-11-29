import base64
import collections
import hashlib
import hmac
import logging
import os
import threading
import time
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, request, send_from_directory

import bookmarklet
import config
import finder
import mailwatch
import notify
import reminders
import store
import userscript

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("main")

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024

# Only the HA ingress proxy may connect (your address data is in the bookmarklet).
ALLOWED = {"172.30.32.2", "127.0.0.1"}
# test switches only work outside Home Assistant (no Supervisor token)
TESTING = not os.environ.get("SUPERVISOR_TOKEN")
STATUSES = {"new", "entered", "ignored", "won", "expired", "filtered"}
RESULTS = {"open", "win reported", "not won", "no message"}
JOBS = ("search", "recheck", "mail")
STATE = {k: {"last": None, "error": None, "result": None} for k in JOBS}
LOCKS = {k: threading.Lock() for k in JOBS}


@app.before_request
def guard():
    if not (TESTING and os.environ.get("ALLOW_ALL") == "1") and request.remote_addr not in ALLOWED:
        abort(403)
    # changes must come from our own page: a custom header can't be set by another website (CSRF)
    if request.method not in ("GET", "HEAD") and request.headers.get("X-Contest-Assistant") != "1":
        abort(403)


CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"          # giveaway sites never see your HA address
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def body():
    return request.get_json(silent=True) or {}


# --- background jobs ---------------------------------------------------------

def do(job):
    lock = LOCKS[job]
    if not lock.acquire(blocking=False):
        return
    try:
        cfg = config.load()
        if job == "search":
            result = finder.run(cfg)
            reminders.new_found(cfg, result.get("new", 0))
        elif job == "recheck":
            result = finder.recheck(limit=200, max_age_h=0)
        else:
            result = mailwatch.run(cfg)
        STATE[job].update(last=time.time(), error=None, result=result)
    except Exception as e:  # noqa: BLE001
        log.exception("%s failed", job)
        STATE[job].update(last=time.time(), error=str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}")
    finally:
        lock.release()
        store.expire()
        notify.update_sensors()


def scheduler():
    nxt = {"search": 0.0, "mail": 0.0, "prune": 0.0}
    while True:
        try:
            cfg = config.load()
            now = time.time()
            if now >= nxt["search"]:
                nxt["search"] = now + 3600 * float(cfg.get("search_interval_hours", 6))
                do("search")  # also re-checks running giveaways
            if now >= nxt["mail"]:
                nxt["mail"] = now + 60 * float(cfg.get("mail_interval_minutes", 10))
                do("mail")
            if now >= nxt["prune"]:
                nxt["prune"] = now + 86400
                store.prune(cfg.get("mail_days", 14))
            store.expire()
            reminders.tick(cfg)
        except Exception:  # noqa: BLE001
            log.exception("scheduler")
        time.sleep(30)


# --- pages and giveaways -----------------------------------------------------

def sign(msg):
    """Signature for the auto-fill marker. Only the add-on and your installed script know the key,
    so a website can't create a marker that makes the script fill in your details. The key is separate
    from the report key, which travels over your home network."""
    mac = hmac.new(store.sign_key().encode(), msg.encode(), hashlib.sha256).digest()[:12]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def with_open(rows):
    """Adds the signed auto-fill marker to giveaways that passed the legit check and use HTTPS."""
    min_score = int(config.options().get("min_score", 60))
    for g in rows if isinstance(rows, list) else [rows]:
        url = g.get("url_final") or g.get("url") or ""
        if g.get("status") in ("new", "entered") and (g.get("score") or 0) >= min_score and url.startswith("https://"):
            host = (urlparse(url).hostname or "").lower().rstrip(".")
            host = host[4:] if host.startswith("www.") else host
            if host:
                g["open_host"], g["open_sig"] = host, sign(f"{g['id']}~{host}")
    return rows


@app.get("/")
def index():
    return send_from_directory(os.path.join(HERE, "static"), "index.html")


@app.get("/app.js")
def app_js():
    return send_from_directory(os.path.join(HERE, "static"), "app.js")


@app.get("/fonts/<path:name>")
def fonts(name):
    return send_from_directory(os.path.join(HERE, "static", "fonts"), name, max_age=31536000)


@app.get("/api/giveaways")
def list_giveaways():
    status = request.args.get("status", "new")
    statuses = ("filtered", "ignored") if status == "filtered" else (status,)
    order = "entered_at DESC" if status in ("entered", "won") else \
        "CASE WHEN ends IS NULL THEN 1 ELSE 0 END, ends ASC, score DESC"
    marks = ",".join("?" * len(statuses))
    rows = store.q(f"SELECT * FROM giveaways WHERE status IN ({marks}) ORDER BY {order} LIMIT 300", statuses)
    return jsonify(with_open(rows))


@app.get("/api/giveaways/<int:gid>")
def get_giveaway(gid):
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    return (jsonify(with_open(g)), 200) if g else (jsonify({"error": "not found"}), 404)


@app.get("/api/daily")
def list_daily():
    return jsonify(with_open(store.daily_due()))


@app.post("/api/giveaways")
def add_giveaway():
    url = body().get("url", "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "Enter a full link starting with https://"}), 400
    gid, _ = finder.add(url, cfg=config.load(), manual=True)
    notify.update_sensors()
    return jsonify(store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True) if gid else
                   {"error": "This giveaway is already on your list"})


@app.post("/api/giveaways/<int:gid>/status")
def set_status(gid):
    status = body().get("status")
    if status not in STATUSES:
        abort(400)
    now = time.time()
    if status == "entered":
        store.x("UPDATE giveaways SET status=?, entered_at=COALESCE(entered_at, ?), "
                "last_entry_at=COALESCE(last_entry_at, ?), entries=MAX(entries, 1) WHERE id=?",
                (status, now, now, gid))
    elif status == "new":
        store.x("UPDATE giveaways SET status=?, entered_at=NULL, last_entry_at=NULL, entries=0, result='open' "
                "WHERE id=?", (status, gid))
    else:
        store.x("UPDATE giveaways SET status=? WHERE id=?", (status, gid))
    notify.update_sensors()
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/entered-today")
def entered_today(gid):
    store.x("UPDATE giveaways SET last_entry_at=?, entries=entries+1 WHERE id=?", (time.time(), gid))
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/daily")
def set_daily(gid):
    store.x("UPDATE giveaways SET daily=? WHERE id=?", (1 if body().get("daily") else 0, gid))
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/result")
def set_result(gid):
    res = body().get("result")
    if res not in RESULTS:
        abort(400)
    store.x("UPDATE giveaways SET result=?, result_at=? WHERE id=?", (res, time.time(), gid))
    return jsonify({"ok": True})


@app.get("/api/mails")
def list_mails():
    rows = store.q(
        "SELECT m.*, g.title AS giveaway_title FROM mails m LEFT JOIN giveaways g ON g.id=m.giveaway_id "
        "WHERE m.kind != 'other' ORDER BY m.seen_at DESC LIMIT 200")
    return jsonify(rows)


# --- entry reports from the userscript (separate port, LAN only) ----------------

REPORT_PORT = int(os.environ.get("REPORT_PORT", 8098))
report_app = Flask("report", static_folder=None)
report_app.config["MAX_CONTENT_LENGTH"] = 64 * 1024


@report_app.after_request
def report_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp
_hits = collections.defaultdict(collections.deque)


def _rate_limited(ip, limit=30, window=60):
    now = time.time()
    if len(_hits) > 1000:
        _hits.clear()
    dq = _hits[ip]
    while dq and dq[0] < now - window:
        dq.popleft()
    dq.append(now)
    return len(dq) > limit


def _base(host):
    parts = (host or "").lower().strip(".").split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else (host or "")


def apply_report(r):
    """Returns the id of the giveaway that was marked, or None."""
    url = str(r.get("url") or "")[:500]
    dom = _base(urlparse(url).hostname) if url.startswith(("http://", "https://")) else ""
    at = r.get("at")
    at = float(at) / 1000 if isinstance(at, (int, float)) and at > 0 else None
    gid = r.get("id")
    if isinstance(gid, int) and not isinstance(gid, bool) and gid > 0:
        g = store.q("SELECT id, domain FROM giveaways WHERE id=?", (gid,), one=True)
        # the page must belong to that giveaway – a stale or wrong id never marks something else
        if g and (not dom or _base(g["domain"]) == dom):
            store.mark_entered(g["id"], at)
            return g["id"]
    if dom:
        g = store.q("SELECT id, domain FROM giveaways WHERE status IN ('new','entered','filtered','ignored') "
                    "ORDER BY CASE status WHEN 'new' THEN 0 WHEN 'entered' THEN 1 ELSE 2 END, found_at DESC")
        for row in g:
            if _base(row["domain"]) == dom:
                store.mark_entered(row["id"], at)
                return row["id"]
    return None


@report_app.post("/report")
def receive_report():
    ip = request.remote_addr or "?"
    if _rate_limited(ip):
        return jsonify({"ok": False}), 429
    if (request.content_length or 0) > 64 * 1024:
        return jsonify({"ok": False}), 413
    data = request.get_json(silent=True) or {}
    token = str(data.get("token") or "")
    if not hmac.compare_digest(token.encode(), store.report_token().encode()):
        return jsonify({"ok": False}), 403
    reports = data.get("reports") if isinstance(data.get("reports"), list) else []
    marked = [gid for gid in (apply_report(r) for r in reports[:50] if isinstance(r, dict)) if gid]
    store.set_setting("last_report_at", time.time())
    notify.update_sensors()
    return jsonify({"ok": True, "marked": len(marked)})


@report_app.get("/ping")
def ping():
    return jsonify({"ok": True})


@report_app.errorhandler(404)
@report_app.errorhandler(405)
def report_not_found(_e):
    return jsonify({"ok": False}), 404


# --- setup -------------------------------------------------------------------

@app.get("/api/status")
def status():
    cfg = config.load()
    labels = {"first_name": "first name", "last_name": "last name", "email": "email"}
    missing = [labels[k] for k in labels if not cfg.get(k)]
    return jsonify({"state": STATE, "counts": store.counts(), "feeds": len(cfg.get("feeds") or []),
                    "imap": bool(cfg.get("imap_user") and cfg.get("imap_password")),
                    "profile_missing": missing, "min_score": int(cfg.get("min_score", 60)),
                    "report_port": REPORT_PORT, "last_report_at": store.get_setting("last_report_at")})


@app.get("/api/profile")
def profile():
    cfg = config.options()
    labels = [("salutation", "Salutation"), ("first_name", "First name"), ("last_name", "Last name"),
              ("email", "Email"), ("street", "Street"), ("house_number", "No."), ("postal_code", "Postal code"),
              ("city", "City"), ("country", "Country"), ("phone", "Phone"), ("birth_date", "Birth date")]
    out = []
    for key, label in labels:
        val = (cfg.get(key) or "").strip()
        if key == "birth_date" and val:
            y, m, d = val.split("-")
            val = f"{d}.{m}.{y}"
        if val:
            out.append({"key": key, "label": label, "value": val})
    return jsonify(out)


def _list_setting(key):
    opts = config.options().get(key) or []
    return {"from_config": opts, "from_ui": store.get_setting(key, [])}


@app.get("/api/feeds")
def get_feeds():
    return jsonify(_list_setting("feeds"))


@app.post("/api/feeds")
def add_feed():
    url = finder.unwrap(body().get("url", "").strip())
    if not url.startswith(("http://", "https://")):
        return jsonify({"ok": False, "message": "Enter a full feed link starting with https://"}), 400
    feeds = store.get_setting("feeds", [])
    if url in feeds or url in (config.options().get("feeds") or []):
        return jsonify({"ok": False, "message": "This feed is already on your list"}), 400
    ok, msg = finder.check_feed(url)
    if not ok:
        return jsonify({"ok": False, "message": msg}), 400
    store.set_setting("feeds", feeds + [url])
    return jsonify({"ok": True, "message": msg})


@app.delete("/api/feeds")
def remove_feed():
    url = body().get("url", "")
    store.set_setting("feeds", [f for f in store.get_setting("feeds", []) if f != url])
    return jsonify({"ok": True})


@app.get("/api/blocked-words")
def get_blocked():
    return jsonify(_list_setting("blocked_words"))


@app.post("/api/blocked-words")
def set_blocked():
    words = [w.strip() for w in body().get("words", []) if w and w.strip()]
    store.set_setting("blocked_words", words[:200])
    return jsonify({"ok": True})


@app.get("/api/imap/test")
def imap_test():
    return jsonify(mailwatch.test_connection(config.load()))


@app.get("/api/bookmarklet")
def get_bookmarklet():
    return jsonify({"code": bookmarklet.build(config.options())})


@app.get("/api/userscript.user.js")
def get_userscript():
    host = request.args.get("host", "").strip()
    try:
        port = int(request.args.get("port", REPORT_PORT))
    except ValueError:
        port = 0
    if not userscript.valid_host(host) or not 0 < port < 65536:
        return jsonify({"error": "Enter your Home Assistant address, e.g. 192.168.1.20 or homeassistant.local"}), 400
    code = userscript.build(config.options(), f"http://{host}:{port}/report", store.report_token(), host.strip("[]"),
                            sign_key=store.sign_key())
    # text/plain + nosniff: another website can't load this as a <script> to get at your details or keys
    return code, 200, {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"}


@app.post("/api/userscript/reset-key")
def reset_key():
    store.report_token(reset=True)
    store.sign_key(reset=True)
    return jsonify({"ok": True})


@app.post("/api/run/<job>")
def run_now(job):
    if job not in LOCKS:
        abort(404)
    threading.Thread(target=do, args=(job,), daemon=True).start()
    return jsonify({"started": job})


if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    from waitress import serve

    threading.Thread(target=lambda: serve(report_app, host="0.0.0.0", port=REPORT_PORT, threads=2),
                     daemon=True).start()
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), threads=8)
