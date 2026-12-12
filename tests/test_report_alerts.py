"""Approved community reports warn subscribers; the Stories feed keeps sources and leaves out noise.
Run with:  python3 -m unittest discover tests"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from alerts import alerts  # noqa: E402
import feed  # noqa: E402

NOW = datetime(2026, 12, 12, 18, 0)
SUBS = [{"name": "Gusau group", "channel": "telegram", "chat_id": "-1", "lgas": ["Gusau"], "radius_km": 40, "language": "en"},
        {"name": "Kebbi ward", "channel": "sms", "phone": "+234", "states": ["Kebbi"], "language": "en"}]
RISK = {"lgas": [{"lga": "Gusau", "state": "Zamfara", "lat": 12.16, "lon": 6.66},
                 {"lga": "Tsafe", "state": "Zamfara", "lat": 11.96, "lon": 6.92}], "states": []}


def report(**kw):
    return {"id": "C1", "type": "kidnapping", "when": (NOW - timedelta(hours=3)).isoformat(timespec="minutes"),
            "place": "Rijiya village", "lga": "Tsafe", "state": "Zamfara", "lat": None, "lon": None, "text": "", **kw}


class TestCommunityAlerts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "data").mkdir()
        (self.tmp / "private").mkdir()
        (self.tmp / "data" / "risk.json").write_text(json.dumps(RISK))
        (self.tmp / "private" / "subscribers.json").write_text(json.dumps(SUBS))
        self.saved = (alerts.DATA, alerts.PRIV, alerts.STATE)
        alerts.DATA, alerts.PRIV, alerts.STATE = self.tmp / "data", self.tmp / "private", self.tmp / "data" / "state" / "alerts.json"

    def tearDown(self):
        alerts.DATA, alerts.PRIV, alerts.STATE = self.saved

    def outbox(self):
        f = self.tmp / "data" / "outbox" / f"{NOW:%Y%m%d}.txt"
        return f.read_text() if f.exists() else ""

    def test_nearby_subscriber_gets_a_checked_report_alert(self):
        note = alerts.alert_community_report(report(), send=False, now=NOW)
        box = self.outbox()
        self.assertIn("Gusau group", box)            # Tsafe is within 40 km of Gusau
        self.assertNotIn("Kebbi ward", box)
        self.assertIn("checked by an End It reviewer", box)
        self.assertIn("data/outbox", note)
        state = json.loads(alerts.STATE.read_text())
        self.assertEqual(state["sent_community"], ["C1"])

    def test_old_reports_and_rescues_do_not_alert(self):
        self.assertIn("48 hours", alerts.alert_community_report(report(when="2026-12-01T10:00"), now=NOW))
        self.assertIn("good news", alerts.alert_community_report(report(type="rescue"), now=NOW))
        self.assertEqual(self.outbox(), "")

    def test_map_pin_is_used_when_no_lga(self):
        alerts.alert_community_report(report(lga="", state="", lat=12.2, lon=6.7), now=NOW)
        self.assertIn("Gusau group", self.outbox())


class TestFeed(unittest.TestCase):
    def test_headline_drops_links_and_outlet_suffix(self):
        title, body = feed.title_and_body("Troops rescue 9 kidnapped victims in Wurno - LEADERSHIP Newspapers\n"
                                          "Police said https://x.example/a the victims are safe.")
        self.assertEqual(title, "Troops rescue 9 kidnapped victims in Wurno")
        self.assertNotIn("http", body)

    def test_sources_keep_links_and_name_outlets(self):
        s = feed.sources_of({"urls": "https://dailypost.ng/2026/12/09/a|https://t.me/HumAngleMedia/2691",
                             "sources": "news:dailypost.ng|telegram:HumAngleMedia|telegram:D English Alhaji"})
        self.assertEqual([x["name"] for x in s], ["Daily Post", "HumAngle (Telegram)", "Telegram channel D English Alhaji"])
        self.assertIsNone(s[-1]["url"])


if __name__ == "__main__":
    unittest.main()
