"""Remembers every asteroid and rift the overview has listed, per solar system. Kept in rocks-seen.json, only on this PC.

A rock is known again by its place: the same name at the same spot. Its ball id is only trusted while the grid stays loaded.
"""
import json, math, os, threading, time, uuid
from sigmem import thing

SPOT_M = 1500              # a rock's listed distance is to its surface, so its spot is this rough (plus "off")
NEAR_M = 15000             # this close, a rock that is still there is always listed...
GONE_S = 12                # ...so one missing for this long is mined out
SLOW_MPS = 300             # only judged while the ship isn't rushing by
KEEP_MAX = 8000            # over all systems; the ones gone and seen longest ago go first
SAVE_S = 60
SHOW_MAX = 300             # rows sent to the page for one system
GROUPS = {"Asteroid": "rock", "Rift": "rift"}


def family(name):
    """"Shocked Grist" -> "Grist"."""
    return str(name or "").split(" ")[-1]


def holds(mix):
    """The analyzer's shares in words, biggest first."""
    return ", ".join(f"{m} {s:.0%}" if s >= 0.01 else f"{m} {s:.1%}" for m, s in sorted(mix.items(), key=lambda kv: -kv[1])[:6])


class Memory:
    def __init__(self, path):
        self.path, self.lock, self.all, self.saved_t, self.error, self.dirty = path, threading.RLock(), {}, 0, "", False
        self.reset()
        try:
            with open(path, encoding="utf-8") as f:
                for e in json.load(f)["entries"]:
                    e = self._clean(e)
                    self.all[e["id"]] = e
        except FileNotFoundError:
            pass
        except Exception:                                 # unreadable: set it aside instead of saving over it
            self.all = {}
            try:
                os.replace(path, path + time.strftime(".broken-%Y%m%d-%H%M%S"))
            except OSError:
                pass

    @staticmethod
    def _clean(e):
        return {"id": str(e["id"]), "sys": int(e["sys"]), "sys_name": str(e.get("sys_name") or ""), "name": str(e["name"]),
                "kind": "rift" if e.get("kind") == "rift" else "rock", "pos": [float(v) for v in e["pos"]], "off": float(e.get("off") or 0),
                "first": float(e["first"]), "seen": float(e["seen"]), "gone": e.get("gone"),
                "mix": {str(k): float(v) for k, v in (e.get("mix") or {}).items()}, "share": float(e.get("share") or 0),
                "map": [{"at": [float(v) for v in q["at"]], "got": {str(k): int(n) for k, n in q["got"].items()}} for q in e.get("map") or []]}

    def reset(self):
        """Another character or system: the ball ids no longer mean anything. The remembered rocks stay."""
        with self.lock:
            self.sys, self.live, self.missing, self.me = None, {}, {}, None       # live: ball -> entry id

    def _save(self):
        if len(self.all) > KEEP_MAX:
            on = set(self.live.values())
            old = sorted((e for e in self.all.values() if e["id"] not in on), key=lambda e: (not e["gone"], e["seen"]))
            for e in old[:len(self.all) - KEEP_MAX]:
                del self.all[e["id"]]
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "entries": list(self.all.values())}, f, ensure_ascii=False)
            os.replace(tmp, self.path)
            self.error = ""
        except OSError as e:                              # the overview must go on without it
            self.error = f"rocks not saved: {e}"
        self.saved_t, self.dirty = time.time(), False

    def observe(self, ship, objects, now, whole=True, sys_name=None):
        """objects: the overview's own rows. whole: nothing was left out of them. Returns {ball id: entry}."""
        me, sysid = ship.get("position"), ship.get("solar_system_id")
        if not me or not sysid:
            return {}
        with self.lock:
            if sysid != self.sys:
                self.reset()
                self.sys = sysid
            self.me = me
            rows = {}
            for o in objects:
                t = thing(o, me) if o.get("group_name") in GROUPS else None
                if t:
                    t.update(kind=GROUPS[o["group_name"]], name=str(o.get("name") or o.get("type_name"))[:80])
                    rows[t["ball"]] = t
            live = {b: i for b, i in self.live.items() if b in rows and i in self.all and self.all[i]["name"] == rows[b]["name"]}
            fresh, new = [b for b in rows if b not in live], False
            if fresh:
                taken, pairs = set(live.values()), []
                here = [e for e in self.all.values() if e["sys"] == sysid and e["id"] not in taken]
                for b in fresh:
                    t = rows[b]
                    for e in here:
                        if e["name"] == t["name"]:
                            d = math.dist(e["pos"], t["pos"])
                            if d <= SPOT_M + e["off"] + t["off"]:
                                pairs.append((d, b, e["id"]))
                for d, b, i in sorted(pairs):             # the closest pairs first: pieces of a Shocked rock lie side by side
                    if b not in live and i not in taken:
                        live[b] = i; taken.add(i)
                for b in fresh:
                    if b not in live:
                        t = rows[b]
                        e = {"id": uuid.uuid4().hex[:12], "sys": sysid, "sys_name": "", "name": t["name"], "kind": t["kind"], "pos": t["pos"],
                             "off": t["off"], "first": now, "seen": now, "gone": None, "mix": {}, "share": 0.0, "map": []}
                        self.all[e["id"]] = e; live[b] = e["id"]; new = True
            for b, i in live.items():
                e, t = self.all[i], rows[b]
                if t["off"] <= e["off"]:                  # the closest look gives the best spot
                    e.update(pos=t["pos"], off=t["off"])
                if e["gone"]:
                    e["gone"] = None; new = True
                e.update(seen=now, sys_name=sys_name or e["sys_name"])
            self.live = live
            new |= self._look_for_gone(me, ship, now, whole)
            if new or self.dirty or (live and time.time() - self.saved_t > SAVE_S):
                self._save()
            return {b: self.all[i] for b, i in live.items()}

    def _look_for_gone(self, me, ship, now, whole):
        if not whole or math.hypot(*(ship.get("velocity") or [0, 0, 0])) > SLOW_MPS:
            self.missing = {}
            return False
        on, missing, found = set(self.live.values()), {}, False
        for e in self.all.values():
            if e["sys"] != self.sys or e["gone"] or e["id"] in on or math.dist(me, e["pos"]) + e["off"] > NEAR_M:
                continue
            since = self.missing.get(e["id"], now)
            if now - since >= GONE_S:
                e["gone"] = now; found = True
            else:
                missing[e["id"]] = since
        self.missing = missing
        return found

    def scanned(self, ball, analysis):
        """Keep what the Material Analyzer found on a rock that is listed right now."""
        with self.lock:
            e = self.all.get(self.live.get(str(ball)))
            share = analysis.get("analyzed_share") or 0
            if not e or not analysis.get("materials") or share <= e["share"]:      # a wiped analysis doesn't undo a better one
                return
            mix = {}
            for m in analysis["materials"]:
                n = str(m.get("type_name") or m.get("material") or "?")
                mix[n] = mix.get(n, 0) + float(m.get("share") or 0)
            e.update(mix=mix, share=share)
            self.dirty = True

    def placed(self, ball, centre):
        """The rock's true middle: the list only gives the distance to its surface."""
        with self.lock:
            e = self.all.get(self.live.get(str(ball)))
            if e:
                e.update(pos=[float(v) for v in centre], off=0.0)
                self.dirty = True

    def map_of(self, ball):
        with self.lock:
            e = self.all.get(self.live.get(str(ball)))
            return list(e["map"]) if e else []

    def set_map(self, ball, rockmap):
        with self.lock:
            e = self.all.get(self.live.get(str(ball)))
            if e:
                e["map"] = rockmap[-400:]
                self._save()

    # ---------- for the page, Mine and Craft ----------
    def _view(self, e):
        return dict({k: e[k] for k in ("id", "sys", "sys_name", "name", "kind", "pos", "seen", "gone", "mix", "share")},
                    family=family(e["name"]), holds=holds(e["mix"]), mapped=len(e["map"]), live=e["id"] in self.live.values())

    def of_system(self, sysid):
        with self.lock:
            rows = [e for e in self.all.values() if e["sys"] == sysid and not e["gone"]]
            if len(rows) > SHOW_MAX:
                rows.sort(key=(lambda e: math.dist(self.me, e["pos"])) if self.me and sysid == self.sys else (lambda e: -e["seen"]))
            return [self._view(e) for e in rows[:SHOW_MAX]]

    def info(self, sysid):
        with self.lock:
            n = {}
            for e in self.all.values():
                if e["gone"]:
                    continue
                s = n.setdefault(e["sys"], {"sys": e["sys"], "name": "", "n": 0, "scanned": 0, "seen": 0})
                s.update(name=e["sys_name"] or s["name"], n=s["n"] + 1, scanned=s["scanned"] + bool(e["mix"]), seen=max(s["seen"], e["seen"]))
            return {"here": self.of_system(sysid) if sysid else [], "error": self.error, "n": n.get(sysid, {}).get("n", 0),
                    "systems": sorted((s for s in n.values() if s["sys"] != sysid), key=lambda s: -s["seen"])}

    def known(self):
        """Every rock still thought to be there, in all systems."""
        with self.lock:
            return [self._view(e) for e in self.all.values() if not e["gone"]]

    def get(self, eid):
        with self.lock:
            e = self.all.get(eid)
            return self._view(e) if e else None

    def ball_of(self, eid):
        with self.lock:
            return next((b for b, i in self.live.items() if i == eid), None)

    def forget(self, eid):
        with self.lock:
            if self.all.pop(eid, None) is None:
                return False
            self.live = {b: i for b, i in self.live.items() if i != eid}
            self._save()
            return True

    def clear(self, sysid):
        with self.lock:
            ids = {i for i, e in self.all.items() if e["sys"] == sysid}
            for i in ids:
                del self.all[i]
            self.live = {b: i for b, i in self.live.items() if i not in ids}
            if ids:
                self._save()
            return len(ids)
