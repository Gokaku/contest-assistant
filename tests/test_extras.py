"""1.4.0: interests, winners, newsletters, data deletion, prizes, stats, diagnostics."""
import importlib
import json
import os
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
sys.path.insert(0, str(APP))


def db(env):
    return sqlite3.connect(env["DB_PATH"])


@pytest.fixture(scope="module", autouse=True)
def cleanup(env, app_url):
    """Leave the shared test database as we found it, so other test files see their own data only."""
    con = db(env)
    gmax = con.execute("SELECT COALESCE(MAX(id),0) FROM giveaways").fetchone()[0]
    mmax = con.execute("SELECT COALESCE(MAX(id),0) FROM mails").fetchone()[0]
    yield
    con.execute("DELETE FROM giveaways WHERE id>?", (gmax,))
    con.execute("DELETE FROM mails WHERE id>?", (mmax,))
    con.execute("DELETE FROM senders")
    con.execute("DELETE FROM settings WHERE key IN ('interests','dislikes')")
    con.commit()


def ins(env, **kw):
    row = dict(url=f"https://www.x{time.time_ns()}.de/a", title="T", domain="www.x.de", status="new", score=80,
               found_at=time.time(), active="running")
    row.update(kw)
    row.setdefault("url_final", row["url"])
    con = db(env)
    cur = con.execute(f"INSERT INTO giveaways({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
    con.commit()
    return cur.lastrowid


# --- detection --------------------------------------------------------------------

@pytest.mark.parametrize("title,cat,prizes", [
    ("Gewinne ein iPhone 17", "tech", None),
    ("Wir verlosen 5x zwei Tickets für das Konzert", "tickets", 5),
    ("Gewinne 100 € Einkaufsgutschein", "vouchers", None),
    ("3 Gewinner erhalten je einen Kaffeevollautomaten", "household", 3),
    ("Kurztrip nach Rom gewinnen", "travel", None),
    ("Gewinne 1.000 Euro in bar", "cash", None),
])
def test_category_and_winners(title, cat, prizes):
    import finder
    assert finder.detect_category(title, "") == cat
    assert finder.prize_count(title) == prizes


# --- interests ----------------------------------------------------------------------

def test_interests_sort_and_filter(page, app_url, env):
    tech = ins(env, title="Laptop zu gewinnen", category="tech", ends="2027-06-01")
    beauty = ins(env, title="Pflegeset gewinnen", category="beauty", ends="2026-12-02")
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    page.locator('[data-cat="tech"]').click()                 # want
    page.locator('[data-cat="beauty"]').click()
    page.locator('[data-cat="beauty"]').click()               # don't want
    expect(page.locator('[data-cat="beauty"]')).to_have_text("✕ Beauty")
    page.locator("#interests").screenshot(path=SHOTS / "13_interests.png")
    page.wait_for_timeout(300)
    st = dict(db(env).execute("SELECT id, status FROM giveaways WHERE id IN (?,?)", (tech, beauty)).fetchall())
    assert st[beauty] == "filtered" and st[tech] == "new"
    page.get_by_role("tab", name="New").click()
    first = page.get_by_test_id("ticket").first
    expect(first).to_contain_text("Laptop zu gewinnen")       # interest first, though it ends later
    expect(first).to_contain_text("Tech, your interest")
    # changing your mind brings it back
    page.get_by_role("tab", name="Setup").click()
    page.locator('[data-cat="beauty"]').click()
    page.wait_for_timeout(300)
    assert db(env).execute("SELECT status FROM giveaways WHERE id=?", (beauty,)).fetchone()[0] == "new"
    requests.post(app_url + "api/interests", json={"likes": [], "dislikes": []})


def test_prize_feedback_changes_order_and_can_be_cleared(page, app_url, env):
    a = ins(env, title="Saugroboter A", category="household", prize_kind="appliances")
    b = ins(env, title="Saugroboter B", category="household", prize_kind="appliances")
    c = ins(env, title="Saugroboter C", category="household", prize_kind="appliances",
            advertised_value=450,
            entry_evidence=json.dumps({"purchase": {"label": "Organizer says no purchase is required",
                                                   "state": "explicit", "url": "https://shop.example/rules",
                                                   "excerpt": "Kein Kauf erforderlich."}}))
    d = ins(env, title="Outdoor-Dachzelt", category="outdoor", prize_kind="equipment")
    book = ins(env, title="Buch", category="books", prize_kind="books")
    ids = {a, b, c, d, book}

    def order():
        return [g["id"] for g in requests.get(app_url + "api/giveaways").json() if g["id"] in ids]

    assert order().index(c) < order().index(d) < order().index(book)
    assert requests.post(app_url + f"api/giveaways/{a}/status",
                         json={"status": "ignored", "reason": "prize"}).ok
    page.goto(app_url)
    ticket = page.locator(f"#g{c}")
    expect(ticket).to_contain_text("Advertised value")
    ticket.get_by_text("Entry requirements and sources").click()
    expect(ticket.locator("q")).to_have_text("Kein Kauf erforderlich.")
    expect(ticket.get_by_role("link", name="Source")).to_have_attribute("href", "https://shop.example/rules")
    skipped = page.locator(f"#g{b}")
    skipped.get_by_text("Ignore with reason", exact=True).click()
    skipped.get_by_role("button", name="Prize doesn’t interest me").click()
    expect(skipped).to_have_count(0)
    assert order() == [d, c, book]
    expect(page.locator(f"#g{d}, #g{c}, #g{book}").first).to_have_attribute("id", f"g{d}")
    page.get_by_role("tab", name="Setup").click()
    page.get_by_role("button", name="Clear learned ranking").click()
    expect(page.get_by_text("Learned ranking cleared", exact=True)).to_be_visible()
    assert order() == [c, d, book]


# --- newsletters --------------------------------------------------------------------

@pytest.fixture
def app_mod(workdir, monkeypatch):
    """The add-on's Flask app in this process, with its own database."""
    monkeypatch.setenv("DB_PATH", str(workdir / f"inproc{time.time_ns()}.db"))
    monkeypatch.setenv("OPTIONS_PATH", str(workdir / "options.json"))
    import store
    store._conn = None
    importlib.reload(store)
    import mailwatch, main  # noqa: E401
    importlib.reload(mailwatch)
    main = importlib.reload(main)
    mailwatch.notify.send = lambda *a, **k: None
    main.app.testing = True
    return main, mailwatch, store


def nl(frm, auth=True, one_click=True, unsub="https://news.shop.de/u/abc"):
    m = EmailMessage()
    m.ca_sign = auth
    m["From"], m["Subject"] = frm, "Unser Newsletter"
    m["List-Unsubscribe"] = f"<mailto:unsub@shop.de?subject=unsubscribe>, <{unsub}>"
    if one_click:
        m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    m.set_content("Neue Angebote!")
    return m


def feed(mailwatch, key, msg):
    import dkimtest
    dkimtest.handle(mailwatch, key, msg, sign=msg.ca_sign)


H = {"X-Contest-Assistant": "1"}


def test_one_click_unsubscribe_for_verified_sender(app_mod, monkeypatch):
    main, mailwatch, store = app_mod
    gid = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at) VALUES"
                  "('https://www.shop.de/gs','https://www.shop.de/gs','Gutschein','www.shop.de','entered',80,1)")
    feed(mailwatch, "n1", nl("Shop <news@shop.de>"))
    feed(mailwatch, "n2", nl("Shop <news@shop.de>"))
    row = store.q("SELECT * FROM senders WHERE domain='shop.de'", one=True)
    assert row["mails"] == 2 and row["verified"] == 1 and row["one_click"] == 1 and row["giveaway_id"] == gid
    calls = []

    class R:
        status_code = 200
    monkeypatch.setattr(main.net, "post", lambda url, data, headers=None: calls.append((url, data)) or R())
    c = main.app.test_client()
    r = c.post("/api/senders/shop.de/unsubscribe", headers=H, environ_base={"REMOTE_ADDR": "172.30.32.2"}).get_json()
    assert r["done"] and calls == [("https://news.shop.de/u/abc", {"List-Unsubscribe": "One-Click"})]
    assert store.q("SELECT status FROM senders WHERE domain='shop.de'", one=True)["status"] == "unsubscribed"


def test_unverified_sender_is_never_contacted(app_mod, monkeypatch):
    main, mailwatch, store = app_mod
    feed(mailwatch, "n3", nl("Promo <x@spam-promo.biz>", auth=False))
    monkeypatch.setattr(main.net, "post", lambda *a, **k: pytest.fail("must not contact unverified senders"))
    c = main.app.test_client()
    r = c.post("/api/senders/spam-promo.biz/unsubscribe", headers=H, environ_base={"REMOTE_ADDR": "172.30.32.2"}).get_json()
    assert r["done"] is False and r["verified"] is False and r["open"].startswith("https://")


def test_signed_sender_requires_signed_unsubscribe_instructions(app_mod, monkeypatch):
    import dkimtest

    main, mailwatch, store = app_mod
    msg, raw = dkimtest.signed(nl("Shop <news@shop.de>"), include_unsubscribe=False)
    mailwatch.handle("missing-coverage", msg, raw=raw)
    row = store.q("SELECT verified,unsubscribe_authenticated,one_click FROM senders WHERE domain='shop.de'", one=True)
    assert row == {"verified": 1, "unsubscribe_authenticated": 0, "one_click": 0}
    monkeypatch.setattr(main.net, "post", lambda *a, **k: pytest.fail("one-click instructions must be signed"))
    result = main.app.test_client().post("/api/senders/shop.de/unsubscribe", headers=H,
                                        environ_base={"REMOTE_ADDR": "172.30.32.2"}).get_json()
    assert not result["done"] and not result["verified"]


def test_mail_and_entry_reports_distinguish_same_shop_campaigns(app_mod):
    main, mailwatch, store = app_mod

    def add(url):
        return store.x("INSERT INTO giveaways(url,url_final,title,domain,status) VALUES(?,?,?,'shop.example','new')",
                       (url, url, url))

    first_url = "https://shop.example/gewinnspiel?key=one"
    second_url = "https://shop.example/gewinnspiel?key=two"
    first, second = add(first_url), add(second_url)
    assert mailwatch.match_giveaway("news@shop.example", "Vielen Dank", "", []) is None
    assert mailwatch.match_giveaway("news@shop.example", "Vielen Dank", "", [first_url])["id"] == first
    assert main.apply_report({"url": "https://shop.example/gewinnspiel"}) is None
    assert main.apply_report({"id": second, "url": "https://shop.example/gewinnspiel"}) == second
    other_url = "https://shop.example/another-campaign"
    other = add(other_url)
    assert main.apply_report({"id": first, "url": other_url}) == other
    assert store.q("SELECT status FROM giveaways WHERE id=?", (first,), one=True)["status"] == "new"


def test_only_https_or_mailto_unsubscribe_links(app_mod):
    _, mailwatch, store = app_mod
    feed(mailwatch, "n4", nl("A <a@evil-links.de>", unsub="javascript:alert(1)"))
    row = store.q("SELECT * FROM senders WHERE domain='evil-links.de'", one=True)
    assert row["unsub_url"] is None and row["unsub_mailto"].startswith("mailto:")


def test_still_sending_after_unsubscribe(app_mod):
    _, mailwatch, store = app_mod
    feed(mailwatch, "n5", nl("B <b@stubborn.de>"))
    store.x("UPDATE senders SET status='unsubscribed', unsubscribed_at=? WHERE domain='stubborn.de'", (time.time() - 5 * 86400,))
    feed(mailwatch, "n6", nl("B <b@stubborn.de>"))
    assert store.q("SELECT status FROM senders WHERE domain='stubborn.de'", one=True)["status"] == "still_sending"


def test_newsletter_list_in_inbox(page, app_url, env):
    con = db(env)
    con.execute("INSERT INTO senders(domain,name,mails,last_at,unsub_url,one_click,verified,status) VALUES"
                "('kaffee-shop.de','Kaffee-Shop',4,?, 'https://kaffee-shop.de/u',1,1,'active'),"
                "('promo-x.biz','Promo X',9,?, 'https://promo-x.biz/u',0,0,'active')", (time.time(), time.time()))
    con.commit()
    page.goto(app_url)
    page.get_by_role("tab", name="Inbox").click()
    expect(page.get_by_test_id("sender").filter(has_text="Kaffee-Shop")).to_contain_text("4 mails")
    expect(page.get_by_test_id("sender").filter(has_text="Promo X")).to_contain_text("sender not verified")
    page.screenshot(path=SHOTS / "14_newsletters.png", full_page=True)
    # unverified: the add-on asks first; dismissing keeps everything as it was
    page.once("dialog", lambda d: d.dismiss())
    page.get_by_test_id("sender").filter(has_text="Promo X").get_by_role("button", name="Unsubscribe", exact=True).click()
    page.wait_for_timeout(500)
    assert db(env).execute("SELECT status FROM senders WHERE domain='promo-x.biz'").fetchone()[0] == "active"
    page.evaluate("window.open = () => null")
    page.once("dialog", lambda d: d.accept())
    promo = page.get_by_test_id("sender").filter(has_text="Promo X")
    promo.get_by_role("button", name="Unsubscribe", exact=True).click()
    expect(page.get_by_text("Finish on the page that opened, then mark the sender as unsubscribed.")).to_be_visible()
    assert db(env).execute("SELECT status FROM senders WHERE domain='promo-x.biz'").fetchone()[0] == "active"
    promo.get_by_role("button", name="Mark as unsubscribed").click()
    expect(promo).to_contain_text("Unsubscribed")


# --- data deletion ------------------------------------------------------------------

def test_deletion_request(page, app_url, site, env):
    gid = ins(env, url=f"{site}/privacy.html", title="Toaster Deluxe", domain="127.0.0.1", status="entered",
              entered_at=time.time() - 86400 * 60, active="ended", ends="2020-01-01")
    d = requests.get(app_url + f"api/giveaways/{gid}/privacy").json()
    assert d["to"] == "datenschutz@beispiel-gmbh.de"                       # privacy address preferred over info@
    assert "Art. 17 DSGVO" in d["body"] and "Max Muster" in d["body"] and "max.gs@example.de" in d["body"]
    page.goto(app_url)
    page.get_by_role("tab", name="Entered").click()
    t = page.get_by_test_id("ticket").filter(has_text="Toaster Deluxe")
    t.get_by_role("button", name="Request data deletion").click()
    expect(page.locator("#sheet")).to_contain_text("datenschutz@beispiel-gmbh.de")
    href = page.locator("#delmail").get_attribute("href")
    assert href.startswith("mailto:datenschutz%40beispiel-gmbh.de?subject=")
    page.screenshot(path=SHOTS / "15_deletion.png")
    page.get_by_role("button", name="Mark as requested").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Toaster Deluxe")).to_contain_text("Data deletion requested")


def test_privacy_lookup_stays_on_the_site(monkeypatch):
    import finder

    class R:
        def __init__(self, url, html):
            self.url, self.content = url, html.encode()
    pages = {
        "https://shop.de/gs": '<a href="https://other.example/datenschutz">Datenschutz</a><a href="/impressum">Impressum</a>',
        "https://shop.de/impressum": "Kontakt: service@shop.de",
    }
    seen = []
    monkeypatch.setattr(finder.net, "get", lambda url, **k: seen.append(url) or R(url, pages.get(url, "")))
    email, _ = finder.find_privacy_contact("https://shop.de/gs")
    assert email == "service@shop.de" and "https://other.example/datenschutz" not in seen


# --- prizes and stats ----------------------------------------------------------------

@pytest.mark.parametrize("raw,val", [("1.499,00", 1499.0), ("49,90", 49.9), ("499", 499.0), ("€ 25", 25.0)])
def test_prize_value_formats(app_url, env, raw, val):
    gid = ins(env, title=f"Preis {raw}", status="won", entered_at=time.time())
    r = requests.post(app_url + f"api/giveaways/{gid}/prize", json={"prize": "E-Bike", "value": raw, "received": True})
    assert r.json() == {"ok": True}
    assert db(env).execute("SELECT prize_value FROM giveaways WHERE id=?", (gid,)).fetchone()[0] == val


def test_won_tab_and_stats(page, app_url, env):
    gid = ins(env, title="Kamera", status="won", entered_at=time.time())
    page.goto(app_url)
    page.get_by_role("tab", name="Won").click()
    f = page.locator(f'form[data-prize="{gid}"]')
    f.get_by_label("Prize").fill("Systemkamera")
    f.get_by_label("Value in euro").fill("899")
    f.get_by_label("Received").check()
    f.get_by_role("button", name="Save").click()
    expect(page.locator("#toast")).to_have_text("Saved")
    expect(page.get_by_test_id("ticket").filter(has_text="Kamera").get_by_role("button", name="Request data deletion")).to_be_visible()
    page.screenshot(path=SHOTS / "16_won.png", full_page=True)
    page.get_by_role("tab", name="Stats").click()
    expect(page.locator(".bars .bar")).to_have_count(6)
    expect(page.locator("#main")).to_contain_text("received")
    page.screenshot(path=SHOTS / "17_stats.png", full_page=True)


# --- diagnostics --------------------------------------------------------------------

def test_diagnostics_contain_nothing_personal(app_url, env):
    con = db(env)
    con.execute("INSERT INTO mails(uid,sender,subject,kind,flags,snippet,seen_at) VALUES"
                "('d1','Shop <a@shop.de>','Hallo Max Muster, Sie haben gewonnen','win','[]','Lieber Max, …',1)")
    con.commit()
    r = requests.get(app_url + "api/diagnostics")
    assert r.headers["Content-Disposition"].startswith("attachment")
    text = r.text
    data = json.loads(text)
    assert data["giveaways"] and data["mails"]
    for secret in ("Max", "Muster", "max.gs@example.de", "Hauptstraße", "12345"):
        assert secret not in text, secret
    requests.get(app_url + "api/userscript.user.js?host=192.168.1.20")       # make sure keys exist
    keys = [json.loads(v) for (v,) in db(env).execute("SELECT value FROM settings WHERE key IN ('report_token','sign_key')")]
    assert keys and not any(k in text for k in keys)
    assert True and "snippet" not in text and "a@shop.de" not in text


def test_spoofed_mail_cannot_swap_unsubscribe_link(app_mod):
    _, mailwatch, store = app_mod
    feed(mailwatch, "s1", nl("Shop <news@safe-shop.de>", unsub="https://safe-shop.de/u/1"))          # verified
    feed(mailwatch, "s2", nl("Shop <news@safe-shop.de>", auth=False, unsub="https://tracker.example/x"))  # spoofed
    row = store.q("SELECT * FROM senders WHERE domain='safe-shop.de'", one=True)
    assert row["unsub_url"] == "https://safe-shop.de/u/1" and row["mails"] == 2


def test_verified_mail_replaces_all_unsubscribe_ways(app_mod):
    """A spoofed mailto must not survive next to a newer verified https link (finding 12)."""
    _, mailwatch, store = app_mod
    m = nl("Laden <news@laden-x.de>", auth=False)
    del m["List-Unsubscribe"]
    m["List-Unsubscribe"] = "<mailto:attacker@evil.example>"
    feed(mailwatch, "s3", m)
    m2 = nl("Laden <news@laden-x.de>", unsub="https://laden-x.de/u/1")
    del m2["List-Unsubscribe"]
    m2["List-Unsubscribe"] = "<https://laden-x.de/u/1>"
    feed(mailwatch, "s4", m2)
    row = store.q("SELECT * FROM senders WHERE domain='laden-x.de'", one=True)
    assert row["verified"] == 1 and row["unsub_url"] == "https://laden-x.de/u/1" and row["unsub_mailto"] is None


def test_privacy_prefers_own_domain(monkeypatch):
    import finder

    class R:
        def __init__(self, url, html):
            self.url, self.content = url, html.encode()
    html = "Datenschutz: datenschutz@other-company.example – Fragen an info@shop.de"
    monkeypatch.setattr(finder.net, "get", lambda url, **k: R(url, html))
    email, _ = finder.find_privacy_contact("https://shop.de/gs")
    assert email == "info@shop.de"
