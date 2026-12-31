"""Fire: a beam stays on a small target that crosses. A made-up clock, no game is called."""
import importlib.util, math, os, random, sys, unittest
from types import SimpleNamespace
from unittest import mock
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import server as ov

HULL = 36                 # a Dowser: 77 m between the middles at 0 m gap, less our own 41


def share(ov, path, hull=HULL, secs=40, jitter=0.0, stop_at=None):
    """Share of the time a beam lies on the hull once it is firing, the reads and orders per second, and the last aim."""
    clock, rnd = [1000.0], random.Random(4); aim, on, n, st = {}, {}, [0], {}
    def step(s):
        end = clock[0] + s
        while clock[0] < end:
            clock[0] += 0.02
            for m in list(aim):
                p = path(clock[0] - 1000); r = math.hypot(*p); k = sum(aim[m][i] * p[i] for i in range(3))
                on.setdefault(m, []).append(math.sqrt(max(0, r * r - k * k)) <= hull)
        if clock[0] > 1000 + secs: ov.fire["stop"] = True
    def call(c, **a):
        n[0] += 1; step(0.1); p = path(clock[0] - 1000 + rnd.uniform(-jitter, jitter)); r = math.hypot(*p); now = clock[0]
        if c in ("fire_weapon", "aim_weapon"): aim[a["module_id"]] = st["last"] = (a["x"], a["y"], a["z"])
        if c == "stop_weapon": aim.pop(a["module_id"], None)
        step(0.1)
        if c == "list_abilities": return {"modules": [{"module_id": i, "name": "Cutting Laser", "fire_mode": "beam", "online": True, "abilities": [{"commands": ["fire_weapon"], "usable": True}]} for i in (1, 2)]}
        return {"direction": [x / r for x in p], "distance": r - hull - 41, "centre_distance": r} if c == "get_direction" else {}
    guard = SimpleNamespace(refresh=lambda: call("get_ship_state") and None, target=lambda b: None, line=lambda *a, **k: "")
    with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov.gd, "Guard", lambda *a: guard), mock.patch.object(ov.gd, "Crew", lambda: None), \
         mock.patch.object(ov, "time", SimpleNamespace(time=lambda: clock[0], sleep=step)):
        ov.fire.update(on=True, stop=False, ball="5"); ov.fire_loop()
    all_ = [x for v in on.values() for x in v]
    return sum(all_) / len(all_), n[0] / secs, st["last"]


cross = lambda v: (lambda t: [4700, v * t - 20 * v, 300])
circle = lambda v, r: (lambda t: [4700 + r * math.sin(v * t / r), r * math.cos(v * t / r), 300])


class Lead(unittest.TestCase):
    def test_it_stays_on_a_dowser(self):
        for path, least in ((cross(48), .9), (cross(90), .85), (cross(150), .55), (circle(60, 800), .85)):
            self.assertGreater(share(ov, path)[0], least)

    def test_uneven_readings(self): self.assertGreater(share(ov, cross(60), jitter=.15)[0], .8)

    def test_a_still_target_is_aimed_at_dead_centre_at_the_old_pace(self):
        on, calls, last = share(ov, lambda t: [4700, 0, 0]); self.assertEqual((on, tuple(last)), (1.0, (1.0, 0.0, 0.0))); self.assertLess(calls, 4)


if __name__ == "__main__":
    if len(sys.argv) > 1:                     # compare with another server.py
        s = importlib.util.spec_from_file_location("old", sys.argv[1]); old = importlib.util.module_from_spec(s); s.loader.exec_module(old)
        for name, p, j in (("48 m/s", cross(48), 0), ("90 m/s", cross(90), 0), ("150 m/s", cross(150), 0), ("circling", circle(60, 800), 0), ("uneven", cross(60), .15), ("still", lambda t: [4700, 0, 0], 0)):
            print(name, "before %.0f%% %.1f/s" % (share(old, p, jitter=j)[0] * 100, share(old, p, jitter=j)[1]), "| now %.0f%% %.1f/s" % (share(ov, p, jitter=j)[0] * 100, share(ov, p, jitter=j)[1]))
    else: unittest.main()
