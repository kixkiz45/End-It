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


class _AlertsTmp(unittest.TestCase):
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


class TestCommunityAlerts(_AlertsTmp):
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


class TestAlertChannel(_AlertsTmp):
    """The public End It channel: whole region, attacks only, never the source post's text."""

    def setUp(self):
        super().setUp()
        import os
        from unittest import mock
        p = mock.patch.dict(os.environ, {"TELEGRAM_ALERT_CHANNEL": "@EndItAlerts", "TELEGRAM_ALERT_LANGUAGE": "en"})
        p.start()
        self.addCleanup(p.stop)
        (self.tmp / "private" / "subscribers.json").unlink()
        risk = {"lgas": [{**l, "level": "low"} for l in RISK["lgas"]], "states": []}
        (self.tmp / "data" / "risk.json").write_text(json.dumps(risk))
        when = (NOW - timedelta(hours=2)).isoformat(timespec="seconds")
        feats = [{"geometry": {"coordinates": [4.2, 12.4]},
                  "properties": {"event_id": e, "date": when, "attack_type": t, "lga": "Zuru", "state": "Kebbi",
                                 "killed": k, "text": "Gunmen hit Zuru. Join t.me/someads for betting tips"}}
                 for e, t, k in (("E1", "killing", 5), ("E2", "military_op", None))]
        (self.tmp / "data" / "events.geojson").write_text(json.dumps({"features": feats}))

    def run_main(self):
        from unittest import mock
        with mock.patch.object(alerts, "datetime", mock.Mock(now=lambda: NOW, fromisoformat=datetime.fromisoformat)):
            alerts.main(send=False, channel_only=True)
        return self.outbox()

    def test_channel_gets_clean_alerts_for_attacks_anywhere(self):
        box = self.run_main()
        self.assertIn("to End It alert channel", box)
        self.assertIn("killing reported near Zuru LGA, Kebbi State", box)
        self.assertIn("5 reported killed", box)
        self.assertNotIn("military op", box)
        self.assertNotIn("t.me", box)          # never the source post's own words or links

    def test_checked_community_report_reaches_the_channel_without_its_text(self):
        alerts.alert_community_report(report(text="my phone is 0803"), now=NOW)
        box = self.outbox()
        self.assertIn("End It alert channel", box)
        self.assertNotIn("0803", box)

class TestFeed(unittest.TestCase):
    def test_headline_drops_links_and_outlet_suffix(self):
        title, body = feed.title_and_body("Troops rescue 9 kidnapped victims in Wurno - LEADERSHIP Newspapers\n"
                                          "Police said https://x.example/a the victims are safe.")
        self.assertEqual(title, "Troops rescue 9 kidnapped victims in Wurno")
        self.assertNotIn("http", body)

    def test_sources_keep_links_and_name_outlets(self):
        s = feed.sources_of({"urls": "https://dailypost.ng/2026/12/09/a|https://t.me/HumAngleMedia/2691",
                             "sources": "news:dailypost.ng|telegram:HumAngleMedia|telegram:source-channel"})
        self.assertEqual([x["name"] for x in s], ["Daily Post", "HumAngle (Telegram)", "Source Telegram channel"])
        self.assertIsNone(s[-1]["url"])


if __name__ == "__main__":
    unittest.main()
