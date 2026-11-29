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
from bs4 import BeautifulSoup

import net
import store
from domains import base_domain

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
    (r"\b\d{1,6}[,.]\d{2}\s{0,3}(€|eur|euro|\$)\s{0,3}(/|pro|je|per)\s{0,3}(sms|anruf|call|min)", "Paid SMS or calls", 40),
    (r"teilnahmegeb(ü|ue)hr|entry fee", "Entry fee", 40),
    (r"vorkasse|vorab\s+(zu\s+)?(zahl|überweis)|pay in advance", "Prepayment", 40),
    (r"gewinnspiel-?(service|eintragsdienst|eintragungsdienst)|eintragungsservice|sweepstakes entry service",
     "Sweepstakes entry service", 35),
    (r"\babo(nnement)?\b.{0,60}(kostenpflichtig|monatlich|verlängert)|subscription.{0,60}(monthly|renews)",
     "Possible subscription trap", 35),
    (r"(iban|kontonummer|kreditkartennummer|credit card number|bank account)", "Asks for bank details", 25),
    (r"(erste|1\.)\s+teilnahme\s+(ist\s+)?(gratis|kostenlos)|first\s+entry\s+(is\s+)?free",
     "Only the first entry is free", 35),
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
    r"|einmal\s{1,3}(pro|am|je)\s{1,3}tag|\b(?:1|ein)\s{0,3}x?\s{1,3}(?:pro|am|je)\s{1,3}tag"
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
# Sites that only list giveaways from others (or make you register with them). If the add-on doesn't get from
# there to the organizer's own page, you can't enter – those entries go to "Filtered out".
DIRECTORIES = {"mitspiel.com", "supergewinne.de", "gewinnspielverzeichnis.de", "mydealz.de"}
DIRECTORY_FLAG = "Directory site – you can't enter here (no link to the organizer found)"
SOCIAL = {"facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "youtube.com", "google.com",
          "whatsapp.com", "pinterest.com", "linkedin.com", "t.me", "apple.com"}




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


def _cta_targets(soup, page_url):
    """On pages that aren't an entry form themselves, find links to the real giveaway.
    Returns (external link or None, same-site candidates). Directories often link through their own
    redirect (e.g. /go/123); those same-site candidates are only accepted if they end on another site."""
    if soup.select("form input[type=email], form input[name*=mail i]"):
        return None, []
    here = base_domain(urlparse(page_url).hostname)
    best, same_site = None, []
    for a in soup.find_all("a", href=True):
        txt = a.get_text(" ", strip=True)
        if not txt or len(txt) > 60 or not CTA_RE.search(txt):
            continue
        href = urljoin(page_url, a["href"])
        if not net.is_http(href):
            continue
        dom = base_domain(urlparse(href).hostname)
        strong = not re.fullmatch(r"\s*(teilnehmen|mitmachen)\s*", txt, re.I)
        if dom == here:
            if strong and href not in same_site and href.split("#")[0] != page_url.split("#")[0]:
                same_site.append(href)
            continue
        if dom in SOCIAL:
            continue
        if strong:
            return href, same_site
        best = best or href
    return best, same_site


ANSWER_RE = re.compile(r"(?:lösung(?:svorschlag)?|richtige antwort|antwort)\s*[:\-–]\s*([^\n|]{1,60}?)(?=\s{2,}|\s*(?:zum gewinnspiel|teilnahme|preis|einsendeschluss|$))",
                       re.I)


def answer_hint(text):
    """Directories often print the quiz answer ("Lösung: …"). Shown as a hint – check it yourself."""
    m = ANSWER_RE.search(text or "")
    if not m:
        return None
    ans = re.sub(r"\s+", " ", m.group(1)).strip(" .,:;\"'„“")
    return ans[:60] if 1 <= len(ans) <= 60 else None


def analyze(url, follow=True):
    res = {"score": 50, "flags": [], "good": [], "ends": None, "title": None, "active": "unknown", "daily": False,
           "category": None, "prizes": None, "answer": None,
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
        target, same_site = _cta_targets(soup, r.url)
        here = base_domain(urlparse(r.url).hostname)
        candidates = ([target] if target else []) + same_site[:2]
        for cand in candidates:
            inner = analyze(cand, follow=False)
            if any(f.startswith(("Page unreachable", "Blocked")) for f in inner["flags"]):
                continue
            if cand in same_site and base_domain(inner["domain"]) == here:
                continue                         # stayed on the directory – not the real giveaway
            inner["via"] = r.url
            if not inner["title"] and soup.title and soup.title.string:
                inner["title"] = soup.title.string.strip()[:200]
            inner["answer"] = answer_hint(soup.get_text(" ", strip=True)[:20000]) or inner.get("answer")
            return inner

    res["url_final"] = r.url
    res["domain"] = urlparse(r.url).hostname
    if soup.title and soup.title.string:
        res["title"] = soup.title.string.strip()[:200]
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    # 200k characters are plenty for any giveaway page and keep every regex below fast
    text = soup.get_text(" ", strip=True)[:200_000]
    low = text.lower()
    links = " ".join(f"{a.get_text(' ', strip=True)} {a.get('href') or ''}" for a in soup.find_all("a")[:2000]).lower()[:200_000]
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
    res["answer"] = answer_hint(text[:20000])

    if ENDED_RE.search(text):
        res["active"] = "ended"
    elif res["ends"]:
        res["active"] = "ended" if res["ends"] < date.today().isoformat() else "running"
    else:
        res["active"] = "running"

    res["score"] = max(0, min(100, score))
    return res


def add(url, title=None, source="manual", cfg=None, manual=False, answer=None):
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

    directory = base_domain(a["domain"]) in DIRECTORIES
    if directory:
        a["flags"].append(DIRECTORY_FLAG)
        a["score"] = min(a["score"], 20)

    status = "new"
    if a["active"] == "ended":
        status = "expired"
    elif directory or (not manual and (blocked or disliked or a["score"] < min_score)):
        status = "filtered"
    if blocked:
        a["flags"].append("Blocked word: " + ", ".join(blocked))
    if disliked:
        a["flags"].append("Not interested: " + CATEGORIES[category][0])

    gid = store.x(
        "INSERT INTO giveaways(url,url_final,title,source,domain,ends,score,flags,good,status,found_at,"
        "active,checked_at,daily,category,prizes,answer) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (url, a["url_final"], title, source, a["domain"], a["ends"], a["score"],
         json.dumps(a["flags"], ensure_ascii=False), json.dumps(a["good"], ensure_ascii=False),
         status, time.time(), a["active"], time.time(), int(a["daily"]), category, a.get("prizes"),
         answer or a.get("answer")),
    )
    return gid, status == "new"


def refilter_directories():
    """Moves giveaways that are stuck on a directory site to "Filtered out" (also ones found before this rule)."""
    moved = 0
    for g in store.q("SELECT id, domain, flags, score FROM giveaways WHERE status='new'"):
        if base_domain(g["domain"]) in DIRECTORIES:
            flags = g["flags"] if isinstance(g["flags"], list) else []
            store.x("UPDATE giveaways SET status='filtered', score=MIN(score, 20), flags=? WHERE id=?",
                    (json.dumps(flags + ([DIRECTORY_FLAG] if DIRECTORY_FLAG not in flags else []), ensure_ascii=False),
                     g["id"]))
            moved += 1
    return moved


def recheck(limit=40, max_age_h=20):
    """Re-checks new and entered giveaways: still running? new end date?"""
    rows = store.q(
        "SELECT id, url, url_final FROM giveaways "
        "WHERE status IN ('new','entered') AND active != 'ended' "
        "AND (checked_at IS NULL OR checked_at < ?) ORDER BY checked_at LIMIT ?",
        (time.time() - max_age_h * 3600, limit))
    ended = 0
    for g in rows:
        try:
            a = analyze(g["url_final"] or g["url"], follow=False)
        except Exception:  # noqa: BLE001
            log.exception("Couldn't re-check giveaway %s", g["id"])
            a = {"active": "unknown"}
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
    if parsed.entries or parsed.feed.get("title"):
        name = parsed.feed.get("title") or urlparse(url).hostname
        return True, f"{name}: {len(parsed.entries)} entries"
    links = listing_links(r.content, r.url)
    if len(links) >= 3:
        return True, f"{urlparse(r.url).hostname}: page with {len(links)} giveaway links"
    return False, "Neither a feed nor a page with giveaway links"


# Built-in sources, checked by hand (29 Nov 2026). On by default, can be switched off in Setup.
BUILTIN_SOURCES = [
    {"key": "supergewinne", "label": "Supergewinne.de", "url": "https://www.supergewinne.de/rss/neue-gewinnspiele.php",
     "note": "Directory, about 15 new giveaways a day"},
    {"key": "gewinnspielverzeichnis", "label": "Gewinnspielverzeichnis.de",
     "url": "https://www.gewinnspielverzeichnis.de/", "note": "Directory page, often with quiz answers"},
    {"key": "mydealz", "label": "mydealz Gewinnspiele", "url": "https://www.mydealz.de/rss/gruppe/gewinnspiele",
     "note": "Community tips, a few a week"},
    # Google News search feeds were left out on purpose: their links are opaque Google redirects that
    # can only be resolved through an internal Google API, so the add-on couldn't check the real page.
]
MAX_NEW_PER_RUN = 80          # keeps each run short and gentle on the sites
LISTING_LINK = re.compile(r"gewinnspiel|verlosung|gewinnen|zu gewinnen|giveaway|zum gewinnspiel", re.I)


def active_sources(cfg):
    off = set(store.get_setting("sources_off", []) or [])
    builtin_on = cfg.get("builtin_sources", True) is not False
    urls = [s["url"] for s in BUILTIN_SOURCES if builtin_on and s["key"] not in off]
    return urls + [u for u in (cfg.get("feeds") or []) if u not in urls]


GENERIC_LINK_TEXT = re.compile(r"^\s*(zum gewinnspiel|zur teilnahme|teilnehmen|mitmachen|mehr|weiter|details?|"
                               r"jetzt teilnehmen|hier teilnehmen|zum angebot)\s*[»›>]*\s*$", re.I)


def _entry_block(a):
    """The list entry around a link (li/article/div with some text) – gives title and quiz answer."""
    el = a
    for _ in range(4):
        if el.parent is None:
            break
        el = el.parent
        if el.name in ("li", "article", "tr") or len(el.get_text(" ", strip=True)) > 60:
            return el
    return el


def listing_links(html, page_url, limit=40):
    """Giveaway links on a directory page without a feed. Returns [(link, title, answer hint)]."""
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        txt = a.get_text(" ", strip=True)
        href = urljoin(page_url, a["href"]).split("#")[0]
        if not txt or not net.is_http(href) or href.rstrip("/") == page_url.rstrip("/") or href in seen:
            continue
        if not LISTING_LINK.search(txt + " " + href):
            continue
        if re.search(r"/(impressum|datenschutz|kontakt|agb|login|register|newsletter|kategorie|category|tag|page)/?",
                     href, re.I) or base_domain(urlparse(href).hostname) in SOCIAL:
            continue
        block = _entry_block(a).get_text(" ", strip=True)[:600]
        title = txt
        if GENERIC_LINK_TEXT.match(txt) or len(txt) < 12:
            head = re.split(r"\s(?:Einsendeschluss|Teilnahmeschluss|Preis:|Lösung)", block)[0].strip()
            title = head[:120] or a.get("title") or txt
        seen.add(href)
        out.append((href, title[:200], answer_hint(block)))
        if len(out) >= limit:
            break
    return out


def read_source(url):
    """Entries [(link, title)] from a feed, or from a plain listing page if it isn't one."""
    resp = net.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)
    if parsed.entries:
        return [(e.get("link"), BeautifulSoup(e.get("title", ""), "html.parser").get_text(" ", strip=True), None)
                for e in parsed.entries[:50] if e.get("link")], "feed"
    return listing_links(resp.content, resp.url), "page"


def run(cfg):
    refilter_directories()
    sources = active_sources(cfg)
    if not sources:
        return {"note": "No sources switched on", **recheck()}
    found = new = analysed = 0
    for src in sources:
        try:
            entries, _kind = read_source(src)
        except Exception as e:  # noqa: BLE001
            log.warning("Source %s failed: %s", src, e)
            continue
        for link, title, answer in entries:
            if analysed >= MAX_NEW_PER_RUN:
                break
            link = unwrap(link)
            if store.q("SELECT 1 AS x FROM giveaways WHERE url=? OR url_final=?", (link, link), one=True):
                continue
            analysed += 1
            try:
                gid, is_new = add(link, title, source=urlparse(src).hostname, cfg=cfg, answer=answer)
            except Exception:  # noqa: BLE001
                # one odd page must not stop the search (it would hit the same page again every run)
                log.exception("Couldn't check %s – skipped", link)
                continue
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
