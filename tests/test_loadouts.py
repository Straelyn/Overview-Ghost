"""Weapon loadouts on the made-up ship of test_rearm. No game is called. Run: py -m unittest tests.test_loadouts"""
import os, sys, tempfile, unittest
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H)
import test_rearm as tr
rearm, P = tr.rearm, tr.P
sys.path.insert(0, os.path.dirname(os.path.abspath(rearm.__file__)))
import server as ov


class Loadouts(unittest.TestCase):
    def setUp(t):
        d = tempfile.TemporaryDirectory(); t.addCleanup(d.cleanup); t.into, t.loaded, t.stop = [], [], lambda: False
        t.s = tr.Rearm("test_reasons").four({20: "Railgun", 21: "Railgun", 22: "Slug Rack"})
        def call(c, **a):
            if c == "get_room_ammo": return {"current": {"type_id": 7 if "M-Lens Rack" in [t.s.m[x[0]]["type_name"] for x in t.s.l if x[1] == a["module_id"]] else 8, "type_name": "ammo"}}
            return t.s.call(c, **a)
        t.R = lambda: rearm.Rearm(call, lambda s: None, lambda x: None, lambda: t.stop(), {})
        def reload(x, only): t.loaded.append(x); t.into.append((x, [t.s.m[i]["type_name"] for i in only])); return ""
        for p in (mock.patch.object(ov, "LOADOUT_FILE", os.path.join(d.name, "l.json")), mock.patch.object(ov, "loadouts", {}), mock.patch.object(ov, "rearmer", t.R), mock.patch.object(ov, "torch_busy", lambda: ""),
                  mock.patch.object(ov, "rearm_reload", reload), mock.patch.object(ov.gp, "call", call), mock.patch.object(ov, "jlog", lambda m, *a, **k: t.said.append(m))): p.start(); t.addCleanup(p.stop)
        t.said = []
    def do(t, c, n=""): return ov.loadout_cmd("loadout_" + c, {"name": n})
    def click(t):
        n = ov.loadout_next(ov.loadouts["77"]); ov.switch_loadout(n); return n
    def look(t): return sorted((m["type_name"], rearm.key(m)) for m in t.s.m.values() if m["type_name"] in rearm.GUNS), {(a, b) for a, b in t.s.l}
    def two(t):
        """Mining = four lasers, Mixed = railguns underneath."""
        t.do("save", "Mining"); a = t.look(); R = t.R(); R.run(R.plan("Railgun", "keep", only=[12, 13])); t.do("save", "Mixed"); return a, t.look()

    def test_left_click_goes_back_and_forth(t):
        a, b = t.two(); names = lambda x: [g for g, _ in x[0]]
        for want, name in ((a, "Mining"), (b, "Mixed"), (a, "Mining")):
            t.loaded.clear(); t.assertEqual(t.click(), name); t.assertEqual(t.look()[0], want[0], t.said); t.assertEqual(ov.loadouts["77"]["on"], name); t.assertIn(f"{name} is on", t.said[-1])
            t.assertEqual(t.loaded, [7] if name == "Mining" else [7, 8])
        racks = {y: t.s.m[x]["type_name"] for x, y in t.s.l if "Rack" in t.s.m[x]["type_name"]}; t.assertEqual(racks, {2: "M-Lens Rack", 6: "M-Lens Rack"})
        t.click(); racks = {y: t.s.m[x]["type_name"] for x, y in t.s.l if "Rack" in t.s.m[x]["type_name"]}; t.assertEqual(racks, {2: "M-Lens Rack", 6: "Slug Rack"})
        for room, kind in ((2, "Cutting Laser"), (6, "Railgun")): t.assertEqual([t.s.m[y]["type_name"] for x, y in t.s.l if x == room], [kind] * 2)

    def test_only_what_differs_moves(t):
        t.two(); t.s.did.clear(); t.click(); off = [a["module_id"] for c, a in t.s.did if c == "uninstall_module"]; t.assertEqual(sorted(off), [20, 21])

    def test_pick_moves_nothing_and_left_click_follows_it(t):
        t.two(); t.do("save", "Third"); t.s.did.clear(); r = t.do("pick", "Mining"); t.assertEqual(t.s.did, []); t.assertEqual(r["next"], "Mining"); t.click(); t.assertEqual(ov.loadouts["77"]["on"], "Mining")
        t.assertEqual(ov.loadout_next(ov.loadouts["77"]), ov.loadouts["77"]["last"]); t.assertIn(ov.loadouts["77"]["last"], ("Third", "Mixed"))

    def test_a_fit_never_saved_is_kept(t):
        t.do("save", "Mining"); R = t.R(); R.run(R.plan("Railgun", "keep", only=[12, 13])); before = t.look()[0]; t.do("list"); t.assertIsNone(ov.loadouts["77"]["on"])
        t.click(); t.assertEqual(ov.loadouts["77"]["last"], "Last fit"); t.click(); t.assertEqual(t.look()[0], before)

    def test_reasons_and_nothing_moves(t):
        t.two(); t.s.hold.clear(); t.s.did.clear(); t.click(); t.assertIn("needs 2 Cutting Lasers more", t.said[-1]); t.assertEqual(t.s.did, [])
        t.s.m[10]["active"] = True; t.click(); t.assertIn("firing", t.said[-1]); t.assertEqual(t.s.did, [])
        t.assertEqual(t.do("save", "  ")["code"], "no_name"); t.assertEqual(t.do("pick", "Nope")["code"], "gone")

    def test_stop_and_finish(t):
        a, _ = t.two(); t.stop = lambda: sum(m["type_name"] == "Cutting Laser" for m in t.s.m.values()) > 2; t.click(); t.assertIn("stopped with 1 of 2", t.said[-1]); t.assertIsNone(ov.loadouts["77"]["on"])
        t.stop = lambda: False; ov.switch_loadout("Mining"); t.assertEqual(t.look()[0], a[0])

    def test_a_gun_that_only_moves(t):
        t.do("save", "A"); t.s.m[10]["placement"] = P((0, -4, 0, "up")); t.do("save", "B"); t.assertEqual(t.click(), "A"); t.assertEqual(rearm.key(next(m for m in t.s.m.values() if rearm.key(m)[:2] == (-1, 2) and rearm.key(m)[3] == "up")), (-1, 2, 0, "up")); t.assertEqual(ov.loadouts["77"]["on"], "A")

    def test_hand_loaded_guns_and_an_empty_ship(t):
        t.s.l -= {(1, 2), (1, 6)}; t.s.m[10]["charge"] = {"type_id": 5, "type_name": "M-Lens"}; t.do("save", "Hand"); x = ov.loadouts["77"]["list"][0]; t.assertEqual([r["rack"] for r in x["rooms"]], [None, None]); t.assertIn(5, [g["ammo"] for g in x["guns"]])
        for i in (10, 11, 12, 13): del t.s.m[i]
        t.assertEqual(t.do("save", "None")["code"], "no")

    def test_two_lasers_keep_their_own_lenses(t):
        t.s.l -= {(1, 2), (1, 6)}; t.s.m[10]["charge"] = {"type_id": 5, "type_name": "M-Lens"}; t.s.m[11]["charge"] = {"type_id": 6, "type_name": "Luminalis"}; t.do("save", "Two"); ov.switch_loadout("Two")
        t.assertEqual(t.into, [(5, ["Cutting Laser"]), (6, ["Cutting Laser"])]); t.assertEqual(t.said[-1], "loadout: Two is on")

    def test_each_rack_gets_its_own_ammo(t):
        t.two(); t.click(); t.click(); t.assertEqual(t.into[-2:], [(7, ["M-Lens Rack"]), (8, ["Slug Rack"])])

    def test_delete_and_kept_on_disk(t):
        t.two(); t.do("del", "Mining"); d = ov.json.load(open(ov.LOADOUT_FILE, encoding="utf-8"))["77"]; t.assertEqual([x["name"] for x in d["list"]], ["Mixed"]); t.assertIsNone(d["last"]); t.assertIsNone(ov.loadout_next(d))


if __name__ == "__main__": unittest.main()
