# Contest Assistant for Home Assistant

A Home Assistant add-on that finds legit giveaways, pre-fills their entry forms and watches your contest inbox for wins. It's **semi-automatic** on purpose: you solve the captcha, accept the terms and hit submit yourself. That keeps your entries valid, since most official rules ban automated entries.

The detection is tuned for German giveaways and mails and also understands English ones.

## What it does

- **Finds giveaways:** checks retailer sources such as ALTERNATE, MediaMarkt, Caseking, Lidl and Kaufland alongside directories and your own feeds. After your selected interests, the New list prioritizes tangible prizes such as appliances, bikes, tools, outdoor gear and electronics. It displays values stated by organizers.
- **Tracks end dates:** reads the closing date, re-checks new and entered giveaways regularly (still running? page gone? says “ended”?) and shows the state on each ticket.
- **Checks the organizer’s entry page and linked rules:** follows organizer links, including links inside mydealz RSS descriptions. It filters out purchase requirements, suspicious domains such as `.gratis`, and required postal addresses or phone numbers. The exception for contact details applies to the official HTTPS sites of ALTERNATE, Caseking, MediaMarkt, Saturn and notebooksbilliger.de.
- **Finds linked Instagram giveaways:** accepts specific posts with public rules from a known organizer account or corroboration on an official retailer page. You enter these manually on Instagram.
- **Auto-fill script (Tampermonkey):** fills the form as soon as you open a giveaway from the add-on and marks it as entered when you submit. You only solve the captcha, tick the boxes and tap submit. It only fills legit giveaways on their own website over HTTPS and never touches hidden fields. Address, phone and birth date only after you tap.
- **Entries from mails:** thank-you and confirmation mails mark the giveaway as entered automatically.
- **Fill in bookmark:** types your name, address, email and birth date into the form with one tap. It never submits anything. In the Home Assistant app, where bookmarks don't work, **My details** lets you copy each field with one tap.
- **Daily giveaways and advent calendars:** recognised automatically and listed under *Enter again today* until they end. A calendar as the prize counts as a one-off giveaway. After each entry the add-on offers the next one that's due (*today's round*). In November and December it also searches dedicated advent calendar sources.
- **Sorted by recommendation:** good, big prizes with real chances first, with “★ Top pick” and the reasons on each ticket. Also sortable by end date, value or newest.
- **Country check:** giveaways only open to residents of another country are filtered out, based on `country` in your details.
- **Tracks your entries:** *New*, *Entered*, *Won*, *Expired* and *Filtered out*, with the date you entered and the result.
- **Watches your inbox (IMAP, read-only):** recognises win mails, rejections, confirmation mails (double opt-in) and **fake win mails** (fees, gift cards, bank details, time pressure, short links). Mails are matched to your entries by sender domain, and the result is set on the ticket.
- **Interests:** choose general categories or specific prize types. Repeated ignore reasons lower similar results in the New list. Setup shows recent results per source and lets you clear learned ranking.
- **Newsletters and data deletion:** unsubscribe in one tap when senders sign their unsubscribe instructions. Browser-based unsubscribe requests can be confirmed in the app after completion. You can also send GDPR deletion requests to organizers once a giveaway is over.
- **Wins and stats:** prize, value and delivery per win; entries per month, win rate and total value.
- **Watches your spam folder:** found automatically, with a connection test in the Setup tab.
- **Notifications:** push to your phone (`notify_service`) and a Home Assistant notification for new giveaways, giveaways ending tomorrow you haven't entered, daily giveaways, wins, scam warnings and confirmation mails.
- **Sensors:** `sensor.contest_assistant_new`, `_entered`, `_won`, `_win_mails`, `_daily_due` and `_ending_soon` for your dashboard.

## Install

1. In Home Assistant go to **Settings → Add-ons → Add-on Store → ⋮ → Repositories** and add `https://github.com/Gokaku/contest-assistant`.
   Or copy the `contest_assistant` folder to `/addons/` via Samba and reload the store.
2. Install **Contest Assistant**.
3. In the **Configuration** tab, fill in your details and IMAP login (see below), then start it.
4. Open **Contests** in the sidebar. Under **Setup**, add feeds, test the inbox connection and set up the bookmark.

## Configuration

| Option | What it's for |
|---|---|
| `salutation` … `birth_date` | Your details for filling in forms. Use the salutation the forms expect (e.g. `Herr`/`Frau`). Birth date as `17.09.2000` or `2000-09-17`. Best leave `phone` empty. |
| `email` | Ideally a **separate address just for giveaways**. |
| `imap_server`, `imap_port`, `imap_user`, `imap_password` | Login for that inbox. GMX: `imap.gmx.net`, web.de: `imap.web.de`, Gmail: `imap.gmail.com` (with an app password). |
| `imap_folders` | Folders to check. `INBOX` is enough. |
| `include_spam` | Find and check the spam folder automatically (default on). |
| `feeds` | RSS feeds with giveaways, see below. Can also be added in the Setup tab. |
| `blocked_words` | Giveaways with these words in the title are filtered out. Can also be set in the Setup tab. |
| `min_score` | Minimum legit score for a giveaway to show under *New* (default 60). |
| `notify_service` | e.g. `notify.mobile_app_your_phone` for push notifications. |
| `notify_new_giveaways` | Push when new giveaways are found (default on). |
| `reminder_hour` | Hour of the daily reminder for daily giveaways (default 9). |

### Where feeds come from

The easiest source is **Google Alerts**:

1. On google.com/alerts create an alert, e.g. `Gewinnspiel Teilnahmebedingungen` or `"Gewinnspiel" "Teilnahmeschluss"`.
2. Under options choose “Deliver to: **RSS feed**”.
3. Paste the feed URL under **Setup → Giveaway sources**. The add-on checks it before saving.

Many giveaway directories also offer RSS feeds. Links you find yourself can be pasted under *New* to get checked.

## RSS-Feeds und Suchvorlagen

Füge die Feed-URL unter **Setup → Giveaway sources → Feed link** ein. Supergewinne, mydealz und Caseking sind bereits als Quellen eingebaut. Die zusätzlichen RSS-Feeds unten lieferten beim Abruf am 30. November 2026 Einträge. Sie geben Hinweise auf Aktionen, die der Assistent anschließend auf der Veranstalterseite prüft.

| Thema | RSS-Feed |
|---|---|
| Fahrräder und E-Bikes | [Gewinnspielbob · E-Bike](https://gewinnspielbob.de/?s=E-Bike&feed=rss2) |
| Saugroboter | [Gewinnspielbob · Saugroboter](https://gewinnspielbob.de/?s=Saugroboter&feed=rss2) |
| Werkzeug | [Gewinnspielbob · Werkzeug](https://gewinnspielbob.de/?s=Werkzeug&feed=rss2) |
| Camping und Outdoor | [Gewinnspielbob · Camping](https://gewinnspielbob.de/?s=Camping&feed=rss2) |
| Technik, Grills und Geräte | [Gewinnspielbob · Technik](https://gewinnspielbob.de/category/technik-gewinnspiele/feed/) |
| Breite Auswahl | [Gewinnspielbob · alle Aktionen](https://gewinnspielbob.de/feed/) |
| Reisen und Erlebnisse | [Gewinnspielbob · Reisen](https://gewinnspielbob.de/category/reise-gewinnspiele/feed/) |
| Eingebauter Gewinnspiel-Feed | [Supergewinne](https://www.supergewinne.de/rss/neue-gewinnspiele.php) |
| Eingebauter Community-Feed | [mydealz Gewinnspiele](https://www.mydealz.de/rss/gruppe/gewinnspiele) |
| Eingebauter Händlerblog | [Caseking Blog](https://www.caseking.de/blog/feed/) |
| Eingebaut, nur Nov./Dez. | [Adventskalender-Gewinnspiele.de](https://www.adventskalender-gewinnspiele.de/) (Verzeichnisseite) |
| Eingebaut, nur Nov./Dez. | [Gewinnspielbob · Adventskalender](https://gewinnspielbob.de/?s=Adventskalender&feed=rss2) |

Für Startquellen mit Sachpreisen bieten sich E-Bike, Saugroboter, Werkzeug und Camping an. In **Setup** siehst du nach den Suchläufen, wie viele passende, einzigartige Treffer jede Quelle in den letzten 30 Tagen geliefert hat. Der breite Feed kann viele derselben Aktionen enthalten.

### Eigene Feeds mit Google Alerts erstellen

Öffne [Google Alerts](https://www.google.com/alerts), füge je Alert eine Suchvorlage ein und setze unter **Optionen** die Sprache auf **Deutsch**, die Region auf **Deutschland** und **Senden an** auf **RSS-Feed**. Kopiere anschließend die URL des RSS-Symbols neben dem Alert nach **Setup → Giveaway sources**. [Google-Hilfe](https://support.google.com/websearch/answer/4815696?hl=de)

| Thema | Suchvorlage |
|---|---|
| Fahrräder und E-Bikes | `(Gewinnspiel OR Verlosung) (E-Bike OR Gravelbike OR Lastenrad) -Gutschein -Rabatt` |
| Fahrrad-Händler und Hersteller | `(Gewinnspiel OR Verlosung) (site:bike24.de OR site:rosebikes.de OR site:cube.eu OR site:radfahren.de)` |
| Haushaltsgeräte | `(Gewinnspiel OR Verlosung) (Saugroboter OR Kaffeevollautomat OR Küchenmaschine OR Airfryer) -Gutschein` |
| Haushaltsgeräte direkt | `(Gewinnspiel OR Verlosung) (site:bosch-home.com OR site:miele.de OR site:mediamarkt.de OR site:saturn.de)` |
| Akkuwerkzeug und Garten | `(Gewinnspiel OR Verlosung) (Akkuschrauber OR Werkzeugkoffer OR Mähroboter OR Hochdruckreiniger) -Gutschein` |
| Werkzeug direkt | `(Gewinnspiel OR Verlosung) (site:bosch-professional.com OR site:einhell.de OR site:obi.de OR site:toom.de)` |
| Camping und Outdoor | `(Gewinnspiel OR Verlosung) (Zelt OR Dachzelt OR SUP-Board OR Wanderrucksack OR Powerstation) -Gutschein` |
| Outdoor direkt | `(Gewinnspiel OR Verlosung) (site:bergfreunde.de OR site:decathlon.de OR site:outdoor-magazin.com OR site:camping.info)` |
| Grafikkarten und PCs | `(Gewinnspiel OR Verlosung) (Grafikkarte OR GeForce OR Gaming-PC OR SSD) -Gutschein` |
| Computer direkt | `(Gewinnspiel OR Verlosung OR Giveaway) (site:alternate.de OR site:caseking.de OR site:hardwareluxx.de OR site:notebooksbilliger.de)` |
| Foto und Drohnen | `(Gewinnspiel OR Verlosung) (Systemkamera OR Objektiv OR GoPro OR Drohne) -Gutschein` |
| Grill und Küche | `(Gewinnspiel OR Verlosung) (Gasgrill OR Pelletgrill OR Thermomix OR Cookit) -Gutschein` |
| Modellbau und Sets | `(Gewinnspiel OR Verlosung) (LEGO OR Modellbau OR Klemmbausteine) -Gutschein` |
| Instagram | `site:instagram.com ("Gewinnspiel" OR "Verlosung") (E-Bike OR Saugroboter OR Grafikkarte OR Werkzeug)` |

Alerts liefern neue Ergebnisse nach der Indexierung. Instagram-Posts erscheinen in der App, wenn Kampagne und Teilnahme bestätigt werden können.

## Safety

- The UI is only reachable through Home Assistant (ingress). The server only accepts requests from the ingress proxy.
- The inbox is only read. Mails are never marked as read, moved or deleted.
- Win mails are checked with a real DKIM signature check; the add-on runs as an unprivileged user and every dependency is hash-pinned.
- Real prizes never cost money. Anyone asking for fees, shipping costs or bank details is running a scam.

## Development and tests

```bash
pip install --require-hashes -r contest_assistant/app/requirements.txt
pip install pytest==9.1.1 pyyaml==6.0.3 playwright==1.63.0
python -m playwright install chromium
python -m pytest tests
```

The tests start a local test site and the add-on with a test database. They cover the legit score, end-date detection, mail classification, the UI with Playwright (mobile viewport) and the fill-in bookmark on a real form. Screenshots go to `tests/screenshots/`.

Run it locally without Home Assistant:

```bash
cd contest_assistant/app
ALLOW_ALL=1 DB_PATH=/tmp/contests.db OPTIONS_PATH=/path/to/options.json python main.py
# → http://localhost:8099
```
