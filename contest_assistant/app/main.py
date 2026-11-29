import logging
import os
import threading
import time

from flask import Flask, abort, jsonify, request, send_from_directory

import bookmarklet
import config
import finder
import mailwatch
import notify
import reminders
import store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("main")

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)

# Only the HA ingress proxy may connect (your address data is in the bookmarklet).
ALLOWED = {"172.30.32.2", "127.0.0.1"}
STATUSES = {"new", "entered", "ignored", "won", "expired", "filtered"}
RESULTS = {"open", "win reported", "not won", "no message"}
JOBS = ("search", "recheck", "mail")
STATE = {k: {"last": None, "error": None, "result": None} for k in JOBS}
LOCKS = {k: threading.Lock() for k in JOBS}


@app.before_request
def guard():
    if os.environ.get("ALLOW_ALL") != "1" and request.remote_addr not in ALLOWED:
        abort(403)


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

@app.get("/")
def index():
    return send_from_directory(os.path.join(HERE, "static"), "index.html")


@app.get("/api/giveaways")
def list_giveaways():
    status = request.args.get("status", "new")
    statuses = ("filtered", "ignored") if status == "filtered" else (status,)
    order = "entered_at DESC" if status in ("entered", "won") else \
        "CASE WHEN ends IS NULL THEN 1 ELSE 0 END, ends ASC, score DESC"
    marks = ",".join("?" * len(statuses))
    rows = store.q(f"SELECT * FROM giveaways WHERE status IN ({marks}) ORDER BY {order} LIMIT 300", statuses)
    return jsonify(rows)


@app.get("/api/daily")
def list_daily():
    return jsonify(store.daily_due())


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


# --- setup -------------------------------------------------------------------

@app.get("/api/status")
def status():
    cfg = config.load()
    labels = {"first_name": "first name", "last_name": "last name", "email": "email"}
    missing = [labels[k] for k in labels if not cfg.get(k)]
    return jsonify({"state": STATE, "counts": store.counts(), "feeds": len(cfg.get("feeds") or []),
                    "imap": bool(cfg.get("imap_user") and cfg.get("imap_password")),
                    "profile_missing": missing})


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


@app.post("/api/run/<job>")
def run_now(job):
    if job not in LOCKS:
        abort(404)
    threading.Thread(target=do, args=(job,), daemon=True).start()
    return jsonify({"started": job})


if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    from waitress import serve

    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), threads=8)
