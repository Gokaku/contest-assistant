import json
import os
import sqlite3
import threading
import time

DB_PATH = os.environ.get("DB_PATH", "/data/contests.db")

# status:  new | entered | won | ignored | expired | filtered
# active:  running | ended | unknown
# result:  open | win reported | not won | no message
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
  status TEXT DEFAULT 'new',
  found_at REAL,
  entered_at REAL,
  active TEXT DEFAULT 'unknown',
  checked_at REAL,
  result TEXT DEFAULT 'open',
  result_at REAL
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
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT
);
"""

# columns added after 1.0.0 – added to existing databases on start
MIGRATIONS = [
    ("daily", "INTEGER DEFAULT 0"),        # giveaway allows one entry per day
    ("last_entry_at", "REAL"),             # last time you entered (daily giveaways)
    ("entries", "INTEGER DEFAULT 0"),      # how often you entered
    ("reminded", "INTEGER DEFAULT 0"),     # "ends tomorrow" reminder sent
]

_lock = threading.RLock()
_conn = None


def _db():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        cols = {r[1] for r in _conn.execute("PRAGMA table_info(giveaways)")}
        for col, typ in MIGRATIONS:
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


# --- settings changed in the UI (feeds, blocked words) -----------------------

def get_setting(key, default=None):
    r = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    if not r:
        return default
    try:
        return json.loads(r["value"])
    except json.JSONDecodeError:
        return default


def set_setting(key, value):
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, json.dumps(value, ensure_ascii=False)))


# --- housekeeping ------------------------------------------------------------

def expire():
    today = "date('now','localtime')"
    x(f"UPDATE giveaways SET active='ended' WHERE ends IS NOT NULL AND ends < {today}")
    x("UPDATE giveaways SET status='expired' WHERE status='new' AND active='ended'")
    # 45 days after the end without a win mail → probably not won
    x("UPDATE giveaways SET result='no message' WHERE status='entered' AND result='open' "
      "AND ends IS NOT NULL AND ends < date('now','localtime','-45 days')")


def prune(mail_days=14):
    """Keeps the database small. Entered and won giveaways are kept forever."""
    keep_mail = max(int(mail_days) + 7, 30) * 86400
    x("DELETE FROM mails WHERE kind='other' AND seen_at < ?", (time.time() - keep_mail,))
    x("DELETE FROM mails WHERE kind!='other' AND seen_at < ?", (time.time() - 365 * 86400,))
    x("DELETE FROM giveaways WHERE status IN ('expired','filtered','ignored') AND found_at < ?",
      (time.time() - 180 * 86400,))


def counts():
    out = {r["status"]: r["n"] for r in q("SELECT status, COUNT(*) AS n FROM giveaways GROUP BY status")}
    for kind in ("win", "confirmation", "suspicious", "lost", "entry"):
        out[f"mail_{kind}"] = q("SELECT COUNT(*) AS n FROM mails WHERE kind=?", (kind,), one=True)["n"]
    out["daily_due"] = len(daily_due())
    out["ending_soon"] = q(
        "SELECT COUNT(*) AS n FROM giveaways WHERE status='new' AND ends IS NOT NULL "
        "AND ends BETWEEN date('now','localtime') AND date('now','localtime','+2 days')", one=True)["n"]
    return out


def daily_due():
    """Daily giveaways you entered before but not yet today."""
    return q("SELECT * FROM giveaways WHERE status='entered' AND daily=1 AND active!='ended' "
             "AND (last_entry_at IS NULL OR date(last_entry_at,'unixepoch','localtime') < date('now','localtime')) "
             "ORDER BY CASE WHEN ends IS NULL THEN 1 ELSE 0 END, ends")


# --- entries reported by the userscript or detected from mails ---------------

def mark_entered(gid, at=None):
    """Marks a giveaway as entered. For daily giveaways a new day counts as another entry.

    Returns True if something changed."""
    at = min(float(at or time.time()), time.time())
    g = q("SELECT id, status, entries, last_entry_at FROM giveaways WHERE id=?", (gid,), one=True)
    if not g or g["status"] == "won":
        return False
    if g["status"] != "entered":
        x("UPDATE giveaways SET status='entered', entered_at=COALESCE(entered_at, ?), last_entry_at=?, "
          "entries=MAX(COALESCE(entries,0),0)+1, result='open' WHERE id=?", (at, at, gid))
        return True
    last = g["last_entry_at"]
    same_day = last and time.strftime("%Y-%m-%d", time.localtime(last)) == time.strftime("%Y-%m-%d", time.localtime(at))
    if same_day:
        return False
    x("UPDATE giveaways SET last_entry_at=?, entries=COALESCE(entries,0)+1 WHERE id=?", (at, gid))
    return True


def _secret(name, reset=False):
    import secrets

    tok = None if reset else get_setting(name)
    if not tok:
        tok = secrets.token_urlsafe(32)
        set_setting(name, tok)
    return tok


def report_token(reset=False):
    """Key the script sends with entry reports (over your home network)."""
    return _secret("report_token", reset)


def sign_key(reset=False):
    """Key that signs auto-fill markers. Never sent over the network by the script."""
    return _secret("sign_key", reset)
