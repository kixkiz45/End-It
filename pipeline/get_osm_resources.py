"""Pull public OpenStreetMap points useful in an emergency (police, military
posts, hospitals/clinics, water points) for northern and central Nigeria into
the PRIVATE resource layer.

    python3 pipeline/get_osm_resources.py

These points are public on OpenStreetMap, but a ready-made map of them next to
attack data could still help attackers, so they only go into the trusted build.
OSM coverage in rural areas is patchy: add verified local points (safe places,
hiding spots, sanctuaries) by hand in private/resources.geojson.
"""
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from netfetch import get  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "private" / "resources_osm.geojson"
OVERPASS = "https://overpass-api.de/api/interpreter"
BBOX = "6.4,2.6,14.0,14.7"   # south, west, north, east: Nigeria's middle belt and north
KINDS = {
    "police": ['nwr["amenity"="police"]'],
    "military": ['nwr["military"~"barracks|base|checkpoint"]', 'nwr["landuse"="military"]'],
    "clinic": ['nwr["amenity"~"hospital|clinic|doctors"]', 'nwr["healthcare"~"hospital|clinic|centre"]'],
    "water": ['nwr["amenity"="drinking_water"]', 'nwr["man_made"="water_well"]', 'nwr["man_made"="water_tap"]'],
    "sanctuary": ['nwr["amenity"="place_of_worship"]["name"]'],
    "shelter": ['nwr["social_facility"="shelter"]', 'nwr["amenity"="refugee_site"]'],
}


def fetch(kind, selectors):
    q = f"[out:json][timeout:240];({''.join(f'{s}({BBOX});' for s in selectors)});out center tags;"
    data = json.loads(get(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(), timeout=300))
    feats = []
    for e in data.get("elements", []):
        lat = e.get("lat") or e.get("center", {}).get("lat")
        lon = e.get("lon") or e.get("center", {}).get("lon")
        if lat is None:
            continue
        t = e.get("tags", {})
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]},
                      "properties": {"name": t.get("name") or t.get("name:en") or kind.title(), "kind": kind,
                                     "source": "OpenStreetMap", "osm": f'{e["type"]}/{e["id"]}',
                                     "notes": "From OpenStreetMap, not verified"}})
    return feats


def main():
    OUT.parent.mkdir(exist_ok=True)
    feats = []
    for kind, sel in KINDS.items():
        try:
            got = fetch(kind, sel)
            print(f"  {kind}: {len(got)}")
            feats += got
        except Exception as e:
            print(f"  {kind}: failed ({e})")
    OUT.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    print(f"{len(feats)} points -> {OUT}")


if __name__ == "__main__":
    main()
