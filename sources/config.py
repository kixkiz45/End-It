"""Reads data/sources.json, the one file that lists every news feed, search,
forum and Telegram channel. Edit that file to add or remove sources; no code
changes needed. Set BB_SOURCES=/path/to/other.json to use a different file.

If the file is missing or broken, a small built-in default keeps the agent
working (and a one-line warning says so).
"""
import json
import os
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "sources.json"

DEFAULT = {
    "rss_feeds": [
        {"name": "Premium Times", "url": "https://www.premiumtimesng.com/feed", "lang": "en"},
        {"name": "Daily Trust", "url": "https://dailytrust.com/feed/", "lang": "en"},
        {"name": "HumAngle", "url": "https://humanglemedia.com/feed/", "lang": "en"},
    ],
    "google_news": {"enabled": True, "when": "7d",
                    "editions": {"en": {"hl": "en-NG", "gl": "NG", "ceid": "NG:en"},
                                 "fr": {"hl": "fr", "gl": "FR", "ceid": "FR:fr"}},
                    "queries": [{"q": "bandits attack village Nigeria", "lang": "en"},
                                {"q": "Boko Haram attack Borno", "lang": "en"}]},
    "reddit": {"enabled": False},
    "nairaland": {"enabled": False},
    "reliefweb": {"enabled": False},
    "acled": {"countries": ["Nigeria"], "days_back": 30},
    "telegram_channels": [],
    "telegram_web_preview": {"enabled": True, "max_pages_per_channel": 1},
}

_warned = False


def load(path=None):
    """Return the sources config as a dict (never raises)."""
    global _warned
    p = Path(path or os.environ.get("BB_SOURCES") or PATH)
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            raise ValueError("top level must be an object")
    except Exception as e:
        if not _warned:
            print(f"  [config] could not read {p} ({e}); using built-in defaults")
            _warned = True
        return dict(DEFAULT)
    out = dict(DEFAULT)
    out.update(cfg)
    return out


def enabled(entry):
    """Entries are on unless they say "enabled": false."""
    return not isinstance(entry, dict) or entry.get("enabled", True) is not False
