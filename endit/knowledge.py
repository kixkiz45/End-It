"""Everything EndIt knows: the map's events, risk scores and model checks, loaded from data/.
Each public method here is also a tool the language model can call (see tools.py)."""
import json
import math
import re
import sys
import urllib.parse
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, PRIV = ROOT / "data", ROOT / "private"
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT))

WINDOWS = (1, 2, 3, 7, 14)
GROUP_NAME = {"bandits": "bandits", "boko_haram_iswap": "Boko Haram / ISWAP", "terrorists": "terrorists",
              "lakurawa": "Lakurawa", "armed_herders": "armed herders", "gunmen": "unknown gunmen",
              "herders": "herders", "jnim": "JNIM", "is_sahel": "Islamic State Sahel", "vigilantes": "vigilantes",
              "military": "military"}


def _km(a, b, c, d):
    r = math.pi / 180
    x = math.sin((c - a) * r / 2) ** 2 + math.cos(a * r) * math.cos(c * r) * math.sin((d - b) * r / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))


def _pct(p):
    return f"{p * 100:.0f}%" if p >= 0.01 else f"{p * 100:.1f}%"


class Knowledge:
    def __init__(self, trusted=False):
        self.trusted = trusted
        self._stamp = None
        self.reload()

    # ---------- loading ----------
    def _files(self):
        fs = [DATA / "events.geojson", DATA / "risk.json", DATA / "backtest.json", DATA / "outcomes.json"]
        if self.trusted:
            fs += [PRIV / "resources.geojson", PRIV / "resources_osm.geojson"]
        return fs

    def reload(self):
        stamp = tuple(f.stat().st_mtime if f.exists() else 0 for f in self._files())
        if stamp == self._stamp:
            return
        self._stamp = stamp
        ev = json.loads((DATA / "events.geojson").read_text(encoding="utf-8"))["features"]
        self.events = []
        for f in ev:
            p = dict(f["properties"])
            p["lon"], p["lat"] = f["geometry"]["coordinates"]
            try:
                p["t"] = datetime.fromisoformat(p["date"][:19])
            except Exception:
                continue
            self.events.append(p)
        self.events.sort(key=lambda p: p["t"])
        self.risk = json.loads((DATA / "risk.json").read_text(encoding="utf-8"))
        self.backtest = json.loads((DATA / "backtest.json").read_text(encoding="utf-8"))
        oc = DATA / "outcomes.json"
        self.outcomes = json.loads(oc.read_text(encoding="utf-8")) if oc.exists() else {"success": [], "captivity": [], "fallen": [], "summary": {}}
        self.latest = self.events[-1]["t"] if self.events else datetime.now()
        self.lga_by = {(l["lga"].lower(), l["state"].lower()): l for l in self.risk["lgas"]}
        self.resources = []
        if self.trusted:
            for name in ("resources.geojson", "resources_osm.geojson"):
                f = PRIV / name
                if f.exists():
                    for r in json.loads(f.read_text(encoding="utf-8"))["features"]:
                        lon, lat = r["geometry"]["coordinates"][:2]
                        self.resources.append({**r["properties"], "lat": lat, "lon": lon})

    # ---------- helpers ----------
    def resolve(self, place):
        """Free-text place -> {name, lga, state, country, lat, lon, precision} or None."""
        if not place:
            return None
        q = place.strip()
        ql = q.lower().replace(" lga", "").replace(" state", "").strip()
        for l in self.risk["lgas"]:            # exact LGA name first
            if l["lga"].lower() == ql:
                return {"name": l["lga"], "lga": l["lga"], "state": l["state"], "lat": l["lat"], "lon": l["lon"],
                        "precision": "lga", "country": "NGA"}
        try:
            import geocode
            g = geocode.geocode(q if len(q.split()) > 1 else f"{q} town")
            if not g.get("point"):
                g = geocode.geocode(q)
        except Exception:
            g = None
        if g and g.get("point"):
            pt = g["point"]
            name = (g.get("villages") or g.get("places") or [g.get("lga") or g.get("state") or q])[0]
            return {"name": name, "lga": g.get("lga"), "state": g.get("state"), "lat": pt["lat"], "lon": pt["lon"],
                    "precision": pt["precision"], "country": g.get("country")}
        return None

    def _prob(self, l, w):
        p = l.get("prob") or {}
        return p.get(str(w), l.get("prob_14d" if w == 14 else "prob_7d", 0))

    def _ev(self, p):
        where = ", ".join(x for x in ((p.get("villages") or "").split("|")[0], p.get("lga"), p.get("state")) if x)
        out = {"date": p["date"][:10], "type": p["attack_type"], "where": where or p.get("country"),
               "location_precision": p.get("precision"), "verification": p.get("verification"),
               "reports": p.get("n_reports", 1), "text": " ".join((p.get("text") or "").split())[:240]}
        if p.get("killed"):
            out["killed"] = p["killed"]
        if p.get("kidnapped"):
            out["kidnapped"] = p["kidnapped"]
        if p.get("actors"):
            out["group"] = ", ".join(GROUP_NAME.get(a, a) for a in p["actors"].split("|"))
        url = next((u for u in (p.get("urls") or "").split("|") if u.startswith("http")), None)
        if url:
            out["link"] = url
        return out

    def _lga_brief(self, l):
        return {"lga": l["lga"], "state": l["state"], "level": l["level"],
                "chance": {f"{w}d": _pct(self._prob(l, w)) for w in WINDOWS},
                "attacks_7d": l["incidents_7d"], "attacks_30d": l["incidents_30d"], "attacks_90d": l["incidents_90d"],
                "trend": l["trend"], "main_group": GROUP_NAME.get(l.get("main_group"), l.get("main_group")),
                "last_attack": (l.get("last_incident") or "")[:10], "region": l.get("region")}

    # ---------- tools ----------
    def overview(self, days=30):
        days = max(1, min(int(days or 30), 500))
        since, prev = self.latest - timedelta(days=days), self.latest - timedelta(days=2 * days)
        cur = [e for e in self.events if e["t"] > since]
        old = [e for e in self.events if prev < e["t"] <= since]
        groups = Counter(a for e in cur for a in (e.get("actors") or "").split("|") if a)
        return {"data_up_to": self.latest.isoformat(timespec="minutes"), "period_days": days,
                "attacks": len(cur), "attacks_previous_period": len(old),
                "killed_stated": sum(int(e.get("killed") or 0) for e in cur),
                "kidnapped_stated": sum(int(e.get("kidnapped") or 0) for e in cur),
                "top_states": Counter(e["state"] for e in cur if e.get("state")).most_common(6),
                "top_lgas": Counter(f'{e["lga"]}, {e["state"]}' for e in cur if e.get("lga")).most_common(6),
                "types": Counter(e["attack_type"] for e in cur).most_common(6),
                "groups": [(GROUP_NAME.get(g, g), n) for g, n in groups.most_common(5)],
                "countries": Counter(e.get("country") or "NGA" for e in cur).most_common(),
                "most_recent": [self._ev(e) for e in cur[-5:][::-1]]}

    def top_risk(self, window_days=7, n=5, state=None):
        w = min(WINDOWS, key=lambda x: abs(x - int(window_days or 7)))
        ls = [l for l in self.risk["lgas"] if not state or l["state"].lower() == str(state).lower()]
        ls.sort(key=lambda l: -self._prob(l, w))
        hz = next((h for h in self.backtest.get("horizons", []) if h["horizon_days"] == w), None)
        out = {"window_days": w, "places": [{"rank": i + 1, "lga": l["lga"], "state": l["state"],
                                             "chance": _pct(self._prob(l, w)), "trend": l["trend"],
                                             "attacks_30d": l["incidents_30d"],
                                             "main_group": GROUP_NAME.get(l.get("main_group"), l.get("main_group"))}
                                            for i, l in enumerate(ls[:max(1, min(int(n or 5), 25))])]}
        regs = sorted(self.risk.get("regions", []), key=lambda r: -r["prob"][str(w)])[:3]
        if regs and not state:
            out["outside_nigeria"] = [{"region": r["region"], "country": r["country"], "chance": _pct(r["prob"][str(w)])} for r in regs]
        if hz:
            out["model"] = {"hawkes": "attack-spread model", "ml": "machine-learning model",
                            "ensemble": "machine learning + attack-spread model combined"}.get(hz.get("chosen"), "risk model")
            out["past_accuracy"] = (f"In past checks, at least one of the top {hz['top_k']} was attacked "
                                    f"{_pct(hz['at_least_one'])} of the time; on average {hz['precision'] * hz['top_k']:.1f} "
                                    f"of {hz['top_k']} were. A random LGA has about {_pct(hz['base_rate'])}.")
        return out

    def place_risk(self, place):
        g = self.resolve(place)
        if not g:
            return {"error": f"I could not find a place called '{place}' in the gazetteer."}
        if g.get("lga") and (g["lga"].lower(), (g.get("state") or "").lower()) in self.lga_by:
            l = self.lga_by[(g["lga"].lower(), g["state"].lower())]
            near = sorted((l2 for l2 in self.risk["lgas"] if l2 is not l), key=lambda x: _km(l["lat"], l["lon"], x["lat"], x["lon"]))[:4]
            return {"place": g["name"], "lga_risk": self._lga_brief(l),
                    "neighbouring_lgas": [{"lga": x["lga"], "state": x["state"], "chance_7d": _pct(self._prob(x, 7)),
                                           "km": round(_km(l["lat"], l["lon"], x["lat"], x["lon"]))} for x in near],
                    "recent_attacks": [self._ev(e) for e in self.events if e.get("lga") == l["lga"] and e.get("state") == l["state"]][-5:][::-1]}
        if g.get("state") and g["precision"] == "state":
            ls = sorted((l for l in self.risk["lgas"] if l["state"] == g["state"]), key=lambda l: -self._prob(l, 7))
            st = next((s for s in self.risk["states"] if s["state"] == g["state"]), {})
            return {"state": g["state"], "attacks_30d": st.get("incidents_30d"),
                    "highest_risk_lgas": [self._lga_brief(l) for l in ls[:5]],
                    "recent_attacks": [self._ev(e) for e in self.events if e.get("state") == g["state"]][-5:][::-1]}
        reg = next((r for r in self.risk.get("regions", []) if r["region"] == g.get("state") and r["country"] == g.get("country")), None)
        if reg:
            return {"place": g["name"], "region": reg["region"], "country": reg["country"],
                    "chance": {f"{w}d": _pct(reg["prob"][str(w)]) for w in WINDOWS}, "level": reg["level"],
                    "attacks_30d": reg["incidents_30d"], "attacks_90d": reg["incidents_90d"], "attacks_total": reg["incidents_total"],
                    "main_group": GROUP_NAME.get(reg.get("main_group"), reg.get("main_group")), "last_attack": reg["last_incident"][:10],
                    "caution": "Few reports from outside Nigeria reach this data, so this chance is likely too low.",
                    "recent_attacks": [self._ev(e) for e in self.events if e.get("state") == reg["region"] and e.get("country") == reg["country"]][-5:][::-1]}
        return {"place": g["name"], "note": "Outside the Nigerian LGA model; showing nearby attacks instead.",
                **self.nearby_events(place, 75, 90)}

    def search_events(self, query=None, place=None, days=30, attack_type=None, group=None, limit=10):
        days = max(1, min(int(days or 30), 500))
        since = self.latest - timedelta(days=days)
        g = self.resolve(place) if place else None
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 2]
        hits = []
        for e in reversed(self.events):
            if e["t"] <= since:
                break
            if attack_type and e["attack_type"] != attack_type:
                continue
            if group and group.lower() not in (e.get("actors") or "").lower() and group.lower() not in (e.get("text") or "").lower():
                continue
            if g:
                if g.get("lga") and g["precision"] in ("lga", "town", "village"):
                    if e.get("lga") != g["lga"] and _km(g["lat"], g["lon"], e["lat"], e["lon"]) > 30:
                        continue
                elif g.get("state") and e.get("state") != g["state"]:
                    continue
            if words:
                blob = " ".join(str(e.get(k) or "") for k in ("text", "villages", "places", "lga", "state", "attack_type", "actors")).lower()
                if not all(w in blob for w in words):
                    continue
            hits.append(e)
        return {"matches": len(hits), "days": days, "events": [self._ev(e) for e in hits[:max(1, min(int(limit or 10), 30))]]}

    def nearby_events(self, place, km=50, days=30):
        g = self.resolve(place)
        if not g:
            return {"error": f"I could not find '{place}'."}
        km, days = float(km or 50), int(days or 30)
        since = self.latest - timedelta(days=days)
        near = sorted(((_km(g["lat"], g["lon"], e["lat"], e["lon"]), e) for e in self.events
                       if e["t"] > since and e.get("precision") not in ("state", "country", "region")), key=lambda x: x[0])
        near = [(d, e) for d, e in near if d <= km]
        return {"center": g["name"], "radius_km": km, "days": days, "count": len(near),
                "closest": [{"km": round(d), **self._ev(e)} for d, e in near[:8]]}

    def model_accuracy(self):
        b = self.backtest
        run = next((r for r in b.get("runs", []) if r.get("tau_days") == b.get("chosen_tau")), {})
        return {"how_it_works": "Two models, both trained on past attacks and tested on the last 6 months they had not seen. "
                                "1) Attack-spread (Hawkes) model: every reported attack raises the chance of another in that LGA and its "
                                f"neighbours (within ~35 km), fading over about {b.get('chosen_tau')} days. "
                                "2) Machine-learning model (logistic regression) that learns from several signals at once: "
                                + ", ".join(k for k, _ in (self.risk.get("ml_signals") or [])[:6])
                                + ". For each window the app uses whichever was more accurate, or both combined.",
                "model_by_window": self.risk.get("model_by_window"),
                "ai_part": "EndIt (this assistant) is a language model that explains the data; it does not make the predictions.",
                "windows": [{"days": h["horizon_days"], "top5_at_least_one_hit": _pct(h["at_least_one"]),
                             "avg_hits_of_5": round(h["precision"] * h["top_k"], 1), "random_lga_chance": _pct(h["base_rate"])}
                            for h in b.get("horizons", [])],
                "top15_14d_catch_rate": _pct(run.get("hit_rate_top_k", 0)) if run else None,
                "limits": "Based on reports from social media and news, which miss many attacks, especially in remote areas. "
                          "No reports does not mean safe."}

    def web_search(self, query, max_results=8):
        from pipeline import netfetch
        from sources.feeds import parse_feed
        q = urllib.parse.quote(query)
        results, errors = [], []
        try:
            raw = netfetch.get(f"https://news.google.com/rss/search?q={q}&hl=en-NG&gl=NG&ceid=NG:en", timeout=20)
            for p in parse_feed(raw, "google_news", max_items=int(max_results or 8)):
                results.append({"date": p["date"][:10], "text": p["text"][:300], "url": p.get("url")})
        except Exception as e:
            errors.append(f"news search: {e}")
        if not results:
            try:
                html = netfetch.get(f"https://html.duckduckgo.com/html/?q={q}", timeout=20).decode("utf-8", "ignore")
                for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</', html, re.S):
                    url = urllib.parse.unquote(re.sub(r"^.*?uddg=([^&]+).*$", r"\1", m.group(1)))
                    strip = lambda s: re.sub(r"<[^>]+>", "", s).strip()
                    results.append({"text": f"{strip(m.group(2))}. {strip(m.group(3))}"[:300], "url": url})
                    if len(results) >= int(max_results or 8):
                        break
            except Exception as e:
                errors.append(f"web search: {e}")
        out = {"query": query, "results": results}
        if not results:
            out["error"] = "No results (no internet, or the search sites are blocked). " + "; ".join(errors)
        return out

    def save_report(self, text, url=None, date=None, place=None):
        f = DATA / "external_reports.json"
        items = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        if url and any(i.get("url") == url for i in items):
            return {"saved": False, "reason": "already saved"}
        items.append({"id": url or f"endit:{len(items) + 1}", "date": (date or datetime.now().isoformat(timespec="seconds")),
                      "text": text[:1500], "url": url, "place_hint": place, "source": "endit:web",
                      "saved_at": datetime.now().isoformat(timespec="seconds")})
        f.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"saved": True, "total_saved": len(items),
                "note": "Saved for review. It will be added to the map the next time the data is updated."}

    def _in_place(self, x, place):
        if not place:
            return True
        g = self.resolve(place)
        if not g:
            return place.lower() in json.dumps(x, ensure_ascii=False).lower()
        if g.get("lga") and g["precision"] in ("lga", "town", "village") and x.get("lga") == g["lga"]:
            return True
        if g["precision"] == "state" and x.get("state") == g.get("state"):
            return True
        return bool(x.get("lat")) and _km(g["lat"], g["lon"], x["lat"], x["lon"]) <= 40

    @staticmethod
    def _where(x):
        return ", ".join(v for v in (x.get("village"), x.get("lga"), x.get("state"), None if x.get("country") == "NGA" else x.get("country")) if v)

    def success_stories(self, days=90, place=None, limit=8):
        since = (self.latest - timedelta(days=int(days or 90))).isoformat()
        xs = [x for x in self.outcomes.get("success", []) if x["date"] >= since[:16] and self._in_place(x, place)]
        return {"days": int(days or 90), "count": len(xs), "people_rescued_stated": sum(x.get("rescued") or 0 for x in xs),
                "by_kind": dict(Counter(x["label"] for x in xs)),
                "stories": [{"date": x["date"][:10], "what": x["label"], "where": self._where(x), "rescued": x.get("rescued"),
                             "arrested": x.get("arrested"), "summary": x["summary"][:200]} for x in xs[:int(limit or 8)]]}

    def still_missing(self, place=None, limit=10):
        xs = [x for x in self.outcomes.get("captivity", []) if self._in_place(x, place)]
        return {"cases": len(xs), "people_stated": sum(x.get("taken") or 0 for x in xs),
                "note": self.outcomes.get("summary", {}).get("note"),
                "cases_list": [{"kidnapped_on": x["date"][:10], "where": self._where(x), "people": x.get("taken") or "not stated",
                                "days_ago": x["days"], "group": GROUP_NAME.get(x.get("group"), x.get("group"))} for x in xs[:int(limit or 10)]]}

    def fallen_defenders(self, place=None, limit=10):
        xs = [x for x in self.outcomes.get("fallen", []) if self._in_place(x, place)]
        return {"reports": len(xs), "fallen_stated": sum(x["fallen"] for x in xs),
                "honour_roll": [{"date": x["date"][:10], "where": self._where(x), "fallen": x["fallen"], "unit": x["unit"],
                                 "names_reported": x.get("names") or [], "claimed_by_attackers": x.get("claimed_by_attackers")}
                                for x in xs[:int(limit or 10)]]}

    def nearest_help(self, place, kind=None, n=3):
        if not self.trusted:
            return {"error": "Help locations are only available on the trusted map."}
        g = self.resolve(place)
        if not g:
            return {"error": f"I could not find '{place}'."}
        rs = [r for r in self.resources if not kind or r.get("kind") == kind]
        rs = sorted(rs, key=lambda r: _km(g["lat"], g["lon"], r["lat"], r["lon"]))[:max(1, min(int(n or 3), 10))]
        return {"from": g["name"], "help": [{"name": r.get("name"), "kind": r.get("kind"),
                                             "km": round(_km(g["lat"], g["lon"], r["lat"], r["lon"]), 1),
                                             "notes": r.get("notes", "")} for r in rs]}
