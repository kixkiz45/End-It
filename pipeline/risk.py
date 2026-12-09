"""Per-LGA risk scores: a self-exciting (Hawkes-style) hotspot model.

Idea: violence clusters in space and time. Each past incident raises the risk
of its own LGA and, less, of nearby LGAs; that boost fades over time. The
score is a RELATIVE ranking of where attacks are more likely in the coming
weeks. It is not a certainty and not a prediction of a specific village/day.

    python3 pipeline/risk.py data/events.csv data/

Works on EVENTS (duplicate reports of one attack merged), so an attack that
was posted five times counts once.

Writes data/risk.json (scores per LGA + state) and data/backtest.json
(how well the ranking would have done on past data).
"""
import csv
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from geocode import PLACES, STATES  # noqa: E402

TYPE_WEIGHT = {"killing": 1.5, "bombing": 1.5, "kidnapping": 1.3, "attack": 1.2, "arson": 1.0,
               "gunfire": 1.0, "cattle_rustling": 0.8, "displacement": 0.8, "report": 0.5,
               "military_op": 0.4}
SPILL_KM = 35.0          # how far influence spreads to neighbouring LGAs
STATE_SHARE = 0.15       # state-only reports add a little risk to every LGA in that state
HORIZON_DAYS = 14        # backtest: does the ranking catch the next 14 days?
TOP_K = 15

REGION = {s: "North-West" for s in ("Zamfara", "Katsina", "Sokoto", "Kebbi", "Kaduna", "Kano", "Jigawa")}
REGION.update({s: "North-East" for s in ("Borno", "Yobe", "Adamawa", "Bauchi", "Gombe", "Taraba")})
REGION.update({s: "North-Central" for s in ("Niger", "Plateau", "Benue", "Kogi", "Kwara", "Nasarawa", "FCT")})
REGION.update({s: "South" for s in ("Lagos", "Ogun", "Oyo", "Osun", "Ondo", "Ekiti", "Edo", "Delta", "Bayelsa", "Rivers",
                                     "Akwa Ibom", "Cross River", "Abia", "Imo", "Anambra", "Enugu", "Ebonyi")})

LGAS = {}
for p in PLACES:
    if p["kind"] == "lga" and p["name"] not in LGAS:
        LGAS[p["name"]] = p
STATE_LGAS = defaultdict(list)
for n, p in LGAS.items():
    STATE_LGAS[p["state"]].append(n)


def km(a, b):
    r = math.radians
    dlat, dlon = r(b["lat"] - a["lat"]), r(b["lon"] - a["lon"])
    h = math.sin(dlat / 2) ** 2 + math.cos(r(a["lat"])) * math.cos(r(b["lat"])) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


NEIGH = {a: [(b, math.exp(-km(LGAS[a], LGAS[b]) / SPILL_KM)) for b in LGAS
             if b != a and km(LGAS[a], LGAS[b]) < 3 * SPILL_KM] for a in LGAS}


def load(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r["date"]:
                continue
            r["t"] = datetime.fromisoformat(r["date"])
            r["w"] = TYPE_WEIGHT.get(r["attack_type"], 0.5)
            if r["attack_type"] == "killing" and r["killed"]:
                r["w"] += min(math.log1p(float(r["killed"])), 3) * 0.3
            rows.append(r)
    return rows


def scores(rows, now, tau_days):
    s = defaultdict(float)
    for r in rows:
        if r["t"] >= now:
            continue
        decay = math.exp(-(now - r["t"]).total_seconds() / 86400 / tau_days) * r["w"]
        lga = r["lga"] if r["lga"] in LGAS else None
        if lga:
            s[lga] += decay
            for b, k in NEIGH[lga]:
                s[b] += decay * k * 0.5
        elif r["state"] in STATE_LGAS:
            share = decay * STATE_SHARE
            for b in STATE_LGAS[r["state"]]:
                s[b] += share
    return s


def backtest(rows, tau_days, weeks=26):
    """Rolling weekly cut-offs: rank LGAs with data before the cut-off, then see
    what share of the next HORIZON_DAYS' LGA-level incidents fell in the top K."""
    lga_rows = [r for r in rows if r["lga"] in LGAS]
    end = max(r["t"] for r in rows) - timedelta(days=HORIZON_DAYS)
    hits = total = base_hits = 0
    for w in range(weeks):
        cut = end - timedelta(weeks=w)
        future = [r["lga"] for r in lga_rows if cut <= r["t"] < cut + timedelta(days=HORIZON_DAYS)]
        if not future:
            continue
        ranked = sorted(scores(rows, cut, tau_days).items(), key=lambda kv: -kv[1])[:TOP_K]
        top = {k for k, _ in ranked}
        # baseline: the K LGAs with the most incidents ever (before cut-off)
        base = {k for k, _ in Counter(r["lga"] for r in lga_rows if r["t"] < cut).most_common(TOP_K)}
        hits += sum(l in top for l in future)
        base_hits += sum(l in base for l in future)
        total += len(future)
    return {"tau_days": tau_days, "future_incidents": total,
            "hit_rate_top_k": round(hits / total, 3) if total else None,
            "baseline_all_time_top_k": round(base_hits / total, 3) if total else None,
            "random_top_k": round(TOP_K / len(LGAS), 3)}


HORIZONS = (1, 2, 3, 7, 14)   # forecast windows offered in the app (days)
import ml_model  # noqa: E402  (same folder)


def horizon_check(rows, tau_days, horizon, k=5, days_back=180):
    """For one forecast window: of the k LGAs we would have flagged on each past
    day, how many actually had an attack reported within the window?"""
    lga_rows = [r for r in rows if r["lga"] in LGAS]
    end = max(r["t"] for r in rows) - timedelta(days=horizon)
    step = 1 if horizon <= 3 else 3
    flagged = hit = days = any_attack = 0
    for d in range(0, days_back, step):
        cut = end - timedelta(days=d)
        hitset = {r["lga"] for r in lga_rows if cut <= r["t"] < cut + timedelta(days=horizon)}
        top = [n for n, _ in sorted(scores(rows, cut, tau_days).items(), key=lambda kv: -kv[1])[:k]]
        flagged += len(top)
        hit += sum(n in hitset for n in top)
        any_attack += bool(set(top) & hitset)
        days += 1
    rand = 1 - (1 - (sum(1 for _ in hitset) / len(LGAS))) if LGAS else 0
    return {"horizon_days": horizon, "top_k": k, "checks": days,
            "precision": round(hit / flagged, 3) if flagged else None,          # share of flagged LGAs that were hit
            "at_least_one": round(any_attack / days, 3) if days else None}      # share of checks where >=1 flagged LGA was hit


def hotspots(rows, now, tau_days, cell=0.1, bandwidth_km=20.0):
    """Kernel density 'heat' surface: recency- and severity-weighted density of
    reports on a 0.1 degree (~11 km) grid. State-only reports are left out
    because their location is too vague."""
    pts = [(float(r["lat"]), float(r["lon"]),
            r["w"] * math.exp(-(now - r["t"]).total_seconds() / 86400 / tau_days))
           for r in rows if r["precision"] in ("lga", "town", "exact") and r["t"] < now]
    if not pts:
        return []
    reach = 3 * bandwidth_km / 111.0
    grid = defaultdict(float)
    for lat, lon, w in pts:
        for i in range(int((lat - reach) / cell), int((lat + reach) / cell) + 1):
            for j in range(int((lon - reach) / cell), int((lon + reach) / cell) + 1):
                c = {"lat": (i + .5) * cell, "lon": (j + .5) * cell}
                d = km(c, {"lat": lat, "lon": lon})
                if d < 3 * bandwidth_km:
                    grid[(i, j)] += w * math.exp(-0.5 * (d / bandwidth_km) ** 2)
    mx = max(grid.values())
    return [[round((i + .5) * cell, 3), round((j + .5) * cell, 3), round(v / mx, 3)]
            for (i, j), v in grid.items() if v / mx >= 0.04]


def calibrate(rows, tau_days, weeks=40, horizon=HORIZON_DAYS):
    """Turn raw scores into a plain probability: 'chance at least one attack is
    reported in this LGA in the next 14 days'. Fits a 2-parameter logistic
    curve on past weekly snapshots (Newton's method, stdlib only)."""
    lga_rows = [r for r in rows if r["lga"] in LGAS]
    end = max(r["t"] for r in rows) - timedelta(days=horizon)
    xs, ys = [], []
    for w in range(weeks):
        cut = end - timedelta(weeks=w)
        if cut < min(r["t"] for r in rows) + timedelta(days=60):
            break
        hit = {r["lga"] for r in lga_rows if cut <= r["t"] < cut + timedelta(days=horizon)}
        sc = scores(rows, cut, tau_days)
        for n in LGAS:
            xs.append(math.log1p(sc.get(n, 0.0)))
            ys.append(1.0 if n in hit else 0.0)
    a, b = math.log((sum(ys) + 1) / (len(ys) - sum(ys) + 1)), 0.0
    for _ in range(50):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = 1 / (1 + math.exp(-(a + b * x)))
            ga += y - p
            gb += (y - p) * x
            w = p * (1 - p)
            haa += w
            hab += w * x
            hbb += w * x * x
        det = haa * hbb - hab * hab
        if det <= 1e-12:
            break
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        a, b = a + da, b + db
        if abs(da) + abs(db) < 1e-8:
            break
    prob = lambda x: 1 / (1 + math.exp(-(a + b * x)))  # noqa: E731
    base = sum(ys) / len(ys)
    brier = sum((prob(x) - y) ** 2 for x, y in zip(xs, ys)) / len(ys)
    brier0 = sum((base - y) ** 2 for y in ys) / len(ys)
    # reliability table: predicted vs observed, in bins
    bins = []
    for lo, hi in ((0, .05), (.05, .15), (.15, .3), (.3, .5), (.5, 1.01)):
        sel = [(prob(x), y) for x, y in zip(xs, ys) if lo <= prob(x) < hi]
        if sel:
            bins.append({"predicted": f"{lo:.0%}-{min(hi, 1):.0%}", "n": len(sel),
                         "avg_predicted": round(sum(p for p, _ in sel) / len(sel), 3),
                         "observed": round(sum(y for _, y in sel) / len(sel), 3)})
    return {"a": a, "b": b, "base_rate": round(base, 4), "brier": round(brier, 4),
            "brier_no_skill": round(brier0, 4), "skill": round(1 - brier / brier0, 3) if brier0 else None,
            "reliability": bins, "samples": len(ys)}, prob


def region_risk(rows, now, tau):
    """Risk for regions outside Nigeria (Mali, Niger, Burkina Faso, Chad...).
    Too few reports there to train on, so the chance comes from a model trained on Nigerian
    *states* (same idea: recent attacks in the region -> chance of another), applied to each region."""
    def state_score(evs, cut):
        return sum(math.exp(-(cut - t).total_seconds() / 86400 / tau) * w for t, w in evs if t < cut)

    ng = defaultdict(list)
    for r in rows:
        if r.get("country", "NGA") in ("", "NGA") and r["state"] in STATES:
            ng[r["state"]].append((r["t"], r["w"]))
    t0, t1 = min(r["t"] for r in rows), max(r["t"] for r in rows)
    models = {}
    for h in HORIZONS:
        X, Y, W = [], [], []
        cut = t0 + timedelta(days=60)
        while cut <= t1 - timedelta(days=h):
            for st in STATES:
                evs = ng.get(st, [])
                X.append([math.log1p(state_score(evs, cut))])
                Y.append(1.0 if any(cut <= t < cut + timedelta(days=h) for t, _ in evs) else 0.0)
                W.append(1.0)
            cut += timedelta(days=7 if h > 3 else 3)
        models[h] = ml_model.fit(X, Y, W, cols=[0], l2=1.0)
    groups = defaultdict(list)
    for r in rows:
        if r.get("country", "NGA") not in ("", "NGA") and r["state"]:
            groups[(r["country"], r["state"])].append(r)
    out = []
    for (iso, reg), rs in groups.items():
        sc = math.log1p(state_score([(r["t"], r["w"]) for r in rs], now))
        pts = [r for r in rs if r.get("precision") in ("town", "village")] or rs
        prob = {str(h): round(ml_model.predict(models[h], [sc]), 3) for h in HORIZONS}
        acts = Counter(a for r in rs for a in (r.get("actors") or "").split("|") if a and a != "gunmen")
        last = max(r["t"] for r in rs)
        out.append({"country": iso, "region": reg, "lat": round(sum(float(r["lat"]) for r in pts) / len(pts), 3),
                    "lon": round(sum(float(r["lon"]) for r in pts) / len(pts), 3), "prob": prob,
                    "prob_7d": prob["7"], "prob_14d": prob["14"], "level": level(prob["14"]),
                    "incidents_7d": sum(1 for r in rs if r["t"] >= now - timedelta(days=7)),
                    "incidents_30d": sum(1 for r in rs if r["t"] >= now - timedelta(days=30)),
                    "trend": "rising" if sum(1 for r in rs if r["t"] >= now - timedelta(days=30)) > sum(1 for r in rs if now - timedelta(days=60) <= r["t"] < now - timedelta(days=30))
                    else "falling" if sum(1 for r in rs if r["t"] >= now - timedelta(days=30)) < sum(1 for r in rs if now - timedelta(days=60) <= r["t"] < now - timedelta(days=30)) else "flat",
                    "incidents_90d": sum(1 for r in rs if r["t"] >= now - timedelta(days=90)),
                    "incidents_total": len(rs), "main_group": acts.most_common(1)[0][0] if acts else None,
                    "last_incident": last.isoformat()})
    countries = Counter(r["country"] for r in rows if r.get("country", "NGA") not in ("", "NGA"))
    vague = Counter(r["country"] for r in rows if r.get("country", "NGA") not in ("", "NGA") and not r["state"])
    return sorted(out, key=lambda x: -x["prob"]["14"]), {c: {"events": n, "region_unknown": vague.get(c, 0)}
                                                        for c, n in countries.items()}


# Levels come from the calibrated chance of a reported attack in the next 14 days
# (the average LGA is around 2%), so "very high" means the same thing every week.
LEVEL_CUTS = (("very high", 0.40), ("high", 0.20), ("elevated", 0.08))


def level(prob14):
    return next((name for name, cut in LEVEL_CUTS if prob14 >= cut), "low")


def main(inc_path, out_dir):
    rows = load(inc_path)
    tests = [backtest(rows, t) for t in (14, 30, 60, 90, 180)]
    best = max(tests, key=lambda b: b["hit_rate_top_k"] or 0)
    tau = best["tau_days"]
    now = max(r["t"] for r in rows) + timedelta(seconds=1)
    s = scores(rows, now, tau)
    cal, prob = calibrate(rows, tau)
    # machine-learning model vs the Hawkes score, per forecast window (trained on old data, tested on the last 6 months)
    idx = ml_model.Index(rows, LGAS, NEIGH, STATE_LGAS)
    feats_now = idx.features(now)
    hz_checks, probs, importance = [], {}, None
    for h in HORIZONS:
        ev = ml_model.evaluate(idx, h)
        final = ml_model.train_final(idx, h)
        chosen = ev["chosen"]
        best = ev["models"][chosen]
        hz_checks.append({"horizon_days": h, "top_k": ev["top_k"], "checks": best["checks"], "precision": best["precision"],
                          "at_least_one": best["at_least_one"], "skill": best["skill"], "base_rate": ev["base_rate"],
                          "chosen": chosen, "models": ev["models"], "test_days": ev["test_days"]})
        for n, x in feats_now.items():
            ph, pm = ml_model.predict(final["hawkes"], x), ml_model.predict(final["ml"], x)
            probs.setdefault(n, {})[str(h)] = round({"hawkes": ph, "ml": pm, "ensemble": (ph + pm) / 2}[chosen], 3)
        if h == 14:
            importance = ml_model.importance(final["ml"])
    P = lambda n, h: probs.get(n, {}).get(str(h), 0.0)  # noqa: E731
    recent = [r for r in rows if r["t"] >= now - timedelta(days=120)]

    def main_group(lga):
        c = Counter(a for r in recent if r["lga"] == lga for a in (r["actors"] or "").split("|") if a and a != "gunmen")
        return c.most_common(1)[0][0] if c else None

    def count(lga, days):  # events (merged reports)
        return sum(1 for r in rows if r["lga"] == lga and r["t"] >= now - timedelta(days=days))

    ordered = sorted(LGAS, key=lambda n: -s.get(n, 0))
    mx = max(s.values()) if s else 1
    out = []
    for i, n in enumerate(ordered):
        last = max((r["t"] for r in rows if r["lga"] == n), default=None)
        c30, prev30 = count(n, 30), count(n, 60) - count(n, 30)
        out.append({"lga": n, "state": LGAS[n]["state"], "lat": LGAS[n]["lat"], "lon": LGAS[n]["lon"],
                    "score": round(100 * s.get(n, 0) / mx, 1), "rank": i + 1,
                    "prob_14d": P(n, 14), "prob_7d": P(n, 7), "prob": {str(h): P(n, h) for h in HORIZONS},
                    "region": REGION.get(LGAS[n]["state"], "Other"), "main_group": main_group(n), "level": level(P(n, 14)),
                    "incidents_7d": count(n, 7), "incidents_30d": c30, "incidents_90d": count(n, 90),
                    "incidents_total": sum(1 for r in rows if r["lga"] == n),
                    "trend": "rising" if c30 > prev30 else "falling" if c30 < prev30 else "flat",
                    "last_incident": last.isoformat() if last else None})
    st = defaultdict(float)
    for r in rows:
        st[r["state"]] += math.exp(-(now - r["t"]).total_seconds() / 86400 / tau) * r["w"]
    smx = max(st.values())
    states = sorted(({"state": k, "score": round(100 * v / smx, 1), "lat": STATES[k]["lat"], "lon": STATES[k]["lon"],
                      "incidents_30d": sum(1 for r in rows if r["state"] == k and r["t"] >= now - timedelta(days=30))}
                     for k, v in st.items() if k in STATES), key=lambda x: -x["score"])
    regions, countries = region_risk(rows, now, tau)
    risk = {"generated_from_data_up_to": now.isoformat(timespec="minutes"), "model": "hawkes + machine learning",
            "model_by_window": {str(c["horizon_days"]): c["chosen"] for c in hz_checks}, "ml_signals": importance,
            "regions": regions, "countries": countries,
            "decay_days": tau, "spillover_km": SPILL_KM, "lgas": out, "states": states,
            "hotspots": {"cell_deg": 0.1, "bandwidth_km": 20, "cells": hotspots(rows, now, tau)},
            "level_cuts": dict(LEVEL_CUTS), "disclaimer": "Relative risk from unverified social-media reports. Not a certainty. "
                          "Absence of reports does not mean an area is safe."}
    Path(out_dir, "risk.json").write_text(json.dumps(risk, indent=1), encoding="utf-8")
    Path(out_dir, "backtest.json").write_text(json.dumps({"chosen_tau": tau, "top_k": TOP_K,
                                                          "horizon_days": HORIZON_DAYS, "runs": tests,
                                                          "calibration": cal,
                                                          "horizons": hz_checks}, indent=1))
    print("Forecast windows:", json.dumps(hz_checks))
    print("Calibration:", json.dumps({k: cal[k] for k in ("base_rate", "brier", "brier_no_skill", "skill")}),
          json.dumps(cal["reliability"]))
    print(json.dumps(tests, indent=1))
    print("Top 10 now:", [(o["lga"], o["state"], o["score"]) for o in out[:10]])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
