#!/data/data/com.termux/files/usr/bin/bash
# Funktioniert mit Git- UND mit ZIP-Installation (ohne Git wird nichts hart abgebrochen).
cd "$(dirname "$0")"
mkdir -p data
if [ -f data/postbot.db ]; then
  cp data/postbot.db "data/backup-$(date +%Y%m%d-%H%M%S).db"
  echo "Datenbank-Backup angelegt."
fi
if [ -d .git ] && command -v git >/dev/null 2>&1; then
  echo "Git-Installation erkannt: aktualisiere per git pull ..."
  git pull || echo "git pull fehlgeschlagen - fahre mit vorhandenem Stand fort."
else
  echo "ZIP-Installation (kein Git): Code bleibt wie er ist."
  echo "Fuer eine neue Version die neue ZIP ueber diesen Ordner entpacken"
  echo "(data/ und .env NICHT ueberschreiben) und update.sh erneut starten."
fi
if [ -d venv ]; then
  . venv/bin/activate
  pip install -r requirements.txt || echo "pip-Update fehlgeschlagen - bitte Ausgabe pruefen."
else
  echo "Keine venv gefunden - bitte zuerst bash setup.sh ausfuehren."
fi
bash stop.sh || true
bash start.sh bg || echo "Hintergrund-Start nicht moeglich, bitte: bash start.sh"
