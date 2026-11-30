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
    assert kind == "page" and [e.title for e in entries] == ["Toaster Gewinnspiel", "Uhr Gewinnspiel", "Grill Gewinnspiel"]
    assert entries[0].answer == "Brot"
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
    assert urls[:-1] == [s["url"] for s in finder.BUILTIN_SOURCES] and urls[-1] == "https://my.feed/x"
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


def mock_pages(finder, monkeypatch, pages):
    seen = []

    def get(url, **kwargs):
        seen.append(url)
        default = (200, "Teilnahmebedingungen. Teilnahme kostenlos.") if url.endswith("/regeln") else (404, "")
        code, html = pages.get(url, default)
        response = requests.Response()
        response.url = url
        response.status_code = code
        response._content = html.encode("utf-8")
        return response

    monkeypatch.setattr(finder.net, "get", get)
    return seen


def giveaway(extra="", fields="", terms="/regeln"):
    return f"""<meta charset='utf-8'><title>Grafikkarte gewinnen</title>
        <main><h1>Grafikkarten-Gewinnspiel</h1><p>Teilnahmeschluss: 31.12.2099.</p>
        <p>{extra}</p><form><input type="email" name="email">{fields}
        <button>Jetzt teilnehmen</button></form><a href="{terms}">Teilnahmebedingungen</a></main>
        <footer><a href="/impressum">Impressum</a> <a href="/privacy">Datenschutz</a> Vorkasse</footer>"""


def test_mydealz_rss_rechecks_old_filtered_ticket_without_opening_thread(fin, monkeypatch):
    finder, store = fin
    rss = next(s["url"] for s in finder.BUILTIN_SOURCES if s["key"] == "mydealz")
    thread = "https://www.mydealz.de/diskussion/grafikkarte-gewinnspiel-123"
    purchase = "https://shop.example/gewinnspiel"
    real = "https://another-shop.example/gewinnspiel"
    feed = f"""<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
      <channel><title>mydealz</title><item>
      <title>Grafikkarte gewinnen</title><link>{thread}</link>
      <description><![CDATA[<a href="{purchase}">Zum Deal</a>]]></description>
      <content:encoded><![CDATA[<a href="{real}">{real}</a>]]></content:encoded>
      </item></channel></rss>"""
    seen = mock_pages(finder, monkeypatch, {
        rss: (200, feed), thread: (403, "Bot check"), purchase: (200, giveaway("Ein Kauf ist erforderlich.")),
        real: (200, giveaway("Kein Kauf erforderlich. Für die Teilnahme ist nur eine E-Mail-Adresse anzugeben.")),
    })
    monkeypatch.setattr(finder.time, "sleep", lambda _: None)
    gid = store.x("INSERT INTO giveaways(url,url_final,title,source,domain,status,score,checked_at,found_at) "
                  "VALUES(?,?,?,?,?,'filtered',20,1,1)",
                  (thread, thread, "Alter mydealz-Tipp", "www.mydealz.de", "www.mydealz.de"))
    assert finder.run({"builtin_sources": False, "feeds": [rss]})["new"] == 1
    ticket = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert ticket["status"] == "new" and ticket["url_final"] == real and ticket["category"] == "tech"
    assert thread not in seen
    assert finder.run({"builtin_sources": False, "feeds": [rss]})["new"] == 0


@pytest.mark.parametrize("host, fields, copy, legal, flag", [
    ("store.example", '<input name="telefon" type="tel" required>', "", "", "Phone number required to enter"),
    ("store.example", '<input name="field4" autocomplete="tel-national" required>', "", "", "Phone number required to enter"),
    ("store.example", '<label for="plz">Postleitzahl *</label><input id="plz">', "", "", "Postal address required to enter"),
    ("store.example", '<input name="telefon" type="tel" placeholder="Optional">', "",
     "Im Gewinnfall ist für den Versand eine Anschrift anzugeben.", None),
    ("store.example", "", "", "Für die Teilnahme ist eine Postanschrift anzugeben.", "Postal address required to enter"),
    ("store.example", "", "", "Für die Teilnahme ist eine Anschrift zur Benachrichtigung der Gewinner anzugeben.",
     "Postal address required to enter"),
    ("store.example", "", "Der Kauf ist nicht erforderlich.", "Keine Teilnahmegebühr. Ein Kauf ist keine Voraussetzung.", None),
    ("store.example", "", "Teilnahme kostenlos.", "Lade deinen Kassenbon hoch.", "Purchase required before entry"),
    ("store.example", '<input type="file" name="kassenbon" required>', "", "", "Purchase required before entry"),
    ("www.mediamarkt.de", '<input name="telefon" aria-required="true">', "", "", None),
    ("www.mediamarkt.de", "", "", "Teilnahme nur mit einem Kauf.", "Purchase required before entry"),
    ("promo.mediamarkt.de", '<input name="wohnadresse" required>', "", "", "Postal address required to enter"),
    ("www.mediamarkt.de.example", '<input name="telefon" required>', "", "", "Phone number required to enter"),
    ("prize.gratis", "", "", "", "Suspicious .gratis domain"),
])
def test_entry_requirements(fin, monkeypatch, host, fields, copy, legal, flag):
    finder, store = fin
    url = f"https://{host}/gewinnspiel"
    seen = mock_pages(finder, monkeypatch, {
        url: (200, giveaway(copy, fields)),
        f"https://{host}/regeln": (200, f"<meta charset='utf-8'><main>{legal or 'Teilnahme ab 18 Jahren.'}</main>"),
    })
    gid, new = finder.add(url, source="feed.example", cfg={"min_score": 0})
    ticket = store.q("SELECT status, flags, good FROM giveaways WHERE id=?", (gid,), one=True)
    assert new == (flag is None)
    if flag:
        assert ticket["status"] == "filtered" and flag in ticket["flags"]
    if host == "prize.gratis":
        assert seen == []
    if host == "www.mediamarkt.de" and fields:
        assert finder.rules.PHONE in ticket["good"]


def test_recheck_filters_existing_ticket_when_address_becomes_required(fin, monkeypatch):
    finder, store = fin
    url = "https://store.example/gewinnspiel"
    pages = {url: (200, giveaway())}
    mock_pages(finder, monkeypatch, pages)
    monkeypatch.setattr(finder.time, "sleep", lambda _: None)
    gid, new = finder.add(url, source="feed.example")
    assert new
    pages[url] = (200, giveaway(fields='<input name="shippingAddress" autocomplete="street-address" required>'))
    finder.recheck(max_age_h=0)
    ticket = store.q("SELECT status, flags FROM giveaways WHERE id=?", (gid,), one=True)
    assert ticket["status"] == "filtered" and finder.rules.ADDRESS in ticket["flags"]


@pytest.mark.parametrize("target, rules_page", [
    ("/regeln", (403, "Login")),
    ("/regeln", (200, "Teilnahmebedingungen. Bitte melden Sie sich an.")),
    ("https://external.example/gewinnspielbedingungen", (200, "Teilnahme erst nach Kauf.")),
    ("#regeln", (404, "")),
])
def test_unreadable_linked_rules_filter_automatic_result(fin, monkeypatch, target, rules_page):
    finder, store = fin
    url = "https://shop.example/gewinnspiel"
    seen = mock_pages(finder, monkeypatch, {
        url: (200, giveaway(terms=target)), "https://shop.example/regeln": rules_page,
    })
    gid, new = finder.add(url, source="feed.example", cfg={"min_score": 0})
    assert not new and finder.rules.NOT_CONFIRMED in store.q(
        "SELECT flags FROM giveaways WHERE id=?", (gid,), one=True)["flags"]
    if target.startswith("https://external."):
        assert target not in seen


def test_rules_at_page_fragment_are_readable(fin, monkeypatch):
    finder, _ = fin
    url = "https://shop.example/gewinnspiel"
    page = giveaway(terms="#regeln").replace(
        "</main>", '<section id="regeln"><h2>Teilnahmebedingungen</h2>Teilnahme ab 18 Jahren.</section></main>',
    )
    seen = mock_pages(finder, monkeypatch, {url: (200, page)})
    assert finder.add(url, source="feed.example")[1]
    assert seen == [url]


def test_recheck_keeps_landing_page_and_filters_new_purchase_requirement(fin, monkeypatch):
    finder, store = fin
    landing = "https://www.alternate.de/aktion"
    entry = "https://www.alternate.de/teilnahme"
    promo = """<meta charset='utf-8'><title>SSD Gewinnspiel</title>
        <main><p>Teilnahmeschluss: 31.12.2099.</p><a href="/teilnahme">Jetzt teilnehmen</a></main>"""
    pages = {landing: (200, promo), entry: (200, giveaway())}
    mock_pages(finder, monkeypatch, pages)
    monkeypatch.setattr(finder.time, "sleep", lambda _: None)
    gid, new = finder.add(landing, source="feed.example")
    ticket = store.q("SELECT url_final, organizer_url FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and ticket == {"url_final": entry, "organizer_url": landing}
    pages[entry] = (200, giveaway(fields='<input name="kassenbon" type="file" required>'))
    finder.recheck(max_age_h=0)
    ticket = store.q("SELECT status, flags FROM giveaways WHERE id=?", (gid,), one=True)
    assert ticket["status"] == "filtered" and finder.rules.PURCHASE in ticket["flags"]


def test_entry_form_does_not_override_unreadable_landing_page_rules(fin, monkeypatch):
    finder, store = fin
    landing = "https://www.alternate.de/aktion"
    entry = "https://www.alternate.de/teilnahme"
    promo = """<meta charset='utf-8'><title>SSD Gewinnspiel</title>
        <main><p>Teilnahmeschluss: 31.12.2099.</p><a href="/teilnahme">Jetzt teilnehmen</a>
        <a href="https://external.example/gewinnspielbedingungen">Teilnahmebedingungen</a></main>"""
    mock_pages(finder, monkeypatch, {landing: (200, promo), entry: (200, giveaway())})
    gid, new = finder.add(landing, source="feed.example")
    assert not new and finder.rules.NOT_CONFIRMED in store.q(
        "SELECT flags FROM giveaways WHERE id=?", (gid,), one=True)["flags"]


def test_externally_hosted_form_inherits_purchase_requirement(fin, monkeypatch):
    finder, store = fin
    landing = "https://www.alternate.de/aktion"
    entry = "https://contest.example/teilnahme"
    promo = f"""<meta charset='utf-8'><title>SSD Gewinnspiel</title>
        <main><p>Teilnahmeschluss: 31.12.2099. Teilnahme nur mit einem Kauf.</p>
        <a href="{entry}">Jetzt teilnehmen</a></main>"""
    mock_pages(finder, monkeypatch, {landing: (200, promo), entry: (200, giveaway())})
    gid, new = finder.add(landing, source="feed.example")
    ticket = store.q("SELECT status, url_final, flags FROM giveaways WHERE id=?", (gid,), one=True)
    assert not new and ticket["status"] == "filtered" and ticket["url_final"] == entry
    assert finder.rules.PURCHASE in ticket["flags"]


def test_instagram_post_needs_public_caption_or_official_rules(fin, monkeypatch):
    finder, store = fin
    post = "https://www.instagram.com/p/Gpu123/"
    confirmed = "https://www.instagram.com/reel/Hardware456/"
    unverified = "https://www.instagram.com/p/Fake/"
    organizer = "https://www.caseking.de/blog/gewinnspiel"
    mock_pages(finder, monkeypatch, {
        post: (403, "Login"),
        organizer: (200, f"""<meta charset="utf-8"><title>Caseking GPU Giveaway</title>
              <main><h1>Grafikkarten-Gewinnspiel</h1><p>Kommentiere den Beitrag auf Instagram.
              Teilnahmeschluss: 31.12.2099.</p><a href="{post}?igsh=abc">Zum Instagram-Gewinnspiel</a></main>"""),
        confirmed: (200, """<meta property="og:description"
                   content='10 likes, 4 comments - alternate.de on November 29, 2026:
                   "Grafikkarten-Gewinnspiel! Kommentiere den Beitrag. Teilnahmeschluss: 31.12.2099."'>"""),
        unverified: (200, """<meta property="og:description"
                   content='4 likes, 2 comments - unverifiziert on November 29, 2026:
                   "Grafikkarten-Gewinnspiel! Folge uns. Teilnahmeschluss: 31.12.2099."'>"""),
    })
    gid, new = finder.add(organizer, source="feed.example")
    assert new
    ticket = store.q("SELECT url_final, organizer_url, good FROM giveaways WHERE id=?", (gid,), one=True)
    assert ticket["url_final"] == post and ticket["organizer_url"] == organizer
    assert finder.rules.INSTAGRAM in ticket["good"]
    assert finder.add(confirmed, source="feed.example")[1]
    gid, new = finder.add(unverified, cfg={"min_score": 0}, manual=True)
    assert not new and finder.rules.INSTAGRAM_UNVERIFIED in store.q(
        "SELECT flags FROM giveaways WHERE id=?", (gid,), one=True)["flags"]


def test_prize_value_and_evidence_cite_organizer_rules(fin, monkeypatch):
    finder, store = fin
    url = "https://shop.example/gewinnspiel"
    rules_url = "https://shop.example/regeln"
    page = giveaway("Hauptgewinn: ein Saugroboter im Wert von 1.299,99 €.")
    page = page.replace("Grafikkarte gewinnen", "Sommer-Gewinnspiel").replace("Grafikkarten-Gewinnspiel", "Gewinnspiel")
    mock_pages(finder, monkeypatch, {
        url: (200, page), rules_url: (200, "Teilnahme kostenlos. Kein Kauf erforderlich."),
    })
    gid, new = finder.add(url, source="feed.example")
    ticket = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and ticket["prize_kind"] == "appliances" and ticket["advertised_value"] == 1299.99
    assert "Saugroboter" in ticket["prize_mention"]
    proof = ticket["entry_evidence"]
    assert proof["purchase"]["url"] == rules_url and "Kein Kauf" in proof["purchase"]["excerpt"]
    assert proof["address"]["state"] == "observed" and proof["address"]["url"] == url
    assert ticket["prize_value"] is None


@pytest.mark.parametrize("wording", [
    "Eine Teilnahme ohne Kauf ist nicht möglich.",
    "Ohne Kauf ist keine Teilnahme möglich.",
    "Ohne vorherigen Kauf ist die Teilnahme ausgeschlossen.",
    "You cannot enter without a purchase.",
])
def test_purchase_denial_is_not_marked_purchase_free(fin, monkeypatch, wording):
    finder, store = fin
    url = "https://shop.example/gewinnspiel"
    rules_url = "https://shop.example/regeln"
    mock_pages(finder, monkeypatch, {url: (200, giveaway()), rules_url: (200, wording)})
    gid, new = finder.add(url, source="feed.example")
    ticket = store.q("SELECT status,flags,entry_evidence FROM giveaways WHERE id=?", (gid,), one=True)
    assert not new and ticket["status"] == "filtered" and finder.rules.PURCHASE in ticket["flags"]
    proof = ticket["entry_evidence"]["purchase"]
    assert proof["state"] == "required" and proof["url"] == rules_url and wording in proof["excerpt"]


@pytest.mark.parametrize("copy, value", [
    ("Win a camera worth 49.99 EUR", 49.99),
    ("Win a camera worth €49.99", 49.99),
    ("Win a camera worth EUR 1,299.99", 1299.99),
    ("Kamera im Wert von 1.299,99 Euro", 1299.99),
    ("Kamera im Wert von 1.299 Euro", 1299),
    ("Kamera im Wert von 49,99 Euro", 49.99),
    ("Kamera im Wert von 49,99,00 Euro", None),
])
def test_advertised_euros_in_german_and_english(fin, copy, value):
    finder, _ = fin
    assert finder.prizes.describe(copy)[2] == value


def test_sources_share_one_campaign_and_keep_different_campaign_ids(fin, monkeypatch):
    finder, store = fin
    first, second = "https://first.example/feed", "https://second.example/feed"
    direct = "https://shop.example/gewinnspiel?key=one"
    tracked = direct + "&utm_campaign=promo"
    other = "https://shop.example/gewinnspiel?key=two"
    feeds = {
        first: [tracked, direct], second: [direct, other],
    }
    pages = {tracked: (200, giveaway()), other: (200, giveaway())}
    for source, links in feeds.items():
        items = "".join(f"<item><title>Grafikkarte</title><link>{link.replace('&', '&amp;')}</link></item>"
                        for link in links)
        pages[source] = (200, f"<rss version='2.0'><channel><title>Feed</title>{items}</channel></rss>")
    seen = mock_pages(finder, monkeypatch, pages)
    monkeypatch.setattr(finder.time, "sleep", lambda _: None)
    assert finder.run({"builtin_sources": False, "feeds": [first, second]})["new"] == 2
    assert store.q("SELECT url_final FROM giveaways ORDER BY id") == [{"url_final": tracked}, {"url_final": other}]
    assert direct not in seen
    metrics = store.source_metrics()
    assert (metrics[first]["checked"], metrics[first]["suitable"], metrics[first]["discovered"]) == (1, 1, 1)
    assert (metrics[second]["checked"], metrics[second]["suitable"], metrics[second]["discovered"]) == (2, 2, 1)
    store.x("UPDATE giveaways SET ends='2000-01-01'")
    store.expire()
    assert store.source_metrics()[first]["suitable"] == 1
    assert store.source_metrics()[second]["suitable"] == 2


@pytest.mark.parametrize("public_caption", [True, False])
def test_official_entry_form_reuses_instagram_campaign(fin, monkeypatch, public_caption):
    finder, store = fin
    organizer = "https://www.caseking.de/ssd-gewinnspiel"
    post = "https://www.instagram.com/p/Prize123/"
    promo = giveaway().replace("</main>", f'<p>Kommentiere den Beitrag auf Instagram.</p><a href="{post}">'
                                            "Zum Instagram-Gewinnspiel</a></main>")
    caption = """<meta property="og:description" content='1 likes - caseking.de on January 1, 2027:
                "SSD Gewinnspiel. Folge uns. Teilnahmeschluss: 31.12.2099."'>"""
    mock_pages(finder, monkeypatch, {post: (200, caption) if public_caption else (403, "Login"), organizer: (200, promo)})
    gid, new = finder.add(post, source="feed.example")
    assert new is public_caption
    assert finder.add(organizer, source="retailer.example") == (gid, not public_caption)
    assert store.q("SELECT url_final,entry_effort,status FROM giveaways") == [
        {"url_final": organizer, "entry_effort": "form", "status": "new"},
    ]


def test_existing_campaign_deduplication_preserves_entered_history(fin):
    finder, store = fin
    base = "https://shop.example/gewinnspiel"
    with sqlite3.connect(store.DB_PATH) as conn:
        conn.executescript(store.SCHEMA)
        for variant, status, entered in (("", "entered", 1), ("?utm_source=blog", "new", None),
                                         ("?utm_source=mail", "won", 2)):
            conn.execute("INSERT INTO giveaways(url,url_final,title,status,entered_at) VALUES(?,?,?,?,?)",
                         (base + variant, base + variant, "SSD Giveaway", status, entered))
    tickets = store.q("SELECT id,status,duplicate_of FROM giveaways ORDER BY id")
    assert tickets == [{"id": 1, "status": "entered", "duplicate_of": None},
                       {"id": 2, "status": "new", "duplicate_of": 3},
                       {"id": 3, "status": "won", "duplicate_of": None}]
    assert store.find_campaign(base)["id"] == 3


def test_campaign_migration_retries_after_interruption(fin, monkeypatch):
    _, store = fin
    base = "https://shop.example/gewinnspiel"
    with sqlite3.connect(store.DB_PATH) as conn:
        conn.executescript(store.SCHEMA)
        conn.execute("INSERT INTO giveaways(url,url_final,title,status) VALUES(?,?,?,'new')",
                     (base, base, "SSD Giveaway"))
    backfill = store._backfill_campaign_links

    def interrupted(conn):
        backfill(conn)
        raise RuntimeError("interrupted during migration")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_backfill_campaign_links", interrupted)
        with pytest.raises(RuntimeError, match="interrupted"):
            store.find_campaign(base)
    assert store._conn is None
    assert store.find_campaign(f"{base}?utm_source=test")["url"] == base
