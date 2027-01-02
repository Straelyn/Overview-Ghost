"""Right-click "Cast to": lands the chosen distance from the surface of anything; and the assemblies of the system on the Structures tab. No game is called."""
import json, math, os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "server.py"))))
import assemblies, server as ov

SYS = 30001


class Warp(unittest.TestCase):
    def test_the_page_never_says_warp(self):
        """Frontier has no warp: the menu says Cast to (the user, 2027-01-01)."""
        import re
        d = os.path.dirname(os.path.abspath(ov.__file__)); page = open(os.path.join(d, "index.html"), encoding="utf-8").read()
        self.assertEqual(re.findall(r"[^\n]{0,20}\b(?:Warp|warp)(?: to|ing)\b[^\n]{0,20}", page), []); self.assertIn('<span class="ml">Cast to</span>', page)

    def go(self, ref, km, thing, skin=0.0, me=(0.0, 0.0, 0.0), suns=(), miss=0.0, quote=None, cmd="warp_go", docs=None, sysid=SYS):
        """A game that moves the ship where the cast points. thing: where it stands. Returns the answer; the ship ends at self.at."""
        self.at, self.casts, self.leaps, self.said, plot, W = list(me), [], [], [], [None], self
        job = self.job = {"running": False, "stop": False, "status": ""}
        def call(c, **a):
            if c == "get_ship_state": return {"position": list(W.at), "solar_system_id": SYS}
            if c == "list_landmarks": return {"landmarks": [{"position": list(s)} for s in suns] if a["kind"] == "sun" else []}
            if c == "get_direction":
                d = math.dist(W.at, thing); return {"distance": d - skin, "centre_distance": d, "direction": [(thing[i] - W.at[i]) / d for i in range(3)]}
            if c == "get_cast_quote": return dict({"castable": True, "arrival": 1, "fuel_kg": 50, "fuel_held_kg": 1e6, "charge_s": 5}, **(quote or {}))
            if c == "cast_plot": u = [a[x] - W.at[i] for i, x in enumerate("xyz")]; n = math.hypot(*u); plot[0] = [W.at[i] + u[i] / n * a["distance"] for i in range(3)]
            if c == "cast_commit": W.casts.append((list(W.at), list(plot[0]))); W.at = [plot[0][0], plot[0][1] + miss, plot[0][2]]
            if c == "get_cast_status": return {"plotted": True, "plot": {"aligned": True}}
            if c == "fly_to": W.at = [a["x"], a["y"], a["z"]]
            if c == "get_flight_input": return {"guided": {"flight": None}}
            return {}
        def leap(p): W.leaps.append(list(p)); W.at = list(p)
        def leap_ball(b, gap): W.leaps.append((b, gap)); job["running"] = False
        clock = [0.0]; tm = mock.Mock(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        st = {"ship": {"solar_system_id": sysid, "position": list(me)}, "objects": [{"ball_id": "7", "name": "Gate", "type_name": "Stargate"}]}
        place = {"id": "p1", "sys": SYS, "name": "Bookmark", "pos": list(thing)}; rock = {"id": "r1", "sys": SYS, "name": "Ingot", "pos": list(thing)}
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "job", job), mock.patch.object(ov, "jlog", lambda t, *a, **k: W.said.append(t)), mock.patch.object(ov, "time", tm), mock.patch.object(ov, "sun_cache", {}), \
             mock.patch.object(ov, "nap", lambda j, s: tm.sleep(s)), mock.patch.object(ov, "near_hull", lambda: None), mock.patch.object(ov, "leap_point", leap), mock.patch.object(ov, "leap_to", leap_ball), mock.patch.dict(ov.state, st), mock.patch.object(ov, "on_own_client", lambda f: f), \
             mock.patch.object(ov.own_places, "get", lambda i: place if i == "p1" else None), mock.patch.object(ov.tribe_places, "get", lambda i: None), mock.patch.object(ov.rock_memory, "get", lambda i: rock if i == "r1" else None), \
             mock.patch.object(ov, "MineTools", lambda: SimpleNamespace(suns=lambda: list(suns), heat_k=lambda: None)), mock.patch.object(ov.threading, "Thread", lambda target, args=(), daemon=None: SimpleNamespace(start=lambda: target(*args))):
            return ov.warp_cmd(cmd, {"ref": ref, "km": km})

    def test_lands_at_the_distance_picked(self):
        for km in range(10, 101, 10):
            for ref, skin in (("ball:7", 18000.0), ("place:p1", 0), ("r1", 0)):
                T = (6e11, 1e10, -3e9); self.assertEqual(self.go(ref, km, T, skin), {"started": True}, self.said); self.assertEqual((len(self.casts), self.leaps), (1, []))
                self.assertAlmostEqual(math.dist(self.at, T) - skin, km * 1000, delta=5); self.assertLess(math.dist(self.at, (0, 0, 0)), math.dist(T, (0, 0, 0))); self.assertFalse(self.job["running"])
                self.assertIn(f"{km}.0 km from", self.said[-1])

    def test_a_cast_that_lands_off_says_how_far(self):
        self.go("place:p1", 10, (6e11, 0.0, 0.0), miss=15000); self.assertEqual(self.leaps, []); self.assertIn("18.0 km from Bookmark", self.said[-1])
        self.go("place:p1", 10, (6e11, 0.0, 0.0), miss=300000); self.assertEqual(len(self.leaps), 1); self.assertAlmostEqual(math.dist(self.at, (6e11, 0, 0)), 10000, delta=5)

    def test_near_things_need_no_cast(self):
        self.go("ball:7", 30, (2e5, 0.0, 0.0), 500); self.assertEqual((self.casts, self.leaps), ([], [("7", 30000.0)]))
        self.go("place:p1", 30, (2e5, 0.0, 0.0)); self.assertEqual(self.casts, []); self.assertAlmostEqual(math.dist(self.at, (2e5, 0, 0)), 30000, delta=5)
        self.go("ball:7", 100, (2e4, 0.0, 0.0)); self.assertEqual(self.casts, []); self.assertAlmostEqual(self.at[0], -8e4, delta=5)      # closer than that: backs off
        self.assertEqual(self.go("ball:7", 30, (2e5, 0.0, 0.0), cmd="warp_check"), {"near": True})

    def test_goes_around_the_sun(self):
        self.go("place:p1", 50, (6e11, 0.0, 0.0), suns=[(3e11, 0.0, 0.0)]); self.assertEqual(len(self.casts), 2, self.said); self.assertAlmostEqual(math.dist(self.at, (6e11, 0, 0)), 50000, delta=5)
        q = self.go("place:p1", 50, (6e11, 0.0, 0.0), suns=[(3e11, 0.0, 0.0)], cmd="warp_check")["quote"]; self.assertEqual(self.casts, []); self.assertIn("around the sun", q["notes"][0]); self.assertEqual(q["fuel_kg"], 100)

    def test_says_the_risk_first(self):
        r = self.go("place:p1", 20, (6e11, 0.0, 0.0), quote={"arrival": .8}, cmd="warp_check"); self.assertIn("80.0% likely", r["quote"]["risks"][-1]); self.assertEqual(self.casts, [])
        r = self.go("place:p1", 20, (1e6, 0.0, 0.0), quote={"castable": False, "why_not": "no"}, cmd="warp_check"); self.assertTrue(r["leap"]); self.assertFalse(r["quote"]["ok"])

    def test_refuses_nonsense(self):
        for km in (0, 5, 110, "10", None, True, -10, float("nan")): self.assertEqual(self.go("place:p1", km, (6e11, 0.0, 0.0))["code"], "no_warp", km); self.assertEqual(self.casts, [])
        for ref in ("ball:8", "place:x", "", None, "r9", "ball:"): self.assertEqual(self.go(ref, 10, (6e11, 0.0, 0.0))["code"], "no_warp", ref)
        self.assertIn("another system", self.go("place:p1", 10, (6e11, 0.0, 0.0), sysid=5)["message"])


def asm(i, d=5000.0, **k):
    return dict({"item_id": i, "ball_id": str(i), "type_name": "Assembly", "group_name": "Modular", "name": f"Assembly #{i}", "owner_name": "Ann", "empty": True, "distance": d, "azimuth": 0.0, "elevation": 0.0, "pilot_name": None}, **k)


class Assemblies(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup); self.p = os.path.join(self.dir.name, "a.json"); self.b = assemblies.Book(self.p); self.ship = {"position": [0.0, 0.0, 0.0], "solar_system_id": SYS, "ship_item_id": 1}

    def test_remembered_after_you_leave_and_after_a_restart(self):
        self.b.observe(self.ship, [asm(2), asm(3, pilot_name="Bob", empty=False), asm(1, 0.0), {"item_id": 9, "type_name": "Stargate"}], True, 100)
        self.assertEqual([(r["id"], r["live"]) for r in self.b.rows(SYS)], [("asm:2", True)])      # not one somebody flies, nor yours
        self.b.observe(dict(self.ship, position=[1e9, 0.0, 0.0]), [], True, 200); r = assemblies.Book(self.p).rows(SYS)[0]; self.assertEqual((r["name"], r["owner"], r["seen"]), ("Assembly #2", "Ann", 100)); self.assertAlmostEqual(math.hypot(*r["pos"]), 5000, delta=1)
        self.assertEqual(self.b.rows(SYS + 1), [])

    def test_gone_only_when_you_look_right_there(self):
        self.b.observe(self.ship, [asm(2)], True, 1)
        for t in range(9): self.b.observe(self.ship, [], False, 2 + t)             # a cut-off list proves nothing
        for t in range(9): self.b.observe(dict(self.ship, position=[1e6, 0.0, 0.0]), [], True, 20 + t)
        self.assertEqual(len(self.b.rows(SYS)), 1)
        for t in range(3): self.b.observe(self.ship, [], True, 40 + t)
        self.assertEqual(self.b.rows(SYS), [])

    def test_follows_a_move_and_forgets(self):
        self.b.observe(self.ship, [asm(2)], True, 1); self.b.observe(self.ship, [asm(2, 90000.0)], True, 2); self.assertAlmostEqual(math.hypot(*self.b.rows(SYS)[0]["pos"]), 90000, delta=1)
        self.b.observe(self.ship, [asm(2, empty=False, pilot_name="Bob")], True, 3); self.assertEqual(self.b.rows(SYS), [])
        self.b.observe(self.ship, [asm(2)], True, 4); self.b.forget("asm:2"); self.assertEqual(assemblies.Book(self.p).rows(SYS), [])

    def test_a_broken_file_is_set_aside(self):
        open(self.p, "w").write("{"); self.assertEqual(assemblies.Book(self.p).rows(SYS), []); self.assertTrue(any("broken" in f for f in os.listdir(self.dir.name)))

    def test_the_games_own_lists_once_each(self):
        self.b.observe(self.ship, [asm(2)], True, 1); calls = []
        say = {"list_visible_structures": {"structures": [{"item_id": 50, "name": "Cairn A", "distance": 5e9, "yours": False}, {"item_id": 2, "name": "twice"}]},
               "list_my_structures": {"structures": [{"item_id": 51, "type_name": "Refuge", "name": "", "solar_system_id": SYS, "state": "online"}, {"item_id": 52, "type_name": "Refuge", "solar_system_id": 5}, {"item_id": 53, "type_name": "Field Sentry", "solar_system_id": SYS}]}}
        def call(c, **a): calls.append(c); return say.get(c) or ({"position": [0.0, 0.0, 0.0]} if c == "get_ship_state" else {"distance": 4990.0, "centre_distance": 5000.0, "direction": [1, 0, 0]})
        L = {"pid": None, "sys": None, "t": 0.0, "tried": 0.0, "rows": [], "busy": False, "error": ""}
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "my_asm", self.b), mock.patch.object(ov, "asm_list", L), mock.patch.dict(ov.state, {"ship": {"solar_system_id": SYS}, "objects": []}), mock.patch.object(ov, "on_own_client", lambda f: f), \
             mock.patch.object(ov.threading, "Thread", lambda target, args=(), daemon=None: SimpleNamespace(start=lambda: target(*args))):
            ov.asm_view(False); self.assertEqual(calls, [])      # only asked while you look at the tab
            v = ov.asm_view(True); v = ov.asm_view(True); self.assertEqual(len(calls), 2)
            self.assertEqual([(r["id"], r["name"]) for r in v["rows"]], [("asm:2", "Assembly #2"), ("vis:50", "Cairn A"), ("vis:51", "Refuge")]); self.assertEqual(v["error"], ""); json.dumps(v)
            self.assertEqual((ov.warp_ref("vis:50")["skin"], ov.warp_ref("vis:50")["pos"][0]), (10.0, 5000.0)); self.assertEqual(ov.warp_ref("asm:2")["name"], "Assembly #2")
            say["list_visible_structures"] = {"code": "timeout"}; L["t"] = L["tried"] = 0; ov.asm_view(True); v = ov.asm_view(False); self.assertEqual(len(v["rows"]), 3); self.assertIn("trying again", v["error"])


if __name__ == "__main__": unittest.main()
