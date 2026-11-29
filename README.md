# Gewinnspiel-Assistent für Home Assistant

Ein Home-Assistant-Add-on, das seriöse Gewinnspiele für dich findet, Formulare vorausfüllt und dein Gewinnspiel-Postfach überwacht. Es arbeitet **halbautomatisch**: Captcha, Teilnahmebedingungen und das Absenden erledigst du selbst. So bleiben deine Teilnahmen gültig, denn die meisten Teilnahmebedingungen verbieten automatisierte Einträge.

## Was es kann

- **Gewinnspiele finden:** liest RSS-Feeds (z. B. Google Alerts) und bewertet jede Seite mit einem Seriositäts-Score von 0 bis 100. Es prüft Impressum, Teilnahmebedingungen und Datenschutz und erkennt Warnzeichen wie kostenpflichtige SMS, Abo-Fallen, Eintragungsdienste oder Datenweitergabe an Werbepartner. Unseriöses landet unter „Aussortiert“.
- **Laufzeit verfolgen:** erkennt den Teilnahmeschluss, prüft alle offenen und angemeldeten Gewinnspiele regelmäßig nach (läuft es noch, ist die Seite weg, steht dort „beendet“?) und zeigt den Status auf jedem Los.
- **Ausfüll-Lesezeichen:** trägt Name, Adresse, Mail und Geburtsdatum per Klick ins Formular ein, schickt aber nichts ab.
- **Teilnahmen merken:** Status „Neu“, „Angemeldet“, „Gewonnen“, „Abgelaufen“ und „Aussortiert“, mit Anmeldedatum und Ergebnis.
- **Postfach überwachen (IMAP, nur lesend):** erkennt Gewinn-Mails, Absagen („leider nicht gewonnen“), Bestätigungs-Mails (Double-Opt-in) und **Fake-Gewinnmails** (Gebühren, Paysafecard, Bankdaten, Zeitdruck, Kurzlinks). Mails werden über die Absender-Domain deinen Teilnahmen zugeordnet. Bei einem Treffer wird das Ergebnis am Los eingetragen.
- **Benachrichtigungen:** schickt eine Push-Nachricht an dein Handy (`notify_service`) und eine Home-Assistant-Benachrichtigung.
- **Sensoren:** `sensor.gewinnspiele_neu`, `sensor.gewinnspiele_teilgenommen`, `sensor.gewinnspiele_gewonnen` und `sensor.gewinnspiele_gewinn_mails` für dein Dashboard.

## Installation

1. In Home Assistant: **Einstellungen → Add-ons → Add-on-Store → ⋮ → Repositories**, dann die URL dieses GitHub-Repos hinzufügen.
   Alternativ kopierst du den Ordner `gewinnspiel_assistent` per Samba nach `/addons/` und lädst den Store neu.
2. Den **Gewinnspiel-Assistent** installieren.
3. Im Tab **Konfiguration** deine Daten, die IMAP-Zugangsdaten und die Feeds eintragen (siehe unten), dann starten.
4. Den Eintrag **Gewinnspiele** in der Seitenleiste öffnen und unter **Einrichtung** das Lesezeichen anlegen.

## Konfiguration

| Option | Bedeutung |
|---|---|
| `anrede` … `geburtsdatum` | Deine Daten fürs Ausfüllen. Das Geburtsdatum im Format `JJJJ-MM-TT`. Die Telefonnummer am besten leer lassen. |
| `email` | Am besten eine **eigene Adresse nur für Gewinnspiele**. |
| `imap_server`, `imap_port`, `imap_benutzer`, `imap_passwort` | Zugang zu diesem Postfach. GMX: `imap.gmx.net`, web.de: `imap.web.de`, Gmail: `imap.gmail.com` (mit App-Passwort). |
| `imap_ordner` | Zu prüfende Ordner. **Unbedingt den Spam-Ordner ergänzen** (GMX: `Spamverdacht`, Gmail: `[Gmail]/Spam`). |
| `feeds` | RSS-Feeds mit Gewinnspielen, siehe unten. |
| `sperrwoerter` | Gewinnspiele mit diesen Wörtern im Titel werden aussortiert. |
| `mindest_score` | Ab welchem Score ein Gewinnspiel unter „Neu“ erscheint (Standard: 60). |
| `notify_service` | z. B. `notify.mobile_app_dein_handy` für Push-Nachrichten. |

### Woher die Feeds kommen

Die einfachste Quelle ist **Google Alerts**:

1. Auf google.de/alerts einen Alert anlegen, z. B. `Gewinnspiel Teilnahmebedingungen` oder `"Gewinnspiel" "Teilnahmeschluss"`.
2. Unter Optionen „Senden an: **RSS-Feed**“ wählen.
3. Die Feed-URL kopieren und unter `feeds` eintragen.

Viele Gewinnspiel-Verzeichnisse bieten ebenfalls RSS-Feeds an. Links, die du selbst findest, kannst du unter „Neu“ einfügen und prüfen lassen.

## Sicherheit

- Die Oberfläche ist nur über Home Assistant (Ingress) erreichbar. Der Server nimmt nur Anfragen vom Ingress-Proxy an.
- Das Postfach wird nur gelesen. Mails werden nicht als gelesen markiert, verschoben oder gelöscht.
- Echte Gewinne kosten nie Geld. Bei Gebühren, Versandkosten oder Fragen nach Bankdaten handelt es sich um Betrug.

## Entwicklung und Tests

```bash
pip install -r gewinnspiel_assistent/app/requirements.txt pytest playwright
python -m playwright install chromium
python -m pytest tests
```

Die Tests starten eine lokale Testseite und das Add-on mit einer Testdatenbank. Sie prüfen die Seriositäts-Bewertung, die Laufzeit-Erkennung, die Mail-Auswertung, die Oberfläche mit Playwright (Mobil-Viewport) und das Ausfüll-Lesezeichen auf einem echten Formular. Screenshots landen in `tests/screenshots/`.

Lokal starten ohne Home Assistant:

```bash
cd gewinnspiel_assistent/app
ALLOW_ALL=1 DB_PATH=/tmp/gs.db OPTIONS_PATH=/pfad/zu/options.json python main.py
# → http://localhost:8099
```
