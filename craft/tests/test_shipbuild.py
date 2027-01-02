"""The bot against a pretend ship, with the real crafting engine. Run: py -m unittest discover tests"""
import copy, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import blueprint as B, shipbuild as SB, engine
LINK = ("s0.98357_1.99409~j0.5.1.3.0~m1.95319.-2.2.-4.0.1.0_1.95324.-2.1.-4.0.1.0_1.95324.-2.1.-1.0.1.0_1.98308.-3.2.3.0.3.0_0.95318.-1.1.-2.0.1.0_0.95323.0.1.0.0.1.0_1.98692.0.2.6.0.0.0.1_0.98838.1.2.-5.0.1.0")
PLATE, ORE = 98214, 96701
class Game:
    def __init__(s, **kw):
        s.kw = kw; s.ship = 7; s.n = 1000000100; s.log = []; s.jobs = {1: None, 2: None, 3: None}; s.cans = []; s.cargo = {PLATE: 5000}; s.items = {}; s.mods = []; s.hand = kw.get("hand", True); s.where = {}; s.away = None; s.hops = 0
        s.sec = {50: {"type": 97302, "free": [1, 3, 4, 7], "j": {}}}; s.links = {}
        s.rec = {}; types = {98357: "sections", 99409: "sections", 95319: 0, 95324: 0, 98308: 0, 95318: 0, 95323: 0, 98692: 0, 98838: 0}
        for i, t in enumerate(types):
            s.rec[200 + i] = (t, (B.DATA["sections"] if types[t] else B.DATA["modules"])[str(t)]["name"])
    def name(s, t): return next((n for a, n in s.rec.values() if a == t), "Structural Plate")
    def no(s, why, **d): return {"code": "game_error", "message": why, "detail": {"reason": why, **d}}
    def call(s, c, **a):
        s.log.append(c); return getattr(s, "do_" + c)(**a)
    def do_get_ship_state(s): return {"ship_item_id": s.ship}
    def outside(s): return s.kw.get("base_out", 1) + sum("facing" in m["placement"] for m in s.mods)
    def do_list_sections(s): return {"exterior_limit": 15, "exterior_modules": s.outside(), "sections": [{"section_id": i, "name": f"Section #{k}", "type_id": x["type"], "root": i == 50, "free_connectors": x["free"], "joints": [{"connector": c, "section_id": o, "their_connector": oc} for c, (o, oc) in x["j"].items()]} for k, (i, x) in enumerate(s.sec.items())]}
    def do_list_modules(s):
        fac = [{"module_id": i, "type_name": "Assembler" if i < 3 else "Emergency Printer", "type_id": 98511, "online": True, "placement": {"section_id": 50, "x": i, "y": 0, "level": 0}} for i in s.jobs] if s.ship in (7, 9) else []
        return {"modules": fac + s.mods}
    def do_list_recipes(s, module_id, **_):
        return {"recipes": [{"recipe_id": r, "name": n, "kind": "print", "max_runs": 1, "run_seconds": 1, "runs_covered": 1, "outputs_per_run": [{"index": 0, "name": n, "type_id": t, "per_run": 1, "unit": "units"}],
                "inputs_per_run": [{"index": 0, "name": "Structural Plate", "type_id": PLATE, "per_run": 10, "unit": "units", "you_have": s.cargo.get(PLATE, 0)}]} for r, (t, n) in s.rec.items()]}
    def do_list_cargo(s):
        return {"items": [{"item_id": 900, "type_id": PLATE, "type_name": "Structural Plate", "quantity": s.cargo[PLATE], "volume": 1, "container_id": 1}] + [{"item_id": i, "type_id": t, "type_name": s.name(t), "quantity": 1, "volume": 1, "container_id": s.where.get(i, 1)} for i, t in s.items.items()],
                "containers": [{"container_id": 1, "free": 200, "capacity": 349.8, "used": 149.8, "dedicated": False}] + [{"container_id": m["module_id"], "free": 300, "dedicated": False} for m in s.mods if m["type_id"] == 98308]}
    def do_move_to_container(s, item_id, container_id): s.where[item_id] = container_id; return {"moved": 1}
    def do_list_ships(s): return {"ships": s.kw.get("ships", [])}
    def do_list_nearby(s, **_): return {"objects": [{"item_id": i, "ball_id": str(i), "type_name": "Assembly"} for i in ([8] if s.ship == 7 and s.away else [7] if s.ship == 8 else [])]}
    def do_board_ship(s, ball_id):
        s.hops += 1
        if s.hops % 3 == 0: return s.no("PerformSessionChangeInProgress")
        home = (s.sec, s.mods, s.items); s.sec, s.mods, s.items = s.away; s.away = home; s.ship = ball_id; return {"settled": True}
    def do_list_industry(s):
        return {"modules": [{"module_id": m, "name": "x", "kind": "printer", "online": True, "job": copy.deepcopy(j)} for m, j in s.jobs.items()]}
    def do_preview_recipe(s, **a): return {"inputs": [], "outputs": [], "runs": 1}
    def do_start_job(s, module_id, recipe_id, runs=1, **_):
        if s.jobs[module_id]: return s.no("busy")
        t, n = s.rec[recipe_id]; s.cargo[PLATE] -= 10; s.n += 1; s.made = getattr(s, "made", {}); s.made[t] = s.made.get(t, 0) + 1
        s.jobs[module_id] = {"job_id": s.n, "state": "ready", "recipe": n, "recipe_id": recipe_id, "runs": 1, "seconds_left": 0, "makes": [{"type_id": t, "type_name": n, "quantity": 1}]}
        return {"started": True, "runs": 1, "seconds": 0, "job_id": s.n, "outputs": [{"type_name": n, "quantity": 1}]}
    def do_collect_output(s, module_id):
        j = s.jobs[module_id]; t = j["makes"][0]["type_id"]
        if str(t) in B.DATA["sections"]: return s.no("deliver_only")
        if t == 98308: raise AssertionError("tried to collect a Cargo Hold")
        s.jobs[module_id] = None; s.n += 1; s.items[s.n] = t; return {"collected": True}
    def do_jettison_industry_items(s, **a): raise AssertionError("the bot put a Cargo Hold in a can")
    def do_jettison(s, **a): raise AssertionError("the bot threw cargo away")
    def do_list_deliver_ports(s, module_id):
        if s.kw.get("nofit"): return {"ports": []}
        return {"ports": [{"port": [i, c], "fits": [{"item_connector": k, "rotation": g} for k in range(1, 7) for g in (0, 90, 180, 270)]} for i, x in s.sec.items() for c in x["free"]]}
    def do_deliver_section(s, module_id, port, item_connector, rotation):
        i, c = port; t = s.jobs[module_id]["makes"][0]["type_id"]; s.n += 1; free = [k for k in B.DATA["sections"][str(t)]["connectors"] if k != item_connector]
        s.sec[i]["free"].remove(c); s.sec[i]["j"][c] = (s.n, item_connector); s.sec[s.n] = {"type": t, "free": free, "j": {item_connector: (i, c)}}; s.jobs[module_id] = None; s.turns = getattr(s, "turns", []) + [(t, i, c, item_connector, rotation)]
        return s.no("timeout") if s.kw.get("lost") else {"delivered": True}
    def do_list_fit_spots(s, item_id, section_id, offset=0, tipped=False): return {"spots": s.kw.get("fit", [])[offset:offset + 60]}
    def do_move_module(s, module_id, section_id, **a):
        m = next(m for m in s.mods if m["module_id"] == module_id); want = s.kw.get("fit")
        if want is not None and a not in want: return s.no("The module does not fit there: pick a spot from list_fit_spots")
        assert module_id not in [s.where.get(i) for i in s.items], "moved a hold with cargo in it"; m["placement"] = {"section_id": section_id, **a}; return {"issued": True}
    def do_list_exterior_spots(s, item_id, section_id, offset=0):
        if s.items.get(item_id) in s.kw.get("moved", {}): return {"spots": s.kw["moved"][s.items[item_id]][offset:offset + 60]}
        return s.port_spots(section_id)
    def port_spots(s, section_id): return {"spots": [{"section_id": section_id, "x": 0, "y": 6, "level": 2, "facing": "port", "quarter_turns": 0}]}
    def put(s, iid, sec, a):
        t = s.items.get(iid)
        if "facing" in a and s.outside() - (s.kw.get("base_out", 1) if s.ship == 8 else 0) >= 15: return s.no("exterior_ceiling")
        if s.kw.get("stubborn") == t: return s.no("no_fit")
        ok = s.kw.get("moved", {}).get(t)
        if ok is not None and a not in ok: return s.no("That is not a free anchor for this module: see list_exterior_spots")
        del s.items[iid]; s.n += 1; s.mods.append({"module_id": s.n, "type_id": t, "type_name": s.name(t), "online": True, "placement": {"section_id": sec, **a}}); return {"fitted": False, "pending": True}
    def do_install_module(s, item_id, section_id, **a): return s.put(item_id, section_id, a)
    def do_install_exterior_module(s, item_id, section_id, **a): return s.put(item_id, section_id, a)
    def do_list_module_links(s, **_):
        pod = next((m["module_id"] for m in s.mods if m["type_id"] == 95323), None); h = next((m["module_id"] for m in s.mods if m["type_id"] == 98838), None)
        return {"modules": [{"module_id": h, "name": "Hatch", "ports": [{"linked": [{"module_id": s.links.get(h, 1 if s.kw.get("wrong_link") else pod)}]}]}] if h else []}
    def do_unlink_modules(s, source_id, target_id): s.links[source_id] = None; return {}
    def do_link_modules(s, source_id, target_id): s.links[source_id] = target_id; return {}
    def do_detach_section(s, section_id, connector_id, confirm):
        go, line = [section_id], [section_id]
        for n in line:
            for c, (o, _) in s.sec[n]["j"].items():
                if not (n == section_id and c == connector_id) and o not in line: line.append(o)
        if s.kw.get("greedy"): line = line + [50]
        if not confirm: return s.no("confirm_needed", sections_leaving=[{"section_id": i} for i in line], modules_leaving=[], links_cut=0)
        gone = [m for m in s.mods if m["placement"]["section_id"] in line]; ids = {m["module_id"] for m in gone}
        s.away = ({i: s.sec.pop(i) for i in line}, gone, {i: t for i, t in s.items.items() if s.where.get(i) in ids})
        s.mods = [m for m in s.mods if m not in gone]; s.items = {i: t for i, t in s.items.items() if i not in s.away[2]}; return {"detached": True}
    def equip(s):      # the pilot comes back and equips the Cargo Hold that waits in a machine
        for m, j in s.jobs.items():
            if s.hand and j and j["makes"][0]["type_id"] == 98308 and 99409 in [x["type"] for x in s.sec.values()]:
                s.jobs[m] = None; s.n += 1; s.mods.append({"module_id": s.n, "type_id": 98308, "type_name": "Cargo Hold", "online": True, "placement": {"section_id": next(i for i, x in s.sec.items() if x["type"] == 99409), "x": 0, "y": 0, "level": 0}}); return True
    def nap(s, t):
        s.naps = getattr(s, "naps", 0) + 1
        if s.naps > 3000: raise AssertionError("waits for ever")
class Bot(unittest.TestCase):
    def setUp(s):
        s.d = tempfile.mkdtemp(); s.said = []; s.w = engine.Engine.wait; engine.Engine.wait = lambda e, t: (e.check(), s.g.nap(t))[0]
    def tearDown(s): engine.Engine.wait = s.w
    def bot(s, g, **p):
        s.g = g; b = B.parse(LINK); o, m, _, bad = B.steps(b); s.assertEqual(bad, [])
        plan = {"name": "T", "sections": o, "modules": m, "stop": [], "place": {"section_id": 50, "connector_id": 7, "item_connector": 3, "rotation": 90}, **p}
        b = SB.Builder(plan, os.path.join(s.d, "s.json"), call=g.call, say=s.said.append, nap=g.nap, skip=getattr(s, 'skip', False), joints=os.path.join(s.d, "j.json"), holds=p.get('holds'))
        real = b.build
        def build():      # build, the pilot equips the hold, and once more when something waited for that hold
            real()
            if g.equip() and b.waiting(): real()
        b.build = build; b.only_build = real; return b
    def test_whole_ship(s):
        g = Game(); b = s.bot(g); b.build()
        s.assertEqual([x[:5] for x in g.turns], [(98357, 50, 7, 3, 90), (99409, b.nodes[0], 5, 3, 0)]); s.assertEqual(b.todo(), []); s.assertEqual(len(g.sec), 3)
        s.assertEqual(g.made, {98357: 1, 99409: 1, 95319: 1, 95324: 2, 98308: 1, 95318: 1, 95323: 1, 98692: 1, 98838: 1}); s.assertEqual(g.items, {})
        pod = next(m for m in g.mods if m["type_id"] == 95323); s.assertEqual(pod["placement"], {"section_id": b.nodes[0], "x": 0, "y": 0, "level": 1, "rotation": 90, "tip_x": 0, "tip_y": 0})
        b.detach(False); s.assertEqual(len(g.sec), 3); b.detach(True); s.assertEqual(list(g.sec), [50])
    def test_build_never_detaches(s):
        g = Game(); b = s.bot(g); real = g.do_detach_section; calls = []; g.do_detach_section = lambda **a: (calls.append(a["confirm"]), real(**a))[1]; b.build(); s.assertEqual(calls, [False])
    def test_stop_and_go_on(s):
        last = 0
        for at in range(1, 400):
            s.setUp(); g = Game(); b = s.bot(g); n = [0]; real = g.call
            def call(c, **a):
                n[0] += 1
                if n[0] == at: raise KeyboardInterrupt
                return real(c, **a)
            b.raw = call
            try: b.build()
            except KeyboardInterrupt: last = at
            else: break
            s.bot(g).build() if s.bot(g).todo() or len(g.sec) < 3 else None
            s.assertEqual(len(g.sec), 3, at); s.assertEqual(s.bot(g).todo(), [], at); s.assertEqual(g.made, {98357: 1, 99409: 1, 95319: 1, 95324: 2, 98308: 1, 95318: 1, 95323: 1, 98692: 1, 98838: 1}, at); engine.Engine.wait = s.w
        s.assertGreater(last, 60); print('stopped at every one of', last, 'steps')
    def test_lost_reply(s): g = Game(lost=True); b = s.bot(g); b.build(); s.assertEqual(len(g.turns), 2)
    def halt(s, g, word, go=lambda b: b.build(), **p):
        b = s.bot(g, **p)
        with s.assertRaises(SB.Halt) as e: go(b)
        s.assertIn(word, str(e.exception)); return b
    def test_refusals(s):
        g = Game(nofit=True); s.halt(g, "does not fit"); s.assertEqual(len(g.sec), 1)
        s.setUp(); s.halt(Game(), "open problems", stop=["x"]); s.setUp(); g = Game(); g.sec[50]["free"] = [1]; s.halt(g, "taken")
        s.setUp(); g = Game(); g.do_start_job(1, 200); s.halt(g, "of your own"); s.setUp(); s.halt(Game(stubborn=95318), "not fitted: Emergency Generator")
    def test_other_ship(s): g = Game(); s.bot(g).build(); g.ship = 8; g.sec = {77: {"type": 97302, "free": [1], "j": {}}}; s.halt(g, "another ship", lambda b: b.detach(True)); s.assertEqual(len(g.sec), 1)
    def test_cut_takes_too_much(s): g = Game(); s.bot(g).build(); g.kw["greedy"] = True; s.halt(g, "not part of the new ship", lambda b: b.detach(True)); s.assertEqual(len(g.sec), 3)
    def test_no_cut_unfinished(s): g = Game(); s.bot(g).build(); g.mods.pop(); s.halt(g, "not fitted yet", lambda b: b.detach(True)); s.assertEqual(len(g.sec), 3)
    def test_wrong_link(s): g = Game(wrong_link=True); g.do_list_modules0 = None; s.bot(g).build(); h = next(m["module_id"] for m in g.mods if m["type_id"] == 98838); s.assertIn(h, g.links)
    def gun_ship(s, **kw):      # 2 more outside modules (Railgun) than the joined ships may carry
        g = Game(base_out=13, **kw); g.rec[290] = (98686, "Railgun"); b = s.bot(g)
        b.P["modules"] += [{"node": 0, "type_id": 98686, "name": "Railgun", "x": x, "y": 1, "level": 2, "facing": "up", "quarter_turns": 0} for x in (1, 3)]; return g, b
    def test_guns_wait_in_the_new_hold(s):
        g, b = s.gun_ship(); b.outline(); s.assertTrue(any('fitted after the cut: 2 x Railgun' in x for x in s.said), s.said); s.assertIn('0 of 10 modules fitted', s.said[0]); b.build(); hold = next(m["module_id"] for m in g.mods if m["type_id"] == 98308)
        s.assertEqual([g.where[i] for i, t in g.items.items() if t == 98686], [hold, hold]); s.assertEqual(g.outside(), 15); s.assertIn(98838, [m["type_id"] for m in g.mods])
        b.detach(True); s.assertEqual((b.S["new_ship"], list(g.items)), (8, [])); b.finish(True)
        s.assertEqual(g.ship, 7); s.assertEqual(sum(m["type_id"] == 98686 for m in g.away[1]), 2); s.assertEqual(g.away[2], {}); s.assertEqual(g.made[98686], 2)
    def test_no_cut_with_guns_elsewhere(s): g, b = s.gun_ship(); b.build(); g.where.clear(); s.assertRaises(SB.Halt, b.detach, True); s.assertEqual(len(g.sec), 3)
    def test_no_hop_with_company(s): g, b = s.gun_ship(); b.build(); b.detach(True); g.kw["ships"] = [{"pilot_name": "X"}]; s.assertRaises(SB.Halt, b.finish, True); s.assertEqual((g.ship, g.hops), (7, 0))
    def test_always_comes_back(s): g, b = s.gun_ship(); b.build(); b.detach(True); g.kw["stubborn"] = 98686; s.assertRaises(SB.Halt, b.finish, True); s.assertEqual(g.ship, 7)
    def test_no_room_for_a_hatch(s): g = Game(base_out=15); s.halt(g, "not even for the new ship's Hatch"); s.assertEqual(len(g.sec), 1)
    def test_skip_makes_what_it_can(s):      # 10 plates each: 2 Sections + the three that matter + 2 more
        s.skip = True; g = Game(); g.cargo[PLATE] = 70; b = s.bot(g); b.build(); made = {m["type_id"] for m in g.mods}
        s.assertEqual(len(g.sec), 3); s.assertTrue({95323, 98838, 95318} <= made, made); s.assertEqual((len(g.mods), g.cargo[PLATE]), (5, 0))
        s.assertTrue(any("except for" in x for x in s.said)); b.detach(True); s.assertEqual(list(g.sec), [50])
    def test_skip_with_enough_skips_nothing(s): s.skip = True; g = Game(); b = s.bot(g); b.build(); s.assertEqual(b.todo(), []); s.assertFalse([x for x in s.said if "SKIPPED" in x])
    def test_skip_when_stock_goes_missing(s):      # somebody takes the plates after the plan was made
        s.skip = True; g = Game(); g.cargo[PLATE] = 110; b = s.bot(g); real = b.affordable
        def then_gone(E, q): out = real(E, q); g.cargo[PLATE] = min(g.cargo[PLATE], 60) if len(g.sec) == 3 else g.cargo[PLATE]; return out
        b.affordable = then_gone; b.build(); s.assertEqual(g.cargo[PLATE], 0); s.assertEqual(g.items, {})
    def test_skip_never_cuts_without_pod(s): s.skip = True; g = Game(); g.cargo[PLATE] = 20; b = s.bot(g); b.build(); s.assertRaises(SB.Halt, b.detach, True); s.assertEqual(len(g.sec), 3)
    def test_skip_second_section(s): s.skip = True; g = Game(); g.cargo[PLATE] = 10; b = s.bot(g); b.build(); s.assertEqual(len(g.sec), 2)
    def test_unanswered_reads(s):      # every 4th cargo or machine read comes back without an answer, or once as an empty hold
        s.skip = True; g = Game(); b = s.bot(g); real, n = g.call, [0]
        def call(c, **a):
            if c in ("list_cargo", "list_industry", "list_modules"):
                n[0] += 1
                if n[0] % 4 == 0: return {"code": "error", "message": "no answer", "detail": {}}
                if c == "list_cargo" and n[0] % 9 == 0: return {**real(c), "items": []}
            return real(c, **a)
        b.raw = call; b.build(); s.assertEqual(b.todo(), []); s.assertFalse([x for x in s.said if "SKIPPED" in x]); s.assertEqual((g.made[98357], g.made[99409]), (1, 1))
    def test_only(s):
        s.skip = True; g = Game(); b = s.bot(g); want = {"Command Pod", "Hatch", "Emergency Generator"}; b.passed = {m["name"] for m in b.P["modules"]} - want; b.build()
        s.assertEqual({m["type_name"] for m in g.mods}, want); s.assertEqual(sum(g.made.values()), 5)
    def spare(s, n, **kw):
        g = Game(**kw); g.hand = False
        for k in range(n): g.mods.append({"module_id": 70 + k, "type_id": 98308, "type_name": "Cargo Hold", "online": True, "placement": {"section_id": 50, "x": k, "y": 9, "level": 0}})
        return g
    def test_spare_hold_instead_of_a_can(s):
        g = s.spare(2); g.items[5] = 95318; g.where[5] = 70; b = s.bot(g); b.build()      # the first one has something in it
        s.assertEqual([m["placement"]["section_id"] for m in g.mods if m["type_id"] == 98308], [50, b.nodes[1]]); s.assertNotIn(98308, g.made); s.assertEqual(b.todo(), [])
    def test_spare_hold_same_place_other_turn(s):
        g = s.spare(1); b = s.bot(g); m = next(m for m in b.P["modules"] if m.get("by_hand")); m.update(x=-3, y=3, level=2, rotation=270)
        spot = lambda x, y, r: {"x": x, "y": y, "level": 2, "rotation": r, "tip_x": 0, "tip_y": 0}; g.kw["fit"] = [spot(3, 0, 90), spot(2, 0, 90), spot(-3, -2, 0)]; b.build()
        h = next(m for m in g.mods if m["type_id"] == 98308)["placement"]; s.assertEqual((h["x"], h["y"], h["rotation"]), (2, 0, 90)); s.assertFalse([x for x in s.said if "nearest" in x])
    def test_own_cargo_comes_back(s):
        g = s.spare(1); b = s.bot(g); b.build(); g.items[9] = 95318; g.where[9] = 70; b.detach(False); s.assertEqual(g.where[9], 70); b.detach(True)
        s.assertEqual((g.where[9], list(g.items), list(g.sec)), (1, [9], [50]))
    def test_no_cut_when_cargo_cannot_come_back(s): g = s.spare(1); b = s.bot(g); b.build(); g.items[9] = 95318; g.where[9] = 70; g.do_move_to_container = lambda **a: g.no("full"); s.assertRaises(SB.Halt, b.detach, True); s.assertEqual(len(g.sec), 3)
    def up(s, x, y, q=1, f="up"): return {"x": x, "y": y, "level": 2, "facing": f, "quarter_turns": q}
    def test_hatch_one_cell_over(s):
        g = Game(moved={98838: [s.up(-2, -4), s.up(1, -4), s.up(1, -3, 3), s.up(1, -5, 0, "x+")]}); b = s.bot(g); next(m for m in b.P["modules"] if m["name"] == "Hatch").update(s.up(1, -5)); b.build()
        s.assertEqual([m["placement"]["y"] for m in g.mods if m["type_id"] == 98838], [-4]); s.assertEqual(g.made[98838], 1); s.assertEqual(s.bot_again(g, b).todo(), []); b.detach(True); s.assertEqual(list(g.sec), [50])
    def bot_again(s, g, b): return SB.Builder(b.P, b.file, call=g.call, say=s.said.append, nap=g.nap, joints=b.joints)
    def test_never_on_another_side(s): g = Game(moved={98838: [s.up(1, -5, 0, "x+")]}); s.skip = True; b = s.bot(g); b.build(); s.assertEqual([m["name"] for m in b.todo()], ["Hatch"])
    def test_spot_rules(s):
        from spots import nearest
        a = dict(x=0, y=0, level=0, rotation=270, tip_x=0, tip_y=0); flip = dict(a, rotation=90, x=1, y=-1); far = dict(a, x=3)
        s.assertEqual(nearest([2, 1, 2], a, [far, flip], keep_turn=True)[0], far)                                  # an engine never turns round
        s.assertEqual(nearest([1, 1, 1], a, [dict(a, x=1), dict(a, x=2)], taken={(1, 0, 0)})[0]["x"], 2)          # leaves planned places alone
        s.assertIsNone(nearest([1, 1, 1], a, []))
    def test_hold_stays_in_the_machine(s):
        g = Game(); b = s.bot(g); b.only_build(); s.assertEqual([j["makes"][0]["type_id"] for j in g.jobs.values() if j], [98308]); s.assertEqual([m["name"] for m in b.todo()], ["Cargo Hold"])
        s.assertTrue(any("waits in" in x for x in s.said)); s.assertRaises(SB.Halt, b.detach, True); s.assertEqual(len(g.sec), 3)
        b.only_build(); s.assertEqual(g.made[98308], 1)                            # started again: not a second one
        g.equip(); b.detach(True); s.assertEqual(list(g.sec), [50])
    def test_two_holds_two_machines(s):
        g = Game(); b = s.bot(g); h = next(m for m in b.P["modules"] if m.get("by_hand")); b.P["modules"].append(dict(h, x=1)); b.only_build(); s.assertEqual(g.made[98308], 2); s.assertEqual(sum(bool(j) for j in g.jobs.values()), 2)
    def test_no_holds(s):
        g = Game(); b = s.bot(g, holds="none"); b.build(); s.assertNotIn(98308, g.made); s.assertFalse(any(g.jobs.values())); s.assertEqual(s.bot_again(g, b).holds, "none"); b.detach(True); s.assertEqual(list(g.sec), [50])
    def test_no_holds_still_uses_a_spare(s): g = s.spare(1); b = s.bot(g, holds="none"); b.build(); s.assertEqual(b.todo(), [])
    def test_guns_without_a_hold_stay_home(s): g, b = s.gun_ship(); b.holds = "none"; b.build(); s.assertEqual(len([t for t in g.items.values()]), 2); s.assertRaises(SB.Halt, b.detach, True); s.assertEqual(len(g.sec), 3)
    def test_own_finished_hold_is_left_alone(s):
        g = Game(); g.do_start_job(1, next(r for r, x in g.rec.items() if x[0] == 98308)); b = s.bot(g, holds="none"); b.only_build(); s.assertTrue(g.jobs[1]); s.assertEqual(g.made[98308], 1)
    def test_only_unneeded_leftovers_go(s):      # while the first Section is made: the Leap will need 100 Olivine, nothing needs Silica
        g = Game(); b = s.bot(g); cargo, recipes, gone = g.do_list_cargo, g.do_list_recipes, []
        extra = [(801, 11, "Olivine", 150), (802, 11, "Olivine", 90), (803, 12, "Silica", 500)]
        def with_junk(): c = cargo(); c["items"] += [{"item_id": i, "type_id": t, "type_name": n, "quantity": q, "volume": 60, "container_id": 1} for i, t, n, q in extra]; return c
        def leap_eats(module_id, **k):
            r = recipes(module_id, **k)
            for x in r["recipes"]:
                if x["name"] == "Leap": x["inputs_per_run"].append({"index": 1, "name": "Olivine", "type_id": 11, "per_run": 100, "unit": "kg", "you_have": 240})
            return r
        g.do_list_cargo, g.do_list_recipes = with_junk, leap_eats; g.do_jettison = lambda item_ids, **k: gone.extend(item_ids) or {"can": 1}
        E = b.engine(); items, _ = E.read_cargo(); E.dump_leftovers(items, [], 50, False); s.assertEqual(sorted(gone), ["802", "803"])
        gone.clear(); E._no_jet = 0; E.dump_leftovers(items, [], 150, False); s.assertEqual(gone, [])      # not enough to spare: the needed stack still stays
        gone.clear(); b.passed = {"Leap"}; b._need = (0, {}); E.dump_leftovers(items, [], 150, False); s.assertEqual(sorted(gone), ["801", "802", "803"])
    def test_merged_back_by_another_joint(s):      # detached with nothing but the pod and hatch, merged again elsewhere, then finished
        s.skip = True; g = Game(); b = s.bot(g); b.passed = {m["name"] for m in b.P["modules"]} - {"Command Pod", "Hatch"}; b.build(); b.detach(True); s.assertEqual(list(g.sec), [50])
        secs, mods, _ = g.away; g.sec.update(secs); g.mods += mods; g.away = None; n0, n1 = b.nodes[0], b.nodes[1]
        g.sec[n0]["j"].pop(3); g.sec[n1]["free"].remove(1); g.sec[50]["j"][4] = (n1, 1); g.sec[n1]["j"][1] = (50, 4); g.sec[50]["free"] = [1, 3, 7]; g.ship = 9; g.kw["base_out"] = 1
        s.skip = False; c = s.bot_again(g, b); c.build(); g.equip(); s.assertEqual(c.todo(), []); s.assertEqual(g.made[98357], 1); c.detach(True); s.assertEqual(list(g.sec), [50])
    def test_next_best_place(s):
        g = Game(); b = s.bot(g, others=[{"section_id": 50, "connector_id": 9, "item_connector": 3, "rotation": 0}, {"section_id": 50, "connector_id": 4, "item_connector": 2, "rotation": 180}]); real = g.do_list_deliver_ports
        g.do_list_deliver_ports = lambda **a: {"ports": [p for p in real(**a)["ports"] if p["port"] != [50, 7]]}
        b.build(); s.assertEqual(g.turns[0][1:], (50, 4, 2, 180)); b.detach(True); s.assertEqual(list(g.sec), [50])
    def test_stop_mid_cut(s):      # closed right after the cut: the next start knows it is cut
        g = Game(); b = s.bot(g); b.build(); n = [0]
        def boom(t): raise KeyboardInterrupt
        b.home = boom; real = g.call; g.stale = 1
        try: b.detach(True)
        except KeyboardInterrupt: pass
        if not b.S.get("detached"):
            c = s.bot_again(g, b)
            with s.assertRaises(SB.Halt) as e: c.build()
            s.assertIn("is detached", str(e.exception)); s.assertTrue(c.S["detached"])
    def test_what_nothing_makes(s):
        s.halt(Game(), "nothing on this ship makes Leap", cant=["Leap"]); g = Game(); s.skip = True; b = s.bot(g, cant=["Leap"]); b.P["modules"][0]["name"]; b.build(); s.assertTrue(b.nodes)
if __name__ == "__main__": unittest.main()
