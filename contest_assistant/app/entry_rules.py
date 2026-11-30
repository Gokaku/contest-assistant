"""Participation requirements on organizer pages and in their rules."""
import re
from urllib.parse import urlparse


# Exact HTTPS hosts where required contact details are allowed. Add hosts deliberately.
ESTABLISHED_SITES = {"alternate.de", "caseking.de", "mediamarkt.de", "saturn.de", "notebooksbilliger.de"}
OFFICIAL = "Established retailer"
PURCHASE = "Purchase required before entry"
ADDRESS = "Postal address required to enter"
PHONE = "Phone number required to enter"
RISKY_DOMAIN = "Suspicious .gratis domain"
NOT_CONFIRMED = "Could not verify an active giveaway and its entry requirements"
INSTAGRAM_UNVERIFIED = "Instagram giveaway could not be verified"
INSTAGRAM = "Enter manually on Instagram"

PURCHASE_RE = re.compile(
    r"\b(kaufzwang|kaufpflicht|purchase required|proof of purchase)\b"
    r"|(?:kauf|bestellung|mindestbestellwert|mindestumsatz|purchase).{0,50}(?:voraussetzung|erforderlich|notwendig|required)"
    r"|(?:voraussetzung|erforderlich|notwendig).{0,50}(?:\b(?:kauf|bestellung)\b)"
    r"|(?:teilnahme|teilnehmen).{0,60}(?:nur (?:mit|nach|bei) (?:einem |einer )?(?:kauf|bestellung|einkauf))"
    r"|(?:kaufbeleg|kassenbon|kaufnachweis|quittung|bestellnummer|rechnung).{0,40}"
    r"(?:hochladen|einreichen|eingeben|angeben|vorlegen|upload)"
    r"|(?:lade[n]?|upload|gib|geben).{0,45}(?:kaufbeleg|kassenbon|kaufnachweis|bestellnummer|proof of purchase)"
    r"|(?:gekauftes?|erworbenes?).{0,35}(?:produkt|artikel).{0,20}bewerten"
    r"|(?:du hast|sie haben).{0,45}(?:produkt|artikel).{0,40}gekauft\?.{0,70}(?:chance|gewinn|teilnahm)"
    r"|(?:für die teilnahme|um teilzunehmen|so (?:nimmst du teil|geht.s)).{0,90}"
    r"(?:produkte? kaufen|artikel kaufen|einkaufen|kaufen sie|kaufe? (?:ein|\d))"
    r"|kauf(?:e|en sie).{0,70}(?:und (?:gewinne|nimm teil)|im aktionszeitraum)"
    r"|wer.{0,70}\b(?:kauft|bestellt)\b.{0,45}(?:nimmt.{0,30}teil|kann.{0,30}teilnehmen)"
    r"|(?:customers|entrants) who (?:purchase|buy)|(?:must|have to) (?:buy|purchase)",
    re.I,
)
NO_PURCHASE_RE = re.compile(
    r"\b(?:kein(?:e|en)?|ohne|no)\s+(?:einen?\s+)?(?:kauf(?:zwang|pflicht)?|bestellung|purchase)"
    r"(?:\s+(?:erforderlich|notwendig|required))?\b"
    r"|(?:kauf|bestellung|purchase)\s+(?:(?:ist|is)\s+)?(?:nicht|not)\s+(?:erforderlich|notwendig|required)"
    r"|(?:kauf|bestellung)\s+ist\s+keine?\s+voraussetzung"
    r"|\bno proof of purchase(?: required)?\b|\bohne (?:kaufbeleg|kassenbon|kaufnachweis)\b"
    r"|(?:unabhängig|nicht abhängig)\s+von\s+(?:einem|einer)\s+(?:kauf|bestellung)"
    r"|(?:nicht\s+an\s+(?:einen?\s+)?(?:kauf|bestellung)\s+gebunden)", re.I,
)
PAYMENT_NEGATION = re.compile(
    r"\b(?:keine?|ohne|no)\s+(?:teilnahmegebühr|entry fee|vorkasse)"
    r"|(?:teilnahmegebühr|entry fee|vorkasse)\s+(?:(?:ist|is)\s+)?(?:nicht|not)\s+(?:erforderlich|required)", re.I,
)

# Word boundaries keep E-Mail-Adresse, IP-Adresse and postal fields on other forms distinct.
ADDRESS_RE = re.compile(
    r"\b(?:postanschrift|(?:versand|liefer|wohn|post)adresse|anschrift|straße|strasse|hausnummer|"
    r"postal code|postcode|postleitzahl|plz|street(?: address)?|address(?: line)?(?: ?[12])?|"
    r"zip(?: code)?|wohnort|ort|stadt|city)\b", re.I,
)
PHONE_RE = re.compile(r"\b(?:telefon(?:nummer)?|handy(?:nummer)?|mobil(?:telefon|nummer)?|tel|phone|mobile)(?: nummer| number)?\b", re.I)
PURCHASE_FIELD = re.compile(r"kaufbeleg|kaufnachweis|kassenbon|bestellnummer|proof of purchase|order (?:id|number)", re.I)
OPTIONAL_RE = re.compile(
    r"\b(?:optional|freiwillig|falls vorhanden|nur im gewinnfall|only if you win|nicht erforderlich|not required)\b", re.I,
)
TERMS_ADDRESS = (r"\b(?:anschrift|postanschrift|(?:versand|liefer|wohn|post)adresse|straße|strasse|postleitzahl|"
                 r"postal address|mailing address|(?<!mail-)(?<!mail )(?<!ip-)adresse)\b")
TERMS_PHONE = r"\b(?:telefon(?:nummer)?|handynummer|mobilnummer|phone number)\b"
ENTRY_DETAILS = r"(?:teilnahme|teilnahmeformular|anmeldung|registrierung|to enter|entry form)"
REQUIRED = r"(?:pflicht|erforderlich|notwendig|voraussetzung|required|mandatory|anzugeben|angeben|einzugeben|eingeben|ausfüllen|eintragen|provide)"
AFTER_WIN = re.compile(
    r"im gewinnfall|im falle eines gewinns|(?:nur|ausschließlich) (?:die )?gewinner"
    r"|gewinner\w*\s+(?:müssen|werden (?:gebeten|aufgefordert))|nach (?:der )?gewinnbenachrichtigung"
    r"|if (?:you|they) win|winners? (?:must|will be asked)", re.I,
)

CONTEST = re.compile(r"gewinnspiel|verlosung|adventskalender|giveaway|sweepstakes|prize draw|zu gewinnen", re.I)
ENTRY_STEPS = re.compile(
    r"so (?:nimmst du teil|nehmen sie teil|machst du mit|kannst du (?:teilnehmen|mitmachen))"
    r"|(?:jetzt|hier) (?:teilnehmen|mitmachen)|nimm.{0,55}gewinnspiel teil|fülle?.{0,45}(?:teilnahme)?formular"
    r"|how to enter|enter (?:now|here)"
    r"|daily entr|jeden tag.{0,70}türchen", re.I,
)
SOCIAL_STEPS = re.compile(r"kommentier|\bkommentar|\bcomment|\blike\b|\bliken\b|\bfolge\b|\bfolgen\b|\bfollow\b|markiere", re.I)


def established(url):
    p = urlparse(url)
    return p.scheme == "https" and (p.hostname or "").rstrip(".").removeprefix("www.") in ESTABLISHED_SITES


def risky_domain(host):
    return (host or "").lower().rstrip(".").endswith(".gratis")


def form_requirements(content):
    """Find a visible entry form and detect required receipts, addresses and phone numbers."""
    has_form = purchase = address = phone = False
    labels = {label.get("for"): label.get_text(" ", strip=True) for label in content.select("label[for]")}
    for form in content.find_all("form"):
        identity = " ".join(str(form.get(key, "")) for key in ("id", "class", "action", "role"))
        if re.search(r"search|suche|newsletter|login|sign.?in|kontakt|contact", identity, re.I):
            continue
        fields = []
        for field in form.select("input, select, textarea"):
            kind = field.get("type", "").lower()
            if kind in {"hidden", "submit", "button", "reset"} or field.has_attr("disabled"):
                continue
            ancestors = [field, *list(field.parents)[:6]]
            if any(tag.has_attr("hidden") or tag.has_attr("inert") or tag.get("aria-hidden") == "true" or
                   {"hidden", "d-none", "honeypot"} & set(tag.get("class", [])) or
                   re.search(r"display\s*:\s*none|visibility\s*:\s*hidden|(?:left|top)\s*:\s*-\d{3,}",
                             tag.get("style", ""), re.I) or
                   (tag.name == "fieldset" and tag.has_attr("disabled")) for tag in ancestors):
                continue
            wrapped = field.find_parent("label")
            label = " ".join((labels.get(field.get("id"), ""), field.get("placeholder", ""),
                              field.get("aria-label", ""), wrapped.get_text(" ", strip=True) if wrapped else ""))
            name = re.sub(r"([a-z])([A-Z])", r"\1 \2", field.get("name", "") + " " + field.get("id", ""))
            name = re.sub(r"[_\W]+", " ", name)
            autocomplete = field.get("autocomplete", "").lower()
            required = (field.has_attr("required") or field.get("aria-required", "").lower() == "true" or
                        "wpcf7-validates-as-required" in field.get("class", []) or field.has_attr("data-val-required") or
                        (("*" in label or re.search(r"\bpflichtfeld\b", label, re.I)) and not OPTIONAL_RE.search(label)))
            fields.append((kind, name, label, autocomplete, required))
        takes_email = any(kind == "email" or re.search(r"e[ -]?mail|\bmail\b", f"{name} {label}", re.I)
                          for kind, name, label, _, _ in fields)
        if not fields or not (takes_email or CONTEST.search(identity) or ENTRY_STEPS.search(form.get_text(" ", strip=True))):
            continue
        has_form = True
        for kind, name, label, autocomplete, required in fields:
            if not required or kind == "email":
                continue
            purchase |= bool(PURCHASE_FIELD.search(f"{name} {label}"))
            phone |= (kind == "tel" or any(part == "tel" or part.startswith("tel-") for part in autocomplete.split()) or
                      bool(PHONE_RE.search(f"{name} {label}")))
            if not re.search(r"e[ -]?mail|\bmail\b", f"{name} {label}", re.I):
                address |= bool(ADDRESS_RE.search(f"{name} {label} {autocomplete}"))
    return has_form, purchase, address, phone


def text_requirements(text):
    """Check legal copy for explicit requirements at entry, ignoring details asked of winners."""
    purchase = bool(PURCHASE_RE.search(NO_PURCHASE_RE.sub(" ", text)))
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])|\n", text)
    required = []
    for detail in (TERMS_ADDRESS, TERMS_PHONE):
        required.append(any(
            re.search(detail, sentence, re.I) and re.search(REQUIRED, sentence, re.I) and
            (re.search(ENTRY_DETAILS, sentence, re.I) or re.search(r"pflichtfeld|required field", sentence, re.I)) and
            not OPTIONAL_RE.search(sentence) and not AFTER_WIN.search(sentence)
            for sentence in sentences
        ))
    return purchase, *required
