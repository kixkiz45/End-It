"""Download official LGA (ADM2) and state (ADM1) boundaries for Nigeria from
geoBoundaries (open licence) and match them to our gazetteer.

    python3 pipeline/get_boundaries.py

Run once on a computer with internet. Writes:
  data/boundaries/lga.geojson     774 LGA polygons, with state and our LGA name
  data/boundaries/states.geojson  37 state polygons
  data/gazetteer/lgas_auto.csv    every LGA's true centre, which the geocoder uses
                                  to place reports more accurately and to recognise
                                  LGAs that the hand-made list is missing
"""
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from netfetch import get  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "boundaries"
GAZ = ROOT / "data" / "gazetteer"
API = "https://www.geoboundaries.org/api/current/gbOpen/NGA/{level}/"
FALLBACK = "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/gbOpen/NGA/{level}/geoBoundaries-NGA-{level}_simplified.geojson"
STATE_FIX = {"federal capital territory": "FCT", "abuja": "FCT", "nassarawa": "Nasarawa", "akwa lbom": "Akwa Ibom"}


def download(level):
    try:
        meta = json.loads(get(API.format(level=level), timeout=60))
        url = meta.get("simplifiedGeometryGeoJSON") or meta["gjDownloadURL"]
    except Exception as e:
        print(f"  geoBoundaries API unavailable ({e}); trying the GitHub copy")
        url = FALLBACK.format(level=level)
    print(f"  downloading {level} ...")
    return json.loads(get(url))


def rings(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def ring_area_centroid(ring):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        f = x0 * y1 - x1 * y0
        a += f
        cx += (x0 + x1) * f
        cy += (y0 + y1) * f
    if abs(a) < 1e-12:
        xs, ys = zip(*ring)
        return 0.0, sum(xs) / len(xs), sum(ys) / len(ys)
    return abs(a) / 2, cx / (3 * a), cy / (3 * a)


def centroid(geom):
    best = max((ring_area_centroid(p[0]) for p in rings(geom)), key=lambda t: t[0])
    return best[2], best[1]   # lat, lon


def inside(lat, lon, geom):
    for poly in rings(geom):
        hit = False
        for ring in poly:   # outer ring toggles in, holes toggle out
            for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
                if (y0 > lat) != (y1 > lat) and lon < (x1 - x0) * (lat - y0) / ((y1 - y0) or 1e-12) + x0:
                    hit = not hit
        if hit:
            return True
    return False


def norm(s):
    return re.sub(r"[^a-z]", "", (s or "").lower().replace("north", "n").replace("south", "s")
                  .replace("east", "e").replace("west", "w").replace("central", "c"))


def shrink(geom, nd=3):
    def r(c):
        return [r(x) for x in c] if isinstance(c[0], list) else [round(c[0], nd), round(c[1], nd)]
    return {"type": geom["type"], "coordinates": r(geom["coordinates"])}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    adm1, adm2 = download("ADM1"), download("ADM2")
    states = []
    for f in adm1["features"]:
        n = f["properties"].get("shapeName", "")
        n = STATE_FIX.get(n.lower().replace(" state", "").strip(), n.replace(" State", "").strip())
        states.append({"name": n, "geom": f["geometry"]})
    # our gazetteer (hand-made LGA list with names as reports spell them)
    gaz = []
    with open(GAZ / "places.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["kind"] == "lga":
                keys = {norm(r["name"])} | {norm(a) for a in r["aliases"].split("|") if a}
                gaz.append({**r, "keys": keys, "lat": float(r["lat"]), "lon": float(r["lon"])})

    lgas, used = [], set()
    for f in adm2["features"]:
        gb = f["properties"].get("shapeName", "")
        lat, lon = centroid(f["geometry"])
        st = next((s["name"] for s in states if inside(lat, lon, s["geom"])), None)
        lgas.append({"gb": gb, "state": st, "lat": lat, "lon": lon, "geom": f["geometry"], "name": None})
    # 1) same name in the same state
    for l in lgas:
        k = norm(l["gb"])
        g = next((g for g in gaz if g["state"] == l["state"] and k in g["keys"] and g["name"] not in used), None)
        if g:
            l["name"], l["state"] = g["name"], g["state"]
            used.add(g["name"])
    # 2) our approximate point falls inside an unmatched polygon
    for g in gaz:
        if g["name"] in used:
            continue
        l = next((l for l in lgas if l["name"] is None and inside(g["lat"], g["lon"], l["geom"])), None)
        if l:
            l["name"], l["state"] = g["name"], g["state"]
            used.add(g["name"])

    feats = []
    with open(GAZ / "lgas_auto.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "state", "kind", "lat", "lon", "aliases", "matched"])
        for l in lgas:
            name = l["name"] or l["gb"]
            w.writerow([name, l["state"] or "", "lga", round(l["lat"], 4), round(l["lon"], 4),
                        l["gb"] if l["gb"] != name else "", "yes" if l["name"] else "no"])
            feats.append({"type": "Feature", "geometry": shrink(l["geom"]),
                          "properties": {"lga": name, "state": l["state"], "official_name": l["gb"]}})
    (OUT / "lga.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    (OUT / "states.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": shrink(s["geom"]), "properties": {"state": s["name"]}} for s in states]}), encoding="utf-8")
    miss = [g["name"] for g in gaz if g["name"] not in used]
    print(f"{len(lgas)} LGA polygons, {len(used)} matched to our list, {len(states)} states -> {OUT}")
    if miss:
        print("Not matched (check spelling in data/gazetteer/places.csv):", ", ".join(miss))


if __name__ == "__main__":
    main()
