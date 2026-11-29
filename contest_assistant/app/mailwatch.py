"""Checks the contest inbox via IMAP (read-only) for wins, losses, confirmations and fake win mails.

Patterns cover German and English mails.
"""
import email
import imaplib
import json
import logging
import re
import time
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr
from urllib.parse import urlparse

from bs4 import BeautifulSoup

import notify
import store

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
CONFIRM = re.compile(
    r"(bestätig|bestaetig)\w*.{0,80}(teilnahme|e-?mail-?adresse|anmeldung|registrierung)"
    r"|double.?opt.?in|confirm (your )?(entry|email|participation)",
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
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "outlook.de", "hotmail.com", "hotmail.de", "live.com",
            "gmx.de", "gmx.net", "web.de", "yahoo.com", "yahoo.de", "t-online.de", "aol.com", "icloud.com"}


def base_domain(host):
    host = (host or "").lower().strip(".")
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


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


def classify(sender_addr, subject, text, links):
    hay = f"{subject}\n{text[:8000]}"
    kind = "other"
    if LOSE.search(hay):
        kind = "lost"
    elif WIN.search(hay):
        kind = "win"
    elif CONFIRM.search(hay):
        kind = "confirmation"

    flags, strong = [], 0
    if kind != "other":
        for pat, label in STRONG:
            if re.search(pat, hay, re.I):
                flags.append(label)
                strong += 1
        weak = [label for pat, label in WEAK if re.search(pat, hay + " " + " ".join(links), re.I)]
        if kind == "win" and base_domain(sender_addr.split("@")[-1]) in FREEMAIL:
            weak.append("Sender uses a free mail address")
        flags += weak
        if kind == "win" and (strong or len(weak) >= 2):
            kind = "suspicious"

    # match to a giveaway you entered
    giveaway = None
    if kind != "other":
        doms = {base_domain(sender_addr.split("@")[-1])} | {base_domain(urlparse(u).hostname) for u in links[:200]}
        for g in store.q("SELECT id, title, domain FROM giveaways WHERE status IN ('entered','won')"):
            if base_domain(g["domain"]) in doms:
                giveaway = g
                break
    return kind, flags, giveaway


def handle(key, msg):
    name, addr = parseaddr(_dh(msg.get("From")))
    subject = _dh(msg.get("Subject"))
    text, links = body_text(msg)
    kind, flags, gw = classify(addr or "", subject, text, links)
    snippet = re.sub(r"\s+", " ", text)[:300] if kind != "other" else ""
    store.x(
        "INSERT OR IGNORE INTO mails(uid,sender,subject,date,kind,flags,giveaway_id,snippet,seen_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (key, f"{name} <{addr}>" if name else addr, subject, msg.get("Date"), kind,
         json.dumps(flags, ensure_ascii=False), gw["id"] if gw else None, snippet, time.time()),
    )
    if gw and kind == "win":
        store.x("UPDATE giveaways SET status='won', result='win reported', result_at=? WHERE id=?",
                (time.time(), gw["id"]))
    elif gw and kind == "lost":
        store.x("UPDATE giveaways SET result='not won', result_at=? WHERE id=? AND result='open'",
                (time.time(), gw["id"]))
    match = f"\nGiveaway: {gw['title']}" if gw else "\n(Not matched to any of your giveaways – check carefully!)"
    if kind == "win":
        notify.send("🎉 Possible win!", f"{subject}\nFrom: {addr}{match}", tag="win")
    elif kind == "suspicious":
        notify.send("⚠️ Suspicious win mail", f"{subject}\nFrom: {addr}\nWarning signs: {', '.join(flags)}\n"
                    "Don't pay anything and don't share bank details.", tag="suspicious")
    elif kind == "confirmation":
        notify.send("✉️ Confirm your entry", f"{subject}\nFrom: {addr}\nOpen the confirmation link in the mail, "
                    "otherwise your entry often doesn't count.", tag="confirmation")


def run(cfg):
    host, user, pw = cfg.get("imap_server"), cfg.get("imap_user"), cfg.get("imap_password")
    if not (host and user and pw):
        return {"note": "IMAP not set up"}
    since = (datetime.now() - timedelta(days=int(cfg.get("mail_days", 14)))).strftime("%d-%b-%Y")
    checked = 0
    M = imaplib.IMAP4_SSL(host, int(cfg.get("imap_port") or 993), timeout=30)
    try:
        M.login(user, pw)
        for folder in cfg.get("imap_folders") or ["INBOX"]:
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
                typ, md = M.uid("fetch", uid, "(BODY.PEEK[])")
                raw = next((p[1] for p in md or [] if isinstance(p, tuple)), None)
                if raw:
                    handle(key, email.message_from_bytes(raw))
                    checked += 1
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass
    return {"new_mails": checked}
