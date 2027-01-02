"""What you mine by hand, for the mining log: which rock your beams are on, and the ore that comes into the hold meanwhile.

The game's own log says nothing about mining. So while a rock or rift is in reach this looks at the beams every few seconds, and
at the hold only once one of them cuts. Mine and the salvage lasers keep their own books: nothing is counted here while they run.
"""
import math

LOOK_S = 5                # between two looks at the beams
HOLD_S = 10               # between two looks at the hold
MODULES_S = 120           # the fitting is read again this often
REACH_M = {"rock": 15000, "rift": 40000}      # to its middle. Live 2026-12-30: Cutting Laser 10.8 km, Crude Matter Extractor 32.8 km
REST_S = 90               # no beam on it and nothing coming in for this long: done with that rock
GROUP_M = 3000            # rocks of one name this close are one asteroid, as for Mine
MOVED = 100               # more of one ore than this between two looks was moved into the hold, not mined
ORES = {"Inkstone", "Bitumen", "Greenstone", "Adamant", "Fieldstone", "Clinker", "Pyroxenite", "Brimstone", "Basalt", "Lampblack", "Bloom", "Floe",
        "Noble", "Ochre", "Peridotite", "Evaporite", "Hoarfrost"}


class HandMining:
    def __init__(self, call, memory, log):
        self.call, self.memory, self.log, self.tick = call, memory, log, None      # tick(pid, ore, units): the mining ticker listens in
        self.pid, self.rec, self.t, self.mods, self.mods_t, self.error = None, None, 0, [], -1e9, ""

    def observe(self, pid, ship, now, busy):
        """One look. busy: the app itself is mining, for this pilot."""
        if pid != self.pid:
            self.finish("another character")
            self.pid, self.mods_t = pid, -1e9
        if self.rec and (busy or not ship.get("in_space") or ship.get("solar_system_id") != self.rec["sys"]):
            self.finish("Mine took over" if busy else "left")
        if busy or not ship.get("in_space") or now - self.t < LOOK_S:
            return
        near = self.near(ship) if ship.get("position") else []
        if not near and not self.rec:
            return
        self.t = now
        e, on = self.beam(near, ship["position"], now) if near else (None, 0)
        r = self.rec
        if e and r and not self.same(e):
            self.hold(now); self.finish("another rock"); r = None
        if e and not r:
            items = self.items()
            if items is None:
                return
            r = self.rec = {"t": now, "rock": e["name"], "id": e["id"], "sys": e["sys"], "sys_name": e.get("sys_name"), "scan": {}, "lasers": on, "secs": 0,
                            "ore": {}, "beams": [], "end": "", "by_hand": True}
            self.pos, self.kind, self.was, self.hold_t, self.last, self.firing = e["pos"], e["kind"], items, now, now, False
        if not r:
            return
        if e:
            r["lasers"] = max(r["lasers"], on); self.last = now
            if not self.firing:
                r["beams"].append([0, True, False])
        self.firing = bool(e)
        if now - self.hold_t >= HOLD_S:
            self.hold(now)
        if now - self.last > REST_S:
            self.finish("done")

    def near(self, ship):
        """Rocks and rifts of this system in reach of a beam."""
        me = ship["position"]
        return [e for e in self.memory.of_system(ship.get("solar_system_id")) if not e.get("gone") and self.memory.ball_of(e["id"]) and math.dist(e["pos"], me) <= REACH_M.get(e["kind"], 15000)]

    def same(self, e):
        return e["id"] == self.rec["id"] or e["name"] == self.rec["rock"] and math.dist(e["pos"], self.pos) <= GROUP_M

    def beam(self, near, me, now):
        """(the rock or rift a beam of yours is on, how many beams are on)."""
        rift = min((e for e in near if e["kind"] == "rift"), key=lambda e: math.dist(e["pos"], me), default=None)
        if now - self.mods_t >= MODULES_S:
            m = self.call("list_modules").get("modules")
            if m is not None:
                self.mods, self.mods_t = [x for x in m if x.get("group_name") == "Extractor" and x.get("online")], now
        balls = {str(self.memory.ball_of(e["id"])): e for e in near}
        hit = []
        for m in self.mods:
            crude = "Crude" in m["type_name"]
            if not (rift if crude else any(e["kind"] != "rift" for e in near)):
                continue
            b = self.call("get_beam_state", module_id=m["module_id"])
            e = balls.get(str(b.get("hit_ball_id"))) if b.get("hitting") else None
            if not e and crude and b.get("firing"):       # a rift is no solid thing: the beam may not say what it ends on
                e = rift
            if e:
                hit.append(e)
        return (hit[0] if hit else None), len(hit)

    def items(self):
        c = self.call("list_cargo")
        if c.get("containers") is None:
            return None
        out = {}
        for i in c.get("items") or []:
            n, v = out.get(i["type_name"], (0, 0))
            out[i["type_name"]] = (n + i["quantity"], v + (i.get("volume") or 0))
        return out

    def hold(self, now):
        """Only rises count: Craft may be using ore up meanwhile."""
        new = self.items()
        self.hold_t = now
        if new is None:
            return
        for n, (q, v) in new.items():
            q0, v0 = self.was.get(n, (0, 0))
            if 0 < q - q0 <= MOVED and (n.startswith("Crude") if self.kind == "rift" else n in ORES):
                g = self.rec["ore"].setdefault(n, {"n": 0, "m3": 0})
                g["n"] = round(g["n"] + q - q0, 3); g["m3"] = round(g["m3"] + max(0, v - v0), 3)
                if self.tick:
                    self.tick(self.pid, n, q - q0)
                self.last = now
        self.was = new

    def finish(self, end):
        r, self.rec = self.rec, None
        if r and r["ore"]:
            r.update(secs=max(1, round(self.last - r["t"])), end=end)
            self.log(r)

    def status(self):
        r = self.rec
        return "" if not r else f"{r['rock']}: " + (", ".join(f"{g['n']:,.0f} {o}" for o, g in r["ore"].items()) or "nothing in the hold yet")
