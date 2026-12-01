import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

import campaigns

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
CREATE TABLE IF NOT EXISTS campaign_links(
  key TEXT PRIMARY KEY,
  giveaway_id INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_campaign_giveaway ON campaign_links(giveaway_id);
CREATE TABLE IF NOT EXISTS source_scans(
  url TEXT PRIMARY KEY,
  scan_at REAL NOT NULL,
  entries INTEGER,
  error TEXT
);
CREATE TABLE IF NOT EXISTS source_giveaways(
  url TEXT NOT NULL,
  giveaway_id INTEGER NOT NULL,
  last_seen REAL NOT NULL,
  discovered_at REAL,
  suitable_at REAL,
  PRIMARY KEY(url,giveaway_id)
);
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
-- newsletters: one row per sender domain that sends mails with an unsubscribe header
CREATE TABLE IF NOT EXISTS senders(
  domain TEXT PRIMARY KEY,
  name TEXT,
  mails INTEGER DEFAULT 0,
  last_at REAL,
  unsub_url TEXT,
  unsub_mailto TEXT,
  one_click INTEGER DEFAULT 0,
  verified INTEGER DEFAULT 0,
  unsubscribe_authenticated INTEGER NOT NULL DEFAULT 0,
  giveaway_id INTEGER,
  status TEXT DEFAULT 'active',
  unsubscribed_at REAL
);
"""

# columns added after 1.0.0 – added to existing databases on start
MIGRATIONS = [
    ("daily", "INTEGER DEFAULT 0"),        # giveaway allows one entry per day
    ("last_entry_at", "REAL"),             # last time you entered (daily giveaways)
    ("entries", "INTEGER DEFAULT 0"),      # how often you entered
    ("reminded", "INTEGER DEFAULT 0"),     # "ends tomorrow" reminder sent
    ("category", "TEXT"),                  # tech, travel, vouchers … (finder.CATEGORIES)
    ("prizes", "INTEGER"),                 # number of winners, if the page says so
    ("privacy_email", "TEXT"),             # organizer's contact for data deletion
    ("deletion_requested_at", "REAL"),
    ("prize", "TEXT"),                     # what you won
    ("prize_value", "REAL"),               # in €
    ("received_at", "REAL"),               # prize arrived
    ("answer", "TEXT"),                    # quiz answer hint from a directory
    ("organizer_url", "TEXT"),             # campaign landing page for rechecking requirements and entry links
    ("discovery_version", "INTEGER NOT NULL DEFAULT 0"),
    ("prize_kind", "TEXT"),
    ("prize_mention", "TEXT"),
    ("advertised_value", "REAL"),
    ("entry_evidence", "TEXT"),
    ("entry_effort", "TEXT"),
    ("ignore_reason", "TEXT"),
    ("duplicate_of", "INTEGER"),
    ("advent", "INTEGER NOT NULL DEFAULT 0"),   # advent calendar: a new door (and draw) every day
    ("countries", "TEXT"),                      # JSON list of countries the rules limit entry to, if any
    ("daily_manual", "INTEGER"),                # your own "daily" / "not daily" choice; NULL: detected
]

_lock = threading.RLock()
_conn = None


def _db():
    global _conn
    if _conn is not None:
        return _conn
    with _lock:                     # two threads must not both open the database on start
        if _conn is not None:
            return _conn
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.executescript(SCHEMA)
            with conn:
                # SQLite otherwise commits schema changes before the data migration starts.
                conn.execute("BEGIN")
                cols = {r[1] for r in conn.execute("PRAGMA table_info(giveaways)")}
                for col, typ in MIGRATIONS:
                    if col not in cols:
                        conn.execute(f"ALTER TABLE giveaways ADD COLUMN {col} {typ}")
                if not conn.execute("SELECT 1 FROM settings WHERE key='campaign_links_backfilled'").fetchone():
                    _backfill_campaign_links(conn)
                    conn.execute("INSERT INTO settings(key,value) VALUES ('campaign_links_backfilled','true')")
                cols = {r[1] for r in conn.execute("PRAGMA table_info(source_giveaways)")}
                if "suitable_at" not in cols:
                    conn.execute("ALTER TABLE source_giveaways ADD COLUMN suitable_at REAL")
                    conn.execute("UPDATE source_giveaways SET suitable_at=discovered_at")
                cols = {r[1] for r in conn.execute("PRAGMA table_info(senders)")}
                if "unsubscribe_authenticated" not in cols:
                    conn.execute("ALTER TABLE senders ADD COLUMN unsubscribe_authenticated INTEGER NOT NULL DEFAULT 0")
        except Exception:
            conn.close()
            raise
        _conn = conn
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
    if "entry_evidence" in d:
        try:
            value = json.loads(d["entry_evidence"] or "{}")
            d["entry_evidence"] = value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            d["entry_evidence"] = {}
    return d


def _backfill_campaign_links(conn):
    rows = conn.execute("SELECT id,url,url_final,status,entered_at FROM giveaways ORDER BY "
                        "CASE status WHEN 'won' THEN 0 WHEN 'entered' THEN 1 WHEN 'ignored' THEN 2 "
                        "WHEN 'new' THEN 3 ELSE 4 END, id").fetchall()
    known = {}
    for row in rows:
        direct = campaigns.key(row["url_final"] or row["url"])
        winner = known.get(direct, row["id"])
        if winner != row["id"] and row["status"] in ("new", "filtered", "ignored") and not row["entered_at"]:
            conn.execute("UPDATE giveaways SET duplicate_of=? WHERE id=?", (winner, row["id"]))
        for link in {direct, campaigns.key(row["url"])} - {None}:
            if link not in known:
                known[link] = winner
                conn.execute("INSERT OR IGNORE INTO campaign_links(key,giveaway_id) VALUES(?,?)", (link, winner))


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
        return cur.lastrowid if cur.rowcount else None


@contextmanager
def transaction():
    with _lock, _db() as conn:
        yield conn


def campaign_match(conn, keys, except_id=None):
    keys = sorted(set(keys) - {None})
    if not keys:
        return None
    marks = ",".join("?" * len(keys))
    return conn.execute(
        f"SELECT g.* FROM campaign_links l JOIN giveaways g ON g.id=l.giveaway_id WHERE l.key IN ({marks}) "
        "AND g.duplicate_of IS NULL AND (? IS NULL OR g.id!=?) "
        "ORDER BY CASE g.status WHEN 'won' THEN 0 WHEN 'entered' THEN 1 WHEN 'ignored' THEN 2 "
        "WHEN 'new' THEN 3 ELSE 4 END, g.id LIMIT 1", (*keys, except_id, except_id),
    ).fetchone()


def link_campaign(conn, keys, gid):
    conn.executemany("INSERT OR IGNORE INTO campaign_links(key,giveaway_id) VALUES (?,?)",
                     [(key, gid) for key in set(keys) - {None}])


def find_campaign(url):
    with transaction() as conn:
        row = campaign_match(conn, [campaigns.key(url)]) or conn.execute(
            "SELECT * FROM giveaways WHERE (url=? OR url_final=?) AND duplicate_of IS NULL LIMIT 1", (url, url),
        ).fetchone()
    return _row(row) if row else None


def giveaway_id(gid):
    row = q("SELECT duplicate_of FROM giveaways WHERE id=?", (gid,), one=True)
    return (row and row["duplicate_of"]) or gid


def move_campaign_links(conn, old_id, gid):
    conn.execute("UPDATE campaign_links SET giveaway_id=? WHERE giveaway_id=?", (gid, old_id))
    conn.execute("UPDATE giveaways SET duplicate_of=? WHERE duplicate_of=?", (gid, old_id))
    conn.execute(
        "INSERT INTO source_giveaways(url,giveaway_id,last_seen,discovered_at,suitable_at) "
        "SELECT url,?,last_seen,discovered_at,suitable_at FROM source_giveaways WHERE giveaway_id=? "
        "ON CONFLICT(url,giveaway_id) DO UPDATE SET last_seen=MAX(source_giveaways.last_seen,excluded.last_seen), "
        "discovered_at=MIN(COALESCE(source_giveaways.discovered_at,excluded.discovered_at),"
        "COALESCE(excluded.discovered_at,source_giveaways.discovered_at)), "
        "suitable_at=MAX(COALESCE(source_giveaways.suitable_at,excluded.suitable_at),"
        "COALESCE(excluded.suitable_at,source_giveaways.suitable_at))", (gid, old_id),
    )
    conn.execute("DELETE FROM source_giveaways WHERE giveaway_id=?", (old_id,))
    conn.execute(
        "UPDATE source_giveaways SET discovered_at=NULL WHERE giveaway_id=? AND discovered_at IS NOT NULL AND url != "
        "(SELECT url FROM source_giveaways WHERE giveaway_id=? AND discovered_at IS NOT NULL "
        "ORDER BY discovered_at,url LIMIT 1)", (gid, gid),
    )


def record_source_scan(url, entries=None, error=None):
    x("INSERT INTO source_scans(url,scan_at,entries,error) VALUES(?,?,?,?) ON CONFLICT(url) DO UPDATE SET "
      "scan_at=excluded.scan_at, entries=excluded.entries, error=excluded.error", (url, time.time(), entries, error))


def record_source_giveaways(observations, min_score, blocked_flags):
    now = time.time()
    marks = ",".join("?" * len(blocked_flags))
    with transaction() as conn:
        conn.executemany(
            "INSERT INTO source_giveaways(url,giveaway_id,last_seen,discovered_at,suitable_at) "
            "SELECT ?,g.id,?,?,CASE WHEN g.active='running' AND g.status IN ('new','entered','won','ignored') "
            "AND g.score>=? AND NOT EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(g.flags) THEN g.flags ELSE '[]' END) "
            f"WHERE value IN ({marks}) OR value LIKE 'Blocked word:%' OR value LIKE 'Not interested:%') THEN ? END "
            "FROM giveaways g WHERE g.id=COALESCE((SELECT duplicate_of FROM giveaways WHERE id=?),?) "
            "ON CONFLICT(url,giveaway_id) DO UPDATE SET last_seen=excluded.last_seen, "
            "discovered_at=COALESCE(source_giveaways.discovered_at,excluded.discovered_at), "
            "suitable_at=COALESCE(excluded.suitable_at,source_giveaways.suitable_at)",
            [(url, now, now if discovered else None, min_score, *blocked_flags, now, gid, gid)
             for (url, gid), discovered in observations.items()],
        )


def source_metrics():
    cutoff = time.time() - 30 * 86400
    counts = {row["url"]: row for row in q(
        "SELECT s.url, COUNT(DISTINCT g.id) AS checked, COUNT(DISTINCT CASE WHEN s.suitable_at>=? THEN g.id END) AS suitable, "
        "COUNT(DISTINCT CASE WHEN s.discovered_at>=? THEN g.id END) AS discovered "
        "FROM source_giveaways s JOIN giveaways g ON g.id=s.giveaway_id "
        "WHERE s.last_seen>=? AND g.duplicate_of IS NULL GROUP BY s.url", (cutoff, cutoff, cutoff),
    )}
    return {row["url"]: dict(counts.get(row["url"], {"checked": 0, "suitable": 0, "discovered": 0}), **{
        "scan_at": row["scan_at"], "entries": row["entries"], "error": row["error"],
    }) for row in q("SELECT url,scan_at,entries,error FROM source_scans")}


def learned_preferences():
    rows = q("SELECT ignore_reason AS reason, CASE WHEN ignore_reason='prize' THEN COALESCE(prize_kind,category) "
             "ELSE entry_effort END AS preference, COUNT(*) AS n FROM giveaways "
             "WHERE status='ignored' AND ignore_reason IS NOT NULL AND duplicate_of IS NULL GROUP BY reason,preference")
    return {(r["reason"], r["preference"]): r["n"] for r in rows if r["preference"]}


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
    now = time.time()
    cutoff = now - 180 * 86400
    with transaction() as conn:
        conn.execute("DELETE FROM giveaways WHERE status IN ('expired','filtered','ignored') AND found_at < ?", (cutoff,))
        conn.execute("DELETE FROM giveaways WHERE duplicate_of IS NOT NULL AND entered_at IS NULL AND "
                     "(found_at < ? OR duplicate_of NOT IN (SELECT id FROM giveaways))", (cutoff,))
        conn.execute("DELETE FROM campaign_links WHERE giveaway_id NOT IN (SELECT id FROM giveaways)")
        conn.execute("DELETE FROM source_giveaways WHERE last_seen < ? OR giveaway_id NOT IN (SELECT id FROM giveaways)",
                     (now - 30 * 86400,))
        conn.execute("DELETE FROM source_scans WHERE scan_at < ?", (cutoff,))


def counts():
    out = {r["status"]: r["n"] for r in q("SELECT status, COUNT(*) AS n FROM giveaways WHERE duplicate_of IS NULL GROUP BY status")}
    for kind in ("win", "confirmation", "suspicious", "lost", "entry"):
        out[f"mail_{kind}"] = q("SELECT COUNT(*) AS n FROM mails WHERE kind=?", (kind,), one=True)["n"]
    out["daily_due"] = len(daily_due())
    out["ending_soon"] = q(
        "SELECT COUNT(*) AS n FROM giveaways WHERE status='new' AND duplicate_of IS NULL AND ends IS NOT NULL "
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
    gid = giveaway_id(gid)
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
    """Key that signs entry reports (HMAC). The script never sends it, it only proves it knows it."""
    return _secret("report_token", reset)


def sign_key(reset=False):
    """Key that signs auto-fill markers. Never sent over the network by the script."""
    return _secret("sign_key", reset)


def stats(months=6):
    """Entries per month, wins, win rate, prize value – for the Stats tab."""
    rows = q("SELECT strftime('%Y-%m', entered_at, 'unixepoch', 'localtime') AS m, COUNT(*) AS n FROM giveaways "
             "WHERE entered_at IS NOT NULL AND entered_at >= strftime('%s', date('now','localtime','start of month',?)) "
             "GROUP BY m ORDER BY m", (f"-{months - 1} months",))
    by_month = {r["m"]: r["n"] for r in rows}
    out_months = []
    y, mo = map(int, time.strftime("%Y %m").split())
    for i in range(months - 1, -1, -1):
        yy, mm = y, mo - i
        while mm <= 0:
            mm += 12
            yy -= 1
        key = f"{yy:04d}-{mm:02d}"
        out_months.append({"month": key, "entries": by_month.get(key, 0)})
    entered = q("SELECT COUNT(*) AS n FROM giveaways WHERE entered_at IS NOT NULL", one=True)["n"]
    won = q("SELECT COUNT(*) AS n, COALESCE(SUM(prize_value),0) AS v, "
            "SUM(CASE WHEN received_at IS NOT NULL THEN 1 ELSE 0 END) AS r FROM giveaways WHERE status='won'", one=True)
    return {
        "months": out_months,
        "entered": entered,
        "won": won["n"],
        "received": won["r"] or 0,
        "value": round(won["v"] or 0, 2),
        "win_rate": round(won["n"] / entered * 100, 1) if entered else 0,
        "deletions": q("SELECT COUNT(*) AS n FROM giveaways WHERE deletion_requested_at IS NOT NULL", one=True)["n"],
        "unsubscribed": q("SELECT COUNT(*) AS n FROM senders WHERE status='unsubscribed'", one=True)["n"],
    }
