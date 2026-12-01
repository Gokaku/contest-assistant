"""1.7.0: advent calendars, seasonal sources, country eligibility, directory ads and today's round."""
import importlib
import json
import sys
import time
from datetime import date
from pathlib import Path

import pytest
import requests
from bs4 import BeautifulSoup

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"
sys.path.insert(0, str(APP))


class December(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 3)


class July(date):
    @classmethod
    def today(cls):
        return cls(2026, 7, 3)


@pytest.fixture
def fin(workdir, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(workdir / f"advent{time.time_ns()}.db"))
    monkeypatch.setenv("OPTIONS_PATH", str(workdir / "options.json"))
    import store
    store._conn = None
    importlib.reload(store)
    import entry_rules
    importlib.reload(entry_rules)
    import finder
    finder = importlib.reload(finder)
    monkeypatch.setattr(finder, "date", December)
    return finder, store


ADVENT_PAGE = """<html><head><title>Adventskalender-Gewinnspiel 2026 – Beispielverlag</title>
<meta name="description" content="Hinter jedem Türchen steckt ein Gewinn! Jetzt mitmachen."></head><body>
<main><h1>Unser Adventskalender</h1><p>Vom 1. bis 24. Dezember wartet jeden Tag eine neue Chance auf tolle Preise.</p>
<div id="calendar"></div></main>
<footer><a href="/impressum">Impressum</a> <a href="/datenschutz">Datenschutz</a></footer></body></html>"""


def inspect(finder, html, url="https://www.beispielverlag.de/adventskalender"):
    res = finder._result(url)
    soup = BeautifulSoup(html, "html.parser")
    res["title"] = soup.title.get_text(" ", strip=True)
    legal = " ".join(f"{a.get_text(' ', strip=True)} {a['href']}" for a in soup.find_all("a", href=True)).lower()
    summary = " ".join(m.get("content", "") for m in soup.find_all("meta", attrs={"name": "description"}))
    finder._inspect_page(res, finder._page_content(soup), legal, summary)
    return res


@pytest.mark.parametrize("text", [
    "Adventskalender-Gewinnspiel – täglich gewinnen",
    "HÖRZU Adventskalender – 24 Chancen auf tolle Preise",
    "Dein Adventskalender – das tägliche Gewinnspiel",
    "Im Adventskalender habt ihr jeden Tag die Chance, tolle Preise abzuräumen",
    "Hinter jedem Türchen steckt ein Gewinn",
    "Sie können täglich einen von 24 Tagespreisen gewinnen. Öffnen Sie im Adventskalender jeden Tag ein Türchen.",
])
def test_advent_calendar_campaigns(fin, text):
    finder, _ = fin
    assert finder.is_advent(text)


@pytest.mark.parametrize("text", [
    "Adventskalender gewinnen – wir verlosen 3 Müsli-Adventskalender. Jeden Morgen im Dezember ein neues Türchen.",
    "Gewinne einen Beauty-Adventskalender mit 24 Türchen voller Pflegeprodukte",
    "Täglich frische Brötchen – unser Bäcker ist für Sie da",     # daily, but no calendar
    "Wir verlosen 3 LEGO Adventskalender – 24 Tage voller Spaß",
    "Gewinne den Schoko-Adventskalender: Hinter jedem Türchen wartet eine Überraschung",
    "Wir verlosen einen Adventskalender mit täglich einem Stück Schokolade",
    "Gewinne einen Adventskalender, der dir täglich Freude macht",
])
def test_calendar_as_prize_is_not_daily(fin, text):
    finder, _ = fin
    assert not finder.is_advent(text)


def test_advent_page_without_static_form_is_confirmed(fin):
    finder, _ = fin
    res = inspect(finder, ADVENT_PAGE)
    assert res["advent"] and res["daily"] and res["confirmed"]
    # the assumed date is kept apart: no legit-score bonus, not a stated closing date
    assert res["ends"] is None and res["assumed_end"] == "2026-12-24"
    assert finder.ADVENT_GOOD in res["good"] and res["active"] == "running"


def test_advent_page_needs_imprint_privacy_https_and_no_red_flags(fin):
    finder, _ = fin
    assert not inspect(finder, ADVENT_PAGE.replace('<a href="/impressum">Impressum</a>', '<a href="/team">Über uns</a>'))["confirmed"]
    assert not inspect(finder, ADVENT_PAGE, url="http://www.beispielverlag.de/adventskalender")["confirmed"]
    paid = ADVENT_PAGE.replace("<div id=\"calendar\">", "<p>Die Teilnahmegebühr beträgt 1 Euro.</p><div id=\"calendar\">")
    assert not inspect(finder, paid)["confirmed"]


def test_advent_without_end_date_outside_season_is_not_running(fin, monkeypatch):
    finder, _ = fin
    monkeypatch.setattr(finder, "date", July)
    res = inspect(finder, ADVENT_PAGE.replace("Vom 1. bis 24. Dezember wartet", "Bald wartet"))
    assert res["advent"] and not res["ends"] and not res["confirmed"]


def test_calendar_prize_with_form_is_a_one_off(fin, site, workdir):
    finder, store = fin
    (workdir / "sites" / "calendarprize.html").write_text(
        """<html><head><meta charset="utf-8"><title>Adventskalender gewinnen – Müslifirma</title></head><body>
        <h1>Gewinnspiel</h1><p>Wir verlosen 5 Adventskalender. Jeden Morgen im Dezember ein neues Türchen.
        Teilnahmeschluss ist der 20.12.2026.</p><form><input name="vorname"><input type="email" name="email"></form>
        <a href="/impressum">Impressum</a> <a href="/tb">Teilnahmebedingungen</a></body></html>""", encoding="utf-8")
    gid, new = finder.add(f"{site}/calendarprize.html", cfg={"min_score": 60})
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and g["daily"] == 0 and g["advent"] == 0


def test_advent_flag_is_stored(fin, site):
    finder, store = fin
    gid, new = finder.add(f"{site}/advent.html", cfg={"min_score": 60})
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and g["daily"] == 1 and g["advent"] == 1 and g["ends"] == "2026-12-24"


def test_seasonal_sources_only_in_november_and_december(fin):
    finder, _ = fin
    seasonal = {s["url"] for s in finder.BUILTIN_SOURCES if s.get("season")}
    assert "https://www.adventskalender-gewinnspiele.de/" in seasonal
    assert seasonal <= set(finder.active_sources({}, today=date(2026, 11, 20)))
    assert not seasonal & set(finder.active_sources({}, today=date(2026, 7, 1)))


def test_directory_ads_and_affiliate_links(fin):
    finder, _ = fin
    html = """<html><body><article><h1>Alle Adventskalender</h1><p>Willkommen</p></article><div class="list">
      <div><a href="https://www.funke.fun/adventskalender?utm_source=x">HÖRZU - Adventskalender Gewinnspiel 2026</a></div>
      <div><a href="https://www.awin1.com/cread.php?awinmid=1&ued=https%3A%2F%2Fwww.dallmayr.com%2Fde%2Fadventskalender%2F">
        Dallmayr - Adventskalender Gewinnspiel 2026</a></div>
      <div><a href="https://netzwerk.adsplash.de/campaign/gewinnarena_484.html">GewinnArena - Adventskalender Gewinnspiel</a></div>
      <div><a href="https://www.example-lotto.de/gewinnspiel">Aktion Mensch - Doppelte Gewinnchance [Werbung]</a></div>
      <div><a href="https://amzn.to/2zwNPDr">Amazon - Adventskalender-Angebote 2026</a></div>
      <div><a href="https://www.inside-digital.de/adventskalender">inside-digital.de - Adventskalender Gewinnspiel</a></div>
    </div></body></html>"""
    links = [link for link, _, _ in finder.listing_links(html, "https://www.adventskalender-gewinnspiele.de/")]
    assert links == ["https://www.funke.fun/adventskalender?utm_source=x",
                     "https://www.dallmayr.com/de/adventskalender/",
                     "https://www.inside-digital.de/adventskalender"]


def test_unwrap_only_follows_web_targets(fin):
    finder, _ = fin
    assert finder.unwrap("https://www.awin1.com/cread.php?ued=javascript:alert(1)").startswith("https://www.awin1.com/")
    assert finder.unwrap("https://www.awin1.com/cread.php?ued=https://shop.de/x") == "https://shop.de/x"


@pytest.mark.parametrize("text,countries", [
    ("Teilnahmeberechtigt sind Personen ab 18 Jahren mit Wohnsitz in der Schweiz.", {"ch"}),
    ("Teilnehmen dürfen Personen mit Wohnsitz in Deutschland, Österreich oder der Schweiz.", {"de", "at", "ch"}),
    ("Teilnahmeberechtigt sind alle mit Wohnsitz in der EU.", None),
    ("Personen mit Wohnsitz außerhalb Deutschlands sind ausgeschlossen.", None),
    ("Mitarbeiter mit Wohnsitz in Österreich sind von der Teilnahme ausgeschlossen.", None),
    ("Open to legal residents of Germany only.", {"de"}),
    ("Wir speichern Name, Wohnsitz und E-Mail auf Servern in Deutschland.", None),       # privacy text
    ("Teilnahmeberechtigt sind Personen mit Wohnsitz in Deutschland, Mitarbeiter sind ausgeschlossen.", {"de"}),
    ("Teilnahmeberechtigt sind alle, ausgenommen Personen mit Wohnsitz in Österreich.", None),
    ("Keine Angaben zum Wohnort.", None),
])
def test_eligible_countries(fin, text, countries):
    import entry_rules
    assert entry_rules.eligible_countries([text]) == countries


@pytest.mark.parametrize("cfg,code", [
    ({"country": "Deutschland"}, "de"), ({"country": "DE"}, "de"), ({"country": "Österreich"}, "at"),
    ({"country": "Schweiz"}, "ch"), ({"postal_code": "10115"}, "de"), ({"postal_code": "1010"}, None), ({}, None),
    ({"country": "France", "postal_code": "75001"}, None), ({"country": "Italia", "postal_code": "00100"}, None),
])
def test_home_country(fin, cfg, code):
    import entry_rules
    assert entry_rules.home_country(cfg) == code


def test_giveaway_for_other_country_is_filtered(fin, site, workdir):
    finder, store = fin
    page = workdir / "sites" / "swiss.html"
    page.write_text("""<html><head><meta charset="utf-8"><title>Gewinne ein E-Bike – Schweizer Firma</title></head><body>
        <h1>Gewinnspiel</h1><p>Teilnahmeschluss ist der 31.12.2026. Teilnahmeberechtigt sind Personen mit Wohnsitz
        in der Schweiz.</p><form><input name="vorname"><input type="email" name="email"></form>
        <a href="/impressum">Impressum</a> <a href="/tb">Teilnahmebedingungen</a></body></html>""", encoding="utf-8")
    gid, new = finder.add(f"{site}/swiss.html", cfg={"min_score": 60, "country": "Deutschland"})
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert not new and g["status"] == "filtered" and "Not open to residents of your country" in g["flags"]

    store.x("DELETE FROM giveaways")
    store.x("DELETE FROM campaign_links")
    gid, new = finder.add(f"{site}/swiss.html", cfg={"min_score": 60, "country": "Schweiz"})
    assert new


def test_entered_today_counts_once_per_day(app_url, env):
    import sqlite3
    con = sqlite3.connect(env["DB_PATH"])
    gid = con.execute("INSERT INTO giveaways(url,url_final,title,domain,status,active,daily,entries,entered_at,"
                      "last_entry_at,found_at) VALUES('https://door.de/a','https://door.de/a','Türchen','door.de',"
                      "'entered','running',1,1,?,?,?)", (time.time() - 86400 * 2,) * 3).lastrowid
    con.commit()
    for _ in range(2):
        assert requests.post(f"{app_url}api/giveaways/{gid}/entered-today", timeout=10).json()["ok"]
    entries = con.execute("SELECT entries FROM giveaways WHERE id=?", (gid,)).fetchone()[0]
    con.execute("DELETE FROM giveaways WHERE id=?", (gid,))
    con.commit()
    assert entries == 2
    assert json.loads(requests.get(f"{app_url}api/daily", timeout=10).text) is not None


def test_advent_directory_is_never_an_entry_page(fin):
    finder, _ = fin
    assert "adventskalender-gewinnspiele.de" in finder.DIRECTORIES
    res = inspect(finder, ADVENT_PAGE, url="https://www.adventskalender-gewinnspiele.de/kalender/x.html")
    assert not res["confirmed"] and finder.DIRECTORY_FLAG in res["flags"]


def test_assumed_end_is_set_after_the_checks(fin, monkeypatch):
    finder, _ = fin
    page = ADVENT_PAGE.replace("Vom 1. bis 24. Dezember wartet", "Hier wartet")

    class Response:
        status_code, url, headers = 200, "https://www.beispielverlag.de/adventskalender", {}
        content = page.encode()

        def raise_for_status(self):
            pass
    monkeypatch.setattr(finder.net, "get", lambda *a, **k: Response())
    a = finder.analyze("https://www.beispielverlag.de/adventskalender", follow=False)
    assert a["confirmed"] and a["ends_assumed"] and a["ends"] == "2026-12-24"
    assert finder.ADVENT_ASSUMED_END in a["good"]
    row = {"ends": "2026-12-31", "url_final": a["url_final"]}
    assert finder._merged_end(row, a, a["url_final"]) == "2026-12-31"      # a stored date wins over a guess
    assert finder._merged_end({"ends": None, "url_final": "x"}, a, a["url_final"]) == "2026-12-24"


def test_changing_the_country_re_sorts_tickets(fin):
    finder, store = fin
    store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,active,flags,countries,found_at) "
            "VALUES('https://at.at/a','https://at.at/a','AT only','at.at','new',80,'running','[]','[\"at\"]',1)")
    assert finder.apply_eligibility({"country": "Deutschland", "min_score": 60}) == 1
    g = store.q("SELECT status, flags FROM giveaways WHERE title='AT only'", one=True)
    assert g["status"] == "filtered" and g["flags"] == ["Not open to residents of your country"]
    assert finder.apply_eligibility({"country": "Österreich", "min_score": 60}) == 1
    g = store.q("SELECT status, flags FROM giveaways WHERE title='AT only'", one=True)
    assert g["status"] == "new" and g["flags"] == []
    assert finder.apply_eligibility({"country": "Österreich", "min_score": 60}) == 0


def test_manual_daily_mark_survives_recheck(fin, site):
    finder, store = fin
    gid, _ = finder.add(f"{site}/good.html", cfg={"min_score": 60})
    store.x("UPDATE giveaways SET daily=1, checked_at=0 WHERE id=?", (gid,))
    row = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    finder._replace_analysis(row, finder.analyze(f"{site}/good.html"), {"min_score": 60})
    assert store.q("SELECT daily FROM giveaways WHERE id=?", (gid,), one=True)["daily"] == 1
    store.x("UPDATE giveaways SET daily=1, checked_at=0, discovery_version=3 WHERE id=?", (gid,))
    row = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    finder._replace_analysis(row, finder.analyze(f"{site}/good.html"), {"min_score": 60})
    assert store.q("SELECT daily FROM giveaways WHERE id=?", (gid,), one=True)["daily"] == 0   # pre-1.7.0 guess reset
