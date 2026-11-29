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

# Nur der HA-Ingress-Proxy darf zugreifen (deine Adressdaten stecken im Lesezeichen).
ALLOWED = {"172.30.32.2", "127.0.0.1"}
STATUSES = {"neu", "teilgenommen", "ignoriert", "gewonnen", "abgelaufen", "gefiltert"}
STATE = {"finder": {"last": None, "error": None, "result": None},
         "mail": {"last": None, "error": None, "result": None}}
STATE["recheck"] = {"last": None, "error": None, "result": None}
LOCKS = {"finder": threading.Lock(), "mail": threading.Lock(), "recheck": threading.Lock()}
ERGEBNISSE = {"offen", "gewinn gemeldet", "nicht gewonnen", "keine Nachricht"}


@app.before_request
def guard():
    if os.environ.get("ALLOW_ALL") != "1" and request.remote_addr not in ALLOWED:
        abort(403)


def do(kind):
    lock = LOCKS[kind]
    if not lock.acquire(blocking=False):
        return
    try:
        cfg = config.load()
        if kind == "finder":
            result = finder.run(cfg)
        elif kind == "recheck":
            result = finder.recheck(limit=200, max_age_h=0)
        else:
            result = mailwatch.run(cfg)
        STATE[kind].update(last=time.time(), error=None, result=result)
    except Exception as e:  # noqa: BLE001
        log.exception("%s fehlgeschlagen", kind)
        STATE[kind].update(last=time.time(), error=f"{type(e).__name__}: {e}")
    finally:
        lock.release()
        store.expire()
        notify.update_sensors()


def scheduler():
    nxt = {"finder": 0.0, "mail": 0.0}
    while True:
        cfg = config.load()
        now = time.time()
        if now >= nxt["finder"]:
            nxt["finder"] = now + 3600 * float(cfg.get("suche_intervall_stunden", 6))
            do("finder")
        if now >= nxt["mail"]:
            nxt["mail"] = now + 60 * float(cfg.get("mail_intervall_minuten", 10))
            do("mail")
        time.sleep(20)


@app.get("/")
def index():
    return send_from_directory(os.path.join(HERE, "static"), "index.html")


@app.get("/api/giveaways")
def list_giveaways():
    status = request.args.get("status", "neu")
    order = "entered_at DESC" if status in ("teilgenommen", "gewonnen") else \
        "CASE WHEN ends IS NULL THEN 1 ELSE 0 END, ends ASC, score DESC"
    rows = store.q(f"SELECT * FROM giveaways WHERE status=? ORDER BY {order} LIMIT 300", (status,))
    return jsonify(rows)


@app.post("/api/giveaways")
def add_giveaway():
    url = (request.get_json(silent=True) or {}).get("url", "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "Bitte eine vollständige URL angeben"}), 400
    gid, _ = finder.add(url, cfg=config.load(), manual=True)
    notify.update_sensors()
    return jsonify(store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True) if gid else
                   {"error": "Schon vorhanden"})


@app.post("/api/giveaways/<int:gid>/status")
def set_status(gid):
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in STATUSES:
        abort(400)
    if status == "teilgenommen":
        store.x("UPDATE giveaways SET status=?, entered_at=? WHERE id=?", (status, time.time(), gid))
    else:
        store.x("UPDATE giveaways SET status=? WHERE id=?", (status, gid))
    notify.update_sensors()
    return jsonify({"ok": True})


@app.post("/api/giveaways/<int:gid>/ergebnis")
def set_ergebnis(gid):
    erg = (request.get_json(silent=True) or {}).get("ergebnis")
    if erg not in ERGEBNISSE:
        abort(400)
    store.x("UPDATE giveaways SET ergebnis=?, ergebnis_at=? WHERE id=?", (erg, time.time(), gid))
    return jsonify({"ok": True})


@app.get("/api/mails")
def list_mails():
    rows = store.q(
        "SELECT m.*, g.title AS giveaway_title FROM mails m LEFT JOIN giveaways g ON g.id=m.giveaway_id "
        "WHERE m.kind != 'sonstige' ORDER BY m.seen_at DESC LIMIT 200")
    return jsonify(rows)


@app.get("/api/status")
def status():
    cfg = config.load()
    missing = [k for k in ("vorname", "nachname", "email") if not cfg.get(k)]
    return jsonify({"state": STATE, "counts": store.counts(), "feeds": len(cfg.get("feeds") or []),
                    "imap": bool(cfg.get("imap_benutzer") and cfg.get("imap_passwort")),
                    "profil_fehlt": missing})


@app.get("/api/bookmarklet")
def get_bookmarklet():
    return jsonify({"code": bookmarklet.build(config.load())})


@app.post("/api/run/<kind>")
def run_now(kind):
    if kind not in LOCKS:
        abort(404)
    threading.Thread(target=do, args=(kind,), daemon=True).start()
    return jsonify({"gestartet": kind})


if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), threaded=True)
