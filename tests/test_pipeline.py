"""Run with:  python3 -m unittest discover tests"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

import classify  # noqa: E402
import events  # noqa: E402
import geocode  # noqa: E402
import parse_export  # noqa: E402


class TestClassify(unittest.TestCase):
    def test_betting_and_porn_ads_are_filtered(self):
        for t in ["Peller just won 125M from sportybet, join https://t.me/+abc 349+ ODDS",
                  "Watch full leaked video of bandits 🔞 https://t.me/+xyz"]:
            self.assertEqual(classify.classify(t)["category"], "ad", t)

    def test_security_report_with_casualties(self):
        c = classify.classify("37 people were k!lled and about 150 kidnapped last night in Dutsin Dan Ajiya village")
        self.assertEqual(c["category"], "security")
        self.assertEqual((c["killed"], c["kidnapped"]), (37, 150))
        self.assertIn("kidnapping", c["types"])

    def test_actor_detection(self):
        c = classify.classify("ISWAP fighters attacked a military base in Borno")
        self.assertIn("boko_haram_iswap", c["actors"])

    def test_non_conflict_violence_is_not_security(self):
        c = classify.classify("A man killed his brother over land dispute in Anambra state")
        self.assertEqual(c["category"], "other")

    def test_word_identified_is_not_a_bomb(self):
        c = classify.classify("A motorcyclist identified as Mr Gabriel was found dead with gunshot wounds, bandits suspected")
        self.assertNotIn("bombing", c["types"])


class TestGeocode(unittest.TestCase):
    def test_town_and_lga(self):
        g = geocode.geocode("Residents of gurmana village are crossing the river, Shiroro axis of Niger state")
        self.assertEqual((g["state"], g["lga"]), ("Niger", "Shiroro"))

    def test_lga_keyword_resolves_short_names(self):
        g = geocode.geocode("This was an attack in Apa Local Government of Benue state")
        self.assertEqual(g["lga"], "Apa")

    def test_state_only(self):
        g = geocode.geocode("Kwara state is bleeding")
        self.assertEqual((g["state"], g["point"]["precision"]), ("Kwara", "state"))

    def test_nigeria_is_not_niger_state(self):
        self.assertIsNone(geocode.geocode("Nigeria is bleeding")["state"])

    def test_state_mismatch_blocks_wrong_lga(self):
        g = geocode.geocode("Bandits attacked Bassa village in Kogi state")
        self.assertNotEqual(g["lga"], "Bassa")   # Bassa LGA in our list is in Plateau


class TestEvents(unittest.TestCase):
    def row(self, i, date, text, lga="Maradun", state="Zamfara", typ="killing", killed=""):
        return {"id": str(i), "date": date, "text": text, "lga": lga, "state": state, "attack_type": typ,
                "killed": killed, "kidnapped": "", "villages": "", "actors": "", "places": "", "lat": "12.5",
                "lon": "6.2", "precision": "lga", "source": "s", "url": "",
                "_t": datetime.fromisoformat(date), "_w": events.words(text)}

    def test_same_attack_reported_twice_is_merged(self):
        a = self.row(1, "2026-06-12T13:00:00", "mass funeral of 16 people massacred by bandits in maradun", killed="16")
        b = self.row(2, "2026-06-13T02:00:00", "burial of the 16 people killed in goran namaye maradun", killed="16")
        self.assertEqual(len(events.cluster([a, b])), 1)

    def test_different_places_are_not_merged(self):
        a = self.row(1, "2026-06-12T13:00:00", "bandits killed farmers", lga="Maradun")
        b = self.row(2, "2026-06-12T14:00:00", "bandits killed farmers", lga="Tsafe")
        self.assertEqual(len(events.cluster([a, b])), 2)

    def test_far_apart_in_time_not_merged(self):
        a = self.row(1, "2026-06-01T13:00:00", "bandits killed farmers in maradun")
        b = self.row(2, "2026-06-10T13:00:00", "bandits killed farmers in maradun")
        self.assertEqual(len(events.cluster([a, b])), 2)


class TestParse(unittest.TestCase):
    def test_parses_telegram_html(self):
        html = """<div class="message default clearfix" id="message7"><div class="body">
        <div class="pull_right date details" title="3 September 2025, 11:22:43">11:22</div>
        <div class="text">Bandits attacked <a href="https://x.com">Tsafe</a><br>today</div></div></div>"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "messages.html").write_text(html, encoding="utf-8")
            posts = parse_export.parse_folder(d)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["date"], "2025-09-03T11:22:43")
        self.assertEqual(posts[0]["text"], "Bandits attacked Tsafe\ntoday")


if __name__ == "__main__":
    unittest.main()
