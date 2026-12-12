"""Success stories and people still in captivity.

    python3 pipeline/outcomes.py data/events.csv data

Success stories: reports where kidnap victims were rescued or freed, attacks were foiled or
repelled, suspects were arrested, or attackers were stopped by troops / vigilantes.
Still missing: kidnappings with no later report (in our sources) of the victims being freed.
A kidnapping counts as resolved when a later rescue/release report is found in the same LGA
(or the same state, naming the same village or town) within 180 days.

Fallen defenders: soldiers, police and community guards (vigilantes, CJTF, hunters, forest
guards) reported killed defending people, with ranks and names only where the report itself
names them publicly.

Writes data/outcomes.json. Holds counts and places only; no names of victims.
"""
import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify import NUM, _num, normalize  # noqa: E402

KINDS = {   # checked in this order; the first match names the story
    "rescue": r"rescu|\bfreed\b|regain(?:ed|s)?\s+(?:their\s+|her\s+|his\s+)?freedom|set\s+free|escaped\s+from\s+(?:captivity|kidnappers|bandits)|"
              r"releas(?:e|ed|es)\s+(?:of\s+)?(?:the\s+)?(?:\d+\s+|all\s+)?(?:victims|hostages|captives|abductees|students|pupils|schoolchildren|women|children|passengers|worshippers)|"
              r"reunited\s+with",
    "foiled": r"\bfoil|thwart|repel|avert|prevent(?:ed|s)?\s+(?:an?\s+)?(?:attack|kidnap)|crush(?:ed|es)?\s+(?:multiple\s+)?(?:\w+\s+)?attacks?|"
              r"(?:attack|attempt)\s+(?:was\s+|were\s+)?(?:repelled|foiled)",
    "arrest": r"\barrest|apprehend|\bnab(?:bed)?\b|intercept|capture[sd]?\s+(?:a\s+|the\s+|\d+\s+|two\s+|three\s+)?(?:suspect|bandit|kidnapper|terrorist|gunm)",
    "stopped": r"neutrali[sz]|dismantl|destroy(?:ed|s)?\s+(?:\w+\s+){0,3}camps?|(?:troops|soldiers|army|vigilantes?|hunters|cjtf)\s+(?:\w+\s+){0,4}kill(?:ed|s)?\s+(?:\w+\s+){0,3}(?:bandits|terrorists|kidnappers|insurgents)",
}
KIND_RE = {k: re.compile(v, re.I) for k, v in KINDS.items()}
NOT_SUCCESS_RE = re.compile(r"releas(?:e|ed|es)\s+(?:a\s+|new\s+)?(?:video|footage|statement|photos?|images?)|in\s+(?:the\s+)?custody\s+of|"
                            r"demand(?:ing|s)?\s+ransom|still\s+(?:in\s+captivity|held|missing)", re.I)
RESCUED_RE = [re.compile(r"(?:rescued|freed|released|rescues|frees)\s+(?:at\s+least\s+|over\s+|about\s+|all\s+)?" + NUM + r"\b(?![/:\d]|\.\d)", re.I),
              re.compile(NUM + r"\+?(?!\s+(?:brigade|battalion|division|sector|mechani[sz]ed|artillery|regiment))\s+(?:[\w-]+\s+){0,4}?"
                         r"(?:were\s+|have\s+been\s+|was\s+)?(?:rescued|freed|released|regained|set free)", re.I)]
ARRESTED_RE = [re.compile(NUM + r"\+?\s+(?:[\w-]+\s+){0,3}?(?:suspects?|bandits|kidnappers|terrorists)\s+(?:were\s+|have\s+been\s+)?(?:arrested|apprehended|nabbed)", re.I),
               re.compile(r"(?:arrested|arrest|apprehended|nabbed)\s+(?:at\s+least\s+|over\s+)?" + NUM + r"\b(?![/:\d]|\.\d)", re.I)]
KIDNAP_RE = re.compile(r"kidnap|abduct|hostage|taken\s+captive|whisked\s+away", re.I)
LINK_DAYS = 180
# Fallen defenders: soldiers, police and community guards killed defending villages
FORCE = (r"(?:soldiers?|troops|servicem[ae]n|army\s+personnel|military\s+personnel|police(?:m[ae]n|\s+officers?|\s+personnel)?|"
         r"security\s+(?:operatives|personnel|agents|men)|mobile\s+police|mopol|naval\s+personnel|airm[ae]n|"
         r"vigilantes?|cjtf|civilian\s+jtf|hunters|forest\s+guards?|community\s+guards?|askarawa|katsina\s+community\s+watch|dpo|officers?)")
FALLEN_RE = [re.compile(NUM + r"\+?\s+(?:(?!people|persons|civilians|villagers|residents)[\w-]+\s+){0,2}?" + FORCE + r"\b(?:[\w,]*\s+){0,6}?(?:were\s+|have\s+been\s+|was\s+)?"
                        r"(?:killed|k\W?ll?ed|murdered|died|lost\s+their\s+lives|martyred|paid\s+the\s+(?:ultimate|supreme)\s+price|slain)", re.I),
             re.compile(r"(?:killed|killing|ambushed\s+and\s+killed)\s+(?:at\s+least\s+|over\s+|about\s+)?" + NUM + r"\s+(?:[\w-]+\s+){0,2}?" + FORCE + r"\b", re.I)]
FALLEN_ONE_RE = re.compile(r"\b(?:a|one|the)\s+(?:[\w-]+\s+){0,2}?" + FORCE + r"\s+(?:[\w-]+\s+){0,4}?(?:was|has\s+been)\s+(?:killed|shot\s+dead|murdered|slain)|"
                           r"\b(?:DPO|DSP|ASP|Inspector|Sergeant|Sgt\.?|Corporal|Cpl\.?|Lt\.?|Lieutenant|Capt\.?|Captain|Major|Maj\.?|Col\.?|Colonel)\s+"
                           r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s+(?:[\w-]+\s+){0,3}?(?:was\s+|has\s+been\s+)?(?:killed|shot\s+dead|murdered|died)", re.I)
NOT_FALLEN_RE = re.compile(r"(?:soldiers?|troops|police|army|military)\s+(?:\w+\s+){0,4}(?:killed|shot|kill|opened\s+fire)\s+(?:\w+\s+){0,3}"
                           r"(?:protesters|civilians|bandits|terrorists|kidnappers|insurgents|women|children)|neutrali[sz]|fighter\s+jet|air\s*strike|bombed\s+an?\s+idp", re.I)
DISEASE_RE = re.compile(r"\b(?:ebola|cholera|lassa|outbreak|epidemic|pandemic)\b", re.I)
NAMED_RE = re.compile(r"\b(DPO|DSP|ASP|Inspector|Sergeant|Sgt\.?|Corporal|Cpl\.?|Lt\.?|Lieutenant(?:\s+Colonel)?|Capt\.?|Captain|Major|Maj\.?|Col\.?|Colonel|Brig(?:adier)?\.?(?:\s+General)?)\s+"
                      r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})")
UNIT = [("Army", r"soldier|troops|army|military|servicem|lieutenant|\blt\.?\s|captain|\bcapt\b|major|colonel|brigadier|sergeant|corporal"), ("Police", r"police|mopol|dpo|dsp|\basp\b|inspector"),
        ("Navy", r"naval|navy"), ("Air Force", r"air\s*force|airm[ae]n"),
        ("Community guards", r"vigilante|cjtf|civilian jtf|hunters|forest guard|community guard|askarawa|community watch")]
PRETTY = {"rescue": "Victims rescued or freed", "foiled": "Attack foiled or repelled", "arrest": "Suspects arrested",
          "stopped": "Attackers stopped"}


def first_num(regexes, text):
    for rx in regexes:
        m = rx.search(text)
        if m and _num(m.group(1)):
            return _num(m.group(1))
    return None


def success_kind(text):
    t = normalize(text)
    if NOT_SUCCESS_RE.search(t) and not re.search(r"rescu|regain", t, re.I):
        return None
    return next((k for k, rx in KIND_RE.items() if rx.search(t)), None)


def fallen(text):
    """(number fallen or None, unit, publicly named ranks) if the report is about defenders killed."""
    if DISEASE_RE.search(text):   # news digests about outbreaks, not attacks
        return None
    if NOT_FALLEN_RE.search(text) and not re.search(r"(?:soldiers?|police\w*|vigilantes?)\s+(?:were\s+|have\s+been\s+)?(?:killed|martyred)", text, re.I):
        return None
    n = first_num(FALLEN_RE, text)
    if n is None and not FALLEN_ONE_RE.search(text):
        return None
    n = n or 1
    unit = next((u for u, rx in UNIT if re.search(rx, text, re.I)), "Security forces")
    names = sorted({f"{m.group(1)} {m.group(2)}" for m in NAMED_RE.finditer(text)})[:5]
    return n, unit, names


def tokens(r):
    return {p.strip().lower() for p in (r.get("villages", "") + "|" + r.get("places", "")).split("|") if len(p.strip()) > 3}


def build(rows):
    for r in rows:
        r["t"] = datetime.fromisoformat(r["date"])
    rows.sort(key=lambda r: r["t"])
    end = rows[-1]["t"] if rows else datetime.now()
    stories, kidnaps, heroes = [], [], []
    for r in rows:
        text = normalize(r.get("text", ""))
        kind = success_kind(text)
        base = {"event_id": r["event_id"], "date": r["date"][:16], "country": r.get("country") or "NGA", "state": r["state"],
                "lga": r["lga"], "village": (r.get("villages") or "").split("|")[0], "lat": float(r["lat"] or 0),
                "lon": float(r["lon"] or 0), "precision": r.get("precision"), "verification": r.get("verification"),
                "group": (r.get("actors") or "").split("|")[0] or None}
        f = fallen(text)
        if f:
            heroes.append({**base, "fallen": f[0], "unit": f[1], "names": f[2], "summary": text[:220],
                           "claimed_by_attackers": bool(re.search(r"claim|released?\s+(?:a\s+)?(?:longer\s+)?(?:video|footage)|propaganda", text, re.I))})
        if kind:
            stories.append({**base, "kind": kind, "label": PRETTY[kind],
                            "rescued": first_num(RESCUED_RE, text) if kind == "rescue" else None,
                            "arrested": first_num(ARRESTED_RE, text) if kind == "arrest" else None,
                            "summary": text[:220], "_r": r})
        elif r["attack_type"] == "kidnapping" or r.get("kidnapped") or KIDNAP_RE.search(text):
            kidnaps.append({**base, "taken": int(r["kidnapped"]) if r.get("kidnapped") else None, "_r": r})
    rescues = [s for s in stories if s["kind"] == "rescue"]
    for k in kidnaps:
        r = k["_r"]
        match = None
        for s in rescues:
            sr = s["_r"]
            if not (r["t"] < sr["t"] <= r["t"] + timedelta(days=LINK_DAYS)):
                continue
            if r["lga"] and sr["lga"] == r["lga"] and sr["state"] == r["state"]:
                match = s
                break
            if r["state"] and sr["state"] == r["state"] and tokens(r) & tokens(sr):
                match = s
                break
        k["resolved_by"] = match["event_id"] if match else None
        k["resolved_date"] = match["date"] if match else None
        k["days"] = ((match["_r"]["t"] if match else end) - r["t"]).days
        if match:
            match.setdefault("resolves", []).append(k["event_id"])
    for x in stories + kidnaps + heroes:
        x.pop("_r", None)
    for x in []:
        x.pop("_r")
    missing = [k for k in kidnaps if not k["resolved_by"] and k["days"] <= 365]
    since30 = end - timedelta(days=30)
    recent = [s for s in stories if datetime.fromisoformat(s["date"]) >= since30]
    summary = {"data_up_to": end.isoformat(timespec="minutes"),
               "last_30_days": {"stories": len(recent), "rescue_reports": sum(s["kind"] == "rescue" for s in recent),
                                "people_rescued_stated": sum(s["rescued"] or 0 for s in recent),
                                "arrest_reports": sum(s["kind"] == "arrest" for s in recent),
                                "attacks_foiled": sum(s["kind"] == "foiled" for s in recent),
                                "attackers_stopped": sum(s["kind"] == "stopped" for s in recent)},
               "all_time": {"stories": len(stories), "people_rescued_stated": sum(s["rescued"] or 0 for s in stories)},
               "still_missing": {"cases": len(missing), "people_stated": sum(k["taken"] or 0 for k in missing),
                                 "cases_unknown_count": sum(1 for k in missing if not k["taken"])},
               "fallen": {"reports": len(heroes), "fallen_stated": sum(h["fallen"] for h in heroes),
                          "by_unit": {u: sum(h["fallen"] for h in heroes if h["unit"] == u) for u in sorted({h["unit"] for h in heroes})}},
               "kidnappings_matched_to_rescue": sum(1 for k in kidnaps if k["resolved_by"]),
               "note": "Still missing means no report of release was found in our sources. Many victims are freed "
                       "(often after ransom) without it being reported, so some of these people may already be home."}
    return {"summary": summary, "success": stories[::-1], "captivity": sorted(missing, key=lambda k: k["date"], reverse=True),
            "resolved": [k for k in kidnaps if k["resolved_by"]][::-1], "fallen": heroes[::-1]}


def main(events_csv, out_dir):
    with open(events_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = build(rows)
    Path(out_dir, "outcomes.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out["summary"], indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
