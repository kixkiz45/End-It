"""West Africa geocoding. Run with:  python3 -m unittest discover tests"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

import events  # noqa: E402
import geocode  # noqa: E402


def g(text):
    r = geocode.geocode(text)
    return r["country"], r["state"], (r["point"] or {}).get("precision")


class TestNigerRepublicVsNigerState(unittest.TestCase):
    def test_niger_state_stays_nigerian(self):
        self.assertEqual(g("Bandits attacked Mariga in Niger state"), ("NGA", "Niger", "lga"))
        self.assertEqual(g("Gunmen killed 5 farmers in Niger"), ("NGA", "Niger", "state"))

    def test_niger_republic_aliases(self):
        for t in ["Soldiers of Niger Republic killed 20 terrorists", "Republic of Niger troops repelled an attack",
                  "attack reported in Niger Rep yesterday", "Nigerien army killed terrorists",
                  "Niger 🇳🇪 Republic security forces repelled the attack"]:
            self.assertEqual(g(t), ("NER", None, "country"), t)

    def test_bare_niger_with_nigerien_town_is_the_country(self):
        self.assertEqual(g("Tillaberi region of Niger: 20 soldiers killed"), ("NER", "Tillabéri", "town"))
        self.assertEqual(g("JNIM attacked the army in Torodi, Niger"), ("NER", "Tillabéri", "town"))

    def test_bare_niger_listed_with_countries_is_the_country(self):
        self.assertEqual(g("Juntas of Mali, Burkina Faso and Niger met"), ("MLI", None, "country"))
        self.assertNotIn("Niger", geocode.geocode("Juntas of Mali, Burkina Faso and Niger met")["states"])

    def test_bandits_fleeing_into_niger_republic_stay_in_nigeria(self):
        self.assertEqual(g("Bandits fled from Zamfara into Niger Republic"), ("NGA", "Zamfara", "state"))
        self.assertEqual(g("Lakurawa crossed from Niger Republic and attacked Tangaza"), ("NGA", "Sokoto", "lga"))
        self.assertEqual(g("Bandits who fled to Maradi from Katsina state"), ("NGA", "Katsina", "state"))

    def test_attack_in_nigerien_town_beats_bare_nigerian_state(self):
        self.assertEqual(g("Zamfara bandits attacked villages around Maradi"), ("NER", "Maradi", "town"))

    def test_only_fleeing_into_a_country_does_not_locate(self):
        self.assertIsNone(geocode.geocode("the gang leader buys weapons from Niger Republic")["point"])


class TestBeninRepublicVsBeninCity(unittest.TestCase):
    def test_benin_city_is_edo(self):
        self.assertEqual(g("Fuel tanker explosion in oluku Benin, Edo State!"), ("NGA", "Edo", "state"))
        self.assertIsNone(geocode.geocode("Robbery in Benin last night")["point"])

    def test_benin_republic(self):
        self.assertEqual(g("JNIM raided an army post in Benin Republic"), ("BEN", None, "country"))
        self.assertEqual(g("Beninese soldiers killed in an attack"), ("BEN", None, "country"))
        self.assertEqual(g("Attack near Karimama, Benin"), ("BEN", "Alibori", "town"))
        self.assertEqual(g("JNIM attack in Republic of Benin near W park"), ("BEN", "Alibori", "region"))


class TestSahelTowns(unittest.TestCase):
    def test_mali(self):
        self.assertEqual(g("JNIM entered Bamako this morning"), ("MLI", "Bamako", "town"))
        self.assertEqual(g("Ambush near Timbuktu"), ("MLI", "Tombouctou", "town"))
        self.assertEqual(g("Attack on the base in Gao, Mali"), ("MLI", "Gao", "town"))
        self.assertEqual(g("A dead terrorist dragged through Senou city in mali"), ("MLI", "Bamako", "town"))

    def test_burkina(self):
        self.assertEqual(g("Militants attacked Djibo again"), ("BFA", "Sahel", "town"))
        self.assertEqual(g("JNIM attacked Kaya in Burkina Faso"), ("BFA", "Centre-Nord", "town"))

    def test_short_names_need_country_context(self):
        # "Kaya", "Gao", "Mora", "Bol" are only foreign towns when the country is in the text
        self.assertIsNone(geocode.geocode("Bandits attacked Kaya last night")["point"])
        self.assertIsNone(geocode.geocode("Gunmen hit Mora village")["point"])

    def test_timbuktu_triangle_is_borno(self):
        self.assertEqual(g("ISWAP SVBIED at their position in the Timbuktu triangle"), ("NGA", "Borno", "town"))


class TestLakeChad(unittest.TestCase):
    def test_lake_chad_is_not_the_country_chad(self):
        r = geocode.geocode("Boko Haram fighters seen around lake Chad")
        self.assertEqual((r["country"], r["state"], r["point"]["precision"]), ("TCD", "Lake Chad", "region"))

    def test_nigerian_lake_chad_operations_go_to_borno(self):
        self.assertEqual(g("A Nigerian Air Force strike in the Lake Chad axis neutralized 30 ISWAP fighters"),
                         ("NGA", "Borno", "region"))

    def test_baga_sola_vs_baga(self):
        self.assertEqual(g("Boko Haram attacked Baga Sola, Chad"), ("TCD", "Lac", "town"))
        self.assertEqual(g("Troops repelled ISWAP attack on Baga, Kukawa LGA Borno")[:2], ("NGA", "Borno"))

    def test_cameroon(self):
        self.assertEqual(g("Boko Haram attacked Kolofata, Cameroon"), ("CMR", "Far North", "town"))


class TestCountryOnly(unittest.TestCase):
    def test_country_centroid(self):
        r = geocode.geocode("Multiple soldiers captured in coordinated attacks across Mali")
        self.assertEqual((r["country"], r["point"]["precision"]), ("MLI", "country"))
        self.assertAlmostEqual(r["point"]["lat"], geocode.COUNTRIES["MLI"]["lat"])

    def test_common_words_are_not_countries(self):
        self.assertIsNone(geocode.geocode("ghana must go bags full of money")["point"])
        self.assertIsNone(geocode.geocode("Nigeria is bleeding")["country"])

    def test_nigerian_place_beats_foreign_country(self):
        self.assertEqual(g("Cameroonian troops crossed and attacked Gwoza")[:2], ("NGA", "Borno"))
        self.assertEqual(g("Suspect arrested at Seme Border travelling to Mali via Cotonou, Benin Republic")[:2],
                         ("NGA", "Lagos"))


class TestNigeriaUnchanged(unittest.TestCase):
    def test_nigerian_cases_are_nga(self):
        for t, st in [("Residents of gurmana village, Shiroro axis of Niger state", "Niger"),
                      ("This was an attack in Apa Local Government of Benue state", "Benue"),
                      ("Kwara state is bleeding", "Kwara"), ("Bandits attacked Tsafe", "Zamfara")]:
            r = geocode.geocode(t)
            self.assertEqual((r["country"], r["state"]), ("NGA", st), t)

    def test_exact_point_country(self):
        self.assertEqual(geocode.country_of_point(12.17, 6.66), "NGA")
        self.assertEqual(geocode.country_of_point(14.2, 1.5), "NER")


class TestCountryEvents(unittest.TestCase):
    def row(self, i, text, country, precision="country", state="", killed=""):
        return {"id": str(i), "date": "2026-06-12T13:00:00", "text": text, "lga": "", "state": state,
                "country": country, "attack_type": "attack", "killed": killed, "kidnapped": "", "villages": "",
                "actors": "", "places": "", "lat": "17", "lon": "-4", "precision": precision, "source": "s",
                "url": "", "_t": datetime.fromisoformat("2026-06-12T13:00:00"), "_w": events.words(text)}

    def test_country_only_reports_not_merged_on_loose_wording(self):
        a = self.row(1, "JNIM attacked soldiers in Mali, many killed", "MLI", killed="10")
        b = self.row(2, "Malian soldiers killed by JNIM ambush on convoy", "MLI", killed="10")
        self.assertEqual(len(events.cluster([a, b])), 2)

    def test_country_only_near_identical_reports_merged(self):
        t = "Multiple FAMA soldiers have been captured today in coordinated attacks across Mali by JNIM and FLA fighters"
        self.assertEqual(len(events.cluster([self.row(1, t, "MLI"), self.row(2, t + " video", "MLI")])), 1)

    def test_different_countries_never_merged(self):
        t = "terrorists attacked a military base and killed soldiers this morning near the border town"
        a = self.row(1, t, "NER", precision="town", state="Tillabéri")
        b = self.row(2, t, "MLI", precision="town", state="Tillabéri")
        self.assertEqual(len(events.cluster([a, b])), 2)

    def test_country_kept_on_event(self):
        a = self.row(1, "JNIM attacked soldiers in Mali", "MLI")
        self.assertEqual(events.summarise(1, [a])["country"], "MLI")


if __name__ == "__main__":
    unittest.main()
