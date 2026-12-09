"""Turn parsed posts into a clean incident table.

    python3 pipeline/build_dataset.py data/posts.json data/

Writes:
  data/incidents.csv      one row per geolocated security report
  data/incidents.geojson  same, as map points
  data/unlocated.csv      security reports with no place we could resolve
  data/summary.json       counts for the README / dashboard
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify import classify, primary_type  # noqa: E402
from geocode import country_of_point, geocode  # noqa: E402

FIELDS = ["id", "date", "source", "url", "attack_type", "types", "actors", "killed", "kidnapped",
          "country", "state", "lga", "places", "villages", "lat", "lon", "precision", "text"]


def build(posts):
    incidents, unlocated, cats = [], [], Counter()
    for p in posts:
        c = classify(p.get("text"))
        cats[c["category"]] += 1
        structured = p.get("source") == "acled" or (p.get("llm") or {}).get("is_incident")
        if c["category"] != "security" and not structured:
            continue
        hint = " ".join(f"{v} {k}" for k, v in (("LGA", p.get("hint_lga")), ("State", p.get("hint_state"))) if v)
        g = geocode(p["text"] + ("\n" + hint if hint else ""))
        if p.get("hint_lat") is not None:   # source gave exact coordinates (e.g. ACLED)
            g["point"] = {"lat": p["hint_lat"], "lon": p["hint_lon"], "precision": "exact"}
            g["state"] = g["state"] or p.get("hint_state")
            g["lga"] = g["lga"] or p.get("hint_lga")
            g["country"] = p.get("hint_country") or g.get("country") or country_of_point(p["hint_lat"], p["hint_lon"])
        llm = p.get("llm") or {}
        if llm.get("attack_type"):
            c["types"] = [llm["attack_type"]] + [t for t in c["types"] if t != llm["attack_type"]]
            c["actors"] = c["actors"] or llm.get("actors", [])
            c["killed"] = llm.get("killed") if llm.get("killed") is not None else c["killed"]
            c["kidnapped"] = llm.get("kidnapped") if llm.get("kidnapped") is not None else c["kidnapped"]
        row = {
            "id": f'{p.get("source","")}#{p["id"]}',
            "date": p["date"],
            "source": p.get("source", ""),
            "url": p.get("url") or "",
            "attack_type": primary_type(c),
            "types": "|".join(c["types"]),
            "actors": "|".join(c["actors"]),
            "killed": c["killed"],
            "kidnapped": c["kidnapped"],
            "country": g.get("country") or p.get("hint_country") or "",
            "state": g["state"],
            "lga": g["lga"],
            "places": "|".join(g["places"]),
            "villages": "|".join(g["villages"]),
            "lat": g["point"]["lat"] if g["point"] else None,
            "lon": g["point"]["lon"] if g["point"] else None,
            "precision": g["point"]["precision"] if g["point"] else None,
            "text": p["text"],
        }
        (incidents if g["point"] else unlocated).append(row)
    return incidents, unlocated, cats


def write(incidents, unlocated, cats, out):
    out = Path(out)
    for name, rows in (("incidents.csv", incidents), ("unlocated.csv", unlocated)):
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, FIELDS)
            w.writeheader()
            w.writerows(rows)
    feats = [{"type": "Feature",
              "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
              "properties": {k: r[k] for k in FIELDS if k not in ("lat", "lon")}} for r in incidents]
    (out / "incidents.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                                                      ensure_ascii=False), encoding="utf-8")
    summary = {
        "posts_by_category": dict(cats),
        "security_reports": len(incidents) + len(unlocated),
        "located": len(incidents),
        "located_by_precision": dict(Counter(r["precision"] for r in incidents)),
        "by_country": dict(Counter(r["country"] or "unknown" for r in incidents).most_common()),
        "by_state": dict(Counter(r["state"] for r in incidents).most_common()),
        "by_type": dict(Counter(r["attack_type"] for r in incidents).most_common()),
        "date_range": [min(r["date"] for r in incidents), max(r["date"] for r in incidents)] if incidents else None,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


if __name__ == "__main__":
    posts = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    extra = Path(sys.argv[2]) / "external_reports.json"   # filled by agents/news_agent.py
    if extra.exists():
        try:
            posts += json.loads(extra.read_text(encoding="utf-8"))
        except ValueError as e:   # a damaged file must not stop the map from updating
            print(f"warning: skipped {extra.name} ({e}); fix or delete it", file=sys.stderr)
    print(json.dumps(write(*build(posts), sys.argv[2]), indent=1))
