"""Tool definitions (JSON Schema) shared by the Ollama and Claude providers, plus dispatch."""
import json

PUBLIC = [
    ("overview", "Summary of recent attacks: counts, killed/kidnapped, worst states and LGAs, groups, trend, most recent reports.",
     {"days": {"type": "integer", "description": "How many days back (default 30)."}}, []),
    ("top_risk", "The LGAs with the highest chance of a reported attack in a forecast window, with past accuracy for that window.",
     {"window_days": {"type": "integer", "enum": [1, 2, 3, 7, 14], "description": "1 = today, then 2, 3, 7 or 14 days."},
      "n": {"type": "integer", "description": "How many places (default 5)."},
      "state": {"type": "string", "description": "Optional: only this Nigerian state."}}, []),
    ("place_risk", "Risk and recent attacks for one place: an LGA, town, village or state.",
     {"place": {"type": "string", "description": "Place name, e.g. 'Tsafe', 'Kankara', 'Zamfara'."}}, ["place"]),
    ("search_events", "Search the attack reports. Filter by words, place, days back, attack type or group.",
     {"query": {"type": "string", "description": "Words that must appear, e.g. 'church' or 'farmers'."},
      "place": {"type": "string"}, "days": {"type": "integer", "description": "Days back (default 30)."},
      "attack_type": {"type": "string", "enum": ["attack", "killing", "kidnapping", "arson", "bombing", "gunfire",
                                                  "cattle_rustling", "displacement", "military_op", "report"]},
      "group": {"type": "string", "description": "e.g. bandits, boko_haram_iswap, lakurawa, armed_herders"},
      "limit": {"type": "integer"}}, []),
    ("nearby_events", "Attacks within a distance of a place in the last N days, closest first.",
     {"place": {"type": "string"}, "km": {"type": "number", "description": "Radius in km (default 50)."},
      "days": {"type": "integer", "description": "Days back (default 30)."}}, ["place"]),
    ("success_stories", "Good news: kidnap victims rescued or freed, attacks foiled, suspects arrested, attackers stopped.",
     {"days": {"type": "integer", "description": "Days back (default 90)."}, "place": {"type": "string"},
      "limit": {"type": "integer"}}, []),
    ("still_missing", "Kidnappings with no release reported yet (people possibly still in captivity): date, place, number, days.",
     {"place": {"type": "string"}, "limit": {"type": "integer"}}, []),
    ("fallen_defenders", "Honour roll of soldiers, police and community guards killed defending villages.",
     {"place": {"type": "string"}, "limit": {"type": "integer"}}, []),
    ("model_accuracy", "How the risk model works and how accurate it was in past checks for each window.", {}, []),
    ("web_search", "Search online news for recent reports that may not be in the data yet. Use for very recent events or to check a report.",
     {"query": {"type": "string", "description": "Search words, e.g. 'bandits attack Tsafe Zamfara'."},
      "max_results": {"type": "integer"}}, ["query"]),
    ("save_report", "Save a security report found online so it can be added to the map at the next update. Only save real attack reports with a link.",
     {"text": {"type": "string", "description": "What happened, where and when."}, "url": {"type": "string"},
      "date": {"type": "string", "description": "YYYY-MM-DD if known."}, "place": {"type": "string"}}, ["text"]),
]
TRUSTED = [
    ("nearest_help", "TRUSTED MAP ONLY: nearest police, military, clinics, water points and safe places to a location.",
     {"place": {"type": "string"},
      "kind": {"type": "string", "enum": ["police", "military", "clinic", "water", "sanctuary", "shelter"]},
      "n": {"type": "integer"}}, ["place"]),
]


def specs(trusted):
    out = []
    for name, desc, props, req in PUBLIC + (TRUSTED if trusted else []):
        out.append({"name": name, "description": desc,
                    "parameters": {"type": "object", "properties": props, "required": req}})
    return out


def run(kb, name, args):
    allowed = {s["name"] for s in specs(kb.trusted)}
    if name not in allowed:
        return {"error": f"unknown tool {name}"}
    try:
        kb.reload()
        return getattr(kb, name)(**{k: v for k, v in (args or {}).items() if v not in (None, "")})
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:
        return {"error": f"{name} failed: {e}"}


def as_text(result, limit=6000):
    s = json.dumps(result, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[:limit] + "...(cut)"
