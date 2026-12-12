"""Parse a Telegram Desktop HTML export into a list of posts.

Stdlib only. Usage:
    python3 pipeline/parse_export.py "<export folder>" data/posts.json
"""
import json
import re
import sys
from datetime import datetime

SOURCE = "telegram:source-channel"   # the channel is never named in the app or the repo
from html.parser import HTMLParser
from pathlib import Path


class _ExportParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.posts = []
        self._cur = None
        self._depth = 0          # div depth inside current message
        self._text_depth = None  # depth at which the .text div opened
        self._text_parts = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "") or ""
        if tag == "div" and cls.startswith("message default"):
            self._cur = {"id": a.get("id", ""), "date": None, "text": "", "media": None}
            self._depth = 1
            return
        if self._cur is None:
            return
        if tag == "div":
            self._depth += 1
            if "date details" in cls and a.get("title"):
                self._cur["date"] = a["title"]
            elif cls == "text" and self._text_depth is None:
                self._text_depth = self._depth
                self._text_parts = []
            elif "media_" in cls and self._cur["media"] is None:
                m = re.search(r"media_(\w+)", cls)
                self._cur["media"] = m.group(1) if m else "media"
        elif tag == "br" and self._text_depth is not None:
            self._text_parts.append("\n")
        elif tag == "a" and self._text_depth is not None and a.get("href", "").startswith("http"):
            self._cur.setdefault("links", []).append(a["href"])

    def handle_endtag(self, tag):
        if self._cur is None or tag != "div":
            return
        if self._text_depth is not None and self._depth == self._text_depth:
            self._cur["text"] = "".join(self._text_parts).strip()
            self._text_depth = None
        self._depth -= 1
        if self._depth == 0:
            self.posts.append(self._cur)
            self._cur = None

    def handle_data(self, data):
        if self._text_depth is not None:
            self._text_parts.append(data)


def _iso(title):
    # "3 September 2025, 11:22:43" (newer exports append " UTC+01:00")
    if not title:
        return None
    base = title.split(" UTC")[0]
    try:
        return datetime.strptime(base, "%d %B %Y, %H:%M:%S").isoformat()
    except ValueError:
        try:
            return datetime.strptime(base, "%d.%m.%Y %H:%M:%S").isoformat()
        except ValueError:
            return None


def parse_folder(folder):
    files = sorted(Path(folder).glob("messages*.html"),
                   key=lambda p: int(re.sub(r"\D", "", p.stem) or 1))
    posts = []
    for f in files:
        p = _ExportParser()
        p.feed(f.read_text(encoding="utf-8"))
        for post in p.posts:
            post["date"] = _iso(post["date"])
            post["source"] = SOURCE
            post["file"] = f.name
            posts.append(post)
    return posts


if __name__ == "__main__":
    folder, out = sys.argv[1], sys.argv[2]
    posts = parse_folder(folder)
    Path(out).write_text(json.dumps(posts, ensure_ascii=False, indent=1), encoding="utf-8")
    with_text = sum(1 for p in posts if p["text"])
    print(f"{len(posts)} posts, {with_text} with text -> {out}")
