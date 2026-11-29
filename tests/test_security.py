"""Security review 1.3.1: every finding gets a regression test."""
import importlib
import json
import os
import socket
import ssl
import sys
import time
from pathlib import Path

import pytest
import requests
from playwright.sync_api import expect

from conftest import _orig_post
from test_autofill import GM_STUBS, add, db, mark, script, sig

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"
sys.path.insert(0, str(APP))


# --- the auto-fill marker can't be forged ------------------------------------------

@pytest.fixture
def tm(browser):
    ctx = browser.new_context()
    ctx.add_init_script(GM_STUBS + script(phone="0151"))
    pg = ctx.new_page()
    yield pg
    ctx.close()


@pytest.mark.parametrize("marker", [
    "#ca=1~127.0.0.1",                                   # old unsigned format
    "#ca=1~127.0.0.1~AAAAAAAAAAAAAAAA",                  # made-up signature
    f"#ca=2~127.0.0.1~{sig(1, '127.0.0.1')}",            # signature of another ticket
    f"#ca=1~127.0.0.1~{sig(1, '127.0.0.1', 'otherkey')}",  # signed with another key
])
def test_forged_marker_fills_nothing(tm, site, marker):
    tm.goto(f"{site}/form.html{marker}")
    tm.wait_for_timeout(1200)
    assert tm.input_value("#fn") == "" and tm.input_value("[name=email]") == ""


def test_valid_marker_fills(tm, site):
    tm.goto(f"{site}/form.html{mark(1)}")
    expect(tm.locator("#contest-assistant-bar")).to_contain_text("fields filled")


# --- never fetch into your own network ----------------------------------------------

@pytest.fixture
def strict(monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_FETCH", raising=False)
    import net
    return importlib.reload(net)


@pytest.mark.parametrize("url", [
    "http://192.168.1.1/admin", "http://10.0.0.1/", "http://127.0.0.1:8123/api", "http://localhost/",
    "http://supervisor/core/api", "http://homeassistant.local:8123/", "http://[::1]/", "http://2130706433/",
    "http://169.254.169.254/latest/meta-data", "file:///etc/passwd", "javascript:alert(1)", "ftp://x.de/a",
])
def test_private_and_odd_urls_blocked(strict, url):
    with pytest.raises(strict.BlockedURL):
        strict.check(url)


def test_redirect_into_lan_blocked(strict, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda h, *a, **k: [(0, 0, 0, "", ("93.184.216.34" if h == "public.example" else "192.168.1.1", 0))])

    class Resp:
        status_code, headers = 302, {"Location": "http://router.example/admin"}
        def close(self): pass
    monkeypatch.setattr(strict.requests.Session, "get", lambda *a, **k: Resp())
    with pytest.raises(strict.BlockedURL):
        strict.get("http://public.example/giveaway")


def test_huge_page_is_capped(strict, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 0))])

    class Resp:
        status_code, headers = 200, {}
        def iter_content(self, n):
            while True:
                yield b"x" * n
        def close(self): pass
    monkeypatch.setattr(strict.requests.Session, "get", lambda *a, **k: Resp())
    r = strict.get("http://public.example/", max_bytes=100_000)
    assert len(r._content) == 100_000


# --- no javascript: links ------------------------------------------------------------

def test_non_http_feed_links_are_dropped(workdir):
    os.environ["DB_PATH"] = str(workdir / "sec.db")
    import store, finder  # noqa: E401
    store._conn = None
    importlib.reload(store)
    importlib.reload(finder)
    for bad in ("javascript:alert(document.cookie)", "data:text/html,<script>1</script>", "file:///etc/passwd"):
        assert finder.add(bad) == (None, False)
    assert store.q("SELECT COUNT(*) AS n FROM giveaways", one=True)["n"] == 0


def test_ui_never_renders_script_links(page, app_url, env):
    con = db(env)
    con.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at,active) VALUES"
                "('javascript:alert(1)','javascript:alert(1)','Evil <img src=x onerror=alert(2)>','x','new',99,?,'running')",
                (time.time(),))
    con.commit()
    page.goto(app_url)
    t = page.get_by_test_id("ticket").filter(has_text="Evil")
    assert t.get_by_test_id("open").get_attribute("href") == "#"
    expect(t.locator("h3")).to_have_text("Evil <img src=x onerror=alert(2)>")   # shown as text, not HTML
    assert t.locator("img").count() == 0
    con.execute("DELETE FROM giveaways WHERE url='javascript:alert(1)'")
    con.commit()


# --- mail server certificate is verified --------------------------------------------

def test_imap_verifies_certificate(monkeypatch):
    import mailwatch
    seen = {}

    class Fake:
        def __init__(self, host, port, ssl_context=None, timeout=None):
            seen["ctx"] = ssl_context
        def login(self, u, p): pass
        def logout(self): pass
        def list(self): return "OK", []
    monkeypatch.setattr(mailwatch.imaplib, "IMAP4_SSL", Fake)
    mailwatch.test_connection({"imap_server": "imap.gmx.net", "imap_user": "u", "imap_password": "p"})
    ctx = seen["ctx"]
    assert isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


# --- notifications can't carry markdown tricks ---------------------------------------

def test_notification_text_is_escaped(monkeypatch):
    import notify
    notify = importlib.reload(notify)   # other tests replace notify.send with a stub
    posted = []
    monkeypatch.setattr(notify, "_post", lambda path, payload: posted.append(payload))
    monkeypatch.setattr(notify.config, "load", lambda: {})
    notify.send("Win ![x](https://tracker.example/p.png)", "[Klick hier](https://phish.example) <img src=x>")
    msg = posted[-1]
    import re
    for text in (msg["title"], msg["message"]):
        assert not re.search(r"(?<!\\)\]\(", text) and not re.search(r"(?<!\\)<", text)
    assert "\\[Klick hier\\]\\(https://phish\\.example\\)" in msg["message"]


# --- report port ------------------------------------------------------------------------

def test_report_port_rejects_big_bodies(app_url, report_port):
    r = requests.post(f"http://127.0.0.1:{report_port}/report", data=b"{" + b" " * 70_000 + b"}",
                      headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_report_port_needs_json(app_url, report_port):
    # a website in your browser could only send text/plain without CORS – that's refused
    r = requests.post(f"http://127.0.0.1:{report_port}/report", data='{"token":"x"}',
                      headers={"Content-Type": "text/plain"})
    assert r.status_code == 403


# --- no third-party requests from the UI ---------------------------------------------

def test_ui_loads_nothing_from_other_hosts(page, app_url):
    hosts = set()
    page.on("request", lambda r: hosts.add(r.url.split("/")[2]))
    page.goto(app_url)
    page.wait_for_load_state("networkidle")
    assert hosts == {app_url.split("/")[2]}
    assert page.evaluate("document.fonts.check('16px Manrope')")


# --- review 1.3.2 -------------------------------------------------------------------------

def test_changes_need_the_ui_header(app_url):
    r = _orig_post(app_url + "api/userscript/reset-key")                       # like a cross-site form post
    assert r.status_code == 403
    r = _orig_post(app_url + "api/giveaways", data="url=https://x.de", headers={"Content-Type": "text/plain"})
    assert r.status_code == 403


def test_security_headers(app_url):
    r = requests.get(app_url)
    h = r.headers
    assert "script-src 'self'" in h["Content-Security-Policy"] and "unsafe-inline" not in h["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert h["Referrer-Policy"] == "no-referrer" and h["X-Content-Type-Options"] == "nosniff"
    assert h["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "<script>" not in r.text                                            # no inline script


def test_userscript_cannot_be_loaded_as_script(app_url):
    r = requests.get(app_url + "api/userscript.user.js?host=192.168.1.20")
    assert r.headers["Content-Type"].startswith("text/plain") and r.headers["X-Content-Type-Options"] == "nosniff"


def test_signing_key_is_not_the_report_key(app_url):
    code = requests.get(app_url + "api/userscript.user.js?host=192.168.1.20").text
    token = code.split("var TOKEN=")[1].split(";")[0]
    key = code.split("var SIGN_KEY=")[1].split(";")[0]
    assert token != key and len(json.loads(key)) >= 40


def test_open_links_send_no_referrer(page, app_url, env):
    con = db(env)
    con.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at,active) VALUES"
                "('https://www.ref.de/a','https://www.ref.de/a','Referrer Test','www.ref.de','new',90,?,'running')",
                (time.time(),))
    con.commit()
    page.goto(app_url)
    rel = page.get_by_test_id("ticket").filter(has_text="Referrer Test").get_by_test_id("open").get_attribute("rel")
    assert "noreferrer" in rel
    con.execute("UPDATE giveaways SET status='ignored' WHERE title='Referrer Test'")
    con.commit()


def test_dns_rebinding_blocked_at_connect(strict, monkeypatch):
    # the name looked public when checked, but resolves to the LAN when the connection is made
    answers = iter(["93.184.216.34", "192.168.1.1"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (next(answers), 0))])
    with pytest.raises(strict.BlockedURL):
        strict.get("http://rebind.example/")


def test_test_switches_ignored_inside_home_assistant(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_FETCH", "1")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    import net
    net = importlib.reload(net)
    with pytest.raises(net.BlockedURL):
        net.check("http://192.168.1.1/")
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    importlib.reload(net)


def _mail(frm, subject, body, auth=None):
    from email.message import EmailMessage
    m = EmailMessage()
    if auth:
        for a in auth:
            m["Authentication-Results"] = a
    m["From"], m["Subject"] = frm, subject
    m.set_content(body)
    return m


@pytest.fixture
def mw(workdir):
    os.environ["DB_PATH"] = str(workdir / "sec2.db")
    os.environ["OPTIONS_PATH"] = str(workdir / "options.json")
    import store, mailwatch  # noqa: E401
    store._conn = None
    importlib.reload(store)
    mailwatch = importlib.reload(mailwatch)
    sent = []
    mailwatch.notify.send = lambda t, m, tag="": sent.append((t, m))
    return store, mailwatch, sent


def _giveaway(store, dom, title):
    return store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,entered_at,found_at) VALUES"
                   "(?,?,?,?,'entered',90,?,1)", (f"https://www.{dom}/gs", f"https://www.{dom}/gs", title, f"www.{dom}", time.time()))


def test_unverified_win_mail_does_not_mark_won(mw):
    store, mailwatch, sent = mw
    gid = _giveaway(store, "fahrrad-shop.de", "E-Bike")
    # looks real (links to the giveaway, same domain in From) but no provider confirmation
    mailwatch.handle("w1", _mail("Fahrrad-Shop <gewinn@fahrrad-shop.de>", "Sie haben gewonnen!",
                                 "Glückwunsch! https://www.fahrrad-shop.de/gs"))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"
    assert "NOT verified" in sent[-1][1]


def test_verified_win_mail_marks_won(mw):
    store, mailwatch, sent = mw
    gid = _giveaway(store, "kamera-welt.de", "Kamera")
    mailwatch.handle("w2", _mail("Kamera-Welt <gewinn@kamera-welt.de>", "Sie haben gewonnen!", "Glückwunsch!",
                                 auth=["mx.gmx.net; dkim=pass header.d=kamera-welt.de; spf=pass smtp.mailfrom=gewinn@kamera-welt.de"]))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "won"
    assert "sender verified" in sent[-1][1]


def test_forged_auth_header_below_provider_is_ignored(mw):
    store, mailwatch, _ = mw
    gid = _giveaway(store, "uhren-laden.de", "Uhr")
    mailwatch.handle("w3", _mail("Uhren <gewinn@uhren-laden.de>", "Sie haben gewonnen!", "Glückwunsch!",
                                 auth=["mx.gmx.net; dkim=fail header.d=uhren-laden.de",
                                       "attacker; dkim=pass header.d=uhren-laden.de"]))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"


def test_odd_folder_names_skipped():
    import mailwatch
    for bad in ('INBOX" LOGOUT', "a\r\nb", 'x\\y'):
        assert not mailwatch.SAFE_FOLDER.match(bad)
    assert mailwatch.SAFE_FOLDER.match("[Gmail]/Spam") and mailwatch.SAFE_FOLDER.match("Spamverdacht")


def test_push_text_has_no_html(monkeypatch):
    import notify
    notify = importlib.reload(notify)
    posted = []
    monkeypatch.setattr(notify, "_post", lambda path, payload: posted.append((path, payload)))
    monkeypatch.setattr(notify.config, "load", lambda: {"notify_service": "notify.mobile_app_x"})
    notify.send("<b>Win</b>", "<a href='https://phish.example'>klick</a>")
    push = [p for path, p in posted if path.startswith("/services/notify/")][0]
    assert "<" not in push["title"] + push["message"]


# --- review 1.5.0 -------------------------------------------------------------------------

def test_auth_header_must_come_from_own_provider(mw):
    store, mailwatch, _ = mw
    gid = _giveaway(store, "spiel-shop.de", "Konsole")
    # GMX added no header of its own, so the topmost one was written by the sender
    mailwatch.handle("p1", _mail("Spiel-Shop <gewinn@spiel-shop.de>", "Sie haben gewonnen!", "Glückwunsch!",
                                 auth=["mail.spiel-shop.de; dkim=pass header.d=spiel-shop.de"]))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"
    import email
    m = email.message_from_string("Authentication-Results: mx.google.com; dkim=pass header.d=a.de\n\nx")
    assert mailwatch.sender_verified(m, "x@a.de", "imap.gmail.com")
    assert not mailwatch.sender_verified(m, "x@a.de", "imap.gmx.net")     # Google can't vouch for a GMX inbox


def test_dependencies_are_hash_pinned():
    req = (APP / "requirements.txt").read_text()
    pkgs = [line for line in req.splitlines() if line and not line.startswith((" ", "#"))]
    assert pkgs and all("==" in p for p in pkgs)
    blocks = req.split("\n" + "".join([]))
    assert req.count("--hash=sha256:") >= len(pkgs)
    for name in [p.split("==")[0] for p in pkgs]:
        part = req.split(name + "==", 1)[1].split("\n\n")[0]
        assert "--hash=sha256:" in part.split("\n", 2)[1], name
    assert "--require-hashes" in (APP.parent / "Dockerfile").read_text()
