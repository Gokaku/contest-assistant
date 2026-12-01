"""1.3.0: auto-fill userscript, entry reports, thank-you mails, 'Did you enter?' – and the safety rules."""
import json
import re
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

# Tampermonkey API stubs. GM_info says "isolated" (sandboxMode js); the request stub plays the add-on:
# it answers /ping with the proof for TESTTOKEN, like the real add-on does with its key.
GM_STUBS = """
window.__gm = {store:{}, reqs:[], post:200, proofKey:'TESTTOKEN'};
window.GM_info = {sandboxMode:'js', injectInto:'content', script:{version:'test'}};
window.GM_getValue = (k, d) => (k in __gm.store ? JSON.parse(JSON.stringify(__gm.store[k])) : d);
window.GM_setValue = (k, v) => { __gm.store[k] = v; };
window.GM_getTab = cb => setTimeout(() => cb(JSON.parse(sessionStorage.getItem('__gmtab') || '{}')), 5);
window.GM_saveTab = t => sessionStorage.setItem('__gmtab', JSON.stringify(t));
window.GM_registerMenuCommand = (n, f) => { window.__gmMenu = f; };
window.__b64 = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\\+/g,'-').replace(/\\//g,'_').replace(/=+$/,'');
window.GM_xmlhttpRequest = o => {
  __gm.reqs.push({url:o.url, method:o.method, data:o.data, anonymous:o.anonymous});
  if (o.url.includes('/ping?c=')) {
    const c = new URL(o.url).searchParams.get('c'), enc = new TextEncoder();
    crypto.subtle.importKey('raw', enc.encode(__gm.proofKey), {name:'HMAC', hash:'SHA-256'}, false, ['sign'])
      .then(k => crypto.subtle.sign('HMAC', k, enc.encode('ping:' + c)))
      .then(b => o.onload({status:200, responseText: JSON.stringify({ok:true, proof: __b64(b)})}));
    return;
  }
  setTimeout(() => o.onload({status:__gm.post, responseText:'{"ok":true}'}), 10);
};
"""


def profile(**kw):
    from conftest import PROFILE
    return dict(PROFILE, **kw)


def script(phone="", **cfg):
    sys.path.insert(0, str(APP))
    import userscript
    return userscript.build(profile(phone=phone, **cfg), "http://127.0.0.1:1", "TESTTOKEN", "127.0.0.1",
                            https_only=False, sign_key="TESTSIGN")


def b64(raw):
    import base64
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def sig(gid, host, exp, key="TESTSIGN"):
    import hashlib
    import hmac
    return b64(hmac.new(key.encode(), f"{gid}~{host}~{exp}".encode(), hashlib.sha256).digest()[:12])


def mark(gid, host="127.0.0.1", exp=None, key="TESTSIGN"):
    exp = int(time.time()) + 3600 if exp is None else exp
    return f"#ca={gid}~{host}~{exp}~{sig(gid, host, exp, key)}"


def signed_report(token, reports, ts=None, nonce=None, payload=None):
    """What the script posts: the reports, signed with the key – the key itself is not in it."""
    import hashlib
    import hmac
    import secrets
    payload = json.dumps(reports) if payload is None else payload
    ts = int(time.time() * 1000) if ts is None else ts
    nonce = nonce or secrets.token_urlsafe(16)
    mac = b64(hmac.new(token.encode(), f"{ts}.{nonce}.{payload}".encode(), hashlib.sha256).digest())
    return {"payload": payload, "ts": ts, "nonce": nonce, "mac": mac}


def real_token(app_url, env):
    requests.get(app_url + "api/userscript.user.js?host=127.0.0.1", timeout=10)
    return json.loads(db(env).execute("SELECT value FROM settings WHERE key='report_token'").fetchone()[0])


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
    pg.asked = []
    pg.on("dialog", lambda d: (pg.asked.append(d.message), d.accept()))
    yield pg
    ctx.close()


def bar(pg):
    return pg.locator("#contest-assistant-bar")


def test_fills_only_visible_fields_and_reports_on_submit(tm_page, app_url, site, env, report_port):
    gid = add(app_url, site, "form.html")
    tm_page.goto(f"{site}/form.html{mark(gid)}")
    expect(bar(tm_page)).to_contain_text("Filled: first name, last name, email")
    assert "#ca=" not in tm_page.url                                     # marker removed right away
    v = tm_page.input_value
    assert v("#fn") == "Max" and v("[name=lastname]") == "Muster" and v("[name=email]") == "max.gs@example.de"
    assert v("[name=tel_required]") == ""                               # phone only after you tap
    tm_page.get_by_role("button", name="Fill address").click()
    expect(bar(tm_page)).to_contain_text("No empty address fields")      # all address fields here are traps
    tm_page.get_by_role("button", name="Fill phone & birth date (required fields only)").click()
    assert v("[name=tel_required]") == "0151 2345678"                   # required phone: filled
    assert v("[name=tel_optional]") == ""                               # optional phone: left empty
    for honeypot in ("phone_hidden", "street_hidden", "city_tiny", "zip_transparent", "street_clipped",
                     "city_covered", "birthday_optional"):
        assert v(f"[name={honeypot}]") == "", honeypot                  # hidden / optional fields never get data
    assert not tm_page.is_checked("[name=tb]")                          # consent stays yours
    tm_page.screenshot(path=SHOTS / "10_autofill.png", full_page=True)

    tm_page.get_by_role("button", name="Jetzt teilnehmen").click()
    tm_page.wait_for_function("window.__gm.reqs.some(r => r.method === 'POST')")
    reqs = tm_page.evaluate("window.__gm.reqs")
    assert reqs[0]["url"].startswith("http://127.0.0.1:1/ping?c=") and reqs[0]["anonymous"]   # proof first
    post = next(r for r in reqs if r["method"] == "POST")
    assert post["url"] == "http://127.0.0.1:1/report"
    body = json.loads(post["data"])
    assert set(body) == {"payload", "ts", "nonce", "mac"}
    assert "TESTTOKEN" not in post["data"] and "TESTSIGN" not in post["data"]   # keys never leave the phone
    reports = json.loads(body["payload"])
    assert reports[0]["id"] == gid
    assert reports[0]["url"].endswith("/form.html") and "#" not in reports[0]["url"]
    assert set(reports[0]) == {"id", "url", "at"}                       # nothing personal in the report
    assert body["mac"] == signed_report("TESTTOKEN", None, body["ts"], body["nonce"], body["payload"])["mac"]
    expect(bar(tm_page)).to_contain_text("Marked as entered")

    # the add-on accepts the same reports signed with its real key, exactly once
    signed = signed_report(real_token(app_url, env), reports)
    r = requests.post(f"http://127.0.0.1:{report_port}/report", json=signed, timeout=10)
    assert r.json() == {"ok": True, "marked": 1}
    assert requests.post(f"http://127.0.0.1:{report_port}/report", json=signed, timeout=10).status_code == 409
    st = db(env).execute("SELECT status, entries FROM giveaways WHERE id=?", (gid,)).fetchone()
    assert st == ("entered", 1)


def test_address_only_after_tap(tm_page, site):
    tm_page.goto(f"{site}/address.html{mark(77)}")
    expect(bar(tm_page)).to_contain_text("Filled:")
    v = tm_page.input_value
    assert v("[name=vorname]") == "Max" and v("[name=strasse]") == "" and v("[name=plz]") == ""
    # a page script "clicking" the button is not you
    tm_page.evaluate("document.querySelector('#contest-assistant-bar').shadowRoot.querySelector('button').click()")
    tm_page.wait_for_timeout(300)
    assert v("[name=strasse]") == ""
    tm_page.get_by_role("button", name="Fill address").click()
    assert v("[name=strasse]").startswith("Hauptstraße") and v("[name=plz]") == "12345" and v("[name=ort]") == "Berlin"
    assert v("[name=geburtsdatum]") == ""
    tm_page.get_by_role("button", name="Fill phone & birth date (required fields only)").click()
    assert v("[name=geburtsdatum]") != "" and v("[name=telefon]") == ""
    assert len(tm_page.asked) == 2 and all("127.0.0.1" in a for a in tm_page.asked)   # browser asked each time


def test_saying_no_in_the_browser_dialog_fills_nothing(browser, site):
    ctx = browser.new_context()
    ctx.add_init_script(GM_STUBS + script())
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.dismiss())
    pg.goto(f"{site}/address.html{mark(78)}")
    expect(bar(pg)).to_contain_text("Filled:")
    pg.get_by_role("button", name="Fill address").click()
    pg.wait_for_timeout(300)
    assert pg.input_value("[name=strasse]") == "" and pg.input_value("[name=vorname]") == "Max"
    ctx.close()


def test_no_auto_fill_in_page_mode(browser, site):
    """In page mode the page could hook browser functions – so the script never touches its keys there."""
    ctx = browser.new_context()
    spy = ("window.__used = [];"
           "const _enc = TextEncoder.prototype.encode;"
           "TextEncoder.prototype.encode = function(t){ __used.push('encode:' + t); return _enc.call(this, t); };"
           "const _imp = crypto.subtle.importKey.bind(crypto.subtle);"
           "crypto.subtle.importKey = (...a) => { __used.push('importKey'); return _imp(...a); }; 0")
    stubs = GM_STUBS.replace("sandboxMode:'js', injectInto:'content'", "sandboxMode:'raw'")
    stubs += "__gm.store.queue = [{id: 1, url: 'https://x.de/a', at: 1}];"          # a report is waiting
    ctx.add_init_script(stubs + script())
    pg = ctx.new_page()
    pg.goto(f"{site}/form.html{mark(3)}")
    pg.evaluate(spy)                                       # the page's own code, after the script started
    expect(bar(pg)).to_contain_text("page mode")
    pg.wait_for_timeout(1500)
    assert pg.input_value("#fn") == ""
    assert pg.evaluate("window.__gm.reqs.length") == 0                               # nothing sent
    assert not any("TESTTOKEN" in u or "TESTSIGN" in u or u == "importKey" for u in pg.evaluate("__used"))
    ctx.close()


def test_expired_or_forged_marker(tm_page, site):
    tm_page.goto(f"{site}/form.html{mark(4, exp=int(time.time()) - 60)}")          # older than 2 hours
    tm_page.wait_for_timeout(1200)
    assert tm_page.input_value("#fn") == ""
    tm_page.goto(f"{site}/form.html{mark(4, key='guessed')}")                       # not signed by the add-on
    tm_page.wait_for_timeout(1200)
    assert tm_page.input_value("#fn") == ""


def test_page_cannot_forge_trust_via_prototype(browser, site):
    """The page pollutes Object.prototype before the script runs – it must not get treated as trusted."""
    ctx = browser.new_context()
    ctx.add_init_script("Object.prototype.ca = {id: 1, dom: '127.0.0.1', exp: 9999999999};"
                        "Object.prototype.sandboxMode = 'js';")
    ctx.add_init_script(GM_STUBS.replace("window.GM_info = {sandboxMode:'js', injectInto:'content', script:{version:'test'}};",
                                         "window.GM_info = {script:{version:'test'}};") + script())
    pg = ctx.new_page()
    pg.goto(f"{site}/form.html")
    pg.wait_for_timeout(1500)
    assert pg.input_value("#fn") == ""
    ctx.close()


def test_scripted_submit_is_not_an_entry(tm_page, site):
    tm_page.goto(f"{site}/form.html{mark(6)}")
    expect(bar(tm_page)).to_contain_text("Filled:")
    tm_page.evaluate("document.querySelector('#f button').click(); document.getElementById('f').requestSubmit()")
    tm_page.wait_for_timeout(800)
    assert not tm_page.evaluate("window.__gm.reqs.some(r => r.method === 'POST')")


def test_no_report_to_an_impostor(browser, site):
    """Someone else at your home IP (e.g. in a café) can't answer the ping – nothing is sent to them."""
    ctx = browser.new_context()
    ctx.add_init_script(GM_STUBS.replace("proofKey:'TESTTOKEN'", "proofKey:'impostor'") + script())
    pg = ctx.new_page()
    pg.goto(f"{site}/form.html{mark(8)}")
    expect(bar(pg)).to_contain_text("Filled:")
    pg.get_by_role("button", name="Jetzt teilnehmen").click()
    expect(bar(pg)).to_contain_text("syncs with Contest Assistant")
    assert not pg.evaluate("window.__gm.reqs.some(r => r.method === 'POST')")
    assert pg.evaluate("window.__gm.store.queue.length") == 1                     # kept for later
    ctx.close()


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
    expect(bar(tm_page)).to_contain_text("Filled:")
    tm_page.click("#open")                       # outside the filled form: just opens a step
    tm_page.wait_for_timeout(800)
    assert not tm_page.evaluate("window.__gm.reqs.some(r => r.method === 'POST')")


def test_nothing_filled_on_other_domain(tm_page, site):
    tm_page.goto(f"{site}/form.html{mark(1, 'evil-giveaways.biz')}")   # marker for another site, e.g. after a redirect
    tm_page.wait_for_timeout(1500)
    assert tm_page.input_value("#fn") == ""


def test_wrong_key_clears_queue(browser, site):
    ctx = browser.new_context()
    ctx.add_init_script(GM_STUBS.replace("post:200", "post:403") + script())
    pg = ctx.new_page()
    pg.goto(f"{site}/form.html{mark(5)}")
    expect(bar(pg)).to_contain_text("Filled:")
    pg.get_by_role("button", name="Jetzt teilnehmen").click()
    expect(pg.locator("#contest-assistant-bar")).to_contain_text("new key")
    assert pg.evaluate("window.__gm.store.queue.length") == 0
    ctx.close()


def test_https_only_by_default():
    sys.path.insert(0, str(APP))
    import userscript
    code = userscript.build(profile(), "http://h:8098", "T", "h", sign_key="S")
    assert "var HTTPS_ONLY=true;" in code and "unsafeWindow" not in code and "@grant        none" not in code
    assert "@sandbox      JavaScript" in code and "@inject-into  content" in code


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
    token = real_token(app_url, env)
    url = f"http://127.0.0.1:{report_port}/report"
    post = lambda reports, **kw: requests.post(url, json=signed_report(token, reports, **kw), timeout=10)  # noqa: E731
    assert requests.post(url, json=signed_report("wrong", [])).status_code == 403
    assert requests.post(url, json={"token": token, "reports": []}).status_code == 403   # old format: key in clear
    assert post([], ts=int(time.time() * 1000) - 3600_000).status_code == 403           # too old
    assert requests.get(f"http://127.0.0.1:{report_port}/").status_code == 404           # nothing else exposed
    ping = requests.get(f"http://127.0.0.1:{report_port}/ping?c=abc").json()
    assert ping["proof"] == b64(__import__("hmac").new(token.encode(), b"ping:abc", "sha256").digest())

    gid = add(app_url, site, "advent.html")
    # an id whose domain doesn't match the page is ignored
    assert post([{"id": gid, "url": "https://other.example/x"}]).json()["marked"] == 0
    assert post([{"id": True, "url": ""}]).json()["marked"] == 0
    assert post([{"id": gid}]).json()["marked"] == 0                                   # no page address
    day1 = time.time() * 1000 - 86400 * 1000
    post([{"id": gid, "url": f"{site}/advent.html", "at": day1}])
    post([{"id": gid, "url": f"{site}/advent.html"}])
    post([{"id": gid, "url": f"{site}/advent.html"}])  # same day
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
    assert re.fullmatch(r"api/userscript/192\.168\.1\.20/\d+/contest-assistant\.user\.js", href)
    code = requests.get(app_url + href).text
    assert "// @connect      192.168.1.20" in code and "http://192.168.1.20:" in code
    page.locator("#script").screenshot(path=SHOTS / "12_script_setup.png")


def test_script_path_ends_in_user_js_and_checks_the_host(app_url):
    ok = requests.get(app_url + "api/userscript/192.168.1.20/8098/contest-assistant.user.js")
    assert ok.status_code == 200 and "http://192.168.1.20:8098" in ok.text
    assert ok.headers["Content-Type"].startswith("text/plain")
    bad = requests.get(app_url + "api/userscript/evil.com%0A%2F%2F%20%40connect%20%2A/8098/contest-assistant.user.js")
    assert bad.status_code in (400, 404) and "@connect" not in bad.text
    assert requests.get(app_url + "api/userscript/192.168.1.20/0/contest-assistant.user.js").status_code == 400


def test_install_help_in_home_assistant_app(browser, app_url):
    ctx = browser.new_context(viewport={"width": 390, "height": 844},
                              user_agent="Mozilla/5.0 (Linux; Android 14) Home Assistant/2026.11.0-1234")
    page = ctx.new_page()
    try:
        page.goto(app_url)
        page.get_by_role("tab", name="Setup").click()
        page.get_by_label("Home Assistant address in your home network").fill("192.168.1.20")
        page.locator("#instscript").click()
        expect(page.locator("#scripthelp")).to_contain_text("can’t install scripts")
        assert len(ctx.pages) == 1                                   # no new tab opened
    finally:
        ctx.close()
