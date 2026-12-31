"""The whole suite against a made-up game, in this process: no ghostprotocol.exe, its own ports and settings folder."""
import os, sys, time, threading, json, random
SP = os.path.dirname(os.path.abspath(__file__)); APP = sys.argv[1]
os.environ["GHOST_SUITE_DATA"] = os.path.join(SP, "standin-data"); os.environ["FRONTIER_CLIENT_API_REGISTRY"] = os.path.join(SP, "none"); os.environ["GHOSTPROTOCOL_EXE"] = os.path.join(SP, "none.exe")
sys.path.insert(0, APP); os.chdir(SP)
import loader; loader.OV_PORT, loader.CR_PORT = 8867, 8877
import suite
ov, cr = suite.ov, suite.cr
BIG = 1000000000000000
def st(n, t, name, q, unit, vol, box, fuel=False): return dict(item_id=BIG + n, type_id=t, type_name=name, quantity=q, unit=unit, volume=vol, container_id=box, is_fuel=fuel)
class World:
    lock = threading.RLock(); log = []
    items = [st(1, 11, "Feldspar", 12400.0, "kg", 310, 501), st(2, 12, "Olivine", 900.0, "kg", 225, 501), st(3, 13, "Reinforced Alloys", 64, "units", 96, 502), st(4, 14, "EU-40 Fuel", 400.0, "kg", 80, 503, True),
             st(5, 15, "Carbon Weave", 22, "units", 33, 502), st(6, 16, "M-Lens", 12, "units", 2, 502), st(7, 11, "Feldspar", 800.0, "kg", 20, 502), st(8, 17, "Nickel-iron", 5200.0, "kg", 41, 503)] + [st(20 + k, 40 + k, f"Salvage part {k} <b>", 3 + k, "units", 1.5, 502) for k in range(14)]
    boxes = {501: ("Ore Hold", 600, True), 502: ("Cargo Bin", 400, False), 503: ("Cargo Bin", 400, False), 504: ("Cargo Container", 1000, False)}
    items += [st(200 + k, 13 if k % 3 else 11, "Reinforced Alloys" if k % 3 else "Feldspar", 5 + k, "units" if k % 3 else "kg", 1, 504) for k in range(130)]      # a hold full of small stacks
    store = [st(90, 11, "Feldspar", 300.0, "kg", 7, 0), st(91, 18, "Thermal Composites", 40, "units", 60, 0)]
    now = time.time()
    jobs = {701: dict(job_id=1, recipe="Cast Torch", recipe_id=2, state="running", runs=3, runs_done=1, end=now + 760, makes=[dict(quantity=3, type_name="Cast Torch")]),
            702: dict(job_id=2, recipe="Refine Feldspar", recipe_id=1, state="ready", runs=5, runs_done=5, end=now, makes=[dict(quantity=1900, type_name="Nickel-iron")]), 703: None, 704: None}
    mods = {701: ("Assembler", "Assembler"), 702: ("Processor", "Refinery"), 703: ("Emergency Printer", "Printer A"), 704: ("Emergency Printer", "Printer B")}
    rec = {1: dict(recipe_id=1, name="Refine Feldspar", kind="refine", run_seconds=30, max_runs=50, inputs_per_run=[dict(name="Feldspar", type_id=11, per_run=200, unit="kg", qualifying_types=[])], outputs_per_run=[dict(name="Nickel-iron", per_run=80, unit="kg")]),
           2: dict(recipe_id=2, name="Cast Torch", kind="print", run_seconds=600, max_runs=5, inputs_per_run=[dict(name="Carbon Weave", type_id=15, per_run=4, unit="units"), dict(name="Any item carrying · Metal", type_id=None, per_run=500, unit="kg", qualifying_types=[dict(type_id=17, type_name="Nickel-iron")])], outputs_per_run=[dict(name="Cast Torch", per_run=1, unit="units")]),
           3: dict(recipe_id=3, name="Lens Rack", kind="print", run_seconds=300, max_runs=5, inputs_per_run=[dict(name="Thermal Composites", type_id=18, per_run=10, unit="units")], outputs_per_run=[dict(name="Lens Rack", per_run=1, unit="units")])}
    grid = [dict(ball_id=1, name="Hollow Mire", type_name="Mire", group_name="Asteroid", distance=1200), dict(ball_id=2, name="Ore pile", type_name="Feldspar", group_name="Ore", distance=3800, lootable=True), dict(ball_id=3, name="Dermestid", type_name="Dermestid", group_name="Feral Drone", distance=14000, azimuth=20, elevation=3),
            dict(ball_id=4, name="Assembly #1", type_name="Assembly", group_name="Modular", distance=22000, player=True, pilot_name="Some Pilot"), dict(ball_id=5, name="Drone wreck", type_name="Wreck", group_name="Wreck", distance=31000, lootable=True),
            dict(ball_id=6, name="Refuge", type_name="Refuge", group_name="Refuge", distance=48000, own_tribe=True), dict(ball_id=7, name="Stargate (O.QD5.2D2)", type_name="Stargate", group_name="Stargate", distance=4.2e6)]
    active = None
W = World
def jobv(j): return None if not j else dict({k: v for k, v in j.items() if k != "end"}, seconds_left=max(0, j["end"] - time.time()) if j["state"] != "paused" else j["left"], state="ready" if j["state"] != "paused" and j["end"] <= time.time() else j["state"])
def drop(i, q):
    i["volume"] *= 1 - q / i["quantity"]; i["quantity"] -= q
    if i["quantity"] <= 0: W.items.remove(i)
def game(cmd, **a):
    with W.lock:
        if cmd not in ("get_ship_state", "list_overview", "list_targets", "list_cargo"): W.log.append((cmd, a)); print(cmd, a, flush=True)
        find = lambda k="item_id", L=None: next((i for i in (W.items if L is None else L) if str(i["item_id"]) == str(a.get(k))), None)
        new = lambda: BIG + random.randint(1000, 10**9)
        if cmd == "get_ship_state": return dict(in_space=True, ship_item_id=42, ship_name="Test Barge", type_name="Assembly", solar_system_id=30001, speed=12, max_speed=300)
        if cmd == "list_landmarks": return dict(solar_system_name="I.4QQ.2QW", objects=[])
        if cmd == "list_overview": return dict(objects=[dict(o) for o in W.grid], total=len(W.grid), truncated=False)
        if cmd == "list_targets": return dict(locked=[W.active] if W.active else [], locking=[], targeted_by=[], attacking_me=[], active=W.active)
        if cmd == "get_vitals": return dict(fuel=710, fuel_capacity=1000)
        if cmd == "list_cargo":
            use = {b: sum(i["volume"] for i in W.items if i["container_id"] == b) for b in W.boxes}
            return dict(items=[dict(i) for i in W.items], containers=[dict(container_id=b, name=n, capacity=c, used=use[b], free=c - use[b], dedicated=d) for b, (n, c, d) in W.boxes.items()])
        if cmd == "list_modules": return dict(modules=[dict(module_id=m, type_name=t, name=n, online=True) for m, (t, n) in W.mods.items()])
        if cmd == "list_industry": time.sleep(1); return dict(modules=[dict(module_id=m, type_name=t, name=n, online=m != 704, kind="printer", job=jobv(W.jobs[m])) for m, (t, n) in W.mods.items()])
        if cmd == "list_recipes":
            R = [json.loads(json.dumps(r)) for r in W.rec.values() if (r["kind"] == "refine") == (a["module_id"] == 702) and a.get("recipe_id", r["recipe_id"]) == r["recipe_id"]]
            if a.get("recipe_id"):
                for i in R[0]["inputs_per_run"]:
                    names = [i["name"]] if i.get("type_id") else [t["type_name"] for t in i["qualifying_types"]]
                    i["stacks"] = [dict(item_id=s["item_id"], type_name=s["type_name"], quantity=s["quantity"]) for s in W.items if s["type_name"] in names]; i["runs_covered"] = int(sum(s["quantity"] for s in i["stacks"]) / i["per_run"])
            return dict(recipes=R)
        if cmd in ("preview_recipe", "start_job"):
            r = W.rec[a["recipe_id"]]; n = a.get("runs") or 1
            for i in r["inputs_per_run"]:
                names = [i["name"]] if i.get("type_id") else [t["type_name"] for t in i["qualifying_types"]]
                if sum(s["quantity"] for s in W.items if s["type_name"] in names) < i["per_run"] * n: return dict(code="missing_input", message=f"NotEnoughMaterial: {i['name']}")
            o = r["outputs_per_run"][0]; out = dict(runs=n, max_runs=5, seconds=r["run_seconds"] * n, outputs=[dict(type_name=o["name"], quantity=o["per_run"] * n, changes=[dict(kind="attribute", name="Charge", change="+12%", better=True)])])
            if cmd == "start_job":
                for i in r["inputs_per_run"]:
                    left = i["per_run"] * n; names = [i["name"]] if i.get("type_id") else [t["type_name"] for t in i["qualifying_types"]]
                    for s in [s for s in list(W.items) if s["type_name"] in names]: q = min(left, s["quantity"]); q and drop(s, q); left -= q
                W.jobs[a["module_id"]] = dict(job_id=random.randint(9, 999), recipe=r["name"], recipe_id=r["recipe_id"], state="running", runs=n, runs_done=0, end=time.time() + out["seconds"], makes=[dict(quantity=o["per_run"] * n, type_name=o["name"])]); out["started"] = True
            return out
        if cmd in ("pause_job", "resume_job", "stop_job", "collect_output", "jettison_industry_items"):
            m = a["module_id"]; j = W.jobs[m]
            if cmd == "pause_job": j.update(state="paused", left=j["end"] - time.time())
            elif cmd == "resume_job": j.update(state="running", end=time.time() + j["left"])
            elif cmd == "stop_job": j.update(state="running" if a.get("now") else "discontinuing", end=time.time() if a.get("now") else j["end"])
            else:
                if cmd == "collect_output": [W.items.append(st(random.randint(1000, 10**9), 99, x["type_name"], x["quantity"], "units", 12, 503)) for x in j["makes"]]
                W.jobs[m] = None; return dict(items=[])
            return dict(job=jobv(j))
        if cmd in ("move_to_container", "split_stack", "put_in_storage"):
            i = find(); q = a.get("quantity") or i["quantity"]; box = a.get("container_id", i["container_id"])
            if box == 501 and i["type_name"] not in ("Feldspar", "Olivine"): return dict(code="refused", message="This container only takes ore")
            n = dict(i, item_id=new(), quantity=q, volume=i["volume"] * q / i["quantity"], container_id=box); drop(i, q); (W.store if cmd == "put_in_storage" else W.items).append(n); return dict(item_id=n["item_id"])
        if cmd == "take_from_storage":
            i = find(L=W.store); q = a.get("quantity") or i["quantity"]; W.items.append(dict(i, item_id=new(), quantity=q, volume=i["volume"] * q / i["quantity"], container_id=502)); i["volume"] *= 1 - q / i["quantity"]; i["quantity"] -= q
            if not i["quantity"]: W.store.remove(i)
            return dict(taken=q)
        if cmd == "jettison": W.items[:] = [i for i in W.items if str(i["item_id"]) not in map(str, a["item_ids"])]; return dict(ok=True)
        if cmd == "stack_all":
            seen = {}
            for i in list(W.items):
                k = (i["type_name"], i["container_id"])
                if k in seen: seen[k]["quantity"] += i["quantity"]; seen[k]["volume"] += i["volume"]; W.items.remove(i)
                else: seen[k] = i
            return dict(ok=True)
        if cmd == "list_dock_hold": return dict(code="no_hold", message="not docked")
        if cmd == "list_nearby": return dict(objects=[dict(ball_id=61, type_name="Field Storage", group_name="Storage", name="Field Storage", distance=900), dict(ball_id=62, type_name="Smart Storage Unit", group_name="Storage", name="Tribe SSU", distance=1500)])
        if cmd == "list_storage": return dict(kind="cargo_bay", items=[dict(i) for i in W.store]) if a["ball_id"] == 61 else dict(kind="smart_storage", items=[dict(item_id=0, type_id=5, type_name="Tribe ore", quantity=9000)])
        if cmd == "available_commands": return dict(commands=[])
        if cmd == "get_route": return dict(route=[])
        return dict(code="not_here", message=f"the stand-in game has no {cmd}")
ov.GP.call = cr.GP.call = lambda self, cmd, **a: game(cmd, **a)
for o in (ov.urgent, ov.main_gp): 
    o.call = game
    if hasattr(o, "warm"): o.warm = lambda: None
ov.game_running = cr.game_running = lambda: True; ov.game["seen"] = True
suite.SAINTS.link.start = lambda: None
cr.stores["77"] = dict(name="Hauler", system="O.QD5.2D2", t=time.time() - 7200, items={"Bitumen": 400, "Olivine": 90}, on=True)
if __name__ == "__main__" and "--serve" in sys.argv:
    suite.start_craft(); threading.Thread(target=ov.poll, daemon=True).start()
    ov.ThreadingHTTPServer(("127.0.0.1", 8867), ov.H).serve_forever()
