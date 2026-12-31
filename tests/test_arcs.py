"""Fire holds a weapon that can't point at the target. The ship is a real one's layout (2026-12-31); no game is called."""
import json, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(H, d))
import arcs, server as ov

SHIP = json.load(open(os.path.join(H, "ship-lasers.json")))
LASERS = [m["module_id"] for m in SHIP["modules"] if m["type_name"] == "Cutting Laser"]
WAYS = arcs.mounts(SHIP["sections"], SHIP["modules"])
RIGHT, LEFT = sorted(LASERS, key=lambda m: WAYS[m][0][0])


class Arcs(unittest.TestCase):
    def can(self, *to): return [n for n, m in (("left", LEFT), ("right", RIGHT)) if arcs.reaches(WAYS[m], "Cutting Laser", to)]

    def test_one_way_only_and_as_the_pilot_says(self):
        self.assertEqual([len(WAYS[m]) for m in LASERS], [1, 1]); self.assertGreater(WAYS[LEFT][0][0], .7); self.assertLess(WAYS[RIGHT][0][0], -.7)

    def test_which_one_reaches(self):
        self.assertEqual(self.can(1, 0, 0), ["left"]); self.assertEqual(self.can(-1, 0, .3), ["right"]); self.assertEqual(self.can(0, -1, .5), ["left", "right"]); self.assertEqual(self.can(0, 1, .5), [])

    def test_in_doubt_it_fires(self):
        ex = next(m["module_id"] for m in SHIP["modules"] if "Extractor" in m["type_name"]); self.assertGreater(len(WAYS[ex]), 1)
        self.assertTrue(arcs.reaches(WAYS[ex], "Railgun", (0, 1, 0))); self.assertTrue(arcs.reaches(None, "Railgun", (0, 1, 0))); self.assertTrue(arcs.reaches(WAYS[LEFT], "Cutting Laser", None))

    def test_the_edge_does_not_flicker(self):
        up = lambda a: (0, a, 1)
        self.assertFalse(arcs.reaches(WAYS[LEFT], "Cutting Laser", up(.01))); self.assertTrue(arcs.reaches(WAYS[LEFT], "Cutting Laser", up(.01), firing=True)); self.assertFalse(arcs.reaches(WAYS[LEFT], "Cutting Laser", up(.1), firing=True))

    def fly(self, where, secs=8):
        """where(t) -> the target in the ship's frame. Returns what each laser did."""
        clock, log, said = [1000.0], [], []
        def sleep(s):
            clock[0] += max(s, .01); said.append(ov.fire["status"])
            if clock[0] > 1000 + secs: ov.fire["stop"] = True
        def call(c, **a):
            clock[0] += .1
            if c == "list_sections": return {"sections": SHIP["sections"]}
            if c == "list_modules": return {"modules": SHIP["modules"]}
            if c == "list_abilities": return {"modules": [{"module_id": m, "name": "Cutting Laser", "fire_mode": "beam", "online": True, "abilities": [{"commands": ["fire_weapon"], "usable": True}]} for m in LASERS]}
            if c in ("fire_weapon", "stop_weapon"): log.append((c[:4], "left" if a["module_id"] == LEFT else "right", round(clock[0] - 1000, 1)))
            if c == "get_direction":
                x, y, z = where(clock[0] - 1000); return {"direction": [1, 0, 0], "distance": 3000.0, "centre_distance": 3050.0, "ahead": z, "right": -x, "up": y}
            return {}
        guard = SimpleNamespace(refresh=lambda: None, target=lambda b: None, line=lambda *a, **k: "")
        ov.arc_memory.clear()
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov.gd, "Guard", lambda *a: guard), mock.patch.object(ov.gd, "Crew", lambda: None), \
             mock.patch.object(ov, "time", SimpleNamespace(time=lambda: clock[0], sleep=sleep)):
            ov.fire.update(on=True, stop=False, ball="5"); ov.fire_loop()
        return log, said

    def test_fire_uses_only_the_one_that_reaches(self):
        log, said = self.fly(lambda t: (.9, 0, .4)); self.assertEqual([x[1] for x in log if x[0] == "fire"], ["left"]); self.assertTrue(any("1/2 guns" in s and "can't point" in s for s in said), said[:3])

    def test_it_swaps_over_as_the_target_passes(self):
        log, _ = self.fly(lambda t: (.9, 0, .4) if t < 4 else (-.9, 0, .4)); self.assertEqual(log[0][:2], ("fire", "left")); self.assertEqual({x[:2] for x in log[1:3]}, {("stop", "left"), ("fire", "right")})

    def test_nothing_reaches_and_it_says_which_way_to_turn(self):
        log, said = self.fly(lambda t: (0, .9, .4) if t < 25 else (0, -.9, .4), 30); self.assertEqual({x[1] for x in log if x[0] == "fire"}, {"left", "right"}); self.assertGreater(min(x[2] for x in log), 25)
        self.assertTrue(any("Turn so it's below you" in s for s in said), said[:3])


if __name__ == "__main__": unittest.main()
