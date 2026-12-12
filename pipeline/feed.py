"""The Stories page: one scrollable feed of heroes, rescues, other good news, people still
missing and the latest attack news, each with links to where it was reported.

    python3 pipeline/feed.py             # build app/feed.js from data/ (no internet needed)
    python3 pipeline/feed.py --images    # also look up each news article's preview picture

Inputs: data/outcomes.json, data/events.csv, data/featured.json (stories picked by hand,
with checked news links). Output: data/feed.json and app/feed.js.

Pictures: End It never copies pictures. For a news article it uses the preview picture the
outlet itself publishes for sharing (its og:image), loaded from the outlet's site, and the card
links to the article. Telegram posts get no picture (the export has no media, and channel
pictures are often graphic). Links found inside posts of the main Telegram channel are not used:
most are adverts. Cards about killings or bombings show their picture blurred until tapped.
Victims' names are not added; text is shortened from the report.
"""
import csv
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify import normalize  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA, APP = ROOT / "data", ROOT / "app"
CACHE = DATA / "state" / "preview_images.json"   # url -> picture url ("" = none found); not committed
SENSITIVE = {"killing", "bombing"}
NEWS_DAYS = 45
NEWS_TYPES = {"killing", "kidnapping", "attack", "bombing", "arson", "gunfire", "cattle_rustling", "displacement"}
# news sites also carry crime, politics and sport; keep stories about armed groups and attacks only
SECURITY_RE = re.compile(r"bandit|terror|gunm[ae]n|kidnap|abduct|hostage|captiv|insurg|jihad|boko|iswap|jnim|lakurawa|ansaru|"
                         r"herders|militia|armed\s+(?:men|group)|\battack(?:s|ed)?\b|ambush|\braid|villag|troops|soldiers|vigilante|"
                         r"terroris|djihad|enlev|otage|kidnapp", re.I)
ARMED_RE = re.compile(r"bandit|kidnap|abduct|terror|insurg|jihad|boko|iswap|jnim|lakurawa|ansaru|gunm[ae]n|militia|herders|"
                      r"armed\s+(?:men|group)|djihad", re.I)
OUTLETS = {"premiumtimesng.com": "Premium Times", "dailytrust.com": "Daily Trust", "dailypost.ng": "Daily Post",
           "leadership.ng": "Leadership", "vanguardngr.com": "Vanguard", "channelstv.com": "Channels TV",
           "aljazeera.com": "Al Jazeera", "feeds.bbci.co.uk": "BBC", "bbc.com": "BBC", "france24.com": "France 24",
           "rfi.fr": "RFI", "allafrica.com": "AllAfrica", "africanews.com": "Africanews", "arise.tv": "Arise",
           "pmnewsnigeria.com": "PM News", "thewillnews.com": "The Will", "dailynigerian.com": "Daily Nigerian",
           "theafricareport.com": "The Africa Report", "ripplesnigeria.com": "Ripples Nigeria", "humanglemedia.com": "HumAngle",
           "tribuneonlineng.com": "Nigerian Tribune", "thisdaylive.com": "ThisDay", "guardian.ng": "The Guardian Nigeria",
           "punchng.com": "Punch", "thecable.ng": "TheCable", "sunnewsonline.com": "The Sun", "thesun.ng": "The Sun"}
TELEGRAM = {"HumAngleMedia": "HumAngle (Telegram)", "sahelintel2": "Sahel Intel (Telegram)", "BellumActaNews": "Bellum Acta (Telegram)"}
PRETTY_SRC = {"telegram:D English Alhaji": "Telegram channel D English Alhaji", "community": "Community report (checked by a reviewer)"}


def title_and_body(text, limit=420):
    """First line or sentence as the headline, the rest as a short summary (no 'READ MORE', no links)."""
    t = normalize(html.unescape(text or ""))
    t = re.sub(r"https?://\S+|\[EN:[^\]]*\]", "", t)   # links, and the English keywords added to French news
    t = re.sub(r"[ \t]+", " ", t).strip()
    first, _, rest = t.partition("\n")
    if len(first) > 140 or not rest:
        m = re.match(r"(.{25,140}?[.!?])\s", t.replace("\n", " ") + " ")
        first, rest = (m.group(1), t.replace("\n", " ")[m.end():]) if m else (t[:110].rsplit(" ", 1)[0] + "…", t[110:])
    first = re.sub(r"\s+-\s+[A-Z][\w .&]{2,40}$", "", first.strip())     # "Headline - LEADERSHIP Newspapers"
    body = " ".join(rest.split())
    if body.lower().startswith(first.lower()[:40]):
        body = body[len(first):].strip(" .")
    return first.strip(" .:"), (body[:limit].rsplit(" ", 1)[0] + "…") if len(body) > limit else body


def outlet_of(url, text=""):
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if host == "t.me":
        ch = urlparse(url).path.strip("/").split("/")[0]
        return TELEGRAM.get(ch, f"Telegram: {ch}")
    if host == "news.google.com":   # Google News links: the outlet is at the end of the headline
        m = re.search(r"\s-\s([A-Z][\w .&]{2,40})(?:\.|\n|$)", (text or "").split("\n")[0][:200])
        return m.group(1).strip() if m else "News (via Google News)"
    return next((v for k, v in OUTLETS.items() if host.endswith(k)), host)


def sources_of(row):
    out, seen = [], set()
    for u in (row.get("urls") or "").split("|"):
        name = outlet_of(u, row.get("text")) if u.startswith("http") else None
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, "url": u})
    for s in (row.get("sources") or "").split("|"):
        if s and not s.startswith("news:") and not any(s.split(":", 1)[-1] in o["url"] for o in out):
            out.append({"name": PRETTY_SRC.get(s, s.replace("telegram:", "Telegram: ")), "url": None})
    return out[:4]


def place(r):
    return {"country": r.get("country") or "NGA", "state": r.get("state") or "", "lga": r.get("lga") or "",
            "village": (r.get("villages") or r.get("village") or "").split("|")[0],
            "lat": float(r["lat"]) if r.get("lat") not in (None, "") else None,
            "lon": float(r["lon"]) if r.get("lon") not in (None, "") else None}


def build():
    oc = json.loads((DATA / "outcomes.json").read_text(encoding="utf-8"))
    with open(DATA / "events.csv", encoding="utf-8") as f:
        ev = {r["event_id"]: r for r in csv.DictReader(f)}
    items = []

    def add(kind, x, extra=None):
        r = ev.get(x["event_id"], {})
        title, body = title_and_body(r.get("text", ""))
        items.append({"id": x["event_id"], "kind": kind, "date": x["date"], "title": title, "text": body,
                      **place(x), "verification": x.get("verification"), "sources": sources_of(r),
                      "attack_type": r.get("attack_type"), **(extra or {})})

    for x in oc["fallen"]:
        add("hero", x, {"count": x["fallen"], "unit": x["unit"], "names": x["names"],
                        "claimed_by_attackers": x["claimed_by_attackers"]})
        who = {"Army": "soldier", "Police": "police officer", "Navy": "naval officer", "Air Force": "airman",
               "Community guards": "community guard"}.get(x["unit"], "security officer")
        who = x["names"][0] if x["fallen"] == 1 and x["names"] else f"{x['fallen']} {who}{'s' if x['fallen'] > 1 else ''}"
        where = x["lga"] or x["state"] or ""
        items[-1]["text"] = (items[-1]["title"] + ". " + items[-1]["text"]).strip(". ")[:420]
        items[-1]["title"] = f"{who} fell defending {where}".strip() if where else f"{who} fell in the line of duty"
    for x in oc["success"]:
        add("rescued" if x["kind"] == "rescue" else "success", x,
            {"count": x.get("rescued") or x.get("arrested"), "label": x["label"]})
    for x in oc["captivity"][:60]:
        add("missing", x, {"count": x.get("taken"), "days": x["days"], "group": x.get("group")})
        items[-1]["text"] = ""          # dates, places and numbers only for people still held
    shown = {i["id"] for i in items}
    end = max((r["date"] for r in ev.values()), default="")
    for r in ev.values():
        if r["event_id"] in shown or r["date"] < _days_before(end, NEWS_DAYS) or r["attack_type"] not in NEWS_TYPES:
            continue
        add("news", {"event_id": r["event_id"], "date": r["date"][:16], **r, "verification": r.get("verification")},
            {"count_killed": int(r["killed"]) if r.get("killed") else None,
             "count_kidnapped": int(r["kidnapped"]) if r.get("kidnapped") else None})
    feat = DATA / "featured.json"
    if feat.exists():
        for x in json.loads(feat.read_text(encoding="utf-8")):
            items.append({**x, "featured": True, "village": x.get("village", "")})
    items = [i for i in items if i.get("featured") or i["kind"] in ("missing", "hero")
             or (ARMED_RE if i["kind"] == "success" else SECURITY_RE).search(i["title"] + " " + i["text"])]
    for i in items:   # a headline about people still missing is not a rescue story
        if i["kind"] == "rescued" and re.search(r"missing|hunt\s+for", i["title"], re.I) and not re.search(r"rescu|freed|regain", i["title"], re.I):
            i["kind"] = "news"
    items.sort(key=lambda i: i["date"], reverse=True)
    for i in items:
        i["sensitive"] = i.get("attack_type") in SENSITIVE
    return {"generated_from_data_up_to": end, "summary": oc["summary"], "items": items}


def _days_before(iso, days):
    from datetime import datetime, timedelta
    return (datetime.fromisoformat(iso) - timedelta(days=days)).isoformat() if iso else ""


def preview_image(url):
    """The outlet's own sharing picture for an article (og:image), or '' if none."""
    from netfetch import get
    try:
        page = get(url, timeout=12)[:400_000].decode("utf-8", "ignore")
    except Exception:
        return ""
    for rx in (r'<meta[^>]+property=["\']og:image(?::url)?["\'][^>]*content=["\']([^"\']+)',
               r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:image["\']',
               r'<meta[^>]+name=["\']twitter:image["\'][^>]*content=["\']([^"\']+)'):
        m = re.search(rx, page, re.I)
        if m and m.group(1).startswith("https://"):
            return html.unescape(m.group(1))
    return ""


def add_images(feed, limit=250):
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    wanted = []
    for i in feed["items"]:
        if i["kind"] == "missing":
            continue
        for s in i["sources"]:
            u = s["url"]
            if u and urlparse(u).netloc not in ("t.me", "news.google.com") and u not in cache and u not in wanted:
                wanted.append(u)
    wanted = wanted[:limit]
    if wanted:
        print(f"looking up preview pictures for {len(wanted)} article(s)...")
        with ThreadPoolExecutor(8) as pool:
            for u, img in zip(wanted, pool.map(preview_image, wanted)):
                cache[u] = img
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, indent=0), encoding="utf-8")
    return cache


def main():
    feed = build()
    cache = add_images(feed) if "--images" in sys.argv else (
        json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {})
    for i in feed["items"]:
        if i["kind"] != "missing" and not i.get("image"):
            i["image"] = next((cache[s["url"]] for s in i["sources"] if s["url"] and cache.get(s["url"])), None)
            if i["image"]:
                i["image_credit"] = next(s["name"] for s in i["sources"] if s["url"] and cache.get(s["url"]))
    (DATA / "feed.json").write_text(json.dumps(feed, ensure_ascii=False, indent=0), encoding="utf-8")
    (APP / "feed.js").write_text("window.BB_FEED = " + json.dumps(feed, ensure_ascii=False) + ";\n", encoding="utf-8")
    kinds = {}
    for i in feed["items"]:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    print("feed:", kinds, "with pictures:", sum(1 for i in feed["items"] if i.get("image")))


if __name__ == "__main__":
    main()
