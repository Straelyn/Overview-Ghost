"""Autopilot: flies your route gate by gate. For each jump it casts to just outside the stargate's hull and jumps.
From very far off a cast lands wide: then a second, short cast (or Leap) takes it in.
(The game's own autopilot warps between gates, and there is no warp any more.)
Where no stargates lead on, it casts from system to system (routes.py picks the way), once you have seen how many casts that takes.

It stops, and says why, when: you press Stop or take the controls, a gate asks something first (it never answers for you),
fuel or Torches would run low, a cast isn't safe, or there is no way on. Being shot doesn't stop it: the next cast is the way out.
"""
import math

JUMP_M = 2300              # the game jumps within 2,500 m
NEAR_M = 10000             # Cast to gate, which doesn't jump, is done this close: direct casts land 2 to 7 km out
CLOSE_M = 1500             # fly this close to be sure
LEAP_M = 5500              # Leap from farther than this: a heavy ship crawls at 45 m/s, but its shortest Leap covers 4 km
STOP_M = 1600              # where a Leap to the gate should end
CAST_M = 3e5               # and cast from farther than this
LAND_M = 2000              # land this far outside the gate's hull: close enough to jump at once
EXACT_M = 500              # only when the game quotes a landing this precise (up to about 1 billion km); else at the gate's own landing spot, 60 km out
CLEAR_M = 5000             # a cast right beside a big hull can fail and still burn the fuel
KEEP_FUEL = 0.15           # stop before a cast that leaves less than this in the tanks
SAFE = 0.9999              # cast only when the game quotes no chance of coming apart on the way (the user's rule)
CHARGE_S = 900             # the longest wait for Emitters and Capacitors
SPARE = 1.05               # two casts around a sun: the second is quoted from here, so plan a little over
LOADING_S = 10             # the far system usually needs about this long to load (the user, 2026-12-30)
LOADING_TRIES = 36         # so up to six minutes, as before
EXTRA_CASTS = 1            # a cast can land short of the system: this many more than you agreed to, then ask again
LESS = 0.93                # the game called a cast past the Torches' rating: try this much of it


class Stop(Exception):
    pass


def unit(v):
    n = math.hypot(*v) or 1.0
    return [c / n for c in v]


def view(r, here):
    """The route as the page shows it: {next: {id, name}, jumps, end}, or None without one."""
    rows = [{"id": x.get("solar_system_id"), "name": x.get("name") or str(x.get("solar_system_id"))} for x in r.get("route") or []
            if x.get("solar_system_id") and x.get("solar_system_id") != here]
    if rows:
        return {"next": rows[0], "jumps": len(rows), "end": rows[-1]["name"], "names": [x["name"] for x in rows]}
    ways = [w for w in r.get("waypoints") or [] if w.get("solar_system_id") != here]      # set, but no known gates lead there
    return {"next": None, "jumps": 0, "end": ways[-1].get("name") or "?", "names": [],
            "goal": {"id": ways[0]["solar_system_id"], "name": ways[0].get("name") or "?"}} if ways and ways[0].get("solar_system_id") else None


def way_clear(centre, radius, u):
    """Which way and how far to go so a cast along u starts well clear of the hull at centre (from the ship)."""
    k = sum(centre[i] * u[i] for i in range(3))
    away = unit([-c for c in centre])
    off = [centre[i] - u[i] * k for i in range(3)]
    if k <= 0:                                            # it is behind us
        return unit([away[i] + u[i] for i in range(3)]) if math.hypot(*[away[i] + u[i] for i in range(3)]) > .2 else away, 15000
    side = unit([-c for c in off]) if math.hypot(*off) > 100 else unit([u[1], -u[0], 0] if abs(u[2]) < .9 else [0, u[2], -u[1]])
    return unit([side[i] + .3 * away[i] for i in range(3)]), max(15000, (radius + 10000 - math.hypot(*off)) * 1.1)


def whole(q):
    """The game quotes no chance at all that this cast comes apart."""
    return q.get("arrival") is None or q["arrival"] >= SAFE and not (q.get("break_chance") or 0) > 1 - SAFE


def around(me, to, sun, turn=0.0):
    """A spot in open space to cast to first when the sun stands on the way: square to the line, no closer to the sun than
    either end, so it's no hotter there and both casts pass well clear. turn: radians round the line from the nearest such spot."""
    u = unit([to[i] - me[i] for i in range(3)])
    k = sum((sun[i] - me[i]) * u[i] for i in range(3))
    side = [me[i] + u[i] * k - sun[i] for i in range(3)]
    if math.hypot(*side) < 1000:                          # dead in the middle: any side will do
        side = [u[1], -u[0], 0] if abs(u[2]) < .9 else [0, u[2], -u[1]]
    n, r = unit(side), max(math.dist(me, sun), math.dist(to, sun))
    w = [u[1] * n[2] - u[2] * n[1], u[2] * n[0] - u[0] * n[2], u[0] * n[1] - u[1] * n[0]]
    return [sun[i] + (n[i] * math.cos(turn) + w[i] * math.sin(turn)) * r for i in range(3)]


def arounds(me, to, suns):
    """Every such spot worth trying in a system with one or more suns, none of them much nearer to any sun than both ends are."""
    line = unit([to[i] - me[i] for i in range(3)])
    def off(s):
        k = sum((s[i] - me[i]) * line[i] for i in range(3))
        return math.dist(s, [me[i] + line[i] * k for i in range(3)])
    for sun in sorted(suns, key=off):
        for deg in (0, 45, -45, 90, -90, 135, -135, 180):
            via = around(me, to, sun, math.radians(deg))
            if all(math.dist(via, s) >= .9 * min(math.dist(me, s), math.dist(to, s)) for s in suns):
                yield via


class Pilot:
    """x: what it needs from server.py: call, say, sleep, stopped, leap_point, cast, risks, hull."""
    def __init__(self, x, keep=KEEP_FUEL, risky=False, casts=0):
        self.x, self.keep, self.risky = x, keep, risky    # risky: you saw the chance of coming apart and cast anyway
        self.agreed, self.cast, self.jumped = casts, 0, 0  # casts between systems: how many you agreed to, how many made
        self.most = None                                  # light-years: the game refused a cast longer than this
        self.direct = True                                # land right beside far gates too, until one such cast misses

    def halted(self):
        if self.x.stopped():
            raise Stop("told to stop")

    def wait(self, s):
        self.x.sleep(s); self.halted()

    def ship(self):
        for _ in range(20):                               # nothing answers for a moment after a jump
            s = self.x.call("get_ship_state")
            if s.get("position") and s.get("solar_system_id"):
                return s
            self.wait(2)
        raise Stop("the game doesn't say where your ship is")

    def next(self, here):
        r = self.x.call("get_route")
        if r.get("code"):
            raise Stop("can't read your route: " + str(r.get("message") or r["code"]))
        return view(r, here)

    def site(self, name):
        """The cast target of the gate to that system. The game lists 60 targets at a time, nearest first, so a far gate can be on a later page."""
        skip = 0
        for _ in range(10):
            r = self.x.call("list_cast_targets", offset=skip) if skip else self.x.call("list_cast_targets")
            rows = r.get("targets") or []
            t = next((t for t in rows if t.get("name") in (name, f"Stargate ({name})") and t.get("kind") == "site"      # the game uses both names
                      and 60000000 <= int(t.get("target_id") or 0) < 70000000), None)
            skip += len(rows)
            if t or not rows or not r.get("truncated"):
                return t
        return None

    def gate(self, name):
        """The stargate here that leads to that system: (ball, cast target)."""
        for n in range(3):
            g = next((l for l in self.x.call("list_landmarks", kind="stargate").get("landmarks") or [] if f"({name})" in str(l.get("name"))), None)
            t = self.site(name)
            if g and (t or (g.get("distance") or 0) < CAST_M / 2):
                return str(g["ball_id"]), t and t["target_id"]
            self.wait(3)
        raise Stop(f"the gate to {name} is here, but the game doesn't offer a cast to it" if g else f"no stargate here leads to {name}")

    def where(self, ball):
        d = self.x.call("get_direction", ball_id=ball)
        if d.get("distance") is None:
            raise Stop("lost sight of the gate")
        return d

    def blocker(self, goal, u):
        """(what stops a cast along u, where it is): a hull right beside us, or a gate standing on the line."""
        h = self.x.hull()
        if h:
            b = self.x.call("get_direction", ball_id=str(h["ball_id"]))
            if b.get("distance") is not None and b["distance"] < CLEAR_M:
                return h, b
        for g in self.x.call("list_landmarks", kind="stargate").get("landmarks") or []:
            if str(g["ball_id"]) == goal or (g.get("distance") or 0) > CAST_M:
                continue
            b = self.x.call("get_direction", ball_id=str(g["ball_id"]))
            if b.get("distance") is None:
                continue
            cd = b.get("centre_distance") or b["distance"]
            k = cd * sum(b["direction"][i] * u[i] for i in range(3))
            if k > 0 and math.sqrt(max(0, cd * cd - k * k)) < cd - b["distance"] + 3000:
                return g, b
        return None, None

    def clear(self, goal, to=None):
        """Get clear of what we are parked at, or behind, before a cast to the gate goal (or to the point to)."""
        for _ in range(4):
            if to:
                here = self.ship()["position"]; d = {"direction": unit([to[i] - here[i] for i in range(3)])}
            else:
                d = self.where(goal)
            h, b = self.blocker(None if to else goal, d["direction"])
            if not h:
                return
            cd = b.get("centre_distance") or b["distance"]
            way, far = way_clear([c * cd for c in b["direction"]], cd - b["distance"], d["direction"])
            me = self.ship()["position"]
            self.x.say(f"autopilot: getting clear of {h.get('name') or h.get('type_name') or 'a hull'} first")
            self.x.leap_point([me[i] + way[i] * far for i in range(3)])
            self.halted(); self.wait(2)
        raise Stop("couldn't get clear of what's next to you: fly 5 km away from it, then start again")

    def quote(self, aim):
        a = {"target_id": aim["target"]} if "target" in aim else dict(zip("xyz", aim["pos"]), target_id=0, distance=math.dist(self.ship()["position"], aim["pos"]))
        return self.x.call("get_cast_quote", **a)

    def way_round(self, me, pos):
        """The spot to cast to first, clear of every sun, or None."""
        ok = [v for v in arounds(me, pos, self.x.suns()) if not self.x.unsafe(me, v) and not self.x.unsafe(v, pos)]
        return next((v for v in ok if not self.x.sunny(me, v) and not self.x.sunny(v, pos)), ok[0] if ok else None)      # well clear of every sun if there is such a way

    def round_cost(self, me, via, pos):
        """What both casts around the sun take together: {fuel, held, charge_s, short}. short: why there isn't enough, or "". The game only
        quotes from where the ship is, and by distance, so the second cast is quoted as a hop that long from here."""
        qs = []
        for d in (math.dist(me, via), math.dist(via, pos)):
            for n in range(3):
                q = self.x.call("get_cast_quote", target_id=0, distance=d, x=via[0], y=via[1], z=via[2])
                if not q.get("code"):
                    break
                if n < 2:
                    self.x.sleep(1)
            else:
                raise Stop(f"can't tell how much fuel the way around the sun takes: {q.get('message') or q['code']}")
            qs.append(q)
        fuel, held, floor = sum(q.get("fuel_kg") or 0 for q in qs), qs[0].get("fuel_held_kg"), 0
        if fuel and (held is None or self.keep):
            v = self.x.call("get_vitals")
            if v.get("fuel") is None:
                raise Stop("can't read how much fuel you have")
            held = v["fuel"] if held is None else min(held, v["fuel"])
            floor = self.keep * (v.get("fuel_capacity") or 0)
        short = "" if not fuel or fuel * SPARE + floor <= held else \
            f"not enough fuel to go around the sun: the two casts burn about {fuel:,.0f} kg and you have {held:,.0f} kg" + (f", and {self.keep:.0%} of the tank stays in reserve" if floor else "")
        return {"fuel": fuel if any(q.get("fuel_kg") is not None for q in qs) else None, "held": held, "short": short,
                "charge_s": sum(q["charge_s"] for q in qs) if all(q.get("charge_s") is not None for q in qs) else None}

    def detour(self, me, pos, no, name):
        """One extra cast that takes us round the sun, clear of every other one too. no: why the straight way isn't safe.
        Not begun without the fuel for both casts: the ship would be stuck at the halfway spot."""
        via = self.way_round(me, pos)
        if not via:
            raise Stop(no)
        short = self.round_cost(me, via, pos)["short"]
        if short:
            raise Stop(short)
        self.x.say(f"autopilot: the sun is in the way to {name}, going around it with an extra cast")
        self.clear(None, via)
        spot = {"name": "a spot beside the sun's line", "exact": True, "pos": via}
        self.ready(spot, name)
        why = self.x.cast(spot)
        self.halted()
        if why:
            raise Stop(f"the cast around the sun didn't work: {why}")
        self.wait(3)

    def ready(self, target, name, sun=False):
        """Wait for Emitters and Capacitors, and check that the cast is safe and leaves fuel."""
        t = 0
        while True:
            q = self.quote(target if isinstance(target, dict) else {"target": target})
            if q.get("code"):
                raise Stop(f"can't cast to the gate: {q.get('message') or q['code']}")
            fuel, v = q.get("fuel_kg") or 0, None
            settle, need, held = q.get("settle_left_s") or 0, q.get("charge_need") or 0, q.get("charge_held") or 0
            if q.get("fuel_short"):
                raise Stop(f"not enough fuel for the cast to {name} ({fuel:,.0f} kg)")
            if q.get("castable"):
                v = self.x.call("get_vitals")
                cap, now = v.get("fuel_capacity") or 0, v.get("fuel") or 0
                if cap and fuel and now - fuel < self.keep * cap:
                    raise Stop(f"fuel would drop under {self.keep:.0%}: refuel first (the cast burns {fuel:,.0f} of {now:,.0f} kg)")
                if not whole(q) and not sun and not self.risky:
                    raise Stop(f"the cast has a {1 - (q.get('arrival') or 0):.1%} chance of not arriving whole")
                return q
            if not settle and need <= held or t > CHARGE_S:
                raise Stop(f"can't cast to the gate: {q.get('why_not') or 'the game refuses'}")
            self.x.say(f"autopilot: Emitters settling, {settle:.0f} s left" if settle else f"autopilot: Capacitors filling, {held:,.0f} of {need:,.0f} MJ")
            self.wait(4); t += 4

    def approach(self, ball, target, name, near=JUMP_M):
        """To within near of the gate: jumping distance, unless asked otherwise."""
        casts, flown, turns = 0, 0, 0
        while True:
            self.halted()
            d = self.where(ball); far = d["distance"]
            if far <= near:
                return
            if far > CAST_M:
                if casts >= 3:
                    raise Stop(f"three casts didn't reach the gate, it's still {far / 1000:,.0f} km away")
                def line():
                    me, d = self.ship()["position"], self.where(ball)
                    return me, d, [me[i] + d["direction"][i] * (d.get("centre_distance") or d["distance"]) for i in range(3)]
                me, d, pos = line()
                no = self.x.unsafe(me, pos)
                if no:                                    # before moving off or waiting for anything
                    turns += 1
                    if turns > 2:
                        raise Stop(no)
                    self.detour(me, pos, no, name); continue
                sunny = self.x.sunny(me, pos)
                self.clear(ball); q = self.ready(target, name, sunny)
                me, d, pos = line()
                if not whole(q) and (sunny or not self.risky):      # past the sun: go around rather than risk it
                    turns += 1
                    no = f"the cast past the sun has a {1 - (q.get('arrival') or 0):.1%} chance of not arriving whole"
                    if turns > 2:
                        raise Stop(no)
                    self.detour(me, pos, no, name); continue
                casts += 1
                aim, sure = {"name": f"the gate to {name}", "ball": ball, "target": target, "pos": pos}, (q.get("landing_spread") if q.get("landing_spread") is not None else 1e18) <= EXACT_M
                if sure or self.direct:
                    spot = {"name": aim["name"], "ball": ball, "exact": True, "pos": [me[i] + d["direction"][i] * (d["distance"] - LAND_M) for i in range(3)]}
                    e = self.quote(spot)
                    if e.get("castable") and e.get("arrival") is not None and (whole(e) or self.risky and e["arrival"] >= (q.get("arrival") or 1)):
                        aim = spot
                why = self.x.cast(aim)
                self.halted()
                if not why:
                    off = self.where(ball)["distance"]
                    self.x.say(f"autopilot: landed {off / 1000:,.1f} km from the gate to {name}, cast from {far / 1e9:,.0f} million km ({'beside it' if aim.get('exact') else 'at its landing spot'}; quoted spread {(q.get('landing_spread') or 0) / 1000:,.0f} km)")
                    if aim.get("exact") and not sure and off > 60000:
                        self.direct = False
                if why and self.where(ball)["distance"] > CAST_M:
                    raise Stop(f"the cast to the gate didn't work: {why}")
            elif far > LEAP_M:
                if flown >= 8:
                    raise Stop("Leap doesn't get to the gate")
                flown += 1
                me = self.ship()["position"]
                self.x.say(f"autopilot: leaping to the gate to {name}, {far / 1000:,.0f} km")
                self.x.leap_point([me[i] + d["direction"][i] * (far - STOP_M) for i in range(3)])
            else:
                self.creep(ball, name)

    def creep(self, ball, name):
        r = self.x.call("fly_to", ball_id=ball, distance=CLOSE_M, go_around=True)
        if r.get("code"):
            raise Stop("can't fly to the gate: " + str(r.get("message") or r["code"]))
        best, idle = 1e18, 0
        while True:
            far = self.where(ball)["distance"]
            if far <= JUMP_M:
                return
            if idle == 5:                                 # the game drops an order given while a cast is still landing
                self.x.call("fly_to", ball_id=ball, distance=CLOSE_M, go_around=True)
            self.x.say(f"autopilot: flying to the gate to {name}, {far / 1000:,.1f} km to go")
            self.wait(2)
            g = self.x.call("get_flight_input").get("guided") or {}
            if not g.get("flight") and str(g.get("last_end") or "").startswith("pilot took"):
                raise Stop("you took the controls")
            idle = 0 if far < best - 20 else idle + 1
            best = min(best, far)
            if idle > 20:
                raise Stop("the ship isn't getting any closer to the gate")

    def jump(self, ball, name, here):
        self.x.call("stop")                               # don't drift into the gate while the far side loads
        for n in range(LOADING_TRIES):
            self.halted()
            self.x.say(f"autopilot: jumping to {name}")
            r = self.x.call("jump", ball_id=ball)
            text = str(r.get("message") or r.get("code") or "")
            if r.get("prompt_id") or r.get("pending") and r.get("question"):
                raise Stop(f"the gate asks first: \"{str(r.get('question') or 'see the game window')[:160]}\" Answer it in the game, then start again")
            if r.get("code") == "too_far":
                self.creep(ball, name); continue
            if r.get("code") == "system_loading" or "Loading" in text or "Traffic Control" in text:
                self.x.say(f"autopilot: {name} is still loading on the server, trying again in {LOADING_S} seconds")
                self.wait(LOADING_S); continue
            if r.get("code") and r["code"] not in ("timeout", "pipe_error"):
                raise Stop(f"the gate to {name} refused: {text}")
            for _ in range(45):
                self.wait(2)
                s = self.x.call("get_ship_state")
                if s.get("solar_system_id") and s["solar_system_id"] != here:
                    return s["solar_system_id"]
        raise Stop(f"the jump to {name} never went through")

    def land(self, ball, target, name):
        """Cast to one gate and stay there. Returns (what happened, True when it got there)."""
        try:
            if self.x.docked():
                raise Stop("you're docked: undock first")
            self.approach(ball, target, name, NEAR_M)
            self.x.call("stop")
            return f"{self.where(ball)['distance'] / 1000:,.1f} km from the gate to {name}", True
        except Stop as e:
            return str(e), False

    def far_cast(self, leg):
        """One cast toward the leg's system: into it when it's in range, else as far as the ship goes."""
        name = leg["name"]
        for _ in range(3):
            plan = self.x.toward(leg, self.most)
            self.halted()
            if not plan.get("sun"):
                break
            self.detour(self.ship()["position"], plan["aim"], plan["why"], name)
        if not plan["ok"]:
            raise Stop(f"can't cast to {name}: {plan['why']}")
        self.clear(None, plan["aim"])
        self.x.say(f"autopilot: casting {plan['ly']:,.1f} LY " + (f"into {name}" if plan["into"] else f"toward {name}"))
        here = self.ship()["solar_system_id"]
        why = self.x.far_ready(leg, plan)
        self.halted()
        if why:
            raise Stop(f"can't cast to {name}: {why}")
        if not whole(plan["q"]):
            raise Stop(f"the cast to {name} has a {1 - (plan['q'].get('arrival') or 0):.1%} chance of not arriving whole")
        why = self.x.far_fly(leg, plan)
        if why and plan.get("rating"):                    # nothing was spent: work the way out again with shorter casts
            self.most = plan["ly"] * LESS
            if self.most < 1:
                raise Stop(f"can't cast to {name}: {why}")
            return self.x.say(f"autopilot: {plan['ly']:,.1f} LY is past what the Torches carry, trying shorter casts")
        if why:
            self.halted()
            raise Stop(f"the cast to {name} didn't work: {why}")
        self.cast += 1
        self.x.changed()
        now = self.ship()["solar_system_id"]
        if now == here:
            raise Stop(f"the cast to {name} ended in the system it started from")
        self.x.say(f"autopilot: landed in {name}" if now == leg["id"] else f"autopilot: landed short of {name}" if plan["into"] else "autopilot: landed between the stars")
        self.wait(3)

    def made(self):
        return " and ".join(f"{n} {w}{'s' if n != 1 else ''}" for n, w in ((self.jumped, "jump"), (self.cast, "cast")) if n)

    def way(self, here, v):
        """The next leg where the game knows no gates all the way: {kind, id, name, ..}."""
        w = self.x.way(here, v["goal"], self.most)
        self.halted()
        if not w["ok"]:
            raise Stop(w["why"])
        if self.cast + w["casts"] > self.agreed + (EXTRA_CASTS if self.agreed else 0):
            raise Stop(f"no known stargates lead to {v['goal']['name']}: it takes {w['casts']} cast{'s' if w['casts'] != 1 else ''} from here. Press Autopilot again to go on")
        self.x.say(f"autopilot: {w['text']}")
        return w["legs"][0]

    def run(self):
        """Returns (what happened, True when it got there)."""
        try:
            if self.x.docked():
                raise Stop("you're docked: undock first")
            while True:
                self.halted()
                here = self.ship()["solar_system_id"]
                v = self.next(here)
                if not v:
                    return (f"arrived after {self.made()}", True) if self.made() else ("no route set: pick a destination on the star map first", False)
                leg = v["next"]
                if leg:
                    self.x.say(f"autopilot: next is {leg['name']}, {v['jumps']} jump{'s' if v['jumps'] != 1 else ''} to {v['end']}")
                else:
                    leg = self.way(here, v)
                    if leg["kind"] == "cast":
                        self.far_cast(leg); continue
                name = leg["name"]
                ball, target = self.gate(name)
                self.approach(ball, target, name)
                now = self.jump(ball, name, here); self.jumped += 1
                self.x.changed()
                if now != leg["id"]:
                    raise Stop(f"came out in another system than {name}")
                if v["jumps"] == 1:
                    return f"arrived in {name} after {self.made()}", True
                self.wait(5)                              # let the grid and the route catch up
        except Stop as e:
            return f"{e}" + (f" ({self.made()} made)" if self.made() else ""), False
