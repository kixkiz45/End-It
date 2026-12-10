"""Nairaland forum (Nigeria's biggest forum) - topic titles from search results
and board front pages (best effort HTML parsing, stdlib only).

Configured in data/sources.json "nairaland": search terms, boards to scan, and
the search URL template (change it there if Nairaland changes its URLs).
Forum posts are unverified: a topic title is a lead, not a confirmed event.

Posts are tagged "nairaland". Each topic id is returned once.
"""
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

from . import config
from .base import SeenIds, Source

BASE = "https://www.nairaland.com"
SEARCH_TEMPLATE = BASE + "/search?q={q}&board=0"
TOPIC_RE = re.compile(r"^(?:https?://(?:www\.)?nairaland\.com)?/(\d{4,})/([a-z0-9][a-z0-9-]*)(?:/\d+)?/?(?:#\d+)?$", re.I)
DATE_RE = re.compile(r"(\d{1,2}):(\d{2})\s*([ap]m)(?:\s+On\s+([A-Z][a-z]{2})\s+(\d{1,2})(?:,\s*(\d{4}))?)?", re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
                                      "sep", "oct", "nov", "dec"], 1)}
WAT = timedelta(hours=1)   # Nairaland shows Nigerian time (UTC+1)


def parse_nairaland_date(text, now=None):
    """'1:05pm On Dec 08' / '1:05pm On Dec 08, 2023' / '1:05pm' (today) -> naive UTC datetime."""
    m = DATE_RE.search(text or "")
    if not m:
        return None
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    local_now = now + WAT
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0)
    minute = int(m.group(2))
    if m.group(4):
        month = MONTHS.get(m.group(4).lower())
        if not month:
            return None
        year = int(m.group(6)) if m.group(6) else local_now.year
        try:
            dt = datetime(year, month, int(m.group(5)), hour, minute)
        except ValueError:
            return None
        if not m.group(6) and dt > local_now + timedelta(days=1):
            dt = dt.replace(year=year - 1)
    else:
        dt = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return dt - WAT


class _TopicParser(HTMLParser):
    """Collect (topic_id, title, url, row_text) from Nairaland listing HTML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []           # list of (anchors, text)
        self._anchors, self._text = [], []
        self._a = None           # [href, text] while inside a topic <a>

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._flush()
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            self._a = [href, []] if TOPIC_RE.match(href) else None

    def handle_endtag(self, tag):
        if tag == "a" and self._a is not None:
            self._anchors.append((self._a[0], " ".join("".join(self._a[1]).split())))
            self._a = None
        elif tag in ("tr", "table"):
            self._flush()

    def handle_data(self, data):
        self._text.append(data)
        if self._a is not None:
            self._a[1].append(data)

    def _flush(self):
        if self._anchors:
            self.rows.append((self._anchors, " ".join("".join(self._text).split())))
        self._anchors, self._text = [], []

    def close(self):
        super().close()
        self._flush()


def parse_topics(html, now=None):
    """HTML -> list of dicts {id, title, url, date (datetime|None)}; one per topic."""
    p = _TopicParser()
    p.feed(html if isinstance(html, str) else html.decode("utf-8", "replace"))
    p.close()
    out, seen = [], set()
    for anchors, text in p.rows:
        dt = parse_nairaland_date(text, now=now)
        for href, title in anchors:
            m = TOPIC_RE.match(href)
            if not title or title.isdigit() or len(title) < 12:
                continue
            tid = m.group(1)
            if tid in seen:
                continue
            seen.add(tid)
            out.append({"id": tid, "title": title, "url": f"{BASE}/{tid}/{m.group(2)}", "date": dt})
            break   # one topic per row; other links in the row are page numbers/boards
    return out


class NairalandSource(Source):
    name = "nairaland"

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg

    def fetch(self):
        nc = (self.cfg or config.load()).get("nairaland") or {}
        if not config.enabled(nc):
            self.stats = {"note": "skipped: disabled in data/sources.json"}
            return []
        days_back = nc.get("days_back", 7)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        cutoff = now - timedelta(days=days_back)
        seen = SeenIds(self)
        # Topic ids only grow. An undated topic (page layout changed) is kept only
        # if its id is newer than every topic seen on earlier runs.
        newest_before = max((int(i[3:]) for i in seen.order if i.startswith("nl:") and i[3:].isdigit()), default=None)
        posts = []

        def handle(data):
            for t in parse_topics(data, now=now):
                if t["date"] is None:
                    if newest_before is None or int(t["id"]) <= newest_before:
                        continue
                elif t["date"] < cutoff:
                    continue
                if not seen.add("nl:" + t["id"]):
                    continue
                posts.append({"id": "nairaland:" + t["id"], "date": (t["date"] or now).isoformat(timespec="seconds"),
                              "text": t["title"], "source": "nairaland", "url": t["url"]})

        template = nc.get("search_url_template") or SEARCH_TEMPLATE
        jobs = [(template.format(q=urllib.parse.quote_plus(q)), handle) for q in nc.get("searches", [])]
        jobs += [(f"{BASE}/{b.strip('/')}", handle) for b in nc.get("boards", [])]
        self.run_requests(jobs)
        seen.save()
        return posts
