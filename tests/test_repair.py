"""The Repair button on a made-up ship. Run: py -m unittest tests.test_repair"""
import os, sys, unittest
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(H, d))
import server as ov


class Ship:
    """Repair units that start at once and stop at the end of a 5 s cycle, and a gun that is none of Repair's business."""
    def __init__(self, n=3, active=(), offline=(), why=None, answers=True, cycle="12 s", fails=()):
        self.cycle, self.fails, self.began = cycle, list(fails), {}
        self.t, self.did, self.why, self.answers, self.press = 1000.0, [], why, answers, None
        self.u = {i: {"active": i in active, "online": i not in offline, "end": None} for i in range(1, n + 1)}
    def time(self): return self.t
    def sleep(self, s):
        self.t += s
        if self.press: p, self.press = self.press, None; p()
    def call(self, c, **a):
        for u in self.u.values():
            if u["end"] and self.t >= u["end"]: u.update(active=False, end=None)
        if c == "list_modules":
            if not self.answers: return {"code": "timeout", "message": "no answer"}
            return {"modules": [{"module_id": i, "type_name": "Section Repair Unit (SRU)", "group_name": "Repairer", "active": u["active"], "online": u["online"], "offline_reason": self.why if not u["online"] else None}
                                for i, u in self.u.items()] + [{"module_id": 99, "type_name": "Extractor A", "group_name": "Extractor", "active": True, "online": True}]}
        if c == "show_info": return {"attributes": [{"attribute_id": 30, "value": "0.11 MW"}] + ([{"attribute_id": 73, "name": "Duration", "value": self.cycle}] if self.cycle else [])}
        self.did.append((c, a["module_id"])); u = self.u[a["module_id"]]
        if c == "set_module_online": u["online"] = a["online"]; return {"online": a["online"], "changed": True, "offline_reason": None}
        if c == "activate_module":
            if not u["online"]: return {"code": "offline", "message": "offline"}
            if a["module_id"] in self.fails: self.fails.remove(a["module_id"]); return {"active": False, "note": "busy"}
            u["active"] = True; self.began[a["module_id"]] = self.t; return {"active": True}
        if c == "deactivate_module":
            if not u["active"]: return {"code": "not_active", "message": "it isn't running"}
            u["end"] = self.t + 5; return {}
        raise Exception(c)
    def running(self): return [i for i, u in self.u.items() if u["active"]]


class Repair(unittest.TestCase):
    def press(self, s, on, then=None):
        d = dict(ov.repair.defaults, want=on, busy=True, until=s.t + ov.REPAIR_FOR_S)
        if then is not None: s.press = lambda: d.update(want=then, until=s.t + ov.REPAIR_FOR_S)
        with mock.patch.object(ov, "gp", s), mock.patch.object(ov, "time", mock.Mock(time=s.time, sleep=s.sleep)): ov.repair_set(d)
        self.assertFalse(d["busy"]); self.assertNotIn(99, [m for _, m in s.did]); return d

    def test_all_on(self):
        s = Ship(active=(2,)); d = self.press(s, True)
        self.assertEqual(s.running(), [1, 2, 3]); self.assertNotIn(("activate_module", 2), s.did); self.assertEqual(d["status"], "repair on: 3 of 3 running")

    def gaps(self, s): t = sorted(s.began.values()); return [round(b - a, 1) for a, b in zip(t, t[1:])]

    def test_spread_over_one_cycle(self):
        for n, cycle, gap in ((2, "12 s", 6), (3, "12 s", 4), (4, "13.4 s", 3.35), (8, "12 s", 1.5), (3, None, 4)):
            s = Ship(n=n, cycle=cycle); self.press(s, True); self.assertEqual(len(s.running()), n); self.assertEqual(s.began[1], 1000.0)
            for g in self.gaps(s): self.assertAlmostEqual(g, gap, delta=0.3)

    def test_no_cycle_time_still_starts_them_all(self):
        s = Ship(); real = s.call
        def call(c, **a):
            if c == "show_info": raise RuntimeError("pipe closed")
            return real(c, **a)
        s.call = call; self.press(s, True); self.assertEqual(s.running(), [1, 2, 3]); [self.assertAlmostEqual(g, 4, delta=0.3) for g in self.gaps(s)]

    def test_an_offline_one_keeps_the_rhythm(self):
        s = Ship(offline=(2, 3)); self.press(s, True); [self.assertAlmostEqual(g, 4, delta=0.3) for g in self.gaps(s)]; self.assertEqual(len(s.running()), 3)
        self.assertEqual([x for x in s.did if x[0] == "set_module_online"], [("set_module_online", 2), ("set_module_online", 3)])

    def test_one_that_fails_once_is_tried_again(self):
        s = Ship(fails=(1, 2)); d = self.press(s, True); self.assertEqual(s.running(), [1, 2, 3]); self.assertEqual(d["status"], "repair on: 3 of 3 running")
        [self.assertGreater(g, 1.9) for g in self.gaps(s)]

    def test_stop_while_they_start_is_at_once(self):
        s = Ship(n=4); self.press(s, True, then=False); self.assertEqual(s.running(), []); self.assertEqual(list(s.began), [1]); self.assertLess(s.t, 1009)

    def test_all_off(self):
        s = Ship(active=(1, 3)); d = self.press(s, False)
        self.assertEqual(s.running(), []); self.assertEqual(s.did, [("deactivate_module", 1), ("deactivate_module", 3)]); self.assertEqual(d["status"], "repair off")

    def test_an_offline_one_is_switched_on_first(self):
        s = Ship(offline=(2,)); self.press(s, True); self.assertEqual(s.running(), [1, 2, 3]); self.assertIn(("set_module_online", 2), s.did)

    def test_main_power_off_is_said(self):
        s = Ship(n=1, offline=(1,), why="Main power is off"); d = self.press(s, True); self.assertEqual(s.did, []); self.assertEqual(d["status"], "repair on: 0 of 1 running · Main power is off")

    def test_pressed_again_while_they_stop(self):
        s = Ship(active=(1, 2, 3)); d = self.press(s, False, then=True); self.assertEqual(s.running(), [1, 2, 3]); self.assertEqual(d["status"], "repair on: 3 of 3 running")
        self.assertTrue(all(u["end"] is None for u in s.u.values()))

    def test_pressed_again_while_they_start(self):
        s = Ship(); self.press(s, True, then=False); self.assertEqual(s.running(), [])

    def test_none_fitted_or_no_answer(self):
        self.assertEqual(self.press(Ship(n=0), True)["status"], "no repair unit on this ship"); self.assertIn("didn't answer", self.press(Ship(answers=False), True)["status"])

    def test_the_look_is_seldom(self):
        s, d, n = Ship(active=(1,)), ov.repair.d(7), []; real = s.call; s.call = lambda c, **a: n.append(c) or real(c, **a)
        with mock.patch.object(ov, "gp", s), mock.patch.object(ov, "time", mock.Mock(time=s.time, sleep=s.sleep)):
            for _ in range(60): ov.repair_look(7); s.t += 1
        self.assertEqual((d["n"], d["on"]), (3, 1)); self.assertLessEqual(len(n), 6)


if __name__ == "__main__": unittest.main()
