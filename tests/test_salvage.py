"""Salvage: the lasers go off the moment a piece is cut out. No game is called."""
import os, sys, time, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "overview"))
import server as ov
from types import SimpleNamespace


class Salvage(unittest.TestCase):
    def go(self, left, bites=True, says=True, give_up=6, flicker=False):
        """left: seconds of beam in the piece. The empty piece stays on grid, as in the game."""
        t0, log, st = time.time(), [], {"on": {}, "done": None, "fails": [{"at": time.time() - 60, "module_id": 1, "reason": ov.CUT_DONE, "seq": 1}]}
        def call(c, **a):
            now = time.time(); m = a.get("module_id")
            if st["on"] and st["done"] is None and now - min(st["on"].values()) >= left: st["done"] = now
            if st["done"] and says:
                for k in st["on"]:
                    if not any(f["module_id"] == k and f["at"] > st["on"][k] for f in st["fails"]): st["fails"].append({"at": now, "module_id": k, "reason": ov.CUT_DONE, "seq": 9})
            if c == "get_direction": return {"direction": [1, 0, 0], "distance": 5000.0, "centre_distance": 5100.0}
            if c == "get_ship_state": return {"radius": 50}
            if c == "fire_weapon": st["on"][m] = now; log.append(("fire", m, now - t0)); return {}
            if c == "stop_weapon": st["on"].pop(m, None); log.append(("off", m, now - t0)); return {}
            if c == "aim_weapon": return {}
            if c == "get_beam_state":
                if st["done"] and not says: return {"failures": [], "firing": True, "hitting": False, "hit_ball_id": None, "reach": 12992}      # as recorded 2026-12-31
                return {"failures": list(st["fails"]), "firing": True, "hitting": bites and not flicker, "hit_ball_id": 7 if bites else None, "reach": 5050 if bites else 12992, "last_damage_at": None}
            if c == "list_nearby": return {"objects": [{"ball_id": "9"}] + ([] if st["done"] and not says else [{"ball_id": "7"}])}
            return {}
        guard = SimpleNamespace(refresh=lambda: None, target=lambda b: None, line=lambda *a, **k: None)
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "weapons", lambda: {i: {"name": "Cutting Laser", "why": ""} for i in (1, 2, 3)}), mock.patch.object(ov.gd, "Guard", lambda *a: guard), mock.patch.object(ov.gd, "Crew", lambda: None):
            ov.cut.update(on=True, stop=False)
            import threading; threading.Timer(give_up, lambda: ov.cut.update(stop=True)).start()
            ov.cut_loop("7")
        return log, st, t0

    def setUp(self): ov.cut_out.clear()

    def test_off_at_once_and_never_refired(self):
        log, st, t0 = self.go(1.5)
        self.assertEqual([x[1] for x in log if x[0] == "fire"], [1, 2, 3])                    # each fired once
        self.assertLess(max(x[2] for x in log if x[0] == "off") - (st["done"] - t0), 0.9)
        self.assertFalse(st["on"]); self.assertIn("all cut up", ov.cut["status"]); self.assertIn("7", ov.cut_out)

    def test_the_piece_vanishes_without_a_word(self):
        """Recorded 2026-12-31: gone from the list, get_direction still answers, the beams go 13 km past it, no message."""
        log, st, t0 = self.go(1.5, says=False)
        self.assertEqual([x[1] for x in log if x[0] == "fire"], [1, 2, 3]); self.assertLess(max(x[2] for x in log if x[0] == "off") - (st["done"] - t0), 0.9)
        self.assertIn("all cut up", ov.cut["status"])

    def test_a_flicker_never_restarts_a_beam_on_the_piece(self):
        with mock.patch.object(ov, "CUT_CHECK_S", 0.5): log, st, _ = self.go(99, flicker=True, give_up=3)
        self.assertEqual([x[1] for x in log if x[0] == "fire"], [1, 2, 3]); self.assertEqual([x[2] < 2.9 for x in log if x[0] == "off"], [False] * 3)

    def test_an_old_message_does_not_stop_a_new_cut(self):
        log, st, _ = self.go(99, give_up=2); self.assertEqual(ov.cut["status"], "salvage lasers off"); self.assertNotIn("7", ov.cut_out)

    def test_a_beam_that_really_misses_still_tries_again(self):
        def none(*a): return False
        with mock.patch.object(ov, "CUT_CHECK_S", 0.5), mock.patch.object(ov, "REFIRE_GAP_S", 0.2):
            log, st, _ = self.go(99, bites=False, give_up=3)
        self.assertEqual(ov.cut["status"], "salvage lasers off")

    def test_the_wreck_offers_its_next_piece(self):
        row = lambda b, g, d: {"ball_id": b, "group_name": g, "azimuth": 0.0, "elevation": 0.0, "distance": d}
        rows = [row(1, "Wreck", 5000), row(7, ov.CUTTABLE, 5010), row(8, ov.CUTTABLE, 5300)]
        with mock.patch.dict(ov.state, objects=rows):
            self.assertEqual(ov.cut_target(1), "7"); ov.cut_out["7"] = 1; self.assertEqual(ov.cut_target(1), "8")
            ov.cut_out["8"] = 1; self.assertRaises(ValueError, ov.cut_target, 1); self.assertEqual(ov.cut_target(7), "7")      # picked by hand: your call

    def test_fire_leaves_the_tools_alone(self):
        names = ["Crude Matter Extractor", "Cutting Laser", "Material Analyzer", "Railgun"]
        rows = {"modules": [{"module_id": i, "name": n, "online": True, "abilities": [{"commands": ["fire_weapon"], "usable": True}]} for i, n in enumerate(names)]}
        with mock.patch.object(ov, "gp", SimpleNamespace(call=lambda c, **a: rows)):
            self.assertEqual([g["name"] for g in ov.arms().values()], ["Cutting Laser", "Railgun"]); self.assertEqual(len(ov.weapons()), 4)
        fired = []
        def call(c, **a):
            if c == "list_abilities": return rows
            if c == "fire_weapon": fired.append(a["module_id"]); ov.fire["stop"] = True
            return {"direction": [1, 0, 0], "distance": 5000.0} if c == "get_direction" else {}
        guard = SimpleNamespace(refresh=lambda: None, target=lambda b: None, line=lambda *a, **k: None)
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov.gd, "Guard", lambda *a: guard), mock.patch.object(ov.gd, "Crew", lambda: None):
            ov.fire.update(on=True, stop=False, ball="5"); ov.fire_loop()
        self.assertEqual(fired, [1])


if __name__ == "__main__": unittest.main()
