"""Plan with things in the queue this ship can't make. No game is called. Run: py -m unittest tests.test_plan"""
import os, sys, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s


class Plan(unittest.TestCase):
    def setUp(self):
        self.asked = []
        def rid(n):
            if n not in ("Structural Brace", "Coolant"): raise ValueError(f"no recipe on this ship makes '{n}'")
            return {"Structural Brace": 1, "Coolant": 2}[n]
        def plan(q, goals, opens):
            self.asked.append((q, goals, list(opens))); [s.E.on_plan(n) for n in range(len(q))]; self.item = s.work["item"]
            return {"items": [{"name": str(r), "steps": [], "missing": []} for r, _ in q], "shopping": {"ores": [], "cant": []}, "t": 0}
        for p in (mock.patch.object(s, "fresh", lambda: True), mock.patch.object(s, "who", lambda: True), mock.patch.object(s, "log", lambda *a: None), mock.patch.dict(s.work), mock.patch.dict(s.can), mock.patch.dict(s.settings),
                  mock.patch.object(s.E, "find_target", rid), mock.patch.object(s.E, "plan_queue", plan), mock.patch.object(s.E, "by_kg", lambda r: False), mock.patch.object(s.E, "REC", {1: {"outputs_per_run": [{"per_run": 1}]}, 2: {"outputs_per_run": [{"per_run": 10}]}})):
            p.start(); self.addCleanup(p.stop)

    def queue(self, *names): s.settings["queue"] = [{"name": n, "qty": 2, "goals": {"HP": i}, "open": n == "Coolant"} for i, n in enumerate(names)]

    def test_plans_the_rest_and_says_what_it_left_out(self):
        self.queue("Luminalis Mining Lens", "Structural Brace", "Slug Round", "Coolant"); r = s.do_plan()
        self.assertEqual(self.asked, [([(1, 2), (2, 20)], [{"HP": 1}, {"HP": 3}], [1])]); self.assertEqual(self.item, 3)
        P = s.work["plan"]; self.assertEqual([x["name"] for x in P["items"]], ["Luminalis Mining Lens", "1", "Slug Round", "2"])
        self.assertIn("needs a Printer", P["items"][0]["cant"]); self.assertEqual([x["name"] for x in P["shopping"]["left_out"]], ["Luminalis Mining Lens", "Slug Round"])
        self.assertIn("2 of 4", r["text"]); self.assertIn("Luminalis", r["text"]); s.plan_view()

    def test_nothing_it_can_make(self):
        self.queue("Luminalis Mining Lens")
        with self.assertRaisesRegex(RuntimeError, "needs a Printer"): s.do_plan()

    def test_everything_can_be_made(self): self.queue("Structural Brace"); self.assertIsNone(s.do_plan()); self.assertEqual(s.work["shopping"]["left_out"], [])

    def test_a_task_that_ends_at_once_is_counted(self):
        n = s.work.get("ended", 0); s.work["running"] = None
        def fail(): raise RuntimeError("no")
        s.run("plan", fail)
        for _ in range(100):
            if s.work["running"] is None: break
            time.sleep(.01)
        self.assertEqual(s.work["ended"], n + 1); self.assertIn("plan failed", s.work["last"]["text"])


if __name__ == "__main__": unittest.main()
