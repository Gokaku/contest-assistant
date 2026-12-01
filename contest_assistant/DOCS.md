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
   - **Giveaway sources:** built-in retailer and directory sources are on by default and can be switched off individually. You can also add your own feeds or listing pages.
   - Find [RSS feeds and search templates](https://github.com/Gokaku/contest-assistant#rss-feeds-und-suchvorlagen) for bikes, household equipment, outdoor gear, tools and electronics.
   - **Inbox:** tap **Test connection**.
   - **Fill in bookmark:** add it to your browser.

## Entering a giveaway

**With the auto-fill script (recommended).** Set it up once under **Setup → Auto-fill script**: install Firefox and the Tampermonkey add-on, enter your Home Assistant address, tap **Install script**. Then:

1. Under **New**, tap **Open giveaway** (in that browser).
2. Name and email are already filled. If the form asks for your address, tap **Fill address** in the bar at the bottom (and, if it's required, **Fill phone & birth date**); the browser asks once more with the site's name. Solve the captcha, tick the terms yourself, submit.
3. Done: the ticket moves to **Entered** by itself. Away from home, the report is sent once you're back in your home network.

**Without the script:** use the **Fill in** bookmark in a browser, or **My details** in the Home Assistant app, then submit. When you come back, the add-on asks "Did you enter?". Thank-you and confirmation mails also mark the giveaway as entered.

### What the script will never do

- fill anything on pages you didn't open from the add-on (or opened more than 2 hours ago), on other websites, over plain HTTP or on giveaways that failed the legit check
- fill your address, phone or birth date without you tapping the button for it
- fill anything automatically when Tampermonkey runs it in page mode (a page could tamper with it there)
- fill hidden, off-screen, tiny or transparent fields (a common trick to collect data)
- put your phone number into optional fields
- tick checkboxes, solve captchas or submit for you
- send anything but the ticket number, the page address without parameters and the time to your add-on – signed, without the key, and only after your add-on has proven it's really yours

Daily giveaways and advent calendars show up under **Enter again today** each day until they end. Open one and enter. When you come back to the add-on, it asks “Done for today?” and offers the next one that's due, so you can go through today's round without scrolling.

Advent calendars (a new door with a new draw every day) are recognised on their own. In November and December the add-on also searches Adventskalender-Gewinnspiele.de and Gewinnspielbob's advent feed. Giveaways where an advent calendar is just the prize count as normal one-off giveaways. Calendars without a stated closing date are assumed to end on 24 December. When the page shows no rules and no form the add-on could check, the calendar is still listed, but the auto-fill script doesn't fill it on its own: read the rules on the page first.

## What happens automatically

- New giveaways are rated with a legit score from 0 to 100. Dodgy ones go to **Filtered out**.
- The **New** list is sorted by recommendation: big and valuable prizes, your interests, many winners, daily chances, a high legit score and little effort come first. The top three are marked “★ Top pick” and each ticket says why. Buttons above the list switch to *Ending soon*, *Highest value* or *Newest*.
- Giveaways only open to residents of another country (“Wohnsitz in der Schweiz”) go to **Filtered out**. The add-on uses `country` from your details, or Germany if it's empty and your postal code has five digits. If you live outside Germany, Austria, Switzerland, Liechtenstein and Luxembourg, giveaways limited to those countries are filtered out too.
- Paid placements on directories (“[Werbung]”, lead-generation networks, shop offers) are skipped. Affiliate links that name their target go straight to the organizer.
- End dates are re-checked regularly. Ended giveaways move to **Expired**.
- Your inbox is checked for wins, rejections, confirmation mails and fake win mails. Results show up on the ticket.
- Push notifications (set `notify_service`): new giveaways, giveaways ending tomorrow you haven't entered, daily giveaways to enter, wins, scam warnings and confirmation mails.

## After a giveaway

- **Newsletters** (Inbox) offers one-tap unsubscribe when the sender signed the unsubscribe instructions. For browser-based requests, choose **Mark as unsubscribed** once you have finished.
- **Data deletion**: on ended giveaways, "Request data deletion" prepares a GDPR request to the organizer. Send it from your contest address and tap "Mark as requested".
- **Wins**: add the prize, its value and tick "Received" when it arrives.

## Sensors

`sensor.contest_assistant_new`, `_entered`, `_won`, `_win_mails`, `_daily_due` and `_ending_soon`.

## Privacy and safety

- The add-on never fetches addresses in your home network, and only follows http/https links.
- The mail server's certificate is checked before your password is sent.
- The page loads nothing from other servers (the font is bundled), and giveaway sites don't see your Home Assistant address.
- A win mail only counts as a win if it carries a valid DKIM signature from the giveaway's own domain. The add-on checks the signature itself. Everything else is shown with a warning, and the verdict is in the notification title.
- Only Home Assistant admins can open the add-on. Like every Home Assistant panel it shares its origin with Home Assistant, so only install add-ons and custom cards you trust.

- The page is only reachable through Home Assistant.
- Your inbox is read-only: nothing is marked as read, moved or deleted.
- Real prizes never cost money. Never pay fees or share bank details.
