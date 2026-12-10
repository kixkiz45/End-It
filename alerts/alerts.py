"""Alerts: tell subscribed people when (a) a new attack is reported in or near
their area, or (b) their LGA's risk level goes up to high / very high.

    python3 alerts/alerts.py            # DRY RUN: writes messages to data/outbox/, sends nothing
    python3 alerts/alerts.py --send     # really sends (needs the env vars below)

Subscribers live in private/subscribers.json (never commit or publish it):
  [{"name": "Gusau volunteers", "channel": "telegram", "chat_id": "-100123...",
    "lgas": ["Gusau", "Tsafe"], "radius_km": 40, "min_level": "high"},
   {"name": "Ward head", "channel": "sms", "phone": "+234...", "states": ["Zamfara"]}]

Each subscriber can set "language": "en" (English), "ha" (Hausa) or "both", and
"daily_brief": true for a once-a-day message with the places in their area most at risk
today and in the next 3 days.

Put the keys in private/alerts.env (copy private/alerts.env.example). Check everything with
    python3 alerts/check_setup.py

Channels:
  telegram  TELEGRAM_BOT_TOKEN (create a bot with @BotFather; add it to a group/channel)
  sms       AT_USERNAME + AT_API_KEY (Africa's Talking, works across Nigeria)
"""
import json
import math
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, PRIV = ROOT / "data", ROOT / "private"
STATE = DATA / "state" / "alerts.json"
LEVELS = ["low", "elevated", "high", "very high"]
FRESH_HOURS = 48   # only alert on incidents reported in the last 2 days


def load_env(path=PRIV / "alerts.env"):
    """Read KEY=VALUE lines from private/alerts.env (keeps the bot token and SMS key out of the code)."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()


def km(a, b):
    r = math.radians
    h = math.sin(r(b[0] - a[0]) / 2) ** 2 + math.cos(r(a[0])) * math.cos(r(b[0])) * math.sin(r(b[1] - a[1]) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def send_telegram(chat_id, text):
    tok = os.environ["TELEGRAM_BOT_TOKEN"]
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    out = json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=body, timeout=20).read())
    if not out.get("ok"):
        raise RuntimeError(out.get("description", "Telegram refused the message"))


def send_sms(phone, text):
    body = urllib.parse.urlencode({"username": os.environ["AT_USERNAME"], "to": phone, "message": text[:459]}).encode()
    host = "api.sandbox.africastalking.com" if os.environ["AT_USERNAME"] == "sandbox" else "api.africastalking.com"
    req = urllib.request.Request(f"https://{host}/version1/messaging", data=body,
                                 headers={"apiKey": os.environ["AT_API_KEY"], "Accept": "application/json"})
    out = json.loads(urllib.request.urlopen(req, timeout=20).read() or b"{}")
    bad = [r for r in out.get("SMSMessageData", {}).get("Recipients", []) if r.get("status") != "Success"]
    if bad:
        raise RuntimeError(f"SMS not accepted: {bad[0].get('status')}")


# Hausa wording: please have a native speaker review before wide use.
HA_TYPE = {"killing": "kisa", "kidnapping": "garkuwa da mutane", "attack": "hari", "bombing": "tashin bam",
           "arson": "ƙone-ƙone", "gunfire": "harbe-harbe", "cattle_rustling": "satar shanu",
           "displacement": "gudun hijira", "military_op": "aikin soja", "report": "lamarin tsaro"}
HA_LEVEL = {"high": "MAI YAWA", "very high": "MAI YAWAN GASKE", "elevated": "MATSAKAICI", "low": "KAƊAN"}
ASCII_HA = str.maketrans({"ɓ": "b", "ɗ": "d", "ƙ": "k", "ƴ": "y", "Ɓ": "B", "Ɗ": "D", "Ƙ": "K", "Ƴ": "Y"})


def _where(lga, state):
    return ", ".join(x for x in (lga and f"{lga} LGA", state and f"{state} State") if x)


def incident_msg(inc, lang="en"):
    where = _where(inc.get("lga"), inc.get("state"))
    when = f"{datetime.fromisoformat(inc['date']):%d/%m %H:%M}"
    typ = inc.get("attack_type") or "attack"
    en = (f"⚠️ BADbandit ALERT: {typ.replace('_', ' ')} reported near {where} ({when}). "
          f"Unverified report. Stay alert, avoid travel on bush roads, follow local leaders.")
    ha = (f"⚠️ GARGAƊI (BADbandit): An ba da rahoton {HA_TYPE.get(typ, 'hari')} kusa da {where} ({when}). "
          f"Ba a tabbatar ba tukuna. Ku yi hattara, ku guji tafiya ta hanyoyin daji, ku bi umarnin shugabanninku.")
    return _pick(en, ha, lang) + (f"\n\"{inc['text'][:200]}\"" if lang == "en" else "")


def risk_msg(l, lang="en"):
    pct = f"{l['prob_14d']:.0%}" if l.get("prob_14d") is not None else "?"
    en = (f"🔺 BADbandit RISK UPDATE: {l['lga']} LGA ({l['state']}) is now {l['level'].upper()} risk: "
          f"about {pct} chance of an attack being reported in the next 2 weeks "
          f"({l['incidents_30d']} attack(s) in the last 30 days). This is an estimate, not a certainty.")
    ha = (f"🔺 BADbandit: Haɗarin hari a ƙaramar hukumar {l['lga']} ({l['state']}) ya kai {HA_LEVEL.get(l['level'], '')}. "
          f"Hare-hare {l['incidents_30d']} cikin kwanaki 30. Ƙiyasi ne, ba tabbaci ba.")
    return _pick(en, ha, lang)


def brief_msg(lgas, lang="en"):
    """Morning brief: the places in the subscriber's area most at risk today and in the next 3 days."""
    def line(l):
        return f"{l['lga']} ({l['state']}): {l['prob']['1']:.0%} / {l['prob']['3']:.0%}"
    en = ("🗓 BADbandit daily brief. Chance of an attack being reported today / in 3 days in your area: "
          + "; ".join(line(l) for l in lgas) + ". Estimates only. No reports does not mean safe. Emergency: 112.")
    ha = ("🗓 BADbandit, bayanin yau. Yiwuwar samun rahoton hari yau / cikin kwanaki 3 a yankinku: "
          + "; ".join(line(l) for l in lgas) + ". Ƙiyasi ne, ba tabbaci ba. Gaggawa: 112.")
    return _pick(en, ha, lang)


def _pick(en, ha, lang):
    return {"en": en, "ha": ha}.get(lang, f"{ha}\n\n{en}")


def matches(sub, lat, lon, lga, state):
    if lga and lga in sub.get("lgas", []):
        return True
    if state and state in sub.get("states", []):
        return True
    for c in sub.get("centres", []):   # optional [[lat, lon], ...]
        if km(c, (lat, lon)) <= sub.get("radius_km", 30):
            return True
    return False


def main(send=False):
    subs_path = PRIV / "subscribers.json"
    if not subs_path.exists():
        print("No private/subscribers.json yet. Copy private/subscribers.example.json to get started.")
        return
    subs = json.loads(subs_path.read_text(encoding="utf-8"))
    incidents = json.loads((DATA / "events.geojson").read_text(encoding="utf-8"))["features"]
    risk = json.loads((DATA / "risk.json").read_text(encoding="utf-8"))
    lga_pos = {l["lga"]: (l["lat"], l["lon"]) for l in risk["lgas"]}
    for s in subs:   # turn subscribed LGAs into centres so nearby LGAs count too
        s.setdefault("centres", []).extend(lga_pos[n] for n in s.get("lgas", []) if n in lga_pos)
    first_run = not STATE.exists()   # first run: just remember current levels, don't flood people
    state = json.loads(STATE.read_text()) if STATE.exists() else {"sent_incidents": [], "levels": {}}
    sent = set(state["sent_incidents"])
    now = datetime.now()
    outbox = []

    for f in incidents:
        p = f["properties"]
        p["id"] = p["event_id"]
        if p["id"] in sent or datetime.fromisoformat(p["date"]) < now - timedelta(hours=FRESH_HOURS):
            continue
        lon, lat = f["geometry"]["coordinates"]
        for s in subs:
            if matches(s, lat, lon, p.get("lga"), p.get("state")):
                outbox.append((s, incident_msg(p, s.get("language", "en"))))
        sent.add(p["id"])

    for l in risk["lgas"]:
        prev = state["levels"].get(l["lga"], "low")
        if not first_run and LEVELS.index(l["level"]) > LEVELS.index(prev) and l["level"] in ("high", "very high"):
            for s in subs:
                if LEVELS.index(l["level"]) >= LEVELS.index(s.get("min_level", "high")) and \
                        matches(s, l["lat"], l["lon"], l["lga"], l["state"]):
                    outbox.append((s, risk_msg(l, s.get("language", "en"))))
        state["levels"][l["lga"]] = l["level"]

    # optional daily brief (subscriber has "daily_brief": true): once per day, top 3 nearby LGAs
    today = f"{now:%Y-%m-%d}"
    if state.get("last_brief") != today:
        for s in subs:
            if not s.get("daily_brief"):
                continue
            area = [l for l in risk["lgas"] if matches({**s, "radius_km": s.get("radius_km", 30) * 2}, l["lat"], l["lon"], l["lga"], l["state"])]
            area = sorted(area, key=lambda l: -l.get("prob", {}).get("3", 0))[:3]
            if area and "prob" in area[0]:
                outbox.append((s, brief_msg(area, s.get("language", "en"))))
        state["last_brief"] = today

    box = DATA / "outbox"
    box.mkdir(exist_ok=True)
    for s, text in outbox:
        if send:
            try:
                if s["channel"] == "telegram":
                    send_telegram(s["chat_id"], text)
                else:   # plain letters keep SMS cheap (ɗ, ƙ, emoji force a 70-character limit)
                    send_sms(s["phone"], text.translate(ASCII_HA).encode("ascii", "ignore").decode())
            except Exception as e:
                print(f"  failed to send to {s['name']}: {e}")
                continue
        with open(box / f"{now:%Y%m%d}.txt", "a", encoding="utf-8") as fh:
            fh.write(f"[{now:%H:%M}] to {s['name']} via {s['channel']}{'' if send else ' (dry run)'}:\n{text}\n\n")
    state["sent_incidents"] = sorted(sent)[-50000:]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state))
    print(f"{len(outbox)} alert(s) {'sent' if send else 'written to data/outbox (dry run)'}")


if __name__ == "__main__":
    main(send="--send" in sys.argv)
