#!/data/data/com.termux/files/usr/bin/bash
if command -v tmux >/dev/null 2>&1 && tmux kill-session -t postbot 2>/dev/null; then
  echo "PostBot gestoppt"
else
  echo "Laeuft nicht (oder tmux fehlt)"
fi
termux-wake-unlock 2>/dev/null || true
