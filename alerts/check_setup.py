"""Check that alerts are ready to send, without sending anything (unless you ask).

    python3 alerts/check_setup.py                    # check keys, subscribers, and find Telegram chat ids
    python3 alerts/check_setup.py --test-telegram ID # send one test message to that chat
    python3 alerts/check_setup.py --test-sms +234... # send one test SMS

Finding a Telegram chat id: add your bot to the group (or open a chat with it), send any
message there, then run this again: the chat ids that wrote to the bot are listed.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alerts  # noqa: E402  (also loads private/alerts.env)

OK, BAD, INFO = "✅", "❌", "  "


def check_telegram():
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not tok:
        print(f"{BAD} Telegram: no TELEGRAM_BOT_TOKEN in private/alerts.env")
        return
    try:
        me = json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getMe", timeout=20).read())
        print(f"{OK} Telegram bot works: @{me['result']['username']}")
        ups = json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=20).read())
        chats = {}
        for u in ups.get("result", []):
            m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
            c = m.get("chat")
            if c:
                chats[c["id"]] = c.get("title") or c.get("username") or c.get("first_name") or ""
        for cid, name in chats.items():
            print(f"{INFO} chat id {cid}: {name}")
        if not chats:
            print(f"{INFO} No chats yet: add the bot to your group, send a message there, and run this again.")
    except Exception as e:
        print(f"{BAD} Telegram: token not accepted or no internet ({e})")


def check_channel():
    ch = alerts.alert_channel()
    if not ch:
        print(f"{INFO} Public End It channel: not set up (TELEGRAM_ALERT_CHANNEL in private/alerts.env). Optional.")
    else:
        print(f"{OK} Public End It channel: {ch['chat_id']} ({ch['language']}). Test it with:"
              f" python3 alerts/check_setup.py --test-telegram {ch['chat_id']}")


def check_sms():
    if os.environ.get("AT_USERNAME") and os.environ.get("AT_API_KEY"):
        mode = "SANDBOX (free test, messages go to the simulator)" if os.environ["AT_USERNAME"] == "sandbox" else "LIVE"
        print(f"{OK} SMS keys present, Africa's Talking {mode}")
    else:
        print(f"{INFO} SMS: not set up (AT_USERNAME / AT_API_KEY in private/alerts.env). Optional.")


def check_subscribers():
    f = alerts.PRIV / "subscribers.json"
    if not f.exists():
        print(f"{BAD} No private/subscribers.json: copy private/subscribers.example.json and edit it")
        return
    try:
        subs = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"{BAD} private/subscribers.json is not valid JSON: {e}")
        return
    risk = json.loads((alerts.DATA / "risk.json").read_text(encoding="utf-8")) if (alerts.DATA / "risk.json").exists() else {"lgas": []}
    lgas, states = {l["lga"] for l in risk["lgas"]}, {l["state"] for l in risk["lgas"]}
    problems = 0
    for i, s in enumerate(subs, 1):
        name = s.get("name", f"subscriber {i}")
        ch = s.get("channel")
        miss = []
        if ch == "telegram" and not s.get("chat_id"):
            miss.append("chat_id")
        if ch == "sms" and not str(s.get("phone", "")).startswith("+"):
            miss.append("phone in +234... format")
        if ch not in ("telegram", "sms"):
            miss.append('channel "telegram" or "sms"')
        if not (s.get("lgas") or s.get("states") or s.get("centres")):
            miss.append("an area (lgas, states or centres)")
        unknown = [x for x in s.get("lgas", []) if x not in lgas] + [x for x in s.get("states", []) if x not in states]
        if unknown:
            miss.append("unknown places: " + ", ".join(unknown))
        if s.get("language", "en") not in ("en", "ha", "both"):
            miss.append('language "en", "ha" or "both"')
        problems += bool(miss)
        print(f"{BAD if miss else OK} {name} ({ch}): " + ("; ".join(miss) if miss else "ready"))
    print(f"{INFO} {len(subs)} subscriber(s), {problems} need fixing")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--test-telegram" in args:
        alerts.send_telegram(args[args.index("--test-telegram") + 1], "✅ End It test message. Alerts are working. / Gwaji ne kawai.")
        print("Test message sent.")
    elif "--test-sms" in args:
        alerts.send_sms(args[args.index("--test-sms") + 1], "End It test message. Alerts are working. Gwaji ne kawai.")
        print("Test SMS sent.")
    else:
        check_telegram()
        check_channel()
        check_sms()
        check_subscribers()
