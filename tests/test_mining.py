"""Run: py -m unittest discover tests

rockmem with made-up grids, and mining.py against a small stand-in for the game (no game is called).
"""
import json, math, os, random, sys, tempfile, time, unittest
from types import SimpleNamespace
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
import minelog, mining, rockmem, sunshade
import rockshape as rs
from test_sigmem import SYS, OTHER, obj


def rock(me, ball, name, pos, **k):
    return dict(obj(me, ball, name.split(" ")[-1], pos, **k), name=name)


class Remember(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "rocks-seen.json")
        self.m, self.t, self.me = rockmem.Memory(self.path), 1000.0, [0.0, 0.0, 0.0]

    def step(self, rocks, dt=2, sys=SYS, vel=(0, 0, 0), whole=True):
        self.t += dt
        return self.m.observe({"position": self.me, "velocity": list(vel), "solar_system_id": sys},
                              [rock(self.me, *r) for r in rocks], self.t, whole, "S1")

    def names(self, sys=SYS):
        return sorted(e["name"] for e in self.m.of_system(sys))

    def test_kept_after_restart_and_known_again_with_new_ball_ids(self):
        self.step([("1", "Deep Spar", [100000.0, 0, 0]), ("2", "Pitch", [0, 0, 50000.0])])
        ids = {e["name"]: e["id"] for e in self.m.of_system(SYS)}
        self.m._save(); self.m = rockmem.Memory(self.path)
        self.me = [90000.0, 500.0, 0.0]
        self.step([("77", "Deep Spar", [100000.0, 0, 0]), ("78", "Pitch", [0, 0, 50000.0])])
        self.assertEqual({e["name"]: e["id"] for e in self.m.of_system(SYS)}, ids)
        self.assertEqual(self.m.ball_of(ids["Deep Spar"]), "77")

    def test_out_of_sight_is_not_gone(self):
        self.step([("1", "Pitch", [400000.0, 0, 0])])
        for _ in range(20): self.step([])
        self.assertEqual(self.names(), ["Pitch"])

    def test_mined_out_when_close(self):
        self.step([("1", "Pitch", [5000.0, 0, 0]), ("2", "Pitch", [0, 60000.0, 0])])
        for _ in range(10): self.step([("2", "Pitch", [0, 60000.0, 0])])
        self.assertEqual(len(self.names()), 1)

    def test_short_or_partial_reads_and_fast_passes_forget_nothing(self):
        self.step([("1", "Pitch", [5000.0, 0, 0])])
        for _ in range(3): self.step([])
        self.step([("1", "Pitch", [5000.0, 0, 0])])
        for _ in range(3): self.step([])
        for _ in range(10): self.step([], whole=False)
        for _ in range(10): self.step([], vel=(2500, 0, 0))
        self.assertEqual(self.names(), ["Pitch"])

    def test_shocked_pieces_stay_apart(self):
        at = [[9000.0 + 90 * i, 0, 0] for i in range(4)]
        self.step([(str(i), "Shocked Grist", p) for i, p in enumerate(at)])
        self.step([], sys=OTHER)
        self.step([(str(9 - i), "Shocked Grist", p) for i, p in enumerate(at)])
        self.assertEqual(len(self.m.of_system(SYS)), 4)

    def test_scan(self):
        self.step([("1", "Grist", [5000.0, 0, 0])])
        self.m.scanned("1", {"analyzed_share": .5, "materials": [{"type_name": "Greenstone", "share": .6}, {"type_name": "Greenstone", "share": .2}, {"type_name": "Floe", "share": .004}]})
        self.m.scanned("1", {"analyzed_share": 0, "materials": []})
        self.assertEqual(self.m.of_system(SYS)[0]["holds"], "Greenstone 80%, Floe 0.4%")

    def test_broken_file_is_set_aside(self):
        with open(self.path, "w") as f: f.write("{nope")
        m = rockmem.Memory(self.path)
        self.assertEqual(m.all, {})
        self.assertEqual(len([f for f in os.listdir(os.path.dirname(self.path)) if ".broken-" in f]), 1)


class Game:
    """Just enough of the game: rocks with an amount, a ship, two lasers, a hold."""
    def __init__(self, rocks, cap=1000.0):
        self.rocks = {b: {"name": n, "pos": list(p), "left": left, "r": 100.0} for b, n, p, left in rocks}
        self.pos, self.t, self.held, self.fly = [0.0] * 3, 0.0, {}, None
        self.cap, self.ore, self.n = cap, {}, 0
        self.piles, self.ships, self.log, self.heat = {}, [], [], {1: 0.0, 2: 0.0}
        self.power, self.hurt, self.stop, self.last_end, self.lens = 100.0, 0.0, False, "arrived", {1: 9, 2: 9}
        self.at = {}                                      # time -> what happens then
        self.gives = {"Pitch": "Bitumen", "Spar": "Pyroxenite"}

    sun, sites, casts, lag, more_suns = [-9.1e9, 0, 0], [], 0, .1, ()
    def sun_k(self, pos): return 100
    def heal(self): return False
    def cast(self, pos, name, target=None): self.casts += 1; self.pass_time(20); self.pos = list(pos); return ""
    def escape(self): return self.cast([5e11, 0, 0], "cold")
    def flee(self): self.fled = self.t; return self.escape()
    def c_get_temperature(self): return {"internal": 200, "external": 100, "overheat_at": 500}
    def c_get_shell_status(self): return {"shell_points": 0}

    def pass_time(self, s):
        for _ in range(max(1, int(s))):
            self.t += 1
            for t in [t for t in self.at if t <= self.t]: self.at.pop(t)()
            if self.fly:
                to, gap = self.fly
                d = math.dist(self.pos, to)
                go = min(300.0, max(0.0, d - gap))
                if go < 1: self.fly = None
                else: self.pos = [self.pos[i] + (to[i] - self.pos[i]) / d * go for i in range(3)]
            for m, (b, t0, good) in list(self.held.items()):
                self.heat[m] += .02; self.power -= 1
                r = self.rocks.get(b)
                if r and good and self.t - t0 > 1:
                    r["left"] -= 5; self.n += 1; self.piles[f"p{self.n}"] = (r["name"].split(" ")[-1], 5, list(r["pos"]))
                    if r["left"] <= 0: del self.rocks[b]
            for m in self.heat:
                if m not in self.held: self.heat[m] = max(0, self.heat[m] - .05)
            self.power = min(100, self.power + .8)

    def call(self, cmd, **a):
        self.log.append((cmd, a))
        return getattr(self, "c_" + cmd)(**a)

    def c_get_ship_state(self): return {"position": list(self.pos), "solar_system_id": SYS, "radius": 30, "velocity": [0, 0, 0]}
    def c_get_vitals(self): return {"fuel": 80, "fuel_capacity": 100, "hull_hp": 100, "hull_damage": self.hurt, "capacitor": self.power, "capacitor_capacity": 100}
    def c_list_ships(self): return {"ships": self.ships}
    def c_list_cargo(self):
        return {"containers": [{"capacity": self.cap, "used": sum(self.ore.values())}], "items": [{"type_name": k, "quantity": v, "volume": v} for k, v in self.ore.items()]}
    def c_get_direction(self, ball_id):
        r = self.rocks.get(str(ball_id)) or next((s for s in self.ships if s["ball_id"] == ball_id), None)
        if not r: return {"code": "unknown_object"}
        d = math.dist(self.pos, r["pos"])
        return {"direction": [(r["pos"][i] - self.pos[i]) / d for i in range(3)], "centre_distance": d, "distance": max(0, d - 130)}
    def c_list_nearby(self, distance, category_ids=None, **k):
        return {"objects": [{"ball_id": b, "group_name": "Asteroid", "group_id": 1, "name": r["name"], "distance": math.dist(self.pos, r["pos"]) - 130}
                            for b, r in self.rocks.items() if math.dist(self.pos, r["pos"]) <= distance]}
    def c_fly_to(self, ball_id, distance, x=0, y=0, z=0, go_around=False):
        self.last_end = "arrived"
        self.fly = (self.rocks[ball_id]["pos"], distance + 130) if ball_id else ([x, y, z], distance); return {"issued": True}
    def c_stop(self): self.fly = None; return {}
    def c_get_flight_input(self): return {"guided": {"flight": "fly_to" if self.fly else None, "last_end": self.last_end}}
    def c_get_beam_state(self, module_id):
        h = self.held.get(module_id)
        on = bool(h and h[2] and h[0] in self.rocks)
        return {"hitting": on, "hit_ball_id": h[0] if on else None, "heat": {"level": self.heat[module_id]}, "failures": []}
    def c_start_mining(self, module_id, ball_id, x, y, z):
        if self.stop: return {"code": "stopped"}
        self.held[module_id] = (ball_id, self.t, random.random() < .6); return {}
    def c_stop_mining(self, module_id): self.held.pop(module_id, None); return {}
    jam = False
    def c_get_collision_shapes(self, **k): return {"code": "unknown_object"}
    def c_take(self, ball_id):
        if self.jam: return {}                            # taken by its own account, but it stays where it is
        f, n, _ = self.piles.pop(ball_id); o = self.gives[f]; self.ore[o] = self.ore.get(o, 0) + n; return {}


class Hot(Game):
    """A site by the star: full sun warms the ship 3.5 K a second. Rocks (and walls, which can't be mined) throw shadows; a rock's shrinks as it is cut."""
    def __init__(self, rocks, walls=(), **k):
        super().__init__(rocks, **k)
        self.walls, self.k, self.harm, self.most, self.full = walls, 175.0, 0, 0.0, {b: r["left"] for b, r in self.rocks.items()}
        self.sunny = 0
    def sun_k(self, pos): return 715 if math.dist(pos, self.sun) < 5e10 else 90
    def lit(self):
        if self.sun_k(self.pos) < 400: return False
        own = [(r["pos"], 300 * (r["left"] / self.full[b]) ** (1 / 3)) for b, r in self.rocks.items()]
        return not any(p[0] < self.pos[0] and math.dist(p[1:], self.pos[1:]) + 40 < r - .08 * (self.pos[0] - p[0]) for p, r in own + list(self.walls))
    def c_get_temperature(self): return {"internal": self.k, "external": 715 if self.lit() else 60, "overheat_at": 500}
    def c_get_ship_state(self): return dict(super().c_get_ship_state(), max_speed=45)
    def pass_time(self, s):
        for _ in range(max(1, int(s))):
            super().pass_time(1)
            self.k = min(715, self.k + 3.5) if self.lit() else max(60, self.k - 5)
            self.sunny += self.lit(); self.harm += self.k > 500; self.most = max(self.most, self.k)
    def c_get_collision_shapes(self, **k):
        def box(p, r): return [[p[0] - self.pos[0], p[1] - self.pos[1], p[2] - self.pos[2]], [r, 0, 0], [0, r, 0], [0, 0, r]]
        def bulk(b, r): return 300 * (r["left"] / self.full[b]) ** (1 / 3)
        return {"objects": [{"ball_id": "77", "type_name": "Dungeon Decor", "boxes": [], "faces": [[[p[i] - self.pos[i] + r * v[i] for i in range(3)] for v in [(a, b, c) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]] for p, r in self.walls]}] + [
            {"ball_id": "9" + b, "type_name": "", "boxes": [box(r["pos"], .8 * bulk(b, r))], "faces": []} for b, r in self.rocks.items() if math.dist(self.pos, r["pos"]) < 12000]}


class Blocks(Game):
    """One rock of 40 m blocks, 240 m in radius: Bloom in the part with y > 60, Clinker elsewhere. Beams meet the nearest block on their line."""
    B = 40
    def __init__(self):
        super().__init__([("1", "Ingot", [6000.0, 0, 0], 1e9)], cap=1e6)
        self.rocks["1"]["r"] = 240.0; self.heat[3] = 0.0
        self.gives = {"Bloom": "Bloom", "Clinker": "Clinker"}
        self.v = {(x, y, z): "Bloom" if y > 60 else "Clinker" for x in range(-240, 241, 40) for y in range(-240, 241, 40) for z in range(-240, 241, 40)
                  if x * x + y * y + z * z <= 240 ** 2}
        self.out = {}                                     # what was cut, aboard or not
        self.known, self.aim, self.hits = set(), {}, {1: False, 2: False, 3: False}
    def c_get_direction(self, ball_id):
        d = super().c_get_direction(ball_id)
        if "distance" in d: d["distance"] = max(0, d["centre_distance"] - 270)
        return d
    def c_fly_to(self, ball_id, distance, x=0, y=0, z=0, **k):
        self.last_end = "arrived"; self.fly = (self.rocks["1"]["pos"], distance + 270) if ball_id else ([x, y, z], distance); return {}
    def first(self, aim):
        c = [self.rocks["1"]["pos"][i] - self.pos[i] for i in range(3)]
        u = mining.unit([c[i] + aim[i] for i in range(3)]); best = None
        for p in self.v:
            q = [c[i] + p[i] for i in range(3)]; k = sum(q[i] * u[i] for i in range(3))
            if math.dist(q, [a * k for a in u]) <= 24 and (best is None or k < best[0]): best = (k, p)
        return best and best[1]
    def c_start_mining(self, module_id, ball_id, x, y, z):
        if self.stop: return {"code": "stopped"}
        self.held[module_id] = (ball_id, self.t, True); self.aim[module_id] = [x, y, z]; self.hits[module_id] = bool(self.first([x, y, z])); return {}
    def c_aim_mining(self, module_id, x, y, z): return {}      # live 2026-12-30: a beam that is on takes 5-7 s to swing over, so Mine fires afresh
    def c_get_beam_state(self, module_id): return {"hitting": module_id in self.held and self.hits[module_id], "hit_ball_id": "1", "heat": {"level": 0}, "failures": []}
    def pass_time(self, s):
        held, self.held = self.held, {}
        super().pass_time(s); self.held = held
        for m in held:
            for _ in range(max(1, int(s)) if m == 3 else 1):
                p = self.first(self.aim[m]); self.hits[m] = bool(p)
                if p and m == 3:
                    u = mining.unit([self.rocks["1"]["pos"][i] - self.pos[i] for i in range(3)])
                    deep = lambda q: sum((q[i] - p[i]) * u[i] for i in range(3))
                    self.known |= {q for q in self.v if -1 <= deep(q) <= 150 and math.dist(q, [p[i] + deep(q) * u[i] for i in range(3)]) <= 50}
                elif p: self.n += 1; self.out[self.v[p]] = self.out.get(self.v[p], 0) + 1; self.piles[f"p{self.n}"] = (self.v.pop(p), 1, list(self.rocks["1"]["pos"]))
    def c_get_rock_analysis(self, ball_id):
        n = {}
        for p in self.known & set(self.v): n[self.v[p]] = n.get(self.v[p], 0) + 1
        return {"analyzed_share": len(self.known) / len(self.v), "materials": [{"type_name": k, "voxels": v, "share": v / sum(n.values())} for k, v in n.items()]}
    def c_get_collision_shapes(self, **k):
        c = [self.rocks["1"]["pos"][i] - self.pos[i] for i in range(3)]
        return {"objects": [{"ball_id": "5551", "type_name": "", "spheres": [], "faces": [], "boxes": [       # as the game sends it: another id, no name
            [[c[0] + p[0], c[1] + p[1], c[2] + p[2]], [9, 0, 0], [0, 9, 0], [0, 0, 9]] for p in self.v]}]}


class Mine(unittest.TestCase):
    def run_it(self, g, plan, risk="", memory=None, kos=""):
        random.seed(4)
        self.said, self.logged = [], []
        mem = memory or SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [])
        if not hasattr(mem, "map_of"): mem.map_of = lambda b: []
        if not hasattr(mem, "scanned"): mem.scanned = lambda b, a: None
        if not hasattr(mem, "set_map"): mem.set_map = lambda b, m: None
        near = lambda rng: [{"ball_id": b, "type_name": g.gives[p[0]], "distance": math.dist(g.pos, p[2])} for b, p in list(g.piles.items()) if math.dist(g.pos, p[2]) <= rng]

        def scoop(rng, watch=None):
            if watch: watch()
            g.scooping = True
            for p in near(rng)[getattr(g, "lose", 0):]:
                if not getattr(x, "only", False) or p["type_name"] in x.wanted: g.c_take(p["ball_id"])
            g.scooping = False
            return "", False
        x = SimpleNamespace(call=g.call, stopped=lambda: g.stop, say=self.said.append, sleep=g.pass_time, piles=near, scoop=scoop, memory=mem, held={},
                            log=self.logged.append, leap_point=lambda p: setattr(g, "pos", list(p)), lasers=lambda: [1, 2], analyzers=lambda: [3] if 3 in g.heat else [], hostiles=lambda: kos, friend=lambda s: s.get("pilot_id") == 77,
                            guard=SimpleNamespace(refresh=lambda: None, line=lambda *a: risk),
                            suns=lambda: [g.sun] + list(g.more_suns), heal=g.heal, lag=lambda: g.lag, sun_k=g.sun_k, sites=lambda: g.sites, cast=g.cast, escape=g.escape, flee=g.flee)
        with mock.patch.object(mining.time, "time", lambda: g.t):
            m = mining.Miner(x, plan)
            out = m.run_map() if plan.get("map") else m.run()
        self.assertEqual((g.held, x.held), ({}, {}), "a beam was left on")
        return out

    def test_one_rock(self):
        g = Game([("1", "Pitch", [60000.0, 0, 0], 300), ("2", "Pitch", [90000.0, 0, 0], 300)])
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"})
        self.assertTrue(good, why); self.assertEqual(list(g.rocks), ["2"]); self.assertGreaterEqual(g.ore["Bitumen"], 290)

    def test_goes_on_with_the_same_family_only(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 100), ("2", "Deep Spar", [12000.0, 0, 0], 100), ("3", "Hollow Pitch", [50000.0, 0, 0], 100)])
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch", "more": True, "like": "Pitch"})
        self.assertTrue(good, why); self.assertEqual(list(g.rocks), ["2"])

    def test_stops_when_the_list_is_covered(self):
        g = Game([("1", "Spar", [6000.0, 0, 0], 100), ("2", "Pitch", [9000.0, 0, 0], 5000)])
        why, good = self.run_it(g, {"more": True, "wants": lambda have: {"Pitch": {"Bitumen"}} if have.get("Bitumen", 0) < 200 else {}})
        self.assertTrue(good and "shopping list" in why, why); self.assertIn("1", g.rocks); self.assertLess(g.ore["Bitumen"], 400)

    def test_full_hold(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 9000)], cap=300)
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"})
        self.assertTrue(good and "hold full" in why, why)

    def test_log_and_what_it_adds_up_to(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 300), ("2", "Hollow Pitch", [9000.0, 0, 0], 100)])
        g.ore = {"Bitumen": 50, "Girder": 7}
        self.run_it(g, {"ball": "1", "name": "Pitch", "more": True, "like": "Pitch"})
        self.assertEqual([(r["rock"], r["ore"]["Bitumen"]["n"], r["end"]) for r in self.logged], [("Pitch", 300, "done"), ("Hollow Pitch", 100, "done")])
        self.assertTrue(all(list(r["ore"]) == ["Bitumen"] and r["secs"] > 0 and any(b[1] for b in r["beams"]) for r in self.logged))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "log.jsonl"); log = minelog.Log(p)
            for r in self.logged + self.logged[:1]: log.add(r)
            with open(p, "a") as f: f.write('{"rock": "cut o')
            s = {r["rock"]: r for r in minelog.Log(p).summary()}
        self.assertEqual((s["Pitch"]["n"], s["Pitch"]["ore"]["Bitumen"]), (2, 600))

    def test_a_stopped_rock_is_logged_too(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 9000)]); g.at[60] = lambda: setattr(g, "hurt", 10)
        self.run_it(g, {"ball": "1", "name": "Pitch"})
        self.assertIn("hull", self.logged[0]["end"]); self.assertGreater(self.logged[0]["ore"]["Bitumen"]["n"], 0)

    def mapped(self):
        g, got = Blocks(), {}
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: got.get("m", []), scanned=lambda b, a: None, set_map=lambda b, m: got.update(m=m))
        why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)
        self.assertTrue(good, why)
        return g, mem, got["m"]

    def test_map_shows_where_the_ore_is(self):
        _, _, m = self.mapped()
        up = [q["got"].get("Bloom", 0) / sum(q["got"].values()) for q in m if q["at"][1] > 120]
        down = [q["got"].get("Bloom", 0) / sum(q["got"].values()) for q in m if q["at"][1] < -20]
        self.assertGreater(sum(up) / len(up), .8); self.assertLess(max(down), .1)

    def test_map_goes_round_to_finish(self):
        """2026-12-31: a real Ingot stopped at 54%, all that one side shows."""
        for blind in (False, True):
            g = Blocks(); path = []; tick = g.pass_time
            def pass_time(s, g=g, tick=tick):
                for _ in range(max(1, int(s))): tick(1); path.append(math.dist(g.pos, g.rocks["1"]["pos"]))
            g.pass_time = pass_time
            if blind: g.c_get_collision_shapes = lambda **k: {"code": "unavailable"}
            why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}); print("round", why, "closest", round(min(path)), "s", g.t)
            self.assertTrue(good, why); self.assertGreater(len(g.known) / len(g.v), .85, why); self.assertGreater(min(path), 240 + 150)
            self.assertIn("sides", why); self.assertEqual(g.casts, 0)

    def test_half_a_map_is_finished_from_the_other_sides(self):
        g, got = Blocks(), {}
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: got.get("m", []), scanned=lambda b, a: None, set_map=lambda b, m: got.update(m=m))
        fly = g.c_fly_to
        def fly_to(ball_id, distance, **k):
            if not ball_id: g.stop = True; return {}      # stopped before it goes round
            return fly(ball_id, distance, **k)
        g.c_fly_to = fly_to; self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)
        half, spots, t0 = len(g.known), len(got["m"]), g.t; self.assertGreater(spots, 10)
        g.stop, g.c_fly_to, g.fly, went = False, fly, None, []
        start, begin = g.c_start_mining, len(got["m"])
        def start_mining(**k): went.append(list(g.pos)); return start(**k)
        g.c_start_mining = start_mining
        why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)
        self.assertTrue(good, why); self.assertGreater(len(g.known) / len(g.v), .85, why); self.assertGreater(len(got["m"]), begin)
        self.assertGreater(went[8][0], 5700)        # hardly anything again on the first side

    def test_stop_and_your_hands_end_the_flight_round(self):
        for what in ("stop", "hands"):
            g = Blocks(); fly = g.c_fly_to
            def fly_to(ball_id, distance, g=g, fly=fly, what=what, **k):
                r = fly(ball_id, distance, **k)
                if not ball_id and g.known:
                    if what == "stop": g.stop = True
                    else: g.fly, g.last_end = None, "pilot took the controls"
                return r
            g.c_fly_to = fly_to
            why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}); self.assertFalse(good); self.assertEqual(why, "" if what == "stop" else "you took the controls")

    def slow(self, speed=40, **k):
        """Blocks, but the ship is as slow as a real one, and shots notes where the ship was at each aim of the analyzer."""
        g = Blocks(); start, g.shots, g.v0 = g.c_start_mining, [], len(g.v)
        def c_start(**a):
            if a["module_id"] == 3: g.shots.append((g.round(), g.t))
            return start(**a)
        g.c_start_mining, tick, fly = c_start, g.pass_time, g.c_fly_to
        def c_fly(ball_id, distance, **k): g.trip = not ball_id; return fly(ball_id, distance, **k)
        g.c_fly_to, g.trip, g.round = c_fly, False, lambda: bool(g.fly and g.trip)      # round: on its way to another side
        def pass_time(s):
            for _ in range(max(1, int(s))):
                was = list(g.pos); near = math.dist(was, g.rocks["1"]["pos"]) < 1500; tick(1)
                step = math.dist(was, g.pos)
                if near and step > speed: g.pos = [was[i] + (g.pos[i] - was[i]) / step * speed for i in range(3)]
        g.pass_time = pass_time
        return g

    def test_map_scans_while_it_flies_round(self):
        """The user's rule, 2026-12-31: 90 s round a Core Ingot with the analyzer off."""
        res = {}
        for how in ("on", "off"):
            g = self.slow(); mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: [], scanned=lambda b, a: None, set_map=lambda b, m, g=g: setattr(g, "map", m))
            with mock.patch.object(mining.Miner, "glide", (lambda *a: None) if how == "off" else mining.Miner.glide):
                why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)
            self.assertEqual(any("flying" in s and "scanning" in s for s in self.said), how == "on"); self.assertTrue(good, why); res[how] = (sum(f for f, _ in g.shots), len(g.known) / g.v0, g.t); self.assertTrue(all(q["got"] for q in g.map))
        print("fly", res); self.assertGreater(res["on"][0], 5); self.assertEqual(res["off"][0], 0)
        self.assertGreaterEqual(res["on"][1], res["off"][1] - .03); self.assertLess(res["on"][2], res["off"][2])

    def test_scanning_never_ends_the_flight(self):
        """The beam refused in flight, or an empty capacitor: it flies round all the same, and lets the beam go."""
        for what in ("refused", "empty"):
            g = self.slow(); start, vit = g.c_start_mining, g.c_get_vitals
            if what == "refused": g.c_start_mining = lambda **a: {"code": "refused"} if g.round() else start(**a)
            else: g.c_get_vitals = lambda: dict(vit(), capacitor=20 if g.round() else 90)
            why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}); self.assertTrue(good, why); self.assertGreater(len(g.known) / g.v0, .85, why)
            if what == "empty": self.assertFalse(any(f for f, _ in g.shots))

    def test_hands_while_scanning_in_flight(self):
        g = self.slow(); start = g.c_start_mining
        def c_start(**a):
            if g.round() and not g.at: g.at[g.t + 3] = lambda: (setattr(g, "fly", None), setattr(g, "last_end", "pilot took the controls"), g.log.append(("HANDS", {})))
            return start(**a)
        g.c_start_mining = c_start; why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True})
        self.assertEqual((why, good), ("you took the controls", False)); after = [c for c, _ in g.log[[c for c, _ in g.log].index("HANDS"):]]
        self.assertFalse([c for c in after if c in ("fly_to", "stop", "start_mining")])

    def test_map_goes_on_after_hiding(self):
        g = Blocks(); self.rat(g, 60, [4000.0, 25000.0, 0], 200)
        why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True})
        self.assertTrue(good, why); self.assertGreater(len(g.known) / len(g.v), .85, why)

    def test_only_the_wanted_ore_is_cut(self):
        g, mem, _ = self.mapped()
        whole = sum(k == "Bloom" for k in g.v.values()) / len(g.v)
        g.at[g.t + 500] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Ingot", "ore": "Bloom"}, memory=mem)
        part = g.out["Bloom"] / sum(g.out.values()); self.assertEqual(set(g.ore), {"Bloom"})
        self.assertGreater(g.ore["Bloom"], 40); self.assertGreater(part, .8, g.ore); self.assertLess(whole, .4)

    def test_hot_site_is_worked_from_shade(self):
        g = Hot([("1", "Ingot", [250000.0, 0, 0], 600), ("2", "Ingot", [20000.0, 0, 0], 300)]); g.gives["Ingot"] = "Bloom"
        why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "more": True, "like": "Ingot"})
        print("hot", why, g.ore, "most", g.most, "casts", g.casts, "sun s", g.sunny)
        self.assertTrue(good, why); self.assertFalse(g.rocks); self.assertGreater(g.ore["Bloom"], 800)
        self.assertLess(g.harm, 60); self.assertFalse(g.lit()); self.assertGreater(g.pos[0], 1e11)

    def test_moves_to_shade_that_stays(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)], walls=[([50100.0, 700.0, 0], 150)]); g.gives["Ingot"] = "Bloom"
        why, good = self.run_it(g, {"ball": "1", "name": "Ingot"})
        self.assertTrue(good, why); self.assertTrue(any("shade that stays" in s for s in self.said)); self.assertEqual((g.harm, g.casts), (0, 2))

    def test_no_shade_at_all_never_burns(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)]); g.full["1"] = 1e9
        self.run_it(g, {"ball": "1", "name": "Ingot"})
        self.assertEqual(g.harm, 0); self.assertGreater(g.pos[0], 1e11)

    def test_mild_sun_is_no_reason_to_leave(self):
        """2026-12-31: 409 K outside and the ship at 491 K, line at 737 with a Thermal Shroud (500 without): it called that too hot."""
        for line, k in ((737.2, 491.4), (500, 480)):
            for plan in ({"map": True}, {}):
                g = Blocks(); g.sun_k = lambda pos: 409
                g.c_get_temperature = lambda k=k, line=line: {"internal": k, "external": 408.8, "overheat_at": line}
                g.at[400] = lambda g=g: setattr(g, "stop", not plan)
                why, _ = self.run_it(g, dict(plan, ball="1", name="Ingot")); self.assertEqual(g.casts, 0, why)
                self.assertFalse(any("shade" in s or "too hot" in s or "cooling off" in s for s in self.said), self.said)
                self.assertTrue(g.known if plan else g.ore, why)

    def test_a_shroud_moves_the_line_but_never_past_what_a_cast_allows(self):
        m = mining.Miner(SimpleNamespace(call=lambda c, **k: self.t), {})
        for at, out, k, hot in ((500, 409, 495, False), (500, 409, 501, True), (500, 715, 461, True), (500, 715, 455, False), (737, 715, 690, False), (737, 715, 700, True), (1200, 715, 701, True), (500, 60, 505, False)):
            self.t = {"internal": k, "external": out, "overheat_at": at}
            try: m.warm(); got = False
            except mining.Heat: got = True
            self.assertEqual(got, hot, self.t)

    def test_beside_the_rock_its_own_shade_comes_before_a_cast(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)]); g.gives["Ingot"] = "Bloom"; g.pos = [49000.0, 900.0, 0]; g.full["1"] = 600
        g.at[60] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Ingot"})
        self.assertTrue(any("shade by Ingot" in s for s in self.said), self.said); self.assertEqual((g.casts, g.harm, g.lit()), (0, 0, False))

    def test_map_that_gets_hot_goes_on_from_behind_the_rock(self):
        """The rock's own shade is the only one in range: there, not out of the site; the map is finished from it."""
        for blind in (False, True):
            g = Blocks(); g.sun_k = lambda pos: 715; g.rocks["1"]["pos"] = [6000.0, 0, 0]; g.pos = [5000.0, 700.0, 0]; g.k = 400.0
            def lit(): return not (g.pos[0] > 6000 and math.hypot(g.pos[1], g.pos[2]) < 190)
            g.c_get_temperature = lambda: {"internal": g.k, "external": 715 if lit() else 60, "overheat_at": 500}
            tick = g.pass_time
            def pass_time(s): tick(s); g.k = min(715, g.k + 3.5 * s) if lit() else max(60, g.k - 5 * s)
            g.pass_time = pass_time
            if blind: g.c_get_collision_shapes = lambda **k: {"code": "unavailable"}
            why, good = self.run_it(g, {"ball": "1", "name": "Ingot", "map": True})
            self.assertTrue(good, why); self.assertEqual(g.casts, 0); self.assertFalse(lit()); self.assertGreater(len(g.known), 20); self.assertLess(g.k, 500)
            self.assertLess(math.dist(g.pos, g.rocks["1"]["pos"]), 2300)

    def test_a_hot_start_beside_the_rock_hides_behind_it(self):
        for k in (400, 470, 505):
            g = Hot([("1", "Ingot", [50000.0, 0, 0], 9000)], cap=1e6); g.gives["Ingot"] = "Bloom"; g.pos = [49000.0, 900.0, 0]; g.k = k
            g.at[200] = lambda g=g: self.assertEqual((g.casts, g.lit()), (0, False)); g.at[201] = lambda g=g: setattr(g, "stop", True)
            self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertLess(g.harm, 60); self.assertTrue(g.stop)

    def test_shade_from_two_suns(self):
        box = [[a, b, c] for a in (900, 1300) for b in (-250, 250) for c in (-250, 250)]
        suns = [[1e10, 1.4e9, 0], [1e10, -1.4e9, 0], [0, 7e10, 0]]
        mid, each = sunshade.toward([0, 0, 0], suns); self.assertEqual(len(each), 2); self.assertAlmostEqual(mid[1], 0, places=2)
        p = sunshade.shade([box], [0, 0, 0], suns, 41, near=[1100, 0, 0], reach=2300)
        self.assertTrue(p); self.assertTrue(all(sunshade.Shadows([box], u).cover(p, 41) >= 15 for u in each))

    def test_started_in_the_heat_gets_out(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)]); g.k = 505; g.gives["Ingot"] = "Bloom"
        self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertFalse(g.lit()); self.assertLess(g.harm, 60)

    def test_heals_at_thirty(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)]); g.gives["Ingot"] = "Bloom"; g.pts, g.used = 72, 0
        g.c_get_shell_status = lambda: {"shell_points": g.pts}
        def heal(): g.pts, g.used = 0, g.used + 1; return True
        g.heal = heal
        why, good = self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertTrue(good, why); self.assertEqual(g.used, 1)

    def test_pieces_within_3_km_are_one_rock(self):
        g = Game([("1", "Shocked Pitch", [6000.0, 0, 0], 50), ("2", "Shocked Pitch", [8500.0, 0, 0], 50), ("3", "Pitch", [30000.0, 0, 0], 50)])
        why, good = self.run_it(g, {"ball": "1", "name": "Shocked Pitch"}); self.assertTrue(good, why); self.assertEqual(list(g.rocks), ["3"])

    def test_attacked_gets_out(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 5000)])
        g.at[40] = lambda: g.ships.append({"ball_id": "s", "type_name": "Reiver", "distance": 9e4, "attacking_me": True, "pos": [9e4, 0, 0]})
        why, _ = self.run_it(g, {"ball": "1", "name": "Pitch"}); self.assertIn("attacking", why); self.assertGreater(g.pos[0], 1e11); self.assertLess(g.fled - 40, 5)

    def rat(self, g, at, pos, until=None, **k):
        """An NPC that is there from one moment to another."""
        s = dict({"ball_id": "rat", "type_name": "Grave Shambler", "npc": True, "pos": list(pos), "distance": math.dist(pos, g.pos)}, **k)
        g.at[at] = lambda: g.ships.append(s)
        if until: g.at[until] = lambda: g.ships.remove(s)
        return s

    def hidden(self, g, rat):
        """Is there rock between the ship and the NPC?"""
        L = math.dist(g.pos, rat["pos"]); u = [(rat["pos"][i] - g.pos[i]) / L for i in range(3)]
        for p, r in [(r["pos"], 240) for r in g.rocks.values()] + list(g.walls):
            k = sum((p[i] - g.pos[i]) * u[i] for i in range(3))
            if 0 < k < L and math.dist(p, [g.pos[i] + k * u[i] for i in range(3)]) < r: return True
        return False

    def cold(self, *a, **k):
        g = Hot(*a, **k); g.sun_k = lambda pos: 90; g.c_get_direction, near = (lambda ball_id: near(ball_id)), g.c_get_direction
        return g

    def test_npc_near_hides_behind_rock_and_goes_on(self):
        g = self.cold([("1", "Pitch", [6000.0, 0, 0], 900)]); s = self.rat(g, 60, [4000.0, 25000.0, 0], 200); seen = []
        for t in (150, 180): g.at[t] = lambda: seen.append((self.hidden(g, s), dict(g.held)))
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"})
        self.assertTrue(good, why); self.assertEqual(seen, [(True, {}), (True, {})]); self.assertEqual((g.casts, getattr(g, "fled", None)), (0, None))
        self.assertGreater(sum(g.ore.values()), 800)

    def test_it_moves_along_when_the_npc_comes_round(self):
        g = self.cold([("1", "Pitch", [6000.0, 0, 0], 5000)]); s = self.rat(g, 60, [4000.0, 25000.0, 0]); seen = []
        g.at[160] = lambda: s.update(pos=[6000.0, -25000.0, 0]); g.at[300] = lambda: seen.append(self.hidden(g, s)); g.at[310] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Pitch"}); self.assertEqual(seen, [True])

    def test_shot_while_hiding_gets_out(self):
        g = self.cold([("1", "Pitch", [6000.0, 0, 0], 5000)]); s = self.rat(g, 60, [4000.0, 25000.0, 0]); g.at[120] = lambda: s.update(attacking_me=True)
        why, _ = self.run_it(g, {"ball": "1", "name": "Pitch"}); self.assertIn("attacking", why); self.assertLess(g.fled - 120, 8)

    def test_in_the_open_it_leaves_before_the_first_shot(self):
        """2026-12-31: drones came from 7 km, it sat 37 s in the open and was then too hot to cast."""
        for ship in (dict(targeting_me=True), dict(npc=True), dict(npc=None, resolved=False, type_name=None)):
            for plan in ({"map": True}, {}):
                g = Blocks(); g.c_get_collision_shapes = lambda **k: {"code": "unavailable"}      # nothing to hide behind
                s = self.rat(g, 60, [6000.0, 40000.0, 0], **ship)
                def come(g=g, s=s): s["pos"] = [s["pos"][0], s["pos"][1] - 1500, 0]; s["distance"] = math.dist(s["pos"], g.pos)
                for t in range(62, 90, 2): g.at[t] = come
                why, good = self.run_it(g, dict(plan, ball="1", name="Ingot")); self.assertFalse(good)
                self.assertIn("nothing to hide behind", why); self.assertLess(g.fled - 60, 14, (ship, plan))

    def test_npc_that_stays_far_off_only_stops_the_lasers(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 900)]); held = []
        self.rat(g, 60, [4000.0, 40000.0, 0], 120); g.at[100] = lambda: held.append(dict(g.held))
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"}); self.assertTrue(good, why); self.assertEqual(held, [{}]); self.assertIsNone(getattr(g, "fled", None))
        self.assertTrue(any("in the open" in x for x in self.said))

    def test_npcs_there_before_it_began_never_cast_you_out(self):
        for plan in ({"map": True}, {}):
            g = Blocks(); g.c_get_collision_shapes = lambda **k: {"code": "unavailable"}; self.rat(g, 0, [6000.0, 9000.0, 0]); g.pass_time(1)
            why, _ = self.run_it(g, dict(plan, ball="1", name="Ingot")); self.assertIn("Not starting", why); self.assertIsNone(getattr(g, "fled", None)); self.assertEqual(g.casts, 0)

    def test_npc_that_stays_ends_it_without_a_cast(self):
        g = self.cold([("1", "Pitch", [6000.0, 0, 0], 900)]); self.rat(g, 60, [4000.0, 25000.0, 0])
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"}); self.assertFalse(good); self.assertIn("hidden behind rock", why); self.assertIsNone(getattr(g, "fled", None))

    def test_a_player_landing_gets_out_but_not_a_tribemate_or_one_who_was_there(self):
        joe = {"ball_id": "j", "pilot_name": "Joe", "pilot_id": 5, "npc": False, "distance": 9e4, "pos": [9e4, 0, 0]}
        for ship, before, fled in ((joe, False, True), (dict(joe, pilot_id=77), False, False), (dict(joe, iff="friendly"), False, False), (joe, True, False), (dict(joe, pilot_name=None, pilot_id=None), False, False)):
            g = Game([("1", "Pitch", [6000.0, 0, 0], 600)])
            if before: g.ships.append(ship)
            else: g.at[40] = lambda g=g, ship=ship: g.ships.append(ship)
            why, good = self.run_it(g, {"ball": "1", "name": "Pitch"})
            self.assertEqual((getattr(g, "fled", None) is not None, good), (fled, not fled), (ship, why))

    def test_slow_game_stays_out(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)]); g.lag = 1.4
        why, _ = self.run_it(g, {"ball": "1", "name": "Ingot"})
        self.assertIn("too slow", why); self.assertEqual(g.casts, 0)

    def test_hurt_pilot_stays_out(self):
        g = Hot([("1", "Ingot", [50000.0, 0, 0], 600)]); g.c_get_shell_status = lambda: {"shell_points": 70}
        why, _ = self.run_it(g, {"ball": "1", "name": "Ingot"})
        self.assertIn("badly hurt", why); self.assertEqual(g.casts, 0)

    def test_goes_on_to_the_next_mild_site(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 50), ("2", "Pitch", [3e10 + 9000, 0, 0], 50)])
        g.sites = [{"id": 1, "name": "Here", "pos": [0, 0, 0]}, {"id": 2, "name": "Empty", "pos": [2e10, 0, 0]}, {"id": 3, "name": "Grove", "pos": [3e10, 0, 0]}]
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch", "more": True, "like": "Pitch"})
        self.assertTrue(good, why); self.assertFalse(g.rocks); self.assertGreaterEqual(g.ore["Bitumen"], 90)

    def test_shadow_geometry(self):
        wall = [[x, y, z] for x in (900, 1100) for y in (-300, 300) for z in (-300, 300)]
        s = sunshade.Shadows([wall], [-1.0, 0, 0])
        self.assertGreater(s.cover([1300, 0, 0], 50), 200); self.assertLess(s.cover([700, 0, 0], 50), 0); self.assertLess(s.cover([1300, 280, 0], 50), 0)
        p = s.best(50); self.assertGreater(p[0], 1200); self.assertLess(abs(p[1]) + abs(p[2]), 1)
        self.assertIsNone(s.best(50, near=[-500, 0, 0], reach=5000)); self.assertIsNotNone(s.best(50, near=[1300, 2000, 0], reach=5000))

    def rare(self, where):
        g, got = Blocks(), {}
        g.gives["Bitumen"] = "Bitumen"
        for p in where(sorted(g.v)): g.v[p] = "Bitumen"
        part = sum(k == "Bitumen" for k in g.v.values()) / len(g.v); self.assertLess(part, .015)
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: got.get("m", []), scanned=lambda b, a: None, set_map=lambda b, m: got.update(m=m))
        self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)
        g.at[g.t + 3000] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Ingot", "ore": "Bitumen"}, memory=mem)
        self.assertEqual(set(g.ore) - {"Bitumen"}, set()); return part, g.out.get("Bitumen", 0) / sum(g.out.values()), g.out

    def test_a_rare_ore_in_a_clump_is_gone_for(self):
        part, cut, ore = self.rare(lambda v: sorted((p for p in v if p[0] < -100), key=lambda p: math.dist(p, (-160, -80, 80)))[:8])
        print("clump", round(part, 4), round(cut, 4), ore); self.assertGreater(cut, 3 * part); self.assertGreaterEqual(ore["Bitumen"], 7)
        self.assertIn("no more Bitumen", self.logged[-1]["end"])

    def test_a_dry_spot_does_not_end_the_rock(self):
        """2026-12-31, live: 72 m³ without Brimstone at one spot ended the job, with 8.5% spots left on the map."""
        g, got = Blocks(), {}
        lumps = [sorted((p for p in g.v if p[0] < -100), key=lambda p: math.dist(p, c))[:9] for c in ((-160, -120, 80), (-160, 120, -80))]
        for p in g.v: g.v[p] = "Bitumen" if p in lumps[0] + lumps[1] else "Clinker"
        g.gives = {"Bitumen": "Bitumen", "Clinker": "Clinker"}
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: got.get("m", []), scanned=lambda b, a: None, set_map=lambda b, m: got.update(m=m))
        self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)
        for p in lumps[0]: g.v[p] = "Clinker"             # the map is wrong there
        g.at[g.t + 4000] = lambda: setattr(g, "stop", True)
        with mock.patch.object(mining, "DIG_S", 400): self.run_it(g, {"ball": "1", "name": "Ingot", "ore": "Bitumen"}, memory=mem)
        print("dry spot", g.ore, g.out, self.logged[-1]["end"]); self.assertGreaterEqual(g.ore.get("Bitumen", 0), 6); self.assertLess(g.t, 6000)

    def test_it_digs_through_the_outer_layers(self):
        """The user, 2026-12-31: the good stuff is hidden below several layers. And nothing else comes aboard."""
        g, got = Blocks(), {}
        deep = {p for p in g.v if -120 <= p[0] <= -80 and abs(p[1]) <= 40 and abs(p[2]) <= 40}
        for p in g.v: g.v[p] = "Brimstone" if p in deep else "Bloom" if p[0] < -120 else "Clinker"
        g.gives = {k: k for k in ("Brimstone", "Bloom", "Clinker")}
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: got.get("m", []), scanned=lambda b, a: None, set_map=lambda b, m: got.update(m=m))
        self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem); self.assertGreater(len(deep), 10)
        g.at[g.t + 4000] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Ingot", "ore": "Brimstone"}, memory=mem)
        print("layers", len(deep), g.ore, g.out, self.logged[-1]["end"]); self.assertEqual(set(g.ore), {"Brimstone"}); self.assertGreater(g.ore["Brimstone"], len(deep) / 2)
        self.assertTrue(any("m deep" in s for s in self.said))

    def dig(self, rows, points=(), secs=None):
        """rows: (the rock's middle from the ship in m, the beams' ends) for every second. Returns the hole and when it was done."""
        m = mining.Miner.__new__(mining.Miner); m.rec, m.came_in, m.loose, m.shape = None, {}, {}, {"objs": {"1": (list(points), 0)}}
        d, done = {"at": None, "far": None, "deep": 0.0, "found": None, "s": 0.0, "last": 0.0, "any": False}, None
        for n, (cd, ends) in enumerate(rows):
            if m.dug_out(d, [-50.0, 0, 0], "Brimstone", [1.0, 0, 0], cd, bool(ends), ends) and done is None: done = n
        return d, done

    def test_depth_is_where_the_beams_end(self):
        """Live 2027-01-01: "0 m deep" for 7 minutes while the beams went from 558 m to 648 m. The blocks beside the hole are still there."""
        wall = [[-50.0 + 10 * k, 20.0, 0] for k in range(12)]
        d, _ = self.dig([(608, [558 + k, 560 + k]) for k in range(90)], wall); self.assertAlmostEqual(d["deep"], 89, delta=2)

    def test_backing_off_is_not_digging(self):
        """Live 2027-01-01: given up as dug out after 25 s, because the ship backed off 200 m meanwhile."""
        wall = [[-50.0, 0, 0]]
        for ends in (lambda far: [far], lambda far: []):
            d, done = self.dig([(300 + 8 * k, ends(250 + 8 * k)) for k in range(25)], wall); self.assertLess(d["deep"], 5); self.assertIsNone(done)

    def test_a_beam_swinging_over_is_no_depth(self):
        d, _ = self.dig([(600, [551]), (600, [12991]), (600, [552]), (600, [553])]); self.assertLess(d["deep"], 5)

    def test_slow_digging_is_not_given_up(self):
        n = int(2 * mining.DIG_S / mining.TICK_S)
        self.assertIsNone(self.dig([(600, [550 + 140 * k / n]) for k in range(n)])[1]); self.assertIsNotNone(self.dig([(600, [550])] * n)[1])

    def test_the_wanted_ore_is_taken_first(self):
        g, mem, _ = self.mapped(); order, take, pending = [], g.c_take, []
        def c_take(ball_id):
            left = {p[0] for p in g.piles.values()}
            if len(left) > 1: order.append(g.piles[ball_id][0])
            return take(ball_id)
        g.c_take = c_take; g.piles = {f"x{i}": (k, 1, [g.pos[0] + 100 + i, g.pos[1], g.pos[2]]) for i, k in enumerate(["Clinker"] * 6 + ["Bloom"] * 2)}
        g.at[g.t + 60] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Ingot", "ore": "Bloom"}, memory=mem); self.assertEqual(order[:2], ["Bloom", "Bloom"], order)

    def test_a_rare_ore_spread_out_still_gets_cut(self):
        part, cut, ore = self.rare(lambda v: v[40::110])
        print("spread", round(part, 4), round(cut, 4), ore); self.assertGreater(sum(ore.values()), 20)

    def live(self, wants, **plan):
        g, got = Blocks(), {}
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: got.get("m", []), scanned=lambda b, a: got.update(a=a), set_map=lambda b, m: got.update(m=m))
        g.at[900] = lambda: setattr(g, "stop", True)
        return g, got, self.run_it(g, dict(plan, wants=lambda have: wants), memory=mem)

    def test_scans_while_it_cuts(self):
        g, got, _ = self.live({"Ingot": {"Bloom"}}, ball="1", name="Ingot")
        part = g.ore["Bloom"] / sum(g.ore.values()); print("live scan", got["a"]["analyzed_share"], len(got["m"]), g.ore)
        self.assertGreater(got["a"]["analyzed_share"], .5); self.assertGreater(len(got["m"]), 5)
        self.assertGreater(part, .6); self.assertGreater(self.logged[0]["analyzed"], .5); self.assertGreater(sum(g.ore.values()), 60)

    def test_shocked_rock_is_scanned_across_its_pieces(self):   # the beam scans a sibling: following the cut and mapping both count it
        for plan in ({"ball": "1", "name": "Shocked Ingot"}, {"ball": "1", "name": "Shocked Ingot", "map": True}):
            g = Blocks(); g.at[260] = lambda g=g: setattr(g, "stop", True); g.rocks["1"]["name"] = "Shocked Ingot"
            g.rocks["2"] = dict(g.rocks["1"], pos=[6000.0, 10.0, 0]); read = g.c_get_rock_analysis
            g.c_get_rock_analysis = lambda ball_id: read(ball_id) if ball_id == "2" else {"analyzed_share": 0, "analyzed": 0, "materials": []}
            maps = []; mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: maps[-1] if maps else [], set_map=lambda b, m: maps.append(m))
            self.run_it(g, plan, memory=mem)
            self.assertGreater(len(maps[-1]), 4, plan)

    def slow_harpoon(self, left, **k):
        # one pile per 6 s comes aboard, other orders are dropped; each laser breaks one off every 4 s, as on the real Mire. A big scoop gets them all
        g = Game([("1", "Pitch", [6000.0, 0, 0], left)], **k); busy, take, step = [0], g.c_take, g.pass_time; g.most = 0
        def c_take(ball_id):
            if g.scooping: return take(ball_id)
            if g.t - busy[0] < 6: return {}
            busy[0] = g.t; return take(ball_id)
        def pass_time(s):
            for _ in range(max(1, int(s))):
                held = g.held
                if int(g.t) % 4: g.held = {}
                step(1); g.most = max(g.most, len(g.piles))
                if int(g.t - 1) % 4: g.held = held
        g.c_take, g.pass_time, g.scooping = c_take, pass_time, False
        return g

    def test_lasers_run_on_and_one_big_scoop_covers_the_list(self):      # the user's rule: don't stop the lasers to scoop
        g = self.slow_harpoon(5000, cap=1e6)
        why, good = self.run_it(g, {"more": True, "wants": lambda have: {"Pitch": {"Bitumen"}} if have.get("Bitumen", 0) < 400 else {}})
        self.assertTrue(good, why); self.assertIn("shopping list", why); self.assertGreater(g.most, 10)
        self.assertLess(sum(g.ore.values()), 520); self.assertFalse(g.piles); self.assertTrue(any("enough cut for the shopping list" in s for s in self.said))

    def test_enough_to_fill_the_hold(self):
        g = self.slow_harpoon(5000, cap=300)
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"})
        self.assertTrue(good, why); self.assertIn("hold full", why); self.assertTrue(any("enough cut to fill the hold" in s for s in self.said))

    def test_short_after_the_scoop_cuts_on(self):        # some piles won't come: it doesn't count them twice, nor scoop for ever
        g = self.slow_harpoon(5000, cap=1e6); g.lose = 6
        why, good = self.run_it(g, {"more": True, "wants": lambda have: {"Pitch": {"Bitumen"}} if have.get("Bitumen", 0) < 400 else {}})
        self.assertTrue(good, why); self.assertGreaterEqual(sum(g.ore.values()), 400); self.assertLess(sum("enough cut" in s for s in self.said), 6)

    def test_npc_during_the_last_pickup(self):           # hides, then goes back for the rest
        m, n = mining.Miner.__new__(mining.Miner), []; m.plan, m.families = {}, None
        def scoop(rng, watch):
            n.append(rng); watch()
            if len(n) == 1: raise mining.Moved("hid")
            return "", False
        m.x, m.takes, m.attacked = SimpleNamespace(scoop=scoop), {"p": 1}, lambda: []
        self.assertEqual((m.collect(8000), n, m.takes), (("", False), [8000, 8000], {}))

    def test_sits_250_to_500_m_from_the_rock(self):      # the user's rule: close up it blocks more lines of sight
        for start in (0.0, 5000.0, 5650.0):               # from far off, 650 m and right against it
            g = Blocks(); g.pos = [start, 0, 0]; g.at[300] = lambda g=g: setattr(g, "stop", True); gaps = []
            for t in range(150, 300, 10):
                g.at[t] = lambda g=g: gaps.append(min(math.dist(g.pos, [6000 + p[0], p[1], p[2]]) for p in g.v) - 30)
            self.run_it(g, {"ball": "1", "name": "Ingot"})
            self.assertTrue(all(240 <= x <= 510 for x in gaps), (start, gaps)); self.assertGreater(sum(g.ore.values()), 20)

    def test_stays_where_you_put_it(self):
        g = Blocks(); g.at[120] = lambda: (setattr(g, "pos", [4000.0, 0, 0]), setattr(g, "fly", None), setattr(g, "last_end", "pilot took over")); g.at[220] = lambda: setattr(g, "stop", True)
        at = []; g.at[215] = lambda: at.append(g.pos[0]); self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertEqual(at or [4000.0], [4000.0])

    def test_close_up_only_what_faces_us_counts(self):
        ball = [(x, y, z) for x in range(-240, 241, 40) for y in range(-240, 241, 40) for z in range(-240, 241, 40) if 200 ** 2 <= x * x + y * y + z * z <= 240 ** 2]
        near, far = mining.rs.front(ball, [1, 0, 0], 650), mining.rs.front(ball, [1, 0, 0])
        self.assertTrue(near and far); self.assertLess(max(p[0] for p in near), 60)

    def test_all_lasers_on_one_spot(self):               # the user's rule, 2026-12-30
        g = Blocks(); g.at[500] = lambda: setattr(g, "stop", True); held, bad, back, last = {}, [], [], [None]
        start, stop, state = g.c_start_mining, g.c_stop_mining, g.c_get_beam_state
        def c_start(module_id, ball_id, x, y, z):
            if module_id in (1, 2):
                other = [p for m, p in held.items() if m != module_id]
                if other and other[0] != (x, y, z): bad.append((g.t, other[0], (x, y, z)))
                if not other and last[0]: back.append((g.t, last[0] == (x, y, z)))
                held[module_id] = last[0] = (x, y, z)
            return start(module_id, ball_id, x, y, z)
        def c_stop(module_id): held.pop(module_id, None); return stop(module_id)
        def c_state(module_id):                           # the first runs hot at 150 s, then both at 230 s
            return dict(state(module_id), heat={"level": .97 if 150 < g.t < 175 and module_id == 1 or 230 < g.t < 250 and module_id in (1, 2) else .1})
        g.c_start_mining, g.c_stop_mining, g.c_get_beam_state = c_start, c_stop, c_state
        self.run_it(g, {"ball": "1", "name": "Ingot"}); shots = [c for c in g.log if c[0] == "start_mining" and c[1]["module_id"] == 1]
        self.assertEqual(bad, []); self.assertGreater(len(shots), 2); self.assertTrue([ok for t, ok in back if 250 <= t <= 265 and ok] or not [t for t, _ in back if 250 <= t <= 265], back)
        self.assertGreater(sum(g.ore.values()), 100)

    def test_one_laser_that_cannot_reach_does_not_stop_the_other(self):
        g = Blocks(); g.at[500] = lambda: setattr(g, "stop", True); state = g.c_get_beam_state
        g.c_get_beam_state = lambda module_id: dict(state(module_id), **({"hitting": False} if module_id == 2 else {}))
        self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertGreater(sum(g.ore.values()), 100)

    def test_says_why_and_how_long_the_capacitor_rests(self):      # live 2026-12-30: "it actually completely stopped"
        for gain, want in ((.42, "about 7 min. Check that a reactor"), (7.3, "about "), (0, "it isn't charging. Check")):
            m = mining.Miner.__new__(mining.Miner); v = {"capacitor": 184.0, "capacitor_capacity": 612.0}; m.resting(v, 0)
            t = m.resting(dict(v, capacitor=184 + 12 * gain), 12); self.assertIn(want, t); self.assertEqual("reactor" in t, gain < 1, t)

    def fired(self, g, after=0):
        t = []; start = g.c_start_mining
        g.c_start_mining = lambda **a: (t.append(g.t), start(**a))[1]
        return t

    def test_fires_even_when_too_close_and_backs_off_meanwhile(self):      # the user's rule, 2026-12-30
        g = Blocks(); g.pos = [5650.0, 0, 0]; g.at[200] = lambda: setattr(g, "stop", True); t = self.fired(g)
        self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertLess(t[0], 8); self.assertLess(g.pos[0], 5560)

    def test_quick_back_to_the_rock_when_the_npc_is_gone(self):
        g = Blocks(); g.pos = [5400.0, 0, 0]; g.at[100] = lambda: setattr(g, "ships", [{"ball_id": "s", "type_name": "Dowser", "npc": True, "distance": 40000}]); g.rocks["s"] = {"name": "x", "pos": [-40000.0, 0, 0], "left": 0, "r": 1}
        g.at[160] = lambda: g.ships.clear(); g.at[260] = lambda: setattr(g, "stop", True); t = self.fired(g)
        self.run_it(g, {"ball": "1", "name": "Ingot"}); self.assertFalse([x for x in t if 108 < x < 160]); self.assertLess(min(x for x in t if x > 160), 175)

    def test_analyzer_scans_where_the_lasers_cut(self):   # the user's rule: the same section, and along with them when they switch
        g = Blocks(); g.at[400] = lambda: setattr(g, "stop", True); on = [0, 0]; first = {}
        start = g.c_start_mining
        def c_start(module_id, ball_id, x, y, z):
            if module_id == 3:
                cuts = [g.aim[m] for m in (1, 2) if m in g.held]; hit = any(math.dist((x, y, z), c) < 31 for c in cuts); on[0 if hit else 1] += 1; first.setdefault("on", hit)
            return start(module_id, ball_id, x, y, z)
        g.c_start_mining = c_start
        self.run_it(g, {"ball": "1", "name": "Ingot"}); print("analyzer on the cut / elsewhere", on)
        self.assertTrue(first["on"]); self.assertGreater(on[0], 2)

    def test_analysis_counts_every_piece(self):           # live 2026-12-30: the beam scanned a sibling, Mine read its own piece and said 0%
        parts = {"1": {}, "2": {"analyzed": 528, "solid": 1739, "analyzed_share": .304, "materials": [{"type_name": "Greenstone", "voxels": 528, "share": 1}]}, "3": {}}
        seen = []
        x = SimpleNamespace(call=lambda c, **k: dict({"analyzed": 0, "solid": 0, "analyzed_share": 0, "materials": []}, **parts[k["ball_id"]]), memory=SimpleNamespace(scanned=lambda b, a: seen.append(b)))
        m = mining.Miner.__new__(mining.Miner); m.x, m.kin, m.eye = x, {"1", "2", "3"}, {"parts": {}, "last": None}
        had, a = m.analysis("1")
        self.assertEqual((had, seen, m.eye["last"]), ({"Greenstone": 528}, ["2"], "2")); self.assertAlmostEqual(a["share"], 528 / (3 * 1739), 3)
        parts["2"]["materials"][0]["voxels"] = parts["2"]["analyzed"] = 900
        self.assertEqual(m.analysis("1")[0], {"Greenstone": 900})

    def test_slow_harpoon_is_no_reason_to_stop(self):     # one pile in 7 s, orders beyond two are dropped
        g = Game([("1", "Pitch", [6000.0, 0, 0], 400)]); queue = []
        def take(ball_id):
            if len(queue) < 2 and ball_id not in [q[0] for q in queue]: queue.append((ball_id, (queue[-1][1] if queue else g.t) + 7))
            return {}
        real, plain = g.pass_time, g.c_take
        def pass_time(t):
            real(t)
            while queue and queue[0][1] <= g.t:
                b = queue.pop(0)[0]
                if b in g.piles: plain(b)
        g.c_take, g.pass_time = take, pass_time
        why, good = self.run_it(g, {"ball": "1", "name": "Pitch"}); self.assertTrue(good, why); print("slow harpoon", g.ore, why, len(g.piles), "left")

    def test_leaves_a_rock_without_what_craft_needs(self):
        g, got, (why, _) = self.live({"Ingot": {"Nickel"}}, more=True)
        self.assertIn("only 0.0% of what you need", self.logged[0]["end"]); self.assertLess(g.t, 700)          # long before the 900 s the rock would keep it busy
        self.assertLess(self.logged[0]["analyzed"], .6)

    def test_shape_aim_seldom_misses(self):
        g = Blocks(); g.at[900] = lambda: setattr(g, "stop", True); start, met = g.c_start_mining, []
        def c_start(module_id, **a):                      # does it meet rock when fired? Two lasers can be through a thin spot before the next look
            r = start(module_id, **a)
            if module_id < 3: met.append(g.hits[module_id])
            return r
        g.c_start_mining = c_start
        self.run_it(g, {"ball": "1", "name": "Ingot"})
        shots = self.logged[0]["beams"]
        self.assertGreater(len(shots), 5); self.assertTrue(all(b[2] for b in shots), shots); self.assertGreater(sum(met) / len(met), .95, met); self.assertGreater(sum(b[1] for b in shots) / len(shots), .6, shots)
        self.assertGreater(self.logged[0]["shape"][0]["pieces"], self.logged[0]["shape"][-1]["pieces"])

    def test_real_rock_shape(self):
        q = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "shape-spar.json")))
        c = [655, 128, 1553]
        self.assertEqual(len(rs.rock_objects(q, c)), 3)
        p = [v for ps in rs.rock_objects(q, c).values() for v in ps]
        self.assertGreater(len(p), 1000); self.assertLess(max(math.dist(v, c) for v in p), 450)
        self.assertEqual(rs.rock_objects(q, [9000, 0, 0]), {})

    def test_stopping_a_map_keeps_the_half_that_is_there(self):
        g, got = Blocks(), {}
        mem = SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [], map_of=lambda b: [], scanned=lambda b, a: None, set_map=lambda b, m: got.update(m=m))
        g.at[60] = lambda: setattr(g, "stop", True)
        self.assertFalse(self.run_it(g, {"ball": "1", "name": "Ingot", "map": True}, memory=mem)[1]); self.assertGreater(len(got["m"]), 2)

    def test_ore_that_stays_outside(self):
        g = Game([("1", "Pitch", [1600.0, 0, 0], 9000)]); g.jam = True
        self.assertIn("coming aboard", self.run_it(g, {"ball": "1", "name": "Pitch"})[0])

    def test_no_single_container_with_room(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 9000)])
        g.c_list_cargo = lambda: {"items": [], "containers": [{"capacity": 100, "used": 99.5, "free": .5}, {"capacity": 100, "used": 80, "free": .9}]}
        self.assertIn("hold full", self.run_it(g, {"ball": "1", "name": "Pitch"})[0])

    def test_stop_and_dangers_let_go_of_the_beams(self):
        for what, word in ((lambda g: setattr(g, "stop", True), ""), (lambda g: setattr(g, "hurt", 10), "hull"),
                           (lambda g: g.ships.append({"ball_id": 9, "pilot_name": "Joe", "targeting_me": True, "distance": 9e4}), "locking"),
                           (lambda g: setattr(g, "pos", [-90000.0, 0, 0]), "moved away")):
            g = Game([("1", "Pitch", [6000.0, 0, 0], 9000)])
            g.at[60] = lambda g=g, what=what: what(g)
            why, good = self.run_it(g, {"ball": "1", "name": "Pitch"})
            self.assertFalse(good); self.assertIn(word, why); self.assertLess(g.t, 110)

    def test_never_fires_with_a_friend_in_the_line(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 9000)])
        g.at[120] = lambda: setattr(g, "stop", True)
        self.run_it(g, {"ball": "1", "name": "Pitch"}, risk="Our Base")
        self.assertFalse([c for c in g.log if c[0] == "start_mining"]); self.assertTrue(any("HOLDING" in s for s in self.said))

    def test_hostile_on_grid_never_starts(self):
        g = Game([("1", "Pitch", [6000.0, 0, 0], 9000)])
        self.assertIn("hostile", self.run_it(g, {"ball": "1", "name": "Pitch"}, kos="Raider Joe")[0])

    def test_back_to_a_remembered_rock(self):
        g = Game([("55", "Pitch", [250000.0, 0, 0], 100)])
        e = {"id": "a", "name": "Pitch", "pos": [250100.0, 0, 0], "kind": "rock", "live": False, "mix": {}}
        why, good = self.run_it(g, {"mem": "a", "name": "Pitch", "pos": e["pos"]}, memory=SimpleNamespace(ball_of=lambda i: None, of_system=lambda s: [e]))
        self.assertTrue(good, why); self.assertFalse(g.rocks)

    def test_remembered_rock_that_is_gone(self):
        g = Game([])
        why, good = self.run_it(g, {"mem": "a", "name": "Pitch", "pos": [250000.0, 0, 0]})
        self.assertFalse(good); self.assertIn("isn't there", why)

    def test_scanned_rock_without_the_ore_is_passed_over(self):
        m = mining.Miner(SimpleNamespace(), {}); m.families = {"Grist": {"Inkstone"}}
        self.assertFalse(m.fits("Grist", {"Greenstone": .95, "Inkstone": .02}))
        self.assertTrue(m.fits("Grist", {})); self.assertTrue(m.fits("Mire", {"Inkstone": .3}))


if __name__ == "__main__":
    unittest.main()
