import base64
import collections
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, request, send_from_directory

import bookmarklet
import campaigns
import config
import entry_rules
import finder
import mailwatch
import net
import notify
import prizes
import reminders
import store
import userscript
from domains import base_domain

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
            result = finder.recheck(limit=200, max_age_h=0, cfg=cfg)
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
            # each job in its own thread: a slow site can't hold up the inbox check or the reminders
            if now >= nxt["search"]:
                nxt["search"] = now + 3600 * float(cfg.get("search_interval_hours", 6))
                threading.Thread(target=do, args=("search",), daemon=True).start()   # also re-checks end dates
            if now >= nxt["mail"]:
                nxt["mail"] = now + 60 * float(cfg.get("mail_interval_minutes", 10))
                threading.Thread(target=do, args=("mail",), daemon=True).start()
            if now >= nxt["prune"]:
                nxt["prune"] = now + 86400
                store.prune(cfg.get("mail_days", 14))
            store.expire()
            reminders.tick(cfg)
        except Exception:  # noqa: BLE001
            log.exception("scheduler")
        time.sleep(30)


# --- pages and giveaways -----------------------------------------------------

def b64url(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def sign(msg):
    """Signature for the auto-fill marker. Only the add-on and your installed script know the key,
    so a website can't create a marker that makes the script fill in your details."""
    return b64url(hmac.new(store.sign_key().encode(), msg.encode(), hashlib.sha256).digest()[:12])


MARKER_TTL = 2 * 3600


def with_open(rows):
    """Adds the signed auto-fill marker to giveaways that passed the legit check and use HTTPS."""
    min_score = int(config.options().get("min_score", 60))
    for g in rows if isinstance(rows, list) else [rows]:
        url = g.get("url_final") or g.get("url") or ""
        host = (urlparse(url).hostname or "").lower().rstrip(".")
        if (g.get("status") in ("new", "entered") and (g.get("score") or 0) >= min_score and
                host and url.startswith("https://") and base_domain(host) not in finder.SOCIAL and
                not entry_rules.risky_domain(host) and
                not set(g.get("flags") or []) & (finder.HARD_FLAGS | {entry_rules.NOT_CONFIRMED, entry_rules.NO_AUTOFILL})):
            host = host.removeprefix("www.")
            exp = int(time.time()) + MARKER_TTL
            g["open_host"], g["open_exp"], g["open_sig"] = host, exp, sign(f"{g['id']}~{host}~{exp}")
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


def _new_giveaways(likes, dislikes, sort="recommended"):
    options = store.q("SELECT id,title,category,prize_kind,advertised_value,entry_effort,ends,prizes,score,good,"
                      "daily,advent,found_at,flags FROM giveaways WHERE status='new' AND duplicate_of IS NULL")
    learned = store.learned_preferences()
    for g in options:
        g["interest"] = prizes.preference(g["category"], g["prize_kind"], likes, dislikes) > 0
        g["recommend"], g["reasons"] = prizes.recommendation(g, likes, dislikes, learned)
    options.sort(key=prizes.sort_key(sort))
    selected = options[:300]
    if not selected:
        return []
    ids = [g["id"] for g in selected]
    marks = ",".join("?" * len(ids))
    rows = {g["id"]: g for g in store.q(
        f"SELECT * FROM giveaways WHERE id IN ({marks}) AND status='new' AND duplicate_of IS NULL", tuple(ids))}
    return [dict(rows[g["id"]], interest=g["interest"], recommend=g["recommend"], reasons=g["reasons"])
            for g in selected if g["id"] in rows]


@app.get("/api/giveaways")
def list_giveaways():
    status = request.args.get("status", "new")
    likes = set(store.get_setting("interests", []) or []) & finder.INTERESTS.keys()
    dislikes = set(store.get_setting("dislikes", []) or []) & finder.INTERESTS.keys()
    if status == "new":
        sort = request.args.get("sort", "recommended")
        return jsonify(with_open(_new_giveaways(likes, dislikes, sort if sort in prizes.SORTS else "recommended")))
    statuses = ("filtered", "ignored") if status == "filtered" else (status,)
    order = ("entered_at DESC" if status in ("entered", "won")
             else "CASE WHEN ends IS NULL THEN 1 ELSE 0 END, ends ASC, COALESCE(prizes,1) DESC, score DESC")
    marks = ",".join("?" * len(statuses))
    rows = store.q(f"SELECT * FROM giveaways WHERE status IN ({marks}) AND duplicate_of IS NULL ORDER BY {order} LIMIT 300",
                   statuses)
    for g in rows:
        g["interest"] = prizes.preference(g["category"], g["prize_kind"], likes, dislikes) > 0
    return jsonify(with_open(rows))


@app.get("/api/giveaways/<int:gid>")
def get_giveaway(gid):
    g = store.q("SELECT * FROM giveaways WHERE id=?", (store.giveaway_id(gid),), one=True)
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
    data = body()
    status = data.get("status")
    reason = data.get("reason")
    if not isinstance(status, str) or status not in STATUSES:
        abort(400)
    if reason is not None and (status != "ignored" or not isinstance(reason, str) or reason not in prizes.FEEDBACK):
        abort(400)
    gid = store.giveaway_id(gid)
    now = time.time()
    if status == "entered":
        store.x("UPDATE giveaways SET status=?, entered_at=COALESCE(entered_at, ?), "
                "last_entry_at=COALESCE(last_entry_at, ?), entries=MAX(entries, 1) WHERE id=?",
                (status, now, now, gid))
    elif status == "new":
        store.x("UPDATE giveaways SET status=?, entered_at=NULL, last_entry_at=NULL, entries=0, result='open', ignore_reason=NULL "
                "WHERE id=?", (status, gid))
    elif status == "ignored":
        store.x("UPDATE giveaways SET status=?, ignore_reason=? WHERE id=?", (status, reason, gid))
    else:
        store.x("UPDATE giveaways SET status=? WHERE id=?", (status, gid))
    notify.update_sensors()
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/entered-today")
def entered_today(gid):
    # one entry per day: tapping twice (or the script and you both reporting) still counts once
    store.mark_entered(gid)
    notify.update_sensors()
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/daily")
def set_daily(gid):
    daily = 1 if body().get("daily") else 0
    store.x("UPDATE giveaways SET daily=?, daily_manual=? WHERE id=?", (daily, daily, gid))
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/result")
def set_result(gid):
    res = body().get("result")
    if res not in RESULTS:
        abort(400)
    store.x("UPDATE giveaways SET result=?, result_at=? WHERE id=?", (res, time.time(), gid))
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/prize")
def set_prize(gid):
    b = body()
    prize = str(b.get("prize") or "").strip()[:200] or None
    raw = str(b.get("value") or "").strip().replace("€", "").replace(" ", "")
    if "," in raw:                      # German format: 1.499,90
        raw = raw.replace(".", "").replace(",", ".")
    try:
        value = round(float(raw), 2) if raw else None
        if value is not None and value != value:   # NaN
            raise ValueError
    except ValueError:
        return jsonify({"error": "Enter the value as a number, e.g. 499 or 49,90"}), 400
    if value is not None and not 0 <= value <= 10_000_000:
        return jsonify({"error": "That value looks wrong"}), 400
    received = time.time() if b.get("received") else None
    store.x("UPDATE giveaways SET prize=?, prize_value=?, received_at=CASE WHEN ? IS NULL THEN NULL "
            "ELSE COALESCE(received_at, ?) END WHERE id=? AND status='won'", (prize, value, received, received, gid))
    return jsonify({"ok": True})


# --- data deletion at the organizer (DSGVO Art. 17 / 21) ---------------------------

def deletion_text(g, cfg, email):
    name = " ".join(x for x in ((cfg.get("first_name") or "").strip(), (cfg.get("last_name") or "").strip()) if x)
    me = (cfg.get("email") or "").strip()
    subject = f"Löschung meiner Daten – Gewinnspiel „{g['title'][:80]}“"
    body = (
        "Sehr geehrte Damen und Herren,\n\n"
        f"ich habe an Ihrem Gewinnspiel „{g['title'][:120]}“ teilgenommen ({g.get('url_final') or g['url']}).\n\n"
        "Hiermit widerrufe ich meine Einwilligung in die Nutzung meiner Daten zu Werbezwecken "
        "(Art. 7 Abs. 3 DSGVO) und widerspreche der Verarbeitung zu Werbezwecken (Art. 21 Abs. 2 DSGVO).\n\n"
        "Bitte löschen Sie alle zu meiner Person gespeicherten Daten (Art. 17 DSGVO), soweit keine gesetzlichen "
        "Aufbewahrungspflichten entgegenstehen, und bestätigen Sie mir die Löschung.\n\n"
        "Zur Zuordnung:\n"
        f"Name: {name}\n"
        f"E-Mail: {me}\n\n"
        "Mit freundlichen Grüßen\n"
        f"{name}\n"
    )
    return {"to": email, "subject": subject, "body": body}


@app.get("/api/giveaways/<int:gid>/privacy")
def privacy_contact(gid):
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    if not g:
        return jsonify({"error": "not found"}), 404
    email = g.get("privacy_email")
    if not email:
        try:
            email, _pages = finder.find_privacy_contact(g.get("url_final") or g["url"])
        except Exception as e:  # noqa: BLE001
            log.info("privacy contact lookup failed: %s", e)
            email = None
        if email:
            store.x("UPDATE giveaways SET privacy_email=? WHERE id=?", (email, gid))
    return jsonify(deletion_text(g, config.options(), email))


@app.post("/api/giveaways/<int:gid>/deletion-requested")
def deletion_requested(gid):
    done = bool(body().get("done", True))
    store.x("UPDATE giveaways SET deletion_requested_at=? WHERE id=?", (time.time() if done else None, gid))
    return jsonify({"ok": True})


# --- newsletters -----------------------------------------------------------------

@app.get("/api/senders")
def list_senders():
    rows = store.q("SELECT s.*, g.title AS giveaway_title, g.active AS giveaway_active, g.status AS giveaway_status "
                   "FROM senders s LEFT JOIN giveaways g ON g.id=s.giveaway_id "
                   "ORDER BY CASE s.status WHEN 'still_sending' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, "
                   "CASE WHEN s.giveaway_id IS NULL THEN 1 ELSE 0 END, s.mails DESC LIMIT 200")
    return jsonify(rows)


@app.post("/api/senders/<domain>/unsubscribe")
def unsubscribe(domain):
    row = store.q("SELECT * FROM senders WHERE domain=?", (domain,), one=True)
    if not row:
        return jsonify({"error": "not found"}), 404
    url = row["unsub_url"] if (row["unsub_url"] or "").startswith("https://") else None
    # one-click only for senders your mail provider verified – for anyone else, an unsubscribe request
    # would just confirm to a spammer that your address is read
    if url and row["one_click"] and row["unsubscribe_authenticated"]:
        try:
            r = net.post(url, data={"List-Unsubscribe": "One-Click"},
                         headers={"User-Agent": finder.HEADERS["User-Agent"],
                                  "Content-Type": "application/x-www-form-urlencoded"})
            if 200 <= r.status_code < 300:
                store.x("UPDATE senders SET status='unsubscribed', unsubscribed_at=? WHERE domain=?",
                        (time.time(), domain))
                return jsonify({"ok": True, "done": True})
        except Exception as e:  # noqa: BLE001
            log.info("one-click unsubscribe failed for %s: %s", domain, e)
    mailto = row["unsub_mailto"] if (row["unsub_mailto"] or "").lower().startswith("mailto:") else None
    return jsonify({"ok": True, "done": False, "open": url or mailto, "verified": bool(row["unsubscribe_authenticated"])})


@app.post("/api/senders/<domain>/status")
def sender_status(domain):
    st = body().get("status")
    if st not in ("unsubscribed", "active"):
        abort(400)
    store.x("UPDATE senders SET status=?, unsubscribed_at=? WHERE domain=?",
            (st, time.time() if st == "unsubscribed" else None, domain))
    return jsonify({"ok": True})


# --- interests, stats, diagnostics -----------------------------------------------

@app.get("/api/interests")
def get_interests():
    return jsonify({"categories": [{"key": k, "label": label} for k, label in finder.INTERESTS.items()],
                    "likes": store.get_setting("interests", []), "dislikes": store.get_setting("dislikes", []),
                    "learned_count": store.q(
                        "SELECT COUNT(*) AS n FROM giveaways WHERE status='ignored' AND ignore_reason IS NOT NULL "
                        "AND duplicate_of IS NULL", one=True)["n"]})


@app.post("/api/interests")
def set_interests():
    b = body()
    likes = [c for c in b.get("likes", []) if isinstance(c, str) and c in finder.INTERESTS]
    dislikes = [c for c in b.get("dislikes", []) if isinstance(c, str) and c in finder.INTERESTS and c not in likes]
    min_score = int(config.options().get("min_score", 60))
    with store.transaction() as conn:
        for key, value in (("interests", likes), ("dislikes", dislikes)):
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (key, json.dumps(value)))
        rows = store.q("SELECT id,category,prize_kind,status,active,score,flags FROM giveaways "
                       "WHERE status IN ('new','filtered') AND duplicate_of IS NULL")
        for g in rows:
            status = g["status"]
            flags = [f for f in g["flags"] if not f.startswith("Not interested: ")]
            if prizes.preference(g["category"], g["prize_kind"], likes, dislikes) < 0:
                status = "filtered"
                flags.append("Not interested: " + finder.INTERESTS[g["prize_kind"] if g["prize_kind"] in dislikes else g["category"]])
            elif len(flags) != len(g["flags"]) and (g["score"] or 0) >= min_score and g["active"] != "ended" and not (
                    set(flags) & (finder.HARD_FLAGS | {entry_rules.NOT_CONFIRMED}) or
                    any(flag.startswith("Blocked word:") for flag in flags)):
                status = "new"
            if status != g["status"] or flags != g["flags"]:
                conn.execute("UPDATE giveaways SET status=?,flags=? WHERE id=?",
                             (status, json.dumps(flags, ensure_ascii=False), g["id"]))
    notify.update_sensors()
    return jsonify({"ok": True})


@app.delete("/api/interests/feedback")
def clear_feedback():
    store.x("UPDATE giveaways SET ignore_reason=NULL WHERE ignore_reason IS NOT NULL")
    return jsonify({"ok": True})


@app.get("/api/stats")
def get_stats():
    return jsonify(store.stats())


@app.get("/api/diagnostics")
def diagnostics():
    """What the detection did, without anything personal: no profile, no mail text, no keys, no addresses."""
    gws = store.q("SELECT id, title, domain, status, score, flags, good, ends, active, daily, category, prizes, "
                  "result, entries FROM giveaways ORDER BY found_at DESC LIMIT 500")
    mails = store.q("SELECT kind, flags, subject, sender, giveaway_id FROM mails WHERE kind != 'other' "
                    "ORDER BY seen_at DESC LIMIT 300")
    # subjects like "Hallo Christian, …" would carry your name – mask everything from your profile
    cfg = config.options()
    mine = sorted({str(cfg.get(k) or "").strip() for k in ("first_name", "last_name", "email", "street", "city",
                                                            "phone", "imap_user", "postal_code", "house_number",
                                                            "birth_date")} - {""}, key=len, reverse=True)

    # also the other spellings of umlauts (Müller / Mueller / Muller) and a phone number in any format
    swaps = (("ä", "ae", "a"), ("ö", "oe", "o"), ("ü", "ue", "u"), ("ß", "ss", "s"))
    variants = set()
    for v in mine:
        forms = {v.lower()}
        for group in swaps:
            forms |= {f.replace(group[0], alt) for f in forms for alt in group[1:]}
            forms |= {f.replace(alt, group[0]) for f in forms for alt in group[1:2]}
        variants |= {f for f in forms if len(f) >= 3}
    variants = sorted(variants, key=len, reverse=True)
    phone = re.sub(r"\D", "", str(cfg.get("phone") or ""))
    phone_rx = re.compile(r"[\d\s()/+.-]{6,}") if len(phone) >= 6 else None
    tail = phone[-6:]

    def mask(text):
        text = str(text or "")
        for v in variants:
            text = re.sub(re.escape(v), "[you]", text, flags=re.I)
        if phone_rx:
            text = phone_rx.sub(lambda m: "[you]" if tail in re.sub(r"\D", "", m.group(0)) else m.group(0), text)
        return text

    for m in mails:
        addr = (m.pop("sender") or "").rsplit("@", 1)
        m["sender_domain"] = addr[1].strip(">").lower() if len(addr) == 2 else ""
        m["subject"] = mask(m["subject"])
    for g in gws:
        g["title"] = mask(g["title"])
    senders = store.q("SELECT domain, mails, one_click, verified, status, giveaway_id IS NOT NULL AS linked FROM senders")
    out = {"version": userscript.VERSION, "created": time.strftime("%Y-%m-%d %H:%M"),
           "state": {k: {"error": mask(v["error"]), "result": mask(v["result"])} for k, v in STATE.items()},
           "giveaways": gws, "mails": mails, "newsletters": senders}
    return (json.dumps(out, ensure_ascii=False, indent=1), 200,
            {"Content-Type": "application/json; charset=utf-8",
             "Content-Disposition": 'attachment; filename="contest-assistant-diagnostics.json"'})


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


def apply_report(r):
    """Returns the id of the giveaway that was marked, or None."""
    url = str(r.get("url") or "")[:2048]
    path = campaigns.report_path(url)
    if path is None:
        return None
    at = r.get("at")
    at = float(at) / 1000 if isinstance(at, (int, float)) and at > 0 else None
    fields = ("url", "url_final", "organizer_url")

    def matches(g):
        return g and any(campaigns.report_path(g[field]) == path for field in fields)

    gid = r.get("id")
    if isinstance(gid, int) and not isinstance(gid, bool) and gid > 0:
        g = store.q("SELECT id,url,url_final,organizer_url FROM giveaways WHERE id=?", (gid,), one=True)
        if matches(g):
            store.mark_entered(g["id"], at)
            return store.giveaway_id(g["id"])
    rows = store.q("SELECT id,url,url_final,organizer_url FROM giveaways "
                   "WHERE status IN ('new','entered','filtered','ignored') AND duplicate_of IS NULL")
    candidates = [g["id"] for g in rows if matches(g)]
    if len(candidates) == 1:
        store.mark_entered(candidates[0], at)
        return candidates[0]
    return None


_seen_nonces = {}


def _fresh_nonce(n, ts):
    """Each signed report can only be used once (protection against replaying a recorded report)."""
    now = time.time()
    for k in [k for k, t in _seen_nonces.items() if t < now - 1200]:
        _seen_nonces.pop(k, None)
    if n in _seen_nonces or len(_seen_nonces) > 5000:
        return False
    _seen_nonces[n] = ts
    return True


@report_app.post("/report")
def receive_report():
    """Reports are signed by the script (HMAC over time, one-time number and content). The key itself is
    never sent, so someone listening on the Wi-Fi can't use it to send their own reports."""
    ip = request.remote_addr or "?"
    if _rate_limited(ip):
        return jsonify({"ok": False}), 429
    if (request.content_length or 0) > 64 * 1024:
        return jsonify({"ok": False}), 413
    data = request.get_json(silent=True) or {}
    payload, nonce, mac = str(data.get("payload") or ""), str(data.get("nonce") or ""), str(data.get("mac") or "")
    ts = data.get("ts")
    if not isinstance(ts, int) or isinstance(ts, bool) or abs(time.time() * 1000 - ts) > 10 * 60 * 1000:
        return jsonify({"ok": False}), 403
    expected = b64url(hmac.new(store.report_token().encode(), f"{ts}.{nonce}.{payload}".encode(),
                               hashlib.sha256).digest())
    if not (nonce and hmac.compare_digest(mac.encode(), expected.encode())):
        return jsonify({"ok": False}), 403
    if not _fresh_nonce(nonce, ts / 1000):
        return jsonify({"ok": False}), 409
    try:
        reports = json.loads(payload)
    except ValueError:
        return jsonify({"ok": False}), 400
    if not isinstance(reports, list):
        reports = []
    marked = [gid for gid in (apply_report(r) for r in reports[:50] if isinstance(r, dict)) if gid]
    store.set_setting("last_report_at", time.time())
    notify.update_sensors()
    return jsonify({"ok": True, "marked": len(marked)})


@report_app.get("/ping")
def ping():
    """Proves to the script that this really is your add-on (it knows the key) before it sends anything."""
    if _rate_limited(request.remote_addr or "?"):
        return jsonify({"ok": False}), 429
    c = request.args.get("c", "")[:64]
    if not c:
        return jsonify({"ok": True})
    proof = b64url(hmac.new(store.report_token().encode(), f"ping:{c}".encode(), hashlib.sha256).digest())
    return jsonify({"ok": True, "proof": proof})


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
    result = _list_setting("feeds")
    metrics = store.source_metrics()
    result["metrics"] = {url: metrics[url] for url in result["from_config"] + result["from_ui"] if url in metrics}
    return jsonify(result)


@app.post("/api/feeds")
def add_feed():
    url = finder.unwrap(body().get("url", "").strip())
    if not url.startswith(("http://", "https://")):
        return jsonify({"ok": False, "message": "Enter a full feed link starting with https://"}), 400
    feeds = store.get_setting("feeds", [])
    if len(feeds) >= 100:
        return jsonify({"ok": False, "message": "That's 100 feeds already – remove one first"}), 400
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


@app.get("/api/sources")
def get_sources():
    off = set(store.get_setting("sources_off", []) or [])
    builtin_on = config.options().get("builtin_sources", True) is not False
    metrics = store.source_metrics()
    return jsonify({"builtin_enabled": builtin_on,
                    "builtin": [dict(s, on=s["key"] not in off, metrics=metrics.get(s["url"])) for s in finder.BUILTIN_SOURCES]})


@app.post("/api/sources/<key>")
def toggle_source(key):
    if key not in {s["key"] for s in finder.BUILTIN_SOURCES}:
        abort(404)
    off = set(store.get_setting("sources_off", []) or [])
    if body().get("on"):
        off.discard(key)
    else:
        off.add(key)
    store.set_setting("sources_off", sorted(off))
    return jsonify({"ok": True})


@app.get("/api/blocked-words")
def get_blocked():
    return jsonify(_list_setting("blocked_words"))


@app.post("/api/blocked-words")
def set_blocked():
    words = [str(w).strip()[:100] for w in body().get("words", []) if isinstance(w, str) and w.strip()]
    store.set_setting("blocked_words", words[:200])
    return jsonify({"ok": True})


@app.get("/api/imap/test")
def imap_test():
    return jsonify(mailwatch.test_connection(config.load()))


@app.get("/api/bookmarklet")
def get_bookmarklet():
    return jsonify({"code": bookmarklet.build(config.options())})


@app.get("/api/userscript.user.js")
@app.get("/api/userscript/<host>/<port>/contest-assistant.user.js")
def get_userscript(host=None, port=None):
    # Tampermonkey only offers to install addresses that end in .user.js, so the UI puts host and port in the
    # path. The query form stays for links from older versions.
    host = (host if host is not None else request.args.get("host", "")).strip()
    try:
        port = int(port if port is not None else request.args.get("port", REPORT_PORT))
    except ValueError:
        port = 0
    if not userscript.valid_host(host) or not 0 < port < 65536:
        return jsonify({"error": "Enter your Home Assistant address, e.g. 192.168.1.20 or homeassistant.local"}), 400
    code = userscript.build(config.options(), f"http://{host}:{port}", store.report_token(), host.strip("[]"),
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
    try:
        finder.refilter_directories()
    except Exception:  # noqa: BLE001
        log.exception("Couldn't re-sort directory entries")
    try:
        finder.apply_eligibility(config.load())
    except Exception:  # noqa: BLE001
        log.exception("Couldn't re-sort giveaways by country")
    threading.Thread(target=scheduler, daemon=True).start()
    from waitress import serve

    threading.Thread(target=lambda: serve(report_app, host="0.0.0.0", port=REPORT_PORT, threads=2),
                     daemon=True).start()
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), threads=8)
