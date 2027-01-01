"""Remembers scan signatures per solar system, and what each one turned out to be. Kept in signatures.json, only on this PC.

The game never says which object a signature became, so that is worked out: a signature goes away and, at its spot,
an object appears that wasn't listed before (or the other way round, when a scan wears off).
What the game's own data showed (2026-12-29):
- a lone signature's center sits on a 10 km grid, so it stays put however the ship moves; a group's is its members' average
- scan_id and title stay the same while the same objects are in it, and change when objects join or leave
- the blur radius of one signature changes from read to read, so it says little about the center

Kept for learning which signatures are worth a scan: the strongest bars, how near the ship came, how many reads it was
in, the site, and how far off and how strong it was when it resolved. hint() tells what signatures of that size turned
out to be before, counted from this list alone.
"""
import json, math, os, re, threading, time, uuid

CELL_M = 10000             # the grid lone signatures sit on
GROUP_M = 30000            # how far from a group's center its members are looked for, at least
SAME_M = 1500              # two centers closer than this are the same spot (plus what the ship's speed adds)
ID_M = 25000               # the same id this far from where it was is still the same thing
MOVER_S = 60               # and at any distance when it was seen this recently (ships and drones move)
EARLY_S = 8                # an object may be listed this long before its signature is seen to be gone
LATE_S = 15                # and this long after
KEEP_MAX = 3000            # over all systems; the oldest ones never identified go first
WHAT_MAX = 20
SITE_M = 1e7               # signatures farther from the ship than this aren't put down to the site it is at
HINT_MIN_N = 20            # no hint from fewer identified signatures of that size
HINT_SHARE = 0.5           # and only for what at least this share of them held
SIZES = ((1, 1), (2, 5), (6, 10 ** 9))      # how many objects a signature stands for, as the hints count them
KINDS = (("wreck", "wrecks"), ("drone", "drones"), ("conservator structure", "Watchers"), ("debris", "wrecks"), ("salvage", "wrecks"),
         ("container", "loot"), ("asteroid", "rocks"), ("regolith", "rocks"), ("modular", "ships"))      # words in a group's name; the first that fits
SAVE_S = 60                # "last seen" times alone are written this often; anything else at once


def _dir(az, el):
    a, e = math.radians(az), math.radians(el)
    return [math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)]


def _point(me, u, d):
    return [me[i] + u[i] * d for i in range(3)]


def thing(o, me):
    """What is kept of an overview row: its name and where it is. None for rows without a place."""
    if o.get("ghost") or o.get("scenery") or o.get("azimuth") is None or o.get("elevation") is None or o.get("distance") is None:
        return None
    name = o.get("pilot_name") or o.get("name") or o.get("type_name")
    if not name:
        return None
    return {"ball": str(o.get("ball_id")), "name": str(name)[:80], "type": str(o.get("type_name") or "")[:80],
            "group": str(o.get("group_name") or "")[:80], "pos": _point(me, _dir(o["azimuth"], o["elevation"]), o["distance"]),
            "d": o["distance"], "off": o["distance"] * 0.002}            # bearings come in steps of 0.1 degree


def reading(sg, me, slack):
    """A signature as the game lists it, with its center as a point in the system."""
    d, dist = sg.get("direction"), sg.get("distance")
    if not d or dist is None:
        return None
    bars = sg.get("bars")
    return {"scan_id": str(sg.get("scan_id")), "title": str(sg.get("title") or "Signature")[:40], "count": int(sg.get("count") or 1),
            "bars": {str(k)[:12]: round(float(v), 3) for k, v in bars.items() if isinstance(v, (int, float))} if isinstance(bars, dict) else {},
            "blur": round(sg.get("radius") or 0), "pos": _point(me, d, dist), "slack": slack, "d": dist}


def in_cell(sig, th):
    """Is this object in the grid cell the lone signature stands for?"""
    return all(abs(sig["pos"][i] - th["pos"][i]) <= CELL_M / 2 + 1000 + th["off"] + sig["slack"] for i in range(3))


def fits(sig, th):
    if sig["count"] == 1 and in_cell(sig, th):
        return True
    return math.dist(sig["pos"], th["pos"]) <= max(sig["blur"], CELL_M if sig["count"] == 1 else GROUP_M) + th["off"] + sig["slack"]


def label(e):
    """What a remembered signature is, in words, or "" while unknown."""
    names = {}
    for w in e["what"]:
        names[w["name"]] = names.get(w["name"], 0) + 1
    if not names:
        return ""
    if e["count"] < len(e["what"]):                       # more things fit than there are in it
        return "= " + next(iter(names)) if len(names) == 1 else "one of: " + ", ".join(names)
    text = ", ".join(n + (f" \u00d7{k}" if k > 1 else "") for n, k in names.items())
    if e["count"] > len(e["what"]):
        return "includes " + text
    return ("= " if e["sure"] else "likely ") + text


def kind(w):
    g = w["group"].lower()
    if g == "spawn container":                            # Freighter Wreck, Damaged Drifting Cache: never a drone you shot
        return "loot"
    return next((k for word, k in KINDS if word in g), "other things")


def size(count):
    return next(i for i, (a, b) in enumerate(SIZES) if a <= count <= b)


def stronger(a, b):
    return {k: max(a.get(k, 0), b.get(k, 0)) for k in {**a, **b}}


class Memory:
    def __init__(self, path):
        self.path, self.lock, self.all, self.saved_t, self.error = path, threading.RLock(), {}, 0, ""
        self.odds = None                                  # what each size turned out to be; worked out again after a change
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
        what = [{"ball": str(w["ball"]), "name": str(w["name"]), "type": str(w.get("type") or ""), "group": str(w.get("group") or ""),
                 "pos": [float(v) for v in w["pos"]]} for w in e["what"]]
        at = e.get("at")
        return {"peak": dict(e.get("peak") or e.get("bars") or {}), "near": e.get("near"), "looks": int(e.get("looks") or 0), "site": str(e.get("site") or ""),
                "at": {"d": float(at["d"]), "bars": dict(at.get("bars") or {})} if at else None,
                "id": str(e["id"]), "sys": int(e["sys"]), "sys_name": str(e.get("sys_name") or ""), "title": str(e["title"]),
                "aka": [str(a) for a in e.get("aka") or []], "scan_id": str(e["scan_id"]), "count": int(e["count"]),
                "bars": dict(e.get("bars") or {}), "blur": e.get("blur") or 0, "pos": [float(v) for v in e["pos"]], "slack": float(e.get("slack") or 0),
                "first": float(e["first"]), "seen": float(e["seen"]), "what": what, "sure": bool(e.get("sure")), "known": e.get("known")}

    def reset(self):
        """Forget what is on the grid right now (another character, another system). The remembered entries stay."""
        with self.lock:
            self.sys = None
            self.things = None                            # ball -> thing, from the last pass
            self.came, self.went = [], []                 # (t, thing) listed / no longer listed, for a short while
            self.live = {}                                # entry id -> its last reading
            self.live_t = 0
            self.since = {}                               # entry id -> since when it has been live without a break
            self.waiting = {}                             # entry id -> {"sig", "t": last seen live, "until"}

    # ---------- saving ----------
    def _save(self):
        self.odds = None
        if len(self.all) > KEEP_MAX:
            old = sorted((e for e in self.all.values() if e["id"] not in self.live), key=lambda e: (bool(e["what"]), e["seen"]))
            for e in old[:len(self.all) - KEEP_MAX]:
                del self.all[e["id"]]
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "entries": list(self.all.values())}, f, ensure_ascii=False)
            os.replace(tmp, self.path)
            self.error = ""
        except OSError as e:                              # the overview must go on without it
            self.error = f"not saved: {e}"
        self.saved_t = time.time()

    # ---------- one pass ----------
    def observe(self, ship, objects, sigs, now, dt=0.0, whole=True, sys_name=None, site=None):
        """objects: the overview's rows. sigs: a fresh list_signatures list, or None when it wasn't read this pass.
        dt: seconds between the ship's position and the signature read. whole: the rows are the full list.
        site: the name of the site the ship is at, when known.
        Returns {scan_id: entry} for the signatures live right now."""
        me, sysid = ship.get("position"), ship.get("solar_system_id")
        if not me or not sysid:
            return {}
        with self.lock:
            if sysid != self.sys:
                self.reset()
                self.sys = sysid
            self._watch_things(me, objects, now, whole)
            changed = False
            if sigs is not None:
                v = ship.get("velocity") or [0, 0, 0]
                at = [me[i] + v[i] * dt for i in range(3)]
                slack = math.hypot(*v) * 0.5              # half a second of travel: reads aren't instant
                changed = self._read_sigs([r for r in (reading(s, at, slack) for s in sigs) if r], now, sys_name, site)
            changed |= self._work_out(now)
            if changed or (self.live and time.time() - self.saved_t > SAVE_S):
                self._save()
            return {r["scan_id"]: self.all[i] for i, r in self.live.items() if i in self.all}

    def _watch_things(self, me, objects, now, whole):
        cur = {t["ball"]: t for t in (thing(o, me) for o in objects) if t}
        if self.things is not None:                       # the first pass shows what was there all along
            self.came += [(now, t) for b, t in cur.items() if b not in self.things]
            if whole:
                self.went += [(now, t) for b, t in self.things.items() if b not in cur]
        self.things = cur
        self.came = [x for x in self.came if now - x[0] <= EARLY_S + LATE_S + 30]
        self.went = [x for x in self.went if now - x[0] <= LATE_S and x[1]["ball"] not in cur]

    def _read_sigs(self, sigs, now, sys_name, site=None):
        changed, taken, live = False, set(), {}
        here = [e for e in self.all.values() if e["sys"] == self.sys]
        found = {}
        for n, s in enumerate(sigs):                      # the same id first, for all of them
            best = None
            for e in here:
                if e["id"] in taken or s["scan_id"] != e["scan_id"]:
                    continue
                gap = math.dist(e["pos"], s["pos"])
                if (gap <= ID_M + s["slack"] or now - e["seen"] <= MOVER_S) and (best is None or gap < best[0]):
                    best = (gap, e)
            if best:
                found[n] = best[1]; taken.add(best[1]["id"])
        for n, s in enumerate(sigs):                      # then another id at the very same spot (after a relog, say)
            if n in found:
                continue
            for e in here:
                if e["id"] not in taken and e["id"] not in self.live and e["count"] == s["count"] \
                        and math.dist(e["pos"], s["pos"]) <= SAME_M + s["slack"] + e["slack"]:
                    found[n] = e; taken.add(e["id"])
                    if e["title"] != s["title"] and e["title"] not in e["aka"]:
                        e["aka"] = (e["aka"] + [e["title"]])[-8:]
                    e.update(scan_id=s["scan_id"], title=s["title"], sure=False)      # same spot, but could be a neighbor
                    changed = True
                    break
        for n, s in enumerate(sigs):
            e = found.get(n)
            if not e:
                e = {"id": uuid.uuid4().hex[:12], "sys": self.sys, "sys_name": "", "title": s["title"], "aka": [], "scan_id": s["scan_id"],
                     "pos": s["pos"], "slack": s["slack"], "first": now, "what": [], "sure": False, "known": None,
                     "peak": {}, "near": None, "looks": 0, "site": "", "at": None}
                self.all[e["id"]] = e
                changed = True
            if s["slack"] <= e["slack"] or math.dist(e["pos"], s["pos"]) > SAME_M + s["slack"] + e["slack"]:
                e.update(pos=s["pos"], slack=s["slack"])  # the reading taken at the lowest speed is the best one
            e.update(count=s["count"], bars=s["bars"], blur=s["blur"], seen=now, sys_name=sys_name or e["sys_name"],
                     peak=stronger(e["peak"], s["bars"]), near=s["d"] if e["near"] is None else min(e["near"], s["d"]), looks=e["looks"] + 1)
            if site and s["d"] <= SITE_M:
                e["site"] = site
            live[e["id"]] = s
            self.waiting.pop(e["id"], None)
            if not e["what"] or not e["sure"]:
                changed |= self._was_resolved(e, s, now)
        for i, s in self.live.items():
            if i not in live and i in self.all:
                self.waiting[i] = {"sig": s, "t": self.live_t, "since": self.since.get(i, self.live_t), "until": now + LATE_S}
        self.since = {i: self.since.get(i, now) for i in live}
        self.live, self.live_t = live, now
        return changed

    def _name(self, e, things, now, add, sure=True):
        old = [w for w in e["what"] if w["ball"] not in {t["ball"] for t in things}] if add else []
        e["what"] = (old + [{k: t[k] for k in ("ball", "name", "type", "group", "pos")} for t in things])[-WHAT_MAX:]
        e.update(sure=sure, known=now)

    def _was_resolved(self, e, s, now):
        """A signature is new here: is it an object that was on the list a moment ago, whose scan wore off?"""
        if e["id"] in self.live and now - self.since.get(e["id"], now) > LATE_S:
            return False
        near = [t for _, t in self.went if fits(s, t)]
        if s["count"] == 1:
            near = [t for t in near if in_cell(s, t)]     # exact, or not at all
        if not near:
            return False
        self._name(e, near, now, add=s["count"] > 1)
        self.went = [x for x in self.went if x[1] not in near]
        return True

    def _work_out(self, now):
        """Objects that just appeared, against the signatures that just went away (or groups that are still there)."""
        changed = False
        open_ = {i: {"sig": s, "since": self.since[i], "group": True} for i, s in self.live.items() if s["count"] > 1}
        open_.update(self.waiting)
        got = {}
        for x in self.came:
            t_came, t = x
            fit = []
            for i, w in open_.items():
                s, gone = w["sig"], not w.get("group")
                if i not in self.all or t_came <= w["since"] or (gone and t_came < w["t"] - EARLY_S) or not fits(s, t):
                    continue
                exact = s["count"] == 1 and in_cell(s, t)
                fit.append(((exact, gone, -math.dist(s["pos"], t["pos"])), i))
            if fit:
                (exact, _, _), i = max(fit)
                got.setdefault(i, []).append((exact, x))
        for i, rows in got.items():
            e, w = self.all[i], open_[i]
            if w["sig"]["count"] == 1:
                exact = any(r[0] for r in rows)
                rows = [r for r in rows if r[0] == exact]  # in its own grid cell beats somewhere in the blur
                if not exact and e["what"] and e["sure"]:
                    continue                              # known already: a passer-by doesn't rename it
                self._name(e, [x[1] for _, x in rows], now, add=w.get("named") == exact, sure=exact)
                w["named"] = exact
            else:
                self._name(e, [x[1] for _, x in rows], now, add=True)
            if w["sig"]["count"] == 1 or not e["at"]:     # a group: when its first member came out
                e["at"] = {"d": min(x[1]["d"] for _, x in rows), "bars": w["sig"]["bars"]}
            used = {id(x) for _, x in rows}
            self.came = [x for x in self.came if id(x) not in used]
            changed = True
        for i, w in list(self.waiting.items()):
            if now <= w["until"]:
                continue
            del self.waiting[i]
            e = self.all.get(i)
            if not e or e["what"]:
                continue
            # it went away without turning into anything: did it join (or split off into) a group at the same place?
            heir = min((self.all[j] for j, s in self.live.items() if j in self.all and self.since[j] >= w["t"]
                        and math.dist(s["pos"], w["sig"]["pos"]) <= CELL_M * 1.5 + s["slack"]),
                       key=lambda h: math.dist(h["pos"], e["pos"]), default=None)
            if heir:
                heir["aka"] = [a for a in dict.fromkeys(heir["aka"] + e["aka"] + [e["title"]]) if a != heir["title"]][-8:]
                heir.update(first=min(heir["first"], e["first"]), peak=stronger(heir["peak"], e["peak"]), looks=heir["looks"] + e["looks"],
                            near=min((v for v in (heir["near"], e["near"]) if v is not None), default=None), site=heir["site"] or e["site"])
                del self.all[i]
                changed = True
        return changed

    # ---------- what it may be ----------
    def _odds(self):
        """Per size: (how many were identified for sure, {kind: how many of them held it})."""
        with self.lock:
            if self.odds is None:
                self.odds = [[0, {}] for _ in SIZES]
                for e in self.all.values():
                    if e["what"] and e["sure"]:
                        o = self.odds[size(e["count"])]
                        o[0] += 1
                        for k in {kind(w) for w in e["what"]}:
                            o[1][k] = o[1].get(k, 0) + 1
            return self.odds

    def hint(self, e):
        """"maybe drones 75%" for a signature that isn't identified, or "" when the list doesn't say enough."""
        if e["what"]:
            return ""
        n, held = self._odds()[size(e["count"])]
        k = max(held, key=held.get, default=None)
        if n < HINT_MIN_N or held[k] < n * HINT_SHARE:
            return ""
        return f"maybe {k} {round(100 * held[k] / n)}%"

    # ---------- for the page ----------
    def _view(self, e):
        status = "live" if e["id"] in self.live else ""
        if not status and e["sys"] == self.sys and self.things:
            if any(w["ball"] in self.things and math.dist(self.things[w["ball"]]["pos"], e["pos"]) <= 2 * ID_M for w in e["what"]):
                status = "resolved"
        return dict({k: e[k] for k in ("id", "sys", "sys_name", "title", "aka", "scan_id", "count", "bars", "blur", "seen", "peak", "near", "looks", "site", "at")}, hint=self.hint(e),
                    pos=e["what"][0]["pos"] if e["count"] == 1 and len(e["what"]) == 1 and e["sure"] else e["pos"], label=label(e),
                    type=", ".join(dict.fromkeys(w["type"] for w in e["what"] if w["type"])), status=status)

    def of_system(self, sysid):
        with self.lock:
            return [self._view(e) for e in self.all.values() if e["sys"] == sysid]

    def info(self, sysid):
        with self.lock:
            n = {}
            for e in self.all.values():
                s = n.setdefault(e["sys"], {"sys": e["sys"], "name": "", "n": 0, "named": 0, "seen": 0})
                s.update(name=e["sys_name"] or s["name"], n=s["n"] + 1, named=s["named"] + bool(e["what"]), seen=max(s["seen"], e["seen"]))
            return {"here": self.of_system(sysid) if sysid else [], "error": self.error,
                    "systems": sorted((s for s in n.values() if s["sys"] != sysid), key=lambda s: -s["seen"])}

    def get(self, eid):
        with self.lock:
            e = self.all.get(eid)
            return self._view(e) if e else None

    def _drop(self, ids):
        for i in ids:
            self.all.pop(i, None); self.live.pop(i, None); self.since.pop(i, None); self.waiting.pop(i, None)
        self._save()

    def forget(self, eid):
        with self.lock:
            if eid not in self.all:
                return False
            self._drop([eid])
            return True

    def clear(self, sysid):
        with self.lock:
            ids = [i for i, e in self.all.items() if e["sys"] == sysid]
            if ids:
                self._drop(ids)
            return len(ids)
