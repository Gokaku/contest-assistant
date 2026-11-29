"""Finds new giveaways in RSS feeds and rates how legit they are.

Detection patterns cover German and English pages, since most giveaways the
add-on targets are German.
"""
import json
import logging
import re
import time
from datetime import date
from urllib.parse import parse_qs, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

import store

log = logging.getLogger("finder")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) ContestAssistant/1.0",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}

# (pattern, label, points) – good signs
GOOD_SIGNS = [
    (r"impressum|imprint|legal notice", "Imprint", 15),
    (r"teilnahmebedingungen|gewinnspielbedingungen|teilnahmebestimmungen|gewinnspielregeln"
     r"|official rules|terms and conditions|sweepstakes rules|contest rules", "Terms and conditions", 20),
    (r"datenschutz|privacy policy", "Privacy policy", 5),
]

# (pattern, label, penalty) – red flags
RED_FLAGS = [
    (r"\d+[,.]\d{2}\s*(€|eur|euro|\$)\s*(/|pro|je|per)\s*(sms|anruf|call|min)", "Paid SMS or calls", 40),
    (r"teilnahmegeb(ü|ue)hr|entry fee", "Entry fee", 40),
    (r"vorkasse|vorab\s+(zu\s+)?(zahl|überweis)|pay in advance", "Prepayment", 40),
    (r"gewinnspiel-?(service|eintragsdienst|eintragungsdienst)|eintragungsservice|sweepstakes entry service",
     "Sweepstakes entry service", 35),
    (r"\babo(nnement)?\b.{0,60}(kostenpflichtig|monatlich|verlängert)|subscription.{0,60}(monthly|renews)",
     "Possible subscription trap", 35),
    (r"(iban|kontonummer|kreditkartennummer|credit card number|bank account)", "Asks for bank details", 25),
    (r"(sponsor|partner)(en|n|unternehmen|s)?\b.{0,80}(werbung|telefonisch|per e-?mail|kontaktier|marketing)",
     "Shares your data with ad partners", 20),
]

ENDED_RE = re.compile(
    r"(gewinnspiel|aktion|verlosung)\s+(ist\s+)?(leider\s+)?(bereits\s+)?(beendet|abgelaufen|vorbei|geschlossen)"
    r"|teilnahme\s+(ist\s+)?(leider\s+)?nicht\s+mehr\s+möglich"
    r"|(die\s+)?gewinner\s+(wurden|wurde|stehen)\s+(bereits\s+)?(ermittelt|ausgelost|fest)"
    r"|(giveaway|contest|sweepstakes?)\s+(has\s+)?(ended|closed|is over)",
    re.I,
)

END_RE = re.compile(
    r"(teilnahmeschluss|einsendeschluss|endet\s+am|läuft\s+bis|teilnahme\s+(ist\s+)?(bis|möglich\s+bis)"
    r"|aktionszeitraum.{0,40}?bis|ends?\s+on|closing\s+date|deadline)"
    r"\D{0,25}?(?P<d>\d{1,2})\.\s?(?P<m>\d{1,2})\.\s?(?P<y>\d{2,4})",
    re.I,
)


def unwrap(link):
    """Resolve Google Alerts links (google.com/url?url=...) to the real target."""
    p = urlparse(link)
    if p.hostname and "google." in p.hostname and p.path == "/url":
        target = parse_qs(p.query).get("url") or parse_qs(p.query).get("q")
        if target:
            return target[0]
    return link


def analyze(url):
    res = {"score": 50, "flags": [], "good": [], "ends": None, "title": None, "active": "unknown",
           "domain": urlparse(url).hostname, "url_final": url}
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code in (404, 410):
            res.update(active="ended", score=20)
            res["flags"].append("Page no longer exists")
            return res
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        res["flags"].append(f"Page unreachable ({type(e).__name__})")
        res["score"] = 20
        return res

    res["url_final"] = r.url
    res["domain"] = urlparse(r.url).hostname
    soup = BeautifulSoup(r.content, "html.parser")  # bytes → bs4 detects the charset itself
    if soup.title and soup.title.string:
        res["title"] = soup.title.string.strip()[:200]
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = soup.get_text(" ", strip=True)
    low = text.lower()
    links = " ".join(f"{a.get_text(' ', strip=True)} {a.get('href') or ''}" for a in soup.find_all("a")).lower()
    hay = f"{low} {links}"

    score = 50
    if r.url.startswith("https://"):
        score += 5
    for pat, label, pts in GOOD_SIGNS:
        if re.search(pat, hay):
            score += pts
            res["good"].append(label)
    for pat, label, pts in RED_FLAGS:
        if re.search(pat, low):
            score -= pts
            res["flags"].append(label)
    if "Terms and conditions" not in res["good"]:
        res["flags"].append("No terms and conditions found")
    if "Imprint" not in res["good"]:
        res["flags"].append("No imprint found")

    m = END_RE.search(text)
    if m:
        y = int(m["y"])
        y = y + 2000 if y < 100 else y
        try:
            res["ends"] = date(y, int(m["m"]), int(m["d"])).isoformat()
            score += 5
        except ValueError:
            pass

    if ENDED_RE.search(text):
        res["active"] = "ended"
    elif res["ends"]:
        res["active"] = "ended" if res["ends"] < date.today().isoformat() else "running"
    else:
        res["active"] = "running"

    res["score"] = max(0, min(100, score))
    return res


def add(url, title=None, source="manual", cfg=None, manual=False):
    cfg = cfg or {}
    url = unwrap(url.strip())
    existing = store.q("SELECT id FROM giveaways WHERE url=? OR url_final=?", (url, url), one=True)
    if existing:
        return existing["id"], False

    a = analyze(url)
    if store.q("SELECT id FROM giveaways WHERE url_final=?", (a["url_final"],), one=True):
        return None, False

    title = (title or a["title"] or a["domain"] or url)[:200]
    blocked = [w for w in (cfg.get("blocked_words") or []) if w and w.lower() in title.lower()]
    min_score = int(cfg.get("min_score", 60))

    status = "new"
    if a["active"] == "ended":
        status = "expired"
    elif not manual and (blocked or a["score"] < min_score):
        status = "filtered"
    if blocked:
        a["flags"].append("Blocked word: " + ", ".join(blocked))

    gid = store.x(
        "INSERT INTO giveaways(url,url_final,title,source,domain,ends,score,flags,good,status,found_at,"
        "active,checked_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (url, a["url_final"], title, source, a["domain"], a["ends"], a["score"],
         json.dumps(a["flags"], ensure_ascii=False), json.dumps(a["good"], ensure_ascii=False),
         status, time.time(), a["active"], time.time()),
    )
    return gid, status == "new"


def recheck(limit=40, max_age_h=20):
    """Re-checks new and entered giveaways: still running? new end date?"""
    rows = store.q(
        "SELECT id, url, url_final FROM giveaways "
        "WHERE status IN ('new','entered') AND active != 'ended' "
        "AND (checked_at IS NULL OR checked_at < ?) ORDER BY checked_at LIMIT ?",
        (time.time() - max_age_h * 3600, limit))
    ended = 0
    for g in rows:
        a = analyze(g["url_final"] or g["url"])
        if a["active"] == "unknown":  # page temporarily unreachable → don't mark as ended
            store.x("UPDATE giveaways SET checked_at=? WHERE id=?", (time.time(), g["id"]))
            continue
        store.x("UPDATE giveaways SET active=?, ends=COALESCE(?, ends), checked_at=? WHERE id=?",
                (a["active"], a["ends"], time.time(), g["id"]))
        if a["active"] == "ended":
            ended += 1
        time.sleep(1)
    store.expire()
    return {"rechecked": len(rows), "ended": ended}


def run(cfg):
    feeds = cfg.get("feeds") or []
    if not feeds:
        return {"note": "No feeds configured", **recheck()}
    found = new = 0
    for feed in feeds:
        try:
            resp = requests.get(feed, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as e:  # noqa: BLE001
            log.warning("Feed %s failed: %s", feed, e)
            continue
        for entry in parsed.entries[:50]:
            link = entry.get("link")
            if not link:
                continue
            title = BeautifulSoup(entry.get("title", ""), "html.parser").get_text(" ", strip=True)
            gid, is_new = add(link, title, source=urlparse(feed).hostname, cfg=cfg)
            if gid:
                found += 1
            if is_new:
                new += 1
            time.sleep(1)  # be gentle with the sites
    log.info("Search done: %s checked, %s new", found, new)
    return {"checked": found, "new": new, **recheck()}
