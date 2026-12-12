"""LIVE Telegram channels.

Which channels: TELEGRAM_CHANNELS="name1,name2" if set, otherwise the
"telegram_channels" list in data/sources.json (edit that file to add more).
An entry is a public "username", or, for a channel you have joined, its exact
"title" with "api_only": true (read through your own account, never the web).
"title_from_export": true takes the title from the local ChatExport_<title> folder,
so a channel's name never has to be written into the repo.

Two ways to read them:

* No setup (default): public channels have a web preview at
  https://t.me/s/<channel>. We read the latest ~20 messages of each channel from
  there. Works only for public channels that have the preview turned on.
* Full API (more history, channels you have joined):
  1. Get api_id and api_hash at https://my.telegram.org  (API development tools).
  2. Double-click "Connect Telegram.command": it makes private/telegram.env for the
     two keys, installs telethon and logs in once (phone number + login code).
  3. After that every news run (python3 run_pipeline.py --news) reads the channels.

Messages come out in the same shape as the HTML export (source "telegram:<channel>"),
so the rest of the pipeline (classify -> geocode -> risk -> alerts) needs no changes.
"""
import os
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from . import config
from .base import Source
from .feeds import parse_date

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
ROOT = Path(__file__).resolve().parent.parent
KEYS_FILE = ROOT / "private" / "telegram.env"   # never committed
LOGIN_HINT = 'not logged in to Telegram yet: double-click "Connect Telegram.command"'


def load_keys(path=KEYS_FILE):
    """TELEGRAM_API_ID / TELEGRAM_API_HASH from private/telegram.env (the environment wins)."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return os.environ.get("TELEGRAM_API_ID", "").strip(), os.environ.get("TELEGRAM_API_HASH", "").strip()


def export_title(root=None):
    """Channel title from the Telegram export folder name ("ChatExport_<title>"), or None."""
    for d in sorted(Path(root or ROOT).glob("ChatExport_*")):
        if d.is_dir():
            return d.name[len("ChatExport_"):].strip() or None
    return None


def _clean(name):
    return (name or "").strip().lstrip("@").replace("https://t.me/", "").replace("t.me/", "").strip("/")


def channel_list(cfg=None):
    """Usernames to follow: env first, then data/sources.json."""
    env = os.environ.get("TELEGRAM_CHANNELS", "")
    if env.strip():
        names = [c.strip() for c in env.split(",")]
    else:
        names = []
        for c in (cfg or config.load()).get("telegram_channels", []):
            c = {"username": c} if isinstance(c, str) else c
            if config.enabled(c) and not c.get("api_only"):
                names.append(c.get("username") or "")
    out = []
    for n in map(_clean, names):
        if USERNAME_RE.match(n) and n not in out:
            out.append(n)
    return out


def api_channels(cfg=None):
    """Channels to read through the API: public usernames plus joined channels found by title.

    Each is {"key": cursor key, "username" or "title", "source", "link", "start_after_id"}.
    """
    out = [{"key": n, "username": n, "source": f"telegram:{n}", "link": True, "start_after_id": 0}
           for n in channel_list(cfg)]
    if os.environ.get("TELEGRAM_CHANNELS", "").strip():
        return out
    for c in (cfg or config.load()).get("telegram_channels", []):
        if not (isinstance(c, dict) and c.get("api_only") and config.enabled(c)):
            continue
        user = _clean(c.get("username"))
        title = ((export_title() if c.get("title_from_export") else c.get("title")) or "").strip()
        if not (USERNAME_RE.match(user) or title):
            continue
        key = c.get("key") or user or title
        out.append({"key": key, "username": user if USERNAME_RE.match(user) else None, "title": title or None,
                    "source": c.get("source") or f"telegram:{title or user}",
                    "link": c.get("link_posts", True) is not False, "start_after_id": int(c.get("start_after_id") or 0)})
    return out


def find_by_title(client, titles):
    """Joined channels whose title matches (case-insensitive) -> {title: entity}."""
    want = {t.casefold(): t for t in titles if t}
    found = {}
    if want:
        for d in client.iter_dialogs():
            t = (d.name or "").strip().casefold()
            if d.is_channel and t in want and want[t] not in found:
                found[want[t]] = d.entity
    return found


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
    """Telethon API when keys are set and the account is logged in, otherwise the keyless web preview."""
    name = "telegram:live"

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg
        self.mode = None

    def session_path(self):
        return str(self._cursor_path().with_suffix(".session"))   # data/state: never committed

    def _web(self, note=None):
        self.mode = "web"
        web = TelegramWebSource(self.cfg, channel_list(self.cfg))
        posts = web.fetch()
        self.stats = dict(web.stats or {})
        if note:
            self.stats["note"] = f"{note}; " + self.stats.get("note", "public previews only")
        return posts

    def fetch(self):
        channels = api_channels(self.cfg)
        api_id, api_hash = load_keys()
        if not channels:
            self.stats = {"note": "skipped: no channels (set TELEGRAM_CHANNELS or telegram_channels in data/sources.json)"}
            return []
        if not (api_id and api_hash):
            return self._web()
        try:
            from telethon.sync import TelegramClient
        except ImportError:
            return self._web("telethon not installed (double-click Connect Telegram.command)")
        client = TelegramClient(self.session_path(), int(api_id), api_hash)
        client.connect()
        try:
            if not client.is_user_authorized():    # never ask for a code in a background run
                return self._web(LOGIN_HINT)
            self.mode = "api"
            return self._read(client, channels)
        finally:
            client.disconnect()

    def _read(self, client, channels):
        cursor = self.load_cursor(default={})
        by_title = find_by_title(client, [c["title"] for c in channels if not c.get("username")])
        posts, failed = [], []
        for c in channels:
            peer = c.get("username") or by_title.get(c.get("title"))
            if peer is None:
                failed.append(f'{c["key"]}: not found among your joined channels')
                continue
            try:
                last = cursor.get(c["key"], c["start_after_id"])
                for m in client.iter_messages(peer, min_id=last, limit=None if last else 500):
                    if m.message:
                        ch = c["key"]
                        post = {"id": f"{ch}/{m.id}", "date": m.date.replace(tzinfo=None).isoformat(timespec="seconds"),
                                "text": m.message, "source": c["source"]}
                        if c["link"] and c.get("username"):
                            post["url"] = f"https://t.me/{c['username']}/{m.id}"
                        posts.append(post)
                    cursor[c["key"]] = max(cursor.get(c["key"], last), m.id)
            except Exception as e:   # renamed/private channel must not stop the others
                failed.append(f'{c["key"]}: {str(e)[:80]}')
        self.save_cursor(cursor)
        self.stats = {"note": f"API: {len(channels) - len(failed)}/{len(channels)} channels ok"
                              + (f"; failed {', '.join(failed)}" if failed else "")}
        return posts
