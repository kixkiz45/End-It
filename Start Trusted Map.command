#!/bin/bash
# PRIVATE version with police, military, clinics, water and safe places.
# Only for vetted people. Runs on this computer only (localhost).
cd "$(dirname "$0")" || exit 1
PORT=8766
# stop an older BADbandit server still running on this port
for pid in $(lsof -ti tcp:$PORT -sTCP:LISTEN 2>/dev/null); do
  ps -p "$pid" -o command= | grep -qE "http.server|server.py" && kill "$pid" 2>/dev/null
done
if [ ! -f data/boundaries/lga.geojson ]; then
  python3 pipeline/get_boundaries.py || echo "Could not download boundaries now."
fi
if [ ! -f private/resources_osm.geojson ]; then
  echo "First run: downloading police, clinics and water points from OpenStreetMap..."
  python3 pipeline/get_osm_resources.py || echo "Could not download OpenStreetMap points now."
fi
if [ ! -f app/vendor/maplibre-gl.js ] || [ ! -f data/boundaries/countries.geojson ] || [ ! -f data/boundaries/wa_regions.geojson ]; then
  echo "One-time download: 3D map engine and West African borders..."
  python3 pipeline/get_assets.py || true
fi
python3 run_pipeline.py --trusted --news "$@" || { echo "Pipeline failed. Press Enter to close."; read -r; exit 1; }
echo
echo "Opening the TRUSTED map at http://localhost:$PORT  (do not share this screen publicly)"
echo "Ask EndIt (bottom-left of the map) about attacks, risk and news. It uses your local Ollama models if Ollama is open."
( sleep 2; open "http://localhost:$PORT/" ) &
python3 server.py --trusted --port "$PORT"
