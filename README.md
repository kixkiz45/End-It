# End It

An early-warning map of bandit and terrorist attacks in northern Nigeria and West Africa.
It turns reports from news sites, Telegram channels and villagers into a map, forecasts
which LGAs are most at risk in the coming days, and sends alerts by Telegram or SMS.

> Reports are unverified and forecasts are estimates. No reports for an area does
> **not** mean it is safe.

## Quick start (Mac)

Double-click **`Start End It.command`**. It updates the data and opens the map at
http://localhost:8765. Keep the Terminal window open while you use it.
Python 3.9 or newer; no packages to install.

- **`Share Map on WiFi.command`**: open the map on phones on the same Wi-Fi.
- **`Start Trusted Map.command`**: private map with police, clinics, water and safe places (http://localhost:8766).
- **`Send Alerts.command`**: update the data and send alerts to subscribers.

## What it does

- **3D risk map**: attacks by type, LGAs shaded by risk, hotspots, danger zones, and
  "what happened near here" for any point on the map.
- **Forecasts**: the most likely places for an attack today, in 2, 3, 7 or 14 days, from
  machine-learning models tested on six months of past attacks.
- **Stories page**: Fallen Defenders, people rescued, attacks stopped, people still
  missing and the latest news, each linked to where it was reported.
- **Report an attack**: villagers send a report from the map. A trusted reviewer checks it
  before it goes on the map or goes out as an alert to people nearby.
- **Alerts**: Telegram and SMS messages for new attacks near a subscriber, rising risk,
  and a daily brief, in English and Hausa.
- **EndIt assistant**: ask in English, Hausa or Pidgin, for example "Is Tsafe safe this week?"
- **Hausa / English** switch, works on phones, keeps working offline.

## Learn more

The [full guide](docs/GUIDE.md) covers how the risk score and forecasts work, the data
sources, community reports and review, setting up alerts, the sensitive map layers,
what is in each folder, and the known limits.
