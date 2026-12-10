"""LIVE Telegram channels.

Which channels: TELEGRAM_CHANNELS="name1,name2" if set, otherwise the
"telegram_channels" list in data/sources.json (edit that file to add more).

Two ways to read them:

* No setup (default): public channels have a web preview at
  https://t.me/s/<channel>. We read the latest ~20 messages of each channel from
  there. Works only for public channels that have the preview turned on.
* Full API (more history, private channels you have joined):
  1. Get api_id and api_hash at https://my.telegram.org  (API development tools).
  2. pip install telethon
  3. export TELEGRAM_API_ID=...  TELEGRAM_API_HASH=...
  4. python3 agents/news_agent.py   (first run asks for your phone + login code once)

Messages come out in the same shape as the HTML export (source "telegram:<channel>"),
so the rest of the pipeline (classify -> geocode -> risk -> alerts) needs no changes.
"""
import os
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

from . import config
from .base import Source
from .feeds import parse_date

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def channel_list(cfg=None):
    """Usernames to follow: env first, then data/sources.json."""
    env = os.environ.get("TELEGRAM_CHANNELS", "")
    if env.strip():
        names = [c.strip() for c in env.split(",")]
    else:
        names = []
        for c in (cfg or config.load()).get("telegram_channels", []):
            c = {"username": c} if isinstance(c, str) else c
            if config.enabled(c):
                names.append((c.get("username") or "").strip())
    out = []
    for n in names:
        n = n.lstrip("@").replace("https://t.me/", "").replace("t.me/", "").strip("/")
        if USERNAME_RE.match(n) and n not in out:
            out.append(n)
    return out


class _PreviewParser(HTMLParser):
    """Parse https://t.me/s/<channel>: messages with id, text and time."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.messages = []
        self._cur = None
        self._depth = 0          # div nesting inside the message text
        self._buf = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "div" and a.get("data-post") and "tgme_widget_message" in cls.split():
            self._cur = {"post": a["data-post"], "text": "", "date": None}
            self.messages.append(self._cur)
            return
        if self._cur is None:
            return
        if self._buf is not None:
            if tag == "div":
                self._depth += 1
            elif tag == "br":
                self._buf.append("\n")
        elif tag == "div" and "js-message_text" in cls.split() and not self._cur["text"]:
            self._buf, self._depth = [], 0
        elif tag == "time" and a.get("datetime") and self._cur["date"] is None:
            self._cur["date"] = a["datetime"]

    def handle_endtag(self, tag):
        if self._buf is not None and tag == "div":
            if self._depth == 0:
                self._cur["text"] = "\n".join(" ".join(l.split()) for l in "".join(self._buf).split("\n")).strip()
                self._buf = None
            else:
                self._depth -= 1

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)


def parse_preview(html, channel=None, min_id=0):
    """t.me/s/<channel> HTML -> posts newer than min_id (oldest first)."""
    p = _PreviewParser()
    p.feed(html if isinstance(html, str) else html.decode("utf-8", "replace"))
    p.close()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    out = []
    for m in p.messages:
        ch, _, mid = m["post"].rpartition("/")
        if not mid.isdigit() or not m["text"]:
            continue
        ch = channel or ch
        if int(mid) <= min_id:
            continue
        dt = parse_date(m["date"]) or now
        out.append({"id": f"{ch}/{mid}", "date": dt.isoformat(timespec="seconds"), "text": m["text"],
                    "source": f"telegram:{ch}", "url": f"https://t.me/{ch}/{mid}", "msg_id": int(mid)})
    return out


class TelegramWebSource(Source):
    """Keyless: public channel web previews."""
    name = "telegram:web"

    def __init__(self, cfg=None, channels=None):
        super().__init__()
        self.cfg, self.channels = cfg, channels

    def fetch(self):
        cfg = self.cfg or config.load()
        wp = cfg.get("telegram_web_preview") or {}
        channels = self.channels if self.channels is not None else channel_list(cfg)
        if not config.enabled(wp) or not channels:
            self.stats = {"note": "skipped: no channels (add them to telegram_channels in data/sources.json)"}
            return []
        cursor = self.load_cursor(default={})
        posts = []

        def handler_for(ch):
            def handle(data):
                got = parse_preview(data, channel=ch, min_id=cursor.get(ch, 0))
                if not got and b"tgme_widget_message" not in (data if isinstance(data, bytes) else data.encode()):
                    raise ValueError("no public preview (private channel, wrong name, or preview off)")
                for p in got:
                    cursor[ch] = max(cursor.get(ch, 0), p.pop("msg_id"))
                    posts.append(p)
            return handle

        self.run_requests([(f"https://t.me/s/{ch}", handler_for(ch)) for ch in channels])
        self.save_cursor(cursor)
        return posts


class TelegramLiveSource(Source):
    """Telethon API when credentials are set, otherwise the keyless web preview."""
    name = "telegram:live"

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg
        self.mode = None

    def fetch(self):
        channels = channel_list(self.cfg)
        api_id, api_hash = os.environ.get("TELEGRAM_API_ID"), os.environ.get("TELEGRAM_API_HASH")
        if not channels:
            self.stats = {"note": "skipped: no channels (set TELEGRAM_CHANNELS or telegram_channels in data/sources.json)"}
            return []
        telethon = None
        if api_id and api_hash:
            try:
                from telethon.sync import TelegramClient as telethon
            except ImportError:
                print("  [telegram] telethon not installed (pip3 install telethon); using public web previews")
        if telethon is None:
            self.mode = "web"
            web = TelegramWebSource(self.cfg, channels)
            posts = web.fetch()
            self.stats = web.stats
            return posts
        self.mode = "api"
        cursor = self.load_cursor(default={})
        posts, failed = [], []
        session = str(self._cursor_path().with_suffix(".session"))
        with telethon(session, int(api_id), api_hash) as client:
            for ch in channels:
                try:
                    last = cursor.get(ch, 0)
                    for m in client.iter_messages(ch, min_id=last, limit=None if last else 500):
                        if m.message:
                            posts.append({"id": f"{ch}/{m.id}", "date": m.date.replace(tzinfo=None).isoformat(timespec="seconds"),
                                          "text": m.message, "source": f"telegram:{ch}", "url": f"https://t.me/{ch}/{m.id}"})
                        cursor[ch] = max(cursor.get(ch, 0), m.id)
                except Exception as e:   # renamed/private channel must not stop the others
                    failed.append(f"{ch}: {str(e)[:80]}")
        self.save_cursor(cursor)
        self.stats = {"note": f"API: {len(channels) - len(failed)}/{len(channels)} channels ok"
                              + (f"; failed {', '.join(failed)}" if failed else "")}
        return posts
