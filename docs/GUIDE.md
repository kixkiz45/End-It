# End It: full guide

An early-warning tool for villages in northern Nigeria and West Africa. It turns
reports of bandit and terrorist attacks into a map, estimates which LGAs are most
at risk in the coming weeks, and can send alerts by Telegram or SMS.

> Reports are unverified social-media posts. Risk scores are estimates, not
> certainties. An area with no reports is **not** necessarily safe.

Built by kixkiz45 with the help of [Claude Code](https://claude.com/claude-code).

## Quick start (Mac)

Double-click **`Start End It.command`**. It updates the data, downloads the
official LGA boundaries the first time, and opens the map in your browser at
http://localhost:8765. Keep the Terminal window open while you use the map.

(If macOS says it can't open it: right-click the file, choose Open, then Open.
Or in Terminal: `cd ~/Desktop/bandittrack && ./"Start End It.command"`.)

For the private version with police, clinics, water and safe places, double-click
**`Start Trusted Map.command`** (http://localhost:8766).

No packages to install. Python 3.9 or newer. Each launch also checks news sites
and public Telegram channels for new reports (about 90 seconds; skipped if offline).

## EndIt, the assistant

Click **💬 Ask EndIt** at the bottom-left of the map (or "Ask EndIt" in any LGA popup).
Ask in English, Hausa or Pidgin: "Which places are most at risk today?", "Is Tsafe
safe this week?", "Any kidnappings near Kachia?", "Search the news for attacks in Zamfara".

EndIt looks things up in the map's own data (events, risk for every window, model
accuracy), can search Google News / DuckDuckGo for very recent reports, and can save
reports it finds to `data/external_reports.json` so they join the map at the next update.

Its "brain", chosen with the ⚙ button:

- **Local models (default, free, private)**: uses [Ollama](https://ollama.com) on this
  computer. EndIt picks a Qwen model first, then Gemma, then any other installed model.
  Get one with `ollama pull qwen3` (or `ollama pull gemma3`). Keep the Ollama app open.
- **Claude (optional, paid)**: run `pip3 install anthropic` once, then choose Claude and
  paste your API key in EndIt's settings (kept only in your browser), or set
  `ANTHROPIC_API_KEY`. Questions and the data EndIt looks up are then sent to Anthropic.
- **No model**: if nothing is available EndIt still answers straight from the data.

On the public map EndIt never gives locations of police, soldiers or safe places; on the
trusted map it can find the nearest help. The server (`server.py`) only listens on this
computer.

## Success stories, still missing, fallen defenders

- **Success stories** (green dots): kidnap victims rescued or freed, attacks foiled or repelled,
  suspects arrested, attackers stopped. With the number of people rescued where a report says it.
- **Still missing** (purple rings, turn on in Layers): kidnappings in the past year with no later
  report of release. A case is closed when a rescue/release report is found in the same LGA (or the
  same state naming the same village) within 180 days. Only dates, places and numbers are shown,
  never victims' names. Many victims are freed without it being reported.
- **Fallen Defenders**: an honour roll of soldiers, police and community guards (vigilantes, CJTF,
  hunters, forest guards) reported killed defending communities. Names only where reports published
  them; numbers claimed by attackers (e.g. in ISWAP videos) are marked as such.

All three are in the situation report and EndIt can answer questions about them.
Built by `pipeline/outcomes.py` into `data/outcomes.json`.

## Stories page

`stories.html` (the **📰 Stories** button on the map) is a scrollable feed: Fallen Defenders, people rescued, attacks
stopped, kidnappings with no release reported, and the latest attack news. Every card links to the news article or
Telegram post it came from, and has a **📍 Map** link. Built by `pipeline/feed.py` into `app/feed.js`.

- Pictures are the preview image each news outlet publishes with its article (looked up when End It starts with
  internet), shown from the outlet's own site with credit. Nothing is copied. Telegram posts have no pictures:
  the export has no media and channel pictures are often graphic. Pictures on stories about killings or bombings
  stay blurred until tapped.
- Links inside posts of the main Telegram channel are not used: almost all are adverts.
- Hand-picked stories with checked news links go in `data/featured.json` (title, text, place, sources).
  The top one is shown large at the head of the page.
- Videos that kidnappers make of their captives (for example a teacher pleading for help) are not shown or
  rehosted: they are made to pressure families and government for ransom. The card links to news reports instead.

## Machine learning and AI

- **Prediction (machine learning):** two models are trained on past attacks and tested on the last
  6 months they never saw: the attack-spread (Hawkes) model and a logistic-regression model that
  learns from several signals (recent attacks at 3 time scales, neighbouring LGAs, the rest of the
  state, days since the last attack, border state, jihadist activity). For each window the app uses
  whichever was more accurate, or both combined; currently the combination wins for 2 to 14 days.
  `pipeline/ml_model.py`. Regions outside Nigeria use a model trained on Nigerian states.
- **AI (EndIt):** a language model that explains the data and answers questions. It does not make
  the predictions.

## Forecast windows

Above the top-5 list, pick **Today, 2, 3, 7 or 14 days**. Each window has its own
calibrated chance and its own past accuracy: at least one of the top 5 places had an
attack about 22% of the time for "today", 48% for 3 days, 80% for 7 days and 97% for
14 days. Short windows are much noisier; use them as "where to be extra careful".

## What GIS the app does

- **Geocoding**: finds the state, LGA, town or village named in each report and puts it on the map.
- **Official LGA boundaries** (geoBoundaries, all 774 LGAs and 37 states), used for a **choropleth**: each LGA shaded by its risk level.
- **Hotspot analysis**: a kernel-density surface (20 km bandwidth, ~11 km grid) that shows where attacks cluster, weighted towards recent and deadly ones.
- **Space-time risk model**: each attack raises risk in its LGA and in neighbours within ~35 km, fading over about two months.
- **Danger zones**: 25 km buffers around precisely located attacks from the last 7 days.
- **Proximity analysis**: click anywhere to get attacks within 50 km in the last 30 days (distance and direction), the nearest LGA's risk, and in the private map the nearest police, military post, clinic, water point and safe place.
- **Resource layers** (private only): police, military, clinics, water points, places of worship and shelters from OpenStreetMap, plus your own verified points.
- Basemaps: streets, terrain, satellite imagery, dark. A scale bar for distances.

## What's in here

| Folder | What it does |
|---|---|
| `ChatExport_<channel>/` | Your original Telegram export. Never modified. |
| `pipeline/parse_export.py` | Reads the export into `data/posts.json` (8,379 posts). |
| `pipeline/classify.py` | Filters out betting/porn/spam ads; tags security reports with type (killing, kidnapping, bombing...), group (bandits, Boko Haram/ISWAP, Lakurawa...), and stated killed/kidnapped counts. |
| `pipeline/geocode.py` + `data/gazetteer/` | Finds the state, LGA or known town in each report. Coordinates are **approximate** LGA headquarters (about 10-25 km). |
| `pipeline/build_dataset.py` | Writes `data/incidents.csv` / `.geojson` (on the map) and `data/unlocated.csv` (security reports with no place found). |
| `pipeline/risk.py` | Per-LGA risk scores, with a backtest in `data/backtest.json`. |
| `pipeline/get_boundaries.py` | Downloads official LGA/state boundaries and matches them to our LGA names. |
| `pipeline/get_osm_resources.py` | Downloads police, clinics, water points etc. from OpenStreetMap into `private/`. |
| `app/index.html` | The 3D map (MapLibre): West Africa view, events, filters, forecast windows, top 5, watch list. `app/classic.html` is the older 2D map. |
| `server.py` + `endit/` + `app/endit.js` | Local web server and the EndIt assistant (Ollama / Claude / data-only). |
| `data/sources.json` | All news sites, Google News searches and Telegram channels the news agent reads. Edit to add more. |
| `agents/news_agent.py` + `sources/` | Pulls new reports from news RSS, ACLED and (later) live Telegram, keeps the security ones, de-duplicates, optional AI extraction with Claude. |
| `alerts/alerts.py` | Telegram/SMS alerts for subscribers. Dry run by default. |
| `private/` | Sensitive material: subscriber list, resource layers, trusted map build. Keep it off the internet. |

## How the risk score works

Attacks cluster in space and time. Every report raises the risk of its LGA, and
less so of LGAs within about 35 km, and that boost fades with a 60-day half-life-like
decay (picked automatically by the backtest). Killings, bombings and kidnappings
count more than general reports.

Backtest on the last 6 months of data: the top 15 LGAs on the list caught about
**35%** of the attacks reported in the following 14 days. Picking 15 LGAs at random
would catch about 5%, and simply using "the 15 LGAs with the most attacks ever"
caught about 30%. So it helps, but it misses most attacks, mainly because the
data is one Telegram channel and many reports name only a state. More sources
(ACLED, news) will improve it.

## Adding more data

```bash
python3 run_pipeline.py --news
```

- **News RSS**: works with no setup (Google News searches plus Premium Times, Daily Trust, HumAngle, Punch, Channels).
- **ACLED** (vetted, precisely located events; free for humanitarian use): register at acleddata.com, then
  `export ACLED_EMAIL=... ACLED_PASSWORD=...`
- **AI extraction**: `pip3 install anthropic`, then `ant auth login` (or set `ANTHROPIC_API_KEY`). Claude reads each
  report and pulls out place, type and casualties, which places far more reports on the map. Skip with `--no-llm`.
  Model is `claude-opus-5-5` by default; set `BB_MODEL` to change it.
- **Live Telegram feed** (when you have API credentials): see `sources/telegram_live.py`. In short:
  get `api_id`/`api_hash` at my.telegram.org, `pip3 install telethon`, then
  `export TELEGRAM_API_ID=... TELEGRAM_API_HASH=... TELEGRAM_CHANNELS=channelname`.
  New messages flow through the same pipeline automatically.

To keep it updated, run `python3 run_pipeline.py --news --alerts` on a schedule (for example every 30 minutes with cron or launchd).

## Hausa, community reports, install on phone

- **Hausa / English**: tap the language button at the top. The choice is remembered on that phone. Hausa wording
  was written by machine; please have a native speaker check it.
- **Report an attack**: the big red button opens a short form (what happened, where, when, how many killed or taken,
  optional phone number). Anyone using the map can send one, at most 10 an hour from one phone.
- Reports are **held for review**. Nothing goes on the map until you open `http://localhost:8765/review.html` on the
  computer running End It, check it, fix the place or numbers if needed, and press Approve. The map shows a
  reminder when reports are waiting. Approved reports appear after the next update (start End It again).
- **Approve and alert people nearby** (on the review page) also warns subscribers who cover that place at once, by
  Telegram or SMS if alerts are set up (otherwise the message goes to `data/outbox/`). The alert says the report came
  from a community member and was checked by a reviewer. Rescue reports and reports older than 48 hours never alert,
  and the next `alerts.py` run does not warn people a second time about the same report.
- Phone numbers stay in `private/community_reports.json` on your computer and never go on the map.
- **Install on phone**: in the phone browser use "Add to Home screen". When opened from `localhost` or an https
  address, the map keeps its last data and map pictures when the network drops. Over plain Wi-Fi sharing
  (http://192.168...) phones do not allow offline mode, so it simply works online.

## On phones

Double-click **`Share Map on WiFi.command`** instead of Start. The Terminal window shows an address
like `http://192.168.1.20:8765`: type it in the browser of any phone on the same Wi-Fi. It shares the
public map and EndIt only; the trusted map is never shared this way. The layout adapts to phones
(menu bar at the bottom: Map, Risk, Report, Stories, Missing, Fallen, Ask).

## Alerts

1. Copy `private/subscribers.example.json` to `private/subscribers.json` and fill in real groups/phones and the LGAs they care about.
2. `python3 alerts/alerts.py` writes messages to `data/outbox/` without sending, so you can check them.
3. To send: create a Telegram bot with @BotFather (`export TELEGRAM_BOT_TOKEN=...`) and/or an Africa's Talking
   SMS account (`export AT_USERNAME=... AT_API_KEY=...`), then `python3 alerts/alerts.py --send`.

Alerts go out for new reports (last 48 hours) in or near a subscriber's LGAs, and when an LGA's risk rises to high or very high.

### Getting alerts ready

1. Copy `private/alerts.env.example` to `private/alerts.env` and paste your Telegram bot token
   (from @BotFather) and, if you want SMS, your Africa's Talking username and key (`sandbox` to test free).
2. Copy `private/subscribers.example.json` to `private/subscribers.json` and list who gets what:
   area (LGAs, states or map points), language (`en`, `ha`, `both`), minimum level, and `"daily_brief": true`
   for a once-a-day message.
3. Run `python3 alerts/check_setup.py`: it checks the keys, lists the Telegram chat ids that have
   written to your bot, and checks every subscriber. `--test-telegram <chat id>` sends one test message.
4. Double-click **`Send Alerts.command`** to update the data and send (it asks you to type yes first).

## Sensitive layers (police, water, hiding places, sanctuaries)

These could help attackers if published, so they never go into the public map.
`Start Trusted Map.command` fills `private/resources_osm.geojson` from OpenStreetMap automatically.
Rural coverage there is patchy, so also put verified local points in `private/resources.geojson` (see `private/resources.example.geojson`;
`kind` can be police, military, water, sanctuary, clinic, hiding, shelter), then

```bash
python3 run_pipeline.py --trusted
open private/trusted_app/index.html
```

Share the trusted build only with vetted people, directly (not on a public site).
For a hosted version later, this needs real logins on a server; a password inside
a web page would not protect it.

## Known limits

- One unverified source so far; some posts repeat the same event, so casualty totals can double-count.
- About 40% of security reports name no place we recognise (see `data/unlocated.csv`). The gazetteer covers about 300 LGAs and towns in the most affected states; add rows to `data/gazetteer/places.csv` to improve it.
- Locations are LGA centres, not villages. Once boundaries are downloaded, the true LGA centres are used.
