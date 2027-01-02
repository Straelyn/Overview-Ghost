"""Switch guns: take the mining lasers off and put another weapon on (or back again), with everything behind them: the Rack that
feeds them, the Handling Room's links, Fire Control, the ammo. All by the fitting view's own steps, one at a time.

How a battery hangs together: Rack -> Handling Room (one Rack each) -> up to two guns. A Fire Control Unit takes up to two rooms.
Guns stand on one Section, so that opposite faces really are opposite: the game doesn't say how Sections are rolled to each other."""
import math
import torchfit

# weapon: the Rack that feeds it, the ammo it is there for (best first), its room in the hold (m3, None: not known)
GUNS = {"Cutting Laser": ("M-Lens Rack", ("M-Lens",), 24.9), "Railgun": ("Slug Rack", ("Railgun Slug",), 8.0),
        "Stuttergun": ("Chemical Ammo Rack", ("Slug Round",), 78.5), "Crude Matter Extractor": ("C-Lens Rack", ("C-Lens 9001X", "C-Lens 60X"), None)}
LAYOUTS = {"same": "on one side", "updown": "top and bottom", "leftright": "left and right", "before": "where they were before"}
FACES = {"updown": ("up", "down"), "leftright": ("x+", "x-")}
AXIS = {"x+": (1, 0, 0), "x-": (-1, 0, 0), "up": (0, 1, 0), "down": (0, -1, 0), "y+": (0, 0, 1), "y-": (0, 0, -1)}
SIDE = {"up": "top", "down": "underside", "x+": "left side", "x-": "right side", "y+": "front", "y-": "back"}
GAPS = (6.0, 3.5)         # meters between guns; the second only when there is no room for the first
TILT = 12.0               # a spot that leans away from its side counts as this much farther
PER_ROOM = 2


class No(Exception):
    """Can't, and why."""


def s(n, word): return f"{n} {word}{'' if n == 1 else 's'}"


def key(m):
    p = m.get("placement") or {}
    return p.get("x"), p.get("y"), p.get("level"), p.get("facing")


def sec(m): return (m.get("placement") or {}).get("section_id")


def ports(row, way, kind): return [p for p in (row or {}).get("ports") or [] if p.get("direction") == way and str(p.get("kind")).startswith(kind)]


def linked(row, way, kind): return [x["module_id"] for p in ports(row, way, kind) for x in p.get("linked") or []]


def mirror(p, layout): return (p[0], -p[1], p[2]) if layout == "updown" else (-p[0], p[1], p[2])


def choose(spots, where, n, layout, old, home):
    """n of the free spots {key: turns} for a layout, or None. where(key) -> (place, way it points). old: the keys the old guns have
    here, in order. home: the side they are on."""
    at = {k: where(k) for k in spots}
    lean = lambda k: TILT * (1 - sum(a * b for a, b in zip(at[k][1], AXIS[k[3]])))
    faces = FACES.get(layout) or (home,)
    refs = [where(k)[0] for k in old]
    mid = [tuple(sum(r[i] for r in refs) / len(refs) for i in range(3))] if refs else [(0.0, 0.0, 0.0)]
    for gap in GAPS:
        got = []
        for i in range(n):
            face = faces[i % len(faces)]
            if len(faces) == 2 and i % 2:
                want = mirror(at[got[-1]][0], layout)          # right across from the one before
            else:
                mine = [where(k)[0] for k in old if k[3] == face]
                want = mine[i // len(faces)] if i // len(faces) < len(mine) else mid[0]
            ok = [k for k in spots if k[3] == face and all(math.dist(at[k][0], at[g][0]) >= gap for g in got if g[3] == face)]
            if not ok:
                break
            got.append(min(ok, key=lambda k: (math.dist(at[k][0], want) + lean(k), k)))
        else:
            return got
    return None


class Rearm:
    def __init__(self, call, sleep, say, stopped=lambda: False, before=None):
        self.call, self.sleep, self.say, self.stopped = call, sleep, say, stopped
        self.before = before if before is not None else {}      # {ship: {weapon: [placements]}}

    # ---------- reading ----------
    def ask(self, cmd, **a):
        for n in range(3):
            r = self.call(cmd, **a)
            if not r.get("code"):
                return r
            self.sleep(1)
        raise No(r.get("message") or r["code"])

    def mods(self): return {m["module_id"]: m for m in self.ask("list_modules").get("modules") or []}
    def hold(self): return [i for i in self.ask("list_cargo").get("items") or [] if i.get("item_id")]
    def links(self, source=0):
        return {m["module_id"]: m for m in self.ask("list_module_links", **({"source_id": source} if source else {})).get("modules") or []}

    def spots(self, item, section):
        out, off = {}, 0
        while True:
            r = self.ask("list_exterior_spots", item_id=item, section_id=section, offset=off)
            for x in r.get("spots") or []:
                out.setdefault((x["x"], x["y"], x["level"], x["facing"]), []).append(x["quarter_turns"])
            off += 60
            if not r.get("spots") or off >= (r.get("count") or 0):
                return out
            self.sleep(.05)

    def where(self, section, k):
        try:
            a = self.shape.anchor(section, k) if self.shape else None
        except (KeyError, ValueError):
            a = None
        return (tuple(a[0]), tuple(a[1])) if a else ((k[0] * 2.0, k[2] * 2.0, k[1] * 2.0), AXIS.get(k[3], (0, 0, 0)))

    def choices(self):
        """[{name, held, fitted}] of every weapon it knows that is aboard."""
        mods, hold = self.mods().values(), self.hold()
        out = [{"name": g, "held": int(sum(i.get("quantity") or 1 for i in hold if i["type_name"] == g)), "fitted": sum(m["type_name"] == g for m in mods)} for g in GUNS]
        return [c for c in out if c["held"] or c["fitted"]]

    # ---------- the plan ----------
    def plan(self, to, layout):
        """What would be done. Raises No with the reason when it can't. Changes nothing."""
        if to not in GUNS or layout not in LAYOUTS:
            raise No("pick a weapon and a layout")
        mods, hold, links = self.mods(), self.hold(), self.links()
        ship = self.ask("get_ship_state").get("ship_item_id")
        if any(m.get("active") for m in mods.values() if m["type_name"] in GUNS):
            raise No("your guns are still firing: Stop first")
        held = [i for i in hold if i["type_name"] == to]
        count = int(sum(i.get("quantity") or 1 for i in held))
        if not count:
            raise No(f"no {to} in your hold")
        kind = next((g for g in GUNS if g != to and any(m["type_name"] == g for m in mods.values())), None)
        old = [m for m in mods.values() if m["type_name"] == kind]
        ids, notes = {m["module_id"] for m in old}, []
        rooms = [i for i, m in mods.items() if m["type_name"] == "Handling Room"]
        fed = {r: linked(links.get(r), "output", "Turret") for r in rooms}
        shared = [r for r in rooms if set(fed[r]) & ids and set(fed[r]) - ids]
        use = [r for r in rooms if set(fed[r]) & ids and r not in shared] or [r for r in rooms if not fed[r]]
        if shared:
            notes.append(f"{s(len(shared), 'Handling Room')} also feeds something else and stays as it is")
        n = min(count, PER_ROOM * len(use) if use else max(2, len(old)))
        use = use[:math.ceil(n / PER_ROOM)] if use else []
        if n < count:
            notes.append(f"{count - n} more stay in the hold, a Handling Room takes {PER_ROOM}")
        # where
        cards = self.ask("list_sections").get("sections") or []
        try:
            self.shape = torchfit.Ship(cards, list(mods.values()))
        except ValueError:
            self.shape = None
        was = (self.before.get(str(ship)) or {}).get(to) or []
        if layout == "before":
            if not was:
                raise No(f"I don't know where your {to}s were: pick another layout")
            n = min(n, len(was)); picks = [(p["section_id"], (p["x"], p["y"], p["level"], p["facing"])) for p in was[:n]]
            if any(c not in {x["section_id"] for x in cards} for c, _ in picks):
                raise No("the Section they were on isn't on this ship any more: pick another layout")
        else:
            tally = lambda xs: sorted(set(xs), key=lambda x: (-xs.count(x), str(x)))
            order = tally([sec(m) for m in old if sec(m)]) + [c["section_id"] for c in sorted(cards, key=lambda c: not c.get("root"))]
            picks = None
            for home in dict.fromkeys(order):
                here = [m for m in old if sec(m) == home]
                side = (tally([key(m)[3] for m in here]) or ["up"])[0]
                free = self.spots(held[0]["item_id"], home)
                free.update({key(m): [0] for m in here if key(m) not in free})       # these come free
                got = choose(free, lambda k: self.where(home, k), n, layout, [key(m) for m in here], side)
                if got:
                    picks = [(home, k) for k in got]; break
            if not picks:
                raise No(f"no Section has room for {s(n, to)} {LAYOUTS[layout]}")
            if home not in [sec(m) for m in old] and old:
                notes.append("on another Section, there is no room where the old ones are")
        # what feeds them
        rack, ammo, _ = GUNS[to]
        need = [r for r in use if not any((mods.get(x) or {}).get("type_name") == rack for x in linked(links.get(r), "input", "Supply"))]
        room = sum(sum(p["max_links"] - p["used"] for p in ports(links.get(i), "output", "Supply")) for i, m in mods.items() if m["type_name"] == rack)
        spare = int(sum(i.get("quantity") or 1 for i in hold if i["type_name"] == rack))
        fit = len(need) > room and spare > 0
        if not use:
            notes.append("no free Handling Room: they get loaded by hand")
        elif len(need) > room and not spare:
            notes.append(f"no {rack} aboard: they get loaded by hand")
        got = next((i for a in ammo for i in hold if i["type_name"] == a), None)
        if not got and not any((mods.get(x) or {}).get("type_name") == rack for x in mods):
            notes.append(f"no {ammo[0]} in your hold: they start empty")
        name = {c["section_id"]: c.get("name") or "the Section" for c in cards}
        sides = [SIDE.get(k[3], k[3]) for _, k in picks]
        text = (f"{s(len(old), kind)} off, " if old else "") + f"{s(n, to)} on: " + ", ".join(f"{sides.count(x)} {x}" for x in dict.fromkeys(sides)) + f" of {name.get(picks[0][0])}"
        vol, mine = GUNS[kind][2] if kind else None, GUNS[to][2]
        if old and vol:
            boxes = [[c["container_id"], c.get("free") or 0] for c in self.ask("list_cargo").get("containers") or [] if not c.get("dedicated")]
            for b in boxes:                                   # the new guns leave room behind
                b[1] += min(n, sum(i.get("quantity") or 1 for i in held if i.get("container_id") == b[0])) * (mine or 0)
            if sum(int(b[1] // vol) for b in boxes) < len(old):
                notes.append(f"your hold looks too full for {s(len(old), kind)} ({vol:g} m³ each): make room first")
        if use and (not need or room or spare):
            text += f", fed by the {rack}" + (" from your hold" if fit else "") + f" through {s(len(use), 'Handling Room')}"
        return {"ship": ship, "to": to, "kind": kind, "layout": layout, "old": sorted(ids), "picks": picks, "rooms": use, "text": text, "notes": notes}

    # ---------- doing it ----------
    def off(self, mid):
        """Take a module off, into the hold. "" when it's there."""
        r = self.call("uninstall_module", module_id=mid)
        for _ in range(8 if not r.get("code") else 3):
            self.sleep(1.2)
            if mid not in self.mods():
                return ""
        return r.get("message") or "it is still fitted"

    def on(self, item, name, cmd, tries):
        """Fit one thing. Returns (its module id, "") or (None, why not)."""
        was, why = set(self.mods()), "the game didn't fit it"
        for a in tries:
            r = self.call(cmd, item_id=item, **a)
            for _ in range(3 if r.get("code") else 8):        # a late answer may still have fitted it
                self.sleep(1.2)
                new = [i for i, m in self.mods().items() if i not in was and m["type_name"] == name]
                if new:
                    return new[0], ""
            why = r.get("message") or why
            if not r.get("code"):
                break
        return None, why

    def gun(self, item, name, section, k):
        """Fit a gun at a spot, or the nearest free one on the same side (another gun's feet can differ). (module id, why not)"""
        free = self.spots(item, section)
        near = sorted((x for x in free if x[3] == k[3]), key=lambda x: math.dist(self.where(section, x)[0], self.where(section, k)[0]))[:3]
        if not near:
            return None, f"no free spot left on the {SIDE.get(k[3], k[3])}"
        why = ""
        for x in near:
            mid, why = self.on(item, name, "install_exterior_module", [dict(section_id=section, x=x[0], y=x[1], level=x[2], facing=x[3], quarter_turns=min(free[x]))])
            if mid:
                return mid, ""
        return None, why

    def power(self, mid, name):
        """Switch it on. "" or why not."""
        m = self.mods().get(mid) or {}
        if m.get("online"):
            return ""
        r = self.call("set_module_online", module_id=mid, online=True)
        if r.get("code") in (None, "no_switch", "carried"):
            return ""
        self.sleep(1)
        return "" if (self.mods().get(mid) or {}).get("online") else f"{name} won't come online: {r.get('message') or r['code']}"

    def link(self, a, b, drop=0):
        """Link a to b, in place of b's link to drop. "" or why not."""
        r = self.call("link_modules", source_id=a, target_id=b, **({"swap_off": drop} if drop else {}))
        if r.get("code") and r["code"] != "already_linked":
            return r.get("message") or r["code"]
        self.sleep(.5)
        return ""

    def fit_rack(self, rack, spent):
        """Fit a Rack from the hold, in place of a spent one when there's no room. (module id, why not)"""
        item = next((i["item_id"] for i in self.hold() if i["type_name"] == rack), None)
        if not item:
            return None, f"no {rack} aboard"
        def room():
            return [dict(section_id=x["section_id"], x=x["x"], y=x["y"], level=x.get("level") or 0, rotation=x.get("rotation") or 0, tip_x=x.get("tip_x") or 0, tip_y=x.get("tip_y") or 0)
                    for x in self.ask("list_fit_spots", item_id=item, tipped=True).get("spots") or []][:3]
        free = room()
        for mid in spent:
            if free:
                break
            self.call("unload_charge", module_id=mid); self.sleep(1)
            why = self.off(mid)
            if why:
                return None, f"no room for the {rack}, and the old one won't come out: {why}"
            free = room()
        if not free:
            return None, f"no room inside for the {rack}"
        return self.on(item, rack, "install_module", free)

    def feed(self, plan, guns):
        """Rack, rooms, guns and Fire Control: link what belongs together and switch it on. Returns what went wrong."""
        rack, bad, rooms = GUNS[plan["to"]][0], [], list(plan["rooms"])
        for r in list(rooms):
            mods, links = self.mods(), self.links()
            have = linked(links.get(r), "input", "Supply")
            good = [x for x in have if (mods.get(x) or {}).get("type_name") == rack]
            if not good:
                src = next((i for i, m in mods.items() if m["type_name"] == rack and any(p["used"] < p["max_links"] for p in ports(links.get(i), "output", "Supply"))), None)
                if not src:
                    spent = [x for x in have if set(linked(links.get(x), "output", "Supply")) <= set(rooms)]
                    src, why = self.fit_rack(rack, spent)
                    if not src:
                        bad.append(why)
                        for x in have:                       # a room with the wrong Rack would keep its guns empty
                            if x in self.mods(): self.call("unlink_modules", source_id=x, target_id=r)
                        continue
                    links = self.links(); have = linked(links.get(r), "input", "Supply")       # a fresh one links itself where it can
                if src not in have:
                    why = self.link(src, r, have[0] if have else 0)
                    if why:
                        bad.append(f"{rack} won't link to the Handling Room: {why}"); continue
                good = [src]
            for i, n in ((good[0], rack), (r, "Handling Room")):
                why = self.power(i, n)
                if why: bad.append(why)
        for g in guns:
            links = self.links()
            now = linked(links.get(g), "input", "Handling Room") + linked(links.get(g), "input", "Turret")
            if rooms and not set(now) & set(rooms):
                for x in now: self.call("unlink_modules", source_id=x, target_id=g)
                r = next((r for r in rooms if any(p["used"] < p["max_links"] for p in ports(links.get(r), "output", "Turret"))), None)
                why = self.link(r, g) if r else "both places in its Handling Room are taken"
                if why: bad.append(f"a {plan['to']} isn't linked: {why}")
            why = self.power(g, plan["to"])
            if why: bad.append(why)
        mods, links = self.mods(), self.links()
        units = [i for i, m in mods.items() if m["type_name"] == "Fire Control Unit"]
        for r in rooms:
            if linked(links.get(r), "input", "Fire Control"):
                continue
            for u in units:
                if (self.links(u).get(r) or {}).get("link_mode") == "free":
                    why = self.link(u, r)
                    if why: bad.append(f"Fire Control won't link: {why}")
                    break
        for t in [i for i, m in mods.items() if m["type_name"] == "Targeting Computer"]:
            row = self.links(t)
            if any((row.get(u) or {}).get("link_mode") == "linked" for u in units):
                continue
            u = next((u for u in units if (row.get(u) or {}).get("link_mode") == "free"), None)
            if u:
                why = self.link(t, u)
                if why: bad.append(f"the Targeting Computer won't link: {why}")
        return bad

    def run(self, plan, save=lambda: None, reload=lambda type_id: ""):
        """Do a plan. Returns what happened, in words."""
        mods = self.mods()
        now = sorted(i for i, m in mods.items() if m["type_name"] == plan["kind"])
        if self.ask("get_ship_state").get("ship_item_id") != plan["ship"] or now != plan["old"]:
            raise No("the ship or its guns changed since the plan was made: press again for a new one")
        old, to, kind = {i: mods[i] for i in plan["old"]}, plan["to"], plan["kind"]
        try:
            self.shape = torchfit.Ship(self.ask("list_sections").get("sections") or [])
        except ValueError:
            self.shape = None
        if old:
            self.before.setdefault(str(plan["ship"]), {})[kind] = [dict(m["placement"]) for m in old.values() if (m.get("placement") or {}).get("facing")]
            save()
        guns, n = [], len(plan["picks"])
        for k, (section, spot) in enumerate(plan["picks"]):
            if self.stopped():
                return f"stopped with {k} of {n} switched. Press again to finish"
            self.say(f"{to} {k + 1} of {n}")
            far = lambda i: math.dist(self.where(section, key(old[i]))[0], self.where(section, spot)[0]) if sec(old[i]) == section else 1e9
            line = sorted(old, key=far); gone = []
            for i in [i for i in line if far(i) < GAPS[1]] or line[:1]:      # what stands there, else the nearest: one off, one on
                why = self.off(i)
                if why:
                    return f"stopped with {k} of {n} switched, a {kind} won't come off: {why}"
                gone.append((i, old.pop(i)))
            item = next((i["item_id"] for i in self.hold() if i["type_name"] == to), None)
            mid, why = self.gun(item, to, section, spot) if item else (None, f"no {to} in the hold")
            if not mid:
                back = 0
                for i, m in gone:
                    p = m["placement"]; it = next((x["item_id"] for x in self.hold() if x["type_name"] == kind), None)
                    if it and p.get("facing"):
                        back += bool(self.on(it, kind, "install_exterior_module", [{q: p.get(q) or 0 for q in ("section_id", "x", "y", "level", "quarter_turns")} | {"facing": p["facing"]}])[0])
                return f"stopped with {k} of {n} switched: {why}" + (f", the {kind} is {'back where it was, check its links' if back == len(gone) else 'in your hold'}" if gone else "")
            guns.append(mid)
        for i in list(old):
            why = self.off(i)
            if why:
                return f"the {to}s are on, but a {kind} won't come off: {why}"
        self.say("linking Rack, Handling Room and Fire Control")
        bad = self.feed(plan, guns)
        hold = self.hold()
        ammo = next((i for a in GUNS[to][1] for i in hold if i["type_name"] == a), None)
        said = ""
        if ammo:
            self.say(f"loading {ammo['type_name']}")
            said = reload(ammo["type_id"]) or ""
        else:
            bad.append(f"no {GUNS[to][1][0]} in your hold")
        return f"{s(len(guns), to)} on" + (f" · {said}" if said else "") + (" · " + "; ".join(dict.fromkeys(bad)) if bad else "")
