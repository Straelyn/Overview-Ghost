"""Scraps that can't cover a job are never named for it: the game would refuse the job. Run: py -m unittest discover tests"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_counts as t
eng = t.eng
METAL, FILL = "Any item carrying: Structural", "Any item carrying: Reinforcement"
METALS, FILLS = ("Iron", "Tetra"), ("Iron", "Tetra", "Magnetite", "Silica", "Feldspar")


class Game:
    """A Plate takes 30 of a metal and 10 of a filler a run. As in the game: a named stack goes to the first input that takes its
    material, an input with a stack named for it uses only that material, and one left unnamed is filled from the rest of the hold."""
    def __init__(self, hold): self.st = {n + 1: list(h) for n, h in enumerate(hold)}; self.started = []

    def items(self): return [{"item_id": i, "type_name": n, "quantity": q, "volume": q} for i, (n, q) in self.st.items()]

    def fill(self, a):
        ids, out, taken = [int(i) for i in a["item_ids"]], [], set()
        for need, kinds in ((30 * a["runs"], METALS), (10 * a["runs"], FILLS)):
            mine = [i for i in ids if self.st[i][0] in set(kinds) - taken]
            if not mine: n = max(kinds, key=lambda k: sum(q for x, q in self.st.values() if x == k)); mine = [i for i, (x, _) in self.st.items() if x == n]
            if len({self.st[i][0] for i in mine}) > 1 or sum(self.st[i][1] for i in mine) < need: return None
            out.append(mine); taken |= {self.st[i][0] for i in mine}
        return out

    def __call__(self, cmd, **a):
        if cmd == "list_modules": return {"modules": [{"module_id": 1, "type_name": "Printer", "online": True}]}
        if cmd == "list_industry": return {"modules": [{"module_id": 1, "job": None}]}
        if cmd == "list_cargo": return {"items": self.items(), "containers": [{"free": 1e6, "capacity": 2e6}]}
        if cmd == "list_recipes":
            inp = lambda n, name, per, kinds: {"name": name, "index": n, "per_run": per, "qualifying_types": [{"type_name": k} for k in kinds], "stacks": [s for s in self.items() if s["type_name"] in kinds]}
            return {"recipes": [dict(t.recipe(1, "Plate", "print", [inp(0, METAL, 30, METALS), inp(1, FILL, 10, FILLS)], [("Plate", 1)]), run_seconds=60)]}
        if cmd in ("preview_recipe", "start_job"):
            got = self.fill(a)
            if not got: return {"code": "game_error", "message": "Not enough to run; short of one run"}
            if cmd == "start_job": self.started.append([sorted({self.st[i][0] for i in g}) for g in got]); return {"started": True}
            return {"inputs": [{"name": n, "draws": [{"item_id": i} for i in g]} for n, g in zip((METAL, FILL), got)],
                    "outputs": [{"type_name": "Plate", "changes": [{"name": "Strength", "amount": f"{sum(g[:1]):+.1f}", "better": True} for g in got]}]}
        return {}


class Scraps(unittest.TestCase):
    def start(self, hold, want=None, runs=3):
        g = Game(hold); E = eng.Engine(g, lambda *m: None); E.wait = lambda s: E.check(); E.load(); E.read_cargo(); E.goal = ("Plate", {})
        if want: E.want_type[1, FILL] = want
        ids = E.pick_for(1, 1, runs, runs); return E.start_job(1, 1, runs, ids), [g.st[int(i)][0] for i in ids], g

    def test_scraps_are_left_out(self):
        """Together the scraps would do for three runs, but no one of them does."""
        for want in (None, "Iron", "Tetra", "Feldspar"):
            r, named, g = self.start([["Iron", 9000], ["Iron", 800], ["Tetra", 40], ["Magnetite", 14], ["Magnetite", 9], ["Silica", 8], ["Feldspar", 2]], want)
            self.assertTrue(r.get("started"), (want, named, r)); self.assertFalse({"Magnetite", "Silica", "Feldspar"} & set(named), want)

    def test_a_filler_that_covers_it_is_still_used(self):
        r, named, g = self.start([["Iron", 9000], ["Feldspar", 500], ["Magnetite", 9]], "Feldspar")
        self.assertTrue(r.get("started"), r); self.assertIn("Feldspar", named); self.assertEqual(g.started, [[["Iron"], ["Feldspar"]]])


if __name__ == "__main__": unittest.main()
