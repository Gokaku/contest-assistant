"""Finds new giveaways in RSS feeds and rates how legit they are.

Detection patterns cover German and English pages, since most giveaways the
add-on targets are German.
"""
import json
import logging
import re
import time
from datetime import date
from urllib.parse import parse_qs, urljoin, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

import net
import store

log = logging.getLogger("finder")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) ContestAssistant/1.1",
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

DAILY_RE = re.compile(
    r"täglich\s+(teilnehmen|mitmachen|eine\s+(neue\s+)?chance|neu|gewinnen)"
    r"|jeden\s+tag\s+(teilnehmen|mitmachen|neu|erneut|eine\s+(neue\s+)?chance|gewinnen)"
    r"|einmal\s+(pro|am|je)\s+tag|(1|ein)\s*x?\s+(pro|am|je)\s+tag"
    r"|adventskalender|türchen"
    r"|daily\s+entr(y|ies)|enter\s+(once\s+)?(every\s+day|daily)|once\s+per\s+day",
    re.I,
)

# keywords that introduce the closing date
_KW = (r"(teilnahmeschluss|einsendeschluss|\bendet|läuft\s+bis|gültig\s+bis|teilnahme\s+(ist\s+)?(nur\s+)?(bis|möglich\s+bis)"
       r"|aktionszeitraum.{0,40}?bis|teilnahmezeitraum.{0,40}?bis|zeitraum.{0,40}?bis"
       r"|\bends?\b|closing\s+date|\bcloses\b|deadline)")
_MONTHS = {
    "jan": 1, "januar": 1, "january": 1, "feb": 2, "februar": 2, "february": 2, "mär": 3, "märz": 3, "maerz": 3,
    "mar": 3, "march": 3, "apr": 4, "april": 4, "mai": 5, "may": 5, "jun": 6, "juni": 6, "june": 6, "jul": 7,
    "juli": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10, "oktober": 10,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dez": 12, "dezember": 12, "dec": 12, "december": 12,
}
_MON = "(?P<mon>" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
END_PATTERNS = [
    re.compile(_KW + r"\D{0,30}?(?P<d>\d{1,2})\.\s?(?P<m>\d{1,2})\.(\s?(?P<y>\d{4}|\d{2})\b)?", re.I),
    re.compile(_KW + r"\D{0,30}?(?P<d>\d{1,2})\.?\s+" + _MON + r"\s+(?P<y>\d{4})", re.I),
    re.compile(_KW + r"[^\d]{0,30}?" + _MON + r"\s+(?P<d>\d{1,2})(st|nd|rd|th)?,?\s+(?P<y>\d{4})", re.I),
]

# prize categories – keys are stored, labels are shown in the UI
CATEGORIES = {
    "tech": ("Tech", r"smartphone|iphone|samsung galaxy|handy|laptop|notebook|tablet|ipad|kopfhörer|headphones|"
                     r"spielkonsole|playstation|xbox|nintendo|fernseher|\btv\b|smartwatch|kamera|drohne|lautsprecher|"
                     r"soundbar|gaming|pc\b|monitor"),
    "travel": ("Travel", r"reise|urlaub|hotel|flug|kurztrip|wellness|städtetrip|kreuzfahrt|übernachtung|travel|trip"),
    "vouchers": ("Vouchers", r"gutschein|voucher|einkaufsgutschein|wertgutschein|guthaben|gift ?card"),
    "cash": ("Cash", r"bargeld|in bar\b|\bcash\b|geldgewinn|geldpreis|euro auf die hand"),
    "household": ("Household", r"küchenmaschine|kaffeevollautomat|kaffeemaschine|staubsauger|saugroboter|airfryer|"
                               r"heißluftfritteuse|grill|waschmaschine|thermomix|mixer|haushalt"),
    "mobility": ("Mobility", r"e-bike|ebike|fahrrad|\bauto\b|neuwagen|e-scooter|roller|leasing"),
    "beauty": ("Beauty", r"kosmetik|beauty|parfum|parfüm|pflegeset|make-up|hautpflege|haarpflege"),
    "fashion": ("Fashion", r"mode\b|sneaker|kleidung|fashion|schuhe|handtasche|outfit"),
    "tickets": ("Tickets", r"tickets?\b|konzert|festival|freikarten|eintrittskarten|vip"),
    "family": ("Kids & family", r"spielzeug|kinder|baby|lego|familie|kinderwagen"),
    "food": ("Food & drink", r"lebensmittel|wein|genuss|jahresvorrat|schokolade|\bbier\b|kochbox|grillpaket"),
}
_CAT_RE = {k: re.compile(v[1], re.I) for k, v in CATEGORIES.items()}

PRIZES_RE = re.compile(
    r"(?:verlos\w*|vergeben|gewinne?n?|zu gewinnen)\s+(?:wir\s+|es\s+)?(?:insgesamt\s+)?(\d{1,3})\s*(?:x|×|mal|stück)?\b"
    r"|(\d{1,3})\s*(?:x|×)\s+\w"
    r"|(\d{1,3})\s+(?:gewinner|preise|pakete|exemplare|sets|gutscheine)",
    re.I,
)


def detect_category(title, text):
    """Best-matching category: the title counts three times as much as the page text."""
    best, best_score = None, 0
    t, body = (title or ""), (text or "")[:4000]
    for key, rx in _CAT_RE.items():
        score = 3 * len(rx.findall(t)) + len(rx.findall(body))
        if score > best_score:
            best, best_score = key, score
    return best


def prize_count(text):
    """How many winners there are, if the page says so (1–500)."""
    counts = []
    text = (text or "")[:6000]
    for m in PRIZES_RE.finditer(text):
        # "Gewinne 100 € …" is an amount, not 100 winners
        if re.match(r"\s*(€|eur\b|euro|%|,\d|\.\d{3})", text[m.end():m.end() + 8], re.I) or \
                re.search(r"[€$]\s*$", text[max(0, m.start() - 2):m.start()]):
            continue
        n = next((int(g) for g in m.groups() if g), 0)
        if 1 <= n <= 500:
            counts.append(n)
    return max(counts) if counts else None


# links on news/directory pages that lead to the actual giveaway
CTA_RE = re.compile(
    r"zum\s+gewinnspiel|zur\s+aktion|zur\s+teilnahme|jetzt\s+teilnehmen|hier\s+teilnehmen|jetzt\s+mitmachen"
    r"|hier\s+mitmachen|teilnehmen|mitmachen|zum\s+original|enter\s+now|enter\s+here|go\s+to\s+(the\s+)?giveaway",
    re.I,
)
SOCIAL = {"facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "youtube.com", "google.com",
          "whatsapp.com", "pinterest.com", "linkedin.com", "t.me", "apple.com"}


def base_domain(host):
    parts = (host or "").lower().strip(".").split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else (host or "")


def unwrap(link):
    """Resolve Google Alerts links (google.com/url?url=...) to the real target."""
    p = urlparse(link)
    if p.hostname and "google." in p.hostname and p.path == "/url":
        target = parse_qs(p.query).get("url") or parse_qs(p.query).get("q")
        if target:
            return target[0]
    return link


def parse_end(text):
    for pat in END_PATTERNS:
        for m in pat.finditer(text):
            try:
                d = int(m["d"])
                mon = _MONTHS.get(m["mon"].lower().rstrip(".")) if "mon" in m.groupdict() and m["mon"] else int(m["m"])
                y = m["y"]
                y = date.today().year if not y else int(y) + (2000 if len(y) == 2 else 0)
                return date(y, mon, d).isoformat()
            except (ValueError, TypeError, IndexError):
                continue
    return None


def _cta_target(soup, page_url):
    """On pages that aren't an entry form themselves, find the link to the real giveaway."""
    if soup.select("form input[type=email], form input[name*=mail i]"):
        return None
    here = base_domain(urlparse(page_url).hostname)
    best = None
    for a in soup.find_all("a", href=True):
        txt = a.get_text(" ", strip=True)
        if not txt or len(txt) > 60 or not CTA_RE.search(txt):
            continue
        href = urljoin(page_url, a["href"])
        dom = base_domain(urlparse(href).hostname)
        if not net.is_http(href) or dom == here or dom in SOCIAL:
            continue
        strong = not re.fullmatch(r"\s*(teilnehmen|mitmachen)\s*", txt, re.I)
        if strong:
            return href
        best = best or href
    return best


def analyze(url, follow=True):
    res = {"score": 50, "flags": [], "good": [], "ends": None, "title": None, "active": "unknown", "daily": False,
           "category": None, "prizes": None,
           "domain": urlparse(url).hostname, "url_final": url, "via": None}
    try:
        r = net.get(url, headers=HEADERS, timeout=15)
        if r.status_code in (404, 410):
            res.update(active="ended", score=20)
            res["flags"].append("Page no longer exists")
            return res
        r.raise_for_status()
    except net.BlockedURL as e:
        res["flags"].append(f"Blocked: {e}")
        res["score"] = 0
        return res
    except Exception as e:  # noqa: BLE001
        res["flags"].append(f"Page unreachable ({type(e).__name__})")
        res["score"] = 20
        return res

    soup = BeautifulSoup(r.content, "html.parser")  # bytes → bs4 detects the charset itself
    if follow:
        target = _cta_target(soup, r.url)
        if target:
            inner = analyze(target, follow=False)
            if "Page unreachable" not in " ".join(inner["flags"]):
                inner["via"] = r.url
                if not inner["title"] and soup.title and soup.title.string:
                    inner["title"] = soup.title.string.strip()[:200]
                return inner

    res["url_final"] = r.url
    res["domain"] = urlparse(r.url).hostname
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

    res["ends"] = parse_end(text)
    if res["ends"]:
        score += 5
    res["daily"] = bool(DAILY_RE.search(text))
    res["category"] = detect_category(res["title"], text)
    res["prizes"] = prize_count(text)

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
    url = unwrap((url or "").strip())
    if not net.is_http(url):
        return None, False
    existing = store.q("SELECT id FROM giveaways WHERE url=? OR url_final=?", (url, url), one=True)
    if existing:
        return existing["id"], False

    a = analyze(url)
    if store.q("SELECT id FROM giveaways WHERE url_final=?", (a["url_final"],), one=True):
        return None, False

    title = (title or a["title"] or a["domain"] or url)[:200]
    category = detect_category(title, "") or a.get("category")
    blocked = [w for w in (cfg.get("blocked_words") or []) if w and w.lower() in title.lower()]
    disliked = category in (store.get_setting("dislikes", []) or [])
    min_score = int(cfg.get("min_score", 60))

    status = "new"
    if a["active"] == "ended":
        status = "expired"
    elif not manual and (blocked or disliked or a["score"] < min_score):
        status = "filtered"
    if blocked:
        a["flags"].append("Blocked word: " + ", ".join(blocked))
    if disliked:
        a["flags"].append("Not interested: " + CATEGORIES[category][0])

    gid = store.x(
        "INSERT INTO giveaways(url,url_final,title,source,domain,ends,score,flags,good,status,found_at,"
        "active,checked_at,daily,category,prizes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (url, a["url_final"], title, source, a["domain"], a["ends"], a["score"],
         json.dumps(a["flags"], ensure_ascii=False), json.dumps(a["good"], ensure_ascii=False),
         status, time.time(), a["active"], time.time(), int(a["daily"]), category, a.get("prizes")),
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
        a = analyze(g["url_final"] or g["url"], follow=False)
        if a["active"] == "unknown":  # page temporarily unreachable → don't mark as ended
            store.x("UPDATE giveaways SET checked_at=? WHERE id=?", (time.time(), g["id"]))
            continue
        store.x("UPDATE giveaways SET active=?, ends=COALESCE(?, ends), checked_at=?, daily=MAX(daily, ?) "
                "WHERE id=?", (a["active"], a["ends"], time.time(), int(a["daily"]), g["id"]))
        if a["active"] == "ended":
            ended += 1
        time.sleep(1)
    store.expire()
    return {"rechecked": len(rows), "ended": ended}


def check_feed(url):
    """Validates a feed before it's saved. Returns (ok, message)."""
    try:
        r = net.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
    except net.BlockedURL as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001
        return False, f"Couldn't load the feed ({type(e).__name__})"
    parsed = feedparser.parse(r.content)
    if not parsed.entries and not parsed.feed.get("title"):
        return False, "This link isn't an RSS or Atom feed"
    name = parsed.feed.get("title") or urlparse(url).hostname
    return True, f"{name}: {len(parsed.entries)} entries"


def run(cfg):
    feeds = cfg.get("feeds") or []
    if not feeds:
        return {"note": "No feeds configured", **recheck()}
    found = new = 0
    for feed in feeds:
        try:
            resp = net.get(feed, headers=HEADERS, timeout=20)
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


# --- contact for data deletion (DSGVO) ------------------------------------------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}")
LEGAL_LINK = re.compile(r"datenschutz|privacy|impressum|imprint|legal|kontakt|contact", re.I)
PRIVACY_LOCAL = re.compile(r"^(datenschutz|privacy|dsb|dpo|gdpr|dsgvo|data.?protection)", re.I)
GENERIC_LOCAL = re.compile(r"^(info|kontakt|contact|service|support|hello|hallo|kundenservice|mail)", re.I)
IGNORE_EMAIL = re.compile(r"\.(png|jpe?g|gif|svg|webp)$|example\.|sentry|wixpress|@2x", re.I)


def _emails(html, page_url):
    soup = BeautifulSoup(html, "html.parser")
    found = []
    for a in soup.find_all("a", href=True):
        if a["href"].lower().startswith("mailto:"):
            found.append(a["href"][7:].split("?")[0])
    text = soup.get_text(" ", strip=True)[:300_000]
    text = text.replace(" (at) ", "@").replace("(at)", "@").replace("[at]", "@").replace(" @ ", "@")
    found += EMAIL_RE.findall(text)
    out = []
    for e in found:
        e = e.strip().strip(".").lower()
        if EMAIL_RE.fullmatch(e) and not IGNORE_EMAIL.search(e) and e not in out:
            out.append(e)
    return out, soup


def find_privacy_contact(url):
    """Looks on the giveaway page and its imprint/privacy pages (same site only) for an email address.
    Prefers addresses like datenschutz@…, then info@…. Returns (email or None, pages checked)."""
    page = net.get(url, headers=HEADERS, timeout=15)
    emails, soup = _emails(page.content, page.url)
    site = base_domain(urlparse(page.url).hostname)
    pages = [page.url]
    links = []
    for a in soup.find_all("a", href=True):
        href = urljoin(page.url, a["href"])
        if net.is_http(href) and base_domain(urlparse(href).hostname) == site and \
                LEGAL_LINK.search(a.get_text(" ", strip=True) + " " + a["href"]) and href not in links:
            links.append(href)
    for href in links[:3]:
        try:
            r = net.get(href, headers=HEADERS, timeout=15)
        except Exception:  # noqa: BLE001
            continue
        pages.append(r.url)
        more, _ = _emails(r.content, r.url)
        emails += [e for e in more if e not in emails]
    # addresses on the organizer's own domain always win – a page could list someone else's address
    own = [e for e in emails if base_domain(e.split("@")[1]) == site]
    other = [e for e in emails if e not in own]
    for group in (own, other):
        for rx in (PRIVACY_LOCAL, GENERIC_LOCAL):
            for e in group:
                if rx.search(e.split("@")[0]):
                    return e, pages
        if group:
            return group[0], pages
    return None, pages
