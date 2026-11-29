# Changelog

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
