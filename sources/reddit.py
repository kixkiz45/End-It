"""Reddit subreddit searches via Reddit's public RSS/Atom feeds (best effort).

NOTE: Reddit announced it would switch off RSS feeds and keyless JSON on
13 November 2026, so this source is disabled by default in data/sources.json
("reddit": {"enabled": false}). The parser stays so it can be switched back on
if feeds return, or pointed at a mirror that serves the same Atom format.

Posts are tagged "reddit:r/<subreddit>".
"""
import urllib.parse

from . import config
from .base import SeenIds, Source
from .feeds import parse_feed

SEARCH_URL = "https://www.reddit.com/r/{sub}/search.rss?{qs}"


def search_url(sub, query, period="week"):
    qs = urllib.parse.urlencode({"q": query, "restrict_sr": "on", "sort": "new", "t": period})
    return SEARCH_URL.format(sub=urllib.parse.quote(sub), qs=qs)


class RedditSource(Source):
    name = "reddit"

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg

    def fetch(self):
        rc = (self.cfg or config.load()).get("reddit") or {}
        if not config.enabled(rc) or not rc.get("subreddits"):
            self.stats = {"note": "skipped: disabled in data/sources.json (Reddit ended public RSS in Nov 2026)"}
            return []
        seen = SeenIds(self)
        posts = []

        def handler_for(sub):
            def handle(data):
                for p in parse_feed(data, f"reddit:r/{sub}", max_items=100):
                    if seen.add(p["id"]):
                        posts.append(p)
            return handle

        jobs = [(search_url(sub, q, rc.get("period", "week")), handler_for(sub))
                for sub in rc["subreddits"] for q in rc.get("queries", ["bandits"])]
        self.run_requests(jobs)
        seen.save()
        return posts
