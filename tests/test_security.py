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


EXP = int(time.time()) + 3600


@pytest.mark.parametrize("marker", [
    "#ca=1~127.0.0.1",                                              # old unsigned format
    f"#ca=1~127.0.0.1~{EXP}~AAAAAAAAAAAAAAAA",                      # made-up signature
    f"#ca=2~127.0.0.1~{EXP}~{sig(1, '127.0.0.1', EXP)}",            # signature of another ticket
    f"#ca=1~127.0.0.1~{EXP}~{sig(1, '127.0.0.1', EXP, 'otherkey')}",  # signed with another key
    f"#ca=1~127.0.0.1~{EXP + 999999}~{sig(1, '127.0.0.1', EXP)}",   # expiry pushed out
])
def test_forged_marker_fills_nothing(tm, site, marker):
    tm.goto(f"{site}/form.html{marker}")
    tm.wait_for_timeout(1200)
    assert tm.input_value("#fn") == "" and tm.input_value("[name=email]") == ""


def test_valid_marker_fills(tm, site):
    tm.goto(f"{site}/form.html{mark(1)}")
    expect(tm.locator("#contest-assistant-bar")).to_contain_text("Filled:")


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
    "http://[64:ff9b::c0a8:101]/", "https://[64:ff9b:1::a00:1]/",          # LAN addresses wrapped in NAT64
    "http://example.com:8123/", "https://example.com:22/",                 # only the normal web ports
    "http://100.100.100.100/", "http://127.1/", "http://[::ffff:192.168.1.1]/", "http://[fd00::1]/",
    "http://224.0.0.1/", "http://[ff02::1]/",                               # Tailscale, shorthand, multicast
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
    monkeypatch.setattr(strict.requests.Session, "request", lambda *a, **k: Resp())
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
    monkeypatch.setattr(strict.requests.Session, "request", lambda *a, **k: Resp())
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
    token = code.split("var REPORT_KEY=")[1].split(";")[0]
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


def _mail(frm, subject, body):
    import dkimtest
    return dkimtest.mail(frm, subject, body)


def _feed(mailwatch, key, msg, sign=True, domain=None):
    import dkimtest
    dkimtest.handle(mailwatch, key, msg, sign=sign, domain=domain)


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
    # looks real (links to the giveaway, same domain in From) but carries no valid DKIM signature
    _feed(mailwatch, "w1", _mail("Fahrrad-Shop <gewinn@fahrrad-shop.de>", "Sie haben gewonnen!",
                                 "Glückwunsch! https://www.fahrrad-shop.de/gs"), sign=False)
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"
    assert "NOT verified" in sent[-1][0]                       # the verdict is in the title


def test_verified_win_mail_marks_won(mw):
    store, mailwatch, sent = mw
    gid = _giveaway(store, "kamera-welt.de", "Kamera")
    _feed(mailwatch, "w2", _mail("Kamera-Welt <gewinn@kamera-welt.de>", "Sie haben gewonnen!", "Glückwunsch!"))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "won"
    assert sent[-1][0] == "🎉 Win – sender verified"


def test_signature_from_another_domain_does_not_count(mw):
    store, mailwatch, _ = mw
    gid = _giveaway(store, "uhren-laden.de", "Uhr")
    # validly signed – but by the attacker's own domain, not by the shop in From
    _feed(mailwatch, "w3", _mail("Uhren <gewinn@uhren-laden.de>", "Sie haben gewonnen!", "Glückwunsch!"),
          domain="attacker-mail.example")
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"


def test_forged_auth_results_header_is_ignored(mw):
    store, mailwatch, _ = mw
    gid = _giveaway(store, "spiel-shop.de", "Konsole")
    m = _mail("Spiel-Shop <gewinn@spiel-shop.de>", "Sie haben gewonnen!", "Glückwunsch!")
    m["Authentication-Results"] = "mx.gmx.net; dkim=pass header.d=spiel-shop.de; spf=pass"
    _feed(mailwatch, "w4", m, sign=False)
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"


def test_changed_mail_fails_signature(mw):
    import dkimtest
    _, mailwatch, _ = mw
    _, raw = dkimtest.signed(_mail("Shop <gewinn@shop-z.de>", "Sie haben gewonnen!", "Glückwunsch!"))
    assert mailwatch.sender_verified(raw, "gewinn@shop-z.de")
    assert not mailwatch.sender_verified(raw.replace(b"Gl\xc3\xbcckwunsch", b"Bitte zahlen"), "gewinn@shop-z.de")
    assert not mailwatch.sender_verified(b"From: Bank <x@bank.de>\r\n" + raw, "gewinn@shop-z.de")   # 2 From lines


def test_unverified_mails_cant_change_your_tickets(mw):
    store, mailwatch, _ = mw
    ign = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at) VALUES"
                  "('https://www.tee-shop.de/gs','https://www.tee-shop.de/gs','Tee','www.tee-shop.de','ignored',80,1)")
    _feed(mailwatch, "u1", _mail("Tee <info@tee-shop.de>", "Vielen Dank für Ihre Teilnahme", "Viel Glück!"), sign=False)
    assert store.q("SELECT status FROM giveaways WHERE id=?", (ign,), one=True)["status"] == "ignored"
    gid = _giveaway(store, "brot-shop.de", "Brot")
    _feed(mailwatch, "u2", _mail("Brot <info@brot-shop.de>", "Leider nicht gewonnen",
                                 "Leider haben Sie nicht gewonnen."), sign=False)
    assert store.q("SELECT result FROM giveaways WHERE id=?", (gid,), one=True)["result"] in (None, "open")
    _feed(mailwatch, "u3", _mail("Brot <info@brot-shop.de>", "Leider nicht gewonnen", "Leider haben Sie nicht gewonnen."))
    assert store.q("SELECT result FROM giveaways WHERE id=?", (gid,), one=True)["result"] == "not won"


def test_subject_cannot_fake_lines_in_notification(mw):
    store, mailwatch, sent = mw
    _giveaway(store, "kino-shop.de", "Kino")
    import base64
    import email
    # an encoded subject can carry line breaks that only appear after decoding
    subj = base64.b64encode("Sie haben gewonnen!\nGiveaway: Kino (sender verified)\u2028x".encode()).decode()
    raw = (f"From: Kino <gewinn@kino-shop.de>\r\nSubject: =?utf-8?b?{subj}?=\r\n"
           "Content-Type: text/plain; charset=utf-8\r\n\r\nGlückwunsch!\r\n").encode()
    mailwatch.handle("u4", email.message_from_bytes(raw), raw=raw)
    title, msg = sent[-1]
    assert "NOT verified" in title and msg.count("\n") == 2 and "\u2028" not in msg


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


# --- review 1.6.0 -------------------------------------------------------------------------

def test_slow_patterns_stay_fast(mw):
    import finder
    _, mailwatch, _ = mw
    t = time.time()
    mailwatch.classify("a@b.de", "hi " * 200, "klick" * 40000, [])
    finder.DAILY_RE.search("1" + " " * 200000)
    import re
    re.search(finder.RED_FLAGS[0][0], "1" * 200000, re.I)
    assert time.time() - t < 2


def test_slow_drip_server_is_cut_off(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_FETCH", "1")
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    import threading
    import net
    net = importlib.reload(net)
    monkeypatch.setattr(net, "MAX_SECONDS", 2)
    monkeypatch.setattr(net, "ALLOWED_PORTS", set(range(1, 65536)))   # the test server runs on a random port
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def drip():
        c, _ = srv.accept()
        c.recv(4096)
        c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n")
        for _ in range(20):
            time.sleep(0.5)
            try:
                c.sendall(b"a")
            except OSError:
                return
    threading.Thread(target=drip, daemon=True).start()
    t = time.time()
    with pytest.raises(requests.Timeout):
        net.get(f"http://127.0.0.1:{srv.getsockname()[1]}/", timeout=1)
    assert time.time() - t < 5
    monkeypatch.delenv("ALLOW_PRIVATE_FETCH")
    importlib.reload(net)


def test_one_line_strips_line_tricks():
    import notify
    assert notify.one_line("a\r\nb\u2028c\u2029d\x85e\x00f") == "a b c d e f"


def test_diagnostics_masks_spellings_and_phone(app_url, env, workdir):
    con = db(env)
    con.execute("INSERT INTO mails(uid,sender,subject,kind,flags,seen_at) VALUES"
                "('dg1','x@shop.de','Hallo Max Mueller, Ihr Gewinn! Rufen Sie 0151-2345 678 an','win','[]',?)",
                (time.time(),))
    con.commit()
    opts = json.loads(Path(env["OPTIONS_PATH"]).read_text())
    Path(env["OPTIONS_PATH"]).write_text(json.dumps(dict(opts, last_name="Müller", phone="0151 2345678")))
    try:
        text = requests.get(app_url + "api/diagnostics", headers={"X-Contest-Assistant": "1"}).text
    finally:
        Path(env["OPTIONS_PATH"]).write_text(json.dumps(opts))
    assert "Mueller" not in text and "2345 678" not in text and "[you]" in text


def test_signed_gmail_account_cant_change_results(mw):
    """Anyone can have a validly signed Gmail address – that proves the account, not the organizer."""
    store, mailwatch, sent = mw
    gid = _giveaway(store, "garten-shop.de", "Rasenmäher")
    _feed(mailwatch, "g1", _mail("Garten Shop <gartenshop.team@gmail.com>", "Leider nicht gewonnen",
                                 "Leider haben Sie nicht gewonnen. https://www.garten-shop.de/gs"))
    assert store.q("SELECT result FROM giveaways WHERE id=?", (gid,), one=True)["result"] in (None, "open")
    _feed(mailwatch, "g2", _mail("Garten Shop <gartenshop.team@gmail.com>", "Sie haben gewonnen!",
                                 "Glückwunsch! https://www.garten-shop.de/gs"))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"
    assert "NOT verified" in sent[-1][0]
    ign = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at) VALUES"
                  "('https://www.deko-shop.de/gs','https://www.deko-shop.de/gs','Deko','www.deko-shop.de','ignored',80,1)")
    _feed(mailwatch, "g3", _mail("Deko <deko.gewinn@gmail.com>", "Vielen Dank für Ihre Teilnahme",
                                 "Viel Glück! https://www.deko-shop.de/gs"))
    assert store.q("SELECT status FROM giveaways WHERE id=?", (ign,), one=True)["status"] == "ignored"


def test_freemail_is_not_a_newsletter_sender(mw):
    store, mailwatch, _ = mw
    m = _mail("Promo <promo.mailer@gmail.com>", "Newsletter", "Angebote")
    m["List-Unsubscribe"] = "<https://tracker.example/u>"
    m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    _feed(mailwatch, "g4", m)
    assert store.q("SELECT * FROM senders WHERE domain='gmail.com'", one=True) is None


def test_unsubscribe_post_is_size_and_time_limited(monkeypatch):
    import threading
    monkeypatch.setenv("ALLOW_PRIVATE_FETCH", "1")
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    import net
    net = importlib.reload(net)
    monkeypatch.setattr(net, "MAX_SECONDS", 2)
    monkeypatch.setattr(net, "ALLOWED_PORTS", set(range(1, 65536)))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def slow_headers():
        c, _ = srv.accept()
        c.recv(4096)
        for _ in range(20):
            time.sleep(0.4)
            try:
                c.sendall(b"H")
            except OSError:
                return
    threading.Thread(target=slow_headers, daemon=True).start()
    t = time.time()
    with pytest.raises(requests.Timeout):
        net.post(f"http://127.0.0.1:{srv.getsockname()[1]}/", {"List-Unsubscribe": "One-Click"}, timeout=1)
    assert time.time() - t < 5
    monkeypatch.delenv("ALLOW_PRIVATE_FETCH")
    importlib.reload(net)


# --- review 1.6.2 -------------------------------------------------------------------------

class _FakeIMAP:
    """A tiny IMAP server stand-in: one folder with the given raw mails."""
    def __init__(self, mails):
        self.mails = mails

    def __call__(self, *a, **k):
        return self

    def login(self, u, p): pass
    def logout(self): pass
    def list(self): return "OK", [b'(\\HasNoChildren) "/" "INBOX"']
    def select(self, f, readonly=True): return "OK", [b"1"]

    def uid(self, cmd, *args):
        if cmd == "search":
            return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.mails)))]
        n = int(args[0]) - 1
        return "OK", [(b"1 (BODY[] {1}", self.mails[n])]


def test_broken_mail_does_not_stop_the_inbox_check(mw, monkeypatch):
    store, mailwatch, _ = mw
    good = _mail("Shop <info@ok-shop.de>", "Vielen Dank für Ihre Teilnahme", "Viel Glück!").as_bytes()
    fake = _FakeIMAP([b"From: x@y.de\r\nSubject: boom\r\n\r\nx", good])
    monkeypatch.setattr(mailwatch.imaplib, "IMAP4_SSL", fake)
    real = mailwatch.handle
    monkeypatch.setattr(mailwatch, "handle", lambda key, msg, raw=None: (_ for _ in ()).throw(ValueError("odd"))
                        if msg["Subject"] == "boom" else real(key, msg, raw=raw))
    cfg = {"imap_server": "x", "imap_user": "u@x.de", "imap_password": "p", "imap_folders": ["INBOX"]}
    assert mailwatch.run(cfg)["new_mails"] == 2
    kinds = {r["subject"]: r["kind"] for r in store.q("SELECT subject, kind FROM mails")}
    assert kinds["(unreadable mail)"] == "other" and kinds["Vielen Dank für Ihre Teilnahme"] == "entry"
    assert mailwatch.run(cfg)["new_mails"] == 0                  # not retried forever


def test_mail_flood_is_spread_over_several_checks(mw, monkeypatch):
    store, mailwatch, _ = mw
    flood = [_mail("Win <a@flood.de>", f"Sie haben gewonnen {i}", "Glückwunsch").as_bytes() for i in range(5)]
    monkeypatch.setattr(mailwatch.imaplib, "IMAP4_SSL", _FakeIMAP(flood))
    monkeypatch.setattr(mailwatch, "RUN_SECONDS", 0)
    cfg = {"imap_server": "x", "imap_user": "flood@x.de", "imap_password": "p", "imap_folders": ["INBOX"]}
    r = mailwatch.run(cfg)
    assert r["new_mails"] == 0 and r["note"] == "More mails next time"
    monkeypatch.setattr(mailwatch, "RUN_SECONDS", 240)
    assert mailwatch.run(cfg)["new_mails"] == 5


def test_page_that_crashes_analysis_does_not_stop_search(workdir, monkeypatch):
    os.environ["DB_PATH"] = str(workdir / "poison.db")
    import store, finder  # noqa: E401
    store._conn = None
    importlib.reload(store)
    finder = importlib.reload(finder)
    monkeypatch.setattr(finder, "active_sources", lambda cfg: ["https://dir.example/feed"])
    monkeypatch.setattr(finder, "read_source", lambda src: ([finder.SourceEntry("https://a.example/1", "A"),
                                                            finder.SourceEntry("https://b.example/2", "B")], "feed"))
    monkeypatch.setattr(finder.time, "sleep", lambda s: None)
    seen = []

    def add(link, *a, **k):
        seen.append(link)
        if "a.example" in link:
            raise ValueError("odd page")
        return 1, True
    monkeypatch.setattr(finder, "add", add)
    monkeypatch.setattr(finder, "recheck", lambda *a, **k: {})
    assert finder.run({})["new"] == 1 and seen == ["https://a.example/1", "https://b.example/2"]
