#!/bin/bash
# Double-click this file (Mac) to update the data and open the map.
# Public version: incidents, risk, hotspots. No sensitive layers.
cd "$(dirname "$0")" || exit 1
PORT=8765
# stop an older End It server still running on this port
for pid in $(lsof -ti tcp:$PORT -sTCP:LISTEN 2>/dev/null); do
  ps -p "$pid" -o command= | grep -qE "http.server|server.py" && kill "$pid" 2>/dev/null
done
if [ ! -f data/boundaries/lga.geojson ]; then
  echo "First run: downloading official LGA boundaries (needs internet)..."
  python3 pipeline/get_boundaries.py || echo "Could not download boundaries now; the map will use circles instead. Try again later."
fi
if [ ! -f app/vendor/maplibre-gl.js ] || [ ! -f data/boundaries/countries.geojson ] || [ ! -f data/boundaries/wa_regions.geojson ]; then
  echo "One-time download: 3D map engine and West African borders..."
  python3 pipeline/get_assets.py || true
fi
python3 run_pipeline.py --news "$@" || { echo "Pipeline failed. Press Enter to close."; read -r; exit 1; }
echo
echo "Opening the map at http://localhost:$PORT  (keep this window open; close it to stop)"
echo "Ask EndIt (bottom-left of the map) about attacks, risk and news. It uses your local Ollama models if Ollama is open."
( sleep 2; open "http://localhost:$PORT/" ) &
# keep the map fresh: new Telegram posts and news every 30 minutes while this window is open
REFRESH_MIN=${END_IT_REFRESH_MIN:-30}
mkdir -p data/state
( while sleep $((REFRESH_MIN * 60)); do
    echo "[$(date '+%H:%M')] refreshing" >> data/state/refresh.log
    python3 run_pipeline.py --news >> data/state/refresh.log 2>&1
    # post new attacks to the public End It Telegram channel, once it is set up
    grep -qE '^TELEGRAM_ALERT_CHANNEL=.+' private/alerts.env 2>/dev/null &&
      python3 alerts/alerts.py --send --channel-only >> data/state/refresh.log 2>&1
  done ) &
REFRESH_PID=$!
trap 'pkill -P $REFRESH_PID 2>/dev/null; kill $REFRESH_PID 2>/dev/null' EXIT HUP INT TERM
echo "The map refreshes itself every $REFRESH_MIN minutes (log: data/state/refresh.log)."
python3 server.py --port "$PORT" ${BB_LAN:+--lan}
