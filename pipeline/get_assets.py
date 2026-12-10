"""One-time downloads so the map works faster and with less internet afterwards.

    python3 pipeline/get_assets.py          # only what is missing
    python3 pipeline/get_assets.py --force  # download again

Writes:
  app/vendor/maplibre-gl.js, .css        the 3D map engine (otherwise loaded from the internet each time)
  data/boundaries/countries.geojson      West African country borders (geoBoundaries, simplified)
  data/boundaries/wa_regions.geojson     regions (ADM1) of the other West African countries, for regional risk

Run on a computer with internet. Each item is independent: if one fails the rest still run.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from netfetch import get  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VENDOR, BND = ROOT / "app" / "vendor", ROOT / "data" / "boundaries"
MAPLIBRE = "https://unpkg.com/maplibre-gl@5/dist/"
COUNTRIES = {"NGA": "Nigeria", "NER": "Niger", "MLI": "Mali", "BFA": "Burkina Faso", "BEN": "Benin", "TGO": "Togo",
             "GHA": "Ghana", "CIV": "Côte d'Ivoire", "LBR": "Liberia", "SLE": "Sierra Leone", "GIN": "Guinea",
             "GNB": "Guinea-Bissau", "SEN": "Senegal", "GMB": "Gambia", "MRT": "Mauritania", "CPV": "Cabo Verde",
             "CMR": "Cameroon", "TCD": "Chad"}
API = "https://www.geoboundaries.org/api/current/gbOpen/{iso}/{level}/"
FALLBACK = "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/gbOpen/{iso}/{level}/geoBoundaries-{iso}-{level}_simplified.geojson"


def coarsen(geom, nd=2):
    """Round coordinates and drop repeated points: country borders at map scale need ~1 km precision."""
    def ring(r):
        out = []
        for x, y in r:
            p = [round(x, nd), round(y, nd)]
            if not out or p != out[-1]:
                out.append(p)
        if len(out) >= 4 and out[0] != out[-1]:
            out.append(out[0])
        return out if len(out) >= 4 else None

    def poly(p):
        rs = [ring(r) for r in p]
        return [r for r in rs if r] if rs and rs[0] else None

    if geom["type"] == "Polygon":
        p = poly(geom["coordinates"])
        return {"type": "Polygon", "coordinates": p} if p else None
    ps = [q for q in (poly(p) for p in geom["coordinates"]) if q]
    return {"type": "MultiPolygon", "coordinates": ps} if ps else None


def fetch(iso, level):
    try:
        meta = json.loads(get(API.format(iso=iso, level=level), timeout=40))
        url = meta.get("simplifiedGeometryGeoJSON") or meta["gjDownloadURL"]
    except Exception:
        url = FALLBACK.format(iso=iso, level=level)
    return json.loads(get(url, timeout=120))


def get_country(iso):
    gj = fetch(iso, "ADM0")
    geoms = [coarsen(f["geometry"]) for f in gj["features"]]
    geoms = [g for g in geoms if g]
    if not geoms:
        raise RuntimeError("empty geometry")
    polys = [c for g in geoms for c in (g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])]
    return {"type": "Feature", "properties": {"iso": iso, "name": COUNTRIES[iso]},
            "geometry": {"type": "MultiPolygon", "coordinates": polys}}


def countries(force):
    out = BND / "countries.geojson"
    have = {}
    if out.exists() and not force:
        have = {f["properties"]["iso"]: f for f in json.loads(out.read_text(encoding="utf-8"))["features"]}
        if set(have) >= set(COUNTRIES):
            print("country borders: already downloaded")
            return
    BND.mkdir(parents=True, exist_ok=True)
    for iso in COUNTRIES:
        if iso in have:
            continue
        try:
            have[iso] = get_country(iso)
            print(f"  {COUNTRIES[iso]}: ok")
        except Exception as e:
            print(f"  {COUNTRIES[iso]}: could not download ({str(e)[:80]})")
    if have:
        feats = [have[i] for i in COUNTRIES if i in have]
        out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")), encoding="utf-8")
        print(f"country borders: {len(feats)} of {len(COUNTRIES)} saved to {out.relative_to(ROOT)}")


def maplibre(force):
    VENDOR.mkdir(parents=True, exist_ok=True)
    for name in ("maplibre-gl.js", "maplibre-gl.css"):
        f = VENDOR / name
        if f.exists() and f.stat().st_size > 1000 and not force:
            continue
        try:
            data = get(MAPLIBRE + name, timeout=120)
            if len(data) < 1000:
                raise RuntimeError("download too small")
            f.write_bytes(data)
            print(f"map engine: saved {name} ({len(data) // 1024} KB)")
        except Exception as e:
            print(f"map engine: could not download {name} ({str(e)[:80]}); the map will load it from the internet")


def regions(force):
    """ADM1 regions for every West African country except Nigeria (Nigeria has LGAs)."""
    out = BND / "wa_regions.geojson"
    have = {}
    if out.exists() and not force:
        for f in json.loads(out.read_text(encoding="utf-8"))["features"]:
            have.setdefault(f["properties"]["iso"], []).append(f)
    todo = [i for i in COUNTRIES if i != "NGA" and i not in have]
    if not todo:
        print("regions: already downloaded")
        return
    BND.mkdir(parents=True, exist_ok=True)
    for iso in todo:
        try:
            feats = []
            for f in fetch(iso, "ADM1")["features"]:
                g = coarsen(f["geometry"])
                if g:
                    feats.append({"type": "Feature", "geometry": g,
                                  "properties": {"iso": iso, "country": COUNTRIES[iso], "name": f["properties"].get("shapeName", "")}})
            have[iso] = feats
            print(f"  {COUNTRIES[iso]} regions: {len(feats)}")
        except Exception as e:
            print(f"  {COUNTRIES[iso]} regions: could not download ({str(e)[:80]})")
    feats = [f for i in COUNTRIES if i in have for f in have[i]]
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    print(f"regions: {len(feats)} saved to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    force = "--force" in sys.argv
    maplibre(force)
    countries(force)
    regions(force)
