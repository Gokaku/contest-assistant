"""Legit check, end-date detection and mail classification (no browser)."""
import importlib
import os
import sys
from email.message import EmailMessage
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"


@pytest.fixture(scope="module")
def mods(workdir, site):
    os.environ["DB_PATH"] = str(workdir / "unit.db")
    os.environ["OPTIONS_PATH"] = str(workdir / "options.json")
    sys.path.insert(0, str(APP))
    import store, finder, mailwatch, config  # noqa: E401
    for m in (store, finder, mailwatch):
        importlib.reload(m)
    return store, finder, mailwatch, config


def mk(frm, subj, body):
    m = EmailMessage()
    m["From"], m["Subject"] = frm, subj
    m.set_content(body)
    return m


def test_legit_giveaway(mods, site):
    store, finder, _, config = mods
    gid, new = finder.add(site + "/good.html", cfg=config.load())
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and g["status"] == "new" and g["score"] >= 80
    assert g["active"] == "running" and g["ends"] == "2026-12-31"
    assert g["title"].startswith("Gewinne einen E-Bike – Musterfirma")  # umlauts and dashes decoded correctly


def test_dodgy_giveaway_is_filtered(mods, site):
    store, finder, _, config = mods
    gid, new = finder.add(site + "/bad.html", cfg=config.load())
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert not new and g["status"] == "filtered" and g["score"] < 30
    assert "Sweepstakes entry service" in g["flags"]


def test_ended_page_detected(mods, site):
    store, finder, _, config = mods
    gid, _ = finder.add(site + "/ended.html", cfg=config.load())
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert g["active"] == "ended" and g["status"] == "expired"


def test_recheck_notices_end(mods, site, workdir):
    store, finder, _, config = mods
    page = workdir / "sites" / "later.html"
    page.write_text((workdir / "sites" / "good.html").read_text().replace("E-Bike", "Kaffeemaschine"))
    gid, _ = finder.add(site + "/later.html", cfg=config.load())
    store.x("UPDATE giveaways SET status='entered', entered_at=1 WHERE id=?", (gid,))
    page.write_text('<html><head><meta charset="utf-8"></head><body>Die Aktion ist beendet.</body></html>')
    finder.recheck(max_age_h=0)
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert g["active"] == "ended" and g["status"] == "entered"


def test_missing_page_404(mods, site):
    store, finder, _, config = mods
    a = finder.analyze(site + "/gibts-nicht.html")
    assert a["active"] == "ended"


@pytest.mark.parametrize("frm,subj,body,kind", [
    ("Musterfirma <gewinnspiel@musterfirma.de>", "Herzlichen Glückwunsch – Sie haben gewonnen!",
     "Sie haben das E-Bike gewonnen. Bitte melden Sie sich innerhalb von 14 Tagen.", "win"),
    ("Gewinnzentrale <gewinn.de@gmail.com>", "Sie haben 50.000 € gewonnen",
     "Zahlen Sie die Bearbeitungsgebühr von 49 € per Paysafecard innerhalb von 24 Stunden: bit.ly/xyz", "suspicious"),
    ("Shop <news@shop.de>", "Bitte bestätigen Sie Ihre Teilnahme", "Klicken Sie, um Ihre Teilnahme zu bestätigen.",
     "confirmation"),
    ("Musterfirma <info@musterfirma.de>", "Ihr Gewinnspiel-Ergebnis",
     "Leider haben Sie dieses Mal nicht gewonnen. Viel Glück beim nächsten Mal!", "lost"),
    ("Shop <news@shop.de>", "Jetzt gewinnen: Sommer-Sale", "Bis zu 50% Rabatt", "other"),
])
def test_mail_classification(mods, frm, subj, body, kind):
    _, _, mailwatch, _ = mods
    from email.utils import parseaddr
    text, links = mailwatch.body_text(mk(frm, subj, body))
    k, flags, _, _ = mailwatch.classify(parseaddr(frm)[1], subj, text, links)
    assert k == kind, flags


def test_win_mail_sets_status(mods):
    store, _, mailwatch, _ = mods
    gid = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,entered_at,found_at) "
                  "VALUES('https://www.musterfirma.de/gs','https://www.musterfirma.de/gs','E-Bike','www.musterfirma.de',"
                  "'entered',90,1,1)")
    msg = mk("Musterfirma <gewinnspiel@musterfirma.de>", "Sie haben gewonnen!", "Glückwunsch, Sie haben gewonnen.")
    import dkimtest
    dkimtest.handle(mailwatch, "u1", msg)                     # real DKIM signature from musterfirma.de
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert g["status"] == "won" and g["result"] == "win reported"
