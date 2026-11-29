# Contest Assistant

Finds legit giveaways, helps you enter them in seconds and tells you when you've won. You always submit entries yourself, so they stay valid.

## Getting started

1. **Your details:** fill in name, address and email in the **Configuration** tab. Ideally use a separate email address just for giveaways. Use the salutation the forms expect, e.g. `Herr` or `Frau`.
2. **Inbox:** add `imap_server`, `imap_user` and `imap_password`.
   - Gmail: `imap.gmail.com` with an app password from myaccount.google.com/apppasswords (needs 2-Step Verification). Google Workspace accounts don't work.
   - GMX: `imap.gmx.net`, web.de: `imap.web.de`. Turn on IMAP access in their web settings first.
   - The spam folder is found and checked automatically.
3. **Start** the add-on and open **Contests** in the sidebar.
4. Under **Setup**:
   - **Giveaway sources:** add RSS feeds. The easiest is a Google Alert (e.g. `"Gewinnspiel" "Teilnahmeschluss"`) delivered as an RSS feed.
   - **Inbox:** tap **Test connection**.
   - **Fill in bookmark:** add it to your browser.

## Entering a giveaway

1. Under **New**, tap **Open giveaway**.
2. Fill in the form:
   - In a browser: tap your **Fill in** bookmark.
   - In the Home Assistant app: open **My details** and tap a field to copy it.
3. Solve the captcha, tick the terms yourself, submit.
4. Tap **Entered**.

Daily giveaways (and Advent calendars) show up under **Enter again today** each day until they end.

## What happens automatically

- New giveaways are rated with a legit score from 0 to 100. Dodgy ones go to **Filtered out**.
- End dates are re-checked regularly. Ended giveaways move to **Expired**.
- Your inbox is checked for wins, rejections, confirmation mails and fake win mails. Results show up on the ticket.
- Push notifications (set `notify_service`): new giveaways, giveaways ending tomorrow you haven't entered, daily giveaways to enter, wins, scam warnings and confirmation mails.

## Sensors

`sensor.contest_assistant_new`, `_entered`, `_won`, `_win_mails`, `_daily_due` and `_ending_soon`.

## Privacy and safety

- The page is only reachable through Home Assistant.
- Your inbox is read-only: nothing is marked as read, moved or deleted.
- Real prizes never cost money. Never pay fees or share bank details.
