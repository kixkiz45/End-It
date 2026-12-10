"""EndIt assistant, machine-learning model, casualty counts and alerts.
Run with:  python3 -m unittest discover tests   (needs the data/ files from run_pipeline.py)"""
import json
import math
import random
import sys
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "alerts"))

import classify  # noqa: E402
import ml_model  # noqa: E402

HAVE_DATA = (ROOT / "data" / "risk.json").exists() and (ROOT / "data" / "events.geojson").exists()


class TestCasualties(unittest.TestCase):
    def cases(self, text):
        c = classify.classify(text)
        return c["killed"], c["kidnapped"]

    def test_more_ways_of_stating_numbers(self):
        self.assertEqual(self.cases("Over 30 people including soldiers, were killed by terrorists in Barkin Ladi LGA")[0], 30)
        self.assertEqual(self.cases("Bandits attacked farmers near Faru, killing two farmers")[0], 2)
        self.assertEqual(self.cases("A teacher was killed and children kidnapped by bandits")[0], 1)
        self.assertEqual(self.cases("Bandits abducted 15 worshippers in Kaduna")[1], 15)

    def test_dates_are_not_counted_as_people(self):
        self.assertIsNone(self.cases("Bandits kidnapped 21/10/26 near the market")[1])


class TestLogisticModel(unittest.TestCase):
    def test_learns_a_known_relationship(self):
        rnd = random.Random(1)
        X, Y, W = [], [], []
        for _ in range(3000):
            x = rnd.uniform(-2, 2)
            p = 1 / (1 + math.exp(-(-1 + 2 * x)))
            X.append([x])
            Y.append(1.0 if rnd.random() < p else 0.0)
            W.append(1.0)
        m = ml_model.fit(X, Y, W, cols=[0], l2=0.0)
        self.assertGreater(ml_model.predict(m, [2.0]), 0.85)
        self.assertLess(ml_model.predict(m, [-2.0]), 0.05)

    def test_merged_rows_give_same_answer_as_repeated_rows(self):
        X1, Y1, W1 = [[0.0], [0.0], [0.0], [1.0]], [1.0, 0.0, 0.0, 1.0], [1, 1, 1, 1]
        X2, Y2, W2 = [[0.0], [1.0]], [1 / 3, 1.0], [3, 1]
        a, b = ml_model.fit(X1, Y1, W1, cols=[0], l2=1), ml_model.fit(X2, Y2, W2, cols=[0], l2=1)
        self.assertAlmostEqual(ml_model.predict(a, [0.5]), ml_model.predict(b, [0.5]), places=4)

    def test_features_ignore_the_future(self):
        lgas = {"A": {"state": "S", "lat": 10, "lon": 7}, "B": {"state": "S", "lat": 10.1, "lon": 7.1}}
        neigh = {"A": [("B", 0.5)], "B": [("A", 0.5)]}
        t = datetime(2026, 1, 1)
        rows = [{"t": t, "w": 1.0, "lga": "A", "state": "S", "actors": "bandits", "country": "NGA"},
                {"t": t + timedelta(days=30), "w": 1.0, "lga": "A", "state": "S", "actors": "", "country": "NGA"}]
        idx = ml_model.Index(rows, lgas, neigh, {"S": ["A", "B"]})
        before = idx.features(t + timedelta(days=10))
        self.assertEqual(before["A"][ml_model.FEATURES.index("own_30d")], math.log1p(1))
        self.assertEqual(idx.labels(t + timedelta(days=25), 7), {"A"})
        self.assertEqual(idx.labels(t + timedelta(days=1), 7), set())


@unittest.skipUnless(HAVE_DATA, "run run_pipeline.py first")
class TestRiskOutput(unittest.TestCase):
    def setUp(self):
        self.risk = json.loads((ROOT / "data" / "risk.json").read_text(encoding="utf-8"))
        self.bt = json.loads((ROOT / "data" / "backtest.json").read_text(encoding="utf-8"))

    def test_every_window_has_probabilities_that_grow_with_time(self):
        for l in self.risk["lgas"][:50]:
            p = [l["prob"][k] for k in ("1", "2", "3", "7", "14")]
            self.assertTrue(all(0 <= x <= 1 for x in p))
            self.assertLessEqual(p[0], p[-1] + 1e-9, l["lga"])

    def test_model_choice_and_accuracy_are_reported(self):
        for h in self.bt["horizons"]:
            self.assertIn(h["chosen"], ("hawkes", "ml", "ensemble"))
            self.assertEqual(set(h["models"]), {"hawkes", "ml", "ensemble"})
        self.assertEqual(set(self.risk["model_by_window"]), {"1", "2", "3", "7", "14"})

    def test_regions_outside_nigeria(self):
        regs = self.risk.get("regions", [])
        self.assertTrue(regs)
        self.assertTrue(all(r["country"] != "NGA" and "prob" in r for r in regs))


@unittest.skipUnless(HAVE_DATA, "run run_pipeline.py first")
class TestEndIt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from endit.knowledge import Knowledge
        cls.kb = Knowledge()
        cls.trusted = Knowledge(trusted=True)

    def test_router_picks_window_and_place(self):
        from endit import router
        plan = dict(router.plan(self.kb, "Is Gusau safe tomorrow?"))
        self.assertEqual(plan["place_risk"]["place"], "Gusau")
        self.assertEqual(plan["top_risk"]["window_days"], 2)
        self.assertIn("web_search", dict(router.plan(self.kb, "search the news for attacks in Zamfara")))

    def test_answer_without_model_has_facts_and_safety(self):
        from endit import router
        a = router.answer_without_model(self.kb, "Which places are most at risk today?")
        self.assertIn("Most likely to have an attack today", a)
        self.assertIn("112", a)

    def test_public_assistant_cannot_reach_help_locations(self):
        from endit import tools
        names = {s["name"] for s in tools.specs(False)}
        self.assertNotIn("nearest_help", names)
        self.assertIn("error", tools.run(self.kb, "nearest_help", {"place": "Gusau"}))
        self.assertIn("nearest_help", {s["name"] for s in tools.specs(True)})

    def test_foreign_region_lookup(self):
        r = self.kb.place_risk("Mopti")
        self.assertEqual(r.get("country"), "MLI")

    def test_server_answers_without_any_model(self):
        import server
        from http.server import ThreadingHTTPServer
        from functools import partial
        from endit import providers
        providers.OLLAMA = "http://127.0.0.1:9"      # nothing listens there: forces the no-model path
        server.Handler.kb = self.kb
        srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(server.Handler, directory=str(ROOT / "app")))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            info = json.loads(opener.open(url + "/api/models", timeout=10).read())
            self.assertFalse(info["ollama_running"])
            req = urllib.request.Request(url + "/api/chat", data=json.dumps(
                {"messages": [{"role": "user", "content": "How accurate are the predictions?"}]}).encode())
            out = json.loads(opener.open(req, timeout=60).read())
            self.assertEqual(out["provider"], "rules")
            self.assertIn("top 5", out["reply"])
        finally:
            srv.shutdown()


class TestAlerts(unittest.TestCase):
    def test_daily_brief_in_hausa_and_english(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bb_alerts", ROOT / "alerts" / "alerts.py")
        alerts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(alerts)
        l = {"lga": "Gusau", "state": "Zamfara", "prob": {"1": 0.05, "3": 0.14}}
        both = alerts.brief_msg([l], "both")
        self.assertIn("bayanin yau", both)
        self.assertIn("daily brief", both)
        self.assertIn("14%", alerts.brief_msg([l], "ha"))


if __name__ == "__main__":
    unittest.main()


class TestOutcomes(unittest.TestCase):
    def ev(self, i, date, text, lga="Tsafe", state="Zamfara", kind="kidnapping", kidnapped=""):
        return {"event_id": f"E{i}", "date": date, "text": text, "lga": lga, "state": state, "country": "NGA",
                "attack_type": kind, "kidnapped": kidnapped, "villages": "", "places": lga, "lat": "11.9", "lon": "6.9",
                "precision": "lga", "verification": "single report", "actors": "bandits"}

    def test_rescue_resolves_earlier_kidnapping(self):
        import outcomes
        out = outcomes.build([
            self.ev(1, "2026-10-01T10:00:00", "Bandits kidnapped 12 villagers in Tsafe", kidnapped="12"),
            self.ev(2, "2026-10-20T10:00:00", "Troops rescued 12 kidnapped victims in Tsafe LGA", kind="military_op"),
            self.ev(3, "2026-11-01T10:00:00", "Gunmen abducted 5 travellers in Kachia", lga="Kachia", state="Kaduna", kidnapped="5")])
        self.assertEqual([s["kind"] for s in out["success"]], ["rescue"])
        self.assertEqual(out["success"][0]["rescued"], 12)
        self.assertEqual([k["event_id"] for k in out["captivity"]], ["E3"])
        self.assertEqual(out["resolved"][0]["resolved_by"], "E2")

    def test_fallen_defenders_and_not_civilians_killed_by_troops(self):
        import outcomes
        self.assertEqual(outcomes.fallen("At least 9 soldiers were killed by Lakurawa fighters in Shanga")[:2], (9, "Army"))
        self.assertEqual(outcomes.fallen("7 Vigilante operatives killed in a bandits attack in Niger State")[:2], (7, "Community guards"))
        self.assertIsNone(outcomes.fallen("Soldiers opened fire on protesters, killing 5 civilians"))
        self.assertIsNone(outcomes.fallen("Over 30 people including security operatives were killed")
                          and outcomes.fallen("Over 30 people including security operatives were killed")[0] == 30 or None)

    def test_video_release_is_not_a_success(self):
        import outcomes
        self.assertIsNone(outcomes.success_kind("ISWAP released a video of the attack on the army camp"))
        self.assertEqual(outcomes.success_kind("Troops foiled an attempted attack by bandits"), "foiled")


class TestAlertSetup(unittest.TestCase):
    def load(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bb_alerts2", ROOT / "alerts" / "alerts.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def test_env_file_is_read_without_overriding(self):
        import os
        import tempfile
        al = self.load()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "alerts.env"
            f.write_text("# comment\nBB_TEST_KEY = 'abc'\nBB_TEST_KEEP=new\n", encoding="utf-8")
            os.environ["BB_TEST_KEEP"] = "old"
            al.load_env(f)
            self.assertEqual(os.environ["BB_TEST_KEY"], "abc")
            self.assertEqual(os.environ["BB_TEST_KEEP"], "old")

    def test_server_refuses_to_share_trusted_map_on_wifi(self):
        import subprocess
        r = subprocess.run([sys.executable, str(ROOT / "server.py"), "--trusted", "--lan", "--port", "0"],
                           capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not shared on Wi-Fi", r.stderr + r.stdout)


class TestCommunityReports(unittest.TestCase):
    """Villager reports stay hidden until approved; review works only from this computer."""

    def setUp(self):
        import tempfile
        import community
        self.c = community
        self.tmp = Path(tempfile.mkdtemp())
        self._paths = (community.STORE, community.EXTERNAL)
        community.STORE, community.EXTERNAL = self.tmp / "store.json", self.tmp / "external.json"

    def tearDown(self):
        self.c.STORE, self.c.EXTERNAL = self._paths

    def test_needs_type_and_place(self):
        self.assertFalse(self.c.submit({"place": "Tsafe"})[0])
        self.assertFalse(self.c.submit({"type": "attack"})[0])
        self.assertTrue(self.c.submit({"type": "attack", "lat": 12.1, "lon": 6.9})[0])

    def test_pending_until_approved_and_contact_never_published(self):
        ok, rid = self.c.submit({"type": "kidnapping", "place": "Dansadau", "state": "Zamfara", "kidnapped": "12",
                                 "contact": "08030000000", "when": "2099-01-01T10:00"})
        self.assertTrue(ok)
        self.assertFalse(self.c.EXTERNAL.exists())
        r = self.c.listing("pending")[0]
        self.assertEqual(r["kidnapped"], 12)
        self.assertLessEqual(r["when"], datetime.now().isoformat())          # future dates are clamped
        ok, status = self.c.decide(rid, True, {"lga": "Maru", "killed": "2"})
        self.assertEqual((ok, status), (True, "approved"))
        ext = json.loads(self.c.EXTERNAL.read_text())
        self.assertEqual(len(ext), 1)
        self.assertNotIn("0803", json.dumps(ext))
        self.assertEqual(ext[0]["hint_lga"], "Maru")
        self.assertIn("2 people were killed", ext[0]["text"])
        self.c.decide(rid, True)                                              # approving twice adds nothing
        self.assertEqual(len(json.loads(self.c.EXTERNAL.read_text())), 1)

    def test_rejected_report_is_not_published(self):
        _, rid = self.c.submit({"type": "attack", "place": "Kauran Namoda"})
        self.c.decide(rid, False)
        self.assertFalse(self.c.EXTERNAL.exists())
        self.assertEqual(self.c.listing("rejected")[0]["id"], rid)

    def test_every_report_type_counts_as_a_security_incident(self):
        for t in self.c.TYPES:
            post = self.c.as_post({"id": "C1", "type": t, "place": "Gusau", "when": "2026-12-01T08:00", "text": ""})
            self.assertEqual(classify.classify(post["text"])["category"], "security", t)

    def test_server_review_needs_local_page_header(self):
        import server
        from http.server import ThreadingHTTPServer
        from functools import partial
        srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(server.Handler, directory=str(ROOT / "app")))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def call(path, body=None, headers=None):
            req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                         headers=headers or {})
            try:
                with opener.open(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        try:
            server.RECENT.clear()
            code, out = call("/api/report", {"type": "gunfire", "place": "Bakura"})
            self.assertEqual(code, 200)
            rid = out["id"]
            self.assertEqual(call("/api/reports")[0], 403)                                  # no header
            self.assertEqual(call("/api/reports", headers={"X-BB-Review": "1", "Origin": "http://evil.example"})[0], 403)
            code, out = call("/api/reports", headers={"X-BB-Review": "1"})
            self.assertEqual(code, 200)
            self.assertEqual(out["reports"][0]["id"], rid)
            self.assertEqual(call(f"/api/reports/{rid}/approve", {})[0], 403)
            code, out = call(f"/api/reports/{rid}/approve", {}, {"X-BB-Review": "1", "Origin": "http://localhost:8765"})
            self.assertEqual(out["status"], "approved")
            for _ in range(server.MAX_REPORTS_PER_HOUR):
                call("/api/report", {"type": "attack", "place": "Bakura"})
            self.assertEqual(call("/api/report", {"type": "attack", "place": "Bakura"})[0], 429)
        finally:
            srv.shutdown()
            server.RECENT.clear()
