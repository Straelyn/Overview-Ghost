"""Go to never casts past a sun that is in the way (2027-01-01: a tribemate ended up at the sun on the way to a saved place; saved places
had no check). Follows the real path from Go to down to the orders the game gets. No game is called."""
import math, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "server.py"))))
import server as ov

FAR = 6e11


def gap(a, b, s):
    k = sum((s[i] - a[i]) * (b[i] - a[i]) for i in range(3)) / math.dist(a, b) ** 2
    return math.dist(s, [a[i] + max(0, min(1, k)) * (b[i] - a[i]) for i in range(3)])


class SunWay(unittest.TestCase):
    def fly(self, suns, arrival=1, site=False, sunread=None, stop_after=None, held=100):
        """Returns the legs cast as [(from, to)], with a game that moves the ship where the cast points."""
        at, legs, said, plot = [[0.0, 0.0, 0.0]], [], [], [None]
        p = {"name": "Bookmark", "sys": 30001, "pos": [FAR, 0.0, 0.0]}
        if site: p["target"] = 901
        job = {"running": False, "stop": False, "status": ""}; cap = [held]
        def end(a): return p["pos"] if a.get("target_id") else [at[0][i] + (a["xyz"[i]] - at[0][i]) * a["distance"] / math.dist(at[0], [a[c] for c in "xyz"]) for i in range(3)]
        def call(c, **a):
            if c == "get_ship_state": return {"position": list(at[0]), "solar_system_id": 30001}
            if c == "list_landmarks": return ({"landmarks": [{"position": s} for s in suns]} if sunread is None else sunread) if a["kind"] == "sun" else {"landmarks": []}
            if c == "get_cast_quote":
                if cap[0] < 100: cap[0] += 50; return {"castable": False, "charge_need": 100, "charge_held": cap[0] - 50}
                return {"castable": True, "fuel_kg": 1, "arrival": arrival if any(gap(at[0], end(a), s) < 5e9 for s in suns) else 1}
            if c == "cast_plot": plot[0] = end(a)
            if c == "cast_commit":
                legs.append((list(at[0]), plot[0])); at[0] = plot[0]; cap[0] = held
                if stop_after == len(legs): job["stop"] = True
            if c == "get_cast_status": return {"plotted": True, "plot": {"aligned": True}}
            if c == "get_flight_input": return {"guided": {"flight": None, "last_end": "arrived"}}
            return {}
        clock = [0.0]; tm = mock.Mock(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "job", job), mock.patch.object(ov, "jlog", lambda t, *a, **k: said.append(t)), mock.patch.object(ov, "time", tm), \
             mock.patch.object(ov, "nap", lambda j, s: tm.sleep(s)), mock.patch.object(ov, "near_hull", lambda: None), mock.patch.object(ov, "leap_point", lambda *a: None), mock.patch.object(ov, "sun_cache", {}):
            (ov.cast_site if site else ov.goto_place)(p)
        self.said, self.job = said, job
        return legs

    def clear_of(self, legs, suns):
        for a, b in legs:
            for s in suns: self.assertGreater(gap(a, b, s), 5e9, (a, b))

    def test_straight_when_nothing_is_in_the_way(self):
        for site in (False, True): self.assertEqual(len(self.fly([[3e11, 2e11, 0.0]], site=site)), 1)

    def test_around_a_sun_on_the_line(self):
        for site in (False, True):
            for suns in ([[3e11, 0.0, 0.0]], [[3e11, 2e8, 0.0]], [[3e11, 2e11, 0.0], [2e11, 1e8, 1e8]], [[1.6e10, 2.6e9, -2.1e10], [3e11, 0.0, 1e8], [1.5e10, 2.5e9, -2.3e10]]):
                legs = self.fly(suns, site=site); self.assertEqual(len(legs), 2, self.said); self.clear_of(legs, suns); self.assertLess(math.dist(legs[-1][1], [FAR, 0, 0]), 1e5)

    def test_close_but_sure_to_arrive_goes_straight(self):      # the user's rule, 2026-12-30
        self.assertEqual(len(self.fly([[3e11, 2e9, 0.0]])), 1); self.assertEqual(len(self.fly([[3e11, 2e9, 0.0]], arrival=.98)), 2)

    def test_waits_for_the_capacitors_between_the_casts(self): self.assertEqual(len(self.fly([[3e11, 0.0, 0.0]], held=0)), 2, self.said)

    def test_never_casts_blind(self):
        self.assertEqual(self.fly([], sunread={"code": "timeout"}), []); self.assertIn("won't cast blind", " ".join(self.said))

    def test_a_failed_read_is_not_no_sun(self):
        """Only the game's own empty list means there is none, as between the systems."""
        self.assertEqual(self.fly([], sunread={}), []); self.assertEqual(len(self.fly([], sunread={"landmarks": []})), 1)
        n = [0]; real = {"landmarks": [{"position": [3e11, 0.0, 0.0]}]}
        def call(c, **a): n[0] += 1; return real if n[0] > 3 else {"code": "noparse"}
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "sun_cache", {}), mock.patch.object(ov, "time", mock.Mock()): self.assertEqual(ov.suns_sure(5), [[3e11, 0.0, 0.0]])
        bad = SimpleNamespace(suns=lambda: [], heat_k=lambda: 1)
        with mock.patch.object(ov, "gp", SimpleNamespace(call=lambda c, **a: {"code": "noparse"})), mock.patch.object(ov, "sun_cache", {}), mock.patch.object(ov, "time", mock.Mock()), mock.patch.object(ov, "MineTools", lambda: bad):
            self.assertIn("can't see where the suns are", ov.sun_quote({"name": "x", "pos": [FAR, 0, 0]}, [0, 0, 0])["risks"][0])

    def test_stop_halfway(self):
        self.assertEqual(len(self.fly([[3e11, 0.0, 0.0]], stop_after=1)), 1); self.assertEqual(self.said[-1], "stopped"); self.assertFalse(self.job["running"])


if __name__ == "__main__": unittest.main()
