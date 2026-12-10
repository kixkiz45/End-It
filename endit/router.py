"""Rule-based understanding of a question: which tools to run first (so even small local
models get the facts), and a readable answer when no language model is available."""
import re

from . import tools

WIN_RE = [(1, r"\b(today|tonight|now|24 ?h|this evening|yau)\b"), (2, r"\b(tomorrow|2 days|two days|gobe)\b"),
          (3, r"\b(3 days|three days|weekend|next few days)\b"), (14, r"\b(two weeks|2 weeks|14 days|fortnight)\b"),
          (7, r"\b(week|7 days|seven days|mako)\b")]
RISK_RE = r"\b(risk|danger|dangerous|safe|unsafe|likely|next|predict|forecast|expect|hotspot|where.*(attack|strike)|hadari|lafiya)\b"
NEWS_RE = r"\b(news|online|internet|search|look up|google|web|latest reports?|check if|labari)\b"
MODEL_RE = r"\b(accura|how (do|does) (you|it|the model)|model|trust|reliable|work out|calculated)\w*"
NEAR_RE = r"\b(near|nearby|around|close to|within|km|miles|kusa)\b"
HELP_RE = r"\b(police|soldier|army|military|clinic|hospital|water|hide|hiding|shelter|sanctuary|safe place|help)\b"
TYPE_RE = {"kidnapping": r"kidnap|abduct|sace", "killing": r"\bkill|murder|dead|kashe", "arson": r"burn|arson|kona",
           "bombing": r"bomb|ied|explosi", "cattle_rustling": r"cattle|rustl|shanu"}
HELP_KIND = {"police": r"police", "military": r"soldier|army|military", "clinic": r"clinic|hospital|doctor",
             "water": r"water", "sanctuary": r"hide|hiding|sanctuar|safe place", "shelter": r"shelter|camp"}

SAFETY = ("If you are in danger now: move away from the direction of gunfire, stay with your family, avoid main roads "
          "and markets the attackers use, and call 112 (free emergency line in Nigeria) or your local police or vigilante leader.")


def find_place(kb, text):
    """Most specific place mentioned in the question, or None."""
    low = text.lower()
    best = None
    for l in kb.risk["lgas"]:
        n = l["lga"].lower()
        if len(n) >= 4 and re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", low):
            if not best or len(n) > len(best):
                best = l["lga"]
    if best:
        return best
    try:
        import geocode
        g = geocode.geocode(text)
        if g.get("point"):
            return (g.get("villages") or g.get("places") or [g.get("lga") or g.get("state")])[0]
    except Exception:
        pass
    return None


def window_of(text):
    low = text.lower()
    for w, rx in WIN_RE:
        if re.search(rx, low):
            return w
    return None


def plan(kb, question):
    """List of (tool, args) worth running before the model answers."""
    q = question.lower()
    place, w = find_place(kb, question), window_of(question)
    calls = []
    if place and kb.trusted and re.search(HELP_RE, q):
        kind = next((k for k, rx in HELP_KIND.items() if re.search(rx, q)), None)
        calls.append(("nearest_help", {"place": place, "kind": kind}))
    if place and re.search(NEAR_RE, q):
        km = re.search(r"(\d+)\s*km", q)
        calls.append(("nearby_events", {"place": place, "km": int(km.group(1)) if km else 50}))
    if place:
        calls.append(("place_risk", {"place": place}))
    atype = next((t for t, rx in TYPE_RE.items() if re.search(rx, q)), None)
    if atype:
        calls.append(("search_events", {"place": place, "attack_type": atype, "days": 30, "limit": 6}))
    if re.search(RISK_RE, q) or w:
        st = None
        if place:
            g = kb.resolve(place)
            st = g.get("state") if g and g.get("precision") == "state" else None
        calls.append(("top_risk", {"window_days": w or 7, "n": 5, "state": st}))
    first = []      # questions about outcomes: answer those first
    if re.search(r"\b(rescu|freed|success|good news|arrest|foil|repel|released)\w*", q):
        first.append(("success_stories", {"days": 90, "place": place}))
    if re.search(r"\b(missing|captiv|still held|hostage|not (yet )?(released|freed))\w*", q):
        first.append(("still_missing", {"place": place}))
    if re.search(r"\b(fallen|hero|soldiers? (killed|died)|police(men)? (killed|died)|vigilantes? (killed|died)|honou?r|martyr)\w*", q):
        first.append(("fallen_defenders", {"place": place}))
    calls = first + calls
    if re.search(MODEL_RE, q):
        calls.append(("model_accuracy", {}))
    if re.search(NEWS_RE, q.replace("good news", "")):
        words = re.sub(r"\b(search|online|news|internet|the|for|any|please|can you|look up|check|if|about|is there|are there|what|latest)\b", " ", q)
        words = " ".join(words.split()) or "bandits attack Nigeria"
        if not re.search(r"bandit|attack|kidnap|terror|gunmen|killed", words):
            words += " attack"
        calls.append(("web_search", {"query": words, "max_results": 6}))
    if not calls:
        calls = [("overview", {"days": 14}), ("top_risk", {"window_days": 7, "n": 5})]
    return calls


def prefetch(kb, question):
    return [(name, args, tools.run(kb, name, args)) for name, args in plan(kb, question)]


# ---------- answering without a model ----------
def _events_lines(evs, n=4):
    out = []
    for e in evs[:n]:
        extra = ", ".join(x for x in (f"{e['killed']} killed" if e.get("killed") else "",
                                      f"{e['kidnapped']} kidnapped" if e.get("kidnapped") else "") if x)
        out.append(f"- {e['date']}: {e['type'].replace('_', ' ')} in {e['where']}{' (' + extra + ')' if extra else ''}. "
                   f"{e['text'][:140]}")
    return out


def answer_without_model(kb, question, results=None):
    results = results if results is not None else prefetch(kb, question)
    parts = []
    for name, args, r in results:
        if r.get("error"):
            parts.append(r["error"])
            continue
        if name == "top_risk":
            when = "today" if r["window_days"] == 1 else f"in the next {r['window_days']} days"
            lines = [f"{p['rank']}. {p['lga']}, {p['state']}: {p['chance']} ({p['main_group'] or 'unknown group'}, "
                     f"{p['attacks_30d']} attack(s) in 30 days, {p['trend']})" for p in r["places"]]
            parts.append(f"**Most likely to have an attack {when}:**\n" + "\n".join(lines)
                         + (f"\n_{r['past_accuracy']}_" if r.get("past_accuracy") else ""))
        elif name == "place_risk" and "lga_risk" in r:
            l = r["lga_risk"]
            parts.append(f"**{l['lga']} LGA, {l['state']}** is at **{l['level']}** risk. Chance of a reported attack: "
                         f"{l['chance']['1d']} today, {l['chance']['3d']} in 3 days, {l['chance']['7d']} in 7 days, {l['chance']['14d']} in 14 days. "
                         f"Attacks: {l['attacks_7d']} in 7 days, {l['attacks_30d']} in 30, {l['attacks_90d']} in 90 (trend {l['trend']}). "
                         f"Main group recently: {l['main_group'] or 'unknown'}. Last attack: {l['last_attack'] or 'none recorded'}."
                         + ("\nNearby: " + ", ".join(f"{n['lga']} ({n['chance_7d']} in 7 days, {n['km']} km)" for n in r["neighbouring_lgas"]))
                         + ("\nRecent reports:\n" + "\n".join(_events_lines(r["recent_attacks"], 3)) if r["recent_attacks"] else ""))
        elif name == "place_risk" and "highest_risk_lgas" in r:
            parts.append(f"**{r['state']} State:** {r['attacks_30d'] or 0} attacks reported in the last 30 days. Highest-risk LGAs this week: "
                         + ", ".join(f"{l['lga']} ({l['chance']['7d']})" for l in r["highest_risk_lgas"]) + "."
                         + ("\nRecent reports:\n" + "\n".join(_events_lines(r["recent_attacks"], 3)) if r["recent_attacks"] else ""))
        elif name == "nearby_events":
            parts.append(f"**Within {r['radius_km']:.0f} km of {r['center']}, last {r['days']} days:** {r['count']} attack(s)."
                         + ("\n" + "\n".join(f"- {e['km']} km away, " + l[2:] for e, l in zip(r["closest"], _events_lines(r["closest"], 4))) if r["closest"] else ""))
        elif name == "search_events":
            parts.append(f"**{r['matches']} matching report(s) in the last {r['days']} days.**"
                         + ("\n" + "\n".join(_events_lines(r["events"], 5)) if r["events"] else ""))
        elif name == "overview":
            ch = r["attacks"] - r["attacks_previous_period"]
            parts.append(f"**Last {r['period_days']} days** (data up to {r['data_up_to'][:10]}): {r['attacks']} attacks reported "
                         f"({'up' if ch > 0 else 'down' if ch < 0 else 'same as'} {abs(ch) if ch else ''} vs the {r['period_days']} days before). "
                         f"Most affected states: {', '.join(f'{s} ({n})' for s, n in r['top_states'][:4])}. "
                         f"Groups named most: {', '.join(f'{g} ({n})' for g, n in r['groups'][:3]) or 'not stated'}."
                         + "\nLatest reports:\n" + "\n".join(_events_lines(r["most_recent"], 3)))
        elif name == "model_accuracy":
            parts.append(r["how_it_works"] + "\n" + "\n".join(
                f"- {w['days']} day(s): at least one of the top 5 hit {w['top5_at_least_one_hit']} of the time "
                f"(about {w['avg_hits_of_5']} of 5); a random LGA {w['random_lga_chance']}." for w in r["windows"]) + "\n" + r["limits"])
        elif name == "web_search":
            parts.append(f"**Online news for “{r['query']}”:**\n" + "\n".join(
                f"- {x.get('date', '')} {x['text'][:160]} ({x.get('url') or ''})" for x in r["results"][:6]))
        elif name == "success_stories":
            parts.append(f"**Success stories, last {r['days']} days:** {r['count']} report(s)"
                         + (f", {r['people_rescued_stated']} people reported rescued" if r["people_rescued_stated"] else "") + ".\n"
                         + "\n".join(f"- {x['date']}: {x['what']} in {x['where']}" + (f" ({x['rescued']} people)" if x.get("rescued") else "")
                                     for x in r["stories"][:6]))
        elif name == "still_missing":
            parts.append(f"**Still missing:** {r['cases']} kidnapping(s) with no release reported in our sources.\n"
                         + "\n".join(f"- Kidnapped {x['kidnapped_on']} in {x['where']}: {x['people']} people, {x['days_ago']} days ago"
                                     for x in r["cases_list"][:6]) + f"\n_{r['note']}_")
        elif name == "fallen_defenders":
            parts.append(f"**Fallen defenders:** {r['fallen_stated']} soldiers, police and community guards reported killed. May they rest in peace.\n"
                         + "\n".join(f"- {x['date']}: {x['fallen']} {x['unit']} at {x['where']}"
                                     + (f" ({', '.join(x['names_reported'])})" if x["names_reported"] else "")
                                     + (" (number claimed by attackers)" if x.get("claimed_by_attackers") else "")
                                     for x in r["honour_roll"][:6]))
        elif name == "nearest_help":
            parts.append(f"**Nearest help to {r['from']} (trusted):**\n" + "\n".join(
                f"- {h['kind']}: {h['name']}, {h['km']} km" for h in r["help"]))
    parts.append("_" + SAFETY + "_")
    parts.append("_(Answered without an AI model. Start Ollama for fuller answers.)_")
    return "\n\n".join(parts)
