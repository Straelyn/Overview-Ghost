"""Switch guns on a made-up ship that keeps the game's rules for spots, links and racks. Run: py -m unittest tests.test_rearm"""
import os, sys, unittest
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "rearm.py"))))
import rearm
PORTS = {"Handling Room": [("input", "Supply", 1), ("input", "Fire Control Unit", 1), ("output", "Turret", 2)], "M-Lens Rack": [("output", "Supply", 2)], "Slug Rack": [("output", "Supply", 2)],
         "Fire Control Unit": [("output", "Handling Room", 2), ("input", "Targeting", 1)], "Targeting Computer": [("output", "Targeting", 1)], "Cutting Laser": [("input", "Handling Room", 1)], "Railgun": [("input", "Handling Room", 1)]}
FITS = {("Slug Rack", "Handling Room"), ("M-Lens Rack", "Handling Room"), ("Handling Room", "Cutting Laser"), ("Handling Room", "Railgun"), ("Fire Control Unit", "Handling Room"), ("Targeting Computer", "Fire Control Unit")}
OUTSIDE = ("Cutting Laser", "Railgun")
SPOTS = [(x, y, 0, f) for f, xs in (("up", (-1, 0, 1)), ("down", (-1, 0, 1)), ("x+", (3,)), ("x-", (-3,))) for x in xs for y in range(-6, 7)]


class Ship:
    def __init__(self, fitted, hold, links=(), inside=1, no_off=False, lose_spot=None):
        self.m = {i: {"module_id": i, "type_name": n, "online": True, "active": False, "placement": p} for i, (n, p) in fitted.items()}
        self.hold, self.l, self.inside, self.no_off, self.lose_spot, self.did = dict(hold), {tuple(x) for x in links}, inside, no_off, lose_spot, []
    def used(self, i, way): return [x for x in self.l if x[0 if way == "output" else 1] == i]
    def rows(self, src):
        out = []
        for i, m in self.m.items():
            ps = []
            for way, kind, top in PORTS.get(m["type_name"], []):
                on = [x[1 if way == "output" else 0] for x in self.used(i, way)]
                if way == "input": on = [o for o in on if {"Supply": "Rack", "Fire Control Unit": "Fire Control", "Handling Room": "Handling", "Targeting": "Targeting"}[kind] in self.m[o]["type_name"]]
                ps.append({"direction": way, "kind": kind, "max_links": top, "used": len(on), "linked": [{"module_id": o} for o in on]})
            r = {"module_id": i, "ports": ps}
            if src: r["link_mode"] = "linked" if (src, i) in self.l else "hidden" if (self.m[src]["type_name"], m["type_name"]) not in FITS else "free" if self.free(src, i) else "full"
            out.append(r)
        return out
    def free(self, a, b):
        top = next(t for w, k, t in PORTS[self.m[a]["type_name"]] if w == "output")
        return len(self.used(a, "output")) < top and not [x for x in self.used(b, "input") if self.m[x[0]]["type_name"].split()[-1] == self.m[a]["type_name"].split()[-1]]
    def call(self, c, **a):
        no = {"code": "refused", "message": "no"}
        if c == "list_modules": return {"modules": [dict(m) for m in self.m.values()]}
        if c == "list_cargo": return {"items": [{"item_id": i, "type_name": n, "type_id": hash(n) % 999, "quantity": 1, "container_id": 1} for i, n in self.hold.items()], "containers": [{"container_id": 1, "free": 100.0, "dedicated": False}]}
        if c == "get_ship_state": return {"ship_item_id": 77}
        if c == "list_sections": return {"sections": [{"section_id": 5, "type_id": 1, "name": "Section #1", "root": True}]}
        if c == "list_module_links": return {"modules": self.rows(a.get("source_id"))}
        if c == "list_exterior_spots":
            taken = {rearm.key(m) for m in self.m.values() if (m["placement"] or {}).get("facing")} | {self.lose_spot}
            s = [{"section_id": 5, "x": k[0], "y": k[1], "level": k[2], "facing": k[3], "quarter_turns": 0} for k in SPOTS if k not in taken]; return {"count": len(s), "spots": s[a["offset"]:a["offset"] + 60]}
        if c == "list_fit_spots": return {"spots": [{"section_id": 5, "x": 0, "y": 0, "level": 0, "rotation": 0}] if self.inside else []}
        self.did.append((c, a))
        if c == "uninstall_module":
            i = a["module_id"]; n = self.m[i]["type_name"]
            if self.no_off: return no
            self.inside += n not in OUTSIDE; del self.m[i]; self.hold[i] = n; self.l = {x for x in self.l if i not in x}; return {}
        if c in ("install_module", "install_exterior_module"):
            i = a["item_id"]; n = self.hold.pop(i); self.inside -= n not in OUTSIDE
            self.m[i] = {"module_id": i, "type_name": n, "online": False, "active": False, "placement": {k: v for k, v in a.items() if k != "item_id"}}; return {}
        if c == "set_module_online": self.m[a["module_id"]]["online"] = True; return {}
        if c == "link_modules":
            s, t = a["source_id"], a["target_id"]
            if a.get("swap_off"): self.l.discard((a["swap_off"], t))
            if (self.m[s]["type_name"], self.m[t]["type_name"]) not in FITS: return no
            if not self.free(s, t): return {"code": "full", "message": "full"}
            self.l.add((s, t)); return {}
        if c == "unlink_modules": self.l.discard((a["source_id"], a["target_id"])); return {}
        return {}


P = lambda k: {"section_id": 5, "x": k[0], "y": k[1], "level": k[2], "facing": k[3], "quarter_turns": 0}
def miner(hold=None, **kw):
    """Rack 1 -> room 2 (Fire Control 3) -> lasers 10 left, 11 right."""
    return Ship({1: ("M-Lens Rack", {"section_id": 5}), 2: ("Handling Room", {"section_id": 5}), 3: ("Fire Control Unit", {"section_id": 5}), 4: ("Targeting Computer", {"section_id": 5}), 10: ("Cutting Laser", P((3, 2, 0, "x+"))), 11: ("Cutting Laser", P((-3, 2, 0, "x-")))},
                hold or {20: "Railgun", 21: "Railgun", 22: "Slug Rack", 23: "Railgun Slug"}, [(1, 2), (2, 10), (2, 11), *kw.pop("fc", [(3, 2)])], **kw)


class Rearm(unittest.TestCase):
    def go(t, ship, to="Railgun", layout="leftright", mem=None, stop=lambda: False):
        R = rearm.Rearm(ship.call, lambda s: None, lambda x: None, stop, mem if mem is not None else {}); p = R.plan(to, layout); t.assertEqual(ship.did and [c for c, _ in ship.did if c != "x"], ship.did and [c for c, _ in ship.did]); loaded = []
        return p, R.run(p, reload=lambda x: loaded.append(x) or "reloaded"), loaded
    def at(t, ship, n): return sorted(rearm.key(m)[3] for m in ship.m.values() if m["type_name"] == n)

    def test_left_and_right_with_everything_linked(t):
        s = miner(); p, said, loaded = t.go(s); t.assertEqual(t.at(s, "Railgun"), ["x+", "x-"]); t.assertEqual(t.at(s, "Cutting Laser"), [])
        t.assertTrue({(22, 2), (2, 20), (2, 21), (3, 2), (4, 3)} <= s.l, s.l); t.assertNotIn((1, 2), s.l); t.assertTrue(all(m["online"] for m in s.m.values())); t.assertEqual(len(loaded), 1); t.assertIn("2 Railguns on", said)
        t.assertEqual({rearm.key(s.m[g])[1] for g in (20, 21)}, {2})      # right where the lasers were

    def test_the_plan_changes_nothing(t):
        s = miner(); rearm.Rearm(s.call, lambda x: None, print).plan("Railgun", "updown"); t.assertEqual(s.did, [])

    def test_top_and_bottom_face_each_other(t):
        s = miner(); t.go(s, layout="updown"); a, b = (rearm.key(s.m[g]) for g in (20, 21)); t.assertEqual({a[3], b[3]}, {"up", "down"}); t.assertEqual(a[:2], b[:2])

    def test_one_side_keeps_them_apart(t):
        s = miner(); t.go(s, layout="same"); a, b = (rearm.key(s.m[g]) for g in (20, 21)); t.assertEqual(a[3], b[3]); t.assertGreaterEqual(abs(a[1] - b[1]) * 2, 6)

    def test_and_back_again_as_before(t):
        s, mem = miner(), {}; was = {rearm.key(s.m[i]) for i in (10, 11)}; t.go(s, layout="updown", mem=mem); s.hold[30] = "M-Lens"; t.go(s, "Cutting Laser", "before", mem)
        t.assertEqual({rearm.key(m) for m in s.m.values() if m["type_name"] == "Cutting Laser"}, was); t.assertIn((1, 2), s.l); t.assertNotIn((22, 2), s.l); t.assertEqual(t.at(s, "Railgun"), [])

    def test_no_room_for_the_rack_takes_the_old_one_out(t):
        s = miner(inside=0); t.go(s); t.assertIn((22, 2), s.l); t.assertEqual(s.hold.get(1), "M-Lens Rack")

    def test_no_rack_aboard(t):
        s = miner({20: "Railgun", 21: "Railgun"}); p, said, _ = t.go(s); t.assertIn("loaded by hand", " ".join(p["notes"])); t.assertNotIn((1, 2), s.l); t.assertIn("no Slug Rack aboard", said)

    def test_fire_control_is_linked_when_it_was_not(t):
        s = miner(fc=[]); t.go(s); t.assertIn((3, 2), s.l)

    def test_fewer_guns_than_lasers(t):
        s = miner({20: "Railgun", 22: "Slug Rack"}); p, said, _ = t.go(s); t.assertEqual(t.at(s, "Cutting Laser"), []); t.assertEqual(len(t.at(s, "Railgun")), 1); t.assertIn("no Railgun Slug", said)

    def test_more_guns_than_places(t):
        s = miner({i: "Railgun" for i in range(20, 25)}); p, *_ = t.go(s); t.assertEqual(len(t.at(s, "Railgun")), 2); t.assertIn("3 more stay", " ".join(p["notes"]))

    def test_a_laser_that_wont_come_off(t):
        s = miner(no_off=True); _, said, _ = t.go(s); t.assertIn("stopped with 0 of 2", said); t.assertEqual(len(t.at(s, "Cutting Laser")), 2)

    def test_stop_between_two_guns(t):
        s = miner(); _, said, _ = t.go(s, stop=lambda: any(m["type_name"] == "Railgun" for m in s.m.values())); t.assertIn("stopped with 1 of 2", said)

    def test_reasons(t):
        R = lambda s: rearm.Rearm(s.call, lambda x: None, print)
        for s, a, w in ((miner({1: "x"}), ("Railgun", "same"), "no Railgun"), (miner(), ("Railgun", "before"), "don't know where"), (miner(), ("Gun", "same"), "pick")):
            with t.assertRaisesRegex(rearm.No, w): R(s).plan(*a)
        s = miner(); s.m[10]["active"] = True
        with t.assertRaisesRegex(rearm.No, "firing"): R(s).plan("Railgun", "same")
        s = miner(); r = R(s); p = r.plan("Railgun", "same"); del s.m[10]
        with t.assertRaisesRegex(rearm.No, "changed"): r.run(p)


if __name__ == "__main__": unittest.main()
