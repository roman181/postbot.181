#!/usr/bin/env bash
# .env wird von postbot.py selbst sicher gelesen (kein Shell-source,
# damit Sonderzeichen im Passwort nichts ausfuehren oder zerbrechen).
cd "$(dirname "$0")"
if [ "$1" = "bg" ]; then
  if ! command -v tmux >/dev/null 2>&1; then
    echo "tmux fehlt. Start im Vordergrund: bash start.sh"
    exit 1
  fi
  tmux has-session -t postbot 2>/dev/null && { echo "PostBot laeuft bereits (tmux attach -t postbot)"; exit 0; }
  SAFE_ROOT="$(printf %q "$(pwd)")"
  tmux new-session -d -s postbot "bash $SAFE_ROOT/start.sh"
  echo "PostBot laeuft im Hintergrund. Log ansehen: tmux attach -t postbot"
  exit 0
fi
termux-wake-lock 2>/dev/null || true
[ -d venv ] && . venv/bin/activate
exec python3 postbot.py
