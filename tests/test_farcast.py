"""The autopilot where no gates lead on: the whole trip in a made-up galaxy, through the server's own code. No game is called."""
import math, os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import server as ov
LY = ov.stars.LY
STARS = {1: (0, 0, 0), 2: (-10, 50, 0), 3: (120, 0, 0), 4: (200, 0, 0), 5: (400, 0, 0), 6: (30, 0, 0), 7: (0, 300, 0), 8: (60, 300, 90)}
GATES = {(1, 2), (2, 3), (4, 5)}


class Galaxy:
    """Cast range is charge/5 LY with laid Torches; every star sits at the middle of its system."""
    def __init__(s, goal, here=1, **k):
        s.k, s.sys, s.at, s.p, s.ways, s.torches, s.cap, s.held, s.fuel, s.t = k, here, STARS[here], [1e11, 2e10, 0], list(goal), k.get("torches", 30), 205.0, 0.0, 2000.0, 1000.0
        s.casts, s.jumps, s.hops, s.log, s.shorts, s.calls = [], [], 0, [], k.get("shorts", 0), []
    def name(s, i): return f"N{i}"
    def near(s, i): return [b if a == i else a for a, b in GATES if i in (a, b)] if i in STARS else []
    def reachable(s):
        out, todo = {}, [(s.sys, [])]
        for n, via in todo:
            for o in s.near(n):
                if o != s.sys and o not in out: out[o] = via; todo.append((o, via + [s.name(o)]))
        return out
    def sleep(s, d):
        s.t += d; s.held = min(s.cap, s.held + 10 * d)
        if s.k.get("stop_at") and s.t > s.k["stop_at"]: ov.job["stop"] = True
    def where(s, i): return math.dist(s.at, STARS[i])
    def call(s, c, **a):
        s.calls.append(c); s.sleep(.05)
        if c == "get_ship_state": return {"position": list(s.p), "solar_system_id": s.sys}
        if c == "get_route":
            r = s.reachable(); g = s.ways[-1] if s.ways else None
            rows = [s.name(x) for x in ([int(n[1:]) for n in r[g]] + [g])] if g in r else []
            return {"route": [{"solar_system_id": int(n[1:]), "name": n} for n in rows], "waypoints": [{"solar_system_id": w, "name": s.name(w)} for w in s.ways]}
        if c == "list_known_systems":
            if a.get("reachable_only"):
                if s.sys not in STARS: return {"code": "game_error"}
                r = s.reachable(); return {"here": {"id": s.sys, "name": s.name(s.sys)}, "total_matching": len(r), "systems": [{"id": i, "name": s.name(i), "stargate_jumps": len(v) + 1, "via": v} for i, v in r.items()]}
            return {"systems": [{"id": i, "name": s.name(i), "distance_ly": round(s.where(i), 1)} for i in STARS]}
        if c == "get_vitals": return {"fuel": s.fuel, "fuel_capacity": 2000, "capacitor_capacity": s.cap}
        if c == "list_cargo": return {"items": [{"type_name": "Cast Torch", "quantity": s.torches}]}
        if c == "list_cast_targets": return {"targets": [{"kind": "system", "target_id": s.ways[-1], "name": s.name(s.ways[-1])}] if s.ways and s.ways[-1] != s.sys else []}
        if c == "add_waypoint":
            i = int(a["system"])
            if i in s.ways: return {"code": "refused", "message": "WaypointAlreadySet"}
            s.ways.append(i); return {}
        if c == "remove_waypoint":
            i = int(a["system"])
            if i not in s.ways: return {"code": "refused"}
            s.ways.remove(i); return {}
        if c == "get_cast_quote":
            laid = a.get("lanterns"); d = s.where(a["target_id"]) if a["target_id"] else a["distance"] / LY
            if not laid and not s.k.get("fitted"): return {"code": "no_casting_vector", "message": "no Torches fitted"}
            if laid and s.k.get("nokit"): return {"code": "no_deploy_kit", "message": "no Torch Ejector"}
            need = d * 5; q = {"distance": d * LY, "charge_need": need, "charge_held": s.held, "castable": s.held >= need, "why_not": "Capacitors", "arrival": None if s.sys not in STARS else s.k.get("arrival", 1.0), "fuel_kg": 0 if laid else d * s.k.get("burn", 5), "fuel_held_kg": s.fuel}
            return q
        if c in ("deploy_cast", "cast_plot"):
            if c == "deploy_cast":
                if s.where(a["target_id"]) > s.k.get("rated", 999) if a["target_id"] else a["distance"] / LY > s.k.get("rated", 999): return {"code": "refused", "message": "RefuseReachLanternRating"}
                s.torches -= 3
            s.aim = a
            if a["target_id"]: assert s.ways[-1] == a["target_id"], "the game only casts into the last waypoint"
            return s.go() if c == "deploy_cast" else {}
        if c == "cast_commit": s.fuel -= s.dist() * s.k.get("burn", 5); return s.go()
        if c == "get_cast_status": return {"plotted": True, "plot": {"aligned": True}, "charging": False, "phase": {"name": "transit", "left_s": 1}}
        if c == "list_landmarks": return {"landmarks": []}
        if c in ("stop", "cast_abort"): return {"code": "nothing"} if c == "cast_abort" else {}
        raise Exception(c)
    def dist(s): return s.where(s.aim["target_id"]) if s.aim["target_id"] else s.aim["distance"] / LY
    def go(s):
        t, d = s.aim["target_id"], s.dist(); assert s.held >= d * 5 - .01, "cast without charge"
        s.held -= d * 5; s.casts.append((t or "hop", round(d)))
        if t and not s.shorts: s.sys, s.at = t, STARS[t]
        elif t: s.shorts -= 1; s.hops += 1; s.sys, s.at = 900 + s.hops, tuple(x + .00005 for x in STARS[t])
        else:
            m = s.p; u = ov.ap.unit([a - b for a, b in zip((s.aim["x"], s.aim["y"], s.aim["z"]), m)]); s.hops += 1; s.sys, s.at = 900 + s.hops, tuple(s.at[i] + u[i] * d for i in range(3))
        s.p = [1e11, 2e10, 0]
        return {"code": "timeout"} if s.k.get("slow") else {}
    def jump(s, name): n = int(name[1:]); assert n in s.near(s.sys), "no such gate"; s.sys, s.at = n, STARS[n]; s.jumps.append(n); return n


class FarCast(unittest.TestCase):
    def fly(t, *goal, casts=9, here=1, links=None, **k):
        g = Galaxy(goal, here, **k); t.L = links or ov.routes.Links(os.path.join(tempfile.mkdtemp(), "g.json"))
        P = ov.ap.Pilot
        with mock.patch.object(ov, "gp", SimpleNamespace(call=g.call)), mock.patch.object(ov, "gate_links", t.L), mock.patch.object(ov.stars, "star", lambda i: STARS.get(i)), mock.patch.object(ov, "docked", lambda: False), \
             mock.patch.object(ov, "suns_pos", lambda i: k.get("suns", []) if i in STARS else []), mock.patch.object(ov, "near_hull", lambda: None), mock.patch.object(ov, "jlog", lambda x, **_: g.log.append(x)), mock.patch.object(ov, "nap", lambda j, n: g.sleep(n)), \
             mock.patch.object(ov, "time", SimpleNamespace(time=lambda: g.t, sleep=g.sleep, strftime=lambda f: "")), mock.patch.object(P, "gate", lambda s, n: (n, 1)), mock.patch.object(P, "approach", lambda *a: None), mock.patch.object(P, "jump", lambda s, b, n, h: g.jump(n)):
            ov.job.update(stop=False, running=True, why=""); g.plan = ov.far_way(here, {"id": goal[0], "name": f"N{goal[0]}"}, None) if k.get("ask") else None
            ov.autopilot(casts); g.end = ov.job["end"]; ov.job.update(stop=False, running=False)
        return g
    def ok(t, g): t.assertFalse(g.end["bad"], (g.end["text"], g.log[-4:])); return g

    def test_one_cast(t): g = t.ok(t.fly(6)); t.assertEqual(g.casts, [(6, 30)]); t.assertEqual(g.torches, 27); t.assertIn("arrived after 1 cast", g.end["text"])
    def test_gates_then_casts(t):
        g = t.ok(t.fly(4)); t.assertEqual(g.jumps, [2, 3]); t.assertEqual(len(g.casts), 3 if g.casts[0][1] < 40 else 2); t.assertEqual(g.casts[-1][0], 4); t.assertEqual(g.ways, [4] if g.ways else [])
    def test_gates_known_from_before_on_the_far_side(t):
        L = ov.routes.Links(os.path.join(tempfile.mkdtemp(), "g.json")); L.names.update({4: "N4", 5: "N5"}); L.join(4, 5)
        g = t.ok(t.fly(5, links=L)); t.assertEqual(g.jumps, [2, 3, 5]); t.assertEqual(g.ways, [5])      # N4 was only on the route for the cast
    def test_casts_all_the_way_through_open_space(t): g = t.ok(t.fly(8, here=7)); t.assertEqual(g.casts[-1][0], 8); t.assertEqual([c[0] for c in g.casts[:-1]], ["hop"] * (len(g.casts) - 1)); t.assertLessEqual(len(g.casts), 3)
    def test_lands_just_outside_then_goes_in(t): g = t.ok(t.fly(6, casts=1, shorts=1)); t.assertEqual(g.casts, [(6, 30), (6, 0)])
    def test_not_more_casts_than_you_agreed_to(t):
        g = t.fly(6, casts=1, shorts=9); t.assertTrue(g.end["bad"]); t.assertEqual(len(g.casts), 2); t.assertIn("Press Autopilot again", g.end["text"])
        g = t.fly(6, casts=0); t.assertEqual(g.casts, []); t.assertIn("1 cast from here", g.end["text"])
    def test_too_few_torches_says_so_before_leaving(t): g = t.fly(4, torches=3); t.assertEqual((g.casts, g.jumps, g.torches), ([], [], 3)); t.assertIn("Torches, you have 3", g.end["text"])
    def test_rating_refusal_means_shorter_casts(t): g = t.ok(t.fly(6, rated=20)); t.assertTrue(all(d <= 20 for _, d in g.casts), g.casts); t.assertLessEqual(len(g.casts), 3)
    def test_a_late_answer_is_still_one_cast(t): g = t.ok(t.fly(6, slow=True)); t.assertEqual(len(g.casts), 1)
    def test_other_stops_stay_on_the_route(t):
        g = t.fly(6, 7); t.assertEqual(g.casts[0], (6, 30)); t.ok(g); t.assertEqual(g.casts[-1][0], 7); t.assertLessEqual(len(g.casts), 9)
        g = t.fly(6, 7, arrival=.9); t.assertEqual(g.casts, []); t.assertEqual(g.ways, [6, 7])
    def test_any_chance_to_break_is_a_no(t): g = t.fly(6, arrival=.999); t.assertEqual(g.casts, []); t.assertIn("not arriving whole", g.end["text"])
    def test_fitted_torches_burn_fuel(t):
        g = t.ok(t.fly(6, nokit=True, fitted=True)); t.assertEqual((g.casts, g.torches), ([(6, 30)], 30)); t.assertEqual(g.fuel, 1850)
        g = t.fly(6, nokit=True, fitted=True, burn=60); t.assertEqual(g.casts, []); t.assertTrue(g.end["bad"])
    def test_no_way_to_cast(t): g = t.fly(6, nokit=True); t.assertEqual(g.casts, []); t.assertIn("can't cast there", g.end["text"])
    def test_stop(t): g = t.fly(6, stop_at=1002); t.assertTrue(g.end["bad"]); t.assertEqual(g.casts, []); t.assertEqual(g.ways, [6])
    def test_the_sun_in_the_way_is_gone_around(t):
        seen = []
        with mock.patch.object(ov.ap.Pilot, "detour", lambda s, me, aim, no, name: seen.append(no)):      # gets nowhere: gives up after three
            g = t.fly(6, suns=[[3e11, 2e10, 1e8]]); t.assertEqual(g.casts, []); t.assertEqual(len(seen), 3); t.assertIn("past the sun", g.end["text"])
    def test_what_the_page_is_told(t): g = t.fly(4, ask=True); t.assertEqual((g.plan["ok"], g.plan["torches"], g.plan["held"]), (True, g.plan["casts"] * 3, 30)); t.assertIn(g.plan["casts"] - len(g.casts), (0, 1)); t.assertTrue(g.plan["text"].startswith("2 jumps to N3, then cast 80 LY to N4"))

    def test_around_the_sun_and_on(t):
        def round_it(s, me, aim, no, name): ov.gp.call.__self__.p = [1e11, 9e10, 0]
        with mock.patch.object(ov.ap.Pilot, "detour", round_it): g = t.ok(t.fly(6, suns=[[3e11, 2e10, 1e8]])); t.assertEqual(g.casts, [(6, 30)])


if __name__ == "__main__": unittest.main()
