"""Scoop on a made-up wreck field where every read costs the game time. Run: py -m unittest tests.test_scoop"""
import os, sys, unittest
from unittest import mock
for _d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), _d))
import server as ov


class Field:
    """A harpoon that reels in one pile at a time (4 s each) and keeps two orders; more are dropped, as in the game."""
    def __init__(self, piles=20, wrecks=150, stacks=200, room=1e9, lost=()):
        self.t, self.asked, self.busy, self.orders, self.aboard, self.room, self.lost, self.drops = 1000.0, {}, 0.0, [], 0, room, set(lost), 0
        self.piles = {str(i): 300 + 60 * i for i in range(piles)}; self.wrecks, self.stacks = wrecks, stacks
    def time(self): return self.t
    def sleep(self, s): self.go(s)
    def go(self, s):
        end = self.t + s
        while self.orders and max(self.orders[0][1], getattr(self, "free", 0)) + 4 <= end:
            b, t = self.orders.pop(0); self.free = max(t, getattr(self, "free", 0)) + 4
            if self.room >= 1: self.piles.pop(b, None); self.aboard += 1; self.room -= 1
        self.t = end
    def cost(self, s): self.busy += s; self.go(s)
    def call(self, c, **a):
        self.asked[c] = self.asked.get(c, 0) + 1
        if c == "get_ship_state": self.cost(.1); return {"position": [0, 0, 0]}
        if c == "list_cargo": self.cost(.1 + .002 * self.stacks); return {"containers": [{"free": self.room}]}
        if c == "list_nearby":
            rows = [{"ball_id": b, "group_id": 5, "group_name": "Salvage", "type_name": "Salvaged Materials", "distance": d} for b, d in self.piles.items()]
            if 7 not in a.get("skip_group_ids", []): rows += [{"ball_id": f"w{i}", "group_id": 7, "group_name": "Wreck", "type_name": "Wreck", "distance": 200 + 10 * i} for i in range(self.wrecks)]
            rows.sort(key=lambda o: o["distance"]); self.cost(.1 + .004 * len(rows)); return {"objects": rows[:100], "truncated": len(rows) > 100}
        if c == "take":
            self.cost(.1); b = str(a["ball_id"])
            if len(self.orders) >= 2 or b in self.lost: self.drops += 1
            else: self.orders.append((b, self.t))
            return {}
        raise Exception(c)


class Scoop(unittest.TestCase):
    def go(self, **k):
        f = Field(**k)
        with mock.patch.object(ov, "gp", f), mock.patch.object(ov, "time", mock.Mock(time=f.time, sleep=f.sleep, strftime=lambda *a: "")), mock.patch.object(ov, "LOG", os.devnull):
            ov.job.update(running=False, stop=False, why="", end=None); ov.scoop(5000)
        f.end = ov.job["end"]["text"]; f.took = f.t - 1000; return f

    def test_light_on_the_game_and_no_slower(self):
        f = self.go(); self.assertEqual((f.aboard, f.piles), (20, {}), f.end); self.assertIn("20 piles aboard", f.end)
        self.assertLess(f.busy / f.took, .27); self.assertLess(f.took, 130); self.assertLessEqual(f.asked["list_cargo"], 6); self.assertLess(f.drops, 3)
        if os.environ.get("SHOW"): print(f"{f.took:.0f} s, game busy {f.busy:.0f} s = {f.busy / f.took:.0%}, {sum(f.asked.values())} questions, {f.drops} orders dropped, {f.asked}")

    def test_full_hold_and_piles_that_never_come(self):
        f = self.go(room=7); self.assertIn("full", f.end); self.assertEqual(f.aboard, 7)
        f = self.go(piles=6, lost=["2"]); self.assertEqual((f.aboard, list(f.piles)), (5, ["2"])); self.assertIn("1 left", f.end)

    def test_goes_back_for_a_pile_whose_orders_got_lost(self):
        f = Field(piles=6); real, n = f.call, []
        def call(c, **a):
            if c == "take" and str(a["ball_id"]) == "2" and len(n) < 2: n.append(1); f.cost(.1); return {}      # two orders the game drops
            return real(c, **a)
        f.call = call
        with mock.patch.object(ov, "gp", f), mock.patch.object(ov, "time", mock.Mock(time=f.time, sleep=f.sleep, strftime=lambda *a: "")), mock.patch.object(ov, "LOG", os.devnull):
            ov.job.update(running=False, stop=False, why="", end=None); ov.scoop(5000)
        self.assertEqual(f.piles, {}); self.assertIn("6 piles aboard", ov.job["end"]["text"]); self.assertNotIn("left", ov.job["end"]["text"])

    def test_mine_gets_its_ore_first(self):
        """The Brimstone lay farthest out, and came last (2026-12-31)."""
        f = Field(piles=8); real, took = f.call, []
        def call(c, **a):
            r = real(c, **a)
            if c == "list_nearby":
                for o in r["objects"]: o["type_name"] = "Brimstone" if o["ball_id"] in ("6", "7") else o["type_name"]
            if c == "take": took.append(str(a["ball_id"]))
            return r
        f.call = call; part = {"wanted": {"Brimstone"}}
        with mock.patch.object(ov, "gp", f), mock.patch.object(ov, "time", mock.Mock(time=f.time, sleep=f.sleep, strftime=lambda *a: "")), mock.patch.object(ov, "LOG", os.devnull):
            ov.job.update(running=True, stop=False, why="", end=None); ov.scoop(5000, part); ov.job.update(running=False)
        self.assertEqual((took[:3], f.aboard, part["why"]), (["6", "7", "0"], 8, ""))
        f = Field(piles=8); real = f.call; f.call = call; took.clear(); part = {"wanted": {"Brimstone"}, "only": True}
        with mock.patch.object(ov, "gp", f), mock.patch.object(ov, "time", mock.Mock(time=f.time, sleep=f.sleep, strftime=lambda *a: "")), mock.patch.object(ov, "LOG", os.devnull):
            ov.job.update(running=True, stop=False, why="", end=None); ov.scoop(5000, part); ov.job.update(running=False)
        self.assertEqual((took, f.aboard, part["why"]), (["6", "7"], 2, ""))      # the rest stays out there

    def test_stop_ends_the_rest_at_once(self):
        f = Field(wrecks=2000, stacks=4000); sleep = f.sleep; asked = []
        def stop(s):
            sleep(s)
            if not asked and f.asked.get("take", 0) >= 3: asked.append(f.t); ov.job["stop"] = True
        with mock.patch.object(ov, "gp", f), mock.patch.object(ov, "time", mock.Mock(time=f.time, sleep=stop, strftime=lambda *a: "")), mock.patch.object(ov, "LOG", os.devnull):
            ov.job.update(running=False, stop=False, why="", end=None); ov.scoop(5000)
        self.assertTrue(asked); self.assertLess(f.t - asked[0], 1); self.assertFalse(ov.job["running"])

    def test_the_overview_rests_when_the_game_is_slow(self):
        self.assertAlmostEqual(ov.poll_rest(.4, False), 1.6); self.assertAlmostEqual(ov.poll_rest(2, False), 4); self.assertEqual(ov.poll_rest(9, False), 5); self.assertAlmostEqual(ov.poll_rest(.4, True), 3.6)


if __name__ == "__main__":
    unittest.main()
