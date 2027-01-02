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
    def fly(self, suns, arrival=1, site=False, sunread=None, stop_after=None, held=100, fuel=1e9, lost=0):
        """Returns the legs cast as [(from, to)], with a game that moves the ship where the cast points."""
        at, legs, said, plot = [[0.0, 0.0, 0.0]], [], [], [None]
        p = {"name": "Bookmark", "sys": 30001, "pos": [FAR, 0.0, 0.0]}
        if site: p["target"] = 901
        job = {"running": False, "stop": False, "status": ""}; cap = [held]; tank = [fuel]; self.tank = tank; bad = [lost]
        def end(a): return p["pos"] if a.get("target_id") else [at[0][i] + (a["xyz"[i]] - at[0][i]) * a["distance"] / math.dist(at[0], [a[c] for c in "xyz"]) for i in range(3)]
        def call(c, **a):
            if c == "get_ship_state": return {"position": list(at[0]), "solar_system_id": 30001}
            if c == "list_landmarks": return ({"landmarks": [{"position": s} for s in suns]} if sunread is None else sunread) if a["kind"] == "sun" else {"landmarks": []}
            if c == "get_cast_quote":
                if bad[0] and a.get("distance"): bad[0] -= 1; return {"code": "timeout", "message": "no reply"}
                if cap[0] < 100: cap[0] += 50; return {"castable": False, "charge_need": 100, "charge_held": cap[0] - 50}
                need = (a.get("distance") or math.dist(at[0], p["pos"])) / 1e9; return {"castable": need <= tank[0], "why_not": "no fuel", "fuel_short": need > tank[0], "fuel_kg": need, "fuel_held_kg": tank[0], "charge_s": 10, "arrival": arrival if any(gap(at[0], end(a), s) < 5e9 for s in suns) else 1}
            if c == "cast_plot": plot[0] = end(a)
            if c == "cast_commit":
                legs.append((list(at[0]), plot[0])); tank[0] -= math.dist(*legs[-1]) / 1e9; self.assertGreaterEqual(tank[0], 0); at[0] = plot[0]; cap[0] = held
                if stop_after == len(legs): job["stop"] = True
            if c == "get_cast_status": return {"plotted": True, "plot": {"aligned": True}}
            if c == "get_flight_input": return {"guided": {"flight": None, "last_end": "arrived"}}
            return {}
        clock = [0.0]; tm = mock.Mock(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "job", job), mock.patch.object(ov, "jlog", lambda t, *a, **k: said.append(t)), mock.patch.object(ov, "time", tm), \
             mock.patch.object(ov, "nap", lambda j, s: tm.sleep(s)), mock.patch.object(ov, "near_hull", lambda: None), mock.patch.object(ov, "leap_point", lambda *a: None), mock.patch.object(ov, "sun_cache", {}):
            (ov.cast_site if site else ov.goto_place)(p)
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "time", tm), mock.patch.object(ov, "nap", lambda j, s: tm.sleep(s)), mock.patch.object(ov, "sun_cache", {}), \
             mock.patch.object(ov, "MineTools", lambda: SimpleNamespace(suns=lambda: suns, heat_k=lambda: None)):
            at[0] = [0.0, 0.0, 0.0]; tank[0] = fuel; cap[0] = 100; bad[0] = lost; job["stop"] = False; self.q = ov.sun_quote(p, at[0])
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

    def test_no_start_without_fuel_for_both_casts(self):
        """Each of the two casts here burns 424 kg and the straight one 600. Before 2.7.7 it left with enough for the first only."""
        sun = [[3e11, 0.0, 0.0]]
        for site in (False, True):
            for fuel in (300, 500, 700, 848, 880):
                self.assertEqual(self.fly(sun, fuel=fuel, site=site), [], fuel); self.assertFalse(self.q["ok"]); self.assertIn("fuel", self.q["why"])
                if fuel >= 700: self.assertIn("not enough fuel to go around the sun: the two casts burn about 849 kg", " ".join(self.said)); self.assertIn(f"you have {fuel} kg", self.q["why"])
            self.assertEqual(len(self.fly(sun, fuel=900, site=site)), 2, self.said); self.assertTrue(self.q["ok"]); self.assertAlmostEqual(self.q["fuel_kg"], 848.5, 0); self.assertEqual(self.q["charge_s"], 20)
        self.assertEqual(len(self.fly([], sunread={"landmarks": []}, fuel=610)), 1)      # no sun: one cast, one cast's fuel

    def test_fuel_that_cannot_be_read(self):
        sun = [[3e11, 0.0, 0.0]]
        self.assertEqual(len(self.fly(sun, site=True, lost=2)), 2, self.said)
        self.assertEqual(self.fly(sun, site=True, lost=99), []); self.assertIn("can't tell how much fuel", " ".join(self.said)); self.assertFalse(self.q["ok"])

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
