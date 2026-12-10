"""ReliefWeb (UN OCHA) - humanitarian situation reports, flash updates and news
for Nigeria and the Sahel. Free, no key, but every request must carry an
"appname" that ReliefWeb has approved.

1. Request an appname (short form, free): https://apidoc.reliefweb.int/#appname
2. Put it in data/sources.json -> "reliefweb": {"appname": "..."}
   or export RELIEFWEB_APPNAME=...

Posts are tagged "reliefweb" and carry "hint_country".
"""
import json
import os
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import config
from .base import SeenIds, Source
from .feeds import parse_date, strip_html

API = "https://api.reliefweb.int/v2/reports"
DEFAULT_COUNTRIES = ["Nigeria", "Niger", "Mali", "Burkina Faso", "Benin", "Togo", "Cameroon", "Chad"]
FIELDS = ["title", "url", "url_alias", "date.created", "date.original", "source.shortname",
          "primary_country.name", "country.name", "body"]


def build_url(appname, countries, since, limit=100, query=None, api=API):
    """GET form of the ReliefWeb filter syntax (works through curl fallback too)."""
    q = [("appname", appname), ("limit", str(limit)), ("sort[]", "date.created:desc"),
         ("filter[operator]", "AND"),
         ("filter[conditions][0][field]", "primary_country.name"),
         ("filter[conditions][0][operator]", "OR")]
    q += [("filter[conditions][0][value][]", c) for c in countries]
    q += [("filter[conditions][1][field]", "date.created"),
          ("filter[conditions][1][value][from]", since)]
    q += [("fields[include][]", f) for f in FIELDS]
    if query:
        q += [("query[value]", query), ("query[operator]", "OR")]
    return api + "?" + urllib.parse.urlencode(q)


def parse_reports(data, now=None):
    """ReliefWeb JSON -> posts."""
    doc = json.loads(data)
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    out = []
    for item in doc.get("data", []):
        f = item.get("fields") or {}
        title = strip_html(f.get("title", ""))
        if not title:
            continue
        body = strip_html(f.get("body", ""))[:700]
        dates = f.get("date") or {}
        dt = parse_date(dates.get("original") or dates.get("created")) or now
        src = ", ".join(s.get("shortname", "") for s in f.get("source") or [] if s.get("shortname"))
        pc = f.get("primary_country") or {}
        country = pc.get("name") if isinstance(pc, dict) else None
        text = f"{title}. {body}".strip(" .") if body else title
        if src:
            text += f" (via {src})"
        url = f.get("url_alias") or f.get("url") or item.get("href")
        post = {"id": f"reliefweb:{item.get('id') or url}", "date": dt.isoformat(timespec="seconds"),
                "text": text, "source": "reliefweb", "url": url}
        if country:
            post["hint_country"] = country
        out.append(post)
    return out


class ReliefWebSource(Source):
    name = "reliefweb"

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg

    def fetch(self):
        rc = (self.cfg or config.load()).get("reliefweb") or {}
        if not config.enabled(rc):
            self.stats = {"note": "skipped: disabled in data/sources.json"}
            return []
        appname = os.environ.get("RELIEFWEB_APPNAME") or rc.get("appname")
        if not appname:
            self.stats = {"note": "skipped: needs a free appname (https://apidoc.reliefweb.int/#appname), "
                                  "then set RELIEFWEB_APPNAME or reliefweb.appname in data/sources.json"}
            return []
        since = (datetime.now(timezone.utc) - timedelta(days=rc.get("days_back", 14))).strftime("%Y-%m-%dT00:00:00+00:00")
        url = build_url(appname, rc.get("countries") or DEFAULT_COUNTRIES, since,
                        limit=rc.get("limit", 100), query=rc.get("query"), api=rc.get("api", API))
        seen = SeenIds(self, keep=5000)
        posts = []

        def handle(data):
            for p in parse_reports(data):
                if seen.add(p["id"]):
                    posts.append(p)

        self.run_requests([(url, handle)])
        seen.save()
        return posts
