"""1.5.0: built-in sources, directory pages without a feed, directory redirects, quiz answers."""
import importlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest
import requests
from playwright.sync_api import expect

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"
SHOTS = Path(__file__).resolve().parent / "screenshots"
SHOTS.mkdir(exist_ok=True)
sys.path.insert(0, str(APP))


@pytest.fixture(scope="module", autouse=True)
def cleanup(env, app_url):
    con = sqlite3.connect(env["DB_PATH"])
    gmax = con.execute("SELECT COALESCE(MAX(id),0) FROM giveaways").fetchone()[0]
    yield
    con.execute("DELETE FROM giveaways WHERE id>?", (gmax,))
    con.execute("DELETE FROM settings WHERE key='sources_off'")
    con.commit()


@pytest.fixture
def fin(workdir, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(workdir / f"src{time.time_ns()}.db"))
    monkeypatch.setenv("OPTIONS_PATH", str(workdir / "options.json"))
    import store
    store._conn = None
    importlib.reload(store)
    import finder
    return importlib.reload(finder), store


def test_directory_page_with_redirect_links(fin, site, workdir):
    finder, store = fin
    other = site.replace("127.0.0.1", "localhost")
    (workdir / "sites" / "directory.html").write_text(f"""<html><head><meta charset="utf-8"></head><body><ul>
      <li><b>Toaster Gewinnspiel</b> Einsendeschluss 31.12.2026 Preis: 3 x 1 Toaster Lösungsvorschlag: Brot
          <a href="/redirect?to={other}/good.html">zum Gewinnspiel</a></li>
      <li><b>Uhr Gewinnspiel</b> Einsendeschluss 31.12.2026 <a href="/redirect?to={other}/form.html">zum Gewinnspiel</a></li>
      <li><b>Grill Gewinnspiel</b> Einsendeschluss 31.12.2026 <a href="/redirect?to={other}/advent.html">zum Gewinnspiel</a></li>
      <li><a href="/impressum/">Impressum</a></li></ul></body></html>""", encoding="utf-8")
    ok, msg = finder.check_feed(f"{site}/directory.html")
    assert ok and "3 giveaway links" in msg
    entries, kind = finder.read_source(f"{site}/directory.html")
    assert kind == "page" and [t for _, t, _ in entries] == ["Toaster Gewinnspiel", "Uhr Gewinnspiel", "Grill Gewinnspiel"]
    assert entries[0][2] == "Brot"
    res = finder.run({"feeds": [f"{site}/directory.html"], "builtin_sources": False, "min_score": 60})
    assert res["checked"] == 3
    g = store.q("SELECT * FROM giveaways WHERE title='Toaster Gewinnspiel'", one=True)
    assert g["url_final"].startswith(other) and g["answer"] == "Brot"     # redirect followed to the real site


def test_detail_page_with_same_site_redirect(fin, site, workdir):
    finder, store = fin
    other = site.replace("127.0.0.1", "localhost")
    (workdir / "sites" / "detail.html").write_text(f"""<html><head><meta charset="utf-8"><title>Detail</title></head><body>
      <p>Lösung: Sonnenschein</p><a href="/redirect?to={other}/good.html">Zum Gewinnspiel</a>
      <a href="/kategorie/technik/">Jetzt teilnehmen und mehr</a></body></html>""", encoding="utf-8")
    a = finder.analyze(f"{site}/detail.html")
    assert a["url_final"].startswith(other) and a["answer"] == "Sonnenschein" and a["via"].endswith("/detail.html")


def test_first_entry_free_is_flagged(fin, workdir, site):
    finder, _ = fin
    (workdir / "sites" / "lotto.html").write_text("""<html><head><meta charset="utf-8"></head><body>
      Die 1. Teilnahme ist kostenlos! Danach 9,90 € im Monat. <a href="/impressum">Impressum</a>
      <a href="/tb">Teilnahmebedingungen</a></body></html>""", encoding="utf-8")
    a = finder.analyze(f"{site}/lotto.html")
    assert "Only the first entry is free" in a["flags"] and a["score"] < 60


def test_builtin_sources_switch(fin):
    finder, store = fin
    urls = finder.active_sources({"feeds": ["https://my.feed/x"]})
    assert urls[:3] == [s["url"] for s in finder.BUILTIN_SOURCES] and urls[-1] == "https://my.feed/x"
    store.set_setting("sources_off", ["mydealz"])
    assert "https://www.mydealz.de/rss/gruppe/gewinnspiele" not in finder.active_sources({})
    assert finder.active_sources({"builtin_sources": False, "feeds": []}) == []
    assert not any("news.google.com" in s["url"] for s in finder.BUILTIN_SOURCES)


def test_sources_panel(page, app_url):
    page.goto(app_url)
    page.get_by_role("tab", name="Setup").click()
    expect(page.locator("#builtin")).to_contain_text("Supergewinne.de")
    expect(page.locator("#builtin")).to_contain_text("switched off in the Configuration tab")   # tests run with it off
    page.locator("#feeds").screenshot(path=SHOTS / "18_sources.png")


def test_sources_api_validates_key(app_url):
    assert requests.post(app_url + "api/sources/evil", json={"on": True}).status_code == 404
    assert requests.post(app_url + "api/sources/mydealz", json={"on": False}).json() == {"ok": True}
    r = requests.get(app_url + "api/sources").json()
    assert [s["on"] for s in r["builtin"] if s["key"] == "mydealz"] == [False]


def test_answer_hint_chip(page, app_url, env):
    con = sqlite3.connect(env["DB_PATH"])
    con.execute("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at,active,answer) VALUES"
                "('https://q.de/a','https://q.de/a','Quiz <b>Reise</b>','q.de','new',85,?,'running','Paris <img src=x>')",
                (time.time(),))
    con.commit()
    page.goto(app_url)
    t = page.get_by_test_id("ticket").filter(has_text="Quiz")
    expect(t).to_contain_text("Answer hint: Paris <img src=x>")
    assert t.locator("img").count() == 0


def test_directory_sites_are_filtered_out(fin, site, monkeypatch):
    """Giveaways stuck on a directory like mitspiel.com can't be entered there – they go to Filtered out."""
    finder, store = fin
    monkeypatch.setattr(finder, "DIRECTORIES", finder.DIRECTORIES | {"127.0.0.1"})   # the test site plays mitspiel.com
    gid, is_new = finder.add(f"{site}/form.html", cfg={"min_score": 60})
    g = store.q("SELECT status, score, flags FROM giveaways WHERE id=?", (gid,), one=True)
    assert not is_new and g["status"] == "filtered" and g["score"] <= 20
    assert finder.DIRECTORY_FLAG in g["flags"]
    # found before this rule: re-sorted on the next run
    old = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,flags,found_at) VALUES"
                  "('https://www.mitspiel.com/gewinnspiel/x','https://www.mitspiel.com/gewinnspiel/x',"
                  "'Bros Company Gewinnspiel 2026','www.mitspiel.com','new',100,'[]',1)")
    keep = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,flags,found_at) VALUES"
                   "('https://www.real-shop.de/gs','https://www.real-shop.de/gs','Echt','www.real-shop.de','new',90,'[]',1)")
    assert finder.refilter_directories() == 1
    assert store.q("SELECT status FROM giveaways WHERE id=?", (old,), one=True)["status"] == "filtered"
    assert store.q("SELECT status FROM giveaways WHERE id=?", (keep,), one=True)["status"] == "new"
