# Changelog

## 1.7.1

- **Install script works more reliably:** the script's address now ends in `.user.js`, so Tampermonkey recognises it and offers to install it. Old links keep working.
- **Hint in the Home Assistant app:** tapping *Install script* there now explains that the app can't run Tampermonkey and that you should open Home Assistant in Firefox. In a browser, a hint below the button says what to do if nothing happens (*Copy script* and paste it into Tampermonkey).

## 1.7.0

- **Sorted by recommendation:** the New list puts good, big prizes with real chances first. The score weighs the prize type and stated value, your interests, the number of winners, daily chances, the legit score, how much effort entering takes, established retailers and giveaways ending within three days. The top three show “★ Top pick”, every ticket shows why. Switch to *Ending soon*, *Highest value* or *Newest* at the top of the list; your choice is remembered. Push notifications for new finds list the best ones first.

- **Advent calendars:** recognised as daily giveaways with a new door every day. Publisher calendars that load their doors in the browser (t-online, HÖRZU, netzwelt, essen & trinken and others) now reach the New list when the organizer has an imprint and privacy policy, uses HTTPS and shows no red flags. Calendars without a closing date are assumed to end on 24 December.
- **“Adventskalender gewinnen” is no longer a daily giveaway:** a calendar as the prize is a one-off entry, so it no longer creates daily reminders. Tickets on the New list are checked again with the new rules.
- **Seasonal sources:** Adventskalender-Gewinnspiele.de and Gewinnspielbob's advent feed, searched in November and December only. The ALTERNATE advent page is seasonal now too.
- **Today's round:** after you open a daily giveaway or an advent door and come back, the add-on asks “Done for today?” and offers the next one that's due. “Done for today” counts once per day.
- **Country check:** giveaways only open to residents of another country go to Filtered out.
- **Bug review fixes:** advent calendars as a prize (“24 Tage voller Spaß”, “hinter jedem Türchen eine Überraschung”) are no longer daily giveaways. The assumed 24 December end date no longer raises the legit score and never replaces a stated date. Country check only reads sentences about who may enter (not privacy texts), handles “… Mitarbeiter sind ausgeschlossen” in the same sentence, no longer treats other countries with five-digit postal codes as Germany, and re-sorts tickets when you change your country. A daily mark you set yourself survives re-checks.
- **Legitimacy check of the found calendars:** “Mitmachen kann jeder … mit Wohnsitz in Deutschland” counts as an eligibility rule, a newsletter subscription that comes with entering (“Abonnement des E-Mail-Newsletters”) and sign-ups like “Registrier dich per E-Mail” show as entry effort, and organizer sites in another country (e.g. a .ch calendar) are marked “check whether you may enter” and ranked lower.
- **Second review:** advent detection reads sentence by sentence – common calendar wording (“Täglich ein neues Türchen öffnen und gewinnen”, “24 Türchen, 24 Gewinne”) counts, a calendar as the prize doesn’t. Last year’s calendar pages (“Adventskalender 2025”) aren’t shown as running. Calendars confirmed without readable rules or a form are listed, but the auto-fill script doesn’t fill them on its own. “Mark as daily” and “Not a daily giveaway” are kept for good. Entered tickets wrongly marked daily by 1.6.x are corrected on their next check. The assumed 24 December never ends a giveaway whose stored closing date is later. Country check understands “bzw.”, “z. B.” and codes like AT/CH, and also applies to countries other than DE/AT/CH/LI/LU. Fewer real offers are mistaken for ads.
- **Security review (whole add-on):** multicast and reserved addresses are blocked like home-network addresses; the start script changes ownership of links in `/data` itself, never their targets.
- **Directory pages are never entry pages:** the new advent directory is treated like the other directories, so auto-fill never fills a form on its own pages.
- **Cleaner directory results:** paid placements and lead-generation networks are skipped, affiliate links go straight to the organizer, and directory pages whose heading sits in a small intro box are read completely.

## 1.6.8

- Prioritize tangible prizes such as appliances, bikes, tools and outdoor gear alongside hardware. Set preferences for specific prize types and see the organizer's stated value when it can be identified.
- Show evidence for entry requirements and link to the form or rules. Separate explicit statements from what was observed in the visible form.
- Combine tracked URLs and corroborated Instagram and organizer links into one giveaway. Show source results over the last 30 days.
- Learn from repeated ignore reasons and clear this feedback in Setup. Add retailer sources and a guide to RSS feeds and targeted Google Alerts.
- Recognize purchase requirements phrased as a denial of entry without purchase. Recover verified entry forms when an earlier Instagram link was filtered.
- Read common German and English euro formats, retain source results after expiration, and complete campaign-link migration atomically.
- Resolve mail and Autofill reports by campaign when a retailer has several giveaways. Check that one-click unsubscribe instructions are signed, and let users confirm browser-based unsubscriptions.
- Make the bundled app readable by its unprivileged user, including builds from checkouts with restrictive file permissions.

## 1.6.7

- Search official ALTERNATE, MediaMarkt and Caseking sources and Hardwareluxx giveaways. Prioritize hardware prizes and resolve organizer links from mydealz RSS descriptions, including older filtered tips that are still in the feed.
- Check entry forms and linked rules for mandatory purchases, postal addresses and phone numbers. The address and phone exception is limited to known retailer sites. Filter `.gratis` domains and recheck tickets on the New list.
- Recheck separate entry forms alongside their campaign pages. Linked rules must be readable for an automatically discovered giveaway to appear on the New list.
- Open verifiable Instagram giveaways directly at the post for manual entry.

## 1.6.6

- Giveaways stuck on a directory site (mitspiel.com, and the directories the add-on searches itself) go to **Filtered out**: you can't enter there. Entries already on your list are re-sorted when the add-on starts.

## 1.6.5

- "Did you enter?", short messages and the data-deletion sheet now appear at the top. In Firefox the add-on's frame can be taller than the screen, which hid their buttons at the bottom.

## 1.6.4

- `notify_service` must look like `notify.mobile_app_yourphone`; anything else is ignored with a log message.
- The log line for an unreadable mail no longer contains your mail address.

## 1.6.3 – fourth review

**Install the auto-fill script again from Setup.**

- In page mode the script no longer touches its keys at all (no marker check, no reports). A page can replace browser functions there, so it could otherwise have read the report key. The "Fill in this form" menu still works there; tap "Entered" in the add-on afterwards.
- A report without a page address is ignored.
- At most 100 feeds, blocked words up to 100 characters.

## 1.6.2 – third review

No need to reinstall the script this time.

- A flood of fake "you won" mails can't tie up the inbox check any more: each check stops after 4 minutes and continues next time; signature keys from DNS are cached.
- One broken mail no longer stops every future inbox check, and one odd page no longer stops the giveaway search – they're skipped and logged.

## 1.6.1 – follow-up review

**Install the auto-fill script again from Setup** (also if you just did it for 1.6.0).

- A validly signed mail only proves the sender's own domain. Anyone can have a signed Gmail address, so only mails from the giveaway's own domain can now mark a win, set "not won" or touch tickets you ignored. Free-mail addresses are never listed as newsletter senders (they aren't one sender).
- Before filling your address or phone, the browser asks with the real site name. A page can draw over the add-on's bar, but not over the browser's own dialog.
- The time limit now also covers servers that send their headers slowly, and the one-click unsubscribe has the same size and time limits as every other request.

## 1.6.0 – big security review

**Install the auto-fill script again from Setup after updating.** In Tampermonkey the script must run isolated from the page (Firefox does this by default); in page mode it no longer fills anything automatically.

- **Auto-fill in two steps:** name and email are filled automatically. Address, phone and birth date only after you tap "Fill address" in the bar – a dodgy page gets at most your name and your contest address. Only real taps count; a page clicking the button itself does nothing.
- **Isolation check:** the script asks Tampermonkey for an isolated context and checks it. In page mode a website could tamper with the script, so then it doesn't fill on its own.
- **Markers expire** after 2 hours and are signed together with their expiry.
- **Reports no longer carry the key.** The add-on first proves it knows the key, then the script sends a signed report that can only be used once. A device that has your home IP in another network gets nothing.
- **Real DKIM check:** the add-on verifies each mail's signature itself, with the sender's public key from DNS. The signature must come from the sender's own domain. Headers like Authentication-Results are no longer trusted at all. Signatures that cover only part of the text and mails with two From lines don't count.
- Unverified mails can no longer change tickets you ignored, or set "not won". A verified mail replaces all unsubscribe links of its sender.
- Notifications put the verdict ("sender verified" / "NOT verified") in the title; subjects and addresses are forced to one line, so a subject can't fake extra lines.
- Slow patterns fixed (a crafted mail could block the inbox check for seconds per mail), page text capped, a total time limit per page fetch (also against servers that drip one byte at a time), search and inbox check run in their own threads.
- Only the web ports 80 and 443 are fetched; LAN addresses hidden in NAT64 addresses are blocked.
- Registrable domains use the Public Suffix List (shop.co.uk, github.io …).
- The add-on runs as an unprivileged user. Base image Alpine 3.24. GitHub Actions pinned by commit, read-only permissions; test tools pinned too.
- Diagnostics also mask umlaut spellings of your name (Müller/Mueller), your phone number in any format and error messages.

## 1.5.0

- **Built-in sources, on by default:** Supergewinne.de (feed, about 15 new giveaways a day), Gewinnspielverzeichnis.de (directory page) and the mydealz giveaway group. Each can be switched off in Setup, all at once with `builtin_sources`.
- **Directory pages without a feed** can be added as a source; the add-on reads the giveaway links from the page.
- **Directory redirects** (like /win/123 or /go/…) are followed to the real giveaway, so score, end date and mail matching use the organizer's site.
- **Quiz answers** printed by directories ("Lösung: …") are shown on the ticket as a hint.
- New warning: "Only the first entry is free" (lottery-style subscriptions).
- Google News search feeds are deliberately not used: their links are opaque Google redirects the add-on can't check.
- Security: a win is only confirmed by an Authentication-Results header written by your own mail provider (GMX, Gmail …), not by one the sender added. All libraries are pinned by SHA-256 hash and installed with `--require-hashes`.

## 1.4.0

- **Your interests:** pick the prize categories you want and don't want (Setup). Wanted prizes come first, unwanted ones go to Filtered out. Tickets show the category and how many winners there are; more winners rank higher.
- **Newsletters:** every sender with an unsubscribe link is listed under Inbox → Newsletters, linked to its giveaway. Verified senders are unsubscribed with one tap (RFC 8058 one-click); for unverified senders you decide in the browser, because unsubscribing confirms your address to spammers. Senders that keep mailing after you unsubscribed are flagged.
- **Data deletion:** for giveaways that are over, "Request data deletion" finds the organizer's privacy address on their website and prepares a GDPR request (Art. 17/21) you send from your mail app.
- **Wins:** note the prize, its value and when it arrived. The Won tab shows totals.
- **Stats:** entries per month, wins, win rate, prize value, deletion requests and unsubscribes.
- **Diagnostics export** (Setup): what the detection found, without your details, mail texts or keys.
- Security: only verified mails can change a verified sender's unsubscribe link; organizer addresses on their own domain always win; privacy lookups stay on the giveaway's site and use the same network protection as everything else.

## 1.3.2 – second security review

**Install the auto-fill script again from Setup after updating** (new signing key).

- Separate signing key for the auto-fill marker. It never leaves the script, so someone listening on your Wi-Fi who catches an entry report still can't create markers.
- A "you won" mail only marks a ticket as won if your mail provider confirmed the sender (DKIM, SPF or DMARC) and it comes from the giveaway's own domain. Unconfirmed mails are still shown, with a clear warning.
- Strict Content Security Policy: the page only runs its own script file, so injected code can't run.
- Changes need a header only the add-on's own page sends (protection against cross-site requests).
- Giveaway sites no longer see your Home Assistant address (no referrer).
- The userscript download can't be loaded as a script by other websites.
- Connections to giveaway sites are pinned to the checked address (protection against DNS rebinding) and ignore proxy/.netrc settings.
- Fields covered by another element or clipped with CSS are treated as hidden. The birth date, like the phone number, only goes into required fields.
- IMAP folder names with quotes or line breaks are skipped; push notifications can't carry HTML.
- Panel is admin-only. Test switches are ignored inside Home Assistant.
- Updated and pinned all libraries (Flask 3.1.3, Requests 2.34.2 and their dependencies); the previous versions had known vulnerabilities.

## 1.3.1 – security review

- The auto-fill marker is now signed with your secret key. Before, any website could link to itself with a made-up marker and get your details filled in. Install the script again from Setup after updating.
- Giveaway pages and feeds can no longer make the add-on fetch addresses in your own network (router, Home Assistant, other devices); every redirect is checked too. Pages are capped at 3 MB.
- Links that aren't http/https (javascript:, data:, file:) are dropped and never shown as clickable links.
- The mail server's certificate is now verified, so nobody in between can pose as GMX/Gmail and read your password. Mails are read up to 2 MB.
- Mail subjects and page titles in Home Assistant notifications are escaped, so they can't load tracking images or show fake links.
- The Manrope font is bundled, so opening the page no longer contacts Google.
- Request size limits on both ports.

## 1.3.0

- Auto-fill script for Tampermonkey (Firefox on Android, any desktop browser): the form is filled as soon as you open a giveaway from the add-on, and the ticket is marked as entered when you submit. Daily giveaways are ticked off for the day.
- Thank-you and confirmation mails ("Danke für Ihre Teilnahme", double opt-in) mark the giveaway as entered automatically.
- "Did you enter?" prompt when you come back to the add-on after opening a giveaway.
- Safety: automatic filling only in tabs opened from the add-on, only on that giveaway's exact host, only over HTTPS and only for giveaways that passed the legit check. Hidden, off-screen, tiny or transparent fields are never filled (also by the bookmark). The phone number only goes into required fields. Reports contain only ticket number, page address without parameters and time, and need a secret key.
- New port 8098 for entry reports in your home network.

## 1.2.0

- New look in the Onyx design language: matt black, Manrope, capsule controls, blue for actions and times, green for wins, yellow for warnings, glass summary with your numbers at the top.
- One highlighted value per ticket; states always shown as text too.
- Rubber stamp keeps its look (tilted, double border when won), now in Onyx blue and green.
- Fill in bookmark message and field highlight in Onyx colours.

## 1.1.1

- Birth date also accepts the German format, e.g. `17.09.2000`.

## 1.1.0

- Manage giveaway feeds and blocked words right in the add-on (Setup tab), with a check that the feed works.
- Follows "Zum Gewinnspiel" links on news and directory pages to rate the real giveaway, not the article.
- Recognises end dates like "31. Dezember 2026" and "January 5th, 2027", and dates without a year.
- Daily giveaways and Advent calendars: "Enter again today" list, "Done for today" button and a daily reminder.
- "My details" panel to copy your details with one tap, for the Home Assistant app where bookmarks don't work.
- Finds and checks the spam folder automatically; "Test connection" button with clear error messages.
- Matches mails to entries by brand name too, not only by sender domain.
- Reminders for giveaways ending tomorrow you haven't entered; notification when new giveaways are found.
- Ignored giveaways can be restored from "Filtered out".
- Option descriptions in English and German, icon and logo.
- Production web server (waitress) and automatic cleanup of old data.

## 1.0.0

- First release: legit score, end-date tracking, fill-in bookmark, entry tracking, inbox check with scam detection, notifications and sensors.
