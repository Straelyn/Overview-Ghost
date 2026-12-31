"""The end of a Leap: let go by the braking measured on this very trip. The game's flight law, no game is called."""
import copy, math, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import server as ov

OLD = {"tau": 5.24, "ratio": 1.052, "runs": [[2457, 12400], [997, 5100], [1976, 10137], [665, 3732], [2218, 19714], [2508, 13398], [2508, 13537], [2508, 13291]]}      # the real file, 2026-12-31


class Brake(unittest.TestCase):
    def leap(self, db, tau, far, tick=.55, top=2508):
        """Metres short of the stop point (minus: past it)."""
        now = [100.0]; x = v = 0.0; h = .01
        def fly(secs, want):
            nonlocal x, v
            for _ in range(round(secs / h)): v += (want - v) * h / tau; x += v * h; now[0] += h
        with mock.patch.multiple(ov, time=SimpleNamespace(time=lambda: now[0], strftime=lambda f: ""), _brake_db=lambda: copy.deepcopy(db), jlog=lambda *a, **k: None, BRAKE_FILE=os.devnull), \
             mock.patch.object(ov.json, "dump", lambda d, f, **k: (db.clear(), db.update(copy.deepcopy(d)))):
            b = ov.Brake({"ship_item_id": 1})
            while x < far + 50000:
                fly(tick, top); b.sample(v, top); wait = b.let_go(far - x, v)
                if wait is not None: break
            fly(wait, top); v0, x0 = v, x; fly(.25, top)
            while v > 100: fly(.1, 0)
            b.learn(v0, x - x0); fly(60, 0)
        return far - x

    def test_on_the_spot_with_the_real_file(self): self.assertTrue(-300 < self.leap({"1": copy.deepcopy(OLD)}, 5.2, 115000) < 900)

    def test_a_full_hold_then_an_empty_one(self):      # the average of old stops was 8 km past, then kept stopping short
        db = {"1": copy.deepcopy(OLD)}; ends = [round(self.leap(db, tau, 90000)) for tau in (9.1, 5.2, 9.1, 5.2, 5.2)]
        self.assertTrue(all(-400 < e < 900 for e in ends), ends)

    def test_slow_rounds(self):
        ends = [round(self.leap({"1": copy.deepcopy(OLD)}, 5.2, far, tick=1.0)) for far in (60000, 61000, 62000, 63000)]; self.assertTrue(all(-400 < e < 900 for e in ends), ends)

    def test_a_ship_it_never_flew(self): self.assertTrue(-400 < self.leap({}, 4.1, 80000) < 900)

    def test_a_bump_teaches_nothing(self):
        db = {"1": copy.deepcopy(OLD)}; self.leap(db, 5.2, 90000); ks = list(db["1"]["ks"])
        with mock.patch.multiple(ov, _brake_db=lambda: copy.deepcopy(db), jlog=lambda *a, **k: None, BRAKE_FILE=os.devnull), mock.patch.object(ov.json, "dump", lambda d, f, **k: (db.clear(), db.update(d))):
            b = ov.Brake({"ship_item_id": 1}); b.tau_fit, b.sure = 5.2, True; b.learn(2500, 6000)
        self.assertEqual(db["1"]["ks"], ks)


if __name__ == "__main__": unittest.main()
