"""End-to-end tests of the UI and the fill-in bookmarklet with Playwright."""
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"
SHOTS = Path(__file__).resolve().parent / "screenshots"
SHOTS.mkdir(exist_ok=True)


@pytest.fixture(scope="module", autouse=True)
def seed(app_url, env, site):
    import requests
    for p in ("good.html", "bad.html", "ended.html"):
        requests.post(app_url + "api/giveaways", json={"url": f"{site}/{p}"}, timeout=30)
    db = sqlite3.connect(env["DB_PATH"])
    # as if it came from the automatic search (manual links are never filtered)
    db.execute("UPDATE giveaways SET status='filtered' WHERE url LIKE '%bad.html'")
    db.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,active,ends,entered_at,found_at,result,good) "
               "VALUES('https://x.de/a','https://x.de/a','Weekend in the Alps','www.x.de','entered',88,'running',"
               "'2027-01-15',1764000000,1,'open','[\"Imprint\",\"Terms and conditions\"]')")
    db.execute("INSERT INTO mails(uid,sender,subject,kind,flags,snippet,seen_at) VALUES"
               "('m1','Gewinnzentrale <x@gmail.com>','Sie haben 50.000 € gewonnen','suspicious',"
               "'[\"Asks for a fee\"]','Zahlen Sie 49 € Bearbeitungsgebühr',2),"
               "('m2','Musterfirma <gs@musterfirma.de>','Glückwunsch, Sie haben gewonnen!','win','[]','Ihr E-Bike',3)")
    db.commit()
    db.close()


def test_new_shows_tickets(page, app_url):
    page.goto(app_url)
    tickets = page.get_by_test_id("ticket")
    expect(tickets).to_have_count(1)  # good one only; dodgy is filtered, ended is expired
    t = tickets.first
    expect(t).to_contain_text("Gewinne einen E-Bike")
    expect(t).to_contain_text(re.compile(r"Ends (in \d+ days|tomorrow|today), 31 Dec 2026"))
    expect(t).to_contain_text("Not entered yet")
    expect(page.locator("#summary")).to_contain_text("1 new giveaway is waiting")
    page.screenshot(path=SHOTS / "1_new.png", full_page=True)


def test_entering_stamps_and_moves(page, app_url):
    page.goto(app_url)
    t = page.get_by_test_id("ticket").filter(has_text="E-Bike")
    t.get_by_role("button", name="Entered").click()
    expect(t.locator(".stamp")).to_have_text("Entered")
    page.screenshot(path=SHOTS / "2_stamp.png")
    expect(page.get_by_test_id("ticket").filter(has_text="E-Bike")).to_have_count(0, timeout=3000)
    page.get_by_role("tab", name="Entered").click()
    t2 = page.get_by_test_id("ticket").filter(has_text="E-Bike")
    expect(t2).to_contain_text("Entered on")
    expect(t2).to_contain_text("Result open")
    page.screenshot(path=SHOTS / "3_entered.png", full_page=True)


def test_mark_not_won(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Entered").click()
    t = page.get_by_test_id("ticket").filter(has_text="Alps")
    t.get_by_role("button", name="Not won", exact=True).click()
    expect(page.get_by_test_id("ticket").filter(has_text="Alps").locator(".chip.warn")).to_have_text("Not won")


def test_filtered_and_expired(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Filtered out").click()
    expect(page.get_by_test_id("ticket").first).to_contain_text("Sweepstakes entry service")
    page.get_by_role("tab", name="Expired").click()
    expect(page.get_by_test_id("ticket").first).to_contain_text("Ended")


def test_inbox(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Inbox").click()
    mails = page.get_by_test_id("mail")
    expect(mails).to_have_count(2)
    expect(mails.filter(has_text="50.000")).to_contain_text("probably a scam")
    page.screenshot(path=SHOTS / "4_inbox.png", full_page=True)


def test_add_link(page, app_url, site, workdir):
    (workdir / "sites" / "new2.html").write_text(
        (workdir / "sites" / "good.html").read_text().replace("E-Bike", "Grill"))
    page.goto(app_url)
    page.get_by_label("Giveaway link").fill(f"{site}/new2.html")
    page.get_by_role("button", name="Check", exact=True).click()
    expect(page.get_by_test_id("ticket").filter(has_text="Grill")).to_be_visible(timeout=10000)


def test_setup(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    expect(page.get_by_test_id("bookmarklet")).to_have_attribute("href", re.compile(r"^javascript:"))
    page.screenshot(path=SHOTS / "5_setup.png", full_page=True)


def test_bookmarklet_fills_but_never_submits(page, app_url, site):
    sys.path.insert(0, str(APP))
    import config, bookmarklet  # noqa: E401
    code = bookmarklet.build(config.load())
    page.goto(f"{site}/good.html")
    page.evaluate(code)
    assert page.input_value("#vn") == "Max"
    assert page.input_value("[name=nachname]") == "Muster"
    assert page.input_value("[name=mail]") == "max.gs@example.de"
    assert page.input_value("[name=addr]") == "Hauptstraße 5"
    assert page.input_value("[name=plz]") == "12345"
    assert page.input_value("[name=ort]") == "Berlin"
    assert page.input_value("[name=passwort]") == ""
    assert page.input_value("[name=geburtstag]") == "1990-04-07"
    assert page.locator("[name=anrede] option:checked").inner_text() == "Herr"
    assert not page.is_checked("[name=tb]")           # terms stay your decision
    assert page.url.endswith("/good.html")            # nothing submitted
    expect(page.get_by_text("fields filled")).to_be_visible()
    page.screenshot(path=SHOTS / "6_bookmarklet.png", full_page=True)
