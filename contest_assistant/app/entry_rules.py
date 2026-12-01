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
NOT_ELIGIBLE = "Not open to residents of your country"
FOREIGN_SITE = "Organizer site abroad – check whether you may enter"
SITE_COUNTRIES = {"de": "de", "at": "at", "ch": "ch", "li": "li", "lu": "lu"}
NO_AUTOFILL = "No rules found on the page – auto-fill stays off, check the rules yourself"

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
WITHOUT_PURCHASE = r"\bohne (?:einen? )?(?:vorherig(?:e|en) )?(?:kauf|bestellung|kaufbeleg|kassenbon)\b"
ENTRY_DENIED = r"(?:nicht möglich|unmöglich|ausgeschlossen|unzulässig|untersagt|nicht gestattet)"
ENTRY_WITHOUT_PURCHASE_DENIED = re.compile(
    rf"\b(?:teilnahme|teilnehmen|mitmachen)\b[^.!?;]{{0,40}}{WITHOUT_PURCHASE}[^.!?;]{{0,50}}\b{ENTRY_DENIED}\b"
    rf"|{WITHOUT_PURCHASE}[^.!?;]{{0,50}}\b(?:keine teilnahme|nicht teilnehm\w*|nicht mitmachen|"
    rf"teilnahme (?:ist )?{ENTRY_DENIED})\b"
    r"|\b(?:cannot|can not|can't|may not) (?:enter|participate) without (?:a )?(?:purchase|receipt)\b",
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
ENTRY_ACTIONS = {
    "account": ("Account or sign-in required", re.compile(
        r"registrier(?:e|en)? (?:dich|sie sich)|konto (?:erstellen|anlegen)|(?:logg(?:e|en)|meld(?:e|en)) "
        r"(?:dich|sie sich) (?:[\w-]+ ){0,5}?(?:ein|an)\b|mit (?:deiner |ihrer )?e-mail-adresse (?:\w+ ){0,2}?registrier"
        r"|sign in to enter|create an account to enter", re.I)),
    "newsletter": ("Newsletter sign-up required", re.compile(
        r"newsletter\s+(?:abonnieren|anmelden)|(?:abonniere|subscribe to).{0,35}newsletter|newsletter[- ]anmeldung "
        r"(?:ist )?erforderlich|teilnahme (?:[\w,.-]+\s+){0,10}?(?:abonnement|bezug) des (?:e-mail-)?newsletters"
        r"|mit der teilnahme .{0,80}(?:marketing-e-mails|newsletter)", re.I)),
    "quiz": ("Question or quiz", re.compile(
        r"beantworte.{0,30}(?:frage|quiz)|gewinnspielfrage|answer the question", re.I)),
}
CHECKS = ("purchase", "address", "phone")
CHECK_PATTERNS = {"address": re.compile(TERMS_ADDRESS, re.I),
                  "phone": re.compile(TERMS_PHONE, re.I)}
CHECK_LABELS = {
    "purchase": (PURCHASE, "Organizer says no purchase is required"),
    "address": (ADDRESS, "No required postal address in the visible form"),
    "phone": (PHONE, "No required phone number in the visible form"),
}
EVIDENCE_ORDER = {"observed": 1, "explicit": 2, "required": 3}
SENTENCES = re.compile(r"(?<=[.!?;])\s+(?=[A-ZÄÖÜ])|\n")


def established(url):
    p = urlparse(url)
    return p.scheme == "https" and (p.hostname or "").rstrip(".").removeprefix("www.") in ESTABLISHED_SITES


def risky_domain(host):
    return (host or "").lower().rstrip(".").endswith(".gratis")


# --- who may enter: "Teilnahmeberechtigt sind Personen mit Wohnsitz in Deutschland" -------------
COUNTRIES = {
    "de": re.compile(r"deutschland|germany|bundesrepublik", re.I),
    "at": re.compile(r"österreich|oesterreich|austria", re.I),
    "ch": re.compile(r"schweiz|switzerland", re.I),
    "li": re.compile(r"liechtenstein", re.I),
    "lu": re.compile(r"luxemburg|luxembourg", re.I),
}
COUNTRY_CODES = {"de": "de", "d": "de", "deu": "de", "at": "at", "a": "at", "aut": "at", "ch": "ch", "che": "ch",
                 "li": "li", "lie": "li", "lu": "lu", "lux": "lu"}
_RESIDENCE = (r"(?:hauptwohnsitz|wohnsitz|gewöhnliche[mn]?\s+aufenthalt|ständige[mn]?\s+aufenthalt|wohnhaft|"
              r"residents?\s+of|resident\s+in|legal\s+residents?|living\s+in)")
# Only sentences about who may enter count – "Wir speichern Name und Wohnsitz in Deutschland" (privacy text) doesn't.
ELIGIBILITY = re.compile(
    r"\b(?P<lead>teilnahmeberechtigt|(?:teilnehmen|mitmachen|mitspielen)\s+(?:dürfen|können|darf|kann)"
    r"|teilnahme\s+(?:ist\s+)?(?:nur|ausschließlich)"
    r"|berechtigt\s+sind|open\s+to|eligible|entrants\s+must)\b(?P<between>[^.;:!?]{0,120}?)\b" + _RESIDENCE +
    r"\b(?P<rest>[^.;:!?]{0,160})", re.I)
OPEN_WIDE = re.compile(r"\beu\b|europäischen union|european union|\bewr\b|\beuropa\b|\beurope\b|weltweit|worldwide", re.I)
# "… sind ausgeschlossen", "außerhalb …", "ausgenommen …": what follows names who may NOT enter
EXCLUSION = re.compile(r"ausgeschlossen|ausgenommen|nicht\s+(?:teilnahme|berechtigt|zugelassen)|außerhalb|ausserhalb|"
                       r"excluded|except|not\s+eligible|outside", re.I)
DACH = re.compile(r"\bdach\b|d-a-ch", re.I)
CODES = re.compile(r"\b(DE|AT|CH|LI|LU)\b")         # upper case only: "de" or "at" can be ordinary words
# periods inside a sentence: "bzw. Österreich", "z. B.", "inkl." – otherwise the country list is cut off
ABBREVIATION = re.compile(r"\b(?:bzw|inkl|ggf|evtl|bspw|usw|vgl|ca|sog|u|z\.\s?b|d\.\s?h|u\.\s?a)\.", re.I)
OTHER = "other"     # a country set in your details that the rules check doesn't know


def eligible_countries(texts):
    """Countries named as the place of residence entrants need, or None if the rules don't restrict it."""
    found = set()
    for text in texts:
        text = ABBREVIATION.sub(lambda m: m.group(0).replace(".", ""), text or "")
        for m in ELIGIBILITY.finditer(text):
            if EXCLUSION.search(m["between"]):
                continue
            rest = m["rest"]
            if cut := EXCLUSION.search(rest):
                rest = rest[:cut.start()]
            if OPEN_WIDE.search(rest):
                return None
            if DACH.search(rest):
                found |= {"de", "at", "ch"}
            found |= {code for code, rx in COUNTRIES.items() if rx.search(rest)}
            found |= {code.lower() for code in CODES.findall(rest)}
    return found or None


def home_country(cfg):
    """The country from your profile ("other" for one the rules check doesn't name, so any restriction to
    DE/AT/CH/LI/LU excludes you). Only with no country set does a five-digit postal code mean Germany
    (France, Italy and others use five digits too)."""
    value = str(cfg.get("country") or "").strip()
    if value:
        code = COUNTRY_CODES.get(value.lower().strip("."))
        return code or next((c for c, rx in COUNTRIES.items() if rx.search(value)), OTHER)
    if re.fullmatch(r"\d{5}", str(cfg.get("postal_code") or "").strip()):
        return "de"
    return None


def form_requirements(content):
    """Find a visible entry form and detect required receipts, addresses and phone numbers."""
    has_form = purchase = address = phone = False
    fields_found = {}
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
            details = f"{name} {label}"
            proof = label.strip() or name.strip() or autocomplete or kind
            if PURCHASE_FIELD.search(details):
                purchase = True
                fields_found.setdefault("purchase", proof)
            if (kind == "tel" or any(part == "tel" or part.startswith("tel-") for part in autocomplete.split()) or
                    PHONE_RE.search(details)):
                phone = True
                fields_found.setdefault("phone", proof)
            if (not re.search(r"e[ -]?mail|\bmail\b", details, re.I) and
                    ADDRESS_RE.search(f"{details} {autocomplete}")):
                address = True
                fields_found.setdefault("address", proof)
    return has_form, purchase, address, phone, fields_found


def _purchase_match(text):
    return ENTRY_WITHOUT_PURCHASE_DENIED.search(text) or PURCHASE_RE.search(
        NO_PURCHASE_RE.sub(lambda match: " " * len(match[0]), text),
    )


def text_requirements(text):
    """Check legal copy for explicit requirements at entry, ignoring details asked of winners."""
    purchase = bool(_purchase_match(text))
    sentences = SENTENCES.split(text)
    required = []
    for detail in (TERMS_ADDRESS, TERMS_PHONE):
        required.append(any(
            re.search(detail, sentence, re.I) and re.search(REQUIRED, sentence, re.I) and
            (re.search(ENTRY_DETAILS, sentence, re.I) or re.search(r"pflichtfeld|required field", sentence, re.I)) and
            not OPTIONAL_RE.search(sentence) and not AFTER_WIN.search(sentence)
            for sentence in sentences
        ))
    return purchase, *required


def _excerpt(text, position=0, width=220):
    start = max(0, position - 65)
    return ("…" if start else "") + text[start:start + width].strip() + ("…" if start + width < len(text) else "")


def combine_evidence(primary, extra):
    """Keep the strongest source per fact, preferring the actual entry page on ties."""
    for key, fact in extra.items():
        if key not in primary or EVIDENCE_ORDER[fact["state"]] > EVIDENCE_ORDER[primary[key]["state"]]:
            primary[key] = fact


def entry_evidence(documents, has_form=False, form_fields=None):
    """Collect short, attributable excerpts about entry. No field values are read."""
    evidence = {}
    form_fields = form_fields or {}
    page_url = documents[0][0]
    if has_form:
        evidence["form"] = {"state": "observed", "label": "Entry form found", "url": page_url}
        evidence["purchase"] = {"state": "observed", "label": "No purchase-proof field in the visible form", "url": page_url}
        for key in ("address", "phone"):
            evidence[key] = {"state": "observed", "label": CHECK_LABELS[key][1], "url": page_url}
    for key, label in form_fields.items():
        evidence[key] = {"state": "required", "label": CHECK_LABELS[key][0], "url": page_url,
                         "excerpt": _excerpt(f"Required form field: {label}")}
    effort = "form" if has_form else None
    for url, text in documents:
        for sentence in SENTENCES.split(text):
            for key, required in zip(CHECKS, text_requirements(sentence)):
                if required and evidence.get(key, {}).get("state") != "required":
                    match = _purchase_match(sentence) if key == "purchase" else CHECK_PATTERNS[key].search(sentence)
                    evidence[key] = {"state": "required", "label": CHECK_LABELS[key][0], "url": url,
                                     "excerpt": _excerpt(sentence, match.start() if match else 0)}
            if evidence.get("purchase", {}).get("state") in (None, "observed") and (match := NO_PURCHASE_RE.search(sentence)):
                evidence["purchase"] = {"state": "explicit", "label": CHECK_LABELS["purchase"][1],
                                        "url": url, "excerpt": _excerpt(sentence, match.start())}
        for key, (label, pattern) in ENTRY_ACTIONS.items():
            if key not in evidence and (match := pattern.search(text)):
                evidence[key] = {"state": "required", "label": label, "url": url, "excerpt": _excerpt(text, match.start())}
    effort = next((key for key in ENTRY_ACTIONS if key in evidence), effort)
    return evidence, effort
