"""Gazetteer geocoder for Nigerian states, LGAs and towns, plus West Africa.

Outside Nigeria it knows the countries in countries.csv (16 West African states,
Cameroon, Chad) and the conflict-relevant towns/regions in places_wa.csv. Every
result carries an ISO3 "country" (NGA for Nigerian matches).

Coordinates in data/gazetteer/*.csv are APPROXIMATE (LGA headquarters / state
centres, ~10-25 km). Swap in official LGA polygons later (see docs/GUIDE.md).
Unknown villages are kept as text in `village_mentions` so they can be geocoded
later with geocode_villages.py.
"""
import csv
import math
import re
from pathlib import Path

GAZ = Path(__file__).resolve().parent.parent / "data" / "gazetteer"
# Names that are also common words or very short: only match with LGA keyword
# or when the post names the same state.
AMBIGUOUS = {"ado", "apa", "awe", "bali", "bama", "bassa", "bida", "dass", "doma", "edu",
             "hong", "ibi", "ido", "isa", "isin", "jaba", "jere", "kaga", "kaura", "kauru",
             "lau", "logo", "maru", "moro", "obi", "ofu", "oju", "owo", "rafi", "rogo",
             "sanga", "shani", "soba", "song", "suru", "tafa", "toro", "toto", "udi",
             "wase", "yola", "koko", "baga", "kuta", "bangi", "mubi", "arewa", "kabba",
             "bunu", "rann", "wamba", "karu", "lere", "giwa", "ingawa", "kafur", "rimi",
             "kudan", "dandi", "fika", "gassol", "minna", "besse", "egbema", "akko", "danja"}
LGA_KW = r"(?:\s*,?\s*(?:lga|l\.g\.a|local government|local govt|lg)\b)"


def _load():
    states = {}
    with open(GAZ / "states.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names = [r["state"].lower()] + [a for a in r["aliases"].split("|") if a]
            states[r["state"]] = {"lat": float(r["lat"]), "lon": float(r["lon"]), "names": names}
    places = []
    with open(GAZ / "places.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names = [r["name"].lower()] + [a.lower() for a in r["aliases"].split("|") if a]
            for n in names:
                places.append({"key": n, "name": r["name"], "state": r["state"], "kind": r["kind"],
                               "lat": float(r["lat"]), "lon": float(r["lon"])})
    # Official LGA list + true centres from get_boundaries.py, if it has been run
    auto = GAZ / "lgas_auto.csv"
    if auto.exists():
        known = {p["name"]: p for p in places if p["kind"] == "lga"}
        with open(auto, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["name"] in known:          # better coordinates for an LGA we already know
                    for p in places:
                        if p["name"] == r["name"] and p["kind"] == "lga":
                            p["lat"], p["lon"] = float(r["lat"]), float(r["lon"])
                elif r["state"] and r["name"].lower() not in {k.lower() for k in states} | {"abuja", "fct"}:
                    # an LGA the hand-made list was missing (skip LGAs named like a state: too ambiguous)
                    names = [r["name"].lower()] + [a.lower() for a in r["aliases"].split("|") if a]
                    for n in names:
                        places.append({"key": n, "name": r["name"], "state": r["state"], "kind": "lga",
                                       "lat": float(r["lat"]), "lon": float(r["lon"]), "auto": True})
    places.sort(key=lambda p: -len(p["key"]))  # longest match first
    return states, places


STATES, PLACES = _load()
STATE_RE = {s: re.compile(r"\b(" + "|".join(re.escape(n) for n in v["names"]) + r")\b(?:\s+state)?", re.I)
            for s, v in STATES.items()}
PLACE_RE = [(p, re.compile(r"(?<![\w-])" + re.escape(p["key"]).replace(r"\ ", r"[\s\-]") + r"(?![\w-])", re.I))
            for p in PLACES]
VILLAGE_RE = re.compile(r"([A-Z][\w'\-]+(?:\s[A-Z][\w'\-]+)?)\s+(?:village|community|town)\b|"
                        r"(?:village of|community of|town of)\s+([A-Z][\w'\-]+(?:\s[A-Z][\w'\-]+)?)")
STOP = {"the", "this", "that", "a", "our", "their", "same", "another", "one", "every", "which", "his"}


def _load_wa():
    countries = {}
    with open(GAZ / "countries.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names = [r["name"].lower()] + [a.lower() for a in r["aliases"].split("|") if a]
            countries[r["iso3"]] = {"name": r["name"], "lat": float(r["lat"]), "lon": float(r["lon"]),
                                    "names": names}
    places = []
    with open(GAZ / "places_wa.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names = [r["name"].lower()] + [a.lower() for a in r["aliases"].split("|") if a]
            for n in names:
                places.append({"key": n, "name": r["name"], "state": r["state"], "kind": r["kind"],
                               "lat": float(r["lat"]), "lon": float(r["lon"]), "country": r["country"]})
    places.sort(key=lambda p: -len(p["key"]))
    return countries, places


def _name_re(key):
    return re.compile(r"(?<![\w-])" + re.escape(key).replace(r"\ ", r"[\s\-]") + r"(?![\w-])", re.I)


# Kept apart from PLACES/STATES (risk.py builds its Nigerian LGA table from those).
COUNTRIES, WA_PLACES = _load_wa()
# "Niger"/"Benin" alone are Niger State / Benin City; the country needs the aliases above
# (or the context rules in _foreign). Bare "Nigeria" is never geocoded.
_SKIP_COUNTRY_KEYS = {"niger", "benin", "nigeria"}
COUNTRY_RE = sorted(((iso, k, _name_re(k)) for iso, c in COUNTRIES.items() for k in c["names"]
                     if k not in _SKIP_COUNTRY_KEYS), key=lambda x: -len(x[1]))
COUNTRY_RE = [(iso, k, re.compile(r"(?<!lake\s)(?<!lac\s)" + rx.pattern, re.I) if k == "chad" else rx)
              for iso, k, rx in COUNTRY_RE]
# allow a flag between the words: "Niger 🇳🇪 Republic"
COUNTRY_RE.insert(0, ("NER", "niger republic", re.compile(
    r"(?<![\w-])niger[\s\U0001F1E6-\U0001F1FF]*(?:republic|rep\b\.?)", re.I)))
CASE_SENSITIVE = {"chad", "guinea", "ghana", "gambia", "togo"}
BARE_RE = {"NER": re.compile(r"(?<![\w-])Niger(?![\w-])(?!\s+state)"),
           "BEN": re.compile(r"(?<![\w-])Benin(?![\w-])(?!\s+city)")}
BORDER_RE = re.compile(r"[\s\-\u2013\u2014/]*(?:border|frontier|boundary)", re.I)
EXCLUDE_RE = [re.compile(p, re.I) for p in (r"ghana[\s\-]+must[\s\-]+go", r"(?:equatorial|new)\s+guinea",
                                            r"guinea[\s\-]+(?:fowl|pig|corn|worm)s?",
                                            r"timbuktu\s+triangle",  # a Borno forest area, not Mali
                                            r"chad\s+(?:basin|national\s+park)\b(?<!lake chad basin)")]
WA_PLACE_RE = [(p, _name_re(p["key"])) for p in WA_PLACES]
# short or common-word names: only when the same country is mentioned (or another of its places)
WA_AMBIGUOUS = {"bol", "mora", "kaya", "dori", "gao", "kandi", "tera", "téra", "kati", "savanes", "far north",
                "lac", "bolga", "ouaga", "abala", "sebba", "nioro", "dosso", "tamale", "pendjari", "w park",
                "park w", "parc w", "senou", "extreme north", "extreme nord"}
NIGERIA_CUE_RE = re.compile(r"\b(?:nigeria|nigerian|borno|naf|mnjtf|operation hadin kai|ohk)\b", re.I)
LAKE_CHAD_NG = {"state": "Borno", "country": "NGA", "lat": 13.35, "lon": 13.70}
SECONDARY_RE = re.compile(r"(?:\bfrom|\binto|\bfled\s+(?:to|into)|\bcross(?:ed|ing|es)?\s+(?:in)?to|"
                          r"\btowards?|\bborder(?:s|ing)?\s+(?:with)?|\bneighbou?ring|\bbased\s+in)\s+"
                          r"(?:the\s+)?(?:[\w'\-]+\s+){0,2}$", re.I)


def _states_in(text, blocked=()):
    found = []
    for s, rx in STATE_RE.items():
        for m in rx.finditer(text):
            if _overlaps((m.start(), m.end()), blocked):
                continue
            tok = m.group(0).lower()
            # "Niger"/"Plateau"/"Delta"/"Rivers"/"Lagos" etc. need the word "state" or capital
            if s in ("Niger", "Delta", "Rivers", "Plateau", "Edo", "Imo", "Ogun", "Kogi", "Ondo", "Oyo",
                     "Osun", "Ekiti", "Abia", "Kano", "Gombe", "Bauchi", "Kaduna", "Katsina", "Sokoto",
                     "Nasarawa", "Lagos", "Enugu", "Benue", "Taraba", "Kwara", "Kebbi", "Jigawa", "Yobe",
                     "Borno", "Adamawa", "Zamfara"):
                if not (tok.endswith("state") or m.group(1)[0].isupper()):
                    continue
                if s == "Niger" and not tok.endswith("state") and re.search(r"niger(ia|ien)", text[m.start():m.end()+3], re.I):
                    continue
            found.append((m.start(), s))
            break
    return [s for _, s in sorted(found)]


def geocode(text):
    """Return dict with state(s), lga(s)/towns, a best point, its precision and ISO3 country."""
    t = text or ""
    foreign = _foreign(t)
    states = _states_in(t, foreign["blocked"])
    hits, used = [], list(foreign["blocked"])
    for p, rx in PLACE_RE:
        for m in rx.finditer(t):
            span = (m.start(), m.end())
            if _overlaps(span, used):
                continue
            has_kw = re.match(LGA_KW, t[m.end():m.end() + 25], re.I) is not None
            ambiguous = p["key"] in AMBIGUOUS or (p.get("auto") and len(p["key"]) < 8)
            if ambiguous and not (has_kw or p["state"] in states):
                continue
            if states and p["state"] not in states and not has_kw:
                continue
            if ambiguous and not has_kw and not m.group(0)[0].isupper():
                continue
            hits.append((m.start(), p))
            used.append(span)
            break
    hits.sort(key=lambda h: h[0])
    places = []
    seen = set()
    for _, p in hits:
        if p["name"] not in seen:
            seen.add(p["name"])
            places.append(p)
    villages = []
    for m in VILLAGE_RE.finditer(t):
        v = (m.group(1) or m.group(2) or "").strip()
        if v and v.split()[0].lower() not in STOP and v not in villages:
            villages.append(v)

    # Nigeria first when a Nigerian LGA/town is named; a foreign town beats a bare Nigerian
    # state unless the foreign town is only where attackers came from / fled to.
    towns = [f for f in foreign["places"] if f["kind"] == "town"]
    regions = [f for f in foreign["places"] if f["kind"] != "town"]
    primary_towns = [f for f in towns if not f["secondary"]]
    if places:
        best = places[0]
        point = {"lat": best["lat"], "lon": best["lon"], "precision": best["kind"]}
        state = best["state"]
        lga = best["name"] if best["kind"] == "lga" else None
        if lga is None:
            lga = next((p["name"] for p in places if p["kind"] == "lga"), None) or town_lga(best["name"])
    elif primary_towns or (towns and not states):
        return _foreign_result(primary_towns or towns, foreign, villages, t)
    elif states:
        s = states[0]
        point = {"lat": STATES[s]["lat"], "lon": STATES[s]["lon"], "precision": "state"}
        state, lga = s, None
    elif regions:
        return _foreign_result(regions, foreign, villages, t)
    elif any(not sec for _, sec in foreign["countries"]):
        # only where it happened counts: "fled into Cameroon" alone does not locate a report
        iso = next(c for c, sec in foreign["countries"] if not sec)
        c = COUNTRIES[iso]
        return {"state": None, "states": [], "lga": None, "places": [], "villages": villages,
                "point": {"lat": c["lat"], "lon": c["lon"], "precision": "country"},
                "country": iso, "countries": foreign["isos"]}
    else:
        return {"state": None, "lga": None, "places": [], "villages": villages, "point": None,
                "country": None, "countries": foreign["isos"]}
    if not states or state not in states:
        states = [state] + [s for s in states if s != state]
    return {"state": state, "states": states, "lga": lga,
            "places": [p["name"] for p in places], "villages": villages, "point": point,
            "country": "NGA", "countries": ["NGA"] + [c for c in foreign["isos"] if c != "NGA"]}


def _foreign_result(cands, foreign, villages, text):
    best = cands[0]
    if best["name"] == "Lake Chad" and NIGERIA_CUE_RE.search(text):
        best = dict(best, **LAKE_CHAD_NG)   # Nigerian troops / sector: the Borno shore
    names = []
    for f in [best] + foreign["places"]:
        if f["name"] not in names:
            names.append(f["name"])
    return {"state": best["state"], "states": [best["state"]], "lga": None, "places": names,
            "villages": villages, "point": {"lat": best["lat"], "lon": best["lon"], "precision": best["kind"]},
            "country": best["country"], "countries": [best["country"]] + [c for c in foreign["isos"]
                                                                          if c != best["country"]]}


def _overlaps(span, spans):
    return any(a < span[1] and span[0] < b for a, b in spans)


def _secondary(text, start):
    """True when the words just before a place say attackers came from / fled to it."""
    return SECONDARY_RE.search(text[max(0, start - 30):start]) is not None


def _foreign(t):
    """Find West African (non-Nigerian) countries and places in t.

    Returns {"countries": [(iso3, secondary)], "places": [place dicts + secondary],
             "isos": [iso3 in order of appearance], "blocked": [spans Nigeria must ignore]}.
    """
    excluded = [m.span() for rx in EXCLUDE_RE for m in rx.finditer(t)]
    used = list(excluded)
    countries = []          # (pos, iso, span, secondary)
    for iso, key, rx in COUNTRY_RE:
        for m in rx.finditer(t):
            if _overlaps(m.span(), used):
                continue
            if key in CASE_SENSITIVE and not m.group(0)[0].isupper():
                continue
            countries.append((m.start(), iso, m.span(), _secondary(t, m.start())))
            used.append(m.span())
    found = []              # (pos, place, span)
    for pass_ambiguous in (False, True):
        isos = {c[1] for c in countries} | {p["country"] for _, p, _ in found}
        for p, rx in WA_PLACE_RE:
            ambiguous = p["key"] in WA_AMBIGUOUS
            if ambiguous != pass_ambiguous:
                continue
            for m in rx.finditer(t):
                if _overlaps(m.span(), used):
                    continue
                if (ambiguous or len(p["key"]) < 5) and not m.group(0)[0].isupper():
                    continue
                if ambiguous and p["country"] not in isos:
                    continue
                found.append((m.start(), p, m.span()))
                used.append(m.span())
                break
    # Bare "Niger" / "Benin" (normally Niger State / Benin City) mean the country when
    # the text clearly talks about that country or lists it with other foreign countries.
    isos = {c[1] for c in countries} | {p["country"] for _, p, _ in found}
    for iso, rx in BARE_RE.items():
        for m in rx.finditer(t):
            if _overlaps(m.span(), used):
                continue
            near = any(abs(c[0] - m.start()) < 40 and c[1] not in ("NGA", iso) for c in countries)
            if iso in isos or near or BORDER_RE.match(t, m.end()):
                countries.append((m.start(), iso, m.span(), _secondary(t, m.start())))
                used.append(m.span())
    countries = [c for c in sorted(countries) if c[1] != "NGA"]
    found.sort(key=lambda f: f[0])
    places, seen = [], set()
    for pos, p, span in found:
        if p["name"] not in seen:
            seen.add(p["name"])
            places.append(dict(p, secondary=_secondary(t, pos)))
    order = []
    for _, iso in sorted([(c[0], c[1]) for c in countries] + [(f[0], f[1]["country"]) for f in found]):
        if iso not in order:
            order.append(iso)
    return {"countries": [(c[1], c[3]) for c in countries], "places": places, "isos": order,
            "blocked": [c[2] for c in countries] + [f[2] for f in found]}


def country_of_point(lat, lon):
    """Best-effort ISO3 for a coordinate: the country of the nearest known place (Nigeria or WA)."""
    if lat is None or lon is None:
        return None
    pts = [(p["lat"], p["lon"], "NGA") for p in PLACES] + [(p["lat"], p["lon"], p["country"]) for p in WA_PLACES]
    pts += [(c["lat"], c["lon"], iso) for iso, c in COUNTRIES.items()]
    return min(pts, key=lambda q: (q[0] - lat) ** 2 + ((q[1] - lon) * math.cos(math.radians(lat))) ** 2)[2]


TOWN_LGA = {"Banki": "Bama"}   # border towns whose nearest LGA HQ is not their LGA


def town_lga(town_name):
    """For a town entry, return the LGA that contains it (best effort, nearest LGA in same state)."""
    if town_name in TOWN_LGA:
        return TOWN_LGA[town_name]
    t = next((p for p in PLACES if p["name"] == town_name), None)
    if not t:
        return None
    cands = [p for p in PLACES if p["kind"] == "lga" and p["state"] == t["state"]]
    if not cands:
        return None
    return min(cands, key=lambda p: (p["lat"] - t["lat"]) ** 2 + (p["lon"] - t["lon"]) ** 2)["name"]
