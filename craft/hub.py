"""The hub's Cargo and Industry pages: every container with its stacks, and every facility with its job, all of it usable.

Light on the game: list_industry and list_recipes stop it for a second or more, so a job that is started, paused or
collected here is booked from the game's own reply instead of reading the facilities again.
"""
import re, threading, time

TOOK_LONG = re.compile(r"timeout|timed out|deadline|may or may not")
LOOT_M, NEAR_M, NEAR_MAX = 2500, 10000, 8
FEW, PACE_S, FULL_N = 5, 0.3, 8      # more stacks than this go in the background; a breath between two, so a build gets its turn; this many that don't fit in a row = full


def short(r, n=220):
    t = " ".join(str(r.get("message") or r.get("code") or "the game refused it").split())
    return t if len(t) <= n else t[:n - 1] + "…"


class Hub:
    def __init__(self, server):
        self.s = server
        self.lock = threading.Lock()          # one click at a time
        self.own = None                       # a hold read here during a build (the engine's books are left alone)
        self.near = {"t": 0, "places": [], "error": None}
        self.mv = None                        # a big move going on in the background, see many()
        self.recipes = {}                     # facility -> its recipes, for a type the engine does not follow

    def call(self, cmd, **a):
        return self.s.gp.call(cmd, **a)

    # ---------- what the pages show ----------
    def hold(self):
        """(stacks, containers, when) of the newest read of the hold."""
        e = getattr(self.s.E, "hold", None); o = self.own
        return max((h for h in (e, o) if h), key=lambda h: h[2], default=([], [], 0))

    def reset(self):
        """Another character or ship: nothing here is about it."""
        self.own = None; self.s.E.hold = None; self.recipes = {}
        if self.mv: self.mv["stop"] = True
        self.near = {"t": 0, "places": [], "error": None}

    @staticmethod
    def stack(i):
        return {"id": str(i["item_id"]), "name": i["type_name"], "q": i["quantity"], "unit": i.get("unit") or "units",
                "m3": i.get("volume") or 0, "fuel": bool(i.get("is_fuel"))}

    def cargo(self):
        items, boxes, t = self.hold()
        names, out, by = {}, [], {}
        for i in items: by.setdefault(str(i.get("container_id")), []).append(self.stack(i))
        for b in boxes: names[b.get("name")] = names.get(b.get("name"), 0) + 1
        seen = {}
        for b in boxes:
            n = b.get("name") or "Container"; seen[n] = seen.get(n, 0) + 1
            cid = str(b["container_id"])
            out.append({"id": cid, "name": f"{n} {seen[n]}" if names.get(b.get("name"), 0) > 1 else n, "used": b.get("used") or 0,
                        "capacity": b.get("capacity") or 0, "free": b.get("free") or 0, "only": bool(b.get("dedicated")), "items": by.pop(cid, [])})
        rest = [x for l in by.values() for x in l]      # a stack in a container the game didn't list
        if rest: out.append({"id": "", "name": "Elsewhere aboard", "used": 0, "capacity": 0, "free": 0, "only": False, "items": rest})
        for b in out: b["items"].sort(key=lambda x: (x["name"].lower(), -x["q"]))
        return {"t": t, "boxes": out, "near": self.near, "others": self.others()}

    def others(self):
        """Your other ships and bases as they were when you were last aboard."""
        s = self.s
        return [{"id": i, "name": x.get("name") or "ship", "system": x.get("system"), "t": x["t"],
                 "items": sorted(([n, q] for n, q in x["items"].items()), key=lambda r: r[0].lower())}
                for i, x in sorted(list(s.stores.items()), key=lambda kv: -kv[1]["t"]) if i != s.aboard["id"]]

    # ---------- finding things again ----------
    def item(self, iid):
        i = next((i for i in self.hold()[0] if str(i["item_id"]) == str(iid)), None)
        if not i: raise LookupError("that stack isn't there any more: the list has been read again")
        return i

    def module(self, mid):
        m = next((m for m in self.s.view["jobs"] if str(m.get("module_id")) == str(mid)), None)
        if not m: raise LookupError("that facility isn't on this ship")
        return m

    def place(self, pid):
        p = next((p for p in self.near["places"] if p["id"] == str(pid)), None)
        if not p: raise LookupError("that isn't in reach any more: look again")
        return p

    @staticmethod
    def amount(q, held, unit):
        """What to send for "this much of the stack": 0 is all of it."""
        if q in (None, "", 0): return 0
        q = float(q)
        if q != q or q <= 0: raise ValueError("type an amount above 0")
        if unit != "kg": q = int(q)
        if q <= 0: raise ValueError("type a whole number above 0")
        if q > held + 1e-6: raise ValueError(f"there is only {held:,.0f} of it")
        return 0 if q >= held - 1e-9 else q

    # ---------- reads ----------
    def read_hold(self):
        if self.s.work["running"]:
            c = self.call("list_cargo")
            if c.get("code"): return
            self.own = ([dict(i) for i in c.get("items", [])], list(c.get("containers", [])), time.time())
        else: self.s.E.read_cargo()

    def look_near(self):
        """Storages, cans and wrecks you can open from here, and the hold of the dock you are at. Only when asked."""
        places, seen = [], 0
        dock = self.call("list_dock_hold")
        if not dock.get("code"):
            places.append({"id": "dock", "ball": None, "kind": "dock", "name": "Dock hold", "d": 0, "items": [self.stack(i) for i in dock.get("items", [])]})
        r = self.call("list_nearby", distance=NEAR_M, skip_category_ids=[25])
        if r.get("code") and not places: self.near = {"t": time.time(), "places": [], "error": short(r)}; return
        for o in sorted(r.get("objects") or [], key=lambda o: o.get("distance") or 0):
            if seen >= NEAR_MAX: break
            what = " ".join(str(o.get(k) or "") for k in ("type_name", "group_name")).lower(); d = o.get("distance") or 0
            if o.get("emptied"): continue
            if re.search(r"storage", what): cmd = "list_storage"
            elif d <= LOOT_M and re.search(r"wreck|container|\bcan\b|cache", what): cmd = "list_container"
            else: continue
            seen += 1; g = self.call(cmd, ball_id=o["ball_id"])
            p = {"id": str(o["ball_id"]), "ball": o["ball_id"], "name": o.get("name") or o.get("type_name") or "Storage", "d": d, "items": []}
            if g.get("code"):
                if cmd == "list_container": continue
                p.update(kind="closed", why=short(g))
            else:
                p["kind"] = {"smart_storage": "smart"}.get(g.get("kind"), "storage") if cmd == "list_storage" else "loot"
                p["items"] = [dict(self.stack(dict(i, item_id=i.get("item_id") or 0)), type=i.get("type_id")) for i in g.get("items", [])]
            places.append(p)
        self.near = {"t": time.time(), "places": places, "error": None}

    def fuel(self):
        """How full the tanks are, for the Home page (which asks once a minute while it is open)."""
        v = self.call("get_vitals")
        return {"fuel": v.get("fuel") or 0, "cap": v.get("fuel_capacity") or 0}

    # ---------- cargo ----------
    def move(self, q):
        """Stacks to a container of this ship, or into a storage nearby; part of one with quantity."""
        ids, to = [str(i) for i in (q.get("items") or [])], str(q.get("to") or "")
        if not ids: raise ValueError("pick something to move first")
        near = to.startswith("near:") and self.place(to[5:])
        if near and near["kind"] != "storage":
            raise ValueError("moving into a Smart Storage Unit needs your wallet: do that in the game" if near["kind"] == "smart" else f"nothing can be put into {near['name']}")
        box = None
        if not near:
            box = next((b for b in self.hold()[1] if str(b["container_id"]) == to), None)
            if not box: raise LookupError("that container isn't on this ship")
        self.free_hands()
        if len(ids) > FEW:
            by = {str(i["item_id"]): i for i in self.hold()[0]}; rows = [by[i] for i in ids if i in by and not (box and str(by[i].get("container_id")) == to)]
            if not rows: return {"note": "it is already there"}
            size, tight = sum(i.get("volume") or 0 for i in rows), ""
            if box and box.get("free") is not None and size > box["free"] + .01: tight = f". Only {box['free']:,.0f} m³ of its {size:,.0f} m³ fits"
            send = (lambda i: self.call("put_in_storage", ball_id=near["ball"], item_id=i, quantity=0)) if near else (lambda i: self.call("move_to_container", container_id=box["container_id"], item_id=i, quantity=0))
            here = (lambda i: str(i) not in {str(x["item_id"]) for x in self.hold()[0]}) if near else (lambda i: any(str(x["item_id"]) == str(i) and str(x.get("container_id")) == to for x in self.hold()[0]))
            return self.many("move", "moved", [(i["item_id"], i["type_name"]) for i in rows], send, here, near["name"] if near else box.get("name") or "the container", bool(near), tight)
        done, bad = 0, []
        for iid in ids:
            i = self.item(iid); part = self.amount(q.get("quantity"), i["quantity"], i.get("unit")) if len(ids) == 1 else 0
            if box and str(i.get("container_id")) == to: continue
            args = {"item_id": i["item_id"], "quantity": part}
            r = self.call("put_in_storage", ball_id=near["ball"], **args) if near else self.call("move_to_container", container_id=box["container_id"], **args)
            if r.get("code"):
                bad.append(f"{i['type_name']}: {short(r, 140)}")
                if r["code"] in ("offline", "not_paired", "scope_denied", "game_not_found"): break
            else: done += 1
        return self.tally("moved", done, bad, near)

    def take(self, q):
        """Stacks out of a storage, can, wreck or dock hold nearby into the ship's cargo."""
        p = self.place(q.get("from")); ids = [str(i) for i in (q.get("items") or [])]
        if p["kind"] == "smart": raise ValueError("taking from a Smart Storage Unit needs your wallet: do that in the game")
        if not ids: raise ValueError("pick something to take first")
        have = {i["id"]: i for i in p["items"]}; done, bad = 0, []; self.free_hands()
        if len(ids) > FEW:
            send = (lambda i: self.call("take_from_dock", item_id=i)) if p["kind"] == "dock" else (lambda i: self.call("take_from_storage" if p["kind"] == "storage" else "take_from_container", ball_id=p["ball"], item_id=i, quantity=0))
            gone = lambda i: not any(x["id"] == str(i) for y in self.near["places"] if y["id"] == p["id"] for x in y["items"])
            return self.many("take", "took", [(int(i), have[i]["name"]) for i in ids if i in have], send, gone, "your cargo", True)
        for iid in ids:
            i = have.get(iid)
            if not i: bad.append("a stack that isn't there any more"); continue
            part = self.amount(q.get("quantity"), i["q"], i["unit"]) if len(ids) == 1 else 0
            if p["kind"] == "dock":
                if part: raise ValueError("a dock hold only gives whole stacks")
                r = self.call("take_from_dock", item_id=int(iid))
            else: r = self.call("take_from_storage" if p["kind"] == "storage" else "take_from_container", ball_id=p["ball"], item_id=int(iid), quantity=part)
            bad.append(f"{i['name']}: {short(r, 140)}") if r.get("code") else None
            done += not r.get("code")
        return self.tally("took", done, bad, True)

    # ---------- many stacks: in the background, one after the other ----------
    def free_hands(self):
        m = self.mv
        if m and not m["end"]: raise ValueError(f"still moving: {m['at']} of {m['n']} stacks. Stop that first")
    def many(self, what, verb, rows, send, here, to, near, tight=""):
        """The game moves one stack per order, so a full hold takes minutes. send(id) moves one, here(id) = it has arrived by the newest read."""
        m = self.mv = {"what": what, "verb": verb, "n": len(rows), "at": 0, "done": 0, "to": to, "t": time.time(), "stop": False, "end": 0, "text": "", "bad": False}
        threading.Thread(target=self.carry, args=(m, rows, send, here, near), daemon=True).start()
        return {"note": f"moving {len(rows)} stacks to {to}{tight}"}
    def carry(self, m, rows, send, here, near):
        bad, unsure, tight, why, ship = [], [], 0, "", self.s.aboard.get("id")
        def go(rows, last=False):
            nonlocal tight, why
            for i, name in rows:
                if m["stop"] or self.s.aboard.get("id") != ship: why = "stopped"; return
                r = send(i); text = f"{r.get('code')} {r.get('message')}".lower() if r.get("code") else ""
                if not last: m["at"] += 1
                if not r.get("code"): m["done"] += 1; tight = 0
                elif TOOK_LONG.search(text) and not last: unsure.append((i, name))      # it may have worked: seen at the end
                elif r["code"] in ("offline", "not_paired", "scope_denied", "game_not_found"): why = short(r, 140); return
                elif "already_there" in text or "unknown_item" in text or "already in" in text: pass      # a build used it up, or it went there with another
                else:
                    bad.append(f"{name}: {short(r, 140)}"); tight = tight + 1 if re.search(r"fit|room|space|full|capacity", text) else 0
                    if tight >= FULL_N: why = f"{m['to']} is full"; return
                time.sleep(PACE_S)
        def look():
            self.read_hold()
            if near: self.look_near()
        try:
            go(rows); look()
            left = [x for x in unsure if not here(x[0])]; m["done"] += len(unsure) - len(left)
            if left and not why: go(left, True); look()
            elif left: bad += [f"{n}: the game did not answer" for _, n in left]
        except Exception as e: why = f"that didn't work: {e}"[:160]
        m["text"] = f"{m['verb']} {m['done']} of {m['n']} stacks to {m['to']}" + (f", then {why}" if why else "") + (". Not done: " + "; ".join(bad[:2]) + (f" and {len(bad) - 2} more" if len(bad) > 2 else "") if bad else "")
        m["bad"] = bool(bad or why); m["end"] = time.time(); self.s.log("by hand: " + m["text"])
    def moving(self):
        """For the page: how far a big move is."""
        m = self.mv
        if not m or m["end"] and time.time() - m["end"] > 60: return None
        took = time.time() - m["t"]; return {**{k: m[k] for k in ("what", "n", "at", "done", "to", "stop", "text", "bad", "t")}, "end": bool(m["end"]), "left": round(took / m["at"] * (m["n"] - m["at"])) if m["at"] >= 3 and not m["end"] else None}
    def movestop(self, q):
        if self.mv: self.mv["stop"] = True
        return {"note": "stopping the move after this stack"}

    def tally(self, verb, done, bad, near=False):
        self.read_hold()
        if near: self.look_near()
        note = f"{verb} {done} stack{'' if done == 1 else 's'}"
        if bad: return {"code": "partly" if done else "refused", "message": (note + ". " if done else "") + "Not done: " + "; ".join(bad[:3]) + (f" and {len(bad) - 3} more" if len(bad) > 3 else "")}
        return {"note": note if done else "it is already there"}

    def split(self, q):
        i = self.item(q.get("item")); part = self.amount(q.get("quantity"), i["quantity"], i.get("unit"))
        if not part: raise ValueError("type less than the whole stack")
        return self.after(self.call("split_stack", item_id=i["item_id"], quantity=part), f"split {part:,.0f} off {i['type_name']}")

    def merge(self, q):
        near = q.get("near") and self.place(q["near"])
        if near and near["kind"] != "storage": raise ValueError("this one has no Stack All")
        r = self.after(self.call("stack_all", **({"ball_id": near["ball"]} if near else {})), "stacks of the same type merged")
        if near and not r.get("code"): self.look_near()
        return r

    def jettison(self, q):
        ids = [self.item(i)["item_id"] for i in (q.get("items") or [])[:200]]
        if not ids: raise ValueError("pick something to jettison first")
        if q.get("sure") is not True: raise ValueError("press Jettison twice")
        return self.after(self.call("jettison", item_ids=[str(i) for i in ids]), f"jettisoned {len(ids)} stack{'' if len(ids) == 1 else 's'} into one can: anyone can take it")

    def after(self, r, note):
        self.read_hold()
        if r.get("code"): return {"code": r["code"], "message": short(r)}
        return {"note": note}

    # ---------- industry ----------
    def free_hand(self, m):
        """While the queue is being built, only facilities it leaves alone are yours to use here."""
        if self.s.work["running"] == "build" and int(m["module_id"]) not in self.s.E.skip:
            raise PermissionError("the queue is using this one: set it to Leave alone before a build, or stop the build")
        if self.s.work["running"] == "ship build" and self.s.SHIPS.E and int(m["module_id"]) not in self.s.SHIPS.E.skip:
            raise PermissionError("the ship builder is using this one: stop it first")

    def book(self, m, job):
        """Put a job on the page from the game's reply, so the facilities needn't be read again."""
        mid = m["module_id"]; old = m.get("job") or {}
        for k in [k for k in self.s.ENDS if k[0] == mid]: self.s.ENDS.pop(k, None)
        if job is not None:
            job = {**{k: v for k, v in old.items() if job.get("job_id") in (None, old.get("job_id"))}, **job}
        self.s.on_read(jobs=[dict(x, job=job) if x["module_id"] == mid else x for x in self.s.view["jobs"]])

    def job_in(self, r):
        """The job in a pause, resume or stop reply, wherever the game put it."""
        return r["job"] if isinstance(r.get("job"), dict) else {k: r[k] for k in ("job_id", "state", "runs", "runs_done", "runs_produced", "seconds_left", "paused_by", "makes", "recipe") if k in r}

    def recipe_list(self, q):
        """What a facility can make, from the list the engine already holds; asked from the game only for a type it doesn't."""
        m = self.module(q.get("module")); mid = m["module_id"]; E = self.s.E; ft = E.TYPES.get(mid)
        rows = [r for r in E.REC.values() if ft in r["facs"]] if ft in E.FAC else self.recipes.get(mid)
        if rows is None:
            r = self.call("list_recipes", module_id=mid)
            if r.get("code"): return {"code": r["code"], "message": short(r)}
            rows = self.recipes[mid] = [dict(x, facs={ft: x.get("max_runs", 1)}) for x in r.get("recipes") or []]
        have = {}
        for i in self.hold()[0]: have[i["type_name"]] = have.get(i["type_name"], 0) + i["quantity"]
        out = []
        for r in rows:
            can = r["facs"].get(ft) or 1
            for i in r["inputs_per_run"]:
                n = have.get(i["name"], 0) if i.get("type_id") else max((have.get(t["type_name"], 0) for t in i.get("qualifying_types", [])), default=0)
                can = min(can, int(n / i["per_run"] + 1e-9) if i.get("per_run") else can)
            o = (r.get("outputs_per_run") or [{}])[0]
            out.append({"id": r["recipe_id"], "name": r["name"], "makes": o.get("name"), "per": o.get("per_run"), "unit": o.get("unit"), "kind": r.get("kind"),
                        "max": r["facs"].get(ft) or 1, "can": can, "s": r.get("run_seconds")})
        return {"recipes": sorted(out, key=lambda r: (not r["can"], str(r["makes"] or r["name"]).lower()))}

    def recipe(self, q):
        """One recipe with every stack that fits each input, and what the game would make of its own pick."""
        m = self.module(q.get("module")); rid = int(q.get("recipe"))
        r = self.call("list_recipes", module_id=m["module_id"], recipe_id=rid)
        if r.get("code") or not r.get("recipes"): return {"code": r.get("code") or "none", "message": short(r)}
        r = r["recipes"][0]
        ins = [{"name": i["name"].replace("Any item carrying · ", "Any item with "), "per": i.get("per_run"), "unit": i.get("unit"), "covers": i.get("runs_covered"),
                "stacks": [{"id": str(s["item_id"]), "name": s.get("type_name"), "q": s.get("quantity")} for s in i.get("stacks", [])]} for i in r["inputs_per_run"]]
        return {"id": rid, "name": r["name"], "kind": r.get("kind"), "max": r.get("max_runs") or 1, "inputs": ins}

    def picks(self, q):
        runs = int(q.get("runs") or 0)
        if runs < 0: raise ValueError("type a number of runs")
        return {"module_id": self.module(q.get("module"))["module_id"], "recipe_id": int(q.get("recipe")), "runs": runs, "item_ids": [str(i) for i in (q.get("items") or [])][:512]}

    def preview(self, q):
        r = self.call("preview_recipe", **self.picks(q))
        if r.get("code"): return {"code": r["code"], "message": short(r, 400)}
        return {"runs": r.get("runs"), "max": r.get("max_runs"), "s": r.get("seconds"),
                "makes": [{"name": o.get("type_name"), "q": o.get("quantity"), "skipped": bool(o.get("skipped")),
                           "changes": [{"name": c.get("name"), "change": str(c.get("change")), "better": c.get("better")} for c in (o.get("changes") or [])[:12]]} for o in r.get("outputs", [])]}

    def start(self, q):
        m = self.module(q.get("module")); self.free_hand(m); a = self.picks(q)
        if m.get("job"): raise ValueError("it already has a job: collect or stop that one first")
        r = self.call("start_job", **a)
        if r.get("code") or not (r.get("started") or r.get("job") or r.get("outputs")):
            lost = TOOK_LONG.search(short(r, 999).lower())
            if lost: self.s.seen_jobs["t"] = 0; self.s.view["t"] = 0      # it may have started: look
            self.read_hold()
            return {"code": r.get("code") or "not_started", "message": "the game didn't answer in time: checking whether it started" if lost else short(r, 400)}
        job = dict(r["job"]) if isinstance(r.get("job"), dict) else {}
        job.setdefault("job_id", r.get("job_id") or f"here-{time.time()}")
        for k, v in (("state", "running"), ("recipe", next((x["name"] for x in self.s.E.REC.values() if x["recipe_id"] == a["recipe_id"]), "")), ("recipe_id", a["recipe_id"]),
                     ("runs", r.get("runs") or a["runs"] or 1), ("seconds_left", r.get("seconds")), ("makes", [o for o in r.get("outputs", []) if not o.get("skipped")])):
            if job.get(k) is None: job[k] = v
        self.book(m, job); self.read_hold()
        return {"note": r.get("note") or f"started: {job['runs']} run{'' if job['runs'] == 1 else 's'}"}

    def on_job(self, q, cmd, note, **a):
        m = self.module(q.get("module")); self.free_hand(m)
        r = self.call(cmd, module_id=m["module_id"], **a)
        if r.get("code"): return {"code": r["code"], "message": short(r)}
        self.book(m, self.job_in(r)); return {"note": note}

    def pause(self, q): return self.on_job(q, "pause_job", "paused")

    def resume(self, q): return self.on_job(q, "resume_job", "running again")

    def stop_job(self, q):
        now = bool(q.get("now"))
        if now and q.get("sure") is not True: raise ValueError("press it twice: the run in progress is lost")
        return self.on_job(q, "stop_job", "stopped: Collect gives back what wasn't used" if now else "stops after this run", **({"now": True} if now else {}))

    def collect(self, q):
        m = self.module(q.get("module")); self.free_hand(m)
        r = self.call("collect_output", module_id=m["module_id"])
        if r.get("code"):
            t = short(r)
            return {"code": r["code"], "message": "the hold is too full for it: move or jettison something, or press Drop in a can" if "DestinationFull" in str(r) else
                    "a finished Section: place it on your ship in the game" if "deliver" in t.lower() else t}
        makes = ", ".join(f"{x['quantity']:,.0f} {x['type_name']}" for x in ((m.get("job") or {}).get("makes") or [])[:3])
        self.book(m, None); self.read_hold(); return {"note": f"collected {makes}" if makes else "collected"}

    def drop_job(self, q):
        if q.get("sure") is not True: raise ValueError("press it twice")
        m = self.module(q.get("module")); self.free_hand(m)
        r = self.call("jettison_industry_items", module_id=m["module_id"])
        if r.get("code"): return {"code": r["code"], "message": short(r)}
        self.book(m, None); return {"note": "dropped in a can beside the ship: anyone can take it"}

    def read(self, q):
        self.read_hold(); return {"note": "read again"}

    def near_now(self, q):
        self.look_near(); return {"note": f"{len(self.near['places'])} found" if self.near["places"] else self.near["error"] or "nothing to open within reach"}

    def look_jobs(self, q):
        """The pilot asked: read the facilities now, whatever it costs."""
        if self.s.work["running"]: return {"note": "the build reads them by itself"}
        self.s.seen_jobs["t"] = 0; self.s.view["t"] = 0; return {"note": "reading the facilities…"}

    CMDS = {"hub_read": read, "hub_near": near_now, "hub_jobs": look_jobs, "hub_move": move, "hub_take": take, "hub_split": split, "hub_merge": merge, "hub_jettison": jettison,
            "hub_recipes": recipe_list, "hub_recipe": recipe, "hub_preview": preview, "hub_start": start, "hub_pause": pause, "hub_resume": resume, "hub_stop": stop_job,
            "hub_movestop": movestop, "hub_collect": collect, "hub_drop": drop_job}

    def act(self, req):
        fn = self.CMDS.get(req.get("cmd"))
        if not fn: return {"code": "unknown", "message": "unknown command"}
        if not self.lock.acquire(timeout=15): return {"code": "busy", "message": "still busy with the last click"}
        try:
            r = fn(self, req)
            if r.get("note") and req["cmd"] not in ("hub_read", "hub_near", "hub_jobs"): self.s.log("by hand: " + r["note"])
            return r
        except LookupError as e:
            try: self.read_hold()
            except Exception: pass
            return {"code": "gone", "message": str(e).strip("'\"")}
        except (ValueError, TypeError, PermissionError) as e: return {"code": "no", "message": str(e)}
        except Exception as e: return {"code": "failed", "message": f"that didn't work: {e}"[:200]}
        finally: self.lock.release()
