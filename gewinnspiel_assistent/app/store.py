import json
import os
import sqlite3
import threading

DB_PATH = os.environ.get("DB_PATH", "/data/gewinnspiele.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS giveaways(
  id INTEGER PRIMARY KEY,
  url TEXT UNIQUE,
  url_final TEXT,
  title TEXT,
  source TEXT,
  domain TEXT,
  ends TEXT,
  score INTEGER,
  flags TEXT,
  good TEXT,
  status TEXT DEFAULT 'neu',
  found_at REAL,
  entered_at REAL
);
CREATE INDEX IF NOT EXISTS idx_gw_status ON giveaways(status);
CREATE INDEX IF NOT EXISTS idx_gw_final ON giveaways(url_final);
CREATE TABLE IF NOT EXISTS mails(
  id INTEGER PRIMARY KEY,
  uid TEXT UNIQUE,
  sender TEXT,
  subject TEXT,
  date TEXT,
  kind TEXT,
  flags TEXT,
  giveaway_id INTEGER,
  snippet TEXT,
  seen_at REAL
);
CREATE INDEX IF NOT EXISTS idx_mail_kind ON mails(kind);
"""

_lock = threading.RLock()
_conn = None


def _db():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        cols = {r[1] for r in _conn.execute("PRAGMA table_info(giveaways)")}
        for col, typ in (("active", "TEXT DEFAULT 'unbekannt'"), ("checked_at", "REAL"),
                         ("ergebnis", "TEXT DEFAULT 'offen'"), ("ergebnis_at", "REAL")):
            if col not in cols:
                _conn.execute(f"ALTER TABLE giveaways ADD COLUMN {col} {typ}")
        _conn.commit()
    return _conn


def _row(r):
    d = dict(r)
    for k in ("flags", "good"):
        if k in d and d[k]:
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                d[k] = [d[k]]
        elif k in d:
            d[k] = []
    return d


def q(sql, args=(), one=False):
    with _lock:
        rows = _db().execute(sql, args).fetchall()
    rows = [_row(r) for r in rows]
    if one:
        return rows[0] if rows else None
    return rows


def x(sql, args=()):
    with _lock:
        c = _db()
        cur = c.execute(sql, args)
        c.commit()
        return cur.lastrowid


def expire():
    today = "date('now','localtime')"
    x(f"UPDATE giveaways SET active='beendet' WHERE ends IS NOT NULL AND ends < {today}")
    x("UPDATE giveaways SET status='abgelaufen' WHERE status='neu' AND active='beendet'")
    # 45 Tage nach Ende ohne Gewinn-Mail → vermutlich nicht gewonnen
    x(f"UPDATE giveaways SET ergebnis='keine Nachricht' WHERE status='teilgenommen' AND ergebnis='offen' "
      f"AND ends IS NOT NULL AND ends < date('now','localtime','-45 days')")


def counts():
    out = {r["status"]: r["n"] for r in q("SELECT status, COUNT(*) AS n FROM giveaways GROUP BY status")}
    out["mail_gewinn"] = q("SELECT COUNT(*) AS n FROM mails WHERE kind='gewinn'", one=True)["n"]
    out["mail_bestaetigung"] = q("SELECT COUNT(*) AS n FROM mails WHERE kind='bestaetigung'", one=True)["n"]
    out["mail_verdacht"] = q("SELECT COUNT(*) AS n FROM mails WHERE kind='verdacht'", one=True)["n"]
    return out
