"""Merge reports that describe the same attack into one event.

The same attack is often posted several times (first alert, video, casualty
update, a news story). Counting each post separately inflates the numbers and
the risk scores. Two reports are treated as the same event when they are:
  - within 72 hours of each other, and
  - in the same country and LGA (or the same state, when one of them names only the state), and
  - about the same kind of attack, and
  - similar in wording, or name the same village, or give the same casualty count.

    python3 pipeline/events.py data/incidents.csv data/

Reports that name only a country are merged only when their wording is near-identical.

Writes data/events.csv and data/events.geojson, and adds event_id to incidents.csv.
"""
import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

WINDOW = timedelta(hours=72)
PREC_RANK = {"exact": 4, "town": 3, "lga": 2, "state": 1, "region": 1, "country": 0}
SEVERITY = ["bombing", "killing", "kidnapping", "attack", "arson", "gunfire", "cattle_rustling",
            "displacement", "military_op", "report"]
FAMILY = {"bombing": "violent", "killing": "violent", "attack": "violent", "gunfire": "violent", "arson": "violent",
          "kidnapping": "violent", "cattle_rustling": "violent", "displacement": "violent",
          "military_op": "military", "report": "any"}
STOP = set("the a an of in on at to and for by with was were is are has have been this that from as it its dey "
           "don una im he she they them their there last night today yesterday morning state lga local government "
           "area village community people".split())


def words(t):
    return {w for w in re.findall(r"[a-z]{3,}", (t or "").lower()) if w not in STOP}


def similar(a, b):
    wa, wb = a["_w"], b["_w"]
    if not wa or not wb:
        return False
    j = len(wa & wb) / len(wa | wb)
    return j >= 0.18


def very_similar(a, b):
    wa, wb = a["_w"], b["_w"]
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.35 and len(wa & wb) >= 6


def country_only(r):
    return r.get("precision") == "country"


def same_place(a, b):
    ca, cb = a.get("country"), b.get("country")
    if ca and cb and ca != cb:
        return False
    if country_only(a) or country_only(b):
        return bool(ca) and ca == cb
    if a["lga"] and b["lga"]:
        return a["lga"] == b["lga"]
    return bool(a["state"]) and a["state"] == b["state"]


def compatible(a, b):
    fa, fb = FAMILY.get(a["attack_type"], "any"), FAMILY.get(b["attack_type"], "any")
    return "any" in (fa, fb) or fa == fb


def linked(a, b):
    if abs(a["_t"] - b["_t"]) > WINDOW or not same_place(a, b) or not compatible(a, b):
        return False
    # a report naming only a country is too vague: merge only near-identical wording
    if country_only(a) or country_only(b):
        return very_similar(a, b)
    va = set(filter(None, (a["villages"] or "").split("|")))
    vb = set(filter(None, (b["villages"] or "").split("|")))
    if va & vb:
        return True
    for k in ("killed", "kidnapped"):
        if a[k] and a[k] == b[k] and int(a[k]) >= 3:
            return True
    # vague (state-only) reports need stronger wording overlap to be merged
    if not (a["lga"] and b["lga"]):
        return similar(a, b) and len(a["_w"] & b["_w"]) >= 4
    return similar(a, b)


def cluster(rows):
    rows.sort(key=lambda r: r["_t"])
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(rows):
        j = i + 1
        while j < len(rows) and rows[j]["_t"] - a["_t"] <= WINDOW:
            if linked(a, rows[j]):
                parent[find(j)] = find(i)
            j += 1
    groups = {}
    for i in range(len(rows)):
        groups.setdefault(find(i), []).append(rows[i])
    return list(groups.values())


def summarise(n, group):
    best = max(group, key=lambda r: (PREC_RANK.get(r["precision"], 0), len(r["text"])))
    types = {r["attack_type"] for r in group}
    sources = sorted({r["source"] for r in group})
    num = lambda k: max((int(r[k]) for r in group if r[k]), default=None)  # noqa: E731
    return {
        "event_id": f"E{n:05d}",
        "date": min(r["date"] for r in group), "last_report": max(r["date"] for r in group),
        "attack_type": next(t for t in SEVERITY if t in types),
        "actors": "|".join(sorted({a for r in group for a in (r["actors"] or "").split("|") if a})),
        "killed": num("killed"), "kidnapped": num("kidnapped"),
        "country": best.get("country") or next((r.get("country") for r in group if r.get("country")), ""),
        "state": best["state"], "lga": best["lga"], "places": best["places"],
        "villages": "|".join(sorted({v for r in group for v in (r["villages"] or "").split("|") if v})),
        "lat": best["lat"], "lon": best["lon"], "precision": best["precision"],
        "n_reports": len(group), "n_sources": len(sources), "sources": "|".join(sources),
        "verification": "corroborated" if len(sources) >= 2 else ("repeated" if len(group) >= 2 else "single report"),
        "urls": "|".join(sorted({r.get("url") for r in group if r.get("url")}))[:2000],
        "report_ids": "|".join(r["id"] for r in group),
        "text": best["text"],
    }


FIELDS = ["event_id", "date", "last_report", "attack_type", "actors", "killed", "kidnapped", "country", "state",
          "lga", "places", "villages", "lat", "lon", "precision", "n_reports", "n_sources", "sources", "verification",
          "urls", "report_ids", "text"]


def main(inc_path, out_dir):
    with open(inc_path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["_t"] = datetime.fromisoformat(r["date"])
        r["_w"] = words(r["text"])
    groups = cluster(rows)
    groups.sort(key=lambda g: min(r["date"] for r in g))
    events, ev_of = [], {}
    for n, g in enumerate(groups, 1):
        e = summarise(n, g)
        events.append(e)
        for r in g:
            ev_of[r["id"]] = e["event_id"]
    out = Path(out_dir)
    with open(out / "events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(events)
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [float(e["lon"]), float(e["lat"])]},
              "properties": {k: e[k] for k in FIELDS if k not in ("lat", "lon", "report_ids")}} for e in events]
    (out / "events.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False),
                                        encoding="utf-8")
    fields = [k for k in rows[0] if not k.startswith("_")]
    if "event_id" not in fields:
        fields.append("event_id")
    with open(inc_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            r["event_id"] = ev_of[r["id"]]
            w.writerow(r)
    merged = sum(1 for e in events if e["n_reports"] > 1)
    print(f"{len(rows)} reports -> {len(events)} events ({merged} events had several reports)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
