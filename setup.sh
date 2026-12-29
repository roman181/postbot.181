#!/usr/bin/env bash
# PostBot v2 - Installation fuer Termux (auch auf Linux lauffaehig, pkg-Schritte werden uebersprungen)
set -e
cd "$(dirname "$0")"
if command -v pkg >/dev/null 2>&1; then
  echo "==> [1/5] Pakete aktualisieren"
  pkg update -y && pkg upgrade -y
  echo "==> [2/5] Systempakete installieren"
  pkg install -y python git tmux openssl libffi sqlite termux-api termux-tools
  pkg install -y python-cryptography || true
  pkg install -y python-pydantic || true
else
  echo "==> Kein Termux (pkg fehlt): Systempakete werden uebersprungen"
fi
echo "==> [3/5] Virtuelle Umgebung"
[ -d venv ] || python3 -m venv --system-site-packages venv
. venv/bin/activate
pip install --upgrade pip wheel
echo "==> [4/5] Python-Abhaengigkeiten"
pip install -r requirements.txt
# cryptography/pydantic: in Termux Systempakete nutzen, sonst per pip
if ! python3 -c "import cryptography, pydantic" 2>/dev/null; then
  if command -v pkg >/dev/null 2>&1; then
    pkg install -y python-cryptography python-pydantic || true
  fi
fi
if ! python3 -c "import cryptography, pydantic" 2>/dev/null; then
  pip install cryptography pydantic
fi
python3 -c "import cryptography, pydantic, fastapi, uvicorn; print('Abhaengigkeiten OK')"
echo "==> [5/5] Konfiguration (.env)"
if [ ! -f .env ]; then
  python3 - <<'PY'
import getpass, json, secrets, sys
while True:
    pw = getpass.getpass("Admin-Passwort fuer die Web-UI festlegen (mind. 8 Zeichen): ")
    if len(pw) >= 8:
        break
    print("Zu kurz, bitte erneut.")
secret = secrets.token_urlsafe(48)
with open(".env", "w", encoding="utf-8") as f:
    f.write("ADMIN_PASSWORD=" + json.dumps(pw) + "\n")
    f.write("SESSION_SECRET=" + json.dumps(secret) + "\n")
    f.write("HOST=127.0.0.1\nPORT=8000\n")
print(".env erzeugt (Passwort mit Sonderzeichen ist erlaubt).")
PY
  chmod 600 .env
else
  echo ".env existiert bereits, bleibt unveraendert."
fi
mkdir -p data/uploads
[ -f static/index.html ] || { echo "FEHLER: static/index.html fehlt - git pull ausfuehren"; exit 1; }
chmod +x start.sh stop.sh update.sh 2>/dev/null || true
if command -v pkg >/dev/null 2>&1; then
  read -r -p "Autostart per Termux:Boot einrichten? [j/N] " A
  if [ "$A" = "j" ] || [ "$A" = "J" ] || [ "$A" = "y" ] || [ "$A" = "Y" ]; then
    SAFE_ROOT="$(printf %q "$(pwd)")"
    mkdir -p ~/.termux/boot
    cat > ~/.termux/boot/postbot.sh <<EOF
#!/usr/bin/env bash
termux-wake-lock
cd $SAFE_ROOT || exit 1
tmux new-session -d -s postbot "bash $SAFE_ROOT/start.sh"
EOF
    chmod +x ~/.termux/boot/postbot.sh
    echo "Installiere noch die App 'Termux:Boot' (F-Droid) und oeffne sie einmal."
  fi
fi
echo
echo "Fertig. Start mit:  bash start.sh      (im Hintergrund: bash start.sh bg)"
echo "Web-UI:             http://127.0.0.1:8000"
