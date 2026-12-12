"""Community reports: villagers report an attack from the map; nothing appears on the map until
someone you trust approves it on the review page (http://localhost:8765/review.html, this computer only).

Pending and rejected reports stay in private/community_reports.json (they may hold a phone number).
Approved reports are copied, without the contact, into data/external_reports.json, so the next
update puts them on the map like any other source.
"""
import json
import secrets
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "private" / "community_reports.json"
EXTERNAL = ROOT / "data" / "external_reports.json"
TYPES = {"attack", "killing", "kidnapping", "arson", "cattle_rustling", "gunfire", "bombing", "displacement",
         "rescue", "sighting"}
TYPE_WORDS = {"attack": "Attack", "killing": "People killed", "kidnapping": "Kidnapping", "arson": "Houses burnt by attackers (arson)",
              "cattle_rustling": "Cattle rustling", "gunfire": "Gunfire heard, gunmen shooting", "bombing": "Explosion / bomb",
              "displacement": "People fleeing", "rescue": "Kidnap victims rescued or freed", "sighting": "Armed gunmen seen moving"}
LOCK = threading.Lock()


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
    except ValueError:
        return default


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _clean(v, n):
    return " ".join(str(v or "").split())[:n]


def _num(v):
    try:
        n = int(v)
        return n if 0 <= n <= 5000 else None
    except (TypeError, ValueError):
        return None


def submit(data):
    """Validate and store a report as pending. Returns (ok, message or id)."""
    typ = data.get("type")
    if typ not in TYPES:
        return False, "Choose what happened."
    place = _clean(data.get("place"), 120)
    lat, lon = data.get("lat"), data.get("lon")
    try:
        lat, lon = (float(lat), float(lon)) if lat not in (None, "") and lon not in (None, "") else (None, None)
        if lat is not None and not (-5 <= lat <= 30 and -25 <= lon <= 30):
            lat = lon = None
    except (TypeError, ValueError):
        lat = lon = None
    if not place and lat is None:
        return False, "Say where it happened (village, LGA, state) or pick the place on the map."
    text = _clean(data.get("text"), 1500)
    when = _clean(data.get("when"), 25)
    try:
        when_dt = datetime.fromisoformat(when) if when else datetime.now()
    except ValueError:
        when_dt = datetime.now()
    if when_dt > datetime.now():
        when_dt = datetime.now()
    rep = {"id": "C" + secrets.token_hex(4), "status": "pending", "received": datetime.now().isoformat(timespec="seconds"),
           "type": typ, "when": when_dt.isoformat(timespec="minutes"), "place": place, "lga": _clean(data.get("lga"), 60),
           "state": _clean(data.get("state"), 40), "lat": lat, "lon": lon, "killed": _num(data.get("killed")),
           "kidnapped": _num(data.get("kidnapped")), "text": text, "contact": _clean(data.get("contact"), 40),
           "lang": _clean(data.get("lang"), 5)}
    with LOCK:
        items = _load(STORE, [])
        if sum(1 for i in items if i["status"] == "pending") >= 500:
            return False, "Too many reports waiting for review. Please try again later."
        items.append(rep)
        _save(STORE, items)
    return True, rep["id"]


def listing(status=None):
    items = _load(STORE, [])
    return [i for i in items if not status or i["status"] == status][::-1]


def as_post(r):
    """The approved report in the same shape as news reports, without the contact."""
    bits = [TYPE_WORDS.get(r["type"], r["type"]), f"reported by a community member at {r['place']}" if r["place"] else
            "reported by a community member"]
    if r.get("killed"):
        bits.append(f"{r['killed']} people were killed")
    if r.get("kidnapped"):
        bits.append(f"{r['kidnapped']} people were kidnapped")
    text = ". ".join(bits) + (f". {r['text']}" if r.get("text") else "")
    post = {"id": f"community:{r['id']}", "date": r["when"] + ":00" if len(r["when"]) == 16 else r["when"],
            "text": text, "source": "community", "url": None}
    if r.get("lga"):
        post["hint_lga"] = r["lga"]
    if r.get("state"):
        post["hint_state"] = r["state"]
    if r.get("lat") is not None:
        post["hint_lat"], post["hint_lon"] = r["lat"], r["lon"]
    return post


def get(rid):
    return next((i for i in _load(STORE, []) if i["id"] == rid), None)


def decide(rid, approve, edits=None):
    """Approve or reject. Edits (place, lga, state, type, killed, kidnapped, text) can fix a report first."""
    with LOCK:
        items = _load(STORE, [])
        r = next((i for i in items if i["id"] == rid), None)
        if not r:
            return False, "not found"
        for k in ("place", "lga", "state", "text"):
            if edits and k in edits:
                r[k] = _clean(edits[k], 1500 if k == "text" else 120)
        if edits and edits.get("type") in TYPES:
            r["type"] = edits["type"]
        for k in ("killed", "kidnapped"):
            if edits and k in edits:
                r[k] = _num(edits[k])
        r["status"] = "approved" if approve else "rejected"
        r["decided"] = datetime.now().isoformat(timespec="seconds")
        _save(STORE, items)
        if approve:
            ext = _load(EXTERNAL, [])
            post = as_post(r)
            if not any(e.get("id") == post["id"] for e in ext):
                ext.append(post)
                _save(EXTERNAL, ext)
    return True, r["status"]
