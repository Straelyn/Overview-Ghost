"""The autopilot on a made-up road of gates. Run from overview: py -m unittest tests.test_autopilot"""
import math, os, sys, unittest
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "autopilot.py"))))
import autopilot as ap

HULL = 18000


class Road:
    """Systems 1..n in a row. In each, the gate onward is far away; you arrive 6 km from the gate you came through."""
    def __init__(self, n=4, far=8e11, **k):
        self.n, self.far, self.sys, self.t, self.p, self.fuel, self.log, self.casts, self.jumps, self.stop = n, far, 1, 0, [0.0, 0, 0], 2000.0, [], [], 0, False
        self.k = k; self.took = False; self.fly = None; self.loading = k.get("loading", 0); self.wide = k.get("wide", 1e12); self.leaps = 0; self.answers = 0; self.settle = k.get("settle", 0)
    def gates(self):
        g = {} if self.sys == self.n else {"10": (f"N{self.sys + 1}", [self.far, 0, 0])}
        if self.sys > 1: g["11"] = (f"N{self.sys - 1}", list(self.back))
        return g
    back = [HULL + 6000.0, 0, 0]                          # the gate you came through stands right in the way
    # tools
    def say(self, m): self.log.append(m)
    def sleep(self, s):
        self.t += s; self.settle = max(0, self.settle - s)
        if self.k.get("stop_at") and self.t > self.k["stop_at"]: self.stop = True
        if self.fly:
            d = math.dist(self.p, self.fly); u = [(self.fly[i] - self.p[i]) / d for i in range(3)]; self.p = [self.p[i] + u[i] * min(d, 100 * s) for i in range(3)]
    def stopped(self): return self.stop
    def docked(self): return self.k.get("docked", False)
    def sunny(self, a, b): return bool(self.k.get("near") and abs(self.p[1]) < 1e9)
    def sun(self): return self.k.get("sun")
    def suns(self): return [self.sun()] if self.sun() else []
    def unsafe(self, a, b):
        s = self.sun()
        if not s: return self.k.get("unsafe", "")
        u = [b[i] - a[i] for i in range(3)]; k = max(0, min(1, sum((s[i] - a[i]) * u[i] for i in range(3)) / sum(c * c for c in u))); return "past the sun" if 0 < k < 1 and math.dist(s, [a[i] + k * u[i] for i in range(3)]) < 5e9 else ""
    def changed(self): pass
    def surf(self, c): return max(0, math.dist(self.p, c) - HULL - 40)
    def hull(self): return next(({"ball_id": b, "name": n} for b, (n, c) in self.gates().items() if self.surf(c) < 5000), None) or ({"ball_id": "11", "name": "x"} if self.sys > 1 and self.surf(self.back) < 8000 and False else None)
    def leap_point(self, p): self.leaps += 1; self.t += 30; self.p = list(p)
    def cast(self, a):
        assert not self.hull(), "cast beside a hull"
        assert not self.sun() or not self.unsafe(self.p, a["pos"]), "cast past the sun"
        if a["name"].startswith("a spot"): self.hot = min(getattr(self, "hot", 1e18), math.dist(a["pos"], self.sun()))
        d = math.dist(self.p, a["pos"]); self.fuel -= 145; self.casts.append("exact" if a.get("exact") else "site"); miss = 5 if d < self.wide or not a.get("exact") or self.k.get("true") else 500000
        c = self.gates()["10"][1]; u = ap.unit([a["pos"][i] - self.p[i] for i in range(3)])
        for b, (n, q) in self.gates().items():            # nothing may stand on the line
            w = [q[i] - self.p[i] for i in range(3)]; k = sum(w[i] * u[i] for i in range(3)); assert not (0 < k < d - 1 and math.dist(w, [x * k for x in u]) < HULL), "cast through a gate"
        self.p = list(a["pos"]) if a.get("exact") else [c[0] - 78000 - HULL, 0, 0]; self.p[1] += miss
        return ""
    def call(self, c, **a):
        G = self.gates()
        if c == "get_ship_state": return {"position": list(self.p), "solar_system_id": self.sys}
        if c == "get_route": return {"route": [{"solar_system_id": i, "name": f"N{i}"} for i in range(self.sys + 1, self.n + 1)], "waypoints": [{"solar_system_id": self.n, "name": f"N{self.n}"}]} if not self.k.get("noroute") else {"route": [], "waypoints": []}
        if c == "list_landmarks": return {"landmarks": [{"ball_id": b, "name": f"Stargate ({n})", "distance": self.surf(q)} for b, (n, q) in G.items()]}
        if c == "list_cast_targets":
            rows = [{"name": "Crossing", "kind": "site", "target_id": 901249000 + i} for i in range(self.k.get("busy", 0))] + [{"name": f"Stargate ({n})" if self.k.get("long") else n, "kind": "site", "target_id": 60000000 + int(b)} for b, (n, q) in G.items()] * (not self.k.get("nocast")) + [{"name": "N2", "kind": "system", "target_id": 2}]
            o = a.get("offset", 0); return {"targets": rows[o:o + 60], "count": len(rows), "truncated": o + 60 < len(rows)}
        if c == "get_direction":
            q = G[a["ball_id"]][1]; cd = math.dist(q, self.p); return {"distance": self.surf(q), "centre_distance": cd, "direction": [(q[i] - self.p[i]) / cd for i in range(3)]}
        if c == "get_cast_quote":
            d = a.get("distance") or math.dist(self.p, G["10"][1]); return {"castable": not self.settle, "settle_left_s": self.settle, "arrival": .99 if self.k.get("near") and abs(self.p[1]) < 1e9 and abs(a.get("y", 0)) < 1e9 else self.k.get("arrival", 1.0), "fuel_kg": 145, "landing_spread": 5 if d < self.wide else 5e5, "charge_need": 4, "charge_held": 600}
        if c == "stop": self.fly = None; return {}
        if c == "get_vitals": return {"fuel": self.fuel, "fuel_capacity": 2000}
        if c == "fly_to": q = G[a["ball_id"]][1]; u = ap.unit([self.p[i] - q[i] for i in range(3)]); self.fly = [q[i] + u[i] * (HULL + 40 + a["distance"]) for i in range(3)]; return {}
        if c == "get_flight_input": return {"guided": {"flight": None, "last_end": "pilot took over"} if self.k.get("grab") else {"flight": "fly_to"}}
        if c == "jump":
            assert self.surf(G[a["ball_id"]][1]) <= 2500, "too far"
            if self.k.get("ask"): return {"pending": True, "prompt_id": 5, "question": "The far gate has no fuel. Jump?"}
            if self.loading: self.loading -= 1; return {"code": "refused", "message": "SystemCheck_JumpFailed_Loading"}
            self.sys += 1; self.jumps += 1; self.p = [0.0, 0, 0]; self.fly = None; return {}
        if c == "answer_prompt": self.answers += 1
        raise Exception(c)


class Pilot(unittest.TestCase):
    def go(self, **k): r = Road(**k); r.out = ap.Pilot(r).run(); return r

    def land(self, risky=False, keep=0, **k):
        r = Road(**k); r.out = ap.Pilot(r, keep=keep, risky=risky).land("10", 60000010, "N2"); return r

    def test_cast_to_gate_lands_like_the_autopilot(self):      # the user, 2026-12-30: 60 km out is too far
        r = self.land(true=True); self.assertTrue(r.out[1], r.out); self.assertEqual((r.casts, r.jumps, r.leaps), (["exact"], 0, 0)); self.assertLess(r.surf([8e11, 0, 0]), 7000)
        r = self.land(); self.assertTrue(r.out[1], r.out); self.assertLess(r.surf([8e11, 0, 0]), 10000); self.assertEqual(r.jumps, 0)

    def test_cast_to_gate_fuel_and_risk_are_yours_to_judge(self):
        r = Road(true=True); r.fuel = 200; self.assertTrue(ap.Pilot(r, keep=0).land("10", 60000010, "N2")[1]); r = Road(true=True); r.fuel = 200; self.assertFalse(ap.Pilot(r).land("10", 60000010, "N2")[1])
        r = self.land(sun=[4e11, 1e8, 0]); self.assertTrue(r.out[1], r.out); self.assertEqual(len(r.casts), 2)      # around the sun
        self.assertFalse(self.land(docked=True).out[1]); self.assertFalse(self.land(stop_at=1, settle=20).out[1])
        for risky in (False, True):                       # a chance to break: only after you saw it and pressed again
            r = Road(); call = r.call; r.call = lambda c, **a: dict(call(c, **a), arrival=.9) if c == "get_cast_quote" else call(c, **a)
            self.assertEqual(ap.Pilot(r, keep=0, risky=risky).land("10", 60000010, "N2")[1], risky); self.assertEqual(r.casts[:1], ["exact"] * risky)

    def test_flies_the_whole_route(self):
        r = self.go(); self.assertEqual(r.out, ("arrived in N4 after 3 jumps", True), r.log); self.assertEqual(r.casts, ["exact"] * 3); self.assertEqual(r.fuel, 2000 - 435)

    def test_far_gates_direct_until_one_misses(self):
        r = self.go(far=1.5e12); self.assertTrue(r.out[1], r.out); self.assertEqual(r.casts, ["exact", "exact", "site", "site"]); self.assertEqual(r.leaps, r.leaps)
        r = self.go(far=1.5e12, true=True); self.assertTrue(r.out[1], r.out); self.assertEqual(r.casts, ["exact"] * 3); self.assertTrue(any("landed 2.0 km" in x or "landed 1.9 km" in x for x in r.log), r.log)

    def test_the_way_round_keeps_clear_of_every_sun(self):
        def gap(a, b, s):
            u = [b[i] - a[i] for i in range(3)]; k = max(0, min(1, sum((s[i] - a[i]) * u[i] for i in range(3)) / sum(c * c for c in u)))
            return math.dist(s, [a[i] + k * u[i] for i in range(3)])
        me, to = [0, 0, 0], [8e10, 0, 0]
        for suns in ([[4e10, 9e8, 0], [4e10, -3e10, 0]], [[4e10, 9e8, 0], [2e10, -2e10, 0]], [[2e10, 0, 1e9], [5e10, 1e9, 0], [4e10, 4e10, 0]]):
            ways = [v for v in ap.arounds(me, to, suns) if all(gap(me, v, s) > 5e9 and gap(v, to, s) > 5e9 for s in suns)]
            self.assertTrue(ways, suns)
        self.assertEqual(next(ap.arounds(me, to, suns[1:2])), ap.around(me, to, suns[1]))

    def test_goes_around_the_sun(self):      # 2026-12-30, T.WBQ.281: the line ran 3 light-seconds past it
        for sun in ([4e10, 9e8, 0], [4e10, 0, 0], [3e10, 0, -2e9], [6e10, -1e9, 1e9]):
            r = self.go(far=8e10, sun=sun); self.assertTrue(r.out[1], (sun, r.out)); self.assertEqual(r.casts, ["exact"] * 6); self.assertGreaterEqual(r.hot, 4e10 * .99)
        r = self.go(far=8e10, sun=[4e10, 9e9, 0]); self.assertEqual(r.casts, ["exact"] * 3)      # well clear: straight there

    def test_fuel_for_both_casts_around_the_sun(self):      # each burns 145 kg; the autopilot also keeps 10% of 2,000 kg, as for any cast
        for keep, fuel, casts in ((0, 300, 0), (0, 310, 2), (ap.KEEP_FUEL, 300 + ap.KEEP_FUEL * 2000, 0), (ap.KEEP_FUEL, 310 + ap.KEEP_FUEL * 2000, 2)):
            r = Road(far=8e10, sun=[4e10, 0, 0]); r.fuel = fuel; out = ap.Pilot(r, keep=keep).land("10", 60000010, "N2"); self.assertEqual((len(r.casts), out[1]), (casts, bool(casts)), (keep, fuel, out))
            if not casts: self.assertIn("not enough fuel to go around the sun", out[0])

    def test_no_cast_with_any_chance_to_break(self):      # the user's rule, 2026-12-30
        r = self.go(arrival=.999); self.assertFalse(r.out[1]); self.assertEqual(r.casts, []); self.assertIn("0.1%", r.out[0])
        r = self.go(far=8e10, sun=[4e10, 6e9, 0], near=True); self.assertTrue(r.out[1], r.out); self.assertEqual(r.casts, ["exact"] * 6)      # quoted 99% past the sun: goes around

    def test_gate_on_a_later_page_of_the_list(self):      # 2026-12-30, T.RYQ.P41: 63 targets, the gate was past the 60th
        for busy in (59, 60, 62, 130): self.assertTrue(self.go(busy=busy).out[1], busy)
        r = self.go(nocast=True); self.assertFalse(r.out[1]); self.assertIn("doesn't offer a cast", r.out[0])

    def test_tries_the_jump_again_after_ten_seconds(self):
        a, b = self.go(n=2), self.go(n=2, loading=1); self.assertTrue(b.out[1]); self.assertLessEqual(b.t - a.t, 11)
        self.assertTrue(self.go(n=2, loading=30).out[1])

    def test_both_ways_the_game_names_a_gate(self):      # 2026-12-30, D.V5Q.M21: "Stargate (X)" where other systems say "X"
        self.assertTrue(self.go(long=True).out[1])

    def test_gets_clear_whatever_side_the_gate_is_on(self):
        for back in ([24000., 0, 0], [-24000., 0, 0], [0, 23500., 0], [17000., 17000., 0], [0, 0, -20000.], [20000., -9000., 3000.]):
            r = Road(); r.back = back; self.assertTrue(ap.Pilot(r).run()[1], (back, r.log[-3:]))

    def test_never_answers_a_gate(self):
        r = self.go(ask=True); self.assertFalse(r.out[1]); self.assertIn("no fuel", r.out[0]); self.assertEqual((r.jumps, r.answers), (0, 0))

    def test_waits_for_a_loading_system_and_for_emitters(self):
        self.assertTrue(self.go(loading=3).out[1]); self.assertTrue(self.go(settle=40).out[1])
        r = self.go(loading=99); self.assertFalse(r.out[1]); self.assertLess(r.t, 1000)

    def test_stops_before_it_runs_dry(self):
        r = Road(n=30); out = ap.Pilot(r).run(); self.assertIn("refuel", out[0]); self.assertGreaterEqual(r.fuel, 300)

    def test_says_why_it_stops(self):
        for k, w in (({"arrival": .5}, "50.0%"), ({"unsafe": "past the sun"}, "sun"), ({"docked": True}, "undock"), ({"noroute": True}, "no route"), ({"stop_at": 1}, "told to stop")):
            r = self.go(**k); self.assertIn(w, r.out[0]); self.assertFalse(r.out[1])
        r = Road(grab=True); r.p = [r.far - HULL - 5000, 0, 0]; out = ap.Pilot(r).run(); self.assertIn("controls", out[0])

    def test_route_view(self):
        v = ap.view({"route": [{"solar_system_id": 1, "name": "A"}, {"solar_system_id": 2, "name": "B"}], "waypoints": []}, 1); self.assertEqual((v["next"]["name"], v["jumps"], v["end"]), ("B", 1, "B"))
        self.assertIsNone(ap.view({"route": [], "waypoints": []}, 1)); self.assertIsNone(ap.view({"route": [], "waypoints": [{"solar_system_id": 9, "name": "Z"}]}, 1)["next"])


if __name__ == "__main__": unittest.main()
