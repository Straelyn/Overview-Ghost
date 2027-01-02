"""Mines rocks: fly close, cut with every Cutting Laser, take the ore, go on to the next one. No game window or page in here:
server.py hands in how to call the game, fly and scoop. What works on a real rock was learned with mine.py (December 2026):
a beam only bites when it is fired fresh and a little off the rock's middle, and ore has to be taken from within 2.5 km.
"""
import math, random, time
import rockshape as rs
import sunshade as ss
from rockmem import family

RANGE_M = 300000           # look this far for the next rock
FAR_M = 1000000            # a remembered rock farther than this needs a cast first
SIT_M = 375                # sit this far from the nearest rock: close enough that it hides the ship from most sides (the user's rule: 250-500 m)
SIT_NEAR, SIT_FAR = 250, 500
FIRE_M = 9000              # start cutting inside this, still closing in
REACH_M = 12500            # what the guard assumes a beam can hit
TOO_CLOSE_M = 200          # beams missed from 59 m: back off, but try them meanwhile (the user's rule)
CLOSE_TRIES = 6            # misses from that close don't count against the rock, up to so many
CLEAR_N, CLEAR_S = 2, 2.0  # the NPC is gone when so many looks in a row, this far apart, don't show it
CLOSE_NPC_M = 15000        # an NPC this near counts as coming for us, wherever it flies
RAT_M = 50000              # hide from NPC ships closer than this
HIDE_M = 5000              # fly at most this far to get behind something
HIDE_S = 600               # and wait there this long for them to go
HIDES = 6                  # so many times in one job
STAY = 3                   # the analyzer stays on a spot for so many rounds while that keeps finding rock
TICK_S = 6.0               # the game stutters when it is asked more often
MISS_S = 5.0               # a beam that hasn't hit for this long gets a new spot
TRIES = 8                  # this many new spots in a row without a hit: nothing left to reach
HOT, COOL = 0.95, 0.60     # let go of a laser before it locks out, fire again when it has cooled this far
CAP_LOW, CAP_OK = 0.30, 0.60
FULL = 0.95                # of the hold
FUEL_KEEP = 0.20           # don't leave for another rock with less than this in the tank
HULL_HURT = 0.03           # stop when this much more of the hull is gone than at the start
MISS_LOOK_S = 12.0         # sooner after a miss
SHAPE_S = 30.0             # read what is left of the rock at most this often: it costs the game time
HOT_K = 400                # the sun does no harm up to here, whatever the ship; Mine goes to new sites by itself only below it
OWN_K = 85                 # a ship ends up at most about this much above the outside (2026-12-31: 409 K outside, never past 491 K)
LINE_K = 740               # never let the ship get hotter than this, whatever the pilot wears: from 800 K it can't cast out any more
SUN_K_S = 4.0              # an unshaded ship warms up about this fast near a star (measured 2026-12-29: 3-4 K a second)
EARLY_K = 40               # leave this much before the pilot starts to suffer: the game can take seconds to answer
COOL_BY = 280              # cool down this far below the line before going back in
LAG_S = 0.8                # no hot site while the game answers slower than this
SHELL_MAX = 70             # injury points of 100, so 30 health left: too hurt to go anywhere hot (the user's rule)
HEALS = 5                  # Homeostatic Inoculations one job may use
GROUP_M = 3000             # rocks this close together are one asteroid (the user's rule)
DROP_M = 900               # land this far behind a rock's middle, in its shadow
TURNS = 6                  # go back to one rock at most this often after cooling off
SITES = 6                  # new sites without a rock before giving up
AGAIN_S = 1.5              # between letting a beam go and firing it at another spot
MAP_HOLD_S = 4.0           # the analyzer needs 3 s on a spot to lock on
MAP_MORE_S = 2.0           # and gets more while it is still finding new rock there
DIG_M = 150                # cutting for one ore: the analyzer reads this deep, so dig that far at a spot, whatever the outer layers are
DIG_ON_M = 60              # and from there on as long as some turned up within this many metres
DIG_S = 300                # so long at one spot without any and without getting deeper
DRY_SPOTS = 3              # give up this side of the rock after so many spots that had none
STUCK_S = 75               # no pile aboard for this long, with orders out: it isn't working
POOR = 0.05                # Craft: a rock with less than this of the wanted ore is left once half of it, or all of the side we see, is analyzed
MAP_MOST = 150             # patches on one side of a rock
MAP_SIDES = 6              # look at a rock from at most this many sides
MAP_NEW = 3                # and fly round only for at least this many new patches
MAP_GAIN = 0.01            # two sides in a row that added less than this each: nothing more to find
MAP_DRY = 6                # this many spots in a row without anything new: on to the next side
WHY = {"NoCharges": "no lens loaded", "NotEnoughEnergy": "capacitor too low", "TooHot": "overheated", "MiningLaserTooWeak": "lens too weak for this rock"}


class Stop(Exception):
    """Mining ends here; the text says why. good: it ended because the work is done."""
    def __init__(self, why, good=False):
        super().__init__(why)
        self.good = good


class Moved(Stop):
    """Hid from an NPC, and it's gone: the ship is somewhere else now, so start on the rock again."""


class Heat(Stop):
    """Too hot here: out of the sun first, then go on."""


def unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def aim_spot(to_ship, r, t, rnd=random.uniform):
    """A point on the side of the rock that faces us, in metres from its centre; farther out with every try."""
    v = [rnd(-1, 1) for _ in range(3)]
    k = sum(a * b for a, b in zip(v, to_ship))
    side = unit([a - k * b for a, b in zip(v, to_ship)])
    out = min(0.8, 0.3 + 0.08 * t)
    return [r * (0.8 * to_ship[i] + out * side[i]) for i in range(3)]


class Miner:
    def __init__(self, x, plan):
        """x: what the server provides (call, stopped, say, leap_point, scoop, piles, sleep, memory, guard, lasers, held, hostiles, log, analyzers, and for travel: sun, sun_k, sites, cast, escape).
        plan: {ball | mem | nothing, ore: aim for this one where the rock is mapped, more: go on afterwards, like: only this rock family, wants: a function giving {family: {ores}} still needed, or None}."""
        self.x, self.plan, self.skip = x, plan, set()
        self.vol, self.rec, self.around = {}, None, set()  # rec: the log line of the rock being worked on; around: what lay around it
        self.shape = {"t": -1e9, "front": None}            # the pieces of the rock a beam can reach from here
        self.loose, self.came_in = {}, {}                 # ore floating around us, not aboard yet: {type: piles}; piles that came aboard, the same way
        self.wont, self.enough = set(), False             # piles a big scoop left behind; enough is cut, counting what floats
        self.takes = {}                                   # pile -> takes that didn't bring it aboard
        self.cutting = False                              # has it cut anything yet: before that, NPCs near you are your business
        self.eye, self.rocks_asked = None, bool(plan.get("ball") or plan.get("mem"))      # rocks_asked: you picked this rock yourself
        self.came = 0.0                                   # when a pile we asked for last came aboard
        self.healed, self.group, self.kin = 0, [], set()  # group: where the asteroid being mined has its pieces; kin: their balls
        self.shade, self.travelled, self.been, self.dry_sites = False, False, set(), 0
        self.first = {}
        self.there, self.hides = None, 0                  # players who were around before Mine started; times hidden
        self.hull0, self.sent, self.rocks, self.used = None, {}, 0, 0.0
        self.items, self.families, self.like = {}, None, plan.get("like")
        self.kinds, self.cap = {}, 0
        self.told = set()                                 # rocks beside us it said it won't mine
        self.moved = -1e9                                 # when it last changed its distance to the rock

    # ---------- reads ----------
    rest_at = None                                        # when the lasers began to wait for the capacitor, and its charge then

    def danger(self):
        v = self.x.call("get_vitals")
        if "fuel" not in v:
            raise Stop("can't read your ship: " + str(v.get("message") or v.get("code")))
        self.hull(v)
        self.warm()
        ships = self.attacked()
        kos = self.x.hostiles()
        if kos:
            raise Stop("a known hostile is on grid: " + kos)
        return v, ships

    def hull(self, v):
        hurt = (v.get("hull_damage") or 0) / (v.get("hull_hp") or 1)
        if self.hull0 is None:
            self.hull0 = hurt
        if hurt > self.hull0 + HULL_HURT:
            raise Stop("your hull is taking damage")

    def attacked(self):
        """Out when something shoots you or a player shows up. NPC ships that only come close or lock you: out of their sight first."""
        ships, rats = self.lookout()
        if rats:
            self.hide(rats)
        return ships

    def lookout(self):
        ships = self.x.call("list_ships")
        if "ships" not in ships:
            raise Stop("can't see the ships around you: " + str(ships.get("message") or ships.get("code")))
        rats, players = [], {str(s.get("pilot_id") or s["pilot_name"]) for s in ships["ships"] if s.get("pilot_name") and not s.get("npc")}
        if self.there is None:
            self.there = players
        here = {str(s.get("ball_id")): s.get("distance") for s in ships["ships"] if s.get("distance") is not None}
        self.first = {b: max(self.first.get(b, 0), d) for b, d in here.items()}      # the farthest each was seen: nearer now is coming
        for s in ships["ships"]:
            coming = s.get("targeting_me") or s.get("distance") is not None and (s["distance"] < CLOSE_NPC_M or s["distance"] < self.first[str(s.get("ball_id"))] - 200)
            who, km = s.get("pilot_name") or s.get("type_name") or "something", (s.get("distance") or 0) / 1000
            if s.get("attacking_me"):
                raise Stop(f"{who} is attacking you, {km:,.0f} km")
            if s.get("pilot_name") and not s.get("npc"):
                if s.get("iff") == "friendly" or self.x.friend(s):
                    continue
                if s.get("targeting_me"):
                    raise Stop(f"{who} is locking you, {km:,.0f} km")
                if str(s.get("pilot_id") or s["pilot_name"]) not in self.there:
                    raise Stop(f"another player is on grid: {who}, {km:,.0f} km")
            elif s.get("targeting_me") or s.get("distance") is not None and s["distance"] < RAT_M and (s.get("npc") or s.get("resolved") is False and coming):
                rats.append(dict(s, who=who if s.get("type_name") else "something unknown", km=km, coming=coming))      # not resolved yet, but on its way here
        self.there &= players                             # one who left and comes back is new
        return ships["ships"], rats

    # ---------- out of sight ----------
    def cover_from(self, dirs, pieces, r):
        """Metres to fly to the nearest spot with rock between the ship and every one of these directions, [0, 0, 0] when it is hidden already, None without one."""
        views = [ss.Shadows(pieces, u) for u in dirs]
        if all(v.cover([0, 0, 0], r) >= 0 for v in views):
            return [0, 0, 0]
        suns, me = self.x.suns(), self.x.call("get_ship_state").get("position")
        if suns and me and (self.x.sun_k(me) or 0) > self.hot:   # near a star it has to be shade as well
            views += [ss.Shadows(pieces, u) for u in ss.toward(me, suns)[1]]
        spots = [p for off in (ss.CLEAR_M, ss.CLOSE_M) for n in range(len(dirs)) for p in [views[n].best(r, most=HIDE_M, also=[v for k, v in enumerate(views) if k != n], off=off)] if p]
        return min(spots, key=lambda p: math.hypot(*p)) if spots else None

    def hide(self, rats):
        """Beams off and behind the nearest rock, out of their line of sight, until they are gone. Then raises Moved."""
        for m in list(self.x.held):
            self.let_go(m)
        self.x.call("stop")
        self.hides += 1
        if self.hides > HIDES:
            raise Stop(f"{rats[0]['who']} (NPC) keeps coming back")
        me, clear, flying, was, state = self.x.call("get_ship_state"), 0, False, None, "looking for cover"
        q, at0, r = self.x.call("get_collision_shapes", reach=12000, max_triangles=15000), me.get("position"), me.get("radius") or 50      # one big read: it lags the game
        pieces, t_end = ss.hulls(q), time.time() + HIDE_S
        while True:
            self.halted()
            if rats:
                clear = 0
                who, km = min(((s["who"], s["km"]) for s in rats), key=lambda x: x[1])
                if time.time() > t_end:
                    raise Stop(f"{who} (NPC) is still {km:,.0f} km away after {HIDE_S // 60} minutes, {state}")
                if not flying:
                    dirs = [d["direction"] for d in (self.x.call("get_direction", ball_id=s["ball_id"]) for s in rats[:4]) if d.get("direction")]
                    turned = not was or len(dirs) != len(was) or any(sum(a[i] * b[i] for i in range(3)) < 0.98 for a, b in zip(dirs, was))
                    if dirs and turned:
                        here = self.x.call("get_ship_state").get("position") or at0
                        gone = [here[i] - at0[i] for i in range(3)]
                        p, was = self.cover_from(dirs, [[[c[i] - gone[i] for i in range(3)] for c in h] for h in pieces], r) if pieces else None, dirs
                        state = "in the open: nothing here to hide behind" if p is None else "hidden behind rock"
                        if p and math.hypot(*p) > 1:
                            flying = not self.x.call("fly_to", ball_id=0, x=here[0] + p[0], y=here[1] + p[1], z=here[2] + p[2], distance=20, go_around=True).get("code")
                            state = f"{math.hypot(*p):,.0f} m to cover" if flying else "in the open: can't fly to cover"
                if state.startswith("in the open") and any(s.get("coming") for s in rats):      # no waiting for the first shot (2026-12-31: 37 s in the open, then too hot to cast)
                    raise Stop(f"{who} (NPC) is coming, {km:,.0f} km, and there is nothing to hide behind" + ("" if self.cutting or self.travelled else ". Not starting here"))
                self.x.say(f"mining: lasers off, {who} (NPC) at {km:,.0f} km: {state}")
            else:
                clear += 1
                if clear >= CLEAR_N:
                    self.x.call("stop")
                    self.x.say("mining: the NPC is gone, back to the rock")
                    raise Moved("hid from an NPC, start again")
            self.x.sleep(3 if rats else CLEAR_S); self.halted()
            if flying:
                g = self.x.call("get_flight_input")
                if not g.get("code") and not (g.get("guided") or {}).get("flight"):
                    if str((g.get("guided") or {}).get("last_end") or "").startswith("pilot took"):
                        raise Stop("you took the controls")
                    flying, was = False, None             # there: check that it really hides the ship
            v = self.x.call("get_vitals")
            if "fuel" in v:
                self.hull(v)
            kos = self.x.hostiles()
            if kos:
                raise Stop("a known hostile is on grid: " + kos)
            self.warm()
            _, rats = self.lookout()

    # ---------- heat ----------
    line, hot = 500, HOT_K                                # where heat starts to hurt the pilot; the hottest outside the ship can sit in for good

    def temp(self):
        """(ship, outside) in kelvin. The line is the pilot's own: a heat raiment (Thermal Shroud) raises it."""
        t = self.x.call("get_temperature")
        self.line = min(t.get("overheat_at") or 500, LINE_K)
        self.hot = max(HOT_K, self.line - OWN_K)
        return t.get("internal") or 0, t.get("external") or 0

    def cooled(self, k, out):
        return k <= min(self.line - 30, max(self.line - COOL_BY, out + 60))

    def warm(self):
        """(ship, outside) in kelvin. Raises Heat once the pilot starts to take harm: from there it is about 100 s to an injury."""
        k, out = self.temp()
        if out > HOT_K and k >= self.line - (EARLY_K if out > self.hot else 0):      # in milder sun it hardly gets there, and creeps
            raise Heat(f"the ship is at {k:,.0f} K, and {self.line:,.0f} K starts to hurt")
        return k, out

    def cool(self):
        """Out to somewhere cold and wait there."""
        self.x.say("mining: too hot, casting out to cool off")
        self.travelled = True
        why = self.x.escape()
        self.halted()
        if why:
            raise Stop("COULDN'T CAST OUT OF THE HEAT, take over: " + why)
        for _ in range(100):
            k, out = self.temp()
            if out > self.hot:
                raise Stop("still in the sun after casting out: take over")
            if self.cooled(k, out):
                return
            self.x.say(f"mining: cooling off, {k:,.0f} K")
            self.x.sleep(5); self.halted()
        if k > self.line - 60:
            raise Stop("the ship doesn't cool down")

    def drop_in(self, rock):
        """Cast straight into the shadow behind a rock near the star. Returns "" or why not."""
        if self.hurt():
            raise Stop("your pilot is too badly hurt for the heat there")
        lag = self.x.lag()
        if lag > LAG_S:
            raise Stop(f"the game takes {lag:.1f} s to answer, too slow for a hot site: bring its window to the front and try again")
        me = self.x.call("get_ship_state").get("position")
        suns = self.x.suns()
        if not me or not suns:
            raise Stop("the game doesn't say where the ship or the sun is")
        light, _ = ss.toward(rock["pos"], suns)
        p = [rock["pos"][i] - DROP_M * light[i] for i in range(3)]
        if self.temp()[0] > self.line - COOL_BY + 30 or math.dist(me, p) < FAR_M:
            self.cool()
        self.x.say(f"mining: casting into the shade of {rock['name']}")
        self.travelled = True
        why = self.x.cast(p, rock["name"])
        self.halted()
        if why:
            return why
        self.x.sleep(2)
        if self.warm()[1] > self.hot:                     # a small rock, or it has gone: don't sit there
            self.cool()
            return "its shadow doesn't cover the ship"
        self.shade = True
        return ""

    def shade_spot(self, centre=None, most=1e9, own=True):
        """(way there from the ship, metres) to the nearest shade by the shapes around us, or None. centre: the rock, seen from the
        ship; the spot must then have a free line to it and its ore in reach. own: the rock's own shadow counts too."""
        me, suns = self.x.call("get_ship_state"), self.x.suns()
        if not me.get("position") or not suns:
            return None
        q = self.x.call("get_collision_shapes", reach=12000, max_triangles=15000)
        skip = rs.rock_objects(q, centre) if centre and not own else ()
        p = ss.shade(ss.hulls(q, skip), me["position"], suns, me.get("radius") or 50, near=centre, reach=2300, most=most)
        return p and (p, math.hypot(*p))

    def fly_by(self, p, what):
        """Fly to p (metres from the ship), stopping as soon as the ship is out of the sun. True when it ends in shade."""
        me = self.x.call("get_ship_state").get("position")
        if not me:
            return False
        self.x.say(f"mining: {math.hypot(*p):,.0f} m to {what}")
        t = [me[i] + p[i] for i in range(3)]
        if self.x.call("fly_to", ball_id=0, x=t[0], y=t[1], z=t[2], distance=20, go_around=True).get("code"):
            return False
        while True:
            self.x.sleep(2); self.halted()
            g = self.x.call("get_flight_input")
            if not g.get("code") and not (g.get("guided") or {}).get("flight"):
                if str((g.get("guided") or {}).get("last_end") or "").startswith("pilot took"):
                    raise Stop("you took the controls")
                break
            if self.hurt():
                break
        self.x.call("stop")
        self.x.sleep(2)
        return self.temp()[1] <= self.hot

    def hurt(self):
        """Down to 30 health and nothing aboard to heal with."""
        if (self.x.call("get_shell_status").get("shell_points") or 0) < SHELL_MAX:
            return False
        if self.healed < HEALS and self.x.heal():
            self.healed += 1
            self.x.sleep(3)
            return (self.x.call("get_shell_status").get("shell_points") or 0) >= SHELL_MAX
        return True

    def cover(self, rock=None):
        """Into shade and cool down: where the rock stays in range if there is any, its own shadow included, else the nearest.
        Casts out only when there is none or the pilot can't take more."""
        if self.temp()[1] > self.hot and not (rock and rock.get("pos") and self.stay(rock)):
            for _ in range(2):
                spot = None if self.hurt() else self.shade_spot()
                if not spot:
                    break
                if self.fly_by(spot[0], "the nearest shade"):
                    break
            if self.temp()[1] > self.hot:
                return self.cool()
        for _ in range(100):
            k, out = self.temp()
            if self.cooled(k, out):
                return
            if out > self.hot:
                return self.cool()
            self.x.say(f"mining: cooling off, {k:,.0f} K")
            self.x.sleep(5); self.halted()

    def other_shade(self, ball, d):
        """In the shade of the rock we are about to eat: move behind something else if that is close, with a free line to the rock."""
        cd = d.get("centre_distance") or d["distance"]
        k = self.warm()[0]
        most = max(0.0, (self.line - EARLY_K - k) / SUN_K_S) * max(20, self.x.call("get_ship_state").get("max_speed") or 0) * 0.6      # what the ship can fly before it gets hot
        spot = self.shade_spot([c * cd for c in d["direction"]], min(most, 6000), own=False)
        if spot and spot[1] >= 50 and not self.fly_by(spot[0], "shade that stays"):
            raise Heat("the new spot isn't shaded")

    def stay(self, rock):
        """Beside the rock already: into shade with the rock still in range, behind the rock itself if that is all there is. True when it worked."""
        me = self.x.call("get_ship_state").get("position")
        if not me or math.dist(me, rock["pos"]) > 15000 or self.hurt():
            return False
        if self.temp()[1] > self.hot or math.dist(me, rock["pos"]) > 2300:
            to = [rock["pos"][i] - me[i] for i in range(3)]
            spot = self.shade_spot(to)
            if not spot or not self.fly_by(spot[0], f"shade by {rock['name']}"):      # its shape can't be read, or misled us: straight behind it
                me, suns = self.x.call("get_ship_state").get("position"), self.x.suns()
                if not me or not suns:
                    return False
                light, _ = ss.toward(rock["pos"], suns)
                if not self.fly_by([rock["pos"][i] - DROP_M * light[i] - me[i] for i in range(3)], f"the far side of {rock['name']}"):
                    return False
        self.shade = True
        return True

    def go_in(self, rock):
        """Into shade within reach of the rock: by flying when we are beside it already, else by casting. Returns "" or why not."""
        me = self.x.call("get_ship_state").get("position")
        if me and math.dist(me, rock["pos"]) < 15000 and self.hurt():
            raise Stop("your pilot is too badly hurt for the heat here")
        return "" if self.stay(rock) else self.drop_in(rock)

    def read_hold(self):
        """What is on board. While a rock is being worked on, the ore that came in is added to its log line."""
        c = self.x.call("list_cargo")
        boxes = c.get("containers")
        if boxes is None:
            return None
        old, vol, self.items, self.vol = self.items, self.vol, {}, {}
        for i in c.get("items") or []:
            n = i["type_name"]
            self.items[n] = self.items.get(n, 0) + i["quantity"]; self.vol[n] = self.vol.get(n, 0) + (i.get("volume") or 0)
        for n in self.around if self.rec else ():           # only rises count: Craft may be using ore up meanwhile
            more = self.items.get(n, 0) - old.get(n, 0)
            if more > 0:
                g = self.rec["ore"].setdefault(n, {"n": 0, "m3": 0})
                g["n"] = round(g["n"] + more, 3); g["m3"] = round(g["m3"] + max(0, self.vol.get(n, 0) - vol.get(n, 0)), 3)
                if getattr(self.x, "tick", None):
                    self.x.tick(n, more)
        return boxes

    def begin(self, name, ball):
        """Start a log line. The hold was read just before, so what comes in from here on is this rock's."""
        e = next((e for e in self.x.memory.of_system(self.x.call("get_ship_state").get("solar_system_id")) if str(self.x.memory.ball_of(e["id"])) == str(ball)), {})
        self.around, self.shape = set(), {"t": -1e9, "front": None}
        self.came_in, self.loose = {}, {}
        self.cutting = True
        self.rec = {"t": time.time(), "rock": name, "id": e.get("id"), "sys": e.get("sys"), "sys_name": e.get("sys_name"), "scan": e.get("mix") or {},
                    "lasers": 0, "secs": 0, "ore": {}, "beams": [], "end": ""}

    def finish(self, end):
        """Write the log line. beams: [new spots tried before this one, did it hit, aimed by the shape] for every shot."""
        if not self.rec:
            return
        try:
            self.x.sleep(2); self.read_hold()             # the last piles are still being reeled in
            self.rec.update(secs=round(time.time() - self.rec["t"]), end=end)
            self.x.log(self.rec)
        finally:
            self.rec = None

    def hold(self):
        """Read the hold; stops when it is full or the shopping list is covered."""
        boxes = self.read_hold()
        if boxes is None:
            return
        cap, self.used = sum(b.get("capacity") or 0 for b in boxes), sum(b.get("used") or 0 for b in boxes)
        self.cap = cap
        room = max((b["free"] if b.get("free") is not None else (b.get("capacity") or 0) - (b.get("used") or 0) for b in boxes), default=1)      # a pile goes into one container, whatever the others have left
        if cap and (self.used >= FULL * cap or room < 1):
            raise Stop(f"hold full ({self.used:,.0f} of {cap:,.0f} m³)", good=True)
        if self.plan.get("wants"):
            self.families = self.plan["wants"](self.items)
            if not self.families:
                raise Stop("you have the ore the shopping list asks for", good=True)

    def at(self, ball):
        d = self.x.call("get_direction", ball_id=ball)
        return d if "direction" in d and d.get("distance") is not None else None

    def spot(self, d):
        me = self.x.call("get_ship_state").get("position")
        cd = d.get("centre_distance") or d["distance"]
        return [me[i] + d["direction"][i] * cd for i in range(3)] if me else None

    # ---------- which rock ----------
    def fits(self, name, mix):
        f = family(name)
        if self.like:
            return f == self.like
        if self.families is None:
            return True
        if mix:                                           # scanned: go by what is really in it
            want = set().union(*self.families.values())
            return sum(mix.get(o, 0) for o in want) >= 0.10
        return f in self.families

    def choose(self):
        """The nearest rock that fits, or a remembered one: ({ball, name} or {mem, name, pos})."""
        skip = set()
        for _ in range(4):                                # a reply holds 100: ask again without the ore piles
            r = self.x.call("list_nearby", distance=RANGE_M, category_ids=[25], **({"skip_group_ids": sorted(skip)[:50]} if skip else {}))
            if "objects" not in r:
                raise Stop("can't read what's around: " + str(r.get("message") or r.get("code")))
            more = {o["group_id"] for o in r["objects"] if o.get("group_id") and o.get("group_name") != "Asteroid"} - skip
            if not r.get("truncated") or not more:
                break
            skip |= more
        me = self.x.call("get_ship_state")
        seen = {str(self.x.memory.ball_of(e["id"])): e for e in self.x.memory.of_system(me.get("solar_system_id")) if e["live"]}
        for o in sorted((o for o in r["objects"] if o.get("group_name") == "Asteroid"), key=lambda o: o.get("distance") or 0):
            b, name = str(o["ball_id"]), o.get("name") or o.get("type_name")
            if self.families and b not in self.skip and (o.get("distance") or 0) < 5000 and name not in self.told and not self.fits(name, (seen.get(b) or {}).get("mix")):
                self.told.add(name)                       # you are parked at it: say why it goes elsewhere
                self.x.say(f"mining: leaving {name} alone, nothing in it is on the shopping list any more")
            if b not in self.skip and self.fits(name, (seen.get(b) or {}).get("mix")):
                return {"ball": b, "name": name}
        rows = [e for e in self.x.memory.of_system(me.get("solar_system_id")) if e["kind"] == "rock" and not e["live"] and e["id"] not in self.skip
                and me.get("position") and math.dist(e["pos"], me["position"]) <= RANGE_M and self.fits(e["name"], e["mix"])]
        if not rows and me.get("position"):               # nothing here: any other rock we know of in this system
            rows = [e for e in self.x.memory.of_system(me.get("solar_system_id")) if e["kind"] == "rock" and e["id"] not in self.skip and self.fits(e["name"], e["mix"])]
        if rows:
            e = min(rows, key=lambda e: math.dist(e["pos"], me["position"]))
            return {"mem": e["id"], "name": e["name"], "pos": e["pos"]}
        return None

    def gather(self, ball):
        """Note where this piece is and which others lie beside it."""
        d = self.at(ball)
        p = d and self.spot(d)
        if p:
            self.group.append(p)
        self.kin = {str(o["ball_id"]) for o in self.beside()}

    def beside(self):
        """Rocks within 3 km of a piece of the asteroid being mined."""
        me = self.x.call("get_ship_state").get("position")
        if not me or not self.group:
            return []
        r = self.x.call("list_nearby", distance=max(math.dist(me, p) for p in self.group) + GROUP_M, category_ids=[25])
        out = []
        for o in sorted((o for o in r.get("objects") or [] if o.get("group_name") == "Asteroid"), key=lambda o: o.get("distance") or 0)[:30]:
            d = self.at(o["ball_id"])
            p = d and self.spot(d)
            if p and min(math.dist(p, q) for q in self.group) <= GROUP_M:
                out.append(o)
        return out

    def sibling(self):
        o = next((o for o in self.beside() if str(o["ball_id"]) not in self.skip), None)
        return {"ball": str(o["ball_id"]), "name": o.get("name") or o.get("type_name")} if o else {}

    def next_site(self, v):
        """No rock known: cast to the nearest site not seen yet where the sun is mild. False when there is none."""
        me = self.x.call("get_ship_state").get("position")
        if not me or self.dry_sites >= SITES:
            return False
        rows = self.x.sites()
        if not self.been:
            self.been |= {s["id"] for s in rows if math.dist(s["pos"], me) < 1e7}
        rows = [s for s in rows if s["id"] not in self.been and (self.x.sun_k(s["pos"]) or 1e9) <= HOT_K]
        if not rows:
            return False
        s = min(rows, key=lambda s: math.dist(s["pos"], me))
        self.fuel_ok(v)
        self.been.add(s["id"]); self.dry_sites += 1; self.travelled = True
        self.x.say(f"mining: nothing left here, casting to {s['name']}")
        why = self.x.cast(s["pos"], s["name"], s["id"])
        self.halted()
        if why:
            self.x.say(f"mining: can't cast to {s['name']}: {why}")
        else:
            self.x.sleep(12)                              # let the site load in
        return True

    # ---------- flying ----------
    def halted(self):
        if self.x.stopped():
            raise Stop("")

    def rats_near(self, pos, ships):
        for s in ships:
            if s.get("npc"):
                d = self.at(s["ball_id"])
                p = d and self.spot(d)
                if p and math.dist(p, pos) < RAT_M:
                    return s.get("type_name") or "an NPC ship"
        return None

    def fuel_ok(self, v):
        if v.get("fuel_capacity") and v["fuel"] < FUEL_KEEP * v["fuel_capacity"]:
            raise Stop(f"fuel is down to {v['fuel'] / v['fuel_capacity']:.0%}: not flying off to another rock")

    def leap_near(self, pos, gap):
        """Leap along the straight line to a spot, ending gap metres short of it."""
        me = self.x.call("get_ship_state").get("position")
        if not me:
            raise Stop("the game doesn't say where your ship is")
        u, d = unit([pos[i] - me[i] for i in range(3)]), math.dist(me, pos)
        if d - gap > 20000:
            self.x.leap_point([me[i] + u[i] * (d - gap) for i in range(3)])
        self.halted()

    def find(self, rock, v, ships):
        """A remembered rock: go there and see which ball it is now. Returns the ball id, or None when it isn't there."""
        me = self.x.call("get_ship_state").get("position")
        if not me:
            raise Stop("the game doesn't say where your ship is")
        if math.dist(me, rock["pos"]) > FAR_M:
            self.fuel_ok(v)
            self.travelled = True
            u = unit([me[i] - rock["pos"][i] for i in range(3)])
            why = self.x.cast([rock["pos"][i] + u[i] * 5000 for i in range(3)], rock["name"])
            self.halted()
            if why:
                self.x.say(f"mining: can't cast to {rock['name']}: {why}"); return None
            self.x.sleep(5)
            ships = self.danger()[1]
            me = self.x.call("get_ship_state").get("position") or me
        who = self.rats_near(rock["pos"], ships)
        if who:
            self.x.say(f"mining: skipping {rock['name']}, {who} is near it"); return None
        if math.dist(me, rock["pos"]) > 20000:
            self.fuel_ok(v)
            self.x.say(f"mining: going back to {rock['name']}")
            self.leap_near(rock["pos"], 6000)
            me = self.x.call("get_ship_state").get("position") or me
            if math.dist(me, rock["pos"]) > 20000:        # no Leap, or it ended early: fly the rest
                u = unit([me[i] - rock["pos"][i] for i in range(3)])
                p = [rock["pos"][i] + u[i] * 6000 for i in range(3)]
                self.x.call("fly_to", ball_id=0, x=p[0], y=p[1], z=p[2], distance=500, go_around=True)
                while True:
                    self.x.sleep(3); self.halted(); self.danger()
                    fi = self.x.call("get_flight_input")
                    if not fi.get("code") and not (fi.get("guided") or {}).get("flight"):
                        if str((fi.get("guided") or {}).get("last_end") or "").startswith("pilot took"):
                            raise Stop("you took the controls")
                        break
        return self.locate(rock)

    def locate(self, rock):
        me = rock["pos"]
        for _ in range(8 if rock.get("mem") else 0):      # give the overview a moment to list it again
            self.halted()
            b = self.x.memory.ball_of(rock["mem"])
            if b:
                return b
            self.x.sleep(2)
        me = self.x.call("get_ship_state").get("position") or me
        r = self.x.call("list_nearby", distance=20000 + math.dist(me, rock["pos"]), category_ids=[25])
        for o in r.get("objects") or []:
            if o.get("group_name") == "Asteroid" and (o.get("name") or o.get("type_name")) == rock["name"]:
                d = self.at(o["ball_id"])
                p = d and self.spot(d)
                if p and math.dist(p, rock["pos"]) < 4000:
                    return str(o["ball_id"])
        return None

    def approach(self, ball, name, v, ships):
        """Get into laser range. False when the rock can't be reached."""
        d = self.at(ball)
        if not d:
            return False
        if self.shade:                                    # already placed, and out of the sun
            return d["distance"] < FIRE_M
        pos = self.spot(d)
        if pos and self.rats_near(pos, ships):
            self.x.say(f"mining: skipping {name}, NPC ships are near it"); return False
        if d["distance"] > 20000:
            self.fuel_ok(v)
            self.x.say(f"mining: leaping to {name}, {d['distance'] / 1000:,.0f} km")
            self.leap_near(pos, (d.get("centre_distance") or d["distance"]) - d["distance"] + 4000)
            d = self.at(ball)
            if not d:
                return False
        if d["distance"] < TOO_CLOSE_M:
            me = self.x.call("get_ship_state").get("position")
            if me:
                self.x.say(f"mining: too close to {name}, backing off while the lasers try")
                out = [me[i] - d["direction"][i] * (SIT_M - d["distance"]) for i in range(3)]
                self.x.call("fly_to", ball_id=0, x=out[0], y=out[1], z=out[2], distance=20, go_around=True)
                self.moved = time.time()
            return True
        if d["distance"] <= SIT_FAR:
            return True
        r = self.x.call("fly_to", ball_id=ball, distance=SIT_M, go_around=True)
        if r.get("code"):
            self.x.say(f"mining: can't fly to {name}: {r.get('message') or r['code']}"); return False
        n = 0
        while True:
            self.x.sleep(2); self.halted()
            d = self.at(ball)
            if not d:
                return False
            if d["distance"] < FIRE_M:
                return True
            n += 1
            if n % 3 == 0:
                self.danger()
            self.flight_ended(d["distance"])
            fi = self.x.call("get_flight_input")
            if not fi.get("code") and not (fi.get("guided") or {}).get("flight"):
                self.x.say(f"mining: couldn't reach {name}: {(fi.get('guided') or {}).get('last_end') or 'the flight ended'}"); return False
            self.x.say(f"mining: {d['distance'] / 1000:,.1f} km to {name}")

    def flight_ended(self, dist):
        """You grabbed the controls: hand the ship over."""
        g = self.x.call("get_flight_input").get("guided") or {}
        if str(g.get("last_end") or "").startswith("pilot took") and not g.get("flight") and dist > SIT_M + 500:
            raise Stop("you took the controls")

    def sit(self, d, now):
        """Keep 250 to 500 m between the hull and the nearest piece of rock, by its real shape: the game's distance goes by a ball
        around it. Closes in again as the rock gets eaten. Not from shade near a star: there the shadow decides."""
        s = self.shape
        if self.shade or not s.get("objs") or now - self.moved < 15:
            return
        me = self.x.call("get_ship_state")
        cd = d.get("centre_distance") or d["distance"]
        pts = [[cd * d["direction"][i] + p[i] for i in range(3)] for ps, _ in s["objs"].values() for p in ps]
        if not pts or not me.get("position"):
            return
        p = min(pts, key=lambda q: math.hypot(*q))
        far = math.hypot(*p)
        gap = far - (me.get("radius") or 50)
        if SIT_NEAR <= gap <= SIT_FAR:
            return
        g = self.x.call("get_flight_input")
        if g.get("code") or (g.get("guided") or {}).get("flight") and gap > SIT_NEAR:
            return                                        # still on its way in
        if str((g.get("guided") or {}).get("last_end") or "").startswith("pilot took"):
            return                                        # you moved it yourself: it stays where you put it
        self.moved = now
        k = (gap - SIT_M) / far
        t = [me["position"][i] + p[i] * k for i in range(3)]
        self.x.say(f"mining: {gap:,.0f} m from the rock, going to {SIT_M} m")
        self.x.call("fly_to", ball_id=0, x=t[0], y=t[1], z=t[2], distance=20, go_around=gap > SIT_M)

    # ---------- the rock's shape ----------
    def look(self, ball, d, now, missed=False):
        """The pieces facing us, read again bit by bit. None when the game gives no shape: then the aim is a guess.
        Reading everything around stalls the game for seconds at a site with much scenery, reading one object takes 0.1 s, and the
        game allows one read per 2 s: so all of it once, then one of the rock's own objects at a time, each every SHAPE_S.
        A piece gets a new id when a beam has cut it."""
        s = self.shape
        objs = s.setdefault("objs", {})                   # id -> (its points from the rock's middle, when they were read)
        if s.get("ball") != ball:
            s.update(ball=ball, t=-1e9, front=None); objs.clear()
        far = d.get("centre_distance") or d["distance"]
        if s["front"] and s.get("far") and (abs(far - s["far"]) > 0.1 * s["far"] or sum(a * b for a, b in zip(s["u"], d["direction"])) < 0.97):      # moved: other pieces face us
            s.update(far=far, u=d["direction"], front=rs.front([p for ps, _ in objs.values() for p in ps], d["direction"], far))
        if now - s["t"] < max(2.5, (MISS_LOOK_S if missed else SHAPE_S) / max(1, len(objs))):
            return s["front"]
        cd = d.get("centre_distance") or d["distance"]
        centre = [c * cd for c in d["direction"]]
        rel = lambda ps: [[p[i] - centre[i] for i in range(3)] for p in ps]
        full, reply = False, {}
        if objs and not s.get("lost"):
            b = min(objs, key=lambda k: objs[k][1])
            reply = self.x.call("get_collision_shapes", ball_id=b, reach=20000, max_triangles=100)
            if reply.get("code") == "too_soon":
                return s["front"]                         # next round: what we know still stands
            mine = rs.rock_objects(reply, centre)
            if mine:
                objs[b] = (rel([p for ps in mine.values() for p in ps]), now)
            else:                                         # cut: it goes by a new id now
                objs.pop(b); s["lost"] = True
        if (not objs or s.get("lost")) and now - s.get("full", -1e9) >= SHAPE_S:
            if reply:
                self.x.sleep(2.2)
            full, reply = True, self.x.call("get_collision_shapes", reach=min(20000, d["distance"] + 1500), max_triangles=100)      # blocks always come; the scenery's triangles aren't needed
            if reply.get("code") == "too_soon":
                return s["front"]
            s["full"] = now
            mine = rs.rock_objects(reply, centre)         # every piece of the asteroid: a hit on any of them counts
            if mine:
                objs.clear(); s["lost"] = False
                objs.update((str(reply["objects"][n].get("ball_id")), (rel(ps), now)) for n, ps in mine.items())
        pts = [p for ps, _ in objs.values() for p in ps]
        s.update(t=now, far=cd, u=d["direction"], front=rs.front(pts, d["direction"], cd) if pts else None)
        if self.rec:                                      # did it change as we cut? Kept short, to learn from
            log = self.rec.setdefault("shape", [])
            row = {"s": round(now - self.rec["t"]), "pieces": len(pts), "front": len(s["front"] or []), "objects": len(objs), "full": full}
            if not pts:
                row["reply"] = str(reply)[:300]
            if len(log) < 200:
                log.append(row)
        return s["front"]

    def ores(self):
        """The ores to aim for, or None for whatever comes."""
        if self.plan.get("ore"):
            return {self.plan["ore"]}
        return set().union(*self.families.values()) if self.families else None

    # ---------- the analyzer, while the lasers cut ----------
    def holding(self, risk):
        g = self.x.guard
        if risk != getattr(g, "bad", ""):
            return f" · HOLDING FIRE: {risk} is in the line of fire"
        return f" · HOLDING FIRE: {risk}" + (f" ({g.detail})" if getattr(g, "detail", "") else "") + ". It tries again by itself"

    def scan_start(self):
        an = self.x.analyzers()
        self.eye = {"m": an[0], "todo": [], "of": None, "seen": [], "done": [], "cuts": [], "side": False, "had": None, "at": None, "n": 0, "stay": 1, "share": 0.0, "mix": {}, "fails": 0,
                    "parts": {}, "last": None} if an else None

    def analysis(self, ball):
        """What is analyzed on every piece of this asteroid together: ({ore: blocks}, {share, mix} or {code}).
        The game keeps it per piece, and the beam scans whichever piece it meets. One piece is asked first, the others only when that one shows nothing new."""
        e, keep = self.eye, self.eye["parts"]
        kin = [ball] + sorted(self.kin - {ball})
        first = e["last"] if e["last"] in kin else ball
        for b in [first] + [k for k in kin if k != first]:
            got, a = self.counts(b)
            if a.get("code"):
                if b == ball and not keep:
                    return {}, a
                continue
            new = sum(got.values()) > sum(keep.get(b, ({}, 0, 0))[0].values())
            if b not in keep or sum(got.values()) != sum(keep[b][0].values()):       # fewer: the lasers cut scanned rock away
                share = a.get("analyzed_share") or 0
                keep[b] = (got, a.get("analyzed") or sum(got.values()), a.get("solid") or (sum(got.values()) / share if share else 0))
            if new:
                e["last"] = b
                self.x.memory.scanned(b, a)
                break
        have = {}
        for got, _, _ in keep.values():
            for o, k in got.items():
                have[o] = have.get(o, 0) + k
        sizes = [z for _, _, z in keep.values() if z]     # a piece nobody scanned yet doesn't say how big it is: taken as average
        whole = sum(sizes) / len(sizes) * len(kin) if sizes else 0
        return have, {"share": min(1.0, sum(n for _, n, _ in keep.values()) / whole) if whole else 0.0,
                      "mix": {o: k / sum(have.values()) for o, k in have.items()} if have else {}}

    def eye_on(self, m, ball, p):
        """Hold the analyzer on a spot. Fired afresh it reads after 2 s; a beam that is on takes 5-7 s to swing over (measured 2026-12-30)."""
        if m in self.x.held:
            self.let_go(m); self.x.sleep(AGAIN_S)
        self.x.held[m] = p
        return self.x.call("start_mining", module_id=m, ball_id=ball, x=p[0], y=p[1], z=p[2])

    def scan_step(self, ball, d, front, low):
        """One step of the scan: note what the last aim added, then aim again: where the lasers cut, moving along when they do, and
        only once the rock there is read at the patches around it. Returns why this rock isn't worth it, or ""."""
        e = self.eye
        if not e:
            return ""
        m, u = e["m"], d["direction"]
        if low:                                           # the lasers need the capacitor more
            if m in self.x.held:
                self.let_go(m)
            return ""
        had, a = self.analysis(ball)
        near = lambda p, q: math.dist(p, q) <= rs.PATCH_M * 0.6
        cuts = e["cuts"] = [a for k, a in self.x.held.items() if k != m] or e["cuts"]      # while the lasers rest: where they were
        fresh = [c for c in cuts if not any(near(c, q) for q in e["done"] + ([e["at"]] if e["at"] else []))]      # cut, and not read yet
        if a.get("code"):
            e["fails"] += 1
        else:
            e["share"], e["mix"] = a["share"], a["mix"]
            if e["at"] and e["had"] is not None:
                got = {o: k - e["had"].get(o, 0) for o, k in had.items() if k > e["had"].get(o, 0)}
                if got:
                    self.x.memory.set_map(ball, (self.x.memory.map_of(ball) or []) + [{"at": [round(c, 1) for c in e["at"]], "got": got}])
                    if sum(got.values()) >= 10 and m in self.x.held and e["share"] < 0.995 \
                            and (any(near(c, e["at"]) for c in cuts) or not fresh and e["stay"] < STAY):
                        e["had"] = had; e["stay"] += 1    # still finding rock there
                        if self.rec:
                            self.rec["scan"], self.rec["analyzed"] = {k: round(v, 4) for k, v in e["mix"].items()}, round(e["share"], 3)
                        return self.poor(e)
            e["had"] = had
            if self.rec:
                self.rec["scan"], self.rec["analyzed"] = {k: round(v, 4) for k, v in e["mix"].items()}, round(e["share"], 3)
        if e["share"] >= 0.995 or e["fails"] > 3 or e["n"] > MAP_MOST:
            self.let_go(m) if m in self.x.held else None
            self.eye = None
            return self.poor(e)
        if not e["todo"] and e["of"] != self.shape["t"]:  # only what isn't mapped yet: the side we see, later what the cutting laid bare
            e["of"] = self.shape["t"]
            cd = d.get("centre_distance") or d["distance"]
            known = [s["at"] for s in self.x.memory.map_of(ball) or []] + e["seen"]
            e["todo"] = [p for p in rs.patches(front or rs.disc(u, max(50.0, cd - d["distance"] - 50), rs.PATCH_M), u, MAP_MOST)
                         if all(math.dist(p, q) > rs.PATCH_M * 0.75 for q in known)]
        if e["at"]:
            e["done"].append(e["at"])
        if not e["todo"] and not fresh:
            e["side"], e["at"] = True, None
            if m in self.x.held:
                self.let_go(m)
            return self.poor(e)
        if fresh:
            p = fresh[0]
        else:
            p = min(e["todo"], key=lambda q: min((math.dist(q, c) for c in cuts), default=0)); e["todo"].remove(p)
        e["stay"] = 1
        q = self.eye_on(m, ball, p)
        if q.get("code"):
            self.x.held.pop(m, None)
            e["fails"] += 1; p = None
        else:
            self.x.held[m] = p
            e["seen"].append(p)
        e["at"] = p; e["n"] += 1
        return self.poor(e)

    def poor(self, e):
        """Craft wants something this rock hardly has."""
        if not self.families or self.plan.get("ore") or self.rocks_asked or not e["mix"] or e["share"] < 0.5 and not e["side"]:
            return ""
        want = set().union(*self.families.values())
        have = sum(e["mix"].get(o, 0) for o in want)
        return "" if have >= POOR else f"only {have:.1%} of what you need: it is {', '.join(sorted(e['mix'], key=e['mix'].get, reverse=True)[:2])}"

    # ---------- cutting ----------
    def let_go(self, m):
        if m in self.x.held:
            self.x.call("stop_mining", module_id=m)
            self.x.held.pop(m, None)

    def lens(self, m):
        """Load a spare lens. Racks feed their laser themselves, so an empty one gets a few seconds first."""
        ch = self.x.call("list_charges", module_id=m)
        if (ch.get("loaded") or {}).get("quantity"):
            return True
        spare = next((a for a in ch.get("available") or [] if a.get("quantity")), None)
        return bool(spare) and not self.x.call("load_charge", module_id=m, type_id=spare["type_id"]).get("code")

    def cut_enough(self):
        """Would what floats around us cover the list or fill the hold? How much a pile holds goes by the ones that came aboard."""
        got = (self.rec or {}).get("ore") or {}
        if sum(self.came_in.values()) < 2 or not got:
            return ""
        all_n, items, m3 = sum(self.came_in.values()), dict(self.items), 0.0
        for t, k in self.loose.items():
            g, n = got.get(t), self.came_in.get(t, 0)
            if not g or not n:                            # none of this kind aboard yet: as big as the others
                g, n = {"n": sum(v["n"] for v in got.values()), "m3": sum(v["m3"] for v in got.values())}, all_n
            items[t] = items.get(t, 0) + k * g["n"] / n; m3 += k * g["m3"] / n
        if self.cap and self.used + m3 >= FULL * self.cap:
            return "enough cut to fill the hold"
        if self.plan.get("wants") and not self.plan["wants"](items):
            return "enough cut for the shopping list"
        return ""

    def collect(self, rng):
        """Every loose pile around, with an eye on who comes near. Returns (why it stopped, whether that ends the job)."""
        self.x.wanted, self.x.only = self.ores() or set(), bool(self.plan.get("ore"))      # these come first; cutting for one ore, nothing else comes aboard
        while True:
            try:
                return self.x.scoop(rng, self.attacked)
            except Moved:                                 # hid from an NPC: back for the rest
                self.takes.clear()

    def take_ore(self, now):
        """Take the piles in reach. The ship reels them in one at a time, 5 to 8 s each (measured), and drops orders beyond two."""
        n, piles = 0, {str(o["ball_id"]): o for o in self.x.piles(2400 if self.shade else 4000)}
        self.around |= {o["type_name"] for o in piles.values() if o.get("type_name")}
        if self.plan.get("ore"):                          # the rest stays out there (the user's rule)
            piles = {b: o for b, o in piles.items() if o.get("type_name") == self.plan["ore"]}
        if any(b not in piles for b in self.takes) or not self.takes:
            self.came = now                               # one of those we asked for is in
        for b in [b for b in self.takes if b not in piles]:
            t = self.kinds.get(b); self.came_in[t] = self.came_in.get(t, 0) + 1
        self.takes = {b: k for b, k in self.takes.items() if b in piles}
        self.kinds, self.loose = {b: o.get("type_name") for b, o in piles.items()}, {}
        for b, t in self.kinds.items():
            if b not in self.wont:
                self.loose[t] = self.loose.get(t, 0) + 1
        piles = {b: o for b, o in piles.items() if (o.get("distance") or 0) <= 2200}      # the harpoon's reach
        if now - self.came > STUCK_S and sum(self.takes.values()) >= 6:
            raise Stop("the ore isn't coming aboard (no container with room for it?)")
        want = self.ores() or ()                          # the ore you are after comes before what is nearest (the user's Brimstone, 2026-12-31)
        for b in sorted(piles, key=lambda b: (self.takes.get(b, 0), piles[b].get("type_name") not in want, piles[b].get("distance") or 0)):
            if now - self.sent.get(b, -1e9) < 20:
                continue
            r = self.x.call("take", ball_id=b)
            self.sent[b] = now; self.takes[b] = self.takes.get(b, 0) + 1
            low = f"{r.get('code') or ''} {r.get('message') or ''}".lower()
            if r.get("code") and any(w in low for w in ("full", "notenoughcargo", "not enough cargo", "not enough space", "no room", "capacity", "overload")):
                raise Stop("hold full", good=True)
            n += 1
            if n == 2:
                break
            self.x.sleep(0.6)

    def resting(self, v, now):
        """Why the lasers wait for the capacitor and for how long. Live 2026-12-30: the reactors were off after a fuel change, and
        "resting" for 7 minutes looked as if Mine had stopped."""
        c, most = v.get("capacitor") or 0, v.get("capacitor_capacity") or 1
        t0, c0 = self.rest_at = self.rest_at or (now, c)
        text = f" · capacitor {c / most:.0%}, lasers on again at {CAP_OK:.0%}"
        if now - t0 >= 10:
            rate = (c - c0) / (now - t0)
            left = (CAP_OK * most - c) / rate if rate > 0 else None
            text += ": it isn't charging" if left is None else f", about {left / 60:,.0f} min" if left >= 90 else f", about {max(1, left):.0f} s"
            if left is None or left > 120:
                text += ". Check that a reactor is online and has its fuel"
        return text

    def cut(self, ball, name):
        """Cut one rock until nothing is left to hit. Returns "" or why this rock is given up."""
        st = {m: {"tries": 0, "miss": None, "rest": 0.0, "hot": False, "why": "", "lens": 0, "on": False, "shot": None} for m in self.x.lasers()}
        if not st:
            raise Stop("no Cutting Laser is fitted and online")
        beams = self.rec["beams"] if self.rec else []
        if self.rec:
            self.rec["lasers"] = len(st)
        low, tick, hit_any = False, 0, False
        rockmap, ores = self.x.memory.map_of(ball), self.ores()
        ore, spent = self.plan.get("ore"), []             # cutting for one ore; the spots that are dug out
        dig = {"at": None, "far": None, "deep": 0.0, "mark": 0.0, "found": None, "s": 0.0, "last": 0.0, "any": False}      # the hole we are in: its aim, where it began, how deep it is, when ore last turned up
        self.scan_start()
        mapped = bool(rockmap)                            # known from before: then only the spots that hold what we want
        missed, dry, dry_spots = [], 0, 0                               # spots that didn't bite; rounds without a spot for the ore we want
        one = {"at": None, "by_shape": False, "bad": 0, "close": CLOSE_TRIES}   # the user's rule: every laser on the same spot. bad: how often one missed where another cuts

        def move_on():
            """Every laser off that spot; the next one to fire picks a new one for all."""
            for k in [k for k in self.x.held if k in st]:
                self.let_go(k); st[k].update(miss=None, shot=None, on=False, rest=time.time() + 1.5)
            one.update(at=None, bad=0)
        try:
            while True:
                self.halted()
                v, _ = self.danger()
                now, d = time.time(), self.at(ball)
                if not d:
                    return ""                             # all of it is gone
                if d["distance"] > REACH_M:
                    self.flight_ended(d["distance"])
                    raise Stop(f"your ship moved away from {name}")
                self.x.guard.refresh()
                cd, u = d.get("centre_distance") or d["distance"], d["direction"]
                r = max(50.0, cd - d["distance"] - (self.x.call("get_ship_state").get("radius") or 0))
                cap = (v.get("capacitor") or 0) / (v.get("capacitor_capacity") or 1)
                low = cap <= CAP_LOW or (low and cap < CAP_OK)
                if not low:
                    self.rest_at = None
                rockmap = self.x.memory.map_of(ball)      # it grows as the analyzer sweeps
                risk, ores = "", self.ores()              # Craft's list gets shorter as the ore comes in
                if (rockmap and ores) or tick % 6 == 0:
                    self.look(ball, d, now)
                self.sit(d, now)
                rich = rs.best_share(rockmap, rs.fresh(self.shape["front"], spent, u, cd), ores) if rockmap and ores and self.shape["front"] else 0
                for m, s in st.items():
                    self.halted()
                    b = self.x.call("get_beam_state", module_id=m)
                    heat = b.get("heat") or {}
                    level = heat.get("level") or 0
                    s["hot"] = bool(heat.get("overheated")) or level >= HOT or (s["hot"] and level > COOL)
                    fails = [f for f in b.get("failures") or [] if f.get("module_id") in (m, None) and f.get("at", 0) > now - TICK_S - 1]
                    if m in self.x.held:
                        aim = self.x.held[m]
                        risk = risk or self.x.guard.line(ball, unit([u[i] * cd + aim[i] for i in range(3)]), cd, REACH_M)
                        if risk or low or s["hot"]:
                            self.let_go(m); s.update(miss=None, on=False, rest=now + 1.5)
                            if risk:                      # another spot may have a free line
                                move_on()
                            continue
                        if rockmap and ores and not ore and self.shape["front"] and s.get("by_shape"):      # for one ore: down to where it lies
                            left = rs.share(rockmap, rs.under(self.shape["front"], aim, u, cd), ores) or 0
                            if left < min(rs.RICH, rich / 2):            # cut through what we want: there are better spots than this
                                move_on(); continue
                        if b.get("hitting") and str(b.get("hit_ball_id") or ball) in self.kin | {ball}:
                            if s.get("shot") is not None:
                                beams.append([s["shot"], True, s["by_shape"]]); s["shot"] = None
                            s.update(miss=None, tries=0, why="", on=True, far=b.get("reach")); hit_any = True; continue
                        s["on"], s["miss"] = False, s["miss"] or now
                        if fails:
                            s["why"] = WHY.get(fails[-1].get("reason"), str(fails[-1].get("reason")))
                        if now - s["miss"] < MISS_S and not fails:
                            continue
                        if s.get("shot") is not None and not fails:
                            beams.append([s["shot"], False, s["by_shape"]])
                        s["shot"] = None
                        self.let_go(m)                    # sliding a held beam never bites: fire a fresh one next round
                        close = not fails and d["distance"] < TOO_CLOSE_M and one["close"] > 0
                        s.update(miss=None, rest=now + 1.5, tries=s["tries"] + (0 if fails or close else 1))
                        if close:
                            one["close"] -= 1; move_on()
                        elif not fails:
                            cutting = any(st[k]["on"] for k in self.x.held if k in st)
                            one["bad"] += 1
                            if not cutting or one["bad"] > 1:      # one gets a second try where another cuts, then all move
                                missed = (missed + [aim])[-12:]
                                for k in [k for k in self.x.held if k in st and not st[k]["on"]]:
                                    st[k]["tries"] += 1
                                move_on()
                        if any(f.get("reason") == "MiningLaserTooWeak" for f in fails):
                            s["tries"] = TRIES + 1
                        if any(f.get("reason") == "NoCharges" for f in fails):
                            s["lens"] += 1
                            if self.lens(m):
                                s["lens"], s["rest"] = 0, now + 5
                            elif s["lens"] > 3:
                                s["tries"] = TRIES + 1; s["why"] = "out of lenses"
                        continue
                    if low or s["hot"] or now < s["rest"] or b.get("stopping") or s["tries"] > TRIES:
                        continue
                    if any(st[k]["miss"] and st[k]["shot"] is None for k in self.x.held if k in st):
                        continue                          # the others are just through that spot: wait for the next one
                    front, aim = self.look(ball, d, now, bool(missed and s["tries"])), one["at"]
                    front = front and rs.fresh(front, spent, u, cd)
                    if aim and not any(k in st for k in self.x.held):      # all of them rested: is that spot still worth it?
                        if ore and self.shape_points():
                            gone = rs.bottom(self.shape_points(), aim, u, cd) is None
                        elif front:
                            p = rs.under(front, aim, u, cd)
                            gone = rs.beside(p, aim, u, cd) > rs.GONE_M or rockmap and ores and one["by_shape"] and (rs.share(rockmap, p, ores) or 0) < min(rs.RICH, rich / 2)
                        else:
                            gone = sum(aim[i] * u[i] for i in range(3)) > 0      # on the far side by now
                        if gone:
                            aim = None
                    if not aim:
                        if front:
                            aim = rs.pick(front, missed, u, cd, rockmap, ores, random)
                            if not aim and self.eye and not mapped:      # still scanning: what we want may be where it hasn't looked yet
                                aim = rs.pick(front, missed, u, cd, rnd=random)
                            if not aim and rockmap and ores:
                                one["at"] = None; dry += 1; continue
                        one.update(at=aim or aim_spot([-c for c in u], r, s["tries"]), by_shape=bool(aim), bad=0)
                        aim = one["at"]
                    s["by_shape"] = one["by_shape"]
                    risk = risk or self.x.guard.line(ball, unit([u[i] * cd + aim[i] for i in range(3)]), cd, REACH_M)
                    if risk:
                        move_on(); continue
                    s["shot"] = s["tries"]
                    self.x.held[m] = aim                  # noted before the order goes out, so Stop lets go of it too
                    q = self.x.call("start_mining", module_id=m, ball_id=ball, x=aim[0], y=aim[1], z=aim[2])
                    if q.get("code"):
                        self.x.held.pop(m, None)
                        if q["code"] == "stopped":
                            raise Stop("")
                        if q["code"] == "scope_denied":
                            raise Stop("not allowed yet: press Pair with game")
                        if q["code"] == "not_mineable":
                            return "it can't be mined"
                        s["shot"] = None; s["tries"] += 1; s["why"] = str(q.get("message") or q["code"]); s["rest"] = now + 1.5
                lit = [k for k in self.x.held if k in st]
                if dry > 2 * len(st) and not lit:
                    if hit_any:
                        return "no more " + self.plan["ore"] + " in reach from here" if self.plan.get("ore") else ""
                    return "no " + " or ".join(sorted(ores)) + " in reach from this side"
                if lit:
                    dry = 0
                if all(s["tries"] > TRIES for s in st.values()):
                    why = "; ".join(sorted({s["why"] for s in st.values() if s["why"]}))
                    if "out of lenses" in why:
                        raise Stop("out of lenses")
                    return "" if hit_any else why or "no beam would bite"
                tick += 1
                why = self.scan_step(ball, d, self.shape["front"], low)
                if why:
                    return why
                self.take_ore(now)
                if tick % 3 == 0:
                    self.hold()
                    full = self.cut_enough()
                    if full:
                        self.x.say(f"mining: {full}, picking up the {sum(self.loose.values())} piles that float around")
                        self.enough = True
                        return full
                if ore and rockmap and one["at"] and self.dug_out(dig, one["at"], ore, u, cd, bool(lit), [st[k].get("far") for k in lit if st[k]["on"]]):
                    spent.append(one["at"])
                    dry_spots = 0 if dig["any"] else dry_spots + 1
                    if dry_spots >= DRY_SPOTS:
                        return f"no more {ore} in reach from here, {DRY_SPOTS} spots had none"
                    self.x.say(f"mining {name}: {'that was all the' if dig['any'] else 'no'} {ore} at this spot, on to the next best")
                    move_on()
                on = len(lit)
                self.x.say(f"mining {name} · {on}/{len(st)} lasers · {self.used:,.0f} m³ in the hold" + (f" · {self.eye['share']:.0%} analyzed" if self.eye else "") + (
                    self.holding(risk) if risk else self.resting(v, now) if low else f" · {dig['deep']:,.0f} m deep, {'cutting' if dig['any'] else 'digging for'} {ore}" if ore and rockmap and dig["at"] else
                    f" · best spot {rich:.1%} {' or '.join(sorted(ores))}" if rich else
                    " · cooling down" if not on and any(s["hot"] for s in st.values()) else ""))
                self.x.sleep(TICK_S / 2)
                self.attacked()                           # one light look in between: every second counts then
                self.x.sleep(TICK_S / 2)
        finally:
            for m in list(self.x.held):
                self.let_go(m)

    def dug_out(self, dig, aim, ore, u, cd, lit, ends=()):
        """Is this hole deep enough? The ore can lie under several layers of something else (the user, 2026-12-31), and the map only says
        it is somewhere in the 150 m under a spot: so what comes out first doesn't count.
        ends: how far off each beam ends, from the ship's middle, as the game draws it: that grows with the hole. The rock's blocks told
        nothing (2027-01-01: "0 m deep" for 7 minutes, in a hole of 90 m): those beside the hole are as near the beam as the next ones in it."""
        found = (self.rec or {}).get("ore", {}).get(ore, {}).get("n", 0), self.came_in.get(ore, 0) + self.loose.get(ore, 0)      # aboard; cut, but maybe still floating
        if dig["at"] != aim:
            dig.update(at=aim, far=None, deep=0.0, mark=0.0, found=found, s=0.0, last=0.0, any=False)
        ends = [e for e in ends if e]
        b = min(ends) if ends else rs.bottom(self.shape_points(), aim, u, cd) if lit else None
        if b is not None:
            b -= math.dist(aim, [-cd * c for c in u])     # from where the spot is now, so the ship may move meanwhile
            deep = min(b, dig["far"]) if dig["far"] is not None else 0.0      # twice in a row: a beam still swinging over reads anything
            if deep > dig["mark"] + 5:
                dig.update(mark=deep, s=0.0)
            dig.update(far=b, deep=max(dig["deep"], deep))
        dig["s"] += TICK_S if lit else 0
        if any(a > c for a, c in zip(found, dig["found"])):
            dig.update(found=found, last=dig["deep"], s=0.0, any=True)
        return dig["s"] > DIG_S or dig["deep"] >= DIG_M and dig["deep"] - dig["last"] >= DIG_ON_M

    # ---------- mapping ----------
    def counts(self, ball):
        r = self.x.call("get_rock_analysis", ball_id=ball)
        got = {}
        for m in r.get("materials") or []:
            n = str(m.get("type_name") or m.get("material") or "?")
            got[n] = got.get(n, 0) + (m.get("voxels") or 0)
        return got, r

    def run_map(self):
        """Map the rock; when it gets too hot, go on from the shade beside it. Returns (why it ended, good)."""
        rock, done, turn = {"name": self.plan["name"]}, [], 0
        while True:
            try:
                try:
                    return self.sweep(rock, done)
                except Heat as e:
                    self.travelled = True
                    turn += 1
                    if turn > TURNS:
                        return self.leave(str(e), rock), False
                    self.cover(rock)
            except Moved:                                 # hid from an NPC, and it's gone: go on with what is left
                continue
            except Stop as e:
                return self.leave(str(e), rock), e.good

    def sweep(self, rock, done):
        """Sweep the Material Analyzer over the side of the rock that faces us and note what each aim added, then fly round to the
        side with the most left to scan, until nothing is. Always ends with Stop or Heat.
        rock: gets its place; done: the spots looked at so far."""
        ball, name, out, share = self.plan["ball"], self.plan["name"], [], 0.0
        try:
            self.temp()
            an = self.x.analyzers()
            if not an:
                raise Stop("no Material Analyzer is fitted and online")
            m = an[0]
            at = self.at(ball)
            at = at and self.spot(at)
            if at:
                rock["pos"] = at
            v, ships = self.danger()
            if at and (self.x.sun_k(at) or 0) > self.hot:
                why = self.go_in(rock)
                ball = None if why else self.locate(rock)
                if not ball:
                    raise Stop(why or "it isn't there any more")
            if not self.approach(ball, name, v, ships):
                raise Stop("couldn't get to it")
            self.gather(ball); self.scan_start()          # a Shocked rock is several pieces, and the beam scans whichever it meets
            had, a = self.analysis(ball); share = a.get("share") or 0.0
            old, been, poor, before = self.x.memory.map_of(ball) or [], [], 0, share
            if had and not done:                          # mapped in part before: only what is missing
                done += [q["at"] for q in old]
            while True:
                d, u, r = self.settled(ball)
                been.append([-c for c in u])
                if share >= 0.995:                        # the flight round got the rest
                    break
                front = self.look(ball, d, time.time())
                spots = self.unseen(rs.patches(front or rs.disc(u, r, rs.PATCH_M), u, MAP_MOST), done)
                had, share = self.sweep_side(m, ball, name, spots, len(been), had, share, out, done)
                if spots:
                    poor = poor + 1 if share - before < MAP_GAIN else 0      # what the flight there added counts too
                before = share
                over = share >= 0.995 or self.shade or poor > 1
                way = None if over else self.next_side(been, r, done)
                if not way:
                    break
                for k in list(self.x.held):
                    self.let_go(k)
                g = {"m": m, "had": had, "share": share, "out": out, "done": done}
                try:
                    self.go_round(ball, name, way, r, "mapping", g)
                finally:
                    had, share = g["had"], g["share"]
            raise Stop(f"{name}: {len(out)} spots from {len(been)} side{'s' * (len(been) > 1)}, {share:.0%} analyzed" + (
                ". The other side is in the sun, too hot to go there" if self.shade and share < 0.9 else ""), good=True)
        finally:
            for k in list(self.x.held):
                self.let_go(k)
            if any(q["got"] for q in out):                # half a map is still worth having
                self.x.memory.set_map(ball, old + [q for q in out if q["got"]])

    def settled(self, ball):
        """Wait until the ship sits still: the aims are worked out for one spot. (where the rock is, its direction, its radius)"""
        while True:
            d = self.at(ball)
            if not d:
                raise Stop("it isn't there any more")
            if d["distance"] <= SIT_M + 600 and (self.x.call("get_ship_state").get("speed") or 0) < 5:
                break
            self.flight_ended(d["distance"])
            if not (self.x.call("get_flight_input").get("guided") or {}).get("flight") and d["distance"] > SIT_M + 600:
                break
            self.x.sleep(2); self.halted()
        return d, d["direction"], max(50.0, (d.get("centre_distance") or d["distance"]) - d["distance"] - (self.x.call("get_ship_state").get("radius") or 0))

    def unseen(self, spots, done):
        return [p for p in spots if all(math.dist(p, q) > 0.9 * rs.PATCH_M for q in done)]

    def shape_points(self):
        return [p for ps, _ in self.shape.get("objs", {}).values() for p in ps]

    def stand(self, r):
        """How far from the rock's middle to sit, clear of its farthest corner."""
        return max([r] + [math.hypot(*p) for p in self.shape_points()]) + SIT_M + (self.x.call("get_ship_state").get("radius") or 50)

    def next_side(self, been, r, done):
        """The direction from the rock to the side with the most left to scan, or None. been: the sides looked at already."""
        if len(been) >= MAP_SIDES:
            return None
        e, pts, far = been[0], self.shape_points(), self.stand(r)
        a, b = rs._sides(e)
        rows = []
        for way in ([-c for c in e], a, [-c for c in a], b, [-c for c in b], e):
            if any(sum(way[i] * w[i] for i in range(3)) > 0.9 for w in been):
                continue
            u = [-c for c in way]
            rows.append((len(self.unseen(rs.patches(rs.front(pts, u, far) if pts else rs.disc(u, r, rs.PATCH_M), u, MAP_MOST), done)), way))
        n, way = max(rows, key=lambda x: x[0], default=(0, None))
        return way if n >= MAP_NEW else None

    def glide(self, g, ball, way, r, u, far):
        """The analyzer while the ship flies round (the user's rule: no flight without scanning). Its aim is a point on the rock, and the
        game keeps it there as we move; a new one, ahead of us, as soon as this one adds little. Nothing here ever stops the flight.
        g: {m, had, share, out, done}, brought up to date; u: from the ship to the rock's middle, far: how far off that is."""
        now = time.time()
        if g["share"] >= 0.995 or g.setdefault("fails", 0) > 2:
            if g["m"] in self.x.held:
                self.let_go(g["m"])
            return
        if g.get("at"):
            if now - g["since"] < MAP_HOLD_S:
                return
            if self.glide_read(g, ball):
                g["since"] = now - MAP_HOLD_S + MAP_MORE_S      # still finding rock there
                return
            self.glide_note(g)
        ahead, pts = unit([way[i] - u[i] for i in range(3)]), self.shape_points()
        spots = self.unseen(rs.patches(rs.front(pts, u, far) if pts else rs.disc(u, r, rs.PATCH_M), u, MAP_MOST), g["done"] + g.setdefault("tried", []))
        if not spots:
            return
        p = max(spots, key=lambda q: sum(a * b for a, b in zip(unit(q), ahead)))
        if self.eye_on(g["m"], ball, p).get("code"):
            self.x.held.pop(g["m"], None); g["fails"] += 1
            return
        self.cutting = True
        g.update(at=p, since=time.time(), got={})

    def glide_read(self, g, ball):
        """What the analyzer added since the last look. True while it is still finding a good deal at this spot."""
        now_has, a = self.analysis(ball)
        if a.get("code"):
            g["fails"] += 1
            return False
        more = {o: k - g["had"].get(o, 0) for o, k in now_has.items() if k > g["had"].get(o, 0)}
        g["had"], g["share"] = now_has, a["share"]
        for o, k in more.items():
            g["got"][o] = g["got"].get(o, 0) + k
        return sum(more.values()) >= 0.2 * max(5, sum(g["got"].values()))

    def glide_note(self, g):
        """Done with this spot. One that gave nothing gets another look once we are there: it may have been out of the beam's reach."""
        p, g["at"] = g.get("at"), None
        if p and g["got"]:
            g["out"].append({"at": [round(c, 1) for c in p], "got": g["got"]}); g["done"].append(p)
        elif p:
            g["tried"].append(p)

    def go_round(self, ball, name, way, r, what, g=None):
        """Fly round the rock to that side, in legs that stay clear of it. g: the analyzer goes on scanning on the way (see glide)."""
        try:
            self.fly_round(ball, name, way, r, what, g)
            if g and g.get("at") and g["share"] < 0.995:
                self.glide_read(g, ball)
        finally:
            if g:
                if g.get("at"):
                    self.glide_note(g)
                self.let_go(g["m"])

    def fly_round(self, ball, name, way, r, what, g):
        me, d = self.x.call("get_ship_state").get("position"), self.at(ball)
        if not me or not d:
            raise Stop("it isn't there any more")
        mid, far = self.spot(d), self.stand(r)
        legs = rs.arc([-c for c in d["direction"]], way)
        for n, v in enumerate(legs):
            last = n == len(legs) - 1
            t = [mid[i] + v[i] * far * (1 if last else 1.2) for i in range(3)]
            q = self.x.call("fly_to", ball_id=0, x=t[0], y=t[1], z=t[2], distance=20 if last else 60, go_around=True)
            if q.get("code"):
                raise Stop(f"can't fly round {name}: {q.get('message') or q['code']}")
            while True:
                self.x.sleep(2); self.halted(); vit, _ = self.danger()
                fi, me = self.x.call("get_flight_input"), self.x.call("get_ship_state").get("position") or me
                self.x.say(f"{what} {name}: flying round to another side, {math.dist(me, t):,.0f} m" + (f" · scanning, {g['share']:.0%} analyzed" if g and g["m"] in self.x.held else ""))
                if not fi.get("code") and not (fi.get("guided") or {}).get("flight"):
                    if str((fi.get("guided") or {}).get("last_end") or "").startswith("pilot took"):
                        raise Stop("you took the controls")
                    break
                if g and (vit.get("capacitor") or 0) > CAP_LOW * (vit.get("capacitor_capacity") or 1):
                    self.glide(g, ball, way, r, unit([mid[i] - me[i] for i in range(3)]), math.dist(mid, me))
                elif g and g["m"] in self.x.held:         # the engines need it more
                    if g.get("at"):
                        self.glide_note(g)
                    self.let_go(g["m"])
            if math.dist(me, t) > 300:                    # something is in the way: scan what can be seen from here
                break
        self.x.call("stop")

    def to_ore(self, ball, name, been):
        """Cutting for one ore: fly to the side where the map shows it running deepest along the beam, so little else gets cut, and where
        there is a fair amount of it; not when this side is about as good.
        been: the sides cut from already. False when no other side has any worth the trip."""
        ore, rockmap, d = self.plan.get("ore"), self.x.memory.map_of(ball), self.at(ball)
        if not ore or not rockmap or not d or self.shade:
            return False
        self.look(ball, d, time.time())
        pts, u = self.shape_points(), d["direction"]
        if not pts:
            return False
        r = max(50.0, (d.get("centre_distance") or d["distance"]) - d["distance"] - (self.x.call("get_ship_state").get("radius") or 0))
        far, least, rock = self.stand(r), min(rs.RICH, rs.average(rockmap, {ore}) / 2), rs.cells(pts)
        def worth(way):
            """(how much there is, how deep it runs)"""
            v = [-c for c in way]
            rows = [(rs.share(rockmap, p, {ore}) or 0, p) for p in rs.patches(rs.front(pts, v, far), v, MAP_MOST)]
            runs = [s * rs.run(rockmap, rock, p, v, {ore}) for s, p in rows if s and s >= least]
            return sum(runs), sum(runs) / (len(runs) or 1)
        here, (a, b) = [-c for c in u], rs._sides(u)
        first = not been
        been.append(here)
        ways = [w for w in ([-c for c in here], a, [-c for c in a], b, [-c for c in b]) if all(sum(w[i] * o[i] for i in range(3)) < 0.8 for o in been)]
        rows = [(*worth(w), w) for w in ways] + ([(*worth(here), None)] if first else [])
        most = max((x[0] for x in rows), default=0)
        if not most or len(been) > MAP_SIDES:
            return False
        fair = [x for x in rows if x[0] >= 0.4 * most]
        best = max(fair, key=lambda x: x[1])
        if not best[2] or any(x[2] is None and x[1] >= 0.8 * best[1] for x in fair):
            return False
        self.x.say(f"mining: the {ore} is on another side of {name}")
        if not self.eye:
            self.scan_start()
        if not self.eye:                                  # no analyzer aboard
            self.go_round(ball, name, best[2], r, "mining")
            return True
        had, a = self.analysis(ball)
        g = {"m": self.eye["m"], "had": had, "share": a.get("share") or 0.0, "out": [], "done": [q["at"] for q in rockmap]}
        try:
            self.go_round(ball, name, best[2], r, "mining", g)
        finally:
            if g["out"]:
                self.x.memory.set_map(ball, rockmap + g["out"])
        return True

    def cut_sides(self, ball, name):
        """cut(), and for one ore from every side that has some."""
        been = []
        if self.to_ore(ball, name, been):
            been.append([-c for c in (self.at(ball) or {"direction": been[0]})["direction"]])
        ore, sides = self.plan.get("ore"), 0
        while True:
            have = self.rec["ore"].get(ore, {}).get("n", 0) if self.rec else 0
            why = self.cut(ball, name); sides += 1
            none = sides > 1 and self.rec and not self.loose.get(ore) and self.rec["ore"].get(ore, {}).get("n", 0) <= have      # a second side with nothing: the map is wrong
            if "in reach from" not in why or none or not self.to_ore(ball, name, been):
                return why

    def sweep_side(self, m, ball, name, spots, side, had, share, out, done):
        """The analyzer over these spots, one after the other. Returns (what is analyzed now, share of the rock)."""
        dry = 0
        for n, p in enumerate(spots):
            self.halted()
            if n % 2 == 0:
                self.danger()
            else:
                self.attacked()                           # a light look at every spot: seconds count
            self.x.say(f"mapping {name} · side {side}, spot {n + 1} of {len(spots)} · {share:.0%} analyzed")
            q = self.eye_on(m, ball, p)
            if q.get("code"):
                raise Stop("" if q["code"] == "stopped" else "the analyzer won't start: " + str(q.get("message") or q["code"]))
            self.cutting = True                           # from here on it is ours to get the ship out
            self.x.sleep(MAP_HOLD_S / 2); self.attacked(); self.x.sleep(MAP_HOLD_S / 2)
            got = {}
            for _ in range(4):
                now_has, a = self.analysis(ball)
                if a.get("code"):
                    raise Stop("can't read the analysis: " + str(a.get("message") or a["code"]))
                more = {o: k - had.get(o, 0) for o, k in now_has.items() if k > had.get(o, 0)}
                had, share = now_has, a["share"]
                for o, k in more.items():
                    got[o] = got.get(o, 0) + k
                if sum(more.values()) < 0.2 * max(5, sum(got.values())):
                    break
                self.x.sleep(MAP_MORE_S); self.halted()
            out.append({"at": [round(c, 1) for c in p], "got": got}); done.append(p)
            dry = 0 if got else dry + 1
            if share >= 0.995 or dry >= MAP_DRY:
                break
        return had, share

    # ---------- the whole job ----------
    def run(self):
        """Returns (why it ended, good). An empty why means Stop was pressed."""
        misses = turns = 0
        try:
            rock = {k: self.plan[k] for k in ("ball", "mem", "name", "pos") if self.plan.get(k)}
            self.hold(); self.temp()
            while True:
                try:
                    self.halted()
                    v, ships = self.danger()
                    rock = rock if rock.get("ball") or rock.get("mem") else self.choose()
                    if not rock and self.plan.get("more") and self.next_site(v):
                        rock = {}
                        continue
                    if not rock:
                        raise Stop("no more rocks like that within reach" if self.rocks else f"no rock like that within {RANGE_M / 1000:,.0f} km", good=bool(self.rocks))
                    self.skip.add(rock.get("ball") or rock["mem"])
                    self.shade, name = False, rock.get("name") or "the rock"
                    if rock.get("ball") and not rock.get("pos"):
                        d = self.at(rock["ball"])
                        rock["pos"] = d and self.spot(d)
                    near_star = bool(rock.get("pos")) and (self.x.sun_k(rock["pos"]) or 0) > self.hot
                    if near_star:
                        self.fuel_ok(v)
                    ball = None if near_star else rock.get("ball") or self.find(rock, v, ships)
                    why = "it isn't there any more"
                    if near_star:
                        why = self.go_in(rock) or why
                        ball = self.locate(rock) if self.shade else None
                        if ball:
                            self.danger()
                            self.other_shade(ball, self.at(ball) or {"direction": [0, 0, 0], "distance": 0})
                    if ball:
                        self.skip.add(ball)
                        self.gather(ball)
                        self.x.say(f"mining: next is {name}" + (f", for {' or '.join(sorted(self.families[family(name)]))} on the shopping list" if family(name) in (self.families or {}) else ""))
                        why = "couldn't get to it"
                        if self.approach(ball, name, v, ships):
                            self.begin(name, ball)
                            end = ""
                            try:
                                why = self.cut_sides(ball, name)
                                self.halted()
                                self.x.call("stop")
                                self.around |= {o["type_name"] for o in self.x.piles(8000) if o.get("type_name")}
                                left, stop = self.collect(2400 if self.shade else 8000)      # stop: you took the controls, the hold is full...
                                if stop:
                                    raise Stop(left, good="hold full" in left)
                                self.hold()
                                end = why or "done"
                                if self.enough:           # less came aboard than it looked: cut on, and don't count what stayed behind again
                                    self.enough, self.wont = False, {str(o["ball_id"]) for o in self.x.piles(8000)}
                                    continue
                            except Heat as e:                 # the rock's shadow got too small: cool off and come back for the rest
                                end, turns = str(e), turns + 1
                                self.finish(end)
                                self.cover(rock)
                                if turns <= TURNS:
                                    continue
                                why = "too little shade left there"
                            except Stop as e:
                                end = str(e) or "you pressed Stop"
                                raise
                            finally:
                                self.finish(end or "error")
                    if why:
                        misses += 1
                        self.x.say(f"mining: gave up on {name}: {why}")
                    else:
                        self.rocks += 1; misses = self.dry_sites = 0
                    turns = 0
                    rock = self.sibling()
                    if rock and misses < 4:                   # the other pieces of the same asteroid come first
                        self.x.say(f"mining: on to the next piece, {rock['name']}")
                        continue
                    self.group = []
                    if not self.plan.get("more"):
                        raise Stop(f"{name}: {why}" if why else f"{name} is mined out", good=not why)
                    if misses >= 4:
                        raise Stop(f"{misses} rocks in a row didn't work out ({why})")
                    rock = {}
                except Heat as e:                         # before or between the cutting
                    turns += 1
                    self.travelled = True                 # wherever you started it: don't stay in this sun
                    if turns > TURNS:
                        return self.leave(str(e), rock), False
                    self.cover(rock)
                except Moved:                             # hid from an NPC: back to the same rock and what floats around it
                    self.takes.clear(); self.came = time.time()
                    if rock.get("ball") and not self.at(rock["ball"]):
                        left, stop = self.collect(8000)
                        if stop:
                            raise Stop(left, good="hold full" in left)
                    continue
        except Stop as e:
            return self.leave(str(e), rock), e.good

    def leave(self, why, rock=None):
        """Never end a job parked in the sun, unless you took over."""
        trouble = "attacking" in why or "locking" in why or "taking damage" in why or "another player" in why or ("hostile" in why or "nothing to hide behind" in why) and (self.travelled or self.cutting)
        if self.x.stopped() or "you took" in why or "take over" in why or "moved away" in why or not (self.travelled or trouble):
            return why
        if not trouble and (self.temp()[1] > self.hot or self.shade):
            try:
                self.cover(rock)
                return why
            except Stop as e:
                return f"{why}. {e}"
        if trouble:
            bad = self.x.flee()
            return why + (f". COULDN'T CAST OUT, take over: {bad}" if bad else ". Cast out of there")
        return why
