"""1.7.0: the New list is sorted by recommendation – good, big prizes with real chances first."""
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

import requests

APP = Path(__file__).resolve().parent.parent / "contest_assistant" / "app"
sys.path.insert(0, str(APP))
import prizes  # noqa: E402

TODAY = date(2026, 12, 1)


def g(**kw):
    base = {"id": 1, "title": "Gewinnspiel", "category": None, "prize_kind": None, "advertised_value": None,
            "entry_effort": "form", "ends": "2026-12-31", "prizes": 1, "score": 80, "good": [], "daily": 0,
            "advent": 0, "found_at": 1}
    return {**base, **kw}


def rec(item, likes=(), dislikes=()):
    return prizes.recommendation(item, likes, dislikes, {}, today=TODAY)


def test_big_prize_beats_voucher_and_books():
    ebike, _ = rec(g(category="mobility", prize_kind="bicycles", advertised_value=2500))
    voucher, _ = rec(g(category="vouchers", title="50 € Gutschein"))
    books, _ = rec(g(category="books", prize_kind="books"))
    assert ebike > voucher and ebike > books


def test_reasons_explain_the_score():
    score, reasons = rec(g(category="mobility", prize_kind="bicycles", advertised_value=2500, prizes=20,
                           good=["Established retailer"], ends="2026-12-02"), likes=("mobility",))
    assert {"Big prize", "Your interest", "20 winners", "Simple form", "Established retailer", "Ends soon"} <= set(reasons)
    assert score >= 85


def test_interest_effort_and_legit_score_count():
    plain, _ = rec(g(category="household"))
    liked, _ = rec(g(category="household"), likes=("household",))
    disliked, _ = rec(g(category="household"), dislikes=("household",))
    account, _ = rec(g(category="household", entry_effort="account"))
    shaky, _ = rec(g(category="household", score=60))
    assert disliked < plain < liked and account < plain and shaky < plain


def test_more_winners_and_daily_chances_rank_higher():
    one, _ = rec(g(category="tech", prize_kind="consoles"))
    many, _ = rec(g(category="tech", prize_kind="consoles", prizes=50))
    advent, reasons = rec(g(category="tech", prize_kind="consoles", advent=1, daily=1))
    assert many > one and advent > one and "A chance every day" in reasons


def test_sort_modes():
    items = [dict(g(id=1, ends="2026-12-20", advertised_value=100, found_at=3), recommend=50),
             dict(g(id=2, ends="2026-12-05", advertised_value=None, found_at=1), recommend=90),
             dict(g(id=3, ends=None, advertised_value=900, found_at=2), recommend=70)]
    order = {s: [x["id"] for x in sorted(items, key=prizes.sort_key(s))] for s in prizes.SORTS}
    assert order == {"recommended": [2, 3, 1], "ending": [2, 1, 3], "value": [3, 1, 2], "newest": [1, 3, 2]}


def test_api_sorts_new_list(app_url, env):
    con = sqlite3.connect(env["DB_PATH"])
    ids = []
    for title, kind, cat, value in (("Rec Gutschein 10 €", None, "vouchers", 10),
                                    ("Rec E-Bike", "bicycles", "mobility", 3000)):
        ids.append(con.execute(
            "INSERT INTO giveaways(url,url_final,title,domain,status,score,active,ends,found_at,category,prize_kind,"
            "advertised_value,entry_effort) VALUES(?,?,?,'rec.de','new',90,'running','2099-01-01',?,?,?,?,'form')",
            (f"https://rec.de/{title}", f"https://rec.de/{title}", title, time.time(), cat, kind, value)).lastrowid)
    con.commit()
    try:
        rows = requests.get(f"{app_url}api/giveaways?status=new", timeout=10).json()
        mine = [r["title"] for r in rows if r["id"] in ids]
        assert mine == ["Rec E-Bike", "Rec Gutschein 10 €"]
        assert all(isinstance(r["recommend"], int) and isinstance(r["reasons"], list) for r in rows)
        odd = requests.get(f"{app_url}api/giveaways?status=new&sort=drop%20table", timeout=10)
        assert odd.status_code == 200 and [r["id"] for r in odd.json()] == [r["id"] for r in rows]
        newest = requests.get(f"{app_url}api/giveaways?status=new&sort=newest", timeout=10).json()
        assert [r["id"] for r in newest if r["id"] in ids] == [ids[1], ids[0]]
    finally:
        con.execute(f"DELETE FROM giveaways WHERE id IN ({ids[0]},{ids[1]})")
        con.commit()
