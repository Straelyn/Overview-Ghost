"""Failsafe for the guns: never fire at, or through, anything of yours or your tribe's.

Who owns what comes from the game: list_nearby's "mine" filter, owner ids, pilots, and the Tribe window's member list.
The game can keep the owner of another player's assembly to itself, so an empty assembly without an owner counts as
"can't tell": it is only shot at after a second press, and until then nothing is shot past it either.
When something can't be read, the answer is to hold fire.
"""
import math, time

NEAR_M = 80000            # look for friendly things this far out
LIST_S = 4.0              # who is around is read again this often
STILL_S = 15.0            # an assembly at rest is measured again after this long
LOOK_S = 1.0              # what stands between the ship and the target is looked at again after this long
WIDE_M = 60               # the guns sit off the ship's centre: this much room beside the line of fire
PAD_M = 50.0              # and this much around a friendly hull
CREW_S = 600.0            # the member list is read again after this long
GAME_DOWN = "can't read what's around"
LOOSE = ("wreck", "debris", "salvage", "asteroid", "commodity")      # yours or not, these may be shot


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


class Crew:
    """Character ids of your tribe, from the game's own member list."""
    def __init__(self):
        self.ids, self.t, self.ok = frozenset(), 0.0, False

    def read(self, call):
        now = time.time()
        if self.t and now - self.t < (CREW_S if self.ok else 5.0):
            return self.ok
        self.t = now
        r = call("list_tribe_members")
        if "members" in r:
            self.ids, self.ok = frozenset(str(m.get("character_id")) for m in r["members"]), True
        elif "npc" in f"{r.get('code')} {r.get('message')}".lower():      # the starter tribe has no list: only your own things count
            self.ids, self.ok = frozenset(), True
        return self.ok

    def has(self, who):
        return bool(who) and str(who) in self.ids


def hits(me, aim, ball, start, end):
    """Does the line from me along aim, between start and end metres out, pass through the ball {pos, r}?"""
    to = [ball["pos"][i] - me[i] for i in range(3)]
    k = max(start, min(end, _dot(to, aim)))
    return end > start and math.dist(to, [a * k for a in aim]) <= ball["r"] + PAD_M


class Guard:
    def __init__(self, call, crew, cleared=()):
        self.call, self.crew, self.cleared = call, crew, cleared      # cleared: ownerless ones you said to shoot
        self.balls = {}           # ball id -> {why: "own" | "unknown", name, pos, r, t, moving}
        self.t = self.look_t = 0.0
        self.looked = None        # the target the last look was at
        self.between = ("", "")   # what the last look found: ("" | "own" | "unknown" | "blind", name)
        self.me, self.tried = None, 0.0
        self.detail = ""          # which question went wrong, and what the game said
        self.bad = GAME_DOWN      # why nothing may be fired at all, "" when all is known

    def _failed(self, what, r):
        self.detail = f"{what}: {r.get('message') or r.get('code') or 'no answer'}"

    def _rows(self):
        """Everything near that could belong to someone. A reply holds 100: ask again without the loose stuff."""
        skip, rows = set(), {}
        for _ in range(5):
            r = self.call("list_nearby", distance=NEAR_M, skip_category_ids=[25], **({"skip_group_ids": sorted(skip)[:50]} if skip else {}))
            if "objects" not in r:
                self._failed("objects around you", r)
                return None
            rows.update((str(o["ball_id"]), o) for o in r["objects"])
            more = {o["group_id"] for o in r["objects"] if o.get("group_id") and not o.get("owner_id") and o.get("group_name") != "Modular"} - skip
            if not r.get("truncated") or not more:
                break
            skip |= more
        return rows

    def _sort(self, o, mine, ship):
        kind = f"{o.get('category_name')} {o.get('group_name')} {o.get('type_name')}".lower()
        if any(w in kind for w in LOOSE) or o.get("emptied"):
            return None
        if str(o["ball_id"]) in mine or self.crew.has(o.get("owner_id")) or self.crew.has(ship.get("owner_id")) \
                or self.crew.has(ship.get("pilot_id")) or ship.get("iff") == "friendly":
            return "own"
        hull = o.get("group_name") == "Modular" or o.get("type_name") == "Assembly"
        if hull and not (o.get("owner_id") or ship.get("owner_id") or ship.get("pilot_id") or ship.get("npc")):
            return "unknown"
        return None

    def refresh(self):
        """Read who is around when it's time to, and where the ship is. Sets bad when that can't be done."""
        now, sh = time.time(), self.call("get_ship_state")
        self.me = sh.get("position")
        if not self.me:
            self._failed("your ship", sh)
            self.bad, self.tried = GAME_DOWN, 0.0; return
        if self.t and now - self.t < LIST_S and not self.bad:
            return
        if self.bad and now - self.tried < 1.5:
            return
        self.tried, self.bad = now, GAME_DOWN
        if not self.crew.read(self.call):
            self.bad = "can't read your tribe's member list"; return
        rows, own, ships = self._rows(), self.call("list_nearby", distance=NEAR_M, mine=True), self.call("list_ships")
        if rows is None or "objects" not in own or "ships" not in ships:
            if rows is not None:
                self._failed(*(("your own things", own) if "objects" not in own else ("ships", ships)))
            return
        mine = {str(o["ball_id"]): o for o in own["objects"]}
        by = {str(s.get("ball_id")): s for s in ships["ships"]}
        rows.update(mine)
        rows.pop(str(sh.get("ball_id")), None)
        old, self.balls = self.balls, {}
        for b, o in rows.items():
            s = by.get(b) or {}
            why = self._sort(o, mine, s)
            if not why:
                continue
            f = old.get(b)
            if not f or f["moving"] or s.get("speed") or now - f["t"] > STILL_S:
                d = self.call("get_direction", ball_id=b)
                if "direction" not in d:
                    if d.get("code") == "unknown_object":
                        continue                         # it just left
                    self._failed(f"where {o.get('name') or o.get('type_name') or 'something'} is", d)
                    return                               # known to be here, but not where: hold fire
                cd = d.get("centre_distance") or d.get("distance") or 0
                gap = d.get("distance") or 0
                # touching it, the game gives no size: then it reaches at least as far as we are from its centre
                f = {"pos": [self.me[i] + d["direction"][i] * cd for i in range(3)], "t": now, "moving": bool(s.get("speed")),
                     "r": max(10.0, cd - gap - (sh.get("radius") or 0)) if gap > 0 else max(10.0, cd)}
            self.balls[b] = dict(f, why=why, name=o.get("name") or o.get("type_name") or "assembly")
        self.t, self.bad = now, ""

    def target(self, ball):
        """"" when this may be shot at, else ("own" | "unknown" | "blind", what to say)."""
        if self.bad:
            return "blind", self.bad
        f = self.balls.get(str(ball))
        if not f or (f["why"] == "unknown" and str(ball) in self.cleared):
            return ""
        return f["why"], f["name"]

    def _counts(self, b, target):
        """Is this ball one to keep the line clear of?"""
        f = self.balls.get(b)
        return bool(f) and b != str(target) and (f["why"] == "own" or b not in self.cleared)

    def look(self, target, dist):
        """What is the first hull on the way to the target, by thin and by wide line? Kept for LOOK_S."""
        now = time.time()
        if self.looked == target and now - self.look_t < LOOK_S:
            return self.between
        self.looked, self.look_t, self.between = target, now, ("", "")
        for width in (0, WIDE_M):
            r = self.call("look_around", ball_id=str(target), reach=min(50000, max(1000, dist + 1000)), width=width)
            t = next((l for l in r.get("looks") or [] if "clear" in l), None)
            if not t:
                self.between = ("blind", "")
                break
            b = str(t.get("ball_id") or "")
            if not t["clear"] and self._counts(b, target):
                self.between = (self.balls[b]["why"], self.balls[b]["name"])
                break
        return self.between

    def line(self, target, aim, dist, reach, led=False):
        """"" when a shot along aim (a unit vector) is safe, else what is in the way. dist: to the target's centre.
        led: the aim is ahead of the target, so the look straight at it doesn't vouch for the way there."""
        if self.bad:
            return self.bad
        near = [f for b, f in self.balls.items() if self._counts(b, target)]
        if not near:
            return ""
        what, name = self.look(target, dist)
        if what in ("own", "unknown"):
            return name
        end = (reach or NEAR_M) * 1.25                   # a beam is drawn 1.2 times as far as it reaches
        for f in near:
            inside = math.dist(self.me, f["pos"]) <= f["r"] + PAD_M
            start = dist if not what and (inside or not led) else 0.0
            if hits(self.me, aim, f, start, end):
                return f["name"]
        return ""
