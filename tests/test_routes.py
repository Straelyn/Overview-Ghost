"""Which way the autopilot takes. Run: py -m unittest tests.test_routes"""
import json, math, os, sys, tempfile, unittest
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "routes.py"))))
import routes as R


class Routes(unittest.TestCase):
    def setUp(t): t.f = os.path.join(tempfile.mkdtemp(), "g.json"); t.L = R.Links(t.f); t.at = {}
    def way(t, here, goal, reach=40): return R.find(t.L, here, t.at.get(here), goal, reach, t.at.get)
    def gates(t, *p):
        for a, b in p: t.L.join(a, b)
    def kinds(t, legs): return [(l["kind"][0], l["id"], l["casts"]) for l in legs]

    def test_learns_paths_and_keeps_them(t):
        rows = [{"id": 2, "name": "B", "stargate_jumps": 1}, {"id": 3, "name": "C", "stargate_jumps": 2, "via": ["B"]}, {"id": 4, "name": "D", "stargate_jumps": 3, "via": ["B", "?"]}]
        t.L.learn(1, "A", rows, True); M = R.Links(t.f); t.assertEqual(M.near, {1: {2}, 2: {1, 3}, 3: {2}}); t.assertEqual(M.names[3], "C")
        M.learn(1, "A", [], True); t.assertEqual(M.near[1], set()); t.assertEqual(M.near[2], {3})      # that gate is gone
        M.learn(3, "C", [], False); t.assertEqual(M.near[2], {3})      # only part of the list: nothing is forgotten
    def test_a_broken_file_is_no_trouble(t):
        open(t.f, "w").write("{oops"); t.assertEqual(R.Links(t.f).near, {})
    def test_gates_win_when_they_lead_there(t):
        t.at = {i: (i * 1.0, 0, 0) for i in range(1, 31)}; t.gates(*((i, i + 1) for i in range(1, 30))); t.assertEqual([l["kind"] for l in t.way(1, 30)], ["gate"] * 29)
    def test_straight_cast(t):
        t.at = {1: (0, 0, 0), 2: (100, 0, 0)}; t.assertEqual(t.kinds(t.way(1, 2)), [("c", 2, 3)]); t.assertEqual(t.kinds(t.way(1, 2, 100)), [("c", 2, 1)]); t.assertEqual(t.kinds(t.way(1, 2, 99)), [("c", 2, 2)])
    def test_gates_first_then_the_gap_then_gates(t):
        t.at = {1: (0, 0, 0), 2: (-10, 50, 0), 3: (120, 0, 0), 4: (150, 0, 0), 5: (400, 0, 0)}; t.gates((1, 2), (2, 3), (4, 5))
        t.assertEqual(t.kinds(t.way(1, 5)), [("g", 2, 0), ("g", 3, 0), ("c", 4, 1), ("g", 5, 0)])
    def test_no_long_way_round_to_save_one_cast(t):
        t.at = {1: (0, 0, 0), 99: (70, 0, 0)}; t.at.update({i: (0, 30.0 + i, 0) for i in range(2, 30)}); t.at[30] = (35, 0, 0)
        t.gates(*((i, i + 1) for i in range(1, 30))); t.assertEqual(t.kinds(t.way(1, 99)), [("c", 99, 2)])
    def test_never_worse_than_every_other_way(t):
        """Against trying everything, on small random maps."""
        import itertools, random
        rnd = random.Random(5)
        for _ in range(60):
            t.L = R.Links("none"); n = 6; t.at = {i: tuple(rnd.uniform(0, 150) for _ in range(3)) for i in range(n)}
            t.gates(*[p for p in itertools.combinations(range(n), 2) if rnd.random() < .2])
            if R.by_gates(t.L, 0, 5): continue
            def cost(a, b):
                if b in t.L.near.get(a, ()): return 1
                d = math.dist(t.at[a], t.at[b]); return R.CAST_COST * (1 if d <= 40 else math.ceil(d / (40 * R.MARGIN)))
            best = min(sum(cost(a, b) for a, b in zip((0, *m), (*m, 5))) for k in range(5) for m in itertools.permutations([i for i in range(1, 5) if t.L.near.get(i)], k))
            t.assertEqual(sum(1 if l["kind"] == "gate" else R.CAST_COST * l["casts"] for l in t.way(0, 5)), best)
    def test_from_open_space_and_dead_ends(t):
        t.at = {7: (0, 0, 0), 2: (30, 0, 0)}; t.assertEqual(t.kinds(t.way(7, 2)), [("c", 2, 1)]); t.assertIsNone(t.way(7, 2, 0)); t.assertIsNone(t.way(7, 55)); t.assertIsNone(t.way(8, 2))
    def test_words(t):
        t.L.names = {2: "B", 3: "C", 4: "D", 5: "E"}; t.at = {1: (0, 0, 0), 2: (-10, 50, 0), 3: (120, 0, 0), 4: (200, 0, 0), 5: (400, 0, 0)}; t.gates((1, 2), (2, 3), (4, 5))
        t.assertEqual(R.words(t.way(1, 5)), "2 jumps to C, then cast 80 LY to D (3 casts), then 1 jump to E")
if __name__ == "__main__": unittest.main()
