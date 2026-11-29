"""End-to-End-Tests der Oberfläche und des Ausfüll-Lesezeichens mit Playwright."""
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect

APP = Path(__file__).resolve().parent.parent / "gewinnspiel_assistent" / "app"
SHOTS = Path(__file__).resolve().parent / "screenshots"
SHOTS.mkdir(exist_ok=True)


@pytest.fixture(scope="module", autouse=True)
def seed(app_url, env, site):
    import requests
    for p in ("good.html", "bad.html", "ended.html"):
        requests.post(app_url + "api/giveaways", json={"url": f"{site}/{p}"}, timeout=30)
    db = sqlite3.connect(env["DB_PATH"])
    # so landet es auch über die automatische Suche (nicht manuell) im Aussortiert-Reiter
    db.execute("UPDATE giveaways SET status='gefiltert' WHERE url LIKE '%bad.html'")
    db.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,active,ends,entered_at,found_at,ergebnis,good) "
               "VALUES('https://x.de/a','https://x.de/a','Wochenende im Allgäu','www.x.de','teilgenommen',88,'läuft',"
               "'2027-01-15',1764000000,1,'offen','[\"Impressum\",\"Teilnahmebedingungen\"]')")
    db.execute("INSERT INTO mails(uid,sender,subject,kind,flags,snippet,seen_at) VALUES"
               "('m1','Gewinnzentrale <x@gmail.com>','Sie haben 50.000 € gewonnen','verdacht',"
               "'[\"Verlangt eine Gebühr\"]','Zahlen Sie 49 € Bearbeitungsgebühr',2),"
               "('m2','Musterfirma <gs@musterfirma.de>','Glückwunsch, Sie haben gewonnen!','gewinn','[]','Ihr E-Bike',3)")
    db.commit()
    db.close()


def test_neu_zeigt_lose(page, app_url):
    page.goto(app_url)
    tickets = page.get_by_test_id("ticket")
    expect(tickets).to_have_count(1)  # gutes Gewinnspiel; schlechtes aussortiert, beendetes abgelaufen
    t = tickets.first
    expect(t).to_contain_text("Gewinne einen E-Bike")
    expect(t).to_contain_text("Läuft bis 31.12.2026")
    expect(t).to_contain_text("Noch nicht angemeldet")
    expect(page.locator("#summary")).to_contain_text("1 neues Gewinnspiel")
    page.screenshot(path=SHOTS / "1_neu.png", full_page=True)


def test_anmelden_stempelt_und_verschiebt(page, app_url):
    page.goto(app_url)
    t = page.get_by_test_id("ticket").filter(has_text="E-Bike")
    t.get_by_role("button", name="Angemeldet").click()
    expect(t.locator(".stamp")).to_have_text("Angemeldet")
    page.screenshot(path=SHOTS / "2_stempel.png")
    expect(page.get_by_test_id("ticket").filter(has_text="E-Bike")).to_have_count(0, timeout=3000)
    page.get_by_role("tab", name="Angemeldet").click()
    t2 = page.get_by_test_id("ticket").filter(has_text="E-Bike")
    expect(t2).to_contain_text("Angemeldet am")
    expect(t2).to_contain_text("Ergebnis offen")
    page.screenshot(path=SHOTS / "3_angemeldet.png", full_page=True)


def test_nicht_gewonnen_markieren(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Angemeldet").click()
    t = page.get_by_test_id("ticket").filter(has_text="Allgäu")
    t.get_by_role("button", name="Nicht gewonnen").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Allgäu")).to_contain_text("Nicht gewonnen")


def test_aussortiert_und_abgelaufen(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Aussortiert").click()
    expect(page.get_by_test_id("ticket").first).to_contain_text("Gewinnspiel-Eintragungsdienst")
    page.get_by_role("tab", name="Abgelaufen").click()
    expect(page.get_by_test_id("ticket").first).to_contain_text("Beendet")


def test_postfach(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Postfach").click()
    mails = page.get_by_test_id("mail")
    expect(mails).to_have_count(2)
    expect(mails.filter(has_text="50.000")).to_contain_text("wahrscheinlich Betrug")
    page.screenshot(path=SHOTS / "4_postfach.png", full_page=True)


def test_link_hinzufuegen(page, app_url, site, workdir):
    (workdir / "sites" / "neu2.html").write_text(
        (workdir / "sites" / "good.html").read_text().replace("E-Bike", "Grill"))
    page.goto(app_url)
    page.get_by_label("Gewinnspiel-Link").fill(f"{site}/neu2.html")
    page.get_by_role("button", name="Prüfen").click()
    expect(page.get_by_test_id("ticket").filter(has_text="Grill")).to_be_visible(timeout=10000)


def test_einrichtung(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Einrichtung").click()
    expect(page.get_by_test_id("bookmarklet")).to_have_attribute("href", re.compile(r"^javascript:"))
    page.screenshot(path=SHOTS / "5_einrichtung.png", full_page=True)


def test_lesezeichen_fuellt_aus_aber_sendet_nicht(page, app_url, site):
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
    assert not page.is_checked("[name=tb]")           # Teilnahmebedingungen bleiben dir überlassen
    assert page.url.endswith("/good.html")            # nichts abgeschickt
    expect(page.get_by_text("Felder ausgefüllt")).to_be_visible()
    page.screenshot(path=SHOTS / "6_lesezeichen.png", full_page=True)
