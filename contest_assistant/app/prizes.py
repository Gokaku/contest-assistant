"""Prize details and priorities shared by discovery and the New list."""
import re
from math import log2


# Labels, title/description patterns, and default order for specific prize types.
KINDS = {
    "graphics": ("Graphics cards", r"grafikkarte|graphics card|\b(?:gpu|geforce|radeon|rtx)\b", 30),
    "computers": ("PCs & laptops", r"gaming[- ]?pc|komplett[- ]?pc|desktop[- ]?pc|computer|laptop|notebook|macbook", 30),
    "storage": ("Storage & PC parts", r"\b(?:ssd|nvme|cpu|ram|ryzen)\b|arbeitsspeicher|prozessor|mainboard|motherboard|netzteil", 24),
    "displays": ("Monitors & TVs", r"monitor|bildschirm|fernseher|\b(?:oled|smart[- ]?tv)\b", 28),
    "devices": ("Phones, tablets & watches", r"smartphone|iphone|samsung galaxy|\bhandy\b|tablet|ipad|smartwatch", 28),
    "consoles": ("Consoles & audio", r"spielkonsole|playstation|xbox|nintendo switch|steam deck|kopfhörer|headphones|soundbar", 25),
    "appliances": ("Appliances & kitchen equipment", r"saugroboter|staubsauger|kaffeevollautomat|kaffeemaschine|"
                   r"küchenmaschine|thermomix|cookit|airfryer|heißluftfritteuse|waschmaschine|geschirrspüler|grill", 30),
    "bicycles": ("Bicycles & e-bikes", r"e[- ]?bike|fahrrad|mountainbike|lastenrad|gravel[- ]?bike|rennrad|pedelec", 30),
    "equipment": ("Tools, garden & outdoor equipment", r"akku[- ]?schrauber|bohrmaschine|werkzeug|mäher|rasenroboter|"
                  r"hochdruckreiniger|mähroboter|kettensäge|schlafsack|camping|\bzelt\b|kajak|sup[- ]?board|"
                  r"wanderrucksack|outdoor[- ]?ausrüstung|powerstation|solarpanel", 29),
    "cameras": ("Cameras & drones", r"kamera|camera|gopro|drohne|drone|objektiv", 27),
    "collectibles": ("Models & building sets", r"\blego\b|modellbau|sammlerstück|sammelkarten", 18),
    "books": ("Books & magazines", r"\b(?:buch|bücher|bücherset|bücherpaket|buchpaket|roman|romane|krimiroman|"
              r"kochbuch|kinderbuch|sachbuch|jugendbuch|hörbuch|books?|zeitschrift)\b", 0),
}
PATTERNS = {key: re.compile(kind[1], re.I) for key, kind in KINDS.items()}
EURO_AMOUNT = r"\d+(?:(?:[.,]\d+|[\u00a0\u202f ]\d{3}))*"
VALUE = re.compile(
    r"(?:\b(?:im|mit einem|mit dem) wert von|\bworth|\bgewinnwert\s*[:=])\s*"
    rf"(?:(?:€|EUR\b)\s*(?P<prefix>{EURO_AMOUNT})|(?P<suffix>{EURO_AMOUNT})\s*(?:€|eur\b|euro\b))", re.I,
)
EURO_GROUPS = re.compile(r"\d+|\d{1,3}(?P<separator>[., ])\d{3}(?:(?P=separator)\d{3})*")
PRIZE_LINE = re.compile(
    r"(?:\b(?:hauptgewinn|sachpreis|gewinne?|zu gewinnen|die preise)\s*[:–-]|"
    r"\b(?:wir verlosen|gewinne|win)\s+)(?P<name>(?:[^.!?\n]|\.(?=\d)){4,125})", re.I,
)
VOUCHER = re.compile(r"gutschein|voucher|gift ?card", re.I)
DEFAULT_ORDER = {"tech": 22, "mobility": 25, "household": 22, "outdoor": 21, "tools": 24, "family": 12,
                 "beauty": 10, "fashion": 10, "travel": 12, "food": 8, "cash": 10, "tickets": 6,
                 "vouchers": 4, "books": 0}
FEEDBACK = {
    "prize": "Prize doesn’t interest me",
    "effort": "Too much effort",
    "instagram": "Instagram entry",
}


def describe(title, text=""):
    """Return a grounded prize mention, specific type and an organizer-stated value, if available."""
    title = title or ""
    text = (text or "")[:12_000]
    mentions = [m["name"].strip(" –:") for m in PRIZE_LINE.finditer(text)]
    mention = next((name for name in mentions if any(rx.search(name) for rx in PATTERNS.values())
                    or VOUCHER.search(name)), None)
    sample = mention or title
    # A voucher for a laptop still has the voucher as the prize.
    kind = None if VOUCHER.search(sample) else next((key for key, rx in PATTERNS.items() if rx.search(sample)), None)
    if mention and mention.casefold() in title.casefold():
        mention = None

    values = set()
    for line in (title, *mentions):
        for value in VALUE.finditer(line):
            amount = re.sub(r"\s", " ", value["prefix"] or value["suffix"])
            fractional = re.search(r"[.,](\d{2})$", amount)
            whole = amount[:fractional.start()] if fractional else amount
            digits = re.sub(r"[., ]", "", whole)
            if len(digits) > 7 or not EURO_GROUPS.fullmatch(whole):
                continue
            euros = int(digits) + (int(fractional[1]) / 100 if fractional else 0)
            if 0 < euros <= 1_000_000:
                values.add(euros)
    return kind, mention, next(iter(values)) if len(values) == 1 else None


def preference(category, kind, likes, dislikes):
    """More specific prize preferences take precedence over general categories."""
    for key in (kind, category):
        if key in dislikes:
            return -1
        if key in likes:
            return 1
    return 0


def priority(category, kind, value=None, effort=None, learned=None):
    base = KINDS[kind][2] if kind in KINDS else DEFAULT_ORDER.get(category, 9)
    value_bonus = min(16, 2 * log2(1 + value / 25)) if value and value > 0 else 0
    matching = (("prize", kind or category), ("effort", effort), ("instagram", effort))
    penalty = sum(min(24, 8 * n) for key in matching if key[1]
                  and (n := (learned or {}).get(key, 0)) >= 2)
    return base + value_bonus - penalty


# --- recommendation: good, big and likely prizes first ------------------------------------------
EFFORT_POINTS = {"form": 3, None: 0, "quiz": -3, "account": -6, "newsletter": -8, "instagram": -8}
from entry_rules import FOREIGN_SITE, OFFICIAL as OFFICIAL_LABEL  # noqa: E402
SORTS = ("recommended", "ending", "value", "newest")


def recommendation(g, likes=(), dislikes=(), learned=None, today=None):
    """A 0–100 score and the reasons for it: prize size and type, your interests, how many winners,
    daily chances, how legit the page looks, how much effort entering takes and whether it ends soon."""
    from datetime import date

    kind, category = g.get("prize_kind"), g.get("category")
    value = g.get("advertised_value") or 0
    effort = g.get("entry_effort")
    reasons = []
    prize = priority(category, kind, value, effort, learned)
    points = 50 * max(0.0, min(prize, 46)) / 46
    if value >= 500 or (KINDS.get(kind, (None, None, 0))[2] >= 27 and not VOUCHER.search(g.get("title") or "")):
        reasons.append("Big prize")
    pref = preference(category, kind, likes, dislikes)
    if pref > 0:
        points += 20
        reasons.append("Your interest")
    elif pref < 0:
        points -= 30
    winners = g.get("prizes") or 1
    if winners > 1:
        points += min(10, 4 * log2(winners))
        if winners >= 10:
            reasons.append(f"{winners} winners")
    if g.get("advent"):
        points += 6
        reasons.append("A chance every day")
    elif g.get("daily"):
        points += 6
        reasons.append("Enter every day")
    points += 15 * max(0, min(40, (g.get("score") or 0) - 60)) / 40
    points += EFFORT_POINTS.get(effort, 0)
    if effort == "form":
        reasons.append("Simple form")
    if OFFICIAL_LABEL in (g.get("good") or []):
        points += 5
        reasons.append("Established retailer")
    if FOREIGN_SITE in (g.get("flags") or []):
        points -= 20
    ends = g.get("ends")
    if ends:
        try:
            left = (date.fromisoformat(ends) - (today or date.today())).days
        except ValueError:
            left = None
        if left is not None and 0 <= left <= 3:
            points += 5
            reasons.append("Ends soon")
    return max(0, min(100, round(points))), reasons


def sort_key(sort):
    """Order for the New list. Ties fall back to the recommendation, then to the oldest ticket first."""
    if sort == "ending":
        return lambda g: (g["ends"] or "9999-12-31", -g["recommend"], g["id"])
    if sort == "value":
        return lambda g: (-(g["advertised_value"] or 0), -g["recommend"], g["id"])
    if sort == "newest":
        return lambda g: (-(g["found_at"] or 0), g["id"])
    return lambda g: (-g["recommend"], g["ends"] or "9999-12-31", g["id"])
