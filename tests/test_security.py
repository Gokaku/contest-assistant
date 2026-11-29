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
    monkeypatch.setattr(strict.requests, "get", lambda *a, **k: Resp())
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
    monkeypatch.setattr(strict.requests, "get", lambda *a, **k: Resp())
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
