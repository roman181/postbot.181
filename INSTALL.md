# Installation in Termux (Android)

## Voraussetzungen

- Android-Handy mit mindestens 1 GB freiem Speicher
- Termux aus **F-Droid** oder GitHub (nicht Play Store)
- Optional: Termux:Boot und Termux:API (ebenfalls F-Droid)
- Ein Telegram-Bot von @BotFather (`/newbot`), Token bereithalten – nur in der App eintragen, niemals weitergeben

## Schritt für Schritt

1. Termux öffnen und Speicherzugriff erlauben (optional):
   ```bash
   termux-setup-storage
   ```
2. Projekt holen. Entweder per Git:
   ```bash
   pkg install -y git
   git clone https://github.com/roman181/postbot.181.git
   cd postbot.181
   ```
   oder die ZIP entpacken:
   ```bash
   cp ~/storage/downloads/postbot-v2.zip ~
   pkg install -y unzip && unzip postbot-v2.zip && cd postbot
   ```
3. Installer starten (dauert einige Minuten):
   ```bash
   bash setup.sh
   ```
   Er fragt nach einem Admin-Passwort und erzeugt `.env` mit Zufalls-Secret.
4. Starten:
   ```bash
   bash start.sh bg
   ```
5. Im Handy-Browser `http://127.0.0.1:8000` öffnen, anmelden.
6. Unter **Einstellungen** den Bot-Token von @BotFather eintragen, „Verbindung testen“, dann „Token speichern“.
7. Bot in deinen Kanälen/Gruppen als Admin mit Posting-Recht hinzufügen, dann Kanäle im **Tester** importieren und prüfen.
8. Im Tab **Posts** Post, Kanäle, Anzahl und Intervall wählen und „Posting starten“.
   Gruppen ohne Bot-Recht erscheinen in **Heute** als manuelle Tagesliste.

## Befehle

| Befehl | Wirkung |
|---|---|
| `bash start.sh` | Vordergrund-Start |
| `bash start.sh bg` | Start im Hintergrund (tmux) |
| `tmux attach -t postbot` | Log ansehen (Trennen mit Strg+B, dann D) |
| `bash stop.sh` | Stoppen |
| `bash update.sh` | Backup, Update, Neustart |

## Dauerbetrieb

- Android-Einstellungen > Apps > Termux > Akku > **Nicht optimieren**.
- `start.sh` setzt `termux-wake-lock`; zusätzlich die Termux-Benachrichtigung nicht wegwischen.
- Autostart: im Installer „j“ wählen und Termux:Boot einmal öffnen.

## Fehlerbehebung

- **pip-Fehler bei cryptography oder pydantic-core:** `pkg install rust binutils clang make`, dann `pip install -r requirements.txt` erneut.
- **Port belegt:** In `.env` `PORT=8001` setzen.
- **Login klappt nicht:** `ADMIN_PASSWORD` in `.env` prüfen, danach neu starten. Nach mehreren Fehlversuchen sperrt die App den Login kurz.
- **Bot postet nicht:** Im Tester prüfen, ob der Bot Admin mit „Nachrichten posten“ ist. Gruppen ohne Bot-Mitgliedschaft gehen nur manuell über „Heute“.
- **Zugriff von anderen Geräten:** `HOST=0.0.0.0` nur im vertrauenswürdigen WLAN und mit starkem Passwort. Besser VPN (Tailscale).

## Backup

```bash
cp data/postbot.db ~/storage/downloads/postbot-backup.db
```

Sichere auch `data/secret.key`, sonst ist das gespeicherte Token nicht mehr lesbar.
Token, `.env` und `data/` niemals committen oder weitergeben.
