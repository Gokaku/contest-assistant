"""Push reminders: new finds, giveaways ending soon, daily giveaways to enter again."""
from datetime import datetime

import notify
import prizes
import store


def _titles(rows, n=3):
    names = [notify.one_line(r["title"], 60) for r in rows[:n]]
    more = len(rows) - n
    return "\n".join(f"• {t}" for t in names) + (f"\n… and {more} more" if more > 0 else "")


def new_found(cfg, count):
    if not count or not cfg.get("notify_new_giveaways", True):
        return
    rows = store.q("SELECT * FROM giveaways WHERE status='new' AND duplicate_of IS NULL ORDER BY found_at DESC LIMIT ?", (count,))
    # the best ones first: the notification only shows three titles
    likes = store.get_setting("interests", []) or []
    dislikes = store.get_setting("dislikes", []) or []
    learned = store.learned_preferences()
    rows.sort(key=lambda g: -prizes.recommendation(g, likes, dislikes, learned)[0])
    notify.send(f"🎁 {count} new giveaway{'s' if count != 1 else ''}", _titles(rows), tag="new")


def ending_soon():
    """Once per giveaway: it ends today or tomorrow and you haven't entered yet."""
    rows = store.q("SELECT id, title, ends FROM giveaways WHERE status='new' AND duplicate_of IS NULL AND reminded=0 AND ends IS NOT NULL "
                   "AND ends BETWEEN date('now','localtime') AND date('now','localtime','+1 day') ORDER BY ends")
    if not rows:
        return
    notify.send(f"⏰ {len(rows)} giveaway{'s' if len(rows) != 1 else ''} ending soon",
                "You haven't entered yet:\n" + _titles(rows), tag="ending")
    for r in rows:
        store.x("UPDATE giveaways SET reminded=1 WHERE id=?", (r["id"],))


def daily_digest(cfg, now=None):
    """Once a day after reminder_hour: daily giveaways you can enter again today."""
    now = now or datetime.now()
    if now.hour < int(cfg.get("reminder_hour", 9)):
        return
    today = now.date().isoformat()
    if store.get_setting("daily_digest_sent") == today:
        return
    rows = store.daily_due()
    store.set_setting("daily_digest_sent", today)
    if rows:
        notify.send(f"🔁 {len(rows)} daily giveaway{'s' if len(rows) != 1 else ''} to enter today",
                    _titles(rows), tag="daily")


def tick(cfg):
    ending_soon()
    daily_digest(cfg)
