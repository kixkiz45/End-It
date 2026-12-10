#!/bin/bash
# Update the data and SEND alerts to the people in private/subscribers.json.
# Set up first: private/alerts.env (bot token / SMS key). Check with: python3 alerts/check_setup.py
cd "$(dirname "$0")" || exit 1
python3 alerts/check_setup.py
echo
read -r -p "Send alerts now? Type yes and press Enter: " ok
[ "$ok" = "yes" ] || { echo "Nothing sent."; read -r; exit 0; }
python3 run_pipeline.py --news || { echo "Pipeline failed. Press Enter to close."; read -r; exit 1; }
python3 alerts/alerts.py --send
echo "Done. A copy of every message is in data/outbox/. Press Enter to close."
read -r
