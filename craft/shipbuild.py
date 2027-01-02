"""The ship building bot, building half. Needs a plan saved by shipbot.py first.
  py craft/shipbuild.py <plan name>                 what it would do next (only reads)
  py craft/shipbuild.py <plan name> --go            build: parts, Sections round by round, modules. Can be stopped (Ctrl+C) and started again
  py craft/shipbuild.py <plan name> --detach        what would leave your ship (only reads)
  py craft/shipbuild.py <plan name> --detach --go   cut the new ship loose
  py craft/shipbuild.py <plan name> --finish --go   hop aboard the cut ship, fit the outside modules stored in its hold, hop back
  add --skip to --go or --detach              leave out what there is not enough material for, instead of waiting for it
  --only "Command Pod,Hatch" with --go        make and fit only these modules (and both kinds of Sections), leave out the rest
Outside modules over the game's limit for the joined ships wait in the new ship's own Cargo Hold, so they leave with it.
  --holds leave | none   Cargo Holds the new ship needs when no empty one is fitted on your ship: make them and leave them in the
                         machine (leave, the default), or do not make them (none). Remembered for this ship
It never detaches while building, never waits for the pilot and never puts a Cargo Hold in a can."""
import argparse, copy, json, os, re, sys, time
import blueprint as B, pieces, shipbot, spots
from engine import Engine
MODS = B.DATA["modules"]
def load(f):
    with open(f, encoding="utf8") as h: return json.load(h)
def write(f, o):
    with open(f, "w", encoding="utf8") as h: json.dump(o, h, indent=1)
FIRST = ("Command Pod", "Hatch", "Emergency Generator")      # with too little material these come before the rest
READS = {"list_cargo": "items", "list_industry": "modules", "list_modules": "modules", "list_recipes": "recipes"}
NO_SPOT = re.compile(r"no_fit|does not fit there|not a free anchor|list_fit_spots|list_exterior_spots")
HOLDS = {"leave": "Build them and leave them in the crafter", "none": "Don't build them"}      # the setting, as a menu can show it
too_big = lambda job: any((MODS.get(str(m.get("type_id"))) or {}).get("volume", 0) > B.HOLD_M3 for m in (job or {}).get("makes", []))      # fits in no hold: cannot be collected
class Stuck(Exception): "the crafting waits for materials (only with skip)"
class Changed(Exception): "the pilot ignored a part or picked other stats: queue again"
Halt, Wait = pieces.Halt, pieces.Wait

class Builder:
    def __init__(self, plan, state_file, call, say=print, nap=time.sleep, joints=shipbot.JOINTS, skip=False, holds=None, engine=None, leave=(), minutes=240, keep=False, home=None, before=(), goals=None, ignored=None):
        self.P, self.file, self.raw, self.nap, self.joints = plan, state_file, call, nap, joints
        self.ignored = ignored or set      # () -> names of modules the pilot doesn't want built
        self.goals = goals or (lambda name: {})      # the stats picked for a part: {stat: weight}
        self.before = list(before); self.leave, self.minutes, self.keep, self.home = set(leave), minutes, keep, home or nap      # home: a pause Stop can't end, for what must not be left half done
        self.new_engine = engine or (lambda call: Engine(call, lambda m: self.say("  " + m)))      # the app gives its own kind: its log, its Stop
        self.say = say; self._need = (0, {}); self.bad = {}; self.skip, self.passed = skip, set()
        self.S = load(state_file) if os.path.isfile(state_file) else {"ship": None, "nodes": {}}
        self.holds = self.S["holds"] = holds or self.S.get("holds") or "leave"; self.E = None
        self.P["place"] = self.S.get("place") or self.P["place"]; self.nodes = {int(n): i for n, i in self.S["nodes"].items()}      # new Section in the plan -> section_id in the game
    def save(self):
        self.S["nodes"] = {str(n): i for n, i in self.nodes.items()}; t = self.file + ".new"
        write(t, self.S); os.replace(t, self.file)
    def read(self, cmd, key, **a):
        for n in range(4):      # a busy game drops a call now and then
            r = self.raw(cmd, **a)
            if key in r and (r[key] or cmd != "list_cargo" or n == 3): return r      # an empty hold is asked about again
            self.nap(4)
        raise Halt(f"the game does not answer {cmd}: {str(r.get('message', r))[:200]}")
    def sections(self): return {s["section_id"]: s for s in self.read("list_sections", "sections")["sections"]}
    def modules(self): return self.read("list_modules", "modules")["modules"]

    # ---------- where things stand, always from the game ----------
    def check_ship(self):
        now = self.read("get_ship_state", "ship_item_id")["ship_item_id"]; secs = self.sections(); gone = [n for n, i in self.nodes.items() if i not in secs]
        if self.S["ship"] is None: self.S["ship"] = now
        # docking and detaching can give a ship a new id, its Sections keep theirs: go by those
        here = not gone if self.nodes else (self.P["place"] or {}).get("section_id") in secs
        if self.S["ship"] != now:
            if not here: raise Halt("you are in another ship than the one this build was started on")
            self.S["ship"] = now
        if self.S.get("detached") and self.nodes and not gone: self.S["detached"] = False; self.S.pop("new_ship", None); self.save(); self.say("the new ship is part of yours again: carrying on with it")
        if self.S.get("cutting") and len(gone) == len(self.nodes): self.S["detached"] = True; self.save()      # closed in the middle of the cut
        if gone: raise Halt("the new ship is detached" if self.S.get("detached") else f"new Section {gone[0]} is no longer on your ship")
        for s in self.P["sections"] if self.S.get("started") and self.P["place"] else []:      # attached, but the bot was stopped before it could write that down
            p = self.P["place"]; a, c, own, rot = (p["section_id"], p["connector_id"], p["item_connector"], p["rotation"]) if s["on"] is None else (self.nodes.get(s["on"]), s["connector_id"], s["item_connector"], s["rotation"])
            j = next((j for j in secs.get(a, {}).get("joints", []) if j["connector"] == c and j["their_connector"] == own), None) if s["node"] not in self.nodes else None
            if j and secs[j["section_id"]]["type_id"] == s["type_id"]: self.nodes[s["node"]] = j["section_id"]; self.save(); self.note_turn(a, j["section_id"], rot)
        return secs
    def at(self, m):
        """The module's spot: as planned, or where it went instead (see elsewhere)."""
        return {**m, **self.S.get("spots", {}).get(str(self.P["modules"].index(m)), {})}
    def spot_of(self, m): m = self.at(m); return tuple(m.get(k, 0) for k in ("x", "y", "level")) + ((m["facing"],) if "facing" in m else ())
    def todo(self, mods=None, later=False):
        """later=True: also those that wait in the new ship's hold until after the cut. Modules of the plan that are not fitted yet (a by-hand one counts wherever the pilot put it in its Section)."""
        mods = self.modules() if mods is None else mods; left, done = [], []
        loose = [(x["type_id"], x["placement"]["section_id"], tuple(x["placement"].get(k, 0) for k in ("x", "y", "level")) + ((x["placement"]["facing"],) if "facing" in x["placement"] else ()))
                 for x in mods if x.get("placement")]
        for m in sorted(self.P["modules"], key=lambda m: bool(m.get("by_hand"))):
            sec = self.nodes.get(m["node"]); hit = next((x for x in loose if x[:2] == (m["type_id"], sec) and (m.get("by_hand") or m.get("facing") == "port" or x[2] == self.spot_of(m))), None)
            if hit: loose.remove(hit); done.append(self.P["modules"].index(m))
            elif m["name"] not in self.ignored() and (later or not any(m is self.P["modules"][i] for i in self.S.get("later", []))): left.append(m)
        if not self.S.get("detached") or any(x[1] in self.nodes.values() for x in loose): self.S["fitted"] = sorted(done)      # aboard the old ship after the cut there is nothing to see
        return left
    def waiting(self):
        """What waits for after the cut, {type_id: how many}"""
        out, fitted = {}, self.todo(later=True)
        for i in self.S.get("later", []):
            m = self.P["modules"][i]
            if m in fitted: out[m["type_id"]] = out.get(m["type_id"], 0) + 1
        return out
    def stowed(self, move=False):
        """{type_id: short} of what should lie in the new ship's hold. move=True puts it there first."""
        want = self.waiting()
        if not want: return {}
        new = {x["module_id"] for x in self.modules() if (x.get("placement") or {}).get("section_id") in self.nodes.values()}
        for turn in range(4):
            c = self.read("list_cargo", "items"); holds = {x["container_id"]: x["free"] for x in c["containers"] if x["container_id"] in new and not x.get("dedicated")}
            short = {t: n - sum(i["quantity"] for i in c["items"] if i["type_id"] == t and i["container_id"] in holds) for t, n in want.items()}; short = {t: n for t, n in short.items() if n > 0}
            if not short or not move: return short
            if not holds: return short
            for t, n in short.items():
                for i in [i for i in c["items"] if i["type_id"] == t and i["container_id"] not in holds][:int(n)]:
                    to = max(holds, key=holds.get); r = self.raw("move_to_container", item_id=i["item_id"], container_id=to)
                    if r.get("code"): self.say(f"{MODS[str(t)]['name']} could not be stored: {str(r.get('message', r))[:150]}")
                    else: holds[to] -= MODS[str(t)]["volume"] or 0
            self.nap(4)
        return short

    # ---------- finished jobs: the engine collects, except Sections (attached) and what is too big for a hold (into a can) ----------
    def hooked(self, cmd, **a):
        if cmd in READS: return self.read(cmd, READS[cmd], **a)      # the engine takes an unanswered read for an empty hold
        if cmd != "collect_output": return self.raw(cmd, **a)
        job = next((x.get("job") for x in self.read("list_industry", "modules")["modules"] if x["module_id"] == a["module_id"]), None)
        made = {m["type_id"] for m in (job or {}).get("makes", []) if m.get("type_id")}
        if any(str(t) in B.DATA["sections"] for t in made): return self.attach(a["module_id"], next(iter(made)))
        if too_big(job):      # it stays where it is, and the engine leaves that machine alone from now on
            if self.E: self.E.skip.add(a["module_id"]); self.E.OFF.add(a["module_id"])
            self.say(f"{job['makes'][0]['type_name']} is finished and stays in the machine"); return {"collected": True}
        return self.raw(cmd, **a)
    def parked(self):
        """Finished modules that are too big for any hold, still in their machine: [(machine, its name, type_id)]"""
        return [(x["module_id"], x.get("name") or "a machine", x["job"]["makes"][0]["type_id"]) for x in self.read("list_industry", "modules")["modules"] if (x.get("job") or {}).get("state") == "ready" and too_big(x["job"])]
    def attach(self, mod, typ):
        secs = self.sections()
        for s in self.P["sections"]:
            if s["node"] in self.nodes or s["type_id"] != typ: continue
            if s["on"] is None: p = self.P["place"]; anchor, conn, own, rot = p["section_id"], p["connector_id"], p["item_connector"], p["rotation"]
            elif s["on"] in self.nodes: anchor, conn, own, rot = self.nodes[s["on"]], s["connector_id"], s["item_connector"], s["rotation"]
            else: continue
            ports = self.read("list_deliver_ports", "ports", module_id=mod)["ports"]
            offered = {(*p["port"], f["item_connector"], f["rotation"]) for p in ports for f in p["fits"]}
            if s["on"] is None and (anchor, conn, own, rot) not in offered:
                o = next((o for o in self.P.get("others", []) if (o["section_id"], o["connector_id"], o["item_connector"], o["rotation"]) in offered), None)
                if o:
                    anchor, conn, own, rot = o["section_id"], o["connector_id"], o["item_connector"], o["rotation"]; self.P["place"] = o; self.S["place"] = o; self.save()
                    self.say(f"the game has no room at the planned place: taking {secs[anchor]['name']} connector {conn} instead")
            if (anchor, conn, own, rot) not in offered:
                raise Halt(f"{s['name']} is made, but the game says it does not fit at its place ({secs[anchor]['name']} connector {conn}, own {own}, rotation {rot}). It waits in the Assembler")
            r = self.raw("deliver_section", module_id=mod, port=[anchor, conn], item_connector=own, rotation=rot)
            for n in range(12):      # the list runs behind; a lost reply may still have worked: only the ship itself counts
                j = next((j for j in self.sections().get(anchor, {}).get("joints", []) if j["connector"] == conn), None)
                if j: break
                if n > 3 and r.get("code"): raise Halt(f"{s['name']} could not be attached: {str(r.get('message', r))[:250]}")
                self.nap(5)
            else: raise Halt(f"{s['name']} was delivered, but it does not show on your ship")
            self.nodes[s["node"]] = j["section_id"]; self.save(); self.note_turn(anchor, j["section_id"], rot)
            self.say(f"ATTACHED {s['name']} to {secs[anchor]['name']} connector {conn}")
            return {"collected": True}
        raise Halt("a Section that is not part of this build is waiting in an Assembler. Deliver it or jettison it, then start again")
    def note_turn(self, a, b, rot):
        t = load(self.joints) if os.path.isfile(self.joints) else {}
        t[f"{min(a, b)}-{max(a, b)}"] = rot; write(self.joints, t)

    # ---------- fitting ----------
    def elsewhere(self, m, iid):
        """The game does not offer the planned spot: take the same place under another turn, or the nearest free one on the same side. Returns the arguments, or None."""
        kind = MODS[str(m["type_id"])]; sec = self.nodes[m["node"]]; out = "facing" in m
        if not kind.get("box"): return None
        tipped, listed = bool(m.get("tip_x") or m.get("tip_y")), []
        while True:
            r = self.read("list_exterior_spots" if out else "list_fit_spots", "spots", item_id=iid, section_id=sec, offset=len(listed), **({} if out else {"tipped": tipped})); listed += r["spots"]
            if len(r["spots"]) < 60 or len(listed) > 1500: break
        taken = set()
        for o in self.todo(later=True):      # cells the rest of this Section still needs
            if o is not m and o["node"] == m["node"] and ("facing" in o) == out and o.get("facing") in (m.get("facing"), None) and MODS[str(o["type_id"])].get("box"): taken |= spots.cells(MODS[str(o["type_id"])]["box"], self.at(o))
        hit = spots.nearest(kind["box"], m, listed, taken, kind["group"] == "Propulsion")
        if not hit: return None
        keys = ("x", "y", "level", "facing", "quarter_turns") if out else ("x", "y", "level", "rotation", "tip_x", "tip_y"); s = {k: hit[0].get(k, 0) for k in keys}
        self.S.setdefault("spots", {})[str(self.P["modules"].index(m))] = s; self.save()
        if not hit[1]: self.say(f"{m['name']}: its planned spot (x {m['x']}, y {m['y']}, level {m['level']}) is not free in the game, taking the nearest: x {s['x']}, y {s['y']}, level {s['level']}")
        return s
    def spare_holds(self, n):
        """Move up to n empty holds from the old ship into the new one: no can and no pilot needed."""
        for m in [m for m in self.todo() if m.get("by_hand") and m["node"] in self.nodes and m["name"] not in self.passed][:max(0, n)]:
            c = self.read("list_cargo", "items"); full = {i["container_id"] for i in c["items"]} | {x["container_id"] for x in c["containers"] if x.get("used")}
            known = {x["container_id"] for x in c["containers"]}; sec = self.nodes[m["node"]]
            h = next((x["module_id"] for x in self.modules() if x["type_id"] == m["type_id"] and x.get("placement") and x["placement"]["section_id"] not in self.nodes.values() and x["module_id"] in known - full), None)
            if h is None: return
            a = {k: self.at(m).get(k, 0) for k in ("x", "y", "level", "rotation", "tip_x", "tip_y")}; r = self.raw("move_module", module_id=h, section_id=sec, **a)
            if r.get("code") and NO_SPOT.search(str(r.get("message"))):
                a = self.elsewhere(m, h); r = self.raw("move_module", module_id=h, section_id=sec, **a) if a else r
            for k in range(10):
                if m not in self.todo(): self.say(f"moved your empty {m['name']} into the new ship"); break
                if r.get("code") and k > 1: self.say(f"your empty {m['name']} could not be moved: {str(r.get('message', r))[:150]}"); return
                self.nap(5)
    def own_cargo(self, move=False):
        """Stacks of the old ship that landed in the new ship's holds. move=True brings them back."""
        new = {x["module_id"] for x in self.modules() if (x.get("placement") or {}).get("section_id") in self.nodes.values()}; stay = self.waiting()
        for _ in range(3):
            c = self.read("list_cargo", "items"); mine = [i for i in c["items"] if i["container_id"] in new and i["type_id"] not in stay]
            if not mine or not move: return mine
            room = {x["container_id"]: x["free"] for x in c["containers"] if x["container_id"] not in new and not x.get("dedicated")}
            for i in sorted(mine, key=lambda i: -(i.get("volume") or 0)):
                to = max(room, key=room.get, default=None)
                if to is None or room[to] < (i.get("volume") or 0): continue
                if not self.raw("move_to_container", item_id=i["item_id"], container_id=to).get("code"): room[to] -= i.get("volume") or 0
            self.nap(4)
        return mine
    def fit_all(self, *_, later=False):
        """Fit every made module that lies in cargo."""
        left = [m for m in self.todo(later=later) if not m.get("by_hand") and m["node"] in self.nodes]
        if not left: return
        items = {}
        for i in self.read("list_cargo", "items")["items"]: items.setdefault(i["type_id"], []).append(i["item_id"])
        for m in left:
            key = (m["node"], m["type_id"], self.spot_of(m))
            if not items.get(m["type_id"]) or self.bad.get(key, 0) >= 2: continue
            iid, sec, r = items[m["type_id"]].pop(), self.nodes[m["node"]], None
            if m.get("facing") == "port":
                sp = [s for s in self.read("list_exterior_spots", "spots", item_id=iid, section_id=sec)["spots"] if s.get("facing") == "port"]
                sp = [s for s in sp if (s["x"], s["y"], s["level"]) == self.spot_of(m)[:3]] or (sp if len(sp) == 1 else [])
                if not sp: r = {"code": "no_port", "message": "its port is not free, or I can't tell which one is meant"}
                else: a = {k: sp[0][k] for k in ("x", "y", "level", "facing", "quarter_turns") if k in sp[0]}
            else: a = {k: v for k, v in self.at(m).items() if k in ("x", "y", "level", "facing", "quarter_turns", "rotation", "tip_x", "tip_y")}
            cmd = "install_exterior_module" if "facing" in m else "install_module"
            if r is None:
                r = self.raw(cmd, item_id=iid, section_id=sec, **a)
                if r.get("code") and NO_SPOT.search(str(r.get("message"))) and m.get("facing") != "port":
                    a = self.elsewhere(m, iid); r = self.raw(cmd, item_id=iid, section_id=sec, **a) if a else r
            for _ in range(10):
                if r.get("fitted") or m not in self.todo(later=later): break
                if r.get("code") and _ > 1: break
                self.nap(5)
            if r.get("fitted") or m not in self.todo(later=later): self.say(f"fitted {m['name']} in new Section {m['node']}")
            else: self.bad[key] = self.bad.get(key, 0) + 1; self.say(f"{m['name']} did not go in: {str(r.get('message', r))[:200]}")
    def tell_parked(self):
        """What the pilot can still do about the Cargo Holds. Only says it: nothing waits for it."""
        wait = self.parked()
        for m in [m for m in self.todo() if m.get("by_hand") and m["node"] in self.nodes]:
            i = next((i for i, p in enumerate(wait) if p[2] == m["type_id"]), None); a = self.at(m); sec = next(s["name"] for s in self.P["sections"] if s["node"] == m["node"])
            if i is None: self.say(f"{m['name']} for the new {sec}: not made"); continue
            self.say(f"{m['name']} for the new {sec} (x {a['x']}, y {a['y']}, level {a['level']}) waits in {wait.pop(i)[1]}. When you are there: jettison it from that machine and equip it from the can yourself")

    # ---------- the build ----------
    def engine(self):
        E = self.E = self.new_engine(self.hooked); E.skip = set(self.leave)
        if not E.load(): raise Halt("no printers or Assemblers on this ship")
        E.skip = self.leave | {p[0] for p in self.parked()}
        drop = E.dump_leftovers
        def unneeded(items, *a, **k):      # the engine knows only what it makes right now, not the rest of the ship
            safe = self.still_needed(E, items); return drop([i for i in items if i["item_id"] not in safe], *a, **k)
        E.dump_leftovers = unneeded
        pause, self.queued = E.wait, None
        def unless_changed(s):      # its jobs go on, the new queue takes them over like after a Stop
            if self.queued is not None and self.wishes() != self.queued: raise Changed()
            pause(s)
        E.wait = unless_changed
        if self.skip:
            wait, times = E.wait, [0]
            def unless_stuck(s):
                times[0] = times[0] + 1 if E.waiting == "waiting for materials" else 0
                if times[0] > 2: times[0] = 0; raise Stuck()      # looked three times: really short
                wait(min(s, 10) if times[0] else s)
            E.wait = unless_stuck
        return E
    def wishes(self): return sorted(self.ignored()), [(n, list(self.goals(n).items())) for n in sorted({x["name"] for x in self.P["sections"] + self.P["modules"]})]
    def still_needed(self, E, items):
        """item_ids of the stacks the rest of the ship will use: never thrown away to make room."""
        if time.time() - self._need[0] > 60:
            sec = [s["name"] for s in self.P["sections"] if s["node"] not in self.nodes]; mods = [m["name"] for m in self.todo(later=True) if self.holds == "leave" or not m.get("by_hand")]
            names, need, left, goal = [n for n in sec + mods if n not in self.passed], {}, None, E.goal
            try:
                for n in dict.fromkeys(names):
                    rid = E.find_target(n); E.goal = (E.out_name(rid), self.goals(n)); _, _, left = E.plan(E.last_have, {}, rid, names.count(n), left)
                    for what, q in E.plan_used.items(): need[what] = need.get(what, 0) + q
            finally: E.goal = goal
            self._need = (time.time(), need)
        need, safe = dict(self._need[1]), set()
        for i in sorted(items, key=lambda i: -i["quantity"]):
            if need.get(i["type_name"], 0) > 0: safe.add(i["item_id"]); need[i["type_name"]] -= i["quantity"]
        return safe
    def make(self, E, what, on_item=None):
        """what() = names still to be made, asked again after every time it got stuck."""
        while True:
            self.queued = None; wishes = self.wishes(); have, q = {}, []; names = [n for n in what() if n not in self.passed]
            for i in self.read("list_cargo", "items")["items"]: have[i["type_name"]] = have.get(i["type_name"], 0) + i["quantity"]
            for n in sorted(dict.fromkeys(names), key=lambda n: FIRST.index(n) if self.skip and n in FIRST else 9):
                k = names.count(n) - (0 if any(s["name"] == n for s in self.P["sections"]) else int(have.get(n, 0)))
                if k > 0: q.append((E.find_target(n), k))
            if self.skip and q: q = self.affordable(E, q)
            if not q: return
            self.queued = wishes
            try:
                if E.run_queue(q, self.minutes, self.keep, on_item=on_item, goals=[self.goals(E.out_name(rid)) for rid, _ in q]) < len(q): raise Halt("the crafting stopped, see above")
                return
            except Changed: self._need = (0, {}); self.say("your picks changed: queueing again")
            except Stuck:
                n = E.out_name(q[E.at][0]); self.passed.add(n); self.say(f"SKIPPED {n}: not enough material after all")
                if on_item: on_item()
            finally: self.queued = None
    def affordable(self, E, q):
        """The part of the queue the material aboard covers, one piece at a time; what is left out uses nothing up."""
        _, have = E.read_cargo(); pend = E.pending_of(E.read_jobs(), ready=True); left, out = None, []
        for rid, qty in q:
            E.goal = (E.out_name(rid), self.goals(E.out_name(rid))); k = 0
            while k < qty:
                _, missing, after = E.plan(have, pend, rid, k + 1, copy.deepcopy(left))      # from the same stock each time: pend counts a running job only once
                if missing: break
                k += 1; keep = after
            if k: left = keep; out.append((rid, k))
            if k < qty: self.say(f"SKIPPED {qty - k} x {E.out_name(rid)}: short of " + ", ".join(f"{sh:,.0f} {w}" for w, sh, _, _ in missing[:3]))
        return out
    def pick_later(self):
        h = self.read("list_sections", "exterior_modules"); self.todo(later=True); on, no = set(self.S.get("fitted") or []), self.ignored(); at = [i for i, m in enumerate(self.P["modules"]) if i not in on and m["name"] not in no]
        self.S["later"] = [at[i] for i in B.over_limit([self.P["modules"][i] for i in at], (h.get("exterior_limit") or B.EXTERIOR_CAP) - h["exterior_modules"])]; self.S["without"] = sorted(no)
    def outline(self):
        self.check_ship()
        if "later" not in self.S: self.pick_later()      # only to show it: nothing is saved here
        new = [s for s in self.P["sections"] if s["node"] not in self.nodes]; left = self.todo()
        self.say(f"{self.P['name']}: {len(self.P['sections']) - len(new)} of {len(self.P['sections'])} Sections attached, {len(self.P['modules']) - len(self.todo(later=True))} of {len(self.P['modules'])} modules fitted")
        for s in new: self.say(f"  round {s['round']}: make and attach {s['name']}")
        if self.waiting(): self.say("  stored in the new ship's hold, fitted after the cut: " + ", ".join(f"{n} x {MODS[str(t)]['name']}" for t, n in self.waiting().items()))
        names = [m["name"] for m in left]; [self.say(f"  make and fit {names.count(n)} x {n}" + (f"  (your empty ones first, then: {HOLDS[self.holds].lower()})" if any(m["name"] == n and m.get("by_hand") for m in left) else "")) for n in dict.fromkeys(names)]
        return new, left
    def preflight(self):
        secs = self.check_ship()
        if self.P.get("stop"): raise Halt("the plan has open problems: " + "; ".join(self.P["stop"]))
        cant = [n for n in self.P.get("cant", []) if any(m["name"] == n for m in self.todo(later=True))]
        if cant and not self.skip: raise Halt("nothing on this ship makes " + ", ".join(cant))
        self.passed |= set(cant)
        for x in self.read("list_industry", "modules")["modules"]:
            if x.get("job") and any(str(m.get("type_id")) in B.DATA["sections"] for m in x["job"].get("makes", [])) and not self.S.get("started"):
                raise Halt("a Section of your own is still in an Assembler. Deliver it first, so I don't use it for the new ship")
        p = self.P["place"]
        if self.P["sections"][0]["node"] not in self.nodes and p["connector_id"] not in secs.get(p["section_id"], {}).get("free_connectors", []):
            raise Halt("the place for the new ship is taken by now: make the plan again")
        if self.P["sections"][0]["node"] not in self.nodes: self.look_clear()
        if "later" not in self.S or self.S.get("without", []) != sorted(self.ignored()):      # an ignored one leaves its outside spot to another
            self.pick_later()
            if self.S["later"] and self.P.get("loose"): del self.S["later"]; raise Halt("your ship has too many modules by now for this piece: take some off, or plan the ship again")
            if any(self.P["modules"][i]["type_id"] == B.HATCH for i in self.S["later"]): del self.S["later"]; raise Halt("your ship has no outside spot left, not even for the new ship's Hatch")
        self.S["started"] = True; self.save()
    def look_clear(self):
        """An earlier piece still floats where this one goes: the pilot moves it, or turns the ship."""
        near = None
        for k in self.P.get("clear") or []:
            s = self.before[k] if k < len(self.before) else {}
            if s.get("joined") and self.before[0].get("new_ship"): s = {**self.before[0], "cut_dir": s.get("cut_dir")}      # it is part of the first one by now
            near = near if near is not None else {o["item_id"]: o for o in self.read("list_nearby", "objects", distance=5000, skip_category_ids=[25])["objects"]}; o = near.get(s.get("new_ship"))
            if o and not pieces.out_of_way(self.raw("get_direction", ball_id=int(o["ball_id"])), s.get("cut_dir"), self.P.get("reach_m") or 0):
                raise Wait(f"piece {k + 1} floats where this one goes. Turn or move your ship so that side is free ({self.P.get('reach_m') or 0} m), or fly piece {k + 1} away. Mind that your ship doesn't swing into it")
    def finished(self):
        """Sections that were ready when a build was stopped: use them before making more."""
        for x in self.read("list_industry", "modules")["modules"]:
            j = x.get("job") or {}; t = {m.get("type_id") for m in j.get("makes", [])}
            if j.get("state") == "ready" and any(str(i) in B.DATA["sections"] for i in t): self.hooked("collect_output", module_id=x["module_id"])
    def build(self):
        self.preflight(); self.finished(); E = self.engine()
        last = max(s["round"] for s in self.P["sections"])
        for rnd in range(1, last + 1):
            now = lambda: [s["name"] for s in self.P["sections"] if s["round"] == rnd and s["node"] not in self.nodes and (s["on"] is None or s["on"] in self.nodes)]
            if now(): self.say(f"=== ROUND {rnd} of {last}: " + ", ".join(now())); self.make(E, now)
            if any(s["round"] == rnd and s["node"] not in self.nodes for s in self.P["sections"]) and not (self.skip and self.nodes): raise Halt(f"round {rnd} is not complete")
        self.say("=== MODULES")
        open_ = lambda hand: [m["name"] for m in self.todo() if bool(m.get("by_hand")) == hand and m["node"] in self.nodes]
        def by_hand():
            hand = open_(True)
            for _, _, typ in self.parked():      # made already
                n = MODS[str(typ)]["name"]
                if n in hand: hand.remove(n)
            return hand
        self.spare_holds(len(open_(True))); self.fit_all()
        self.make(E, lambda: open_(False), self.fit_all); self.fit_all()
        def store():
            w = self.waiting(); return [MODS[str(t)]["name"] for t, n in w.items() for _ in range(n)]
        if self.waiting(): self.say("=== STORED FOR AFTER THE CUT"); self.make(E, store)
        if self.holds == "leave": self.make(E, by_hand)      # last: each one keeps its machine occupied
        short = self.stowed(True)
        if short: self.say("Not in the new ship's hold yet: " + ", ".join(f"{n:g} x {MODS[str(t)]['name']}" for t, n in short.items()) + ". They stay in your cargo; start me again once the new ship has a Cargo Hold")
        left = self.todo(); bad = [m for m in left if not m.get("by_hand")]
        if bad and not self.skip: raise Halt("not fitted: " + ", ".join(m["name"] for m in bad) + ". Fit these by hand or start me again")
        self.links(); self.say("=== BUILT" + (" except for " + ", ".join(m["name"] for m in left) if left else "") + ". Nothing is detached yet"); self.tell_parked(); self.detach(False)

    # ---------- links and the cut ----------
    def links(self):
        """A new module may have linked itself to one of the old ship: move that link to its twin on the new ship."""
        mods = {x["module_id"]: x for x in self.modules()}; new = {i for i, x in mods.items() if (x.get("placement") or {}).get("section_id") in self.nodes.values()}
        for x in self.read("list_module_links", "modules")["modules"]:
            for other in [l["module_id"] for p in x["ports"] for l in p["linked"]] if x["module_id"] in new else []:
                if other in new or other not in mods: continue
                self.raw("unlink_modules", source_id=x["module_id"], target_id=other)
                for t in [i for i in new if mods[i]["type_id"] == mods[other]["type_id"]]:
                    if not self.raw("link_modules", source_id=x["module_id"], target_id=t).get("code"): self.say(f"{x['name']}: link moved to the new ship's own {mods[t]['type_name']}"); break
                else: self.say(f"{x['name']} was linked to your old ship's {mods[other]['type_name']} and found none on the new ship")
    def seam(self, secs):
        """(Section of the new ship, its connector) where it hangs on yours; it may hang by another one after you detached and merged it."""
        new = set(self.nodes.values()); cut = [(i, j["connector"]) for i in new for j in secs[i]["joints"] if j["section_id"] not in new]
        if len(cut) != 1: raise Halt("the new ship hangs on yours by more than one joint: detach it in the game" if cut else "the new ship is not joined to yours")
        return cut[0]
    def look_cut(self):
        """What the cut would do: {sections, modules, fuel, offline, missing, not_stored, cargo_back, links_cut}. Raises Halt when it must not happen."""
        secs = self.check_ship()
        if not self.nodes: raise Halt("nothing of the new ship is attached")
        sec, conn = self.seam(secs); r = self.raw("detach_section", section_id=sec, connector_id=conn, confirm=False); d = r.get("detail") or {}
        if d.get("reason") != "confirm_needed" or not d.get("sections_leaving"): raise Halt(f"the game does not offer the cut: {str(r.get('message', r))[:250]}")
        leave, new = {s["section_id"] for s in d["sections_leaving"]}, set(self.nodes.values())
        if leave - new: raise Halt("the cut would also take Sections that are not part of the new ship: not doing that")
        if new - leave: raise Halt("the cut would leave part of the new ship behind: not doing that")
        mine = [x for x in self.modules() if (x.get("placement") or {}).get("section_id") in new]; left = self.todo()
        if self.holds == "none": left = [m for m in left if not m.get("by_hand")]
        return {"sections": len(new), "modules": len(mine), "fuel": sum((x.get("reserve_fuel") or {}).get("fuel", 0) for x in mine), "links_cut": d.get("links_cut") or 0,
                "offline": [x["type_name"] + (f" ({x['offline_reason']})" if x.get("offline_reason") else "") for x in mine if not x.get("online") and not self.P.get("loose")],
                "missing": [m["name"] for m in left], "sections_missing": len(self.P["sections"]) - len(self.nodes), "no_way": not self.P.get("loose") and any(m["type_id"] in (B.POD, B.HATCH) for m in left), "loose": bool(self.P.get("loose")),
                "hold_missing": any(m.get("by_hand") for m in left), "not_stored": [MODS[str(t)]["name"] for t in self.stowed()], "cargo_back": len(self.own_cargo())}
    def detach(self, go):
        c = self.look_cut(); self.say(f"Would leave: {c['sections']} Sections and {c['modules']} modules. Fuel in the new ship: {c['fuel']:,.0f} kg" + ("" if c["fuel"] or c["loose"] else " (it cannot fly yet)"))
        if c["links_cut"]: self.say(f"{c['links_cut']} module links would be cut")
        if c["offline"]: self.say("Offline in the new ship: " + ", ".join(c["offline"]))
        if c["cargo_back"]: self.say(f"{c['cargo_back']} stacks of your cargo lie in the new ship's hold; they are moved back to your ship before the cut")
        if not go: self.say("Nothing was cut"); return c
        if c["no_way"]: raise Halt("the new ship has no Command Pod or no Hatch yet: not cutting")
        if not self.skip:
            if c["missing"] and c["hold_missing"] and len(c["missing"]) == sum(bool(m.get("by_hand")) for m in self.todo()): raise Halt("the new ship's Cargo Hold is not fitted yet: fit it first, or leave it out")
            if c["missing"]: raise Halt(f"{len(c['missing'])} modules of the plan are not fitted yet: not cutting")
            if c["sections_missing"]: raise Halt("not all Sections are attached yet: not cutting")
            if c["not_stored"]: raise Halt("outside modules for the new ship are not in its hold yet: not cutting")
        if self.own_cargo(True): raise Halt("some of your cargo is still in the new ship's hold and there is no room for it on your ship: not cutting")
        sec, conn = self.seam(self.sections())
        near = lambda: {o["item_id"]: o for o in self.read("list_nearby", "objects", distance=5000, skip_category_ids=[25])["objects"]}
        old = near(); self.nap = self.home; self.S["cutting"] = True; self.save()
        r = self.raw("detach_section", section_id=sec, connector_id=conn, confirm=True)
        for _ in range(12):
            if not set(self.nodes.values()) & set(self.sections()): break
            self.nap(5)
        else: self.S["cutting"] = False; self.save(); raise Halt(f"the cut did not happen: {str(r.get('message', r))[:250]}")
        self.S["detached"] = True; self.save(); self.say("DETACHED: the new ship floats beside you")
        for _ in range(6):
            new = [i for i, o in near().items() if i not in old and o.get("type_name") == "Assembly"]
            if len(new) == 1:
                self.S["new_ship"] = new[0]; o = near().get(new[0]); d = pieces.bearing(self.raw("get_direction", ball_id=int(o["ball_id"]))) if o else None
                if d: self.S["cut_dir"] = d
                self.save(); break
            self.nap(4)
        if self.waiting(): self.say("Its stored outside modules still have to be fitted: " + ", ".join(f"{n} x {MODS[str(t)]['name']}" for t, n in self.waiting().items()))

    def grounded(self):
        """Why the ignored parts keep this piece from flying, or ""."""
        return pieces.grounded(self.P["modules"], self.ignored()) if not self.P.get("loose") else ""
    def ready(self, flies):
        """Before the cut when nobody watches it: only a piece that has all of its plan. flies = it has to dock to others afterwards."""
        if flies and self.grounded(): raise Halt(self.grounded())
        c = self.look_cut()
        if c["no_way"]: raise Halt("it has no Command Pod or no Hatch yet: not detaching")
        if c["sections_missing"]: raise Halt(f"{c['sections_missing']} Sections are not attached yet: not detaching")
        if c["hold_missing"]: raise Wait("a Cargo Hold waits for you to fit it by hand, then I detach")
        if c["missing"]: raise Halt(f"{len(c['missing'])} modules are not fitted ({', '.join(dict.fromkeys(c['missing']))}): not detaching by myself. Ignore them, or press Detach yourself")
        if c["not_stored"]: raise Halt(f"{', '.join(c['not_stored'])} has to wait in the new ship's Cargo Hold, and it has none: not detaching. Ignore it, or build the Cargo Hold")
        if flies and not c["fuel"]:
            self.say("No fuel in it yet: filling the tanks from your cargo"); self.engine().refuel_all()
            if not self.look_cut()["fuel"]: raise Wait("it has no fuel, and it has to fly to the other pieces: load fuel into it, then I detach")

    # ---------- after the cut ----------
    def hop(self, ship):
        """Board one of the two ships. Right after a hop the game refuses the next one for about 10 s."""
        for _ in range(12):
            if self.read("get_ship_state", "ship_item_id")["ship_item_id"] == ship: return
            b = next((o["ball_id"] for o in self.read("list_nearby", "objects", distance=6500, skip_category_ids=[25])["objects"] if o["item_id"] == ship), None)
            r = self.raw("board_ship", ball_id=int(b)) if b else {"message": "it is not within 6.5 km"}; self.nap(5)
        raise Halt(f"could not board ship {ship}: {str(r.get('message', r))[:200]}. Use Board Ship in the space menu")
    def finish(self, go):
        if not self.S.get("new_ship"): raise Halt("I don't know which ship was cut loose")
        names = [self.P["modules"][i]["name"] for i in self.S.get("later", [])]
        self.say("To fit aboard the new ship: " + (", ".join(names) or "nothing"))
        if not names or not go: return
        if self.read("get_ship_state", "ship_item_id")["ship_item_id"] not in (self.S["ship"], self.S["new_ship"]): raise Halt("you are in another ship than these two")
        if any(s.get("pilot_name") or s.get("npc") or s.get("targeting_me") for s in self.read("list_ships", "ships")["ships"]): raise Wait("somebody is near: not leaving your ship empty")
        try:
            self.hop(self.S["new_ship"]); self.fit_all(later=True); left = self.todo(later=True)
            self.say("Everything is fitted" if not left else "Not fitted: " + ", ".join(m["name"] for m in left))
        finally: self.nap = self.home; self.hop(self.S["ship"]); self.say("Back in your own ship")
        if left: raise Halt("the new ship is not complete yet")

def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, root); import gp
    ap = argparse.ArgumentParser(); ap.add_argument("plan"); ap.add_argument("--leave", type=int, nargs="*", default=[], help="module ids of machines to leave alone"); ap.add_argument("--go", action="store_true"); ap.add_argument("--skip", action="store_true"); ap.add_argument("--only", default=""); ap.add_argument("--holds", choices=list(HOLDS)); ap.add_argument("--detach", action="store_true"); ap.add_argument("--finish", action="store_true"); a = ap.parse_args()
    slug = re.sub(r"[^\w-]+", "-", a.plan.removesuffix(".plan.json")).strip("-").lower(); f = os.path.join(root, "blueprints", slug + ".plan.json")
    if not os.path.isfile(f): sys.exit(f"No plan called {slug}. Make one with shipbot.py --name")
    lf = open(os.path.join(root, "logs", f"shipbuild-{slug}.log"), "a", encoding="utf8")
    def say(m): t = f"{time.strftime('%H:%M:%S')} {m}"; print(t, flush=True); lf.write(t + "\n"); lf.flush()
    b = Builder(load(f), os.path.join(root, "blueprints", slug + ".state.json"), gp.full, say=say, leave=a.leave, skip=a.skip or bool(a.only), holds=a.holds)
    if a.only:
        want, names = {x.strip().lower() for x in a.only.split(",")}, {m["name"] for m in b.P["modules"]}; wrong = want - {n.lower() for n in names}
        if wrong: sys.exit("Not in this ship: " + ", ".join(wrong))
        b.passed = {n for n in names if n.lower() not in want}
    try:
        if a.finish: b.finish(a.go); return
        if a.detach: b.detach(a.go)
        elif a.go: b.build()
        else: b.outline(); say("Only looked. Add --go to build")
    except Halt as e: say(f"STOPPED: {e}"); sys.exit(1)
    except KeyboardInterrupt: say("stopped by you; start again with --go to carry on"); sys.exit(1)
if __name__ == "__main__": main()
