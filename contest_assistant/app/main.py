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


def do(job):
    lock = LOCKS[job]
    if not lock.acquire(blocking=False):
        return
    try:
        cfg = config.load()
        if job == "search":
            result = finder.run(cfg)
        elif job == "recheck":
            result = finder.recheck(limit=200, max_age_h=0)
        else:
            result = mailwatch.run(cfg)
        STATE[job].update(last=time.time(), error=None, result=result)
    except Exception as e:  # noqa: BLE001
        log.exception("%s failed", job)
        STATE[job].update(last=time.time(), error=f"{type(e).__name__}: {e}")
    finally:
        lock.release()
        store.expire()
        notify.update_sensors()


def scheduler():
    nxt = {"search": 0.0, "mail": 0.0}
    while True:
        cfg = config.load()
        now = time.time()
        if now >= nxt["search"]:
            nxt["search"] = now + 3600 * float(cfg.get("search_interval_hours", 6))
            do("search")  # also re-checks running giveaways
        if now >= nxt["mail"]:
            nxt["mail"] = now + 60 * float(cfg.get("mail_interval_minutes", 10))
            do("mail")
        time.sleep(20)


@app.get("/")
def index():
    return send_from_directory(os.path.join(HERE, "static"), "index.html")


@app.get("/api/giveaways")
def list_giveaways():
    status = request.args.get("status", "new")
    order = "entered_at DESC" if status in ("entered", "won") else \
        "CASE WHEN ends IS NULL THEN 1 ELSE 0 END, ends ASC, score DESC"
    rows = store.q(f"SELECT * FROM giveaways WHERE status=? ORDER BY {order} LIMIT 300", (status,))
    return jsonify(rows)


@app.post("/api/giveaways")
def add_giveaway():
    url = (request.get_json(silent=True) or {}).get("url", "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "Enter a full link starting with https://"}), 400
    gid, _ = finder.add(url, cfg=config.load(), manual=True)
    notify.update_sensors()
    return jsonify(store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True) if gid else
                   {"error": "This giveaway is already on your list"})


@app.post("/api/giveaways/<int:gid>/status")
def set_status(gid):
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in STATUSES:
        abort(400)
    if status == "entered":
        store.x("UPDATE giveaways SET status=?, entered_at=COALESCE(entered_at, ?) WHERE id=?",
                (status, time.time(), gid))
    elif status == "new":
        store.x("UPDATE giveaways SET status=?, entered_at=NULL, result='open' WHERE id=?", (status, gid))
    else:
        store.x("UPDATE giveaways SET status=? WHERE id=?", (status, gid))
    notify.update_sensors()
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/result")
def set_result(gid):
    res = (request.get_json(silent=True) or {}).get("result")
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


@app.get("/api/status")
def status():
    cfg = config.load()
    labels = {"first_name": "first name", "last_name": "last name", "email": "email"}
    missing = [labels[k] for k in labels if not cfg.get(k)]
    return jsonify({"state": STATE, "counts": store.counts(), "feeds": len(cfg.get("feeds") or []),
                    "imap": bool(cfg.get("imap_user") and cfg.get("imap_password")),
                    "profile_missing": missing})


@app.get("/api/bookmarklet")
def get_bookmarklet():
    return jsonify({"code": bookmarklet.build(config.load())})


@app.post("/api/run/<job>")
def run_now(job):
    if job not in LOCKS:
        abort(404)
    threading.Thread(target=do, args=(job,), daemon=True).start()
    return jsonify({"started": job})


if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), threaded=True)
