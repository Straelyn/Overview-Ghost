"""The hub's Cargo and Industry controls against a stand-in game. Run: py -m unittest tests.test_hub"""
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s
from hub import Hub

BIG = 9007199254740995123      # ids are too long for the page's numbers: they travel as text


class Game:
    def __init__(self):
        self.items = [dict(item_id=BIG, type_id=1, type_name="Feldspar", quantity=100.0, unit="kg", volume=10, container_id=71, is_fuel=False),
                      dict(item_id=BIG + 1, type_id=2, type_name="M-Lens", quantity=5, unit="units", volume=1, container_id=71, is_fuel=False)]
        self.log, self.refuse = [], {}
    def call(self, cmd, **a):
        self.log.append((cmd, a))
        if cmd in self.refuse: return {"code": "refused", "message": self.refuse[cmd]}
        if cmd == "list_cargo":
            return {"items": [dict(i) for i in self.items], "containers": [dict(container_id=c, name="Cargo Bin", capacity=100, used=1, free=99, dedicated=False) for c in (71, 72)]}
        if cmd == "move_to_container":
            i = next(i for i in self.items if i["item_id"] == a["item_id"])
            if a["quantity"]: i["quantity"] -= a["quantity"]; self.items.append(dict(i, item_id=BIG + 9, quantity=a["quantity"], container_id=a["container_id"]))
            else: i["container_id"] = a["container_id"]
        if cmd == "start_job": return {"started": True, "runs": 2, "seconds": 60, "outputs": [{"type_name": "Plate", "quantity": 4}]}
        if cmd == "stop_job": return {"job": {"state": "ready" if a.get("now") else "discontinuing", "seconds_left": 0}}
        if cmd == "pause_job": return {"job": {"state": "paused", "seconds_left": 41}}
        if cmd == "list_dock_hold": return {"code": "no_hold", "message": "not docked"}
        if cmd == "list_nearby": return {"objects": [dict(ball_id=5, type_name="Field Storage", group_name="Storage", name="Box", distance=900), dict(ball_id=6, type_name="Smart Storage Unit", group_name="Storage", distance=1500),
                                                     dict(ball_id=7, type_name="Wreck", group_name="Wreck", distance=9000), dict(ball_id=8, type_name="Asteroid", group_name="Asteroid", distance=10)]}
        if cmd == "list_storage": return {"kind": "cargo_bay" if a["ball_id"] == 5 else "smart_storage", "items": [dict(item_id=33, type_id=1, type_name="Iron", quantity=8)]}
        return {}
    def n(self, cmd): return [a for c, a in self.log if c == cmd]


class HubTest(unittest.TestCase):
    def setUp(self):
        self.g = g = Game(); self.h = Hub(s)
        job = {"job_id": 1, "state": "running", "seconds_left": 50, "runs": 3}
        keep = dict(s.view), dict(s.ENDS), dict(s.work)
        for p in (mock.patch.object(s, "gp", mock.Mock(call=g.call)), mock.patch.object(s.E, "call", g.call), mock.patch.object(s, "keep_hold", lambda: None), mock.patch.object(s, "log", lambda m: None),
                  mock.patch.object(s.E, "REC", {}), mock.patch.object(s.E, "skip", {12})):
            p.start(); self.addCleanup(p.stop)
        s.view["jobs"] = [{"module_id": 11, "name": "Printer", "job": None}, {"module_id": 12, "name": "Refinery", "job": job}]; s.ENDS.clear(); s.work["running"] = None
        def back(): s.view.clear(); s.view.update(keep[0]); s.ENDS.clear(); s.ENDS.update(keep[1]); s.work.clear(); s.work.update(keep[2]); s.E.hold = None
        self.addCleanup(back); s.E.read_cargo()
    def act(self, cmd, **a): return self.h.act({"cmd": "hub_" + cmd, **a})

    def test_boxes(self):
        c = self.h.cargo(); self.assertEqual([b["name"] for b in c["boxes"]], ["Cargo Bin 1", "Cargo Bin 2"]); self.assertEqual(c["boxes"][0]["items"][0]["id"], str(BIG))

    def test_move_whole_and_part(self):
        r = self.act("move", items=[str(BIG), str(BIG + 1)], to="72"); self.assertEqual(r["note"], "moved 2 stacks")
        self.assertEqual([a["item_id"] for a in self.g.n("move_to_container")], [BIG, BIG + 1]); self.assertEqual(len(self.h.cargo()["boxes"][1]["items"]), 2)
        self.act("move", items=[str(BIG)], to="71", quantity="25.5"); self.assertEqual(self.g.n("move_to_container")[-1]["quantity"], 25.5)

    def test_bad_amounts_never_reach_the_game(self):
        for q in ("-1", "x", "nan", 101, "0.2"): self.assertIn("code", self.act("split", item=str(BIG + 1), quantity=q))
        self.assertIn("code", self.act("split", item=str(BIG), quantity=100)); self.assertFalse(self.g.n("split_stack"))
        self.assertEqual(self.act("move", items=["4"], to="72")["code"], "gone"); self.assertEqual(self.act("move", items=[str(BIG)], to="99")["code"], "gone"); self.assertFalse(self.g.n("move_to_container"))

    def test_refusals_are_told(self):
        self.g.refuse["move_to_container"] = "only ore fits"; r = self.act("move", items=[str(BIG)], to="72"); self.assertEqual(r["code"], "refused"); self.assertIn("only ore fits", r["message"])

    def test_second_press(self):
        for c, a in (("jettison", {"items": [str(BIG)]}), ("stop", {"module": "12", "now": True}), ("drop", {"module": "12"})): self.assertEqual(self.act(c, **a)["code"], "no", c)
        self.assertFalse(self.g.n("jettison") + self.g.n("stop_job") + self.g.n("jettison_industry_items"))
        self.act("jettison", items=[str(BIG), str(BIG + 1)], sure=True); self.assertEqual(len(self.g.n("jettison")), 1)

    def test_jobs_never_read_the_facilities_again(self):
        self.assertIn("note", self.act("start", module="11", recipe=5, runs=2)); j = s.jobs_view()
        self.assertEqual((j[0]["state"], j[0]["runs"], j[0]["makes"]), ("running", 2, "4 Plate")); self.assertIsNotNone(j[0]["ends"])
        self.act("pause", module="12"); j = s.jobs_view()[1]; self.assertEqual((j["state"], j["left"], j["ends"]), ("paused", 41, None))
        self.act("stop", module="12", now=True, sure=True); self.assertEqual(s.jobs_view()[1]["state"], "ready")
        self.act("collect", module="12"); self.assertEqual(s.jobs_view()[1]["state"], "idle"); self.assertFalse(self.g.n("list_industry"))

    def test_busy_facility(self): self.assertIn("already has a job", self.act("start", module="12", recipe=5)["message"]); self.assertFalse(self.g.n("start_job"))

    def test_hands_off_while_building(self):
        s.work["running"] = "build"
        for c in ("start", "collect", "pause", "resume", "stop"): self.assertIn("Leave alone", self.act(c, module="11", recipe=5)["message"], c)
        self.assertIn("note", self.act("pause", module="12"))      # left alone by the build: yours
        books = s.E.items; self.act("move", items=[str(BIG)], to="72"); self.assertIs(s.E.items, books); self.assertEqual(len(self.h.cargo()["boxes"][1]["items"]), 1)

    def test_near(self):
        self.act("near"); p = {x["name"]: x for x in self.h.near["places"]}; self.assertEqual({k: v["kind"] for k, v in p.items()}, {"Box": "storage", "Smart Storage Unit": "smart"})
        self.act("move", items=[str(BIG)], to="near:5"); self.assertEqual(self.g.n("put_in_storage")[0]["ball_id"], 5)
        self.act("take", **{"from": "5", "items": ["33"], "quantity": 3}); self.assertEqual(self.g.n("take_from_storage")[0]["quantity"], 3)
        self.assertIn("wallet", self.act("move", items=[str(BIG)], to="near:6")["message"]); self.assertIn("wallet", self.act("take", **{"from": "6", "items": ["33"]})["message"])


if __name__ == "__main__": unittest.main()
