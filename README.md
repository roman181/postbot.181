<div align="center">

# 🤖 PostBot v2

### Telegram Post-Bot mit mobiler Web-UI

**Läuft komplett auf dem Android-Handy in Termux – kein Server, kein Abo.**

[![Version](https://img.shields.io/badge/Version-2.0.0-blue)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Telegram](https://img.shields.io/badge/Telegram-Bot_API-26A5E4?logo=telegram&logoColor=white)](https://core.telegram.org/bots/api)
[![Lizenz](https://img.shields.io/badge/Lizenz-MIT-green)](LICENSE)

[📲 Installation](#-installation-android--termux) · [✨ Funktionen](#-funktionen) · [🖼️ Bilder](#️-bilder) · [🛡️ Regeln](#️-regeln-die-die-app-einhält)

<img src="bilder/ui-suite-uebersicht-web.jpg" alt="PostBot UI-Suite Übersicht" width="100%">

</div>

---

## ✨ Funktionen

| Bereich | Was es kann |
|---|---|
| 📊 **Dashboard** | Start/Stop, gesendete Posts, Queue, Intervall, nächster Post, Telegram-Vorschau |
| ✏️ **Neuer Post** | Zielkanäle, Bild-Upload oder Bild-URL, Text mit Zeichenzähler, Inline-Buttons, Sendezeitpunkt |
| 📢 **Kanäle & Gruppen** | Hinzufügen per @-Name oder Chat-ID, Abonnenten/Mitglieder, Auto-Post-Schalter, Tageslimit & Cooldown pro Kanal |
| 🗓️ **Sendeplan & Kalender** | Wochenansicht, Queue, Pause / Weiter / Löschen |
| 🧪 **Kanal-Tester** | Import per .txt/.json oder Liste, echte Rechteprüfung, Ergebnis Bereit / Fehler / Manuell mit Grund |
| 🚀 **Post Dashboard** | Post wählen, Kanäle wählen, 1–20 Wiederholungen, Intervall in Minuten, Posting starten |
| ⚙️ **Einstellungen** | Bot-Token von @BotFather, Verbindung testen vor dem Speichern, Auto-Posting, Rate-Limit-Schutz, Fehler-Benachrichtigungen |
| 📋 **Heute** | Manuelle Tagesliste für Gruppen ohne Bot-Recht, mit Kopier-Button und Fertig-Haken |

> Eigenständiges, allgemeines Tool: Kanäle, Gruppen und Posts trägt der Nutzer selbst ein. Die App startet leer.

---

## 🖼️ Bilder

<table>
  <tr>
    <td align="center" width="50%">
      <img src="bilder/post-dashboard-web.jpg" alt="Post Dashboard" width="100%"><br>
      <b>🚀 Post Dashboard</b><br>
      <sub>Post wählen, Kanäle festlegen, Anzahl &amp; Intervall, Posting starten</sub>
    </td>
    <td align="center" width="50%">
      <img src="bilder/einstellungen-web.jpg" alt="Einstellungen" width="100%"><br>
      <b>⚙️ Einstellungen</b><br>
      <sub>Bot-Token eintragen, Verbindung testen, Auto-Posting &amp; Rate-Limit</sub>
    </td>
  </tr>
</table>

<div align="center">
  <img src="bilder/ui-suite-uebersicht-web.jpg" alt="Alle Ansichten im Überblick" width="100%"><br>
  <b>📱 Alle Ansichten:</b> Dashboard · Neuer Post · Kanäle &amp; Gruppen · Sendeplan &amp; Kalender · Kanal-Tester
</div>

---

## 📲 Installation (Android / Termux)

Ausführliche Anleitung: **[INSTALL.md](INSTALL.md)**

```bash
pkg update && pkg upgrade
pkg install python git
git clone https://github.com/roman181/postbot.181.git
cd postbot.181
bash setup.sh
bash start.sh bg
```

Danach im Handy-Browser öffnen:

```
http://127.0.0.1:8000
```

Anmelden und unter **Einstellungen** den Bot-Token von @BotFather eintragen, „Verbindung testen“, dann „Token speichern“.

### Befehle

| Befehl | Wirkung |
|---|---|
| `bash start.sh` | Vordergrund-Start |
| `bash start.sh bg` | Start im Hintergrund (tmux) |
| `tmux attach -t postbot` | Log ansehen (Trennen mit Strg+B, dann D) |
| `bash stop.sh` | Stoppen |
| `bash update.sh` | Backup, Update, Neustart |

---

## 🛡️ Regeln, die die App einhält

- ✅ Auto-Posten nur in Kanälen/Gruppen, wo der Bot Mitglied/Admin mit Post-Recht ist
- ✅ Tageslimit und Cooldown pro Kanal werden vor jedem Senden geprüft
- ✅ Neustart löst keinen Post aus, verpasste Termine werden übersprungen
- ✅ „Gesendet“ zählt nur bei Erfolg, keine Doppelposts durch gespeicherte `message_id`
- ✅ Bot-Token wird verschlüsselt gespeichert und nur in der App eingegeben – niemals weitergeben

---

## ⚠️ Hinweise

- Der Bot muss in jedem Zielkanal Admin mit Posting-Recht sein.
- Akkuoptimierung für Termux ausschalten, `termux-wake-lock` nutzen.
- Nur in eigenen Kanälen/Gruppen posten und die Telegram-Nutzungsbedingungen sowie Gruppenregeln beachten.
- Token und `data/` niemals committen oder weitergeben.

---

<div align="center">

**PostBot v2** · Telegram Bot Management Suite · [CHANGELOG](CHANGELOG.md) · [INSTALL](INSTALL.md) · [LICENSE](LICENSE)

</div>
