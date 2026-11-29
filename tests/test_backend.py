"""Seriositäts-Check, Laufzeit-Erkennung und Mail-Auswertung (ohne Browser)."""
import importlib
import os
import sys
from email.message import EmailMessage
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "gewinnspiel_assistent" / "app"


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


def test_seriös(mods, site):
    store, finder, _, config = mods
    gid, new = finder.add(site + "/good.html", cfg=config.load())
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and g["status"] == "neu" and g["score"] >= 80
    assert g["active"] == "läuft" and g["ends"] == "2026-12-31"
    assert g["title"].startswith("Gewinne einen E-Bike – Musterfirma")  # Umlaute/Gedankenstrich korrekt


def test_unseriös_wird_aussortiert(mods, site):
    store, finder, _, config = mods
    gid, new = finder.add(site + "/bad.html", cfg=config.load())
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert not new and g["status"] == "gefiltert" and g["score"] < 30
    assert "Gewinnspiel-Eintragungsdienst" in g["flags"]


def test_beendet_erkannt(mods, site):
    store, finder, _, config = mods
    gid, _ = finder.add(site + "/ended.html", cfg=config.load())
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert g["active"] == "beendet" and g["status"] == "abgelaufen"


def test_recheck_merkt_ende(mods, site, workdir):
    store, finder, _, config = mods
    page = workdir / "sites" / "later.html"
    page.write_text((workdir / "sites" / "good.html").read_text().replace("E-Bike", "Kaffeemaschine"))
    gid, _ = finder.add(site + "/later.html", cfg=config.load())
    store.x("UPDATE giveaways SET status='teilgenommen', entered_at=1 WHERE id=?", (gid,))
    page.write_text('<html><head><meta charset="utf-8"></head><body>Die Aktion ist beendet.</body></html>')
    finder.recheck(max_age_h=0)
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert g["active"] == "beendet" and g["status"] == "teilgenommen"


def test_seite_weg_404(mods, site):
    store, finder, _, config = mods
    a = finder.analyze(site + "/gibts-nicht.html")
    assert a["active"] == "beendet"


@pytest.mark.parametrize("frm,subj,body,kind", [
    ("Musterfirma <gewinnspiel@musterfirma.de>", "Herzlichen Glückwunsch – Sie haben gewonnen!",
     "Sie haben das E-Bike gewonnen. Bitte melden Sie sich innerhalb von 14 Tagen.", "gewinn"),
    ("Gewinnzentrale <gewinn.de@gmail.com>", "Sie haben 50.000 € gewonnen",
     "Zahlen Sie die Bearbeitungsgebühr von 49 € per Paysafecard innerhalb von 24 Stunden: bit.ly/xyz", "verdacht"),
    ("Shop <news@shop.de>", "Bitte bestätigen Sie Ihre Teilnahme", "Klicken Sie, um Ihre Teilnahme zu bestätigen.",
     "bestaetigung"),
    ("Musterfirma <info@musterfirma.de>", "Ihr Gewinnspiel-Ergebnis",
     "Leider haben Sie dieses Mal nicht gewonnen. Viel Glück beim nächsten Mal!", "verloren"),
    ("Shop <news@shop.de>", "Jetzt gewinnen: Sommer-Sale", "Bis zu 50% Rabatt", "sonstige"),
])
def test_mail_klassifizierung(mods, frm, subj, body, kind):
    _, _, mailwatch, _ = mods
    from email.utils import parseaddr
    text, links = mailwatch.body_text(mk(frm, subj, body))
    k, flags, _ = mailwatch.classify(parseaddr(frm)[1], subj, text, links)
    assert k == kind, flags


def test_gewinn_mail_setzt_status(mods):
    store, _, mailwatch, _ = mods
    gid = store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,entered_at,found_at) "
                  "VALUES('https://www.musterfirma.de/gs','https://www.musterfirma.de/gs','E-Bike','www.musterfirma.de',"
                  "'teilgenommen',90,1,1)")
    mailwatch.handle("u1", mk("Musterfirma <gewinnspiel@musterfirma.de>", "Sie haben gewonnen!", "Glückwunsch, Sie haben gewonnen."))
    g = store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert g["status"] == "gewonnen" and g["ergebnis"] == "gewinn gemeldet"
