"""Finds new giveaways in RSS feeds and rates how legit they are.

Detection patterns cover German and English pages, since most giveaways the
add-on targets are German.
"""
import json
import logging
import re
import time
from datetime import date
from itertools import zip_longest
from typing import NamedTuple
from urllib.parse import parse_qs, urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup

import campaigns
import entry_rules as rules
import net
import prizes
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
    (r"teilnahmegeb(ü|ue)hr|entry fee|kostenpflichtige teilnahme|teilnahme ist kostenpflichtig", "Entry fee", 40),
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
    r"|daily\s+entr(y|ies)|enter\s+(once\s+)?(every\s+day|daily)|once\s+per\s+day",
    re.I,
)
# Advent calendar campaigns open a new door with a new draw every day. "Adventskalender gewinnen" on its own
# is a one-off giveaway with a calendar as the prize, so a calendar mention alone isn't a daily giveaway.
ADVENT_MENTION = re.compile(r"adventskalender|advent\s+calendar|türchen", re.I)
# A daily draw, tied closely to winning: "täglich gewinnen", "jeden Tag die Chance", "Tagespreis",
# "hinter jedem Türchen wartet ein Gewinn", "24 Chancen", "täglich wird ein Gewinner ausgelost".
ADVENT_DAILY = re.compile(
    r"\btäglich\w*\W+(?:\w+\W+){0,6}?(?:gewinnen|gewinnt|gewinnchance|mitmach|teilnehm|mitspiel|ausgelost|verlost)\b"
    r"|\btäglich\w*\W+(?:\w+\W+){0,5}?(?:gewinne|preise|verlosung)\b"
    r"|\bjede[nm]\s+tag\W+(?:\w+\W+){0,4}?(?:gewinn|chance|mitmach|teilnehm|mitspiel|verlos)"
    r"|\btag\s+für\s+tag\W+(?:\w+\W+){0,3}?(?:gewinn|chance)"
    r"|\b(?:gewinn|verlos)\w*\W+(?:wir\W+|sie\W+|du\W+|ihr\W+)?täglich\b"
    r"|\btägliche[nsmr]?\s+(?:gewinnspiel|verlosung|gewinn|preis|chance)"
    r"|\btages(?:preis|gewinn)"
    r"|\bhinter\s+(?:jedem|dem\s+heutigen)\s+türchen\W+(?:\w+\W+){0,3}?(?:gewinn|preis|verlos|chance)"
    r"|\b(?:gewinn|preis)\w*\s+hinter\s+(?:jedem|dem\s+heutigen)\s+türchen"
    r"|\b24\s+(?:gewinn)?chancen\b|\b24\s+chances\b|\b24\s+türchen\W+24\s+(?:gewinne|preise)\b"
    r"|\b(?:win|prizes?)\s+every\s+day\b|\bdaily\s+(?:prizes?|draws?|chances?)\b",
    re.I,
)
# A door opened every day, plus a draw word in the same sentence: "Täglich ein neues Türchen öffnen und gewinnen",
# "Adventskalender-Gewinnspiel: Jeden Tag ein neues Türchen".
ADVENT_DOOR = re.compile(r"\b(?:täglich|jeden\s+tag|tag\s+für\s+tag)\W+(?:\w+\W+){0,3}?türchen"
                         r"|\bjedes\s+türchen|\btürchen\s+(?:des\s+tages|\d{1,2})\b", re.I)
ADVENT_DRAW = re.compile(r"gewinn|verlos|preis|chance|ausgelost", re.I)
# The calendar is the prize: "Wir verlosen 3 LEGO Adventskalender", "Adventskalender gewinnen", "Gewinne einen
# Beauty-Adventskalender mit 24 Türchen". A sentence like that says nothing about a daily draw.
PRIZE_CALENDAR = re.compile(r"\b(?:gewinne|gewinnen|gewinnt|verlos\w*)\W+(?:\w+\W+){0,4}?[\w-]*adventskalender\b"
                            r"|adventskalender\w*\W+(?:\w+\W+){0,2}?(?:zu\s+)?gewinnen\b", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+|\s[–|]\s")
ADVENT_ASSUMED_END = "Advent calendar – end date assumed (24 December)"
ADVENT_GOOD = "Advent calendar – a new door every day"


def is_advent(text):
    """An advent calendar campaign: a calendar or door mention plus a daily draw."""
    text = text or ""
    if not ADVENT_MENTION.search(text):
        return False
    for sentence in SENTENCE.split(text):
        if PRIZE_CALENDAR.search(sentence):
            continue
        if ADVENT_DAILY.search(sentence) or (ADVENT_DOOR.search(sentence) and ADVENT_DRAW.search(sentence)):
            return True
    return False


YEAR = re.compile(r"\b20\d\d\b")


def _past_season(heading, today):
    """'Adventskalender 2025' in the title or description in 2026: last year's page that's still online."""
    years = {int(y) for y in YEAR.findall(heading or "")}
    return bool(years) and max(years) < today.year
DATE_RANGE = re.compile(r"\bvom\s+(?P<start>\d{1,2}\.\s*\d{1,2}\.\s*(?:\d{4})?)\s+bis\s+(?:zum\s+)?"
                        r"(?P<end>\d{1,2}\.\s*\d{1,2}\.\s*\d{4})", re.I)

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
                     r"soundbar|\bgaming\b|\bpc\b|monitor|grafikkarte|graphics card|\b(?:gpu|cpu|ssd|nvme|ram)\b|"
                     r"\b(?:geforce|radeon|rtx|ryzen)\b|arbeitsspeicher|prozessor|mainboard|motherboard|"
                     r"\bhardware\b|tastatur|keyboard|gaming-maus|pc-gehäuse|netzteil|steam deck|handheld"),
    "travel": ("Travel", r"reise|urlaub|hotel|flug|kurztrip|wellness|städtetrip|kreuzfahrt|übernachtung|travel|trip"),
    "vouchers": ("Vouchers", r"gutschein|voucher|einkaufsgutschein|wertgutschein|guthaben|gift ?card"),
    "cash": ("Cash", r"bargeld|in bar\b|\bcash\b|geldgewinn|geldpreis|euro auf die hand"),
    "household": ("Household", r"küchenmaschine|kaffeevollautomat|kaffeemaschine|staubsauger|saugroboter|airfryer|"
                               r"heißluftfritteuse|grill|waschmaschine|geschirrspüler|thermomix|cookit|mixer|haushalt"),
    "mobility": ("Mobility", r"e-bike|ebike|fahrrad|\bauto\b|neuwagen|e-scooter|roller|leasing"),
    "beauty": ("Beauty", r"kosmetik|beauty|parfum|parfüm|pflegeset|make-up|hautpflege|haarpflege"),
    "fashion": ("Fashion", r"mode\b|sneaker|kleidung|fashion|schuhe|handtasche|outfit"),
    "tickets": ("Tickets", r"tickets?\b|konzert|festival|freikarten|eintrittskarten|vip"),
    "family": ("Kids & family", r"spielzeug|kinder|baby|lego|familie|kinderwagen"),
    "food": ("Food & drink", r"lebensmittel|wein|genuss|jahresvorrat|schokolade|\bbier\b|kochbox|grillpaket"),
    "outdoor": ("Sports & outdoors", r"outdoor|camping|wandern|zelt|schlafsack|kajak|sportausrüstung|kletter"),
    "tools": ("Tools & garden", r"werkzeug|akkuschrauber|bohrmaschine|hochdruckreiniger|rasenmäher|mähroboter|kettensäge|garten"),
    "books": ("Books & magazines", prizes.KINDS["books"][1]),
}
_CAT_RE = {k: re.compile(v[1], re.I) for k, v in CATEGORIES.items()}
INTERESTS = {**{k: spec[0] for k, spec in CATEGORIES.items()}, **{k: spec[0] for k, spec in prizes.KINDS.items()}}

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
    r"|hier\s+mitmachen|teilnehmen|mitmachen|zum\s+original|zum\s+veranstalter|"
    r"enter\s+now|enter\s+here|go\s+to\s+(the\s+)?giveaway",
    re.I,
)
# Sites that only list giveaways from others (or make you register with them). If the add-on doesn't get from
# there to the organizer's own page, you can't enter – those entries go to "Filtered out".
DIRECTORIES = {"mitspiel.com", "supergewinne.de", "gewinnspielverzeichnis.de", "mydealz.de", "gewinnspielbob.de",
               "adventskalender-gewinnspiele.de", "gewinnspiele-markt.de"}
DIRECTORY_FLAG = "Directory site – you can't enter here (no link to the organizer found)"
SOCIAL = {"facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "youtube.com", "google.com",
          "whatsapp.com", "pinterest.com", "linkedin.com", "t.me", "apple.com"}
MYDEALZ = "mydealz.de"
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
INSTAGRAM_ACCOUNTS = {"alternate.de", "caseking.de", "mediamarktsaturn", "hardwareluxx"}
INSTAGRAM_POST = re.compile(r"/(?:p|reels?|tv)/([A-Za-z0-9_-]+)/?")
INSTAGRAM_CAPTION = re.compile(r'^[^\n]*?\s-\s([\w.]+)\s+on\s+[^:]+:\s*["“](.+)', re.S)
TERMS_LINK = re.compile(r"teilnahmebedingungen|gewinnspielbedingungen|teilnahmebestimmungen|"
                        r"official rules|sweepstakes rules|contest rules|terms and conditions", re.I)
RULES_TEXT = re.compile(r"teilnahmeberechtigt|teilnahme\s+(?:ab|ist|erfolgt|nur|kostenlos)|rechtsweg|"
                        r"teilnahmeschluss|teilnahmegebühr|im gewinnfall|"
                        r"eligibility|entrants must|entry period|no purchase necessary", re.I)
ENTRY_REQUIREMENTS = {rules.PURCHASE, rules.ADDRESS, rules.PHONE}
HARD_FLAGS = {DIRECTORY_FLAG, *ENTRY_REQUIREMENTS, rules.RISKY_DOMAIN, rules.NOT_ELIGIBLE,
              rules.INSTAGRAM_UNVERIFIED, *(label for _, label, pts in RED_FLAGS if pts >= 25)}
DISCOVERY_VERSION = 4


def instagram_post(url):
    p = urlparse(url)
    m = INSTAGRAM_POST.fullmatch(p.path)
    if p.scheme != "https" or p.hostname not in INSTAGRAM_HOSTS or not m:
        return None
    kind = p.path.split("/")[1]
    return f"https://www.instagram.com/{'reel' if kind == 'reels' else kind}/{m[1]}/"


# Affiliate trackers that name the target in the query. Going straight to the organizer skips the tracker.
AFFILIATE_TARGETS = {"awin1.com": ("ued",), "pvn.mediamarkt.de": ("url",), "clk.tradedoubler.com": ("url",),
                     "partners.webmasterplan.com": ("diurl",), "click.linksynergy.com": ("murl",)}


def unwrap(link):
    """Resolve Google Alerts links (google.com/url?url=...) and affiliate trackers to the real target."""
    p = urlparse(link)
    if p.hostname and "google." in p.hostname and p.path == "/url":
        target = parse_qs(p.query).get("url") or parse_qs(p.query).get("q")
        if target:
            return target[0]
    host = (p.hostname or "").lower()
    names = AFFILIATE_TARGETS.get(host) or AFFILIATE_TARGETS.get(base_domain(host) or "")
    for name in names or ():
        target = (parse_qs(p.query).get(name) or [""])[0]
        if target.startswith(("https://", "http://")):
            return target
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
    if window := DATE_RANGE.search(text):
        return parse_end("Teilnahmeschluss " + window["end"])
    return None


def _candidate_links(content, page_url, community=False):
    """Find entry links, including mydealz's outbound links and discussion body URLs."""
    here = base_domain(urlparse(page_url).hostname)
    ranked = {}
    for a in content.find_all("a", href=True):
        txt = a.get_text(" ", strip=True)
        try:
            href = unwrap(urljoin(page_url, a["href"])).split("#")[0]
            if not net.is_http(href):
                continue
            p = urlparse(href)
        except ValueError:
            continue
        dom = base_domain(p.hostname)
        post = instagram_post(href)
        if (dom in SOCIAL and not post) or href == page_url.split("#")[0] or re.search(
            r"/(?:impressum|datenschutz|privacy|kontakt|login|register|agb|(?:teilnahme|gewinnspiel)bedingungen)(?:[/.?]|$)",
            p.path, re.I,
        ):
            continue
        if TERMS_LINK.search(txt):
            continue
        rank = 0
        if CTA_RE.search(txt) or (community and re.search(r"zum\s+(?:deal|angebot)", txt, re.I)):
            rank = 4
        elif post or (community and dom == here and re.match(r"/(?:visit|go|redirect)/", p.path)):
            rank = 3
        elif community and dom != here and (rules.CONTEST.search(p.path) or rules.CONTEST.search(txt)):
            rank = 2
        elif community and dom != here:
            rank = 1
        if rank:
            target = post or href
            ranked[target] = max(rank, ranked.get(target, 0))
    return sorted(ranked, key=ranked.get, reverse=True)[:4]


ANSWER_RE = re.compile(r"(?:lösung(?:svorschlag)?|richtige antwort|antwort)\s*[:\-–]\s*([^\n|]{1,60}?)(?=\s{2,}|\s*(?:zum gewinnspiel|teilnahme|preis|einsendeschluss|$))",
                       re.I)


def answer_hint(text):
    """Directories often print the quiz answer ("Lösung: …"). Shown as a hint – check it yourself."""
    m = ANSWER_RE.search(text or "")
    if not m:
        return None
    ans = re.sub(r"\s+", " ", m.group(1)).strip(" .,:;\"'„“")
    return ans[:60] if 1 <= len(ans) <= 60 else None


def _result(url):
    return {"score": 20, "flags": [], "good": [], "ends": None, "title": None, "active": "unknown", "daily": False,
            "category": None, "prizes": None, "answer": None, "domain": urlparse(url).hostname, "url_final": url,
            "via": None, "organizer_url": None, "confirmed": False, "entry_evidence": {}, "entry_effort": None,
            "prize_kind": None, "prize_mention": None, "advertised_value": None, "campaign_aliases": [],
            "advent": False, "countries": None, "assumed_end": None, "ends_assumed": False, "ended_by": None}


def _page_content(soup):
    for tag in soup.select("header, footer, nav, script, style, noscript"):
        if tag.name == "header" and tag.find_parent("article"):
            continue
        tag.decompose()
    content = soup.select_one("main, [role=main]") or soup.body or soup
    heading = content.find("h1")
    return (heading and heading.find_parent("article")) or content


def _linked_terms(content, url):
    """Find readable rules in fragments and on up to two pages of the organizer's site."""
    domain = base_domain(urlparse(url).hostname)
    targets, texts = [], []
    has_link = False
    for a in content.find_all("a", href=True):
        if not TERMS_LINK.search(a.get_text(" ", strip=True) + " " + a["href"]):
            continue
        has_link = True
        try:
            target, _, fragment = urljoin(url, a["href"]).partition("#")
            if not net.is_http(target) or base_domain(urlparse(target).hostname) != domain:
                continue
        except ValueError:
            continue
        if target == url.split("#")[0]:
            section = content.find(id=fragment) if fragment else None
            text = section.get_text(" ", strip=True)[:50_000] if section else ""
            if RULES_TEXT.search(text) or any(rules.text_requirements(text)):
                texts.append((urljoin(url, a["href"]), text))
        elif target not in targets:
            targets.append(target)
    for target in targets[:2]:
        try:
            r = net.get(target, headers=HEADERS, timeout=8, max_bytes=600_000)
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            log.debug("Contest rules unavailable: %s", type(e).__name__)
            continue
        if base_domain(urlparse(r.url).hostname) == domain and not r.headers.get("Content-Type", "").startswith("application/pdf"):
            page = _page_content(BeautifulSoup(r.content, "html.parser"))
            text = page.get_text(" ", strip=True)[:50_000]
            if RULES_TEXT.search(text) or any(rules.text_requirements(text)):
                texts.append((r.url, text))
    if has_link and not texts:
        for heading in content.select("h2, h3, h4, summary"):
            if not TERMS_LINK.search(heading.get_text(" ", strip=True)):
                continue
            section = heading.parent if heading.name == "summary" else heading.find_next_sibling()
            text = section.get_text(" ", strip=True)[:50_000] if section else ""
            if RULES_TEXT.search(text) or any(rules.text_requirements(text)):
                texts.append((url, text))
    return texts, has_link


def _describe(res, text, terms, summary=""):
    res["ends"] = parse_end(text) or next((end for t in terms if (end := parse_end(t))), None)
    res["advent"] = is_advent(f"{res['title'] or ''} {summary} {text[:20_000]}")
    res["daily"] = bool(DAILY_RE.search(text)) or res["advent"]
    today = date.today()
    res["assumed_end"] = None
    stale = res["advent"] and not res["ends"] and _past_season(f"{res['title'] or ''} {summary}", today)
    if res["advent"] and not res["ends"] and today.month in (11, 12) and not stale:
        # Advent calendars without a stated closing date stop after the 24th door. Kept apart from a stated
        # date: it doesn't count for the legit score or the checks that need a real closing date.
        res["assumed_end"] = date(today.year, 12, 24).isoformat()
    res["prize_kind"], res["prize_mention"], res["advertised_value"] = prizes.describe(res["title"], text)
    res["category"] = detect_category(res["prize_mention"] or res["title"], text)
    if prizes.VOUCHER.search(res["prize_mention"] or res["title"] or ""):
        res["category"] = "vouchers"
    res["prizes"] = prize_count(text)
    res["answer"] = answer_hint(text[:20_000])
    res["ended_by"] = None
    if ENDED_RE.search(text) or stale:
        res["active"], res["ended_by"] = "ended", "page"
    elif (res["ends"] or res["assumed_end"] or "9999") < today.isoformat():
        res["active"], res["ended_by"] = "ended", "date" if res["ends"] else "assumed"
    else:
        window = next((match for copy in (text, *terms) if (match := DATE_RANGE.search(copy))), None)
        starts = parse_end("Teilnahmeschluss " + window["start"]) if window and re.search(r"\d{4}$", window["start"]) else None
        res["active"] = "unknown" if starts and starts > date.today().isoformat() else "running"


def _requirements_flags(res, texts, form_address=False, form_phone=False):
    for text in texts:
        purchase, address, phone = rules.text_requirements(text)
        if purchase and rules.PURCHASE not in res["flags"]:
            res["flags"].append(rules.PURCHASE)
        form_address |= address
        form_phone |= phone
    for required, label in ((form_address, rules.ADDRESS), (form_phone, rules.PHONE)):
        if required:
            target = res["good"] if rules.established(res["url_final"]) else res["flags"]
            target.append(label)


def _red_flags(text):
    copy = rules.PAYMENT_NEGATION.sub(" ", text).lower()
    return [(label, pts) for pat, label, pts in RED_FLAGS if re.search(pat, copy)]


def _instagram(url, organizer=None):
    res = _result(url)
    try:
        r = net.get(url, headers=HEADERS, timeout=10)
        if r.status_code in (404, 410):
            res.update(active="ended")
            res["flags"].append("Page no longer exists")
            return res
        r.raise_for_status()
        soup = BeautifulSoup(r.content, "html.parser")
        meta = soup.find("meta", property="og:description")
        match = INSTAGRAM_CAPTION.match(meta.get("content", "") if meta else "")
        if instagram_post(r.url) != url:
            match = None
    except Exception:  # noqa: BLE001
        match = None

    caption = match[2] if match else ""
    if organizer and organizer["active"] != "ended":
        res.update(organizer, url_final=url, domain="www.instagram.com", organizer_url=organizer["url_final"])
        res["flags"] = list(organizer["flags"])
        res["good"] = list(organizer["good"])
        res["entry_evidence"] = dict(organizer["entry_evidence"])
        res["campaign_aliases"] = [*organizer["campaign_aliases"], organizer["url_final"]]
        if caption:
            caption_info = _result(url)
            _describe(caption_info, caption, [])
            if caption_info["active"] == "ended":
                res["active"] = "ended"
            _requirements_flags(caption_info, [caption])
            proof, _ = rules.entry_evidence([(url, caption)])
            rules.combine_evidence(res["entry_evidence"], proof)
            for flag in caption_info["flags"]:
                if flag not in res["flags"]:
                    res["flags"].append(flag)
    elif match and match[1].lower() in INSTAGRAM_ACCOUNTS:
        res["title"] = caption.strip(' "”“')[:140]
        _describe(res, caption, [])
        _requirements_flags(res, [caption])
        res["entry_evidence"], _ = rules.entry_evidence([(url, caption)])
        res["confirmed"] = bool(res["active"] != "unknown" and res["ends"] and rules.CONTEST.search(caption) and
                                rules.SOCIAL_STEPS.search(caption))
        res["score"] = 85
    for label, pts in _red_flags(caption):
        if label not in res["flags"]:
            res["flags"].append(label)
            res["score"] -= pts
    if res["confirmed"]:
        res["good"].append(rules.INSTAGRAM)
        res["entry_effort"] = "instagram"
        res["entry_evidence"]["instagram"] = {
            "state": "required", "label": rules.INSTAGRAM,
            "url": url if caption else organizer["url_final"],
        }
    else:
        res["flags"].append(rules.INSTAGRAM_UNVERIFIED)
    return res


def _inspect_page(res, content, legal_links, summary=""):
    url = res["url_final"]
    text = content.get_text(" ", strip=True)[:200_000]
    campaign = bool(rules.CONTEST.search(" ".join((res["title"] or "", summary, text[:10_000]))))
    has_form, purchase, address, phone, form_fields = rules.form_requirements(content)
    term_documents, has_linked_terms = _linked_terms(content, url) if campaign else ([], False)
    terms = [copy for _, copy in term_documents]
    if campaign:
        res["entry_evidence"], res["entry_effort"] = rules.entry_evidence(
            [(url, text[:50_000]), *term_documents], has_form, form_fields,
        )
    _describe(res, text, terms, summary)
    countries = rules.eligible_countries([*terms, text[:50_000]])
    res["countries"] = sorted(countries) if countries else None
    links = " ".join(f"{a.get_text(' ', strip=True)} {a['href']}"
                     for a in content.find_all("a", href=True, limit=2000)).lower()[:200_000]
    contest_copy = " ".join([text, *terms])
    score = 55 if url.startswith("https://") else 50
    for pat, label, pts in GOOD_SIGNS:
        hay = f"{contest_copy.lower()} {links}" if label == "Terms and conditions" else f"{text.lower()} {links} {legal_links}"
        if re.search(pat, hay):
            score += pts
            res["good"].append(label)
    for label, pts in _red_flags(contest_copy):
        score -= pts
        res["flags"].append(label)
    for label in ("Terms and conditions", "Imprint"):
        if label not in res["good"]:
            res["flags"].append(f"No {label.lower()} found")
    if purchase:
        res["flags"].append(rules.PURCHASE)
    _requirements_flags(res, [text, *terms], address, phone)

    official = rules.established(url)
    if official:
        score += 10
        res["good"].append(rules.OFFICIAL)
    if res["ends"]:
        score += 5
    # Short participation instructions alone are common on shopping and directory pages.
    # An unrendered form on a smaller site does not establish which details it collects.
    terms_readable = not has_linked_terms or bool(terms)
    if not terms_readable:
        res["flags"].append(rules.NOT_CONFIRMED)
    # Advent calendars load each day's door and its form in the browser, so the static page rarely has a form.
    # They count when the organizer names itself and its privacy policy, has no red flags at all and the
    # calendar is still running.
    advent_calendar = (res["advent"] and url.startswith("https://") and res["active"] == "running" and
                       bool(res["ends"] or res["assumed_end"]) and {"Imprint", "Privacy policy"} <= set(res["good"]) and
                       not _red_flags(contest_copy))
    res["confirmed"] = campaign and terms_readable and res["active"] != "unknown" and (
        (has_form and {"Imprint", "Terms and conditions"} <= set(res["good"])) or
        (official and bool(rules.ENTRY_STEPS.search(text)) and bool(res["ends"])) or
        advent_calendar
    )
    if base_domain(res["domain"]) in DIRECTORIES:
        res["flags"].append(DIRECTORY_FLAG)
        res["confirmed"] = False
    if res["confirmed"] and res["advent"]:
        res["good"].append(ADVENT_GOOD)
        if "Terms and conditions" not in res["good"] and not has_form:
            # confirmed without rules or a form we could check: shown, but the script doesn't fill it on its own
            res["flags"].append(rules.NO_AUTOFILL)
    res["score"] = max(0, min(100, score))
    social_entry = official and campaign and terms_readable and res["active"] == "running" and bool(res["ends"]) and bool(
        re.search(r"instagram.{0,140}" + "(?:" + rules.SOCIAL_STEPS.pattern + ")", text, re.I) or
        re.search("(?:" + rules.SOCIAL_STEPS.pattern + ")" + r".{0,140}instagram", text, re.I))
    return has_form, social_entry


def _usable(analysis):
    return analysis["confirmed"] and analysis["active"] == "running" and not set(analysis["flags"]) & HARD_FLAGS


def _useful_rejection(analysis):
    return (analysis["confirmed"] or (analysis["active"] == "ended" and analysis["ends"]) or
            bool(set(analysis["flags"]) & {rules.PURCHASE, rules.INSTAGRAM_UNVERIFIED, rules.RISKY_DOMAIN}))


def _analyze(url, suggested, follow, seen, organizer=None):
    res = _result(url)
    rejected = None
    for target in suggested:
        if len(seen) >= 5:
            break
        inner = _analyze(target, (), follow, seen)
        inner["via"] = url
        if _usable(inner):
            return inner
        if not rejected and _useful_rejection(inner):
            rejected = inner
    if url in seen or len(seen) >= 6:
        return rejected or res
    seen.add(url)
    domain = base_domain(res["domain"])
    if rules.risky_domain(res["domain"]):
        res["flags"].append(rules.RISKY_DOMAIN)
        return res
    if post := instagram_post(url):
        return _instagram(post, organizer)
    if domain in SOCIAL:
        res["flags"].append(rules.INSTAGRAM_UNVERIFIED if domain == "instagram.com" else rules.NOT_CONFIRMED)
        return res
    if domain in DIRECTORIES:
        res["flags"].append(DIRECTORY_FLAG)

    try:
        r = net.get(url, headers=HEADERS, timeout=15)
        res.update(url_final=r.url, domain=urlparse(r.url).hostname)
        if rules.risky_domain(res["domain"]):
            res["flags"].append(rules.RISKY_DOMAIN)
            return res
        if base_domain(res["domain"]) in SOCIAL:
            if post := instagram_post(r.url):
                return _instagram(post, organizer)
            if base_domain(res["domain"]) == "instagram.com":
                res["flags"].append(rules.INSTAGRAM_UNVERIFIED)
            return rejected or res
        if r.status_code in (404, 410):
            res.update(active="ended")
            res["flags"].append("Page no longer exists")
            return res
        r.raise_for_status()
    except net.BlockedURL as e:
        res["flags"].append(f"Blocked: {e}")
        res["score"] = 0
        return rejected or res
    except Exception as e:  # noqa: BLE001
        res["flags"].append(f"Page unreachable ({type(e).__name__})")
        return rejected or res

    soup = BeautifulSoup(r.content, "html.parser")
    if soup.title:
        res["title"] = soup.title.get_text(" ", strip=True)[:200]
    # Keep legal links and their labels from the footer while excluding shop chrome from participation checks.
    legal_links = " ".join(f"{a.get_text(' ', strip=True)} {a['href']}"
                           for a in soup.find_all("a", href=True, limit=2000)).lower()[:200_000]
    summary = " ".join(m.get("content", "")[:500] for m in soup.find_all(
        "meta", attrs={"name": "description"}, limit=2) + soup.find_all("meta", property="og:description", limit=2))
    content = _page_content(soup)
    res["flags"].clear()
    has_form, social_entry = _inspect_page(res, content, legal_links, summary)

    restricted_entry = None
    if has_form and social_entry:
        posts = [target for target in _candidate_links(content, r.url) if instagram_post(target)]
        if len(posts) == 1:
            res["campaign_aliases"].extend(posts)
    if follow and not has_form and res["active"] != "ended":
        here = base_domain(res["domain"])
        community = here == MYDEALZ or here == "gewinnspielbob.de"
        if here == MYDEALZ:
            content = content.select_one("[data-t='thread-description'], .userHtml, article") or content
        targets = _candidate_links(content, r.url, community)
        for target in targets:
            if len(seen) >= 6:
                break
            context = None
            if social_entry and instagram_post(target):
                context = dict(res, confirmed=True)
            inner = _analyze(target, (), follow - 1, seen, context)
            if here not in DIRECTORIES:
                rules.combine_evidence(inner["entry_evidence"], res["entry_evidence"])
                if inner["entry_effort"] in (None, "form") and res["entry_effort"]:
                    inner["entry_effort"] = res["entry_effort"]
                if not inner["countries"] and res["countries"]:
                    inner["countries"] = res["countries"]
                if not inner["prize_kind"] and not inner["prize_mention"]:
                    for field in ("prize_kind", "prize_mention", "advertised_value", "category"):
                        inner[field] = res[field] or inner[field]
                same_site = base_domain(inner["domain"]) == here
                inherited = HARD_FLAGS if same_site else ENTRY_REQUIREMENTS
                requirements = res["flags"]
                if not rules.established(inner["url_final"]):
                    requirements = [*requirements, *(flag for flag in res["good"] if flag in ENTRY_REQUIREMENTS)]
                inner["flags"].extend(flag for flag in requirements
                                      if flag in inherited and flag not in inner["flags"])
                if rules.NOT_CONFIRMED in res["flags"]:
                    inner["confirmed"] = False
                if inner["url_final"] != res["url_final"]:
                    inner["organizer_url"] = res["url_final"]
                    if len(targets) == 1 and inner["confirmed"] and res["ends"] and res["prize_kind"]:
                        inner["campaign_aliases"].append(res["url_final"])
                if not restricted_entry and set(inner["flags"]) & ENTRY_REQUIREMENTS:
                    restricted_entry = inner
            inner["via"] = r.url
            inner["answer"] = res["answer"] or inner["answer"]
            if _usable(inner):
                return inner
            if not rejected and _useful_rejection(inner):
                rejected = inner
    return restricted_entry or (res if _usable(res) else rejected or res)


def analyze(url, follow=True, suggested=()):
    res = _analyze(url, suggested, 2 if follow else 0, set())
    if not res["confirmed"] and res["active"] != "ended" and not set(res["flags"]) & HARD_FLAGS:
        if rules.NOT_CONFIRMED not in res["flags"]:
            res["flags"].append(rules.NOT_CONFIRMED)
        res["score"] = min(res["score"], 45)
    if set(res["flags"]) & HARD_FLAGS:
        res["score"] = min(res["score"], 20)
    res["ends_assumed"] = bool(not res["ends"] and res.get("assumed_end"))
    if res["ends_assumed"]:
        res["ends"] = res["assumed_end"]
        if ADVENT_ASSUMED_END not in res["good"]:
            res["good"].append(ADVENT_ASSUMED_END)
    findings = set(res["flags"] + res["good"])
    for key in rules.CHECKS:
        if rules.CHECK_LABELS[key][0] in findings and res["entry_evidence"].get(key, {}).get("state") != "required":
            res["entry_evidence"].pop(key, None)
    res["score"] = max(0, res["score"])
    return res


def _classification(analysis, title, cfg, manual):
    category = analysis["category"] or detect_category(title, "")
    if not analysis["category"] and prizes.VOUCHER.search(title):
        category = "vouchers"
    analysis["category"] = category
    kind = analysis["prize_kind"] or prizes.describe(title)[0]
    if category == "vouchers":
        analysis["prize_kind"] = kind = None
    blocked = [w for w in (cfg.get("blocked_words") or []) if w and w.lower() in title.lower()]
    likes = store.get_setting("interests", []) or []
    dislikes = store.get_setting("dislikes", []) or []
    disliked = prizes.preference(category, kind, likes, dislikes) < 0
    flags = list(analysis["flags"])
    home = rules.home_country(cfg)
    if home and analysis.get("countries") and home not in analysis["countries"] and rules.NOT_ELIGIBLE not in flags:
        flags.append(rules.NOT_ELIGIBLE)
    site = rules.SITE_COUNTRIES.get((analysis.get("domain") or "").rstrip(".").rsplit(".", 1)[-1].lower())
    if home and site and site != home and not analysis.get("countries") and rules.FOREIGN_SITE not in flags:
        # e.g. a .ch calendar with prizes in CHF: often only for residents there, but the rules didn't say
        flags.append(rules.FOREIGN_SITE)
    if blocked:
        flags.append("Blocked word: " + ", ".join(blocked))
    if disliked:
        flags.append("Not interested: " + INTERESTS[kind if kind in dislikes else category])
    if analysis["active"] == "ended":
        status = "expired"
    elif set(flags) & HARD_FLAGS or (not manual and (
            not analysis["confirmed"] or blocked or disliked or analysis["score"] < int(cfg.get("min_score", 60)))):
        status = "filtered"
    else:
        status = "new"
    return status, category, json.dumps(flags, ensure_ascii=False)


def _legacy_mydealz(row):
    return (row["status"] == "filtered" and not row["discovery_version"] and
            base_domain(row["domain"]) == MYDEALZ and base_domain(urlparse(row["url"]).hostname) == MYDEALZ)


def _retry_source(row, suggested):
    if row["status"] != "filtered" or (row["checked_at"] or 0) >= time.time() - 20 * 3600:
        return False
    if suggested and _legacy_mydealz(row):
        return True
    return (base_domain(row["source"]) not in DIRECTORIES and rules.NOT_CONFIRMED in row["flags"] and
            (row["found_at"] or 0) > time.time() - 31 * 86400 and
            any(urlparse(source["url"]).hostname == row["source"] for source in BUILTIN_SOURCES))


def _campaign_keys(url, analysis):
    return {campaigns.key(link) for link in (url, analysis["url_final"], *analysis["campaign_aliases"])}


def _discovery_details(analysis, title):
    kind = None if analysis["category"] == "vouchers" else analysis["prize_kind"] or prizes.describe(title)[0]
    return (kind, analysis["prize_mention"], analysis["advertised_value"],
            json.dumps(analysis["entry_evidence"], ensure_ascii=False), analysis["entry_effort"])


def _better_entry(row, analysis, status):
    if row["entered_at"] is not None or status != "new" or not _usable(analysis):
        return False
    flags = set(row["flags"])
    if row["status"] == "filtered":
        unresolved = {rules.INSTAGRAM_UNVERIFIED, rules.NOT_CONFIRMED}
        return bool(flags & unresolved) and not (flags & (HARD_FLAGS - unresolved)) and not any(
            flag.startswith(("Blocked word:", "Not interested:")) for flag in flags
        )
    return (row["status"] == "new" and row["entry_effort"] == "instagram" and
            analysis["entry_effort"] == "form" and rules.established(analysis["url_final"]))


# Tickets from before 1.7.0 got "daily" from a calendar mention alone, so it's set again once; after that a daily
# mark is kept. A mark you set yourself ("Mark as daily" / "Not a daily giveaway") always wins.
DAILY_SQL = "COALESCE(daily_manual, CASE WHEN discovery_version < 4 THEN ? ELSE MAX(daily, ?) END)"


def _respect_stored_end(row, a):
    """An assumed 24 December never ends a giveaway whose stored closing date is still ahead."""
    if (a.get("active") == "ended" and a.get("ended_by") == "assumed" and row["ends"] and
            row["ends"] >= date.today().isoformat()):
        a["active"] = "running"
    return a


def _merged_end(row, a, final):
    """A stated closing date wins; an assumed one (advent calendars) never replaces a stored date."""
    if a["ends"] and not a.get("ends_assumed"):
        return a["ends"]
    return (row["ends"] if final == row["url_final"] and row["ends"] else None) or a["ends"]


def _countries_json(a):
    return json.dumps(a["countries"]) if a.get("countries") else None


def _replace_analysis(row, a, cfg, extra_keys=()):
    _respect_stored_end(row, a)
    title = a["title"] or row["title"]
    status, category, flags = _classification(a, title, cfg, row["source"] == "manual")
    final = a["url_final"]
    keys = _campaign_keys(row["url"], a) | set(extra_keys)
    with store.transaction() as conn:
        if not conn.execute("SELECT 1 FROM giveaways WHERE id=? AND status=? AND checked_at IS ? AND duplicate_of IS NULL",
                            (row["id"], row["status"], row["checked_at"])).fetchone():
            return row["id"], False
        other = store.campaign_match(conn, keys, except_id=row["id"])
        while other and _better_entry(store._row(other), a, status):
            conn.execute("UPDATE giveaways SET duplicate_of=? WHERE id=?", (row["id"], other["id"]))
            store.move_campaign_links(conn, other["id"], row["id"])
            other = store.campaign_match(conn, keys, except_id=row["id"])
        if other:
            moved = conn.execute("UPDATE giveaways SET duplicate_of=?,checked_at=? WHERE id=? AND status=? "
                                 "AND checked_at IS ? AND entered_at IS NULL AND duplicate_of IS NULL",
                                 (other["id"], time.time(), row["id"], row["status"], row["checked_at"]))
            if moved.rowcount:
                store.move_campaign_links(conn, row["id"], other["id"])
                store.link_campaign(conn, keys, other["id"])
            return other["id"], False
        ends = _merged_end(row, a, final)
        good = [label for label in a["good"] if label != ADVENT_ASSUMED_END or ends == a["assumed_end"]]
        updated = conn.execute(
            "UPDATE giveaways SET url_final=?,domain=?,title=?,ends=?,score=?,flags=?,good=?,status=?,active=?,"
            f"checked_at=?,daily={DAILY_SQL},advent=?,countries=?,"
            "category=?,prizes=?,answer=COALESCE(?,answer),organizer_url=?,discovery_version=?,"
            "prize_kind=?,prize_mention=?,advertised_value=?,entry_evidence=?,entry_effort=? "
            "WHERE id=? AND status=? AND checked_at IS ? AND duplicate_of IS NULL",
            (final, a["domain"], title, ends,
             a["score"], flags, json.dumps(good, ensure_ascii=False), status, a["active"], time.time(), int(a["daily"]),
             int(a["daily"]), int(a["advent"]), _countries_json(a), category, a["prizes"], a["answer"], a["organizer_url"], DISCOVERY_VERSION,
             *_discovery_details(a, title), row["id"], row["status"], row["checked_at"]),
        )
        if updated.rowcount:
            store.link_campaign(conn, keys, row["id"])
    return row["id"], bool(updated.rowcount and status == "new")


def add(url, title=None, source="manual", cfg=None, manual=False, answer=None, suggested=()):
    cfg = cfg or {}
    try:
        url = unwrap((url or "").strip())
        if not net.is_http(url):
            return None, False
    except ValueError:
        return None, False
    existing = store.find_campaign(url)
    if existing and not _retry_source(existing, suggested):
        return existing["id"], False

    a = analyze(url, suggested=suggested)
    if existing:
        if a["active"] == "unknown" and not set(a["flags"]) & (HARD_FLAGS - {DIRECTORY_FLAG}):
            store.x("UPDATE giveaways SET checked_at=? WHERE id=? AND status=? AND checked_at IS ?",
                    (time.time(), existing["id"], existing["status"], existing["checked_at"]))
            return existing["id"], False
        return _replace_analysis(existing, a, cfg)
    if source and base_domain(source) == MYDEALZ and a["confirmed"]:
        title = a["title"] or title
    title = (title or a["title"] or a["domain"] or url)[:200]
    status, category, flags = _classification(a, title, cfg, manual)
    # Let an older mydealz fallback be retried if the RSS feed later supplies the organizer link.
    version = 0 if base_domain(a["domain"]) == MYDEALZ else DISCOVERY_VERSION
    keys = _campaign_keys(url, a)
    with store.transaction() as conn:
        other = store.campaign_match(conn, keys)
        promote = other and _better_entry(store._row(other), a, status)
        if other:
            if not promote:
                store.link_campaign(conn, keys, other["id"])
        else:
            gid = conn.execute(
                "INSERT INTO giveaways(url,url_final,title,source,domain,ends,score,flags,good,status,found_at,"
                "active,checked_at,daily,advent,countries,category,prizes,answer,organizer_url,discovery_version,prize_kind,"
                "prize_mention,advertised_value,entry_evidence,entry_effort) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (url, a["url_final"], title, source, a["domain"], a["ends"], a["score"], flags,
                 json.dumps(a["good"], ensure_ascii=False), status, time.time(), a["active"], time.time(),
                 int(a["daily"]), int(a["advent"]), _countries_json(a), category, a["prizes"], answer or a["answer"], a["organizer_url"], version,
                 *_discovery_details(a, title)),
            ).lastrowid
            store.link_campaign(conn, keys, gid)
    if other:
        if promote:
            gid, ready = _replace_analysis(store._row(other), a, cfg, extra_keys=keys)
            return gid, ready and other["status"] == "filtered"
        return other["id"], False
    return gid, status == "new"


def refilter_directories():
    """Filter known directory and .gratis domains already in the New list."""
    moved = 0
    for g in store.q("SELECT id, domain, flags FROM giveaways WHERE status='new' AND duplicate_of IS NULL"):
        flag = None
        if base_domain(g["domain"]) in DIRECTORIES:
            flag = DIRECTORY_FLAG
        elif rules.risky_domain(g["domain"]):
            flag = rules.RISKY_DOMAIN
        if flag:
            flags = g["flags"]
            store.x("UPDATE giveaways SET status='filtered', score=MIN(score, 20), flags=? WHERE id=? AND status='new'",
                    (json.dumps(flags + ([flag] if flag not in flags else []), ensure_ascii=False), g["id"]))
            moved += 1
    return moved


def apply_eligibility(cfg):
    """Re-sort New and Filtered tickets after the country in your details changed (or was set)."""
    home = rules.home_country(cfg)
    min_score = int(cfg.get("min_score", 60))
    changed = 0
    with store.transaction() as conn:
        rows = [store._row(r) for r in conn.execute(
            "SELECT id,status,score,active,flags,countries,domain FROM giveaways WHERE status IN ('new','filtered') "
            "AND duplicate_of IS NULL")]
        for g in rows:
            try:
                countries = json.loads(g["countries"] or "null") or []
            except ValueError:
                countries = []
            had = rules.NOT_ELIGIBLE in g["flags"]
            should = bool(home and countries and home not in countries)
            site = rules.SITE_COUNTRIES.get((g["domain"] or "").rstrip(".").rsplit(".", 1)[-1].lower())
            abroad = bool(home and site and site != home and not countries)
            flags = [f for f in g["flags"] if f not in (rules.NOT_ELIGIBLE, rules.FOREIGN_SITE)]
            flags += ([rules.NOT_ELIGIBLE] if should else []) + ([rules.FOREIGN_SITE] if abroad else [])
            if had == should:
                if flags != g["flags"]:
                    conn.execute("UPDATE giveaways SET flags=? WHERE id=?", (json.dumps(flags, ensure_ascii=False), g["id"]))
                    changed += 1
                continue
            status = g["status"]
            if should and status == "new":
                status = "filtered"
            elif not should and status == "filtered" and (g["score"] or 0) >= min_score and g["active"] != "ended" and not (
                    set(flags) & (HARD_FLAGS | {rules.NOT_CONFIRMED}) or
                    any(f.startswith(("Blocked word:", "Not interested:")) for f in flags)):
                status = "new"
            conn.execute("UPDATE giveaways SET status=?, flags=? WHERE id=?",
                         (status, json.dumps(flags, ensure_ascii=False), g["id"]))
            changed += 1
    return changed


def recheck(limit=40, max_age_h=20, cfg=None):
    """Refresh participation checks on New tickets and check whether entered giveaways have ended."""
    rows = store.q(
        "SELECT * FROM giveaways WHERE status IN ('new','entered') AND active != 'ended' AND duplicate_of IS NULL "
        "AND (checked_at IS NULL OR checked_at < ? OR (status='new' AND discovery_version < ?)) "
        "ORDER BY checked_at LIMIT ?",
        (time.time() - max_age_h * 3600, DISCOVERY_VERSION, limit))
    ended = 0
    for g in rows:
        try:
            url = g["organizer_url"] or g["url_final"] or g["url"]
            a = analyze(url, follow=g["status"] == "new" or bool(g["organizer_url"]))
        except Exception:  # noqa: BLE001
            log.exception("Couldn't re-check giveaway %s", g["id"])
            a = {"active": "unknown", "flags": []}
        _respect_stored_end(g, a)
        unverified_legacy = (not g["discovery_version"] and g["source"] != "manual" and
                             rules.NOT_CONFIRMED in a["flags"])
        if g["status"] == "new" and (a["active"] != "unknown" or set(a["flags"]) & HARD_FLAGS or unverified_legacy):
            _replace_analysis(g, a, cfg or {})
        elif a["active"] != "unknown":
            store.x("UPDATE giveaways SET active=?, ends=CASE WHEN ? THEN COALESCE(ends, ?) ELSE COALESCE(?, ends) END, "
                    f"checked_at=?, daily={DAILY_SQL}, advent=CASE WHEN discovery_version < 4 THEN ? ELSE MAX(advent, ?) END, "
                    "discovery_version=? WHERE id=? AND status=? AND checked_at IS ?",
                    (a["active"], int(a.get("ends_assumed", False)), a["ends"], a["ends"], time.time(), int(a["daily"]),
                     int(a["daily"]), int(a.get("advent", False)), int(a.get("advent", False)), DISCOVERY_VERSION,
                     g["id"], g["status"], g["checked_at"]))
        else:
            # page didn't load: try again later, and keep the version so the one-time daily update still happens
            store.x("UPDATE giveaways SET checked_at=? WHERE id=? AND status=? AND checked_at IS ?",
                    (time.time(), g["id"], g["status"], g["checked_at"]))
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


# Each built-in source can be switched off in Setup.
BUILTIN_SOURCES = [
    {"key": "supergewinne", "label": "Supergewinne.de", "url": "https://www.supergewinne.de/rss/neue-gewinnspiele.php",
     "note": "Directory, about 15 new giveaways a day"},
    {"key": "gewinnspielverzeichnis", "label": "Gewinnspielverzeichnis.de",
     "url": "https://www.gewinnspielverzeichnis.de/", "note": "Directory page, often with quiz answers"},
    {"key": "mydealz", "label": "mydealz Gewinnspiele", "url": "https://www.mydealz.de/rss/gruppe/gewinnspiele",
     "note": "Community tips with organizer links"},
    {"key": "alternate", "label": "ALTERNATE Gewinnspiele", "url": "https://www.alternate.de/Angebote?active=lottery",
     "note": "Official retailer giveaway listings"},
    {"key": "alternate_advent", "label": "ALTERNATE Adventskalender", "url": "https://www.alternate.de/Adventskalender",
     "note": "Seasonal retailer giveaways", "season": (11, 12)},
    {"key": "advent_directory", "label": "Adventskalender-Gewinnspiele.de",
     "url": "https://www.adventskalender-gewinnspiele.de/",
     "note": "Advent calendars from publishers and shops", "season": (11, 12)},
    {"key": "gewinnspielbob_advent", "label": "Gewinnspielbob Adventskalender",
     "url": "https://gewinnspielbob.de/?s=Adventskalender&feed=rss2",
     "note": "Advent calendars and Christmas giveaways", "season": (11, 12)},
    {"key": "mediamarkt", "label": "MediaMarkt Gewinnspiele",
     "url": "https://www.mediamarkt.de/de/content/themen-specials/gewinnspiele-media-markt",
     "note": "Official retailer giveaway listings"},
    {"key": "caseking", "label": "Caseking Blog", "url": "https://www.caseking.de/blog/feed/",
     "note": "Retailer announcements about hardware giveaways", "contest_posts": True},
    {"key": "hardwareluxx", "label": "Hardwareluxx Gewinnspiele",
     "url": "https://www.hardwareluxx.de/index.php/tags/gewinnspiel.html", "note": "Hardware giveaways and advent calendar"},
    {"key": "kaufland", "label": "Kaufland Gewinnspiele", "url": "https://filiale.kaufland.de/highlights/gewinnspiele.html",
     "note": "Retailer listings for household, leisure and other prizes"},
    {"key": "lidl", "label": "Lidl Gewinnspiele", "url": "https://www.lidl.de/c/lidl-gewinnspiele/s10019702",
     "note": "Retailer listings for seasonal prizes"},
    # Google News search feeds were left out on purpose: their links are opaque Google redirects that
    # can only be resolved through an internal Google API, so the add-on couldn't check the real page.
]
MAX_NEW_PER_RUN = 80          # keeps each run short and gentle on the sites
LISTING_LINK = re.compile(r"gewinnspiel|verlosung|gewinnen|giveaway|adventskalender|lottery\.xhtml\?key=|/adc/[\w-]+", re.I)


class SourceEntry(NamedTuple):
    link: str
    title: str
    answer: str | None = None
    suggested: tuple = ()


def in_season(source, today=None):
    """Seasonal sources (advent calendars) are only searched in their months."""
    season = source.get("season")
    return not season or (today or date.today()).month in season


def active_sources(cfg, today=None):
    off = set(store.get_setting("sources_off", []) or [])
    builtin_on = cfg.get("builtin_sources", True) is not False
    urls = [s["url"] for s in BUILTIN_SOURCES if builtin_on and s["key"] not in off and in_season(s, today)]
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


# Paid placements on directories: lead generation (your data is the product) and shop ads
AD_LABEL = re.compile(r"\[\s*(?:werbung|anzeige|ad)\s*\]|\(\s*(?:werbung|anzeige)\s*\)|\b(?:werbung|anzeige|sponsored)\s*$", re.I)
AD_NETWORKS = {"adsplash.de", "amzn.to", "ebay.us"}


def listing_links(html, page_url, limit=40):
    """Giveaway links on a directory page without a feed. Returns [(link, title, answer hint)]."""
    soup = BeautifulSoup(html, "html.parser")
    content = _page_content(soup)
    out = _listing_links(content, page_url, limit)
    if len(out) < 3 and content is not soup:
        # the main heading sits in a small intro box on some directories – use the whole page instead
        out = _listing_links(soup, page_url, limit)
    return out


def _listing_links(content, page_url, limit):
    out, seen = [], set()
    for a in content.find_all("a", href=True):
        img = a.find("img")
        txt = a.get_text(" ", strip=True) or a.get("aria-label") or (img.get("alt", "") if img else "")
        try:
            href = unwrap(urljoin(page_url, a["href"])).split("#")[0]
            if not net.is_http(href):
                continue
        except ValueError:
            continue
        if not txt or href.rstrip("/") == page_url.rstrip("/") or href in seen:
            continue
        if base_domain(urlparse(href).hostname) in AD_NETWORKS:
            seen.add(href)
            continue
        if not LISTING_LINK.search(txt + " " + urlparse(href).path + "?" + urlparse(href).query):
            continue
        if re.search(r"/(?:impressum|datenschutz|kontakt|agb|login|register|newsletter|kategorie|category|tags?|page|"
                     r"lotteryOverview)(?:[/.?]|$)", urlparse(href).path, re.I) or (
                         base_domain(urlparse(href).hostname) in SOCIAL and not instagram_post(href)):
            continue
        block = _entry_block(a).get_text(" ", strip=True)[:600]
        title = txt
        if GENERIC_LINK_TEXT.match(txt) or len(txt) < 12:
            head = re.split(r"\s(?:Einsendeschluss|Teilnahmeschluss|Preis:|Lösung)", block)[0].strip()
            title = head[:120] or a.get("title") or txt
        seen.add(href)
        if AD_LABEL.search(title):
            continue
        out.append((href, title[:200], answer_hint(block)))
        if len(out) >= limit:
            break
    return out


def read_source(url):
    """Entries from a feed or a listing."""
    resp = net.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    source = next((s for s in BUILTIN_SOURCES if s["url"] == url), {})
    parsed = feedparser.parse(resp.content)
    if parsed.entries:
        entries = []
        for item in parsed.entries[:50]:
            link = item.get("link")
            try:
                if not net.is_http(link):
                    continue
            except ValueError:
                continue
            title = BeautifulSoup(item.get("title", ""), "html.parser").get_text(" ", strip=True)
            if source.get("contest_posts") and not rules.CONTEST.search(title):
                continue
            suggested = ()
            if source.get("key") == "mydealz" or base_domain(urlparse(resp.url).hostname) == "gewinnspielbob.de":
                body = " ".join([item.get("summary") or "", *(part["value"] for part in item.get("content", []))])
                description = BeautifulSoup(body, "html.parser")
                suggested = tuple(_candidate_links(description, link, community=True))
            entries.append(SourceEntry(link, title, suggested=suggested))
        return entries, "feed"
    return [SourceEntry(*entry) for entry in listing_links(resp.content, resp.url)], "page"


def run(cfg):
    refilter_directories()
    apply_eligibility(cfg)
    sources = active_sources(cfg)
    if not sources:
        return {"note": "No sources switched on", **recheck(cfg=cfg)}
    found = new = analysed = 0
    groups = []
    observations = {}
    likes = store.get_setting("interests", []) or []
    dislikes = store.get_setting("dislikes", []) or []

    def rank(entry):
        category = detect_category(entry.title, "")
        if prizes.VOUCHER.search(entry.title):
            category = "vouchers"
        kind, _, _ = prizes.describe(entry.title)
        return (prizes.preference(category, kind, likes, dislikes), prizes.priority(category, kind))

    # Give each source a turn in the search budget, with organizer sources first.
    directories = {s["url"] for s in BUILTIN_SOURCES if base_domain(urlparse(s["url"]).hostname) in DIRECTORIES}
    sources.sort(key=lambda src: src in directories)
    for src in sources:
        try:
            entries, _kind = read_source(src)
        except Exception as e:  # noqa: BLE001
            log.warning("Source %s failed: %s", src, e)
            store.record_source_scan(src, error=type(e).__name__)
            continue
        store.record_source_scan(src, entries=len(entries))
        entries.sort(key=rank, reverse=True)
        groups.append([(src, entry) for entry in entries])
    for group in zip_longest(*groups):
        for item in filter(None, group):
            if analysed >= MAX_NEW_PER_RUN:
                break
            src, entry = item
            source = urlparse(src).hostname
            try:
                link = unwrap(entry.link)
                existing = store.find_campaign(link)
                if existing and not _retry_source(existing, entry.suggested):
                    observations.setdefault((src, existing["id"]), False)
                    continue
                analysed += 1
                gid, is_new = add(link, entry.title, source=source, cfg=cfg, answer=entry.answer,
                                  suggested=entry.suggested)
            except Exception:  # noqa: BLE001
                log.exception("Couldn't check an entry from %s", source)
                continue
            if gid:
                observations[(src, gid)] = is_new or observations.get((src, gid), False)
                found += 1
            if is_new:
                new += 1
            time.sleep(1)  # be gentle with the sites
        if analysed >= MAX_NEW_PER_RUN:
            break
    log.info("Search done: %s checked, %s new", found, new)
    store.record_source_giveaways(observations, int(cfg.get("min_score", 60)), HARD_FLAGS | {rules.NOT_CONFIRMED})
    return {"checked": found, "new": new, **recheck(cfg=cfg)}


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
