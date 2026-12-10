"""Common shape for every data source (Telegram export, live Telegram, news, ACLED...).

Every source returns a list of "posts" in the same format the pipeline already
understands, so adding a source never changes the pipeline:

    {"id": str, "date": "YYYY-MM-DDTHH:MM:SS", "text": str, "source": str, "url": str|None}

Optionally a source can add structured hints the geocoder will use:
    "hint_state", "hint_lga", "hint_lat", "hint_lon", "hint_country"
and "lang" ("en", "fr", "ha") for reports not written in English.

This module also holds the shared network etiquette every web source uses:
polite per-host rate limiting, short timeouts, a global time budget (so the
launcher never hangs) and a quick "looks offline" bail-out.
"""
import hashlib
import json
import re
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "data" / "state"

if str(ROOT / "pipeline") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipeline"))
import netfetch  # noqa: E402  (urllib first, then system curl - needed on Macs)

# ---------------------------------------------------------------- etiquette
MIN_INTERVAL = 1.0          # seconds between two requests to the same host
DEFAULT_TIMEOUT = 20        # seconds per request
OFFLINE_AFTER = 3           # connection failures with no success at all -> assume offline
MAX_WORKERS = 8             # hosts fetched in parallel
_last_hit = {}              # host -> time.monotonic() of last request
_hit_lock = threading.Lock()
_deadline = None            # time.monotonic() after which no new request starts


class BudgetExceeded(RuntimeError):
    pass


def set_deadline(seconds_from_now):
    """Stop starting new downloads after this many seconds (None = no limit)."""
    global _deadline
    _deadline = None if seconds_from_now is None else time.monotonic() + seconds_from_now


def configure(settings):
    """Apply data/sources.json "settings" (timeouts, per-host pause)."""
    global MIN_INTERVAL, DEFAULT_TIMEOUT
    settings = settings or {}
    MIN_INTERVAL = float(settings.get("min_seconds_between_requests_per_host", MIN_INTERVAL))
    DEFAULT_TIMEOUT = int(settings.get("timeout_seconds", DEFAULT_TIMEOUT))


def time_left():
    return None if _deadline is None else _deadline - time.monotonic()


def _download(url, data=None, timeout=20):
    """The one place that touches the network (tests replace this)."""
    return netfetch.get(url, data=data, timeout=timeout)


def polite_get(url, data=None, timeout=None):
    """Download with a per-host pause, a timeout and the global time budget."""
    timeout = timeout or DEFAULT_TIMEOUT
    left = time_left()
    if left is not None and left <= 1:
        raise BudgetExceeded("time budget used up")
    host = urllib.parse.urlparse(url).netloc
    with _hit_lock:     # reserve this host's next slot
        now = time.monotonic()
        slot = max(now, _last_hit.get(host, -1e9) + MIN_INTERVAL)
        if left is not None and slot - now >= left - 1:
            raise BudgetExceeded("time budget used up")
        _last_hit[host] = slot
    if slot > now:
        time.sleep(slot - now)
    if left is not None:
        timeout = max(2, min(timeout, int((left - 1) / 2)))   # netfetch may retry once with curl
    return _download(url, data=data, timeout=timeout)


# ---------------------------------------------------------------- sources
class Source:
    name = "base"

    def __init__(self):
        self.stats = {}

    def fetch(self):
        """Return new posts since the last run. Must be safe to call repeatedly."""
        raise NotImplementedError

    # simple per-source cursor storage (last seen id / date)
    def _cursor_path(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        return STATE_DIR / f"{re.sub(r'[^a-z0-9]+', '_', self.name.lower())}.json"

    def load_cursor(self, default=None):
        p = self._cursor_path()
        try:
            return json.loads(p.read_text()) if p.exists() else default
        except ValueError:      # corrupt cursor file: start over rather than crash
            return default

    def save_cursor(self, value):
        self._cursor_path().write_text(json.dumps(value))

    def run_requests(self, jobs, workers=MAX_WORKERS):
        """Run (url, handler) jobs politely. handler(bytes) parses one response.

        Different hosts are fetched in parallel; requests to the same host are
        sequential and at least MIN_INTERVAL apart. One bad URL never stops the
        rest, but if the first few all fail to connect we assume there is no
        internet and stop. Fills self.stats and returns it.
        """
        st = {"requests": len(jobs), "ok": 0, "failed": 0, "skipped": 0, "error": None, "stopped": None}
        lock = threading.Lock()
        state = {"net_fail": 0, "reached": False, "stop": None}
        by_host = {}
        for url, handler in jobs:
            by_host.setdefault(urllib.parse.urlparse(url).netloc, []).append((url, handler))

        def worker(queue):
            for url, handler in queue:
                if state["stop"]:
                    with lock:
                        st["skipped"] += 1
                    continue
                try:
                    data = polite_get(url)
                except BudgetExceeded:
                    with lock:
                        state["stop"] = state["stop"] or "time budget"
                        st["skipped"] += 1
                    continue
                except Exception as e:  # dead feed, no internet...
                    with lock:
                        st["failed"] += 1
                        st["error"] = st["error"] or f"{url}: {str(e)[:120]}"
                        if "HTTP Error" in str(e):      # the server answered: we are online
                            state["reached"] = True
                        else:
                            state["net_fail"] += 1
                        if (not state["reached"] and st["ok"] == 0 and state["net_fail"] >= OFFLINE_AFTER
                                and len(jobs) > OFFLINE_AFTER):
                            state["stop"] = state["stop"] or "looks offline"
                    continue
                with lock:              # handlers share cursors and lists
                    state["reached"] = True
                    try:
                        handler(data)
                        st["ok"] += 1
                    except Exception as e:  # changed page layout, not a feed...
                        st["failed"] += 1
                        st["error"] = st["error"] or f"{url}: {str(e)[:120]}"

        queues = list(by_host.values())
        if len(queues) <= 1 or workers <= 1:
            for q in queues:
                worker(q)
        else:
            with ThreadPoolExecutor(max_workers=min(workers, len(queues))) as ex:
                list(ex.map(worker, queues))
        st["stopped"] = state["stop"]
        self.stats = st
        return st

    def summary(self):
        """One line describing what the last fetch() did (for the agent log)."""
        st = self.stats or {}
        if st.get("note"):
            return st["note"]
        if "requests" not in st:
            return ""
        s = f'{st["ok"]}/{st["requests"]} requests ok'
        if st.get("stopped"):
            s += f', stopped early ({st["stopped"]}, {st["skipped"]} not tried)'
        if st.get("error") and st["ok"] == 0:
            s += f'; e.g. {st["error"]}'
        elif st.get("failed"):
            s += f', {st["failed"]} failed'
        return s


class SeenIds:
    """Per-source cursor of ids already returned, oldest first, capped."""

    def __init__(self, source, keep=20000):
        self.source, self.keep = source, keep
        cur = source.load_cursor(default=[])
        self.order = list(cur) if isinstance(cur, list) else []
        self.seen = set(self.order)

    def add(self, pid):
        """True if pid is new (and remember it)."""
        if pid in self.seen:
            return False
        self.seen.add(pid)
        self.order.append(pid)
        return True

    def save(self):
        self.source.save_cursor(self.order[-self.keep:])


def fingerprint(text):
    """Stable id for de-duplicating the same story across sources."""
    norm = re.sub(r"[^a-z0-9 ]", "", (text or "").lower())
    norm = " ".join(norm.split()[:40])
    return hashlib.sha1(norm.encode()).hexdigest()[:16]


def host_of(url):
    h = urllib.parse.urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


# ---------------------------------------------------------------- language
# The rule-based classifier reads English. For French (Sahel press) and Hausa
# reports we append a short English gloss of the key terms, e.g.
# "[EN: attack; killed; 12 killed]", so they are classified (and casualty
# counts read) without needing the AI step. The original text is kept.
_FR_TERMS = [
    (r"attaqu|assaut|incursion|raid", "attack"),
    (r"embuscade", "ambush"),
    (r"\btu[ée]s?\b|\btu[ée]es\b|massacr|assassin|\bmorts?\b|d[ée]c[ée]d", "killed"),
    (r"enl[eè]v|kidnapp|rapt|otage|s[ée]questr", "kidnapped"),
    (r"terroris|jihadis|djihadis|\bjnim\b|\beigs\b|etat islamique|groupes? arm[ée]s", "terrorists"),
    (r"boko ?haram|iswap", "boko haram"),
    (r"hommes arm[ée]s|individus arm[ée]s|bandits? arm[ée]s|\bbandits?\b", "gunmen bandits"),
    (r"engin explosif|\beei\b|explosion|kamikaze|attentat", "explosion bomb"),
    (r"incendi|br[uû]l[ée]", "set ablaze"),
    (r"soldats|militaires|arm[ée]e|forces de d[ée]fense|\bfds\b|\bvdp\b", "soldiers troops"),
    (r"d[ée]plac[ée]s|fuir|fuient|fui\b", "displaced fled"),
    (r"village|localit[ée]|commune", "village"),
]
_HA_TERMS = [
    (r"'?yan ?bindiga|barayin daji", "bandits"),
    (r"\bkashe\b|\bkashe-kashe\b|sun mutu|aka kashe", "killed"),
    (r"\bsace\b|garkuwa|yin garkuwa", "kidnapped"),
    (r"\bhari\b|kai hari", "attack"),
    (r"boko ?haram|iswap", "boko haram"),
    (r"sojoji", "soldiers"),
    (r"\bkauye|\bgari\b", "village"),
]
_FR_NUM_KILLED = re.compile(r"(\d{1,4})\s+(?:\w+\s+){0,2}?(?:morts|tu[ée]s|tu[ée]es|victimes)", re.I)
_FR_NUM_TAKEN = re.compile(r"(\d{1,4})\s+(?:\w+\s+){0,2}?(?:enlev[ée]e?s|otages|kidnapp[ée]e?s)", re.I)
_FR_HINT = re.compile(r"\b(les|des|une|dans|attaque|selon|été|par)\b", re.I)


def guess_lang(text):
    t = text or ""
    if len(_FR_HINT.findall(t)) >= 3 or re.search(r"[éèêàç]", t) and len(_FR_HINT.findall(t)) >= 1:
        return "fr"
    return "en"


def english_gloss(text, lang=None):
    """Return a bracketed English keyword gloss for a non-English report, or ''."""
    lang = lang or guess_lang(text)
    if lang == "en":
        return ""
    terms = _FR_TERMS if lang == "fr" else _HA_TERMS if lang == "ha" else _FR_TERMS + _HA_TERMS
    tags = []
    for pat, en in terms:
        if re.search(pat, text or "", re.I) and en not in tags:
            tags.append(en)
    if lang == "fr":
        m = _FR_NUM_KILLED.search(text or "")
        if m:
            tags.append(f"{m.group(1)} killed")
        m = _FR_NUM_TAKEN.search(text or "")
        if m:
            tags.append(f"{m.group(1)} kidnapped")
    return f"[EN: {'; '.join(tags)}]" if tags else ""
