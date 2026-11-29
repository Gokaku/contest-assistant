"""1.3.0: auto-fill userscript, entry reports, thank-you mails, 'Did you enter?' – and the safety rules."""
import json
import sqlite3
import sys
import time
from email.message import EmailMessage
from pathlib import Path

import pytest
import requests
from playwright.sync_api import expect

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"
SHOTS = Path(__file__).resolve().parent / "screenshots"
SHOTS.mkdir(exist_ok=True)

GM_STUBS = """
window.__gm = {store:{}, reqs:[]};
window.GM_getValue = (k, d) => (k in __gm.store ? JSON.parse(JSON.stringify(__gm.store[k])) : d);
window.GM_setValue = (k, v) => { __gm.store[k] = v; };
window.GM_getTab = cb => cb(JSON.parse(sessionStorage.getItem('__gmtab') || '{}'));
window.GM_saveTab = t => sessionStorage.setItem('__gmtab', JSON.stringify(t));
window.GM_registerMenuCommand = (n, f) => { window.__gmMenu = f; };
window.GM_xmlhttpRequest = o => { __gm.reqs.push({url:o.url, data:o.data}); setTimeout(() => o.onload({status:200, responseText:'{"ok":true}'}), 10); };
"""


def profile(**kw):
    from conftest import PROFILE
    return dict(PROFILE, **kw)


def script(phone=""):
    sys.path.insert(0, str(APP))
    import userscript
    cfg = profile(phone=phone)
    return userscript.build(cfg, "http://127.0.0.1:1/report", "TESTTOKEN", "127.0.0.1", https_only=False)


def sig(gid, host, token="TESTTOKEN"):
    import base64
    import hashlib
    import hmac
    mac = hmac.new(token.encode(), f"{gid}~{host}".encode(), hashlib.sha256).digest()[:12]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def mark(gid, host="127.0.0.1"):
    return f"#ca={gid}~{host}~{sig(gid, host)}"


def db(env):
    return sqlite3.connect(env["DB_PATH"])


def add(app_url, site, page):
    r = requests.post(app_url + "api/giveaways", json={"url": f"{site}/{page}"}, timeout=30).json()
    return r["id"]


@pytest.fixture
def tm_page(browser):
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    ctx.add_init_script(GM_STUBS + script(phone="0151 2345678"))
    pg = ctx.new_page()
    yield pg
    ctx.close()


def test_fills_only_visible_fields_and_reports_on_submit(tm_page, app_url, site, env, report_port):
    gid = add(app_url, site, "form.html")
    tm_page.goto(f"{site}/form.html{mark(gid)}")
    expect(tm_page.locator("#contest-assistant-bar")).to_contain_text("fields filled")
    assert "#ca=" not in tm_page.url                                     # marker removed right away
    v = tm_page.input_value
    assert v("#fn") == "Max" and v("[name=lastname]") == "Muster" and v("[name=email]") == "max.gs@example.de"
    assert v("[name=tel_required]") == "0151 2345678"                   # required phone: filled
    assert v("[name=tel_optional]") == ""                               # optional phone: left empty
    for honeypot in ("phone_hidden", "street_hidden", "city_tiny", "zip_transparent", "street_clipped",
                     "city_covered", "birthday_optional"):
        assert v(f"[name={honeypot}]") == "", honeypot                  # hidden / optional fields never get data
    assert not tm_page.is_checked("[name=tb]")                          # consent stays yours
    tm_page.screenshot(path=SHOTS / "10_autofill.png", full_page=True)

    tm_page.get_by_role("button", name="Jetzt teilnehmen").click()
    tm_page.wait_for_function("window.__gm.reqs.length > 0")
    req = tm_page.evaluate("window.__gm.reqs[0]")
    body = json.loads(req["data"])
    assert body["token"] == "TESTTOKEN"
    assert body["reports"][0]["id"] == gid
    assert body["reports"][0]["url"].endswith("/form.html") and "#" not in body["reports"][0]["url"]
    assert set(body["reports"][0]) == {"id", "url", "at"}               # nothing personal in the report
    expect(tm_page.locator("#contest-assistant-bar")).to_contain_text("Marked as entered")

    # the add-on accepts it with its real key
    token = db(env).execute("SELECT value FROM settings WHERE key='report_token'").fetchone()
    token = json.loads(token[0]) if token else requests.get(app_url + "api/status").json() and None
    if token is None:
        requests.get(app_url + "api/userscript.user.js?host=127.0.0.1")
        token = json.loads(db(env).execute("SELECT value FROM settings WHERE key='report_token'").fetchone()[0])
    r = requests.post(f"http://127.0.0.1:{report_port}/report", json=dict(body, token=token), timeout=10)
    assert r.json() == {"ok": True, "marked": 1}
    st = db(env).execute("SELECT status, entries FROM giveaways WHERE id=?", (gid,)).fetchone()
    assert st == ("entered", 1)


def test_nothing_filled_without_marker(tm_page, site):
    tm_page.goto(f"{site}/form.html")
    tm_page.wait_for_timeout(1500)
    assert tm_page.input_value("#fn") == "" and tm_page.input_value("[name=email]") == ""


def test_nothing_filled_on_sibling_host(tm_page, site):
    tm_page.goto(f"{site}/form.html{mark(1, 'other.0.0.1')}")   # signed for another host
    tm_page.wait_for_timeout(1500)
    assert tm_page.input_value("#fn") == ""


def test_opening_button_is_not_a_submit(tm_page, app_url, site, workdir):
    (workdir / "sites" / "steps.html").write_text(
        '<html><head><meta charset="utf-8"></head><body><button id="open">Jetzt teilnehmen</button>'
        '<form onsubmit="event.preventDefault()"><input name="vorname" placeholder="Vorname"></form></body></html>')
    tm_page.goto(f"{site}/steps.html{mark(999)}")
    expect(tm_page.locator("#contest-assistant-bar")).to_contain_text("fields filled")
    tm_page.click("#open")                       # outside the filled form: just opens a step
    tm_page.wait_for_timeout(800)
    assert tm_page.evaluate("window.__gm.reqs.length") == 0


def test_nothing_filled_on_other_domain(tm_page, site):
    tm_page.goto(f"{site}/form.html{mark(1, 'evil-giveaways.biz')}")   # marker for another site, e.g. after a redirect
    tm_page.wait_for_timeout(1500)
    assert tm_page.input_value("#fn") == ""


def test_wrong_key_clears_queue(browser, site):
    ctx = browser.new_context()
    ctx.add_init_script(GM_STUBS.replace("o.onload({status:200", "o.onload({status:403") + script())
    pg = ctx.new_page()
    pg.goto(f"{site}/form.html{mark(5)}")
    expect(pg.locator("#contest-assistant-bar")).to_contain_text("fields filled")
    pg.get_by_role("button", name="Jetzt teilnehmen").click()
    expect(pg.locator("#contest-assistant-bar")).to_contain_text("new key")
    assert pg.evaluate("window.__gm.store.queue.length") == 0
    ctx.close()


def test_https_only_by_default():
    sys.path.insert(0, str(APP))
    import userscript
    code = userscript.build(profile(), "http://h:8098/report", "T", "h")
    assert "var HTTPS_ONLY=true;" in code and "unsafeWindow" not in code and "@grant        none" not in code


def test_bookmarklet_skips_hidden_fields(page, site):
    sys.path.insert(0, str(APP))
    import bookmarklet
    page.goto(f"{site}/form.html")
    page.evaluate(bookmarklet.build(profile(phone="0151 2345678")))
    assert page.input_value("#fn") == "Max"
    for honeypot in ("phone_hidden", "street_hidden", "city_tiny", "zip_transparent", "street_clipped",
                     "city_covered", "birthday_optional"):
        assert page.input_value(f"[name={honeypot}]") == "", honeypot


def test_report_rules(app_url, site, env, report_port):
    requests.get(app_url + "api/userscript.user.js?host=127.0.0.1")
    token = json.loads(db(env).execute("SELECT value FROM settings WHERE key='report_token'").fetchone()[0])
    url = f"http://127.0.0.1:{report_port}/report"
    assert requests.post(url, json={"token": "wrong", "reports": []}).status_code == 403
    assert requests.get(f"http://127.0.0.1:{report_port}/").status_code == 404      # nothing else exposed
    assert requests.get(app_url.replace("/", "/", 1) + "api/status").ok               # (ingress app unaffected)

    gid = add(app_url, site, "advent.html")
    # an id whose domain doesn't match the page is ignored
    r = requests.post(url, json={"token": token, "reports": [{"id": gid, "url": "https://other.example/x"}]}).json()
    assert r["marked"] == 0
    r = requests.post(url, json={"token": token, "reports": [{"id": True, "url": ""}]}).json()
    assert r["marked"] == 0
    day1 = time.time() * 1000 - 86400 * 1000
    requests.post(url, json={"token": token, "reports": [{"id": gid, "url": f"{site}/advent.html", "at": day1}]})
    requests.post(url, json={"token": token, "reports": [{"id": gid, "url": f"{site}/advent.html"}]})
    requests.post(url, json={"token": token, "reports": [{"id": gid, "url": f"{site}/advent.html"}]})  # same day
    assert db(env).execute("SELECT status, entries FROM giveaways WHERE id=?", (gid,)).fetchone() == ("entered", 2)


def test_userscript_endpoint_rejects_bad_host(app_url):
    r = requests.get(app_url + "api/userscript.user.js?host=evil.com%0A//%20@connect%20*")
    assert r.status_code == 400


def test_thank_you_mail_marks_entered(env, workdir):
    import importlib
    import os
    os.environ["DB_PATH"] = env["DB_PATH"]
    os.environ["OPTIONS_PATH"] = env["OPTIONS_PATH"]
    sys.path.insert(0, str(APP))
    import store, mailwatch, notify  # noqa: E401
    store._conn = None
    importlib.reload(store)
    importlib.reload(mailwatch)
    mailwatch.notify.send = lambda *a, **k: None
    gid = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at) VALUES"
                  "('https://www.toaster-welt.de/gs','https://www.toaster-welt.de/gs','Toaster','www.toaster-welt.de','new',80,?)",
                  (time.time(),))
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "Toaster-Welt <info@toaster-welt.de>", "Vielen Dank für Ihre Teilnahme"
    msg.set_content("Ihre Teilnahme ist eingegangen. Viel Glück!")
    mailwatch.handle("thanks1", msg)
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "entered"
    assert store.q("SELECT kind FROM mails WHERE uid='thanks1'", one=True)["kind"] == "entry"

    gid2 = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at) VALUES"
                   "('https://www.kaffee-shop.de/gs','https://www.kaffee-shop.de/gs','Kaffee','www.kaffee-shop.de','new',80,?)",
                   (time.time(),))
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "Kaffee-Shop <news@kaffee-shop.de>", "Vielen Dank für Ihre Teilnahme!"
    msg.set_content("Bitte bestätigen Sie noch Ihre E-Mail-Adresse über den Bestätigungslink.")
    mailwatch.handle("doi1", msg)
    assert store.q("SELECT kind FROM mails WHERE uid='doi1'", one=True)["kind"] == "confirmation"
    assert store.q("SELECT status FROM giveaways WHERE id=?", (gid2,), one=True)["status"] == "entered"


def test_open_link_marker_only_for_legit(page, app_url, site, env):
    gid = add(app_url, site, "form.html") if False else None
    con = db(env)
    con.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at,active) VALUES"
                "('https://www.legit.de/a','https://www.legit.de/a','Legit Laptop','www.legit.de','new',90,?,'running'),"
                "('https://dodgy.biz/a','https://dodgy.biz/a','Dodgy Phone','dodgy.biz','filtered',20,?,'running')",
                (time.time(), time.time()))
    con.commit()
    page.goto(app_url)
    link = page.get_by_test_id("ticket").filter(has_text="Legit Laptop").get_by_test_id("open")
    href = link.get_attribute("href")
    assert "#ca=" in href and "~legit.de~" in href
    page.get_by_role("tab", name="Filtered out").click()
    link2 = page.get_by_test_id("ticket").filter(has_text="Dodgy Phone").get_by_test_id("open")
    assert "#ca=" not in link2.get_attribute("href")


def test_did_you_enter_prompt(page, app_url, env):
    gid = db(env).execute("SELECT id FROM giveaways WHERE title='Legit Laptop'").fetchone()[0]
    page.goto(app_url)
    page.evaluate(f"sessionStorage.setItem('ca-pending', JSON.stringify({{id:{gid}, title:'Legit Laptop', at: Date.now()-60000}}))")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("#ask")).to_contain_text("Did you enter “Legit Laptop”?")
    page.screenshot(path=SHOTS / "11_did_you_enter.png")
    page.get_by_role("button", name="Yes, entered").click()
    expect(page.locator("#toast")).to_have_text("Marked as entered")
    assert db(env).execute("SELECT status FROM giveaways WHERE id=?", (gid,)).fetchone()[0] == "entered"


def test_setup_script_panel(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    page.get_by_label("Home Assistant address in your home network").fill("192.168.1.20")
    href = page.locator("#instscript").get_attribute("href")
    assert href.startswith("api/userscript.user.js?host=192.168.1.20&port=")
    code = requests.get(app_url + href).text
    assert "// @connect      192.168.1.20" in code and "http://192.168.1.20:" in code
    page.locator("#script").screenshot(path=SHOTS / "12_script_setup.png")
