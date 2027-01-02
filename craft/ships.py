"""The hub's Ship page: load a fit from the Fitting Tool, build it joined to your ship, cut it loose.
shipbot.py plans it and shipbuild.py builds it; this keeps the plans and runs both as tasks of the app (one at a time, with its Stop button)."""
import collections, json, os, re, time
import engine as eng
import needs, pieces, shipbot, shipbuild as SB, shipview

KINDS = ("ship plan", "ship build", "ship check", "ship detach", "ship finish", "ship join")


MUST = {"Command Pod", "Hatch"}      # without them it can't be detached
SECTIONS = {s["name"] for s in shipbot.B.DATA["sections"].values()}


WAIT_S = 15      # how often it looks whether it can go on


class Ships:
    def __init__(self, server):
        self.s = server; self.dir = os.path.join(server.DATA, "ships"); self.joints = os.path.join(self.dir, "joints.json")
        self.said = collections.deque(maxlen=60); self.E = self.b = self.cut = None; self.doing = self.waits = self.told = None; self.bk = 0; self.cache = {}; self.need = {"key": None, "id": None, "row": None, "t": 0}; self.own, self.own_t = None, 0

    # ---------- the plans on file ----------
    def opts(self):
        o = self.s.settings.get("ships") or {}
        return {"open": o.get("open"), "skip": bool(o.get("skip", True)), "auto": bool(o.get("auto", True)), "holds": o.get("holds") if o.get("holds") in SB.HOLDS else "leave", "goals": o.get("goals") if isinstance(o.get("goals"), dict) else {}, "ignore": o.get("ignore") if isinstance(o.get("ignore"), dict) else {}}
    def ignored(self, slug): return set(self.opts()["ignore"].get(slug) or []) - MUST
    def goals_of(self, slug):
        """The stats picked for a part of this ship, by its name; all Sections share theirs."""
        def of(name):
            g = self.opts()["goals"].get(slug) or {}; return dict(g.get("Sections" if name in SECTIONS else name) or {})
        return of
    def set(self, **a):
        self.s.settings["ships"] = {**self.opts(), **a}; self.s.save_settings()
    def file(self, slug, kind):
        if not re.fullmatch(r"[a-z0-9_-]{1,60}", str(slug or "")): raise LookupError("no such ship")
        return os.path.join(self.dir, f"{slug}.{kind}.json")
    def slugs(self):
        try: return sorted(f[:-10] for f in os.listdir(self.dir) if f.endswith(".plan.json"))
        except OSError: return []
    def read(self, slug, kind):
        """The file as it is now, read again only when it changed."""
        f = self.file(slug, kind)
        try: t = os.stat(f).st_mtime_ns
        except OSError: return None
        if self.cache.get(f, (None,))[0] != t:
            try: self.cache[f] = (t, SB.load(f))
            except (OSError, ValueError): return self.cache.get(f, (None, None))[1]
        return self.cache[f][1]
    def plan(self, slug):
        p = self.read(slug, "plan")
        if not p: raise LookupError("that ship isn't here any more")
        return p

    # ---------- a ship built in pieces: each has its own record, the first one the usual file ----------
    @staticmethod
    def kind(k): return f"piece{k + 1}" if k else "state"
    def records(self, slug, p): return [self.read(slug, self.kind(k)) or {} for k in range(len(p.get("pieces") or [0]))]
    def at(self, slug, p=None):
        """Which piece is being built: the first one that isn't cut loose. None = all of them are."""
        p = p or self.plan(slug); return next((k for k, S in enumerate(self.records(slug, p)) if not S.get("detached")), None) if p.get("pieces") else 0
    def part(self, slug, k):
        """The plan of one piece (or of the whole ship)."""
        p = self.plan(slug); return {**p, **p["pieces"][k or 0]} if p.get("pieces") else p

    # ---------- what the page shows ----------
    def view(self):
        o = self.opts(); L = self.slugs(); out = {"list": [], "open": None, "skip": o["skip"], "auto": o["auto"], "holds": o["holds"], "hold_texts": SB.HOLDS, "said": list(self.said)[-40:], "doing": self.doing}
        for g in L:
            p = self.read(g, "plan")
            if p: out["list"].append({"id": g, "name": p["name"], "state": self.whole(g, p)})
        g = o["open"] if any(x["id"] == o["open"] for x in out["list"]) else (out["list"][0]["id"] if out["list"] else None)
        if g: out["open"] = self.show(g); out["goals"] = o["goals"].get(g) or {}
        if g and self.doing == g: out["making"] = self.making()
        if g and self.need["id"] == g: out["needs"] = self.need["row"]
        if self.E and self.s.work["running"] == "ship build": out["waiting"] = self.E.waiting; out["short"] = self.E.last_shopping if self.E.waiting == "waiting for materials" else None
        if self.waits: out["waiting"], out["short"] = self.waits, None
        return out
    def making(self):
        """What the crafting is on right now, step by step: [{"name", "qty", "done", "steps"}]. Steps as on the Build page; an item it hasn't come to has none yet."""
        E = self.E
        if not E or self.s.work["running"] != "ship build": return []
        try: return [{"name": E.out_name(q[0]), "qty": q[1], "done": bool((E.progs.get(n) or {}).get("finished")), "steps": E.steps_view([], n)} for n, q in enumerate(list(getattr(E, "queue", None) or []))]
        except (RuntimeError, KeyError): return []      # it was changing just then: the next look has it
    def needs_step(self):
        """Work out again what the open ship still takes, when the hold, the jobs or the ship changed. Never asks the game."""
        s = self.s; E = self.E or s.E; snap = E.snap; g = self.opts()["open"]; L = self.slugs(); g = g if g in L else L[0] if L else None
        if not g or not snap or not s.work["loaded"] or s.work["running"] in ("ship plan", "ship detach", "ship finish", "ship join"): return
        p = self.read(g, "plan"); R = self.records(g, p); holds = self.opts()["holds"] != "none"
        if self.b and self.doing == g: R[self.bk] = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in list(self.b.S.items())}
        J = {m.get("module_id"): m.get("job") for m in s.view["jobs"]}
        goals, no = self.goals_of(g), self.ignored(g); key = (g, p.get("t"), holds, E.rev, json.dumps(self.opts()["goals"].get(g)), sorted(no), s.work["running"] == "ship build", json.dumps([[sorted(S.get("nodes") or {}), sorted(S.get("fitted") or []), bool(S.get("detached")), bool(S.get("joined"))] for S in R]),
               sorted((x["type_name"], round(x["quantity"])) for j in J.values() for x in ((j or {}).get("makes") or [])), sorted((n, round(v)) for n, v in snap[1].items()))
        if key == self.need["key"] or self.need["id"] == g and time.time() - self.need["t"] < 10: return
        c = E.counter(); parts = [self.part(g, k) for k in range(len(R))]; row = c and needs.work_out(c, J, needs.rounds(parts, R, holds, no), len(parts), goals)
        if row: row["time"] = {**t, "t": time.time(), "live": s.work["running"] == "ship build"} if (t := needs.times(E.counter(), J, s.view["jobs"], s.ENDS, time.time(), needs.rounds(parts, R, holds, no), goals, (eng.BATCH, eng.MIN_JOB_S, eng.LEND_S))) else None
        self.need = {"key": key, "id": g, "row": row, "t": time.time()}
    def needs_loop(self):
        while True:
            try: self.needs_step()
            except Exception as e:      # the page then shows what the plan said
                self.need = {"key": None, "id": None, "row": None, "t": 0}; self.s.log(f"could not work out what the ship still takes: {e!r}"[:200]); time.sleep(60)
            time.sleep(1)
    @staticmethod
    def stage(S): return "detached" if S.get("detached") else "building" if S.get("nodes") else "planned"
    def whole(self, g, p):
        R = self.records(g, p)
        if not p.get("pieces"): return self.stage(R[0])
        return "joined" if all(S.get("detached") for S in R) and all(S.get("joined") for S in R[1:]) else "pieces" if any(S.get("detached") for S in R) else "building" if any(S.get("nodes") for S in R) else "planned"
    def show(self, g):
        top = self.read(g, "plan"); k = self.at(g, top); R = self.records(g, top); last = len(R) - 1; p = self.part(g, last if k is None else k); S = R[last if k is None else k]; live = self.b.S if self.b and self.doing == g and self.bk == (last if k is None else k) else S
        row = [{"n": i + 1, "sections": len(x["sections"]), "modules": len(x["modules"]), "mass_t": x["mass_t"], "state": "joined" if s.get("joined") else "loose" if s.get("detached") else "building" if s.get("nodes") else "planned", "turned": s.get("turned") if s.get("joined") else None,
                "clear": [c + 1 for c in x.get("clear") or []]} for i, (x, s) in enumerate(zip(top.get("pieces") or [], R))]
        nodes, fitted, later = set(live.get("nodes") or {}), set(live.get("fitted") or []), set(live["later"] if "later" in live else p.get("later") or [])
        rows, no, inside = {}, self.ignored(g), {}
        for i, m in enumerate(p["modules"]):
            x = inside.setdefault(m["node"], {}).setdefault(m["name"], {"name": m["name"], "n": 0, "fitted": 0, "ignored": m["name"] in no}); x["n"] += 1; x["fitted"] += i in fitted
            r = rows.setdefault(m["name"], {"name": m["name"], "n": 0, "fitted": 0, "later": 0, "ignored": m["name"] in no, "must": m["name"] in MUST, "hold": bool(m.get("by_hand")), "cant": m["name"] in p.get("cant", []), "short": [re.sub(r"\s*\(as .*", "", x) for x in p["short"].get(m["name"], [])]})
            r["n"] += 1; r["fitted"] += i in fitted; r["later"] += i in later and i not in fitted
        place = live.get("place") or p["place"]
        return {"id": g, "name": top["name"], "stage": self.stage(live), "t": p.get("t"), "can_replan": bool(p.get("fit")) and not any(s.get("nodes") for s in R), "pieces": row, "piece": None if k is None else k + 1, "reach_m": p.get("reach_m"), "to_join": sum(r["state"] == "loose" for r in row[1:]), "stored": [top["pieces"][0]["modules"][i]["name"] for i in R[0].get("later", []) if i not in (R[0].get("fitted") or [])] if row else [], "place": place and {k: place.get(k) for k in ("on", "connector_id", "gap_m", "risk", "upright")},
                "sections": [{"node": s["node"], "name": s["name"], "round": s["round"], "on": str(s["node"]) in nodes, "mods": list(inside.get(s["node"], {}).values())} for s in p["sections"]], "modules": list(rows.values()), "caps": p["caps"], "mass_t": p["mass_t"],
                "parts": p["parts"], "minutes": p["minutes"], "busiest": p["busiest"], "ores": p["shopping"]["ores"], "cant": p["shopping"]["cant"], "stop": p["stop"], "warn": p["warn"],
                "later": [p["modules"][i]["name"] for i in sorted(later - fitted)], "new_ship": bool(live.get("new_ship")), "grounded": pieces.grounded(self.part(g, 0)["modules"], no) if row and not R[0].get("new_ship") else "", "cut": self.cut[1] if self.cut and self.cut[0] == g else None}

    # ---------- tasks ----------
    def say(self, m):
        m = m.strip()
        if self.told and self.said and self.said[-1]["m"] == m: return      # the same words again on every look while it waits
        self.waits = None
        self.said.append({"t": time.time(), "m": m}); self.s.log("ship: " + m)
    def nap(self, t):
        if self.s.E.stop.wait(t): raise eng.Stopped()
    def task(self, kind, slug, fn):
        """Run fn as the app's one task; what stops it is told in plain words."""
        def go():
            self.doing = slug
            try: return fn()
            except (SB.Halt, shipbot.CantPlan, LookupError) as e:      # a piece that could not be joined is a Halt too
                self.say(f"Stopped: {e}"); return {"text": str(e)[:300], "cls": "bad"}
            finally:
                if self.b and self.b.nodes: self.b.save()      # how far it got, for the page
                self.doing = self.b = self.E = self.waits = self.told = None
        r = self.s.run(kind, go)
        if r.get("started"): self.cut = None
        return r
    def call(self, cmd, **a):
        r = self.s.gp.call(cmd, **a)
        if cmd == "list_sections" and r.get("sections"): self.own, self.own_t = r["sections"], time.time()      # the picture goes by what the builder reads anyway
        return r
    def scene(self):
        """The picture of the ship on the page. Only an idle app asks the game for the Sections, once a minute at most."""
        o = self.opts(); L = self.slugs(); g = o["open"] if o["open"] in L else L[0] if L else None; p = g and self.read(g, "plan")
        if not p: return {"sections": []}
        if not self.s.work["running"] and self.s.work["loaded"] and time.time() - self.own_t > 60: self.own_t = time.time(); self.call("list_sections")
        if not self.own: return {"sections": [], "wait": True}
        k = self.at(g, p); b = self.b if self.doing == g and self.bk == (k or 0) else None
        if k is None: return {"sections": []}
        P = self.part(g, k); S = b.S if b else self.records(g, p)[k]
        try:
            with open(self.joints, encoding="utf8") as f: turns = json.load(f)
        except (OSError, ValueError): turns = {}
        return shipview.scene(self.own, turns, {**P, "build": p["build"]}, S.get("place") or P.get("place"), {} if S.get("detached") else dict(S.get("nodes") or {}))
    def patient(self, cmd, **a):
        """For the planner: a busy game drops a read now and then."""
        for n in range(3):
            r = self.call(cmd, **a)
            if not r.get("code") and (r.get("items") or cmd != "list_cargo" or n == 2): return r
            self.nap(4)
        return r
    def engine(self, call):
        s = self.s; E = eng.Engine(call, lambda m: s.log("   " + m), skip=s.settings["skip"], book=s.BOOK)
        def on_read(**k):      # the other pages go by these reads too
            s.E.hold, s.E.last_have = E.hold, E.last_have; s.on_read(**k)
        E.on_read, E.stop, self.E = on_read, s.E.stop, E
        return E
    def builder(self, slug, skip=None, k=0):
        o = self.opts(); s = self.s; k = k or 0; self.b = None      # never the last one's record under this one's number
        self.b = SB.Builder(json.loads(json.dumps(self.part(slug, k))), self.file(slug, self.kind(k)), self.call, say=self.say, nap=self.nap, home=time.sleep, joints=self.joints, skip=o["skip"] if skip is None else skip, holds=o["holds"],
                            engine=self.engine, leave={int(i) for i in s.settings["skip"]}, minutes=float(s.settings["minutes"]), keep=bool(s.settings["keep"]), before=self.records(slug, self.plan(slug))[:k], goals=self.goals_of(slug), ignored=lambda: self.ignored(slug))
        self.bk = k; return self.b

    def do_plan(self, text, name, slug):
        s = self.s; s.who()
        if not s.fresh(): raise shipbot.CantPlan(s.view["error"] or "no printers or Assemblers on this ship")
        self.say(f"Planning {name}"); p = shipbot.make_plan(self.patient, text, name, s.E, self.joints); p.update(fit=text, t=time.time())
        os.makedirs(self.dir, exist_ok=True)
        for st in (self.file(slug, self.kind(k)) for k in range(pieces.MOST)):
            if os.path.isfile(st): os.remove(st)      # only ever one without a Section attached, see ship_plan
        SB.write(self.file(slug, "plan"), p); self.set(open=slug)
        if p["pieces"]: self.say(f"{name} is too big to hang on your ship in one go: it is built in {len(p['pieces'])} pieces")
        if p["stop"]: return {"text": f"{name} can't be built here: " + "; ".join(p["stop"]), "cls": "bad"}
        n = len(p["short"]) + len(p["cant"]); self.say(f"{name} is planned" + (f"; {n} of its parts can't be made with what you carry" if n else ""))
        return {"text": f"{name} is planned" + (f". Short of material for {n} kinds of parts" if n else ""), "cls": "warn" if n else "good"}
    def patiently(self, fn):
        """fn(), again and again while it waits for something the pilot has to do, or for somebody to leave."""
        while True:
            try: r = fn(); self.waits = self.told = None; return r
            except SB.Wait as e:
                m = re.sub(r",? (and|then) press this again", "", str(e))
                if m != self.told: self.say(f"Waiting: {m}")
                self.waits = self.told = m; self.nap(WAIT_S)
    def do_all(self, slug):
        """Every piece built and detached, then you board the first one and it takes up the others."""
        p = self.plan(slug); many = bool(p.get("pieces")); alone = lambda: not self.opts()["auto"]
        if many and self.at(slug, p) == 0 and (why := pieces.grounded(p["pieces"][0]["modules"], self.ignored(slug))): self.say(f"Piece 1 won't be detached like this: {why}")
        while (k := self.at(slug, p)) is not None:
            b = self.builder(slug, k=k); self.patiently(b.build)
            if alone(): left = b.todo(); return {"text": f"{b.P['name']} is built" + (f", {len(left)} modules left out" if left else "") + ". It is still joined to your ship", "cls": "warn" if left else "good"}
            self.say(f"Detaching {f'piece {k + 1}' if many else b.P['name']} by itself"); b = self.builder(slug, False, k); self.patiently(lambda: b.ready(many and k == 0)); b.detach(True)
            if not many: break
        R = self.records(slug, p)
        if R[0].get("new_ship") and not any(r.get("joined") for r in R[1:]) and self.stored(p, R[0]):
            b = self.builder(slug); self.patiently(lambda: b.finish(True)); b.save()
        if not many: return {"text": f"{p['name']} is its own ship now and floats beside you", "cls": "good"}
        if alone(): return {"text": "every piece is built: join them", "cls": "good"}
        while self.patiently(lambda: self.do_join(slug))["left"]: pass
        return {"text": f"{p['name']} is whole. You are aboard it, and your own ship floats beside it", "cls": "good"}
    def stored(self, p, S):
        mods = (p["pieces"][0] if p.get("pieces") else p)["modules"]; no = self.ignored(self.doing); return [mods[i]["name"] for i in S.get("later") or [] if i not in (S.get("fitted") or []) and mods[i]["name"] not in no]
    def do_build(self, slug):
        if self.opts()["auto"]: os.makedirs(self.dir, exist_ok=True); return self.do_all(slug)
        os.makedirs(self.dir, exist_ok=True); k = self.at(slug)
        if k is None: raise LookupError("every piece is built: join them")
        b = self.builder(slug, k=k); b.build(); left = b.todo()
        return {"text": f"{b.P['name']} is built" + (f", {len(left)} modules left out" if left else "") + ". It is still joined to your ship", "cls": "warn" if left else "good"}
    def do_check(self, slug):
        c = self.builder(slug, k=self.at(slug)).look_cut(); self.b.save(); self.cut = (slug, {**c, "t": time.time()})
        return {"text": "This is what would leave. Nothing is cut yet", "cls": "good"}
    def do_detach(self, slug):
        b = self.builder(slug, True, self.at(slug)); b.detach(True)
        return {"text": f"{b.P['name']} floats beside you" if self.plan(slug).get("pieces") else f"{b.P['name']} is its own ship now and floats beside you", "cls": "good"}
    def do_join(self, slug):
        p = self.plan(slug); R = json.loads(json.dumps(self.records(slug, p))); self.b = None      # its record is written by the Joiner from here on
        left = pieces.Joiner(p, R, self.call, lambda k: SB.write(self.file(slug, self.kind(k)), R[k]), self.say, self.nap, time.sleep).join()
        if left is None: return {"text": "there is no loose piece to join", "cls": "warn", "left": 0}
        return {"text": f"{p['name']} is whole. You are aboard it" if not left else f"joined. {left} more to go", "cls": "good", "left": left}
    def do_finish(self, slug):
        b = self.builder(slug); b.finish(True); b.save()
        return {"text": f"everything is fitted on {b.P['name']}, and you are back in your own ship", "cls": "good"}

    # ---------- clicks ----------
    def act(self, req):
        try: return self.CMDS[req["cmd"]](self, req) if req.get("cmd") in self.CMDS else {"code": "unknown", "message": "unknown command"}
        except LookupError as e: return {"code": "gone", "message": str(e).strip("'\"")}
        except (TypeError, ValueError, OSError) as e: return {"code": "no", "message": str(e)[:200]}
    def c_plan(self, req):
        """A new fit (fit, name), or the one on file again (id)."""
        if req.get("id"): p = self.plan(req["id"]); text, name, slug = p.get("fit"), p["name"], req["id"]
        else:
            text, name = str(req.get("fit") or "").strip(), " ".join(str(req.get("name") or "").split())[:40]
            if not text: return {"code": "no", "message": "paste the link of a ship from the Fitting Tool first"}
            if len(text) > 200000: return {"code": "no", "message": "that is too long to be a ship"}
            try: shipbot.read_fit(text)      # a wrong link is told at once, without asking the game
            except shipbot.CantPlan as e: return {"code": "no", "message": str(e)}
            have = self.slugs()
            if not name: name = next(f"Ship {n}" for n in range(1, 999) if f"ship-{n}" not in have)
            slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")[:50] or next(f"ship-{n}" for n in range(1, 999) if f"ship-{n}" not in have)
        if any((self.read(slug, self.kind(k)) or {}).get("nodes") for k in range(pieces.MOST)): return {"code": "no", "message": f"{name} has Sections attached already: give this one another name"}
        return self.task("ship plan", slug, lambda: self.do_plan(text, name, slug))
    def c_build(self, req):
        p = self.plan(req.get("id"))
        if (self.read(req["id"], "state") or {}).get("detached"): pass      # merged back by hand: the builder finds that out itself
        if p["stop"]: return {"code": "no", "message": "; ".join(p["stop"])}
        return self.task("ship build", req["id"], lambda: self.do_build(req["id"]))
    def c_check(self, req): self.plan(req.get("id")); return self.task("ship check", req["id"], lambda: self.do_check(req["id"]))
    def c_detach(self, req):
        self.plan(req.get("id"))
        if not req.get("sure"): return {"code": "no", "message": "press it a second time to detach"}
        if not self.cut or self.cut[0] != req["id"] or time.time() - self.cut[1]["t"] > 600: return {"code": "no", "message": "look at what would leave first"}
        return self.task("ship detach", req["id"], lambda: self.do_detach(req["id"]))
    def c_finish(self, req):
        if not req.get("sure"): return {"code": "no", "message": "press it a second time"}
        self.plan(req.get("id")); return self.task("ship finish", req["id"], lambda: self.do_finish(req["id"]))
    def c_join(self, req):
        if not self.plan(req.get("id")).get("pieces"): return {"code": "no", "message": "this ship is built in one piece"}
        if not req.get("sure"): return {"code": "no", "message": "press it a second time"}
        return self.task("ship join", req["id"], lambda: self.do_join(req["id"]))
    def c_open(self, req): self.plan(req.get("id")); self.set(open=req["id"]); return {"ok": True}
    def c_set(self, req):
        if "skip" in req: self.set(skip=bool(req["skip"]))
        if "auto" in req: self.set(auto=bool(req["auto"]))
        if "holds" in req:
            if req["holds"] not in SB.HOLDS: return {"code": "no", "message": "unknown setting"}
            self.set(holds=req["holds"])
        return {"ok": True}
    def c_goals(self, req):
        """The stats picked for one part, or for "Sections"."""
        self.plan(req.get("id")); g = req.get("goals") if isinstance(req.get("goals"), dict) else {}; all_ = self.opts()["goals"]; mine = {**(all_.get(req["id"]) or {}), str(req.get("part"))[:80]: {str(k)[:80]: 3 if v == 3 else 1 for k, v in list(g.items())[:20] if v in (1, 3)}}
        self.set(goals={**all_, req["id"]: {k: v for k, v in mine.items() if v}}); return {"ok": True}
    def c_ignore(self, req):
        """Leave one kind of module out of this ship (on=False: build it after all)."""
        self.plan(req.get("id")); n, on, all_ = str(req.get("part"))[:80], bool(req.get("on")), self.opts()["ignore"]
        if on and n in MUST: return {"code": "no", "message": f"the ship can't be detached without its {n}"}
        mine = set(all_.get(req["id"]) or []) - {n} | ({n} if on else set()); self.set(ignore={**all_, req["id"]: sorted(mine)})
        return {"note": f"{n} is {'left out of this ship' if on else 'built again'}"}
    def c_forget(self, req):
        p = self.plan(req.get("id"))
        if not req.get("sure"): return {"code": "no", "message": "press it a second time"}
        if self.s.work["running"] in KINDS: return {"code": "busy", "message": f"{self.s.work['running']} is running: Stop it first"}
        for k in ("plan", *map(self.kind, range(pieces.MOST))):
            f = self.file(req["id"], k)
            if os.path.isfile(f): os.remove(f)
        self.set(goals={k: v for k, v in self.opts()["goals"].items() if k != req["id"]}, ignore={k: v for k, v in self.opts()["ignore"].items() if k != req["id"]}); self.cut = None; return {"note": f"{p['name']} is off the list; nothing in the game changed"}
    def c_nocut(self, req): self.cut = None; return {"ok": True}
    CMDS = {"ship_nocut": c_nocut, "ship_plan": c_plan, "ship_build": c_build, "ship_check": c_check, "ship_detach": c_detach, "ship_finish": c_finish, "ship_join": c_join, "ship_open": c_open, "ship_set": c_set, "ship_goals": c_goals, "ship_ignore": c_ignore, "ship_forget": c_forget}
