#!/bin/bash
# Double-click this file (Mac) once to connect End It to your Telegram account.
# It reads the source channel (the one the export came from) and the other channels in data/sources.json, catches up
# on posts since the last export, and rebuilds the map.
cd "$(dirname "$0")" || exit 1
KEYS=private/telegram.env
if ! grep -qE '^TELEGRAM_API_ID=[0-9]+' "$KEYS" 2>/dev/null || ! grep -qE '^TELEGRAM_API_HASH=[0-9a-fA-F]+' "$KEYS"; then
  [ -f "$KEYS" ] || cp private/telegram.env.example "$KEYS"
  chmod 600 "$KEYS"
  open -e "$KEYS"
  echo "TextEdit opened $KEYS."
  echo "Paste your api_id and api_hash after the = signs, save (Cmd+S), close it,"
  echo "then double-click Connect Telegram.command again."
  echo; echo "Press Enter to close."; read -r; exit 0
fi
if ! python3 -c "import telethon" 2>/dev/null; then
  echo "Installing telethon (free Telegram library), one time..."
  python3 -m pip install --user telethon || { echo "Install failed. Press Enter to close."; read -r; exit 1; }
fi
python3 agents/telegram_login.py || { echo "Press Enter to close."; read -r; exit 1; }
echo; echo "Fetching new posts..."
python3 agents/news_agent.py --only telegram --no-llm --max-seconds 300
echo; echo "Rebuilding the map..."
python3 run_pipeline.py || { echo "Pipeline failed. Press Enter to close."; read -r; exit 1; }
echo; echo "All set. Start End It.command now keeps the map updated while it is open."
echo "Press Enter to close."; read -r
