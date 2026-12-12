"""One-time Telegram login for the live channel reader.

    python3 agents/telegram_login.py

Reads your keys from private/telegram.env, asks Telegram for a login code (you type
your phone number and the code here; nothing is shown to anyone else), and keeps
the login in data/state/telegram_live.session so later news runs need no code.
Then it checks that every channel in data/sources.json can be found.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sources import config  # noqa: E402
from sources.telegram_live import KEYS_FILE, TelegramLiveSource, api_channels, find_by_title, load_keys  # noqa: E402


def main():
    api_id, api_hash = load_keys()
    if not (api_id.isdigit() and api_hash):
        sys.exit(f"Keys missing: open {KEYS_FILE.relative_to(ROOT)}, paste your api_id and api_hash "
                 "from my.telegram.org after the = signs, save, and run this again.")
    try:
        from telethon.sync import TelegramClient
    except ImportError:
        sys.exit("telethon is not installed. Run:  python3 -m pip install --user telethon")
    src = TelegramLiveSource()
    print("Logging in to Telegram. Type your phone number with the country code (like +234...),")
    print("then the code Telegram sends to your Telegram app. If you set a cloud password, it asks for it too.\n")
    with TelegramClient(src.session_path(), int(api_id), api_hash) as client:   # prompts only the first time
        me = client.get_me()
        print(f"\nLogged in as {me.first_name or ''} {('@' + me.username) if me.username else ''}".rstrip())
        channels = api_channels(config.load())
        by_title = find_by_title(client, [c["title"] for c in channels if not c.get("username")])
        missing = 0
        for c in channels:
            if c.get("username"):
                try:
                    client.get_entity(c["username"])
                    ok = True
                except Exception:
                    ok = False
            else:
                ok = c["title"] in by_title
            missing += not ok
            print(f"  {'ok     ' if ok else 'MISSING'}  {c['key']}")
        if missing:
            print("\nMISSING channels are skipped. For a joined channel, check the exact title in data/sources.json.")
    print("\nDone. News runs now read these channels with your account.")


if __name__ == "__main__":
    main()
