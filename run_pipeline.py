"""Run the whole End It pipeline in one go.

    python3 run_pipeline.py                  # export -> incidents -> risk -> map
    python3 run_pipeline.py --news           # also run the news agent first (needs internet)
    python3 run_pipeline.py --alerts         # also produce alerts (dry run)
    python3 run_pipeline.py --trusted        # also build the private map with resource layers

Only needs Python 3.9+. No packages required for the core pipeline.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# the original Telegram export folder ("ChatExport_<channel>"), read-only and never committed
EXPORT = next((d for d in sorted(ROOT.glob("ChatExport*")) if d.is_dir()), ROOT / "ChatExport")


def step(title, *args, optional=False):
    print(f"\n== {title}")
    try:
        subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, check=True)
    except subprocess.CalledProcessError:
        if not optional:
            raise
        print(f"   (skipped: {title} did not finish; the rest still runs)")


if __name__ == "__main__":
    (ROOT / "data").mkdir(exist_ok=True)
    if not list(EXPORT.glob("messages*.html")):
        sys.exit(f"Telegram export not found at {EXPORT}. Put run_pipeline.py next to that folder.")
    if "--news" in sys.argv:
        step("News agent (news sites, Telegram channels, forums)", "agents/news_agent.py", "--max-seconds", "90", "--no-llm",
             optional=True)
    step("1. Parse Telegram export", "pipeline/parse_export.py", EXPORT, "data/posts.json")
    step("2. Classify + geocode", "pipeline/build_dataset.py", "data/posts.json", "data")
    step("3. Merge duplicate reports into events", "pipeline/events.py", "data/incidents.csv", "data")
    step("4. Risk scores", "pipeline/risk.py", "data/events.csv", "data")
    step("4a. Success stories, people still missing, fallen defenders", "pipeline/outcomes.py", "data/events.csv", "data")
    step("4c. Stories page (heroes, rescues, missing, news)", "pipeline/feed.py", *(["--images"] if "--news" in sys.argv else []),
         optional=True)
    step("4b. Situation report", "pipeline/sitrep.py", optional=True)
    step("5. Build map data", "pipeline/export_web.py")
    if "--trusted" in sys.argv:
        step("5b. Build TRUSTED map", "pipeline/export_web.py", "--trusted")
    if "--alerts" in sys.argv:
        step("6. Alerts (dry run)", "alerts/alerts.py")
    print("\nDone.")
