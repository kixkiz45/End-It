"""News agent: pull reports from every enabled source, keep the security ones,
de-duplicate, optionally have Claude structure them, and save them for the
pipeline.

    python3 agents/news_agent.py                    # all sources
    python3 agents/news_agent.py --no-llm           # rule-based only
    python3 agents/news_agent.py --max-seconds 60   # time budget for downloads (default 90)
    python3 agents/news_agent.py --only news,telegram   # just some sources

Sources (all listed in data/sources.json, edit it to add/remove):
  telegram   public channels via t.me/s previews (or the Telegram API if
             TELEGRAM_API_ID/HASH are set)
  acled      vetted, geocoded events (ACLED_EMAIL/ACLED_PASSWORD)
  reliefweb  UN OCHA reports (free appname)
  news       Google News searches (English + French) and ~50 outlet RSS feeds
  nairaland  Nigerian forum topic titles
  reddit     off by default (Reddit ended public RSS in Nov 2026)

With no internet every source prints one skip line and the run ends quickly.
Output: data/external_reports.json, which run_pipeline.py merges with the
Telegram export.
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from classify import classify  # noqa: E402
from sources import base, config  # noqa: E402
from sources.acled import AcledSource  # noqa: E402
from sources.base import english_gloss, fingerprint  # noqa: E402
from sources.nairaland import NairalandSource  # noqa: E402
from sources.reddit import RedditSource  # noqa: E402
from sources.reliefweb import ReliefWebSource  # noqa: E402
from sources.rss_news import RssNewsSource  # noqa: E402
from sources.telegram_live import TelegramLiveSource  # noqa: E402
from agents import llm_extract  # noqa: E402

OUT = ROOT / "data" / "external_reports.json"
DEFAULT_MAX_SECONDS = 90
TRUSTED_STRUCTURED = {"acled"}   # already vetted & geocoded: skip the keyword filter


def build_sources(cfg=None):
    """(short key, source) in run order: fast/high-value first."""
    return [("telegram", TelegramLiveSource(cfg)), ("acled", AcledSource(cfg=cfg)),
            ("reliefweb", ReliefWebSource(cfg)), ("news", RssNewsSource(cfg)),
            ("nairaland", NairalandSource(cfg)), ("reddit", RedditSource(cfg))]


def prepare(p):
    """Add an English keyword gloss to French/Hausa reports so the classifier reads them."""
    lang = p.get("lang")
    if lang is None:
        lang = base.guess_lang(p.get("text", ""))
        if lang != "en":
            p["lang"] = lang
    if lang and lang != "en" and "[EN:" not in p.get("text", ""):
        gloss = english_gloss(p["text"], lang)
        if gloss:
            p["text"] = f'{p["text"]} {gloss}'
    return p


def run(use_llm=True, max_seconds=DEFAULT_MAX_SECONDS, only=None, sources=None, out=OUT):
    out = Path(out)
    t0 = time.monotonic()
    existing = json.loads(out.read_text(encoding="utf-8")) if out.exists() else []
    seen_fp = {fingerprint(p["text"]) for p in existing}
    seen_id = {(p.get("source"), p.get("id")) for p in existing}
    use_llm = use_llm and llm_extract.available()
    print(f"AI extraction: {'on (' + llm_extract.MODEL + ')' if use_llm else 'off (rule-based)'}"
          f" | time budget: {max_seconds:.0f}s for downloads")
    cfg = config.load() if sources is None else None
    if cfg is not None:
        base.configure(cfg.get("settings"))
    base.set_deadline(max_seconds)
    sources = sources if sources is not None else build_sources(cfg)
    rows, added = [], 0
    try:
        for key, src in sources:
            if only and key not in only:
                continue
            left = base.time_left()
            if left is not None and left <= 1:
                rows.append((key, 0, 0, "skipped: time budget used up"))
                continue
            try:
                posts = src.fetch() or []
                note = src.summary() if hasattr(src, "summary") else ""
            except Exception as e:      # a broken source never stops the others
                posts, note = [], f"failed: {str(e)[:150]}"
            kept = 0
            for p in posts:
                p = prepare(p)
                fp = fingerprint(p["text"])
                if fp in seen_fp or (p.get("source"), p.get("id")) in seen_id:
                    continue
                trusted = p.get("source") in TRUSTED_STRUCTURED
                if not trusted and classify(p["text"])["category"] != "security":
                    continue
                if use_llm and not trusted:
                    x = llm_extract.extract(p["text"])
                    if not x or not x["is_incident"]:
                        continue
                    p["llm"] = x
                    p["hint_state"], p["hint_lga"] = x["state"], x["lga"]
                    if x["event_date"]:
                        p["date"] = x["event_date"] + "T12:00:00"
                    loc = ", ".join(v for v in (x["village"], x["lga"] and f'{x["lga"]} LGA', x["state"] and f'{x["state"]} State') if v)
                    if loc:
                        p["text"] = f'{p["text"]}\n[{loc}]'
                p["id"] = p.get("id") or fp
                seen_fp.add(fp)
                seen_id.add((p.get("source"), p["id"]))
                existing.append(p)
                kept += 1
            rows.append((key, len(posts), kept, note))
            print(f"- {key:<10} {len(posts):>4} fetched, {kept:>3} new security reports kept"
                  + (f"  ({note})" if note else ""), flush=True)
            added += kept
    finally:
        base.set_deadline(None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
    for key, _, _, note in rows:
        if note.startswith("skipped: time budget"):
            print(f"- {key:<10} skipped (time budget used up)")
    print(f"{added} new reports -> {out}  ({time.monotonic() - t0:.0f}s)")
    return added


def _arg(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    for a in sys.argv:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


if __name__ == "__main__":
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        sys.exit(0)
    only = _arg("--only")
    run(use_llm="--no-llm" not in sys.argv,
        max_seconds=float(_arg("--max-seconds", DEFAULT_MAX_SECONDS)),
        only={s.strip() for s in only.split(",")} if only else None)
