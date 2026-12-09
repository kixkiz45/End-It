"""Bundle data for the map so it opens straight from disk (no server needed).

    python3 pipeline/export_web.py            -> app/data.js           (public: incidents + risk)
    python3 pipeline/export_web.py --trusted  -> private/trusted_app/  (adds sensitive resource layers)

The public build NEVER contains private/resources.geojson. Only share the
trusted build with vetted people (police, community security leads).
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, APP, PRIV = ROOT / "data", ROOT / "app", ROOT / "private"


def bundle(trusted):
    inc = json.loads((DATA / "events.geojson").read_text(encoding="utf-8"))   # merged events
    risk = json.loads((DATA / "risk.json").read_text(encoding="utf-8"))
    summary = json.loads((DATA / "summary.json").read_text(encoding="utf-8"))
    backtest = json.loads((DATA / "backtest.json").read_text(encoding="utf-8"))
    bnd = DATA / "boundaries"
    oc = DATA / "outcomes.json"
    outcomes = json.loads(oc.read_text(encoding="utf-8")) if oc.exists() else None
    payload = {"incidents": inc, "risk": risk, "summary": summary, "backtest": backtest, "outcomes": outcomes,
               "trusted": trusted, "resources": None,
               "boundaries": {k: json.loads((bnd / f"{k}.geojson").read_text(encoding="utf-8"))
                              for k in ("lga", "states", "countries", "wa_regions") if (bnd / f"{k}.geojson").exists()} or None}
    if trusted:
        # verified points you add by hand + public OpenStreetMap points (get_osm_resources.py)
        feats = []
        for name in ("resources.geojson", "resources_osm.geojson"):
            f = PRIV / name
            if f.exists():
                feats += json.loads(f.read_text(encoding="utf-8"))["features"]
        payload["resources"] = {"type": "FeatureCollection", "features": feats} if feats else None
    return "window.BB_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n"


if __name__ == "__main__":
    trusted = "--trusted" in sys.argv
    if trusted:
        out = PRIV / "trusted_app"
        out.mkdir(parents=True, exist_ok=True)
        # copy the whole app (map, classic map, EndIt chat, reports, vendor files) except the public data
        shutil.copytree(APP, out, dirs_exist_ok=True, ignore=shutil.ignore_patterns("data.js"))
    else:
        out = APP
    (out / "data.js").write_text(bundle(trusted), encoding="utf-8")
    print("wrote", out / "data.js", "(trusted)" if trusted else "(public)")
