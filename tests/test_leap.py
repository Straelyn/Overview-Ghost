"""Leaps start with a free line and end when something knocks the ship aside. Run from overview: py -m unittest tests.test_leap"""
import math, os, sys, tempfile, unittest
from unittest import mock
for d in ('..', os.path.join('..', 'overview')): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import server as s


class World:
    """A ship, and rocks as balls. Leap pushes along the nose; a rock in the way throws the ship 90 degrees off, as the Mire did."""
    R = 40
    def __init__(self, rocks, knock=0):
        self.t, self.p, self.v, self.f, self.rocks, self.leap, self.fly, self.bumps, self.knock, self.said, self.top = 0.0, [0.0, 0, 0], [0.0, 0, 0], [0, 1.0, 0], rocks, False, None, 0, knock, [], 0
        self.goal = [49000.0, 0, 0]
    def time(self): return self.t
    def strftime(self, f): return ""
    def sleep(self, x):
        for _ in range(max(1, round(x / .1))):
            self.t += .1; sp = math.hypot(*self.v)
            if self.fly:
                d = math.dist(self.fly, self.p); self.f = [(self.fly[i] - self.p[i]) / (d or 1) for i in range(3)]
                if self.go:
                    self.p = [self.p[i] + self.f[i] * min(d, 4.5) for i in range(3)]
                    if d < 31: self.fly = None
                continue
            want = 2500 if self.leap else 0; sp += (want - sp) * .1 / 8
            u = [c / (math.hypot(*self.v) or 1) for c in self.v] if self.off else self.f
            self.v = [c * sp for c in u]; self.top = max(self.top, sp)
            self.p = [self.p[i] + self.v[i] * .1 for i in range(3)]
            if any(math.dist(self.p, c) < r + self.R for c, r in self.rocks.values()) or self.knock and self.t > self.knock:
                self.knock = 0; self.bumps += 1; self.off = True; self.v = [0, 300.0, 0]
    off, go = False, False
    def way(self, u, reach, w):
        best = (None, None)
        for b, (c, r) in self.rocks.items():
            q = [c[i] - self.p[i] for i in range(3)]; k = sum(q[i] * u[i] for i in range(3)); side = math.sqrt(max(0, sum(x * x for x in q) - k * k))
            if 0 < k < reach and side < r + w and (best[0] is None or k - r < best[0]): best = (max(0, k - r), b)
        return best
    def call(self, c, **a):
        if c == "get_ship_state": return {"position": list(self.p), "velocity": list(self.v), "speed": math.hypot(*self.v), "radius": self.R, "max_speed": 2500 if self.leap else 45}
        if c == "get_flight_input": return {"forward": self.f, "guided": {"flight": "fly_to" if self.fly else None, "last_end": "arrived"}}
        if c == "list_modules": return {"modules": [{"module_id": 7, "type_name": "Leap", "online": True}]}
        if c == "fly_to":
            self.off = False; self.v = [0.0, 0, 0]
            self.fly, self.go = (list(self.goal), False) if a["ball_id"] else ([a["x"], a["y"], a["z"]], a.get("go_around", False)); return {}
        if c == "stop": self.fly = None; return {}
        if c == "activate_module": self.leap = True; self.fly = None; return {}
        if c == "deactivate_module": self.leap = False; return {}
        if c == "look_around":
            f = self.f; e = [0, 0, 1.0] if abs(f[2]) < .9 else [1.0, 0, 0]; r = s._norm(s._cross(f, e)); up = s._cross(r, f); rows = []
            for n, u in (("ahead", f), ("behind", [-x for x in f]), ("right", r), ("left", [-x for x in r]), ("up", up), ("down", [-x for x in up])):
                d, b = self.way(u, a["reach"], a["width"]); rows.append({"name": n, "direction": u, "distance": d, "ball_id": b, "type_name": b and "Mire"})
            return {"looks": rows}
        if c == "get_direction":
            q, r = self.rocks.get(a["ball_id"], (self.goal, 0)); cd = math.dist(q, self.p); u = [(q[i] - self.p[i]) / cd for i in range(3)]
            return {"centre_distance": cd, "distance": max(0, cd - r - self.R), "direction": u, "angle_off_nose": math.degrees(math.acos(max(-1, min(1, sum(u[i] * self.f[i] for i in range(3))))))}
        raise Exception(c)


class Leap(unittest.TestCase):
    def go(self, w, how):
        s.job.update(running=True, stop=False)
        with mock.patch.multiple(s, gp=w, time=w, LOG=tempfile.mktemp(), jlog=lambda m, *a, **k: w.said.append(m), _brake_db=lambda: {}, settle=lambda *a: w.sleep(40)):
            (lambda: s.leap_point(list(w.goal)) if how == "point" else s.leap_to("goal", 500))()
        return w

    def test_parked_behind_a_rock(self):
        for how in ("point", "ball"):
            for rocks in ({"a": ([600.0, 30, 0], 250)}, {"a": ([600.0, 0, 0], 250)}, {"a": ([600.0, 30, 0], 250), "b": ([900.0, -420, 60], 250)}, {"a": ([20000.0, 60, 0], 400)}):
                w = self.go(World(dict(rocks)), how)
                self.assertEqual(w.bumps, 0, (how, rocks, w.said[:6])); self.assertGreater(w.p[0], 25000); self.assertTrue(any("in the way" in x for x in w.said))

    def test_free_line_just_goes(self):
        for how in ("point", "ball"):
            w = self.go(World({"a": ([600.0, 900, 0], 250)}), how); self.assertGreater(w.p[0], 25000); self.assertFalse(any("in the way" in x for x in w.said))

    def test_knocked_aside_lets_go_at_once(self):
        w = self.go(World({}, knock=8), "ball"); self.assertTrue(any("off course" in x for x in w.said)); self.assertLess(w.p[1], 6000); self.assertFalse(w.leap)
        w = self.go(World({}, knock=8), "point"); self.assertEqual(sum("off course" in x for x in w.said), 1); self.assertGreater(w.p[0], 25000)      # and a second try

    def test_never_leaps_with_the_nose_elsewhere(self):      # 2026-12-30: a heavy ship needed longer than the wait, and it leapt off to the side
        for how in ("point", "ball"):
            for slow in (80, 1e9):
                w = World({}); real = w.call
                def call(c, w=w, real=real, slow=slow, **a):
                    if c == "get_flight_input" and w.t < slow: return {"forward": [0, 1.0, 0], "guided": {}}
                    if c == "get_direction" and w.t < slow: return dict(real(c, **a), angle_off_nose=90)
                    if c == "activate_module": assert w.t >= slow, "leapt while still turning"
                    return real(c, **a)
                w.call = call; self.go(w, how); self.assertEqual(w.p[0] > 25000, slow == 80, (how, slow, w.said[-3:]))

    def test_short_bursts_close_in_without_overshooting(self):      # what the autopilot does near a gate
        for far in (6500., 13400., 60000.):
            w = World({}); left = far
            for n in range(8):
                if left <= 6000: break
                w.goal = [w.p[0] + left - 2000, 0, 0]; self.go(w, "point"); left = far - w.p[0]
            self.assertLess(n, 8); self.assertLess(left, 6001, (far, left)); self.assertGreater(left, 300, (far, left))

    def test_orders_the_turn_again_when_the_game_drops_it(self):      # 2026-12-30: ordered while a cast was landing, then it sat there for two minutes
        for how in ("point", "ball"):
            w = World({}); real = w.call; n = [0]
            def call(c, **a):
                if c == "fly_to" and w.t < 3: n[0] += 1; w.f = [0, 1.0, 0]; return {}
                if c == "get_flight_input" and not w.fly: return {"forward": w.f, "guided": {"flight": None, "last_end": "the game took the ship"}}
                return real(c, **a)
            w.call = call; self.go(w, how); self.assertGreater(w.p[0], 25000, w.said[-3:]); self.assertGreaterEqual(n[0], 1); self.assertLess(w.t, 130)

    def test_learns_to_stop_on_the_spot(self):      # 2026-12-30: it let go 21 km out, coasted 12 and then crawled
        db = {}; ends = []
        for n, far in enumerate((60000., 30000., 11000., 60000., 25000., 12000., 8000., 59000.)):
            w = World({}); w.goal = [far, 0, 0]; w.lag = 0
            real = w.call
            def call(c, w=w, real=real, **a):
                w.sleep(.1)                               # the game takes a moment to answer
                return real(c, **a)
            w.call = call; s.job.update(running=True, stop=False)
            with mock.patch.multiple(s, gp=w, time=w, jlog=lambda m, *a, **k: w.said.append(m), _brake_db=lambda: __import__("copy").deepcopy(db), BRAKE_FILE=os.path.join(tempfile.gettempdir(), "brake-test.json")), \
                 mock.patch.object(s.json, "dump", lambda d, f, **k: (db.clear(), db.update(d))):
                s.leap_point(list(w.goal))
            w.sleep(40); ends.append(round(far - w.p[0]))
        self.assertTrue(all(-300 < e < 1200 for e in ends), ends)      # from the first Leap on: it goes by the braking it measures on the way

    def test_boxed_in_stays_put(self):
        w = World({"a": ([600.0, 0, 0], 250)}); w.rocks.update({f"w{i}": (c, 5000) for i, c in enumerate(([0, 5200.0, 0], [0, -5200.0, 0], [0, 0, 5200.0], [0, 0, -5200.0]))})
        self.go(w, "point"); self.assertLess(w.top, 1); self.assertTrue(any("not leaping" in x for x in w.said))


if __name__ == "__main__": unittest.main()
