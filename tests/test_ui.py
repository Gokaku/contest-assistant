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
    expect(page.locator("#sub")).to_contain_text("1 new giveaway waiting")
    expect(page.locator("[data-stat=new] .v")).to_have_text("1")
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
    expect(t2).to_contain_text("✓ Entered")
    expect(t2).to_contain_text("Result open")
    page.screenshot(path=SHOTS / "3_entered.png", full_page=True)


def test_mark_not_won(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Entered").click()
    t = page.get_by_test_id("ticket").filter(has_text="Alps")
    t.get_by_role("button", name="Not won", exact=True).click()
    expect(page.get_by_test_id("ticket").filter(has_text="Alps").locator(".chip.lost")).to_have_text("Not won")


def test_filtered_and_expired(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Filtered out").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Sweepstakes entry service")).to_have_count(1)
    page.get_by_role("tab", name="Expired").click()
    expect(page.get_by_test_id("ticket").first).to_contain_text("Ended")


def test_inbox(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Inbox").click()
    mails = page.get_by_test_id("mail")
    expect(mails.filter(has_text="gewonnen")).to_have_count(2)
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
    import bookmarklet
    from conftest import PROFILE
    code = bookmarklet.build(PROFILE)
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


# --- 1.1.0 ---------------------------------------------------------------------

@pytest.fixture
def cpage(browser):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="en-GB",
                              permissions=["clipboard-read", "clipboard-write"])
    pg = ctx.new_page()
    yield pg
    ctx.close()


def test_daily_section_and_done_for_today(page, app_url, env):
    db = sqlite3.connect(env["DB_PATH"])
    db.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,active,ends,entered_at,last_entry_at,"
               "entries,daily,found_at) VALUES('https://d.de/a','https://d.de/a','Adventskalender Tür 1','www.d.de',"
               "'entered',85,'running','2026-12-24',1764000000,1764000000,3,1,1)")
    db.commit()
    db.close()
    page.goto(app_url)
    expect(page.get_by_role("heading", name="Enter again today")).to_be_visible()
    t = page.get_by_test_id("ticket").filter(has_text="Adventskalender Tür 1")
    expect(t).to_contain_text("Daily: enter again today")
    expect(t).to_contain_text("3 times")
    expect(page.locator("#sub")).to_contain_text("1 daily giveaway")
    expect(page.locator("[data-stat=today] .v")).to_have_text("1")
    page.screenshot(path=SHOTS / "7_daily.png", full_page=True)
    t.get_by_role("button", name="Done for today").click()
    expect(page.get_by_role("heading", name="Enter again today")).to_have_count(0)
    page.get_by_role("tab", name="Entered").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Adventskalender Tür 1")).to_contain_text("Done for today")


def test_my_details_copy(cpage, app_url):
    cpage.goto(app_url)
    cpage.get_by_text("My details").click()
    cpage.get_by_role("button", name="Postal code 12345").click()
    assert cpage.evaluate("navigator.clipboard.readText()") == "12345"
    expect(cpage.locator("#toast")).to_contain_text("Copied: 12345")
    cpage.screenshot(path=SHOTS / "8_details.png", full_page=True)


def test_feed_add_validate_remove(page, app_url, site):
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    page.get_by_label("Feed link").fill(f"{site}/good.html")
    page.get_by_role("button", name="Add feed").click()
    expect(page.locator("#feedmsg")).to_have_text("Neither a feed nor a page with giveaway links")
    page.get_by_label("Feed link").fill(f"{site}/feed.xml")
    page.get_by_role("button", name="Add feed").click()
    expect(page.locator("#feedmsg")).to_contain_text("Added. Test-Gewinnspiele: 1 entries")
    expect(page.locator("#feedlist")).to_contain_text("feed.xml")
    page.screenshot(path=SHOTS / "9_setup_feeds.png", full_page=True)
    page.locator("#feedlist").get_by_role("button", name="Remove").click()
    expect(page.locator("#feedlist")).not_to_contain_text("feed.xml")


def test_imap_test_without_setup(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    page.get_by_role("button", name="Test connection").click()
    expect(page.locator("#imapmsg")).to_contain_text("Fill in imap_server")


def test_blocked_words_saved(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    page.get_by_label("Blocked words").fill("Casino, Lotto")
    page.get_by_role("button", name="Save blocked words").click()
    expect(page.locator("#toast")).to_have_text("Blocked words saved")
    page.reload()
    page.get_by_role("tab", name="Setup").click()
    expect(page.get_by_label("Blocked words")).to_have_value("Casino, Lotto")


def test_ignored_can_be_restored(page, app_url, site, workdir):
    (workdir / "sites" / "ign.html").write_text(
        (workdir / "sites" / "good.html").read_text().replace("E-Bike", "Toaster"))
    import requests
    requests.post(app_url + "api/giveaways", json={"url": f"{site}/ign.html"}, timeout=30)
    page.goto(app_url)
    page.get_by_test_id("ticket").filter(has_text="Toaster").get_by_role("button", name="Ignore").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Toaster")).to_have_count(0, timeout=3000)
    page.get_by_role("tab", name="Filtered out").click()
    t = page.get_by_test_id("ticket").filter(has_text="Toaster")
    expect(t).to_contain_text("You ignored this")
    t.get_by_role("button", name="Show again").click()
    page.get_by_role("tab", name="New").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Toaster")).to_be_visible()


def test_todays_round_offers_the_next_door(page, app_url, env):
    db = sqlite3.connect(env["DB_PATH"])
    ids = []
    for n in (1, 2):
        ids.append(db.execute(
            "INSERT INTO giveaways(url,url_final,title,domain,status,score,active,ends,entered_at,last_entry_at,"
            "entries,daily,advent,found_at) VALUES(?,?,?,'www.r.de','entered',85,'running','2099-12-24',1764000000,"
            "1764000000,1,1,1,1)", (f"https://r.de/{n}", f"https://r.de/{n}", f"Round calendar {n}")).lastrowid)
    db.commit()
    page.goto(app_url)
    t = page.get_by_test_id("ticket").filter(has_text="Round calendar 1").first
    expect(t).to_contain_text("Advent: open today’s door")
    page.evaluate(f"sessionStorage.setItem('ca-pending', JSON.stringify({{id:{ids[0]}, title:'x', at: Date.now()-60000}}))")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("#askq")).to_have_text("Done for today with “Round calendar 1”?")
    page.get_by_role("button", name="Yes, entered").click()
    expect(page.locator("#askq")).to_contain_text("“Round calendar 2”")
    expect(page.locator("#asknextlink")).to_have_attribute("href", re.compile(r"^https://r\.de/2"))
    expect(page.get_by_role("button", name="Yes, entered")).to_be_hidden()
    page.screenshot(path=SHOTS / "15_todays_round.png")
    page.get_by_role("button", name="Stop for today").click()
    expect(page.locator("#ask")).to_be_hidden()
    entries = db.execute("SELECT entries FROM giveaways WHERE id=?", (ids[0],)).fetchone()[0]
    db.execute(f"DELETE FROM giveaways WHERE id IN ({ids[0]},{ids[1]})")
    db.commit()
    db.close()
    assert entries == 2


def test_sort_by_recommendation(page, app_url, env):
    db = sqlite3.connect(env["DB_PATH"])
    ids = [db.execute(
        "INSERT INTO giveaways(url,url_final,title,domain,status,score,active,ends,found_at,category,prize_kind,"
        "advertised_value,entry_effort) VALUES(?,?,?,'s.de','new',90,'running',?,?,?,?,?,'form')",
        (f"https://s.de/{n}", f"https://s.de/{n}", title, ends, found, cat, kind, value)).lastrowid
        for n, title, ends, found, cat, kind, value in (
            (1, "Sort Gutschein", "2099-01-02", 5, "vouchers", None, 10),
            (2, "Sort Gaming PC", "2099-06-01", 1, "tech", "computers", 1800))]
    db.commit()
    try:
        page.goto(app_url)
        tickets = page.get_by_test_id("ticket").filter(has_text="Sort ")
        expect(tickets.first).to_contain_text("Sort Gaming PC")
        expect(tickets.first.get_by_test_id("recommend")).to_contain_text("Big prize")
        expect(page.get_by_test_id("recommend").first).to_contain_text("★ Top pick")
        expect(page.get_by_role("button", name="Recommended")).to_have_attribute("aria-pressed", "true")
        page.screenshot(path=SHOTS / "16_recommended.png", full_page=True)
        page.get_by_role("button", name="Ending soon").click()
        expect(tickets.first).to_contain_text("Sort Gutschein")
        page.reload()
        expect(page.get_by_role("button", name="Ending soon")).to_have_attribute("aria-pressed", "true")
        page.get_by_role("button", name="Recommended").click()
    finally:
        db.execute(f"DELETE FROM giveaways WHERE id IN ({ids[0]},{ids[1]})")
        db.commit()
        db.close()
