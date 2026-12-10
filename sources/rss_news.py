"""News via RSS/Atom (stdlib only): Google News searches plus the outlets and
reporters listed in data/sources.json ("rss_feeds" and "google_news").

No API key needed. Each item becomes a post; the classifier decides whether it
is a security incident. Posts are tagged "news:<site>" (e.g. news:dailytrust.com)
or "news:google" for Google News searches.
"""
import urllib.parse

from . import config
from .base import SeenIds, Source, host_of
from .feeds import parse_feed


def google_news_url(q, edition, when="7d"):
    params = {"q": f"{q} when:{when}" if when else q}
    params.update(edition)
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)


class RssNewsSource(Source):
    name = "news:rss"

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg

    def jobs_spec(self):
        """[(url, source_name, lang)] from the config."""
        cfg = self.cfg or config.load()
        out = []
        gn = cfg.get("google_news") or {}
        if config.enabled(gn):
            editions = gn.get("editions") or config.DEFAULT["google_news"]["editions"]
            for q in gn.get("queries", []):
                q = {"q": q} if isinstance(q, str) else q
                if not config.enabled(q) or not q.get("q"):
                    continue
                lang = q.get("lang", "en")
                ed = editions.get(lang) or editions.get("en")
                out.append((google_news_url(q["q"], ed, gn.get("when", "7d")), "news:google", lang))
        for f in cfg.get("rss_feeds", []):
            f = {"url": f} if isinstance(f, str) else f
            if config.enabled(f) and f.get("url"):
                out.append((f["url"], "news:" + host_of(f["url"]), f.get("lang", "en")))
        return out

    def fetch(self):
        cfg = self.cfg or config.load()
        max_items = (cfg.get("settings") or {}).get("max_items_per_feed", 60)
        seen = SeenIds(self)
        posts = []

        def handler_for(name, lang):
            def handle(data):
                for p in parse_feed(data, name, lang=lang, max_items=max_items):
                    if seen.add(p["id"]):
                        posts.append(p)
            return handle

        self.run_requests([(u, handler_for(n, l)) for u, n, l in self.jobs_spec()])
        seen.save()
        return posts
