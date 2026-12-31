"""Go to a remembered rock: ends beside it, and says what the cast costs and what the sun does. No game is called."""
import math, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
for d in ('..', os.path.join('..', 'overview')): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import server as ov

AU = 1.496e11
ROCK = {"id": "r1", "sys": 30001, "sys_name": "X", "name": "Core Ingot", "pos": [5e10, 0.0, 0.0], "holds": ""}


class RockGoto(unittest.TestCase):
    def ask(self, cmd, suns, k=2e8, quote=None, sys_=30001, tools=None):
        self.went, self.asked = [], []
        def call(c, **a):
            self.asked.append((c, a))
            return {"get_ship_state": {"position": [0.0, 0.0, 0.0]}, "get_temperature": {"overheat_at": 737}, "get_cast_quote": quote or {"castable": True, "charge_s": 5, "fuel_kg": 320, "arrival": 1}}.get(c, {})
        T = SimpleNamespace(suns=lambda: suns, heat_k=lambda: k)
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "MineTools", tools or (lambda: T)), mock.patch.dict(ov.state, {"ship": {"solar_system_id": sys_, "position": [0.0, 0.0, 0.0]}}), \
             mock.patch.object(ov.rock_memory, "get", lambda i: ROCK if i == "r1" else None), mock.patch.object(ov, "job", {"running": False}), mock.patch.object(ov, "goto_place", self.went.append), \
             mock.patch.object(ov, "on_own_client", lambda f: f), mock.patch.object(ov.threading, "Thread", lambda target, args=(), daemon=None: SimpleNamespace(start=lambda: target(*args))):
            return ov.rmem_cmd(cmd, {"id": "r1"})

    def test_goes_beside_it_not_into_it(self):
        self.assertEqual(self.ask("rmem_goto", []), {"started": True}); p = self.went[0]["pos"]; self.assertAlmostEqual(math.dist(p, ROCK["pos"]), 5000, 0); self.assertLess(p[0], ROCK["pos"][0])

    def test_quote_far_from_the_sun(self):
        q = self.ask("rmem_quote", [[0.0, 9e12, 0.0]])["quote"]; self.assertEqual((q["ok"], q["fuel_kg"], q["risks"]), (True, 320, [])); self.assertEqual(self.went, [])

    def test_hot_at_the_rock(self):      # 1.5e11 m off: 2e8 / sqrt(1.5e11) = 516 K; closer = past what the pilot stands
        q = self.ask("rmem_quote", [[5e10, 1.5e11, 0.0]])["quote"]; self.assertEqual(len(q["risks"]), 1); self.assertIn("516 K", q["risks"][0]); self.assertNotIn("hurt", q["risks"][0])
        self.assertIn("starts to hurt", self.ask("rmem_quote", [[5e10, 5e10, 0.0]])["quote"]["risks"][0])

    def test_any_sun_on_the_way(self):
        r = self.ask("rmem_quote", [[0.0, 9e12, 0.0], [2.5e10, 3e8, 0.0]], k=1)["quote"]["risks"]; self.assertEqual(len(r), 1); self.assertIn("past a sun", r[0])

    def test_a_check_that_fails_is_said(self):
        def bad(): raise KeyError("x")
        self.assertIn("couldn't check the sun", self.ask("rmem_quote", [], tools=bad)["quote"]["risks"][0])

    def test_other_system(self): self.assertEqual(self.ask("rmem_goto", [], sys_=5)["code"], "other_system"); self.assertEqual(self.went, [])


if __name__ == "__main__": unittest.main()
