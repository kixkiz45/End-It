"""Situation report (made every time the data is updated, so daily if the map is opened daily):
the last 24 hours and 7 days, where risk is highest today / in 3 days / this week, other
countries, and a short Hausa summary. A one-page summary for police, NGOs and
community leaders. Printable HTML plus a short text version for Telegram/WhatsApp.

    python3 pipeline/sitrep.py
Writes app/reports/sitrep_latest.html, app/reports/sitrep_<date>.html and
app/reports/sitrep_latest.txt, app/reports/sitrep_latest_ha.txt (Hausa)
"""
import csv
import html
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "app" / "reports"
PRETTY = lambda s: (s or "").replace("_", " ")  # noqa: E731
# Hausa wording: please have a native speaker review before wide use (same words as alerts/alerts.py).
HA_TYPE = {"killing": "kisa", "kidnapping": "garkuwa da mutane", "attack": "hari", "bombing": "tashin bam",
           "arson": "ƙone-ƙone", "gunfire": "harbe-harbe", "cattle_rustling": "satar shanu",
           "displacement": "gudun hijira", "military_op": "aikin soja", "report": "lamarin tsaro"}
COUNTRY = {"NER": "Niger", "MLI": "Mali", "BFA": "Burkina Faso", "TCD": "Chad", "BEN": "Benin", "CMR": "Cameroon",
           "GHA": "Ghana", "TGO": "Togo", "GMB": "Gambia", "SEN": "Senegal", "MRT": "Mauritania", "NGA": "Nigeria"}
MODEL_NAME = {"hawkes": "attack-spread model", "ml": "machine-learning model", "ensemble": "machine learning + attack-spread combined"}


def load_events():
    with open(DATA / "events.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["t"] = datetime.fromisoformat(r["date"])
        r["k"] = int(r["killed"] or 0)
        r["kd"] = int(r["kidnapped"] or 0)
    return rows


def window(rows, end, days):
    return [r for r in rows if end - timedelta(days=days) <= r["t"] <= end]


def delta(a, b):
    if b == 0:
        return "new" if a else "no change"
    d = (a - b) / b
    return f"{'up' if d > 0 else 'down'} {abs(d):.0%}" if abs(d) >= 0.05 else "about the same"


def main():
    rows = load_events()
    risk = json.loads((DATA / "risk.json").read_text(encoding="utf-8"))
    bt = json.loads((DATA / "backtest.json").read_text(encoding="utf-8"))
    end = max(r["t"] for r in rows)
    wk = window(rows, end, 7)
    prev = [r for r in rows if end - timedelta(days=14) <= r["t"] < end - timedelta(days=7)]
    kill, kid = sum(r["k"] for r in wk), sum(r["kd"] for r in wk)
    states = Counter(r["state"] for r in wk).most_common(6)
    types = Counter(PRETTY(r["attack_type"]) for r in wk).most_common()
    major = sorted([r for r in wk if r["k"] >= 5 or r["kd"] >= 10 or r["attack_type"] == "bombing"],
                   key=lambda r: -(r["k"] * 2 + r["kd"]))[:12]
    day = window(rows, end, 1)
    by_p = lambda h: sorted(risk["lgas"], key=lambda l: -l.get("prob", {}).get(str(h), 0))  # noqa: E731
    top = by_p(14)[:12]
    windows = [(1, "Today"), (3, "Next 3 days"), (7, "Next 7 days")]
    hz = {h["horizon_days"]: h for h in bt.get("horizons", [])}
    regions = risk.get("regions", [])[:8]
    t3 = by_p(3)[:3]
    ocf = DATA / "outcomes.json"
    oc = json.loads(ocf.read_text(encoding="utf-8")) if ocf.exists() else {"success": [], "captivity": [], "fallen": [], "summary": {}}
    week_ok = [x for x in oc["success"] if datetime.fromisoformat(x["date"]) >= end - timedelta(days=7)]
    place = lambda x: ", ".join(v for v in (x.get("village"), x.get("lga"), x.get("state")) if v) or COUNTRY.get(x.get("country"), "")  # noqa: E731
    hausa = [f"Rahoton tsaro na BADbandit, kwanaki 7 zuwa {end:%d/%m/%Y}:",
             f"an ba da rahoton hare-hare {len(wk)}, an kashe mutane {kill}, an yi garkuwa da mutane {kid} (bisa rahotanni, ba a tabbatar ba).",
             "Jihohin da abin ya fi shafa: " + (", ".join(f"{s_} ({n})" for s_, n in states[:4]) or "babu") + ".",
             "Wuraren da ake fargabar hari cikin kwanaki 3 masu zuwa: "
             + ", ".join(f"{l['lga']} ({l['state']}) {l['prob']['3']:.0%}" for l in t3) + ".",
             "Ƙiyasi ne, ba tabbaci ba. Rashin rahoto ba ya nufin babu haɗari. Idan akwai gaggawa ku kira 112."]
    rising = [l for l in risk["lgas"] if l["trend"] == "rising" and l["incidents_30d"] >= 2][:8]
    run = next(r for r in bt["runs"] if r["tau_days"] == bt["chosen_tau"])

    def tr(cells):
        return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"

    e = html.escape
    body = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BADbandit situation report {end:%d %b %Y}</title>
<style>body{{font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#1b1d21}}
h1{{font-size:22px;margin:0}}h2{{font-size:15px;text-transform:uppercase;letter-spacing:.6px;color:#555;border-bottom:2px solid #c62828;padding-bottom:3px;margin-top:26px}}
.sub{{color:#666}}.warn{{background:#fff4e5;border:1px solid #f0c987;padding:8px 10px;border-radius:6px;font-size:13px}}
.kpi{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}}.kpi div{{background:#f4f5f7;border-radius:6px;padding:10px}}.kpi b{{display:block;font-size:22px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}td,th{{border-bottom:1px solid #ddd;padding:5px 4px;text-align:left;vertical-align:top}}th{{color:#666;font-weight:600}}
@media print{{.noprint{{display:none}}body{{margin:0}}}}</style></head><body>
<h1>BADbandit situation report</h1>
<div class="sub">Nigeria and West Africa · 7 days to {end:%d %B %Y, %H:%M} · generated {datetime.now():%d %b %Y %H:%M}</div>
<p class="warn">Based on unverified social-media and news reports, merged so that one attack posted several times counts once.
Casualty figures are as stated in reports. Risk figures are estimates, not certainties; no reports does not mean safe.</p>
<p class="noprint"><a href="../index.html">← Back to map</a> · <a href="sitrep_latest.txt">Text version</a> · <a href="sitrep_latest_ha.txt">Hausa text</a> · <a href="javascript:print()">Print</a></p>
<h2>Summary</h2>
<div class="kpi"><div><b>{len(wk)}</b>attacks/events ({delta(len(wk), len(prev))} on previous week)</div>
<div><b>{kill}</b>killed (stated)</div><div><b>{kid}</b>kidnapped (stated)</div>
<div><b>{sum(1 for r in wk if r['verification'] != 'single report')}</b>reported more than once</div></div>
<p>Most affected states: {", ".join(f"{e(s)} ({n})" for s, n in states) or "none"}.<br>
Types: {", ".join(f"{e(t)} ({n})" for t, n in types) or "none"}.</p>
<h2>Last 24 hours</h2>
<p>{len(day)} attack(s) reported: {", ".join(f"{e(PRETTY(r['attack_type']))} in {e(', '.join(x for x in (r['lga'], r['state']) if x) or COUNTRY.get(r['country'], r['country']))}" for r in day[-8:]) or "none"}.</p>
<h2>Major incidents this week</h2>
<table><tr><th>Date</th><th>Where</th><th>What</th><th>Killed</th><th>Kidnapped</th><th>Reports</th></tr>
{"".join(tr([f"{r['t']:%d %b}", e(", ".join(x for x in (r['lga'], r['state']) if x)), e(PRETTY(r['attack_type'])), r['k'] or "", r['kd'] or "", f"{r['n_reports']} ({e(r['verification'])})"]) for r in major) or tr(["No major incidents reported", "", "", "", "", ""])}
</table>
<h2>Where risk is highest (next 14 days)</h2>
<table><tr><th>#</th><th>LGA</th><th>State</th><th>Risk</th><th>Chance of a reported attack</th><th>Events 7d / 30d</th><th>Trend</th></tr>
{"".join(tr([l['rank'], e(l['lga']), e(l['state']), e(l['level']), f"{l['prob_14d']:.0%}", f"{l['incidents_7d']} / {l['incidents_30d']}", e(l['trend'])]) for l in top)}
</table>
<h2>Most likely next: today, 3 days, 7 days</h2>
<table><tr>{"".join(f"<th>{t}</th>" for _, t in windows)}</tr>
{"".join("<tr>" + "".join(f"<td>{e(by_p(h)[i]['lga'])}, {e(by_p(h)[i]['state'])} <b>{by_p(h)[i]['prob'][str(h)]:.0%}</b></td>" for h, _ in windows) + "</tr>" for i in range(5))}
<tr>{"".join(f"<td class='sub'>Past checks: at least one of these 5 hit {hz[h]['at_least_one']:.0%} of the time ({e(MODEL_NAME.get(hz[h].get('chosen'), ''))})</td>" if h in hz else "<td></td>" for h, _ in windows)}</tr>
</table>
<h2>Outside Nigeria</h2>
<table><tr><th>Region</th><th>Country</th><th>Events 30d / 90d</th><th>Chance in 14 days</th></tr>
{"".join(tr([e(g['region']), e(COUNTRY.get(g['country'], g['country'])), f"{g['incidents_30d']} / {g['incidents_90d']}", f"{g['prob_14d']:.0%}"]) for g in regions) or tr(["No reports", "", "", ""])}
</table>
<p class="sub">Fewer reports reach us from outside Nigeria, so these chances are likely too low.</p>
<h2>Success stories this week</h2>
<table><tr><th>Date</th><th>Where</th><th>What</th><th>People rescued</th></tr>
{"".join(tr([x['date'][5:10], e(place(x)), e(x['label']), x.get('rescued') or ""]) for x in week_ok[:10]) or tr(["No success stories reported this week", "", "", ""])}
</table>
<h2>Still missing</h2>
<p>{oc['summary'].get('still_missing', {}).get('cases', 0)} kidnappings in the past year with no release reported in our sources.
Most recent: {"; ".join(f"{x['date'][:10]} {e(place(x))} ({x.get('taken') or 'number not stated'}, {x['days']} days)" for x in oc['captivity'][:5]) or "none"}.
<span class="sub">Many victims are freed without it being reported.</span></p>
<h2>In memory of fallen defenders</h2>
<p>{oc['summary'].get('fallen', {}).get('fallen_stated', 0)} soldiers, police and community guards reported killed defending communities in the data.
{"; ".join(f"{x['date'][:10]}: {x['fallen']} {e(x['unit'])} at {e(place(x))}" for x in oc['fallen'][:4])}.</p>
<h2>Rising</h2>
<p>{", ".join(f"{e(l['lga'])} ({e(l['state'])})" for l in rising) or "No LGA with a clear rise this month."}</p>
<h2>How reliable is this?</h2>
<p>Two models are trained on past attacks and tested on months they had not seen: an attack-spread model and a machine-learning model; each window uses the more accurate one or both combined.
Tested on the past 6 months, the 15 highest-risk LGAs caught {run['hit_rate_top_k']:.0%} of attacks reported in the next 14 days
(random choice: {run['random_top_k']:.0%}). The percentages above were checked against what happened in past weeks
(skill score {bt['calibration']['skill']:+.2f} over guessing the average). Coverage is uneven: areas with fewer reporters look safer than they are.</p>
<h2>Taƙaitawa da Hausa</h2>
<p>{e(" ".join(hausa))}</p>
<p class="sub">Hausa summary: please check the wording with a native speaker before sharing widely.</p>
</body></html>"""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sitrep_latest.html").write_text(body, encoding="utf-8")
    (OUT / f"sitrep_{end:%Y-%m-%d}.html").write_text(body, encoding="utf-8")
    txt = [f"BADbandit situation report, 7 days to {end:%d %b %Y}",
           f"{len(wk)} attacks ({delta(len(wk), len(prev))}), {kill} killed, {kid} kidnapped (as reported, unverified).",
           "Most affected: " + (", ".join(f"{s} ({n})" for s, n in states) or "none"),
           f"Last 24 hours: {len(day)} attack(s).",
           "Most likely in the next 3 days: " + ", ".join(f"{l['lga']} ({l['state']}) {l['prob']['3']:.0%}" for l in t3),
           "Highest risk next 2 weeks: " + ", ".join(f"{l['lga']} ({l['state']}) {l['prob_14d']:.0%}" for l in top[:6]),
           f"Success stories this week: {len(week_ok)}" + (f", {sum(x.get('rescued') or 0 for x in week_ok)} people reported rescued." if week_ok else "."),
           "Estimates only. No reports does not mean safe."]
    (OUT / "sitrep_latest.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    (OUT / "sitrep_latest_ha.txt").write_text("\n".join(hausa) + "\n", encoding="utf-8")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
