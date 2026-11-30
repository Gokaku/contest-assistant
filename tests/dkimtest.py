"""Real DKIM signatures for test mails: a key per domain and a fake DNS that serves the public keys."""
import base64
import subprocess
import tempfile
from email.message import EmailMessage
from pathlib import Path

import dkim

_KEYS = {}
SELECTOR = b"test"


def _key(domain):
    if domain not in _KEYS:
        d = Path(tempfile.mkdtemp())
        subprocess.run(["openssl", "genrsa", "-traditional", "-out", d / "k.pem", "2048"], check=True,
                       capture_output=True)
        pub = subprocess.run(["openssl", "rsa", "-in", d / "k.pem", "-pubout", "-outform", "DER"], check=True,
                             capture_output=True).stdout
        _KEYS[domain] = ((d / "k.pem").read_bytes(), b"v=DKIM1; k=rsa; p=" + base64.b64encode(pub))
    return _KEYS[domain]


def dns(name, timeout=3):
    name = name.decode() if isinstance(name, bytes) else name
    for dom, (_, txt) in _KEYS.items():
        if name.rstrip(".") == f"{SELECTOR.decode()}._domainkey.{dom}":
            return txt
    return None


def signed(msg, domain=None, include_unsubscribe=True):
    """Signs the mail as `domain` (default: the From domain). Returns (message, raw bytes)."""
    import email
    raw = msg.as_bytes()
    if domain is None:
        domain = msg["From"].rsplit("@", 1)[1].strip(">").strip()
    priv, _ = _key(domain)
    headers = [b"from", b"subject", b"date"]
    if include_unsubscribe:
        headers.extend(name for name in (b"list-unsubscribe", b"list-unsubscribe-post") if name.decode() in msg)
    sig = dkim.sign(raw, SELECTOR, domain.encode(), priv, include_headers=headers)
    raw = sig + raw
    return email.message_from_bytes(raw), raw


def install():
    """Points the add-on's DKIM check at the fake DNS (survives importlib.reload of mailwatch)."""
    import mailwatch
    mailwatch.DNS_FUNC = dns


def handle(mailwatch, key, msg, sign=True, domain=None):
    """Feeds a mail to the add-on like the inbox check does: parsed message plus the raw bytes."""
    if sign:
        msg, raw = signed(msg, domain)
    else:
        raw = msg.as_bytes()
    mailwatch.handle(key, msg, raw=raw)


def mail(frm, subject, body, **headers):
    m = EmailMessage()
    m["From"], m["Subject"] = frm, subject
    m["Date"] = "Sun, 29 Nov 2026 10:00:00 +0100"
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m
