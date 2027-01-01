"""Builds on a big ship, where every look at the game takes seconds: the facilities have to be kept busy all the same. Run: py -m unittest tests.test_busy"""
import importlib.util, os, sys, types, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_counts as t
eng = t.eng
SLOW = {"list_industry": 5, "list_recipes": 7, "list_cargo": 2.5, "start_job": 3, "collect_output": 4, "preview_recipe": 1.5, "list_modules": 2}      # seconds, about as on the user's ship
MATS = ("Iron", "Glass")


class Ship:
    """Ore -> Iron or Glass -> Girder / Lens -> things. Jobs take their time by the same clock the calls do. hold: [(type, amount)], m3 per unit: 1 for ore and things, .01 for materials."""
    FACS = {**{n: "Emergency Processor" for n in (1, 2, 3, 4)}, **{n: "Emergency Printer" for n in (5, 6, 7)}, 8: "Printer", 9: "Assembler", 10: "Assembler"}
    def __init__(self, hold, room=1e6, big=0):
        self.now, self.cap, self.big, self.n, self.st, self.jobs, self.calls, self.busy, self.log = 1000.0, room, big, 0, {}, {m: None for m in self.FACS}, {}, 0.0, []
        for n, q in hold: self.put(n, q)
    def put(self, n, q): self.n += 1; self.st[self.n] = [n, q]
    def m3(self, n): return .01 if n in MATS else .1 if n in ("Girder", "Lens") else self.big if n == "Huge" else 1
    def used(self): return sum(q * self.m3(n) for n, q in self.st.values())
    def items(self): return [{"item_id": i, "type_name": n, "quantity": q, "volume": q * self.m3(n)} for i, (n, q) in self.st.items() if q > 1e-9]
    def recipes(self):
        any_ = lambda w, per: {"name": t.ANY + w, "index": 0, "per_run": per, "per_run_m3": per * .01, "qualifying_types": [{"type_name": w}], "stacks": [s for s in self.items() if s["type_name"] == w]}
        typed = lambda n, q: dict(t.typed(n, q), stacks=[s for s in self.items() if s["type_name"] == n])
        R = [(1, "Ore", "refine", [typed("Ore", 1)], [("Iron", 100)], 1, 25, ("Emergency Processor",)), (2, "Sand", "refine", [typed("Sand", 1)], [("Glass", 100)], 1, 25, ("Emergency Processor",)),
             (3, "Girder", "print", [any_("Iron", 100)], [("Girder", 1)], 10, 20, ("Emergency Printer", "Printer")), (4, "Lens", "print", [any_("Glass", 100)], [("Lens", 1)], 10, 20, ("Emergency Printer", "Printer")),
             (5, "Frame", "print", [typed("Girder", 10)], [("Frame", 1)], 120, 1, ("Assembler",)), (6, "Lamp", "print", [typed("Lens", 10)], [("Lamp", 1)], 120, 1, ("Assembler",)),
             (7, "Mast", "print", [typed("Frame", 1)], [("Mast", 1)], 60, 1, ("Assembler",)), (8, "Huge", "print", [any_("Iron", 100)], [("Huge", 1)], 30, 5, ("Printer",))]
        return [dict(t.recipe(i, n, k, a, o), outputs_per_run=[{"name": x, "per_run": q, "unit": "kg" if k == "refine" else "units"} for x, q in o], run_seconds=s, max_runs=m, facs=f) for i, n, k, a, o, s, m, f in R]
    def state(self, m):
        j = self.jobs[m]
        return j and dict(j, state="ready" if j["end"] <= self.now else "running", seconds_left=max(0, j["end"] - self.now))
    def __call__(self, cmd, **a):
        self.calls[cmd] = self.calls.get(cmd, 0) + 1; self.now += SLOW.get(cmd, 1)
        if cmd == "list_modules": return {"modules": [{"module_id": m, "type_name": f, "online": True} for m, f in self.FACS.items()]}
        if cmd == "list_industry": return {"modules": [{"module_id": m, "job": self.state(m)} for m in self.jobs]}
        if cmd == "list_recipes": return {"recipes": [{k: v for k, v in r.items() if k != "facs"} for r in self.recipes() if a.get("recipe_id") in (None, r["recipe_id"]) and self.FACS[a["module_id"]] in r["facs"]]}
        if cmd == "list_cargo": return {"items": self.items(), "containers": [{"free": self.cap - self.used(), "capacity": self.cap}]}
        r = next((r for r in self.recipes() if r["recipe_id"] == a.get("recipe_id")), None); m = a.get("module_id")
        if cmd == "preview_recipe": return {"outputs": [{"type_name": o["name"], "quantity": o["per_run"] * a["runs"], "changes": []} for o in r["outputs_per_run"]]}
        if cmd == "start_job":
            if self.jobs[m]: return {"code": "busy", "message": "busy"}
            for inp in r["inputs_per_run"]:
                names = {inp["name"]} if inp.get("type_id") else {q["type_name"] for q in inp["qualifying_types"]}; q = inp["per_run"] * a["runs"]
                mine = [x for i, x in self.st.items() if x[0] in names and (str(i) in a["item_ids"] or not a["item_ids"])]
                if sum(x[1] for x in mine) < q - 1e-6: return {"code": "no_run", "message": "these stacks are short"}
                for x in mine: k = min(q, x[1]); x[1] -= k; q -= k
            o = r["outputs_per_run"][0]; s = r["run_seconds"] * a["runs"]; self.busy += s; self.log.append((self.now, r["name"], a["runs"], m))
            self.jobs[m] = {"job_id": len(self.log), "recipe_id": r["recipe_id"], "runs": a["runs"], "end": self.now + s, "makes": [{"type_name": o["name"], "quantity": o["per_run"] * a["runs"]}]}
            return {"started": True, "seconds": s, "runs": a["runs"]}
        if cmd == "collect_output":
            j = self.jobs[m]
            if not j or j["end"] > self.now: return {"code": "not_ready", "message": "still running"}
            x = j["makes"][0]
            if x["quantity"] * self.m3(x["type_name"]) > self.cap - self.used(): return {"code": "refused", "message": "DestinationFull 'required': 50.0"}
            self.put(x["type_name"], x["quantity"]); self.jobs[m] = None
        return {}


def build(ship, queue, mod=eng, minutes=240):
    """Runs a queue on the ship's own clock. Returns how long it took."""
    clock = types.SimpleNamespace(time=lambda: ship.now, sleep=lambda s: None); was, mod.time = mod.time, clock
    try:
        E = mod.Engine(ship, lambda *a: ship.__dict__.setdefault("said", []).append(" ".join(map(str, a)))); E.load(); ids = {r["name"]: i for i, r in E.REC.items()}
        def wait(s): ship.now += s; E.check()
        E.wait = wait; t0 = ship.now; ship.made = E.run_queue([(ids[n], q) for n, q in queue], minutes=minutes, goals=[{} for _ in queue]); return ship.now - t0
    finally: mod.time = was


def old():
    p = os.environ.get("OLD_ENGINE")
    if not p: return None
    s = importlib.util.spec_from_file_location("old_engine", p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
ORES = [("Ore", 400), ("Sand", 400)]


class Busy(unittest.TestCase):
    def run_it(self, hold, queue, **k):
        s = Ship(hold, **k); took = build(s, queue); self.assertEqual(s.made, len(queue), s.said[-5:])
        o = old()
        if o: q = Ship(hold, **k); b = build(q, queue, o); print(f"\n{self.id().split('.')[-1]}: old {b:.0f} s ({q.busy / b:.1f} busy), new {took:.0f} s ({s.busy / took:.1f} busy); looks {q.calls.get('list_industry')} -> {s.calls['list_industry']}, recipe reads {q.calls['list_recipes']} -> {s.calls['list_recipes']}")
        return s, took

    def test_a_queue_fills_the_facilities(self):
        s, took = self.run_it(ORES, [("Frame", 8), ("Lamp", 8)]); self.assertGreater(s.busy / took, 2.5); self.assertLess(s.calls["list_industry"], len(s.log) / 2)      # two Assemblers have most of the work

    def test_lots_of_short_prints(self):
        s, took = self.run_it(ORES, [("Girder", 150), ("Lens", 150), ("Frame", 2)]); self.assertGreater(s.busy / took, 3.3)

    def test_one_that_has_to_wait_does_not_hold_up_the_rest(self):
        s, _ = self.run_it(ORES, [("Frame", 4), ("Mast", 1), ("Lamp", 4)]); first = {n: min(x[0] for x in s.log if x[1] == n) for n in ("Mast", "Sand")}
        self.assertLess(first["Sand"], first["Mast"]); self.assertEqual(sum(x[2] for x in s.log if x[1] == "Frame"), 4)      # the mast may take one: what is in the hold is there to use

    def test_nothing_is_made_twice(self):
        s, _ = self.run_it(ORES, [("Frame", 3), ("Lamp", 5)])
        self.assertEqual({n: sum(x[2] for x in s.log if x[1] == n) for n in ("Frame", "Lamp", "Girder", "Lens", "Ore", "Sand")}, {"Frame": 3, "Lamp": 5, "Girder": 30, "Lens": 50, "Ore": 30, "Sand": 50})

    def test_a_full_hold_still_refines(self):
        """18:04 to 18:41 on 2026-12-31 one printer worked and ten facilities stood still: finished braces had no room."""
        s = Ship([("Sand", 300), ("Girder", 40)], room=420, big=200)
        s.jobs[8] = {"job_id": 99, "recipe_id": 8, "runs": 5, "end": 0, "makes": [{"type_name": "Huge", "quantity": 5}]}      # never fits
        build(s, [("Frame", 4), ("Lamp", 4)]); first = {n: min(x[0] for x in s.log if x[1] == n) for n in ("Frame", "Sand", "Lens")}
        self.assertLess(first["Sand"], first["Frame"] + 100, s.log)      # while the frames are still being made
        self.assertEqual(s.made, 2); self.assertEqual({n: sum(x[2] for x in s.log if x[1] == n) for n in ("Frame", "Lamp", "Lens")}, {"Frame": 4, "Lamp": 4, "Lens": 40})

    def test_collected_by_hand(self):
        s = Ship(ORES); real = s.jobs
        class Hand(Ship):
            def __call__(self, cmd, **a):
                if cmd == "collect_output" and not self.__dict__.get("did") and self.jobs[a["module_id"]]: self.did = True; super().__call__(cmd, **a); return {"code": "no_job", "message": "there is no job"}
                return super().__call__(cmd, **a)
        s = Hand(ORES); build(s, [("Frame", 2)]); self.assertEqual(s.made, 1); self.assertEqual(sum(x[2] for x in s.log if x[1] == "Frame"), 2)

    def test_a_refused_start_asks_the_game(self):
        s = Ship(ORES); real, n = s.__call__, [0]
        class Odd(Ship):
            def __call__(self, cmd, **a):
                if cmd == "start_job" and a["recipe_id"] == 3 and n[0] < 1: n[0] += 1; self.now += 3; return {"code": "not_an_input", "message": "one of these does not fit"}
                return super().__call__(cmd, **a)
        s = Odd(ORES); build(s, [("Frame", 2)]); self.assertEqual(s.made, 1); self.assertEqual(sum(x[2] for x in s.log if x[1] == "Girder"), 20)


if __name__ == "__main__": unittest.main()
