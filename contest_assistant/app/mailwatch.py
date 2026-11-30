"""Checks the contest inbox via IMAP (read-only) for wins, losses, confirmations and fake win mails.

Patterns cover German and English mails.
"""
import email
import imaplib
import json
import logging
import re
import ssl
import time
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr
from urllib.parse import urlparse

from bs4 import BeautifulSoup

import campaigns
import notify
import store
from domains import base_domain

log = logging.getLogger("mail")

LOSE = re.compile(
    r"leider\s+(nicht|kein)(e)?\s+(gewonnen|gewinn|glück)|nicht\s+unter\s+den\s+gewinnern"
    r"|(sie|du)\s+(hast|haben)\s+(leider\s+)?nicht\s+gewonnen|nicht\s+gewonnen"
    r"|(you|you've)\s+(have\s+)?not\s+won|not\s+(been\s+)?selected\s+as\s+(a|the)\s+winner",
    re.I,
)
WIN = re.compile(
    r"\bgewonnen\b|gewinnbenachrichtigung|gewinnmitteilung"
    r"|\bgewinner(in)?\b.{0,40}(sind sie|bist du|ermittelt|ausgelost|gezogen)"
    r"|(sie sind|du bist) (einer der |eine der |unser(e)? )?gewinner"
    r"|you('ve| have)? won|\bwinner\b",
    re.I,
)
# you still have to do something: click a confirmation link (double opt-in)
CONFIRM = re.compile(
    r"(bitte|jetzt|noch)\s+(\w+\s+){0,3}(bestätig|bestaetig)"
    r"|bestätigungslink|bestaetigungslink|(klick|tipp)\w{0,20}.{0,60}(bestätig|bestaetig|link)"
    r"|double.?opt.?in|(please\s+)?confirm\s+(your\s+)?(entry|email|participation|subscription)",
    re.I,
)
# your entry arrived – nothing left to do
THANKS = re.compile(
    r"(danke|vielen\s+dank)\s+(für|fuer)\s+(deine|ihre|die)\s+teilnahme"
    r"|teilnahme\s+(ist\s+|wurde\s+)?(erfolgreich\s+)?(eingegangen|bestätigt|registriert|erfasst|angenommen)"
    r"|(du\s+bist|sie\s+sind)\s+(jetzt\s+)?(im\s+lostopf|dabei)"
    r"|thanks?\s+(you\s+)?for\s+(entering|your\s+entry|participating)|your\s+entry\s+(has\s+been\s+)?(received|confirmed)",
    re.I,
)
STRONG = [
    (r"(bearbeitungs|zoll|freischalt|aktivierungs|überweisungs)geb(ü|ue)hr|processing fee|customs fee",
     "Asks for a fee"),
    (r"versandkosten.{0,40}(zahl|überweis|begleich)|pay.{0,20}shipping", "Wants you to pay shipping"),
    (r"paysafe|bitcoin|western union|moneygram|(itunes|google.?play|amazon).{0,10}(karte|gutschein|gift ?card)"
     r".{0,40}(kauf|code|buy)", "Unusual payment method"),
    (r"\b(iban|kreditkarten?(daten|nummer)?|credit card|pin|tan)\b.{0,60}"
     r"(angeben|eingeben|mitteilen|bestätigen|senden|enter|provide|confirm)", "Asks for bank or card details"),
]
WEAK = [
    (r"innerhalb\s+von\s+(\d+|vierundzwanzig|achtundvierzig)\s+(stunden|std)|within\s+\d+\s+hours", "Time pressure"),
    (r"(bit\.ly|tinyurl\.com|t\.co|cutt\.ly|rb\.gy|is\.gd)/", "Short links"),
]
# links to these never identify a giveaway (shared, tracking or social platforms)
PLATFORMS = {"facebook.com", "instagram.com", "twitter.com", "x.com", "tiktok.com", "youtube.com", "google.com",
             "google.de", "apple.com", "amazon.de", "amazon.com", "linkedin.com", "pinterest.com", "whatsapp.com",
             "t.me", "gmx.net", "gmx.de", "web.de", "gmail.com"}
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "outlook.de", "hotmail.com", "hotmail.de", "live.com",
            "gmx.de", "gmx.net", "web.de", "yahoo.com", "yahoo.de", "t-online.de", "aol.com", "icloud.com"}




def _dh(v):
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def body_text(msg):
    plain, html = [], []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if (part.get("Content-Disposition") or "").lower().startswith("attachment"):
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            s = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        if part.get_content_type() == "text/plain":
            plain.append(s)
        elif part.get_content_type() == "text/html":
            html.append(s)
    raw = "\n".join(plain + html)
    links = re.findall(r"https?://[^\s\"'<>]+", raw)
    if plain:
        text = "\n".join(plain)
    else:
        text = BeautifulSoup("\n".join(html), "html.parser").get_text(" ", strip=True)
    return text, links


def classify(sender_addr, subject, text, links, raw=None):
    """Returns (kind, warning flags, matching giveaway or None, sender verified by DKIM)."""
    hay = f"{subject[:300]}\n{text[:8000]}"
    kind = "other"
    if LOSE.search(hay):
        kind = "lost"
    elif WIN.search(hay):
        kind = "win"
    elif CONFIRM.search(hay):
        kind = "confirmation"
    elif THANKS.search(hay):
        kind = "entry"

    flags, strong = [], 0
    if kind != "other":
        for pat, label in STRONG:
            if re.search(pat, hay, re.I):
                flags.append(label)
                strong += 1
        weak = [label for pat, label in WEAK if re.search(pat, (hay + " " + " ".join(links))[:20000], re.I)]
        if kind == "win" and base_domain(sender_addr.split("@")[-1]) in FREEMAIL:
            weak.append("Sender uses a free mail address")
        flags += weak
        if kind == "win" and (strong or len(weak) >= 2):
            kind = "suspicious"

    verified = sender_verified(raw, sender_addr) if kind != "other" else False
    if kind == "win" and not verified:
        flags.append("Sender not verified (no valid DKIM signature from its domain)")
    # unverified mails may only touch giveaways that are new or entered – never ones you ignored
    statuses = ("entered", "won", "new", "filtered", "ignored") if kind in ("confirmation", "entry") and verified \
        else ("entered", "won", "new")
    giveaway = match_giveaway(sender_addr, subject, text, links, statuses) if kind != "other" else None
    if giveaway and giveaway.get("status") in ("filtered", "ignored") and not from_giveaway(sender_addr, giveaway):
        giveaway = match_giveaway(sender_addr, subject, text, links, ("entered", "won", "new"))
    return kind, flags, giveaway, verified


def from_giveaway(addr, gw):
    """The mail comes from the giveaway's own domain (not a free-mail account that merely links to it)."""
    dom = base_domain((addr or "").rsplit("@", 1)[-1])
    return bool(gw) and dom not in FREEMAIL and dom == base_domain(gw.get("domain"))


def match_giveaway(sender_addr, subject, text, links, statuses=("entered", "won", "new")):
    """Finds the giveaway you entered that this mail belongs to.

    Prefer a campaign URL. Domain and brand fallbacks need a unique match.
    """
    marks = ",".join("?" * len(statuses))
    entered = store.q(f"SELECT id,title,domain,status,url,url_final,organizer_url FROM giveaways "
                      f"WHERE status IN ({marks}) AND duplicate_of IS NULL", tuple(statuses))
    urls = {key for u in links[:200] if (key := campaigns.key(u.rstrip(".,;)]")))}
    doms = ({base_domain(sender_addr.split("@")[-1])} | {base_domain(urlparse(u).hostname) for u in urls}) - PLATFORMS
    exact = [g for g in entered if base_domain(g["domain"]) in doms and any(
        campaigns.key(g[field]) in urls for field in ("url", "url_final", "organizer_url")
    )]
    if exact:
        return exact[0] if len(exact) == 1 else None
    domain_matches = [g for g in entered if base_domain(g["domain"]) in doms]
    if domain_matches:
        return domain_matches[0] if len(domain_matches) == 1 else None
    hay = f"{sender_addr} {subject} {text[:4000]}".lower()
    brand_matches = []
    for g in entered:
        if g["status"] not in ("entered", "won"):
            continue
        brand = base_domain(g["domain"]).split(".")[0]
        if len(brand) >= 4 and re.search(rf"\b{re.escape(brand)}\b", hay):
            brand_matches.append(g)
    return brand_matches[0] if len(brand_matches) == 1 else None


# --- sender verification: real DKIM check -------------------------------------------
# The add-on checks the mail's DKIM signature itself (public key from the sender's DNS). Headers like
# Authentication-Results are not used: depending on the provider they can be written by the sender.
DNS_FUNC = globals().get("DNS_FUNC")     # None in the add-on; tests put a fake DNS here (kept across reloads)


_dns_cache = {}
RUN_SECONDS = 240        # one inbox check; whatever is left is handled next time


def _dns_txt(name, timeout=3):
    if DNS_FUNC:
        return DNS_FUNC(name, timeout=timeout)
    key = name.decode("ascii", "ignore") if isinstance(name, bytes) else str(name)
    hit = _dns_cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    value = _dns_lookup(name, timeout)
    if len(_dns_cache) > 500:
        _dns_cache.clear()
    _dns_cache[key] = (time.time() + 600, value)
    return value


def _dns_lookup(name, timeout):
    import dns.resolver
    res = dns.resolver.Resolver()
    res.lifetime = timeout
    try:
        answers = res.resolve(name.decode() if isinstance(name, bytes) else name, "TXT")
    except Exception:  # noqa: BLE001
        return None
    return b"".join(b"".join(r.strings) for r in answers[:1])


def sender_verified(raw, addr, required_headers=()):
    """True if the mail carries a valid DKIM signature from the sender's own domain (aligned with From).
    A truncated mail (over 2 MB) can't be verified and counts as unverified."""
    if not raw or "@" not in (addr or ""):
        return False
    import dkim
    want = base_domain(addr.rsplit("@", 1)[1])
    try:
        d = dkim.DKIM(raw, timeout=3)
        present = [name.lower() for name, _ in d.headers]
        if any(present.count(name) != 1 for name in (b"from", *required_headers)):
            return False
        sigs = [h for h in d.headers if h[0].lower() == b"dkim-signature"][:3]
        for i in range(len(sigs)):
            try:
                if not d.verify(idx=i, dnsfunc=_dns_txt):
                    continue
                if b"l" in (d.signature_fields or {}):
                    continue                 # signs only the start of the body – anything could be appended
                signed_headers = {h.strip().lower() for h in d.signature_fields.get(b"h", b"").split(b":")}
                if base_domain(d.domain.decode("ascii", "ignore")) == want and signed_headers.issuperset(required_headers):
                    return True
            except dkim.DKIMException:
                continue
    except Exception:  # noqa: BLE001
        return False
    return False


def unsubscribe_info(msg):
    """(https link, mailto link, one-click?) from the List-Unsubscribe headers (RFC 2369 / RFC 8058)."""
    raw = _dh(msg.get("List-Unsubscribe") or "")
    urls = [u.strip() for u in re.findall(r"<([^<>\s]{1,2000})>", raw)]
    http = next((u for u in urls if u.lower().startswith("https://")), None)
    mailto = next((u for u in urls if u.lower().startswith("mailto:")), None)
    one_click = "list-unsubscribe=one-click" in (msg.get("List-Unsubscribe-Post") or "").lower().replace(" ", "")
    return http, mailto, one_click


def record_sender(name, addr, msg, verified, raw=None):
    """Remembers newsletter senders so you can unsubscribe once a giveaway is over."""
    http, mailto, one_click = unsubscribe_info(msg)
    if not (http or mailto) or "@" not in (addr or ""):
        return
    dom = base_domain(addr.rsplit("@", 1)[1])
    if dom in FREEMAIL:
        return      # gmail.com & co. aren't one sender – every account holder could change "their" links
    headers = (b"list-unsubscribe", b"list-unsubscribe-post") if one_click else (b"list-unsubscribe",)
    authenticated = verified and sender_verified(raw, addr, required_headers=headers)
    gid = None
    for g in store.q("SELECT id, domain FROM giveaways WHERE status IN ('entered','won','expired','new','ignored','filtered') "
                     "AND duplicate_of IS NULL "
                     "ORDER BY CASE status WHEN 'entered' THEN 0 WHEN 'won' THEN 1 ELSE 2 END"):
        if base_domain(g["domain"]) == dom:
            gid = g["id"]
            break
    now = time.time()
    store.x(
        "INSERT INTO senders(domain,name,mails,last_at,unsub_url,unsub_mailto,one_click,verified,"
        "unsubscribe_authenticated,giveaway_id) VALUES(?,?,1,?,?,?,?,?,?,?) "
        "ON CONFLICT(domain) DO UPDATE SET mails=mails+1, last_at=excluded.last_at, "
        "name=CASE WHEN excluded.verified=1 OR verified=0 THEN COALESCE(excluded.name, name) ELSE name END, "
        "unsub_url=CASE WHEN excluded.unsubscribe_authenticated=1 OR (unsubscribe_authenticated=0 AND "
        "(excluded.verified=1 OR verified=0)) THEN excluded.unsub_url ELSE unsub_url END, "
        "unsub_mailto=CASE WHEN excluded.unsubscribe_authenticated=1 OR (unsubscribe_authenticated=0 AND "
        "(excluded.verified=1 OR verified=0)) THEN excluded.unsub_mailto ELSE unsub_mailto END, "
        "one_click=CASE WHEN excluded.unsubscribe_authenticated=1 THEN excluded.one_click "
        "WHEN unsubscribe_authenticated=0 THEN 0 ELSE one_click END, "
        "unsubscribe_authenticated=MAX(unsubscribe_authenticated,excluded.unsubscribe_authenticated), "
        "verified=MAX(verified, excluded.verified), giveaway_id=COALESCE(excluded.giveaway_id, giveaway_id), "
        # still mailing 3 days after you unsubscribed? show that
        "status=CASE WHEN status='unsubscribed' AND ? - unsubscribed_at > 259200 THEN 'still_sending' ELSE status END",
        (dom, (name or "")[:100] or None, now, http, mailto, int(one_click and authenticated), int(verified),
         int(authenticated), gid, now))


def handle(key, msg, raw=None):
    name, addr = parseaddr(_dh(msg.get("From")))
    subject = _dh(msg.get("Subject"))[:300]
    text, links = body_text(msg)
    kind, flags, gw, verified = classify(addr or "", subject, text, links, raw=raw)
    if not verified and kind == "other" and msg.get("List-Unsubscribe"):
        verified = sender_verified(raw, addr)          # only needed for newsletter one-click
    # verified = really from that domain; own = really from the giveaway's organizer. Anyone can get a
    # validly signed Gmail address, so only `own` may change a ticket's result.
    own = verified and from_giveaway(addr, gw)
    record_sender(name, addr, msg, verified, raw)
    snippet = re.sub(r"\s+", " ", text)[:300] if kind != "other" else ""
    store.x(
        "INSERT OR IGNORE INTO mails(uid,sender,subject,date,kind,flags,giveaway_id,snippet,seen_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (key, f"{name} <{addr}>" if name else addr, subject, msg.get("Date"), kind,
         json.dumps(flags, ensure_ascii=False), gw["id"] if gw else None, snippet, time.time()),
    )
    # only a verified mail from the giveaway's own domain may mark a ticket as won – anyone can write
    # "you won" and link to a real giveaway, and the add-on must not lend such a mail credibility
    win_ok = gw and kind == "win" and own
    if win_ok:
        store.x("UPDATE giveaways SET status='won', result='win reported', result_at=? WHERE id=?",
                (time.time(), gw["id"]))
    elif gw and kind in ("confirmation", "entry"):
        # a confirmation or thank-you mail proves you entered – no need to tap "Entered" yourself
        store.mark_entered(gw["id"])
    elif gw and kind == "lost" and own:
        store.x("UPDATE giveaways SET result='not won', result_at=? WHERE id=? AND result='open'",
                (time.time(), gw["id"]))
    # text from the mail goes in on one line each, so a subject can't fake extra lines like "(sender verified)";
    # the verdict is in the title, which the sender can't influence
    subj, sender = notify.one_line(subject), notify.one_line(addr)
    if kind == "win":
        if win_ok:
            notify.send("🎉 Win – sender verified", f"{subj}\nFrom: {sender}\nGiveaway: {notify.one_line(gw['title'])}",
                        tag="win")
        else:
            notify.send("❓ Possible win – sender NOT verified as the organizer",
                        f"{subj}\nFrom: {sender}\nCheck carefully before you reply or click anything.", tag="win")
    elif kind == "suspicious":
        notify.send("⚠️ Probably a scam", f"{subj}\nFrom: {sender}\nWarning signs: {', '.join(flags)}\n"
                    "Don't pay anything and don't share bank details.", tag="suspicious")
    elif kind == "confirmation":
        notify.send("✉️ Confirm your entry", f"{subj}\nFrom: {sender}\nOpen the confirmation link in the mail, "
                    "otherwise your entry often doesn't count.", tag="confirmation")


SAFE_FOLDER = re.compile(r'^[^"\\\r\n\x00]{1,200}$')   # no quotes, backslashes or line breaks
LIST_RE = re.compile(r'\((?P<flags>[^)]*)\)\s+(?P<delim>"[^"]*"|NIL)\s+(?P<name>.+)$')
SPAM_NAME = re.compile(r"spam|junk|unerw(ü|ue)nscht|bulk", re.I)


def list_folders(M):
    """Returns [(name, is_spam)] for every selectable folder."""
    typ, data = M.list()
    out = []
    for raw in data or []:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        m = LIST_RE.match(line)
        if not m:
            continue
        flags = m["flags"].lower()
        if "\\noselect" in flags:
            continue
        name = m["name"].strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"')
        out.append((name, "\\junk" in flags or bool(SPAM_NAME.search(name))))
    return out


def folders_to_check(M, cfg):
    wanted = list(cfg.get("imap_folders") or ["INBOX"])
    if cfg.get("include_spam", True):
        for name, spam in list_folders(M):
            if spam and name not in wanted:
                wanted.append(name)
    return wanted


def _login(cfg):
    host, user, pw = cfg.get("imap_server"), cfg.get("imap_user"), cfg.get("imap_password")
    # verify the server certificate – imaplib's default does not, which would let anyone in between
    # pretend to be GMX/Gmail and read your password
    ctx = ssl.create_default_context()
    M = imaplib.IMAP4_SSL(host, int(cfg.get("imap_port") or 993), ssl_context=ctx, timeout=30)
    M.login(user, pw)
    return M


def friendly_error(e):
    msg = str(e)
    if isinstance(e, imaplib.IMAP4.error) and re.search(r"auth|credential|login|password", msg, re.I):
        return ("Login failed. Check user and password. Gmail needs an app password "
                "(myaccount.google.com/apppasswords), GMX and web.de need IMAP turned on in their settings.")
    if isinstance(e, ssl.SSLError):
        return "The mail server's certificate couldn't be verified. Check imap_server (e.g. imap.gmx.net)."
    if isinstance(e, (OSError, TimeoutError)):
        return f"Can't reach the mail server ({type(e).__name__}). Check imap_server and imap_port."
    return f"{type(e).__name__}: {msg}"


def test_connection(cfg):
    if not (cfg.get("imap_server") and cfg.get("imap_user") and cfg.get("imap_password")):
        return {"ok": False, "error": "Fill in imap_server, imap_user and imap_password in the Configuration tab."}
    try:
        M = _login(cfg)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": friendly_error(e)}
    try:
        folders = list_folders(M)
        return {"ok": True, "folders": [f for f, _ in folders], "spam": [f for f, s in folders if s],
                "checked": folders_to_check(M, cfg)}
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


def run(cfg):
    host, user, pw = cfg.get("imap_server"), cfg.get("imap_user"), cfg.get("imap_password")
    if not (host and user and pw):
        return {"note": "IMAP not set up"}
    since = (datetime.now() - timedelta(days=int(cfg.get("mail_days", 14)))).strftime("%d-%b-%Y")
    checked, more = 0, False
    deadline = time.monotonic() + RUN_SECONDS
    try:
        M = _login(cfg)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(friendly_error(e)) from e
    try:
        for folder in folders_to_check(M, cfg):
            if not SAFE_FOLDER.match(folder):
                log.warning("Skipping folder with unusual name: %r", folder)
                continue
            typ, _ = M.select(f'"{folder}"', readonly=True)
            if typ != "OK":
                log.warning("Folder %s not found", folder)
                continue
            typ, data = M.uid("search", None, "SINCE", since)
            if typ != "OK" or not data or not data[0]:
                continue
            for uid in data[0].split()[-300:]:
                key = f"{user}:{folder}:{uid.decode()}"
                if store.q("SELECT 1 AS x FROM mails WHERE uid=?", (key,), one=True):
                    continue
                if time.monotonic() > deadline:
                    more = True          # e.g. a flood of mails – the rest waits for the next check
                    break
                # at most the first 2 MB – enough for any text, keeps huge attachments out of memory
                typ, md = M.uid("fetch", uid, "(BODY.PEEK[]<0.2000000>)")
                raw = next((p[1] for p in md or [] if isinstance(p, tuple)), None)
                if raw:
                    try:
                        handle(key, email.message_from_bytes(raw), raw=raw)
                    except Exception:  # noqa: BLE001
                        # one broken mail must not stop every future inbox check
                        log.exception("Couldn't read mail %s in %s – skipped", uid.decode(), folder)
                        store.x("INSERT OR IGNORE INTO mails(uid,sender,subject,kind,flags,seen_at) "
                                "VALUES(?,?,?,?,?,?)", (key, "", "(unreadable mail)", "other", "[]", time.time()))
                    checked += 1
            if more:
                break
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass
    return {"new_mails": checked, **({"note": "More mails next time"} if more else {})}
