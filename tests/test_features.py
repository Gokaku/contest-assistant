"""Features added in 1.1.0: link following, dates, daily giveaways, spam folder, brand match, reminders."""
import importlib
import os
import sys
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"


@pytest.fixture(scope="module")
def m(workdir, site):
    os.environ["DB_PATH"] = str(workdir / "features.db")
    os.environ["OPTIONS_PATH"] = str(workdir / "options.json")
    sys.path.insert(0, str(APP))
    import store, finder, mailwatch, config, reminders, notify  # noqa: E401
    store._conn = None
    for mod in (store, finder, mailwatch, reminders):
        importlib.reload(mod)
    sent = []
    notify.send = lambda title, msg, tag="": sent.append((title, msg))
    mailwatch.notify.send = notify.send
    reminders.notify.send = notify.send

    class M:  # namespace
        pass
    ns = M()
    ns.store, ns.finder, ns.mailwatch, ns.config, ns.reminders, ns.sent = store, finder, mailwatch, config, reminders, sent
    return ns


@pytest.mark.parametrize("text,iso", [
    ("Teilnahmeschluss ist der 31. Dezember 2026.", "2026-12-31"),
    ("Das Gewinnspiel endet am Sonntag, den 4.1.27", "2027-01-04"),
    ("The giveaway ends on January 5th, 2027", "2027-01-05"),
    ("Einsendeschluss: 3. März 2027", "2027-03-03"),
    ("Ein Wochenende in Berlin am 12.03.2027 gewinnen", None),
])
def test_end_dates(m, text, iso):
    assert m.finder.parse_end(text) == iso


def test_follows_link_to_real_giveaway(m, site, workdir):
    other = site.replace("127.0.0.1", "localhost")
    (workdir / "sites" / "article.html").write_text(
        '<html><head><meta charset="utf-8"><title>News: E-Bike-Verlosung</title></head><body>'
        f'<p>Tolles Gewinnspiel!</p><a href="https://facebook.com/x">Teilen</a>'
        f'<a href="{other}/good.html">Zum Gewinnspiel</a><a href="/impressum">Impressum</a></body></html>')
    a = m.finder.analyze(f"{site}/article.html")
    assert a["url_final"].startswith(other) and a["via"].endswith("/article.html")
    assert a["ends"] == "2026-12-31"


def test_daily_giveaway_flow(m, site):
    gid, new = m.finder.add(f"{site}/advent.html", cfg=m.config.load())
    g = m.store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    assert new and g["daily"] == 1 and g["ends"] == "2026-12-24"
    yesterday = time.time() - 86400
    m.store.x("UPDATE giveaways SET status='entered', entered_at=?, last_entry_at=? WHERE id=?", (yesterday, yesterday, gid))
    assert [r["id"] for r in m.store.daily_due()] == [gid]
    m.store.x("UPDATE giveaways SET last_entry_at=? WHERE id=?", (time.time(), gid))
    assert m.store.daily_due() == []


def test_spam_folder_found_and_checked(m, monkeypatch):
    seen = []

    class FakeIMAP:
        def __init__(self, *a, **k): pass
        def login(self, u, p): pass
        def logout(self): pass
        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"',
                          b'(\\Noselect \\HasChildren) "/" "[Gmail]"', b'(\\HasNoChildren) "/" "Gesendet"']
        def select(self, folder, readonly=False):
            seen.append(folder)
            return "OK", [b"1"]
        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"7"]
            msg = EmailMessage()
            msg["From"], msg["Subject"] = "Shop <news@shop.de>", "Bitte bestätigen Sie Ihre Teilnahme"
            msg.set_content("Klicken Sie, um Ihre Teilnahme zu bestätigen.")
            return "OK", [(b"7 (BODY[] {1})", msg.as_bytes())]

    monkeypatch.setattr(m.mailwatch.imaplib, "IMAP4_SSL", FakeIMAP)
    cfg = {"imap_server": "x", "imap_user": "u@x", "imap_password": "p", "imap_folders": ["INBOX"]}
    t = m.mailwatch.test_connection(cfg)
    assert t["ok"] and t["spam"] == ["[Gmail]/Spam"] and t["checked"] == ["INBOX", "[Gmail]/Spam"]
    res = m.mailwatch.run(cfg)
    assert seen[-2:] == ['"INBOX"', '"[Gmail]/Spam"'] and res["new_mails"] == 2
    assert any("Confirm your entry" in s[0] for s in m.sent)


def test_login_error_is_friendly(m, monkeypatch):
    class Bad:
        def __init__(self, *a, **k): pass
        def login(self, u, p): raise m.mailwatch.imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
    monkeypatch.setattr(m.mailwatch.imaplib, "IMAP4_SSL", Bad)
    t = m.mailwatch.test_connection({"imap_server": "x", "imap_user": "u", "imap_password": "p"})
    assert not t["ok"] and "app password" in t["error"]


def test_brand_match_through_agency(m):
    gid = m.store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,entered_at,found_at) VALUES"
                    "('https://www.kaffeehaus.de/gs','https://www.kaffeehaus.de/gs','Kaffeemaschine','www.kaffeehaus.de',"
                    "'entered',90,?,1)", (time.time(),))
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "Gewinnspiel-Team <noreply@agentur-mail.com>", "Kaffeehaus Gewinnspiel: Sie haben gewonnen!"
    msg.set_content("Herzlichen Glückwunsch, Sie haben die Kaffeemaschine gewonnen.")
    m.mailwatch.handle("brand1", msg)
    g = m.store.q("SELECT * FROM giveaways WHERE id=?", (gid,), one=True)
    # matched by brand, but sent by an agency domain without verification: shown, never auto-marked as won
    assert g["status"] == "entered"
    assert m.store.q("SELECT giveaway_id FROM mails WHERE uid='brand1'", one=True)["giveaway_id"] == gid
    assert "NOT verified" in m.sent[-1][1]


def test_ending_soon_reminds_once(m):
    m.sent.clear()
    m.store.x("INSERT INTO giveaways(url,title,domain,status,score,ends,found_at,active) VALUES"
              "('https://e.de/1','Endet morgen','e.de','new',80,date('now','localtime','+1 day'),1,'running')")
    m.reminders.ending_soon()
    m.reminders.ending_soon()
    assert len([s for s in m.sent if "ending soon" in s[0]]) == 1


def test_daily_digest_once_per_day(m, site):
    m.sent.clear()
    gid = m.store.q("SELECT id FROM giveaways WHERE daily=1", one=True)["id"]
    m.store.x("UPDATE giveaways SET last_entry_at=? WHERE id=?", (time.time() - 86400 * 2, gid))
    m.store.set_setting("daily_digest_sent", None)
    early = datetime.now().replace(hour=6)
    m.reminders.daily_digest({"reminder_hour": 9}, now=early)
    assert not m.sent
    late = datetime.now().replace(hour=10)
    m.reminders.daily_digest({"reminder_hour": 9}, now=late)
    m.reminders.daily_digest({"reminder_hour": 9}, now=late)
    assert len(m.sent) == 1 and "daily giveaway" in m.sent[0][0]


def test_brand_word_does_not_match_new_giveaway(m):
    gid = m.store.x("INSERT INTO giveaways(url,url_final,title,domain,status,score,found_at) VALUES"
                    "('https://www.bild.de/gs','https://www.bild.de/gs','Auto','www.bild.de','new',90,?)", (time.time(),))
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "Shop <info@anderer-shop.de>", "Vielen Dank für Ihre Teilnahme"
    msg.set_content("Ihre Teilnahme ist eingegangen. Im Bild sehen Sie den Preis. https://facebook.com/x")
    m.mailwatch.handle("brandword1", msg)
    assert m.store.q("SELECT status FROM giveaways WHERE id=?", (gid,), one=True)["status"] == "new"


def test_ui_settings_merge_with_config(m):
    m.store.set_setting("feeds", ["https://a.example/feed"])
    m.store.set_setting("blocked_words", ["Casino"])
    cfg = m.config.load()
    assert "https://a.example/feed" in cfg["feeds"] and "Casino" in cfg["blocked_words"]


def test_prune_keeps_entered(m):
    old = time.time() - 400 * 86400
    m.store.x("INSERT INTO giveaways(url,title,status,score,found_at) VALUES('https://old/1','alt','expired',50,?)", (old,))
    m.store.x("INSERT INTO giveaways(url,title,status,score,found_at) VALUES('https://old/2','alt','entered',50,?)", (old,))
    m.store.x("INSERT INTO mails(uid,kind,seen_at) VALUES('old-other','other',?)", (old,))
    m.store.prune(14)
    assert not m.store.q("SELECT 1 AS x FROM giveaways WHERE url='https://old/1'")
    assert m.store.q("SELECT 1 AS x FROM giveaways WHERE url='https://old/2'")
    assert not m.store.q("SELECT 1 AS x FROM mails WHERE uid='old-other'")


@pytest.mark.parametrize("raw,iso", [("17.09.2000", "2000-09-17"), ("1.2.1999", "1999-02-01"), ("2000-09-17", "2000-09-17")])
def test_birth_date_formats(m, raw, iso):
    assert m.config.normalize_date(raw) == iso


def test_schema_accepts_german_date():
    import re as _re
    import yaml
    cfg = yaml.safe_load((APP.parent / "config.yaml").read_text())
    pat = _re.search(r"match\((.*)\)\?$", cfg["schema"]["birth_date"])[1]
    for ok in ("17.09.2000", "2000-09-17", ""):
        assert _re.fullmatch(pat, ok)
    assert not _re.fullmatch(pat, "17/09/2000")
