# Changelog

## 2.0.0 – 2026-12-28

Komplett korrigierte Version nach Plan mit UI-Bildern. Die App ist ein eigenständiges, allgemeines Telegram-Post-Tool und startet leer (keine vorbelegten Kanäle, Gruppen oder Posts).

### Neu
- **Heute**: manuelle Tagesliste für Gruppen ohne Bot-Post-Recht, mit Kopier-Button, Fertig-Haken mit Zeitstempel und Sperre bis Tageslimit/Cooldown wieder frei ist
- Bild-Upload vom Handy zusätzlich zur Bild-URL, Warnung bei Bildunterschrift über 1024 Zeichen
- Posts bearbeiten, Button-Validierung (Text + http/https-URL)
- Kanäle per numerischer Chat-ID (private Gruppen), Tageslimit, Cooldown und Regel-Notiz pro Kanal
- Dashboard mit echten Datenbank-Werten, Queue und nächstem Termin

### Behoben
- Neustart und „Weiter“ senden nicht mehr sofort; `next_run` kommt aus der Datenbank, verpasste Termine werden übersprungen
- „Gesendet“ zählt nur bei Erfolg pro Kanal, Fehlrunden zählen nicht; Telegram-`message_id` wird gespeichert
- Tageslimit und Cooldown werden vor jedem Senden geprüft, Übersprungenes wird im Log begründet
- Token wird vor dem Speichern mit dem eingetippten Wert getestet; gespeichert wird nur nach erfolgreichem `getMe`
- Echte Rechteprüfung im Tester (`can_post_messages`, `can_send_messages`/`can_send_media`, Gruppen-Standardrechte, Slow-Mode, Link-Sperre); ohne Bot-Mitgliedschaft Ergebnis „Manuell“ statt „Bereit“
- Login-Sperre nach 5 Fehlversuchen (10 Minuten), XSS-Lücke auf der Login-Seite geschlossen
- Kein Standard-Session-Secret mehr: Start bricht ab, wenn Passwort/Secret fehlt oder zu kurz ist
- `.env` wird sicher gelesen/geschrieben (Sonderzeichen im Passwort, kein Shell-`source`)
- Feste Versionen in `requirements.txt`, Lifespan statt veralteter `on_event`-Starts, Logs auf 1000 Einträge begrenzt
- `update.sh` funktioniert auch bei ZIP-Installation ohne Git

### UI
- Dunkles Navy-Design nach Vorlage: Dashboard, Neuer Post, Kanäle & Gruppen, Post Dashboard, Sendeplan & Kalender, Kanal-Tester, Heute, Einstellungen, untere Handy-Navigation
