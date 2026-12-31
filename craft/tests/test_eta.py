"""How long the queue takes with the facilities a ship has, and assemblies that dock and detach. No game is called. Run: py -m unittest tests.test_eta"""
import os, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import eta, server as s


def step(runs, secs, facs, depth=0, takes=(), gives=None, **k): return dict(runs=runs, secs=secs, facs=facs, depth=depth, takes=list(takes), gives=gives or {}, **k)
def item(*steps, coming=(), waits=(), uses_own=(), until=0): return {"steps": list(steps), "coming": list(coming), "waits": list(waits), "uses_own": list(uses_own), "until": until}
ONE = eta.START_S + eta.COLLECT_S


class Eta(unittest.TestCase):
    def test_one_job(self): self.assertEqual(eta.simulate([item(step(5, 60, {"Printer": 5}))], {"Printer": [1]}, {}), [300 + ONE])

    def test_more_facilities_are_faster(self):
        it = [item(step(40, 60, {"Printer": 5}))]
        t = [eta.simulate(it, {"Printer": list(range(n))}, {})[0] for n in (1, 2, 4)]
        self.assertGreater(t[0], 1.8 * t[1]); self.assertGreater(t[1], 1.7 * t[2]); self.assertGreaterEqual(t[2], 600)

    def test_bigger_jobs_save_set_up_time(self):
        a, b = (eta.simulate([item(step(100, 10, {"Printer": m}))], {"Printer": [1]}, {})[0] for m in (5, 100)); self.assertAlmostEqual(a - b, 19 * ONE)

    def test_a_busy_facility_is_waited_for(self): self.assertEqual(eta.simulate([item(step(1, 60, {"Assembler": 1}))], {"Assembler": [1]}, {1: 200}), [260 + ONE])

    def test_parts_come_first_unless_the_hold_has_them(self):
        def run(girders): return eta.simulate([item(step(girders, 10, {"Printer": 50}, 1, gives={"Girder": 1}), step(2, 60, {"Assembler": 2}, takes=[(["Girder"], 10)], gives={"Brace": 1}))], {"Printer": [1], "Assembler": [2]}, {})[0]
        self.assertEqual(run(20), 200 + 120 + 2 * ONE); self.assertEqual(run(0), 120 + ONE)

    def test_what_a_running_job_makes_is_waited_for(self):
        it = item(step(1, 60, {"Assembler": 1}, takes=[(["Girder"], 10)], gives={"Brace": 1}), coming=[(500, {"Girder": 10})])
        self.assertEqual(eta.simulate([it], {"Assembler": [1]}, {2: 500}), [560 + ONE])

    def test_idle_facilities_work_ahead(self):
        a, b = item(step(5, 100, {"Printer": 5})), item(step(5, 100, {"Assembler": 5})); facs = {"Printer": [1], "Assembler": [2]}
        got = eta.simulate([a, b], facs, {}); self.assertLess(got[1], 600); self.assertGreaterEqual(got[1], got[0])
        self.assertGreater(eta.simulate([a, dict(b, waits=[0])], facs, {})[1], 1000)      # it takes what the first one makes

    def test_no_facility_for_it(self):
        with self.assertRaisesRegex(ValueError, "working Assembler"): eta.simulate([item(step(1, 5, {"Assembler": 1}))], {"Printer": [1]}, {})

    def test_a_long_queue_is_quick_to_work_out(self):
        its = [item(*[step(300, 5, {"Printer": 5, "Small": 5}, d, takes=[([f"p{d + 1}"], 1)] if d < 5 else [], gives={f"p{d}": 1}) for d in range(6)]) for _ in range(8)]
        t = time.time(); got = eta.simulate(its, {"Printer": [1, 2], "Small": [3, 4, 5]}, {}); self.assertLess(time.time() - t, 3); self.assertEqual(got, sorted(got))


class View(unittest.TestCase):
    """The same through the server: the queue against its plan, the facilities switched off or left alone."""
    def setUp(self):
        E = s.E; rec = {1: {"name": "Widget", "kind": "print", "run_seconds": 60, "facs": {"Printer": 5}, "inputs_per_run": [], "outputs_per_run": [{"name": "Widget", "per_run": 1}]}}
        plan = {"t": 1, "items": [{"rid": 1, "name": "Widget", "qty": 10, "per": 1, "unit": "", "missing": [], "steps": [{"rid": 1, "depth": 0, "kind": "print", "name": "Widget", "runs": 10, "facs": ["Printer"]}]}]}
        for p in (mock.patch.multiple(E, REC=rec, MAKES={"Widget": [(1, 1)]}, FAC={"Printer": [1, 2]}, OFF=set(), far=set(), far_job=set(), skip=set(), progs={}), mock.patch.dict(s.work, plan=plan, loaded=True, running=None),
                  mock.patch.dict(s.view, jobs=[]), mock.patch.dict(s.settings, queue=[{"name": "Widget", "qty": 10}], minutes=60), mock.patch.dict(s.eta_last, plan=None)): p.start(); self.addCleanup(p.stop)

    def test_the_time(self):
        r = s.eta_view(); self.assertEqual(r["facs"], [["Printer", 2]]); self.assertTrue(300 < r["secs"] < 350, r); self.assertIsNone(r["slow"]); self.assertFalse(r["short"])
        s.E.OFF = {2}; s.eta_last["plan"] = None; self.assertGreater(s.eta_view()["secs"], 600)
        s.settings["minutes"] = 5; s.eta_last["plan"] = None; self.assertEqual(s.eta_view()["slow"], "Widget")

    def test_a_changed_queue_needs_a_new_plan(self): s.settings["queue"] = [{"name": "Widget", "qty": 11}]; self.assertIn("press Plan", s.eta_view()["why"])

    def test_a_running_build(self):
        s.work["running"] = "build"; s.E.progs = {0: dict(s.E.new_prog(), left={1: 5}, jobs={1: (1, 5)})}
        s.view["jobs"] = [{"module_id": 1, "job": {"job_id": 7, "state": "running", "recipe_id": 1, "runs": 5, "seconds_left": 100, "makes": [{"type_name": "Widget", "quantity": 5}]}}]
        r = s.eta_view(); self.assertTrue(r["live"]); self.assertTrue(300 < r["secs"] < 330, r)


class Docking(unittest.TestCase):
    """The user's assemblies, 2026-12-31: connecting and detaching renames both halves, and Craft took the old names for extra ships."""
    def test_it_follows_the_cargo_holds(self):
        ship = {}
        def aboard(i, name, boxes):
            ship.clear(); ship.update(ship_item_id=i, ship_name=name, solar_system_id=0)
            items = [{"item_id": n, "container_id": b, "type_name": t, "quantity": q} for n, (b, t, q) in enumerate((b, t, q) for b, g in boxes.items() for t, q in g.items())]
            have = {}
            for x in items: have[x["type_name"]] = have.get(x["type_name"], 0) + x["quantity"]
            s.E.last_have, s.E.hold = have, (items, [{"container_id": b} for b in boxes], 0); s.keep_hold(); s.keep_hold()
        with mock.patch.object(s, "gp", mock.Mock(call=lambda c, **a: dict(ship))), mock.patch.object(s, "STORES_FILE", tempfile.mktemp()), mock.patch.dict(s.stores, clear=True), mock.patch.dict(s.aboard, id=None, since=0.0), mock.patch.object(s, "log", lambda m: None):
            aboard(1, "Whole", {11: {"Carbon": 5}, 12: {"Copper": 7, "Carbon": 1}}); aboard(9, "Far base", {99: {"Silica": 3}})
            aboard(2, "Half", {11: {"Carbon": 5}}); self.assertEqual(set(s.stores), {"1", "2", "9"})      # detached: the other half still has its own hold
            self.assertEqual(s.stores["1"]["items"], {"Copper": 7, "Carbon": 1}); self.assertEqual(s.E.base, {"Copper": 7, "Carbon": 1, "Silica": 3})
            aboard(3, "Other half", {12: {"Copper": 7, "Carbon": 1}}); self.assertEqual(set(s.stores), {"2", "3", "9"}); self.assertEqual(s.E.base, {"Carbon": 5, "Silica": 3})
            aboard(4, "Whole again", {11: {"Carbon": 5}, 12: {"Copper": 7}}); self.assertEqual(set(s.stores), {"4", "9"}); self.assertEqual(s.E.base, {"Silica": 3})
            s.stores["9"]["on"] = False; aboard(5, "Base, renamed", {99: {"Silica": 2}}); self.assertNotIn("9", s.stores); self.assertFalse(s.stores["5"]["on"]); self.assertIn("4", s.stores)


if __name__ == "__main__": unittest.main()
