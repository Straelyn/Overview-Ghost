"""The hub's Ship page: load a fit from the Fitting Tool, build it joined to your ship, cut it loose.
shipbot.py plans it and shipbuild.py builds it; this keeps the plans and runs both as tasks of the app (one at a time, with its Stop button)."""
import collections, json, os, re, time
import engine as eng
import shipbot, shipbuild as SB

KINDS = ("ship plan", "ship build", "ship check", "ship detach", "ship finish")


class Ships:
    def __init__(self, server):
        self.s = server; self.dir = os.path.join(server.DATA, "ships"); self.joints = os.path.join(self.dir, "joints.json")
        self.said = collections.deque(maxlen=60); self.E = self.b = self.cut = None; self.doing = None; self.cache = {}

    # ---------- the plans on file ----------
    def opts(self):
        o = self.s.settings.get("ships") or {}
        return {"open": o.get("open"), "skip": bool(o.get("skip", True)), "holds": o.get("holds") if o.get("holds") in SB.HOLDS else "leave"}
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

    # ---------- what the page shows ----------
    def view(self):
        o = self.opts(); L = self.slugs(); out = {"list": [], "open": None, "skip": o["skip"], "holds": o["holds"], "hold_texts": SB.HOLDS, "said": list(self.said)[-40:], "doing": self.doing}
        for g in L:
            p = self.read(g, "plan")
            if p: out["list"].append({"id": g, "name": p["name"], "state": self.stage(self.read(g, "state") or {})})
        g = o["open"] if any(x["id"] == o["open"] for x in out["list"]) else (out["list"][0]["id"] if out["list"] else None)
        if g: out["open"] = self.show(g)
        if self.E and self.s.work["running"] == "ship build": out["waiting"] = self.E.waiting; out["short"] = self.E.last_shopping if self.E.waiting == "waiting for materials" else None
        return out
    @staticmethod
    def stage(S): return "detached" if S.get("detached") else "building" if S.get("nodes") else "planned"
    def show(self, g):
        p, S = self.read(g, "plan"), self.read(g, "state") or {}; live = self.b.S if self.b and self.doing == g else S
        nodes, fitted, later = set(live.get("nodes") or {}), set(live.get("fitted") or []), set(live["later"] if "later" in live else p.get("later") or [])
        rows = {}
        for i, m in enumerate(p["modules"]):
            r = rows.setdefault(m["name"], {"name": m["name"], "n": 0, "fitted": 0, "later": 0, "hold": bool(m.get("by_hand")), "cant": m["name"] in p.get("cant", []), "short": [re.sub(r"\s*\(as .*", "", x) for x in p["short"].get(m["name"], [])]})
            r["n"] += 1; r["fitted"] += i in fitted; r["later"] += i in later and i not in fitted
        place = live.get("place") or p["place"]
        return {"id": g, "name": p["name"], "stage": self.stage(live), "t": p.get("t"), "can_replan": bool(p.get("fit")) and not nodes, "place": place and {k: place.get(k) for k in ("on", "connector_id", "gap_m", "risk", "upright")},
                "sections": [{"name": s["name"], "round": s["round"], "on": str(s["node"]) in nodes} for s in p["sections"]], "modules": list(rows.values()), "caps": p["caps"], "mass_t": p["mass_t"],
                "parts": p["parts"], "minutes": p["minutes"], "busiest": p["busiest"], "ores": p["shopping"]["ores"], "cant": p["shopping"]["cant"], "stop": p["stop"], "warn": p["warn"],
                "later": [p["modules"][i]["name"] for i in sorted(later - fitted)], "new_ship": bool(live.get("new_ship")), "cut": self.cut[1] if self.cut and self.cut[0] == g else None}

    # ---------- tasks ----------
    def say(self, m):
        m = m.strip()
        self.said.append({"t": time.time(), "m": m}); self.s.log("ship: " + m)
    def nap(self, t):
        if self.s.E.stop.wait(t): raise eng.Stopped()
    def task(self, kind, slug, fn):
        """Run fn as the app's one task; what stops it is told in plain words."""
        def go():
            self.doing = slug
            try: return fn()
            except (SB.Halt, shipbot.CantPlan, LookupError) as e: self.say(f"Stopped: {e}"); return {"text": str(e)[:300], "cls": "bad"}
            finally:
                if self.b and self.b.nodes: self.b.save()      # how far it got, for the page
                self.doing = self.b = self.E = None
        r = self.s.run(kind, go)
        if r.get("started"): self.cut = None
        return r
    def call(self, cmd, **a): return self.s.gp.call(cmd, **a)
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
    def builder(self, slug, skip=None):
        o = self.opts(); s = self.s
        self.b = SB.Builder(json.loads(json.dumps(self.plan(slug))), self.file(slug, "state"), self.call, say=self.say, nap=self.nap, home=time.sleep, joints=self.joints, skip=o["skip"] if skip is None else skip, holds=o["holds"],
                            engine=self.engine, leave={int(i) for i in s.settings["skip"]}, minutes=float(s.settings["minutes"]), keep=bool(s.settings["keep"]))
        return self.b

    def do_plan(self, text, name, slug):
        s = self.s; s.who()
        if not s.fresh(): raise shipbot.CantPlan(s.view["error"] or "no printers or Assemblers on this ship")
        self.say(f"Planning {name}"); p = shipbot.make_plan(self.patient, text, name, s.E, self.joints); p.update(fit=text, t=time.time())
        os.makedirs(self.dir, exist_ok=True); st = self.file(slug, "state")
        if os.path.isfile(st): os.remove(st)      # only ever one without a Section attached, see ship_plan
        SB.write(self.file(slug, "plan"), p); self.set(open=slug)
        if p["stop"]: return {"text": f"{name} can't be built here: " + "; ".join(p["stop"]), "cls": "bad"}
        n = len(p["short"]) + len(p["cant"]); self.say(f"{name} is planned" + (f"; {n} of its parts can't be made with what you carry" if n else ""))
        return {"text": f"{name} is planned" + (f". Short of material for {n} kinds of parts" if n else ""), "cls": "warn" if n else "good"}
    def do_build(self, slug):
        os.makedirs(self.dir, exist_ok=True); b = self.builder(slug); b.build(); left = b.todo()
        return {"text": f"{b.P['name']} is built" + (f", {len(left)} modules left out" if left else "") + ". It is still joined to your ship", "cls": "warn" if left else "good"}
    def do_check(self, slug):
        c = self.builder(slug).look_cut(); self.b.save(); self.cut = (slug, {**c, "t": time.time()})
        return {"text": "This is what would leave. Nothing is cut yet", "cls": "good"}
    def do_detach(self, slug):
        b = self.builder(slug, True); b.detach(True)
        return {"text": f"{b.P['name']} is its own ship now and floats beside you", "cls": "good"}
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
        if (self.read(slug, "state") or {}).get("nodes"): return {"code": "no", "message": f"{name} has Sections attached already: give this one another name"}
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
    def c_open(self, req): self.plan(req.get("id")); self.set(open=req["id"]); return {"ok": True}
    def c_set(self, req):
        if "skip" in req: self.set(skip=bool(req["skip"]))
        if "holds" in req:
            if req["holds"] not in SB.HOLDS: return {"code": "no", "message": "unknown setting"}
            self.set(holds=req["holds"])
        return {"ok": True}
    def c_forget(self, req):
        p = self.plan(req.get("id"))
        if not req.get("sure"): return {"code": "no", "message": "press it a second time"}
        if self.s.work["running"] in KINDS: return {"code": "busy", "message": f"{self.s.work['running']} is running: Stop it first"}
        for k in ("plan", "state"):
            f = self.file(req["id"], k)
            if os.path.isfile(f): os.remove(f)
        self.cut = None; return {"note": f"{p['name']} is off the list; nothing in the game changed"}
    def c_nocut(self, req): self.cut = None; return {"ok": True}
    CMDS = {"ship_nocut": c_nocut, "ship_plan": c_plan, "ship_build": c_build, "ship_check": c_check, "ship_detach": c_detach, "ship_finish": c_finish, "ship_open": c_open, "ship_set": c_set, "ship_forget": c_forget}
