"""Switch guns: take the mining lasers off and put another weapon on (or back again), with everything behind them: the Rack that
feeds them, the Handling Room's links, Fire Control, the ammo. All by the fitting view's own steps, one at a time.

How a battery hangs together: Rack -> Handling Room (one Rack each) -> up to two guns. A Fire Control Unit takes up to two rooms.
Guns stand on one Section, so that opposite faces really are opposite: the game doesn't say how Sections are rolled to each other."""
import math
import torchfit

# weapon: the Rack that feeds it, the ammo it is there for (best first), its room in the hold (m3, None: not known)
GUNS = {"Cutting Laser": ("M-Lens Rack", ("M-Lens",), 24.9), "Railgun": ("Slug Rack", ("Railgun Slug",), 8.0),
        "Stuttergun": ("Chemical Ammo Rack", ("Slug Round",), 78.5), "Crude Matter Extractor": ("C-Lens Rack", ("C-Lens 9001X", "C-Lens 60X"), None),
        "Needle": ("M-Lens Rack", ("Needle Lens",), 8.0)}      # its Rack is a guess, never seen fitted in Cycle 8
SHORT = {"Cutting Laser": "Lasers", "Railgun": "Railguns", "Stuttergun": "Stutterguns", "Crude Matter Extractor": "Extractors", "Needle": "Needles"}
LAYOUTS = {"keep": "right where the old ones are", "same": "on one side", "updown": "top and bottom", "leftright": "left and right", "before": "where they were before"}
FACES = {"updown": ("up", "down"), "leftright": ("x+", "x-")}
AXIS = {"x+": (1, 0, 0), "x-": (-1, 0, 0), "up": (0, 1, 0), "down": (0, -1, 0), "y+": (0, 0, 1), "y-": (0, 0, -1)}
SIDE = {"up": "top", "down": "bottom", "x+": "left side", "x-": "right side", "y+": "front", "y-": "back"}
GAPS = (6.0, 3.5)         # meters between guns; the second only when there is no room for the first
TILT = 12.0               # a spot that leans away from its side counts as this much farther
PER_ROOM = 2


class No(Exception):
    """Can't, and why."""


def s(n, word): return f"{n} {word}{'' if n == 1 else 'es' if word.endswith(('ch', 'sh', 'x')) else 's'}"


def key(m):
    p = m.get("placement") or {}
    return p.get("x"), p.get("y"), p.get("level"), p.get("facing")


def sec(m): return (m.get("placement") or {}).get("section_id")


def spot_of(p): return p.get("section_id"), p.get("x"), p.get("y"), p.get("level"), p.get("facing")


def ports(row, way, kind): return [p for p in (row or {}).get("ports") or [] if p.get("direction") == way and str(p.get("kind")).startswith(kind)]


def linked(row, way, kind): return [x["module_id"] for p in ports(row, way, kind) for x in p.get("linked") or []]


def mirror(p, layout): return (p[0], -p[1], p[2]) if layout == "updown" else (-p[0], p[1], p[2])


def choose(spots, where, n, layout, old, home, stay=()):
    """n of the free spots {key: turns} for a layout, or None. where(key) -> (place, way it points). old: the keys the old guns have
    here, in order. home: the side to use for one side. stay: the keys of guns that stay, to keep clear of."""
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
            ok = [k for k in spots if k[3] == face and all(math.dist(at[k][0], at[g][0]) >= gap for g in got if g[3] == face) and all(math.dist(at[k][0], where(g)[0]) >= gap for g in stay if g[3] == face)]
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

    def mods(self):
        r = self.ask("list_modules")
        self.top = r.get("exterior_ceiling") or 0                                # the most outside modules a ship carries, a Docking Clamp included
        self.left = self.top - (r.get("exterior_count") or 0) if self.top else 99      # how many more fit
        return {m["module_id"]: m for m in r.get("modules") or []}

    def outside(self, mods):
        """What takes the outside places, in words: most of a kind first."""
        names = [m["type_name"] for m in mods.values() if key(m)[3]]
        return ", ".join(s(names.count(x), x) for x in sorted(set(names), key=lambda x: (-names.count(x), x)))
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

    def groups(self, to, mods, links):
        """(the weapon that makes way for this one unless you pick, or None, [[module ids] that go together]): a Handling Room's guns
        are one group whatever they are, since a room takes one Rack; guns without a room go in twos, side by side."""
        kind = next((g for g in GUNS if g != to and any(m["type_name"] == g for m in mods.values())), None)
        rank = list(GUNS)
        left = sorted((i for i, m in mods.items() if m["type_name"] in GUNS and m["type_name"] != to), key=lambda i: (rank.index(mods[i]["type_name"]), str(sec(mods[i])), str(key(mods[i])[3]), i))
        out = []
        for r in sorted(i for i, m in mods.items() if m["type_name"] == "Handling Room"):
            g = [i for i in left if i in linked(links.get(r), "output", "Turret")]
            if g:
                out.append(g); left = [i for i in left if i not in g]
        for g in rank:
            one = [i for i in left if mods[i]["type_name"] == g]
            out += [one[i:i + PER_ROOM] for i in range(0, len(one), PER_ROOM)]
        return kind, sorted(out, key=lambda g: rank.index(mods[g[0]]["type_name"]))

    def options(self, to, held, mods, links, was=()):
        """What can come off for this weapon: ([{ids, label}], the ids to start with). was: where this weapon stood before: what
        stands there now is the first to go."""
        kind, groups = self.groups(to, mods, links)
        types = lambda ids: list(dict.fromkeys(mods[i]["type_name"] for i in ids))
        kinds = types([i for g in groups for i in g]); rows, alls = [], []

        def label(ids):
            out = []
            for t in types(ids):
                side = [SIDE.get(key(mods[i])[3], "?").replace(" side", "") for i in ids if mods[i]["type_name"] == t]
                out.append(SHORT[t] + ": " + " ".join(f"{side.count(x)} {x}" for x in dict.fromkeys(side)))
            return ", ".join(out)
        for k in kinds:
            mine = [g for g in groups if types(g) == [k]]; ids = [i for g in mine for i in g]
            if len(mine) > 1:
                alls.append(ids); rows.append({"ids": ids, "label": f"All {len(ids)} {SHORT[k]}"})
            pairs = [{"ids": g, "label": label(g)} for g in groups if types(g)[0] == k]
            for name in {p["label"] for p in pairs}:
                same = [p for p in pairs if p["label"] == name]
                if len(same) > 1:
                    for n, p in enumerate(same): p["label"] += f" ({n + 1})"
            rows += pairs
        if len(kinds) > 1:
            rows.append({"ids": [i for g in groups for i in g], "label": f"All {sum(map(len, groups))} guns"})
        spots = {(p["section_id"], p["x"], p["y"], p["level"], p["facing"]) for p in was}
        there = next((g for g in groups if any((sec(mods[i]), *key(mods[i])) in spots for i in g)), None)
        first = there or next((a for a in alls if mods[a[0]]["type_name"] == kind and len(a) <= held), groups[0] if groups else [])
        return rows, first

    def choices(self):
        """[{name, held, fitted, options, start, before}] of every weapon it knows that is aboard. options, start: what can come off for it.
        before: Switch guns took some off this ship, and knows where they were."""
        mem = self.before.get(str(self.ask("get_ship_state").get("ship_item_id"))) or {}
        mods, hold, links, out = self.mods(), self.hold(), self.links(), []
        for g in GUNS:
            held = int(sum(i.get("quantity") or 1 for i in hold if i["type_name"] == g)); rows, start = self.options(g, held, mods, links, mem.get(g) or ())
            out.append({"name": g, "held": held, "fitted": sum(m["type_name"] == g for m in mods.values()), "options": rows, "start": start, "before": bool(mem.get(g))})
        return [c for c in out if c["held"] or c["fitted"]]

    # ---------- the plan ----------
    def plan(self, to, layout, side=None, only=None):
        """What would be done. side: for one side, which (up, down, x+, x-), None: where the old ones are. only: the ids of the
        guns that come off (one of options), None: all of the kind that makes way first. Raises No with the reason when it can't. Changes nothing."""
        if to not in GUNS or layout not in LAYOUTS or side not in (None, "up", "down", "x+", "x-"):
            raise No("pick a weapon and a layout")
        mods, hold, links = self.mods(), self.hold(), self.links()
        ship = self.ask("get_ship_state").get("ship_item_id")
        if any(m.get("active") for m in mods.values() if m["type_name"] in GUNS):
            raise No("your guns are still firing: Stop first")
        held = [i for i in hold if i["type_name"] == to]
        count = int(sum(i.get("quantity") or 1 for i in held))
        if not count:
            raise No(f"no {to} in your hold")
        kind, groups = self.groups(to, mods, links)
        if only is not None and sorted(only) not in [sorted(x["ids"]) for x in self.options(to, count, mods, links)[0]]:
            raise No("your guns changed: pick what comes off again")
        old = [m for m in mods.values() if (m["type_name"] == kind if only is None else m["module_id"] in only)]
        kinds = [g for g in GUNS if any(m["type_name"] == g for m in old)]
        what = " and ".join(s(sum(m["type_name"] == g for m in old), g) for g in kinds)
        stay = [m for m in mods.values() if m["type_name"] in GUNS and m not in old]
        ids, notes = {m["module_id"] for m in old}, []
        rooms = [i for i, m in mods.items() if m["type_name"] == "Handling Room"]
        fed = {r: linked(links.get(r), "output", "Turret") for r in rooms}
        others = {r: [x for x in fed[r] if x not in ids] for r in rooms}
        shared = [r for r in rooms if set(fed[r]) & ids and any((mods.get(x) or {}).get("type_name") != to for x in others[r])]
        use = [r for r in rooms if set(fed[r]) & ids and r not in shared] or [r for r in rooms if not fed[r]]
        if count < len(old) and len(groups) > 1 and only is None:
            notes.append(f"only {s(count, to)} for {what}: pick one pair to keep the rest")
        fc = {x for r in use for x in linked(links.get(r), "input", "Fire Control")}
        if any(fc & set(linked(links.get(r), "input", "Fire Control")) and set(fed[r]) - ids for r in rooms if r not in use):
            notes.append("both Handling Rooms hang on one Fire Control Unit, so in game the new guns and the ones that stay fire together")
        if shared:
            notes.append(f"{s(len(shared), 'Handling Room')} also feeds something else and stays as it is")
        places = {r: PER_ROOM - len(others[r]) for r in use}      # one may hold a new gun already, from a switch that was stopped
        n = min(count, sum(places.values()) if use else max(2, len(old)))
        def trim(n):
            out = []
            for r in use:
                if sum(places[x] for x in out) < n: out.append(r)
            return out
        use = trim(n)
        room = self.left + len(old)
        if room <= 0:
            raise No(f"your ship carries {self.top} modules outside, the most it can, and no other gun is on it to make way. Take {'one' if n == 1 else n} off in the fitting view first. Outside now: {self.outside(mods)}")
        if n > room:
            notes.append(f"only {room} of {s(n, to)}: your ship carries {self.top - self.left} modules outside and {self.top} is the most"); n = count = room; use = trim(n)
        if n < count:
            notes.append(f"{count - n} more stay in the hold, a Handling Room takes {PER_ROOM}")
        # where
        cards = self.ask("list_sections").get("sections") or []
        try:
            self.shape = torchfit.Ship(cards, list(mods.values()))
        except ValueError:
            self.shape = None
        was = (self.before.get(str(ship)) or {}).get(to) or []
        if layout == "keep":
            put = [m for m in old if key(m)[3]]
            if not put:
                raise No("there are no guns to take the place of: pick another layout")
            if n > len(put):
                notes.append(f"{n - len(put)} more stay in the hold, there are only {s(len(put), 'old spot')}")
            n = min(n, len(put)); picks = [(sec(m), key(m)) for m in put[:n]]; use = trim(n)
            notes.append("same spots: if the game won't take one there, it goes on the nearest free spot on that side")
        elif layout == "before":
            if not was:
                raise No(f"Switch guns hasn't taken {to}s off this ship yet, so there are no old spots to go back to: pick another layout")
            full = {(sec(m), *key(m)) for m in stay}
            was = [p for p in was if (p["section_id"], p["x"], p["y"], p["level"], p["facing"]) not in full]
            if not was:
                raise No(f"other guns stand where your {to}s were: pick another layout")
            n = min(n, len(was)); picks = [(p["section_id"], (p["x"], p["y"], p["level"], p["facing"])) for p in was[:n]]
            if any(c not in {x["section_id"] for x in cards} for c, _ in picks):
                raise No("the Section they were on isn't on this ship any more: pick another layout")
        else:
            tally = lambda xs: sorted(set(xs), key=lambda x: (-xs.count(x), str(x)))
            order = tally([sec(m) for m in old if sec(m)]) + [c["section_id"] for c in sorted(cards, key=lambda c: not c.get("root"))]
            picks = None
            for home in dict.fromkeys(order):
                here = [m for m in old if sec(m) == home]
                face = side or (tally([key(m)[3] for m in here]) or ["up"])[0]
                free = self.spots(held[0]["item_id"], home) if self.left > 0 else {}      # a full ship: the game lists no spots until a gun is off
                free.update({key(m): [0] for m in here if key(m) not in free})       # these come free
                got = choose(free, lambda k: self.where(home, k), n, layout, [key(m) for m in here], face, [key(m) for m in stay if sec(m) == home])
                if got:
                    picks = [(home, k) for k in got]; break
            if not picks and self.left <= 0:
                raise No(f"your ship carries {self.top} modules outside, the most it can, so the game won't show other free spots while your old guns are on: pick Same spots")
            if not picks:
                raise No(f"no Section has room for {s(n, to)} {'on the ' + SIDE[side] if side and layout == 'same' else LAYOUTS[layout]}")
            if layout != "keep" and cards and not next((c.get("root") for c in cards if c["section_id"] == home), True):
                notes.append("sides are that Section's own: if it is joined on turned, they are turned with it")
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
        gone = [SIDE.get(key(m)[3], "?") for m in old]
        text = (f"{what} off ({', '.join(f'{gone.count(x)} {x}' for x in dict.fromkeys(gone))}), " if old else "") + f"{s(n, to)} on: " + ", ".join(f"{sides.count(x)} {x}" for x in dict.fromkeys(sides)) + f" of {name.get(picks[0][0])}"
        size = [GUNS[m["type_name"]][2] for m in old]
        if old and all(size):
            boxes = [[c["container_id"], c.get("free") or 0] for c in self.ask("list_cargo").get("containers") or [] if not c.get("dedicated")]
            for b in boxes:                                   # the new guns leave room behind
                b[1] += min(n, sum(i.get("quantity") or 1 for i in held if i.get("container_id") == b[0])) * (GUNS[to][2] or 0)
            for v in sorted(size, reverse=True):
                b = max(boxes, key=lambda b: b[1], default=[0, 0]); b[1] -= v
                if b[1] < 0:
                    notes.append(f"your hold looks too full for {what} (about {sum(size):.0f} m³): make room first"); break
        if use and (not need or room or spare):
            text += f", fed by the {rack}" + (" from your hold" if fit else "") + f" through {s(len(use), 'Handling Room')}"
        return {"ship": ship, "to": to, "layout": layout, "old": sorted(ids), "fitted": sorted(i for i, m in mods.items() if m["type_name"] in GUNS), "picks": picks, "rooms": use, "text": text, "notes": notes}

    # ---------- doing it ----------
    def off(self, mid):
        """Take a module off, into the hold. "" when it's there. One that stays on gets its lens or ammo taken out first (a pilot's
        second extractor kept its lens and stayed fitted, 2027-01-01)."""
        why = lens = ""
        for n in range(3):
            r = self.call("uninstall_module", module_id=mid)
            for _ in range(8 if not r.get("code") else 3):
                self.sleep(1.2)
                if mid not in self.mods():
                    return ""
            why = r.get("message") or "it is still fitted"
            if n < 2:
                lens = self.unload(mid)
        return why + (f" (its lens or ammo won't unload: {lens})" if lens else "")

    def unload(self, mid):
        """Lens or ammo out of a gun, into the hold. "" when it's empty, else why not."""
        r = self.call("unload_charge", module_id=mid)
        if r.get("code") in ("empty", "no_charges"):
            return ""
        for _ in range(3 if r.get("code") else 8):            # it takes a moment to leave the gun
            self.sleep(1)
            c = self.call("list_charges", module_id=mid)
            if not c.get("code") and not (c.get("loaded") or {}).get("type_id"):
                return ""
        return r.get("message") or r.get("code") or "it is still loaded"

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
        rack, bad, rooms = plan.get("rack") or GUNS[plan["to"]][0], [], list(plan["rooms"])
        for r in list(rooms):
            mods, links = self.mods(), self.links()
            have = linked(links.get(r), "input", "Supply")
            good = [x for x in have if (mods.get(x) or {}).get("type_name") == rack]
            if not good:
                src = next((i for i, m in mods.items() if m["type_name"] == rack and any(p["used"] < p["max_links"] for p in ports(links.get(i), "output", "Supply"))), None)
                if not src:
                    spent = [x for x in have if set(linked(links.get(x), "output", "Supply")) <= set(rooms)] + list(plan.get("spent") or [])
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

    # ---------- loadouts: every gun on the ship, its spot, its Handling Room, Rack and ammo ----------
    def snapshot(self, name):
        """What is on now, as a loadout."""
        mods, links, guns, rooms = self.mods(), self.links(), [], []
        for r in sorted(i for i, m in mods.items() if m["type_name"] == "Handling Room"):
            rack = next((mods[x]["type_name"] for x in linked(links.get(r), "input", "Supply") if x in mods), None)
            a = (self.call("get_room_ammo", module_id=r).get("current") or {}) if rack else {}
            rooms.append({"id": r, "rack": rack, "ammo": a.get("type_id"), "ammo_name": a.get("type_name")})
        home = {g: r["id"] for r in rooms for g in linked(links.get(r["id"]), "output", "Turret")}
        fed = {r["id"] for r in rooms if r["rack"]}
        for i, m in sorted(mods.items()):
            if m["type_name"] in GUNS and key(m)[3]:
                c = {} if home.get(i) in fed else m.get("charge") or {}
                guns.append({"type": m["type_name"], "placement": {q: m["placement"].get(q) or 0 for q in ("section_id", "x", "y", "level", "quarter_turns")} | {"facing": m["placement"]["facing"]},
                             "room": home.get(i), "ammo": c.get("type_id"), "ammo_name": c.get("type_name")})
        if not guns:
            raise No("no guns on your ship to save")
        return {"name": name, "guns": guns, "rooms": [r for r in rooms if r["id"] in home.values()]}

    @staticmethod
    def spots_of(lo): return sorted((g["type"], *spot_of(g["placement"])) for g in lo["guns"])

    def worn(self, los, mods=None):
        """The name of the loadout the ship has on now, or None."""
        now = sorted((m["type_name"], *spot_of(m["placement"])) for m in (mods or self.mods()).values() if m["type_name"] in GUNS and key(m)[3])
        return next((x["name"] for x in los if self.spots_of(x) == now), None)

    def equip(self, lo, reload=lambda type_id, only: ""):
        """Put a loadout on: only what differs moves, one gun at a time. Returns (done, what happened, in words)."""
        mods = self.mods(); name = lo["name"]
        if any(m.get("active") for m in mods.values() if m["type_name"] in GUNS):
            raise No("your guns are still firing: Stop first")
        cards = self.ask("list_sections").get("sections") or []
        if any(g["placement"]["section_id"] not in {c["section_id"] for c in cards} for g in lo["guns"]):
            raise No(f"{name}: a Section its guns go on isn't on this ship any more. Save it again")
        try:
            self.shape = torchfit.Ship(cards)
        except ValueError:
            self.shape = None
        have = {spot_of(m["placement"]): i for i, m in mods.items() if m["type_name"] in GUNS and key(m)[3]}
        ids, todo = {}, []                                    # which module is which of the loadout's guns
        for n, g in enumerate(lo["guns"]):
            i = have.get(spot_of(g["placement"]))
            if i and mods[i]["type_name"] == g["type"]: ids[n] = i
            else: todo.append(n)
        old, hold = {i: mods[i] for i in have.values() if i not in ids.values()}, self.hold()
        for t in dict.fromkeys(lo["guns"][n]["type"] for n in todo):
            lack = sum(lo["guns"][n]["type"] == t for n in todo) - sum(m["type_name"] == t for m in old.values()) - int(sum(i.get("quantity") or 1 for i in hold if i["type_name"] == t))
            if lack > 0:
                raise No(f"{name} needs {s(lack, t)} more in your hold")
        if len(todo) > self.left + len(old):
            raise No(f"{name} needs {s(len(todo) - self.left - len(old), 'outside module')} taken off first: your ship carries {self.top - self.left} and {self.top} is the most")
        size = [GUNS[m["type_name"]][2] for m in old.values()]
        new = [GUNS[lo["guns"][n]["type"]][2] for n in todo]
        if old and all(size) and all(new):
            free = sum(c.get("free") or 0 for c in self.ask("list_cargo").get("containers") or [] if not c.get("dedicated"))
            if sum(size) > free + sum(new):
                raise No(f"no room in your hold for the guns that come off: about {sum(size) - sum(new) - free:.0f} m³ short")
        k = 0
        for n in todo:
            g, spot = lo["guns"][n], spot_of(lo["guns"][n]["placement"]); section, at = spot[0], spot[1:]
            if self.stopped():
                return False, f"{name}: stopped with {k} of {len(todo)} guns switched. Press again to finish"
            self.say(f"{name}: {g['type']} {k + 1} of {len(todo)}")
            far = lambda i: math.dist(self.where(section, key(old[i]))[0], self.where(section, at)[0]) if sec(old[i]) == section else 1e9
            line = sorted(old, key=far); off = [i for i in line if far(i) < GAPS[1]] or line[:1]
            find = lambda: next((i["item_id"] for i in self.hold() if i["type_name"] == g["type"]), None)
            if not find() and not any(old[i]["type_name"] == g["type"] for i in off):
                off += [i for i in line if old[i]["type_name"] == g["type"]][:1]          # it is still on, somewhere else
            for i in off:
                why = self.off(i)
                if why:
                    return False, f"{name}: stopped with {k} of {len(todo)} guns switched, a {old[i]['type_name']} won't come off: {why}"
                old.pop(i)
            item = find()
            mid, why = self.gun(item, g["type"], section, at) if item else (None, f"no {g['type']} in the hold")
            if not mid:
                return False, f"{name}: stopped with {k} of {len(todo)} guns switched: {why}. What came off is in your hold"
            ids[n] = mid; k += 1
            p = (self.mods().get(mid) or {}).get("placement") or {}
            if p.get("facing"):                               # right beside it, if the game wouldn't take the exact spot
                g["placement"] = {q: p.get(q) or 0 for q in ("section_id", "x", "y", "level", "quarter_turns")} | {"facing": p["facing"]}
        for i in list(old):
            why = self.off(i)
            if why:
                return False, f"{name}: a {old[i]['type_name']} won't come off: {why}"
        self.say(f"{name}: linking Racks, Handling Rooms and Fire Control")
        bad, mods, links = [], self.mods(), self.links()
        rooms = [r for r in lo["rooms"] if r["id"] in mods]
        if len(rooms) < len(lo["rooms"]):
            bad.append("a Handling Room it used is gone, its guns are on but not linked")
        team = {r["id"]: [ids[n] for n, g in enumerate(lo["guns"]) if g["room"] == r["id"]] for r in rooms}
        for r in rooms:                                       # first let go of whatever belongs elsewhere, so there is room for the rest
            for x in linked(links.get(r["id"]), "output", "Turret"):
                if x not in team[r["id"]]: self.call("unlink_modules", source_id=r["id"], target_id=x)
            for x in linked(links.get(r["id"]), "input", "Supply"):
                if (mods.get(x) or {}).get("type_name") != r["rack"]: self.call("unlink_modules", source_id=x, target_id=r["id"])
        done = set()
        for r in rooms:
            if not team[r["id"]]:
                continue
            done |= set(team[r["id"]]); first = mods[team[r["id"]][0]]["type_name"]
            if r["rack"]:
                links = self.links(); spent = [i for i, m in mods.items() if "Rack" in m["type_name"] and m["type_name"] not in {x["rack"] for x in rooms} and not linked(links.get(i), "output", "Supply")]
                bad += self.feed({"to": first, "rooms": [r["id"]], "rack": r["rack"], "spent": spent}, team[r["id"]])
            else:
                links = self.links()
                for g in team[r["id"]]:
                    if g not in linked(links.get(r["id"]), "output", "Turret"):
                        for x in linked(links.get(g), "input", "Handling Room"): self.call("unlink_modules", source_id=x, target_id=g)
                        why = self.link(r["id"], g)
                        if why: bad.append(f"a {mods[g]['type_name']} isn't linked: {why}")
                for i in [r["id"], *team[r["id"]]]:
                    why = self.power(i, mods[i]["type_name"])
                    if why: bad.append(why)
        for i in set(ids.values()) - done:
            why = self.power(i, (mods.get(i) or {}).get("type_name") or "a gun")
            if why: bad.append(why)
        said, links, load = [], self.links(), {}              # each gun and Rack gets what it had, so two lasers can hold two lenses
        for r in rooms:
            if r["ammo"] and team[r["id"]]:
                load.setdefault(r["ammo"], (r["ammo_name"], []))[1].extend(linked(links.get(r["id"]), "input", "Supply"))
        for n, g in enumerate(lo["guns"]):
            if g["ammo"]:
                load.setdefault(g["ammo"], (g["ammo_name"], []))[1].append(ids[n])
        for t, (what, where) in load.items():
            self.say(f"{name}: loading {what}")
            said.append(reload(t, where) or "")
        return True, f"{name} is on" + "".join(f" · {x}" for x in dict.fromkeys(said) if x) + (" · " + "; ".join(dict.fromkeys(bad)) if bad else "")

    def run(self, plan, save=lambda: None, reload=lambda type_id: ""):
        """Do a plan. Returns what happened, in words."""
        mods = self.mods()
        now = sorted(i for i, m in mods.items() if m["type_name"] in GUNS)
        if self.ask("get_ship_state").get("ship_item_id") != plan["ship"] or now != plan["fitted"]:
            raise No("the ship or its guns changed since the plan was made: press again for a new one")
        old, to = {i: mods[i] for i in plan["old"]}, plan["to"]
        try:
            self.shape = torchfit.Ship(self.ask("list_sections").get("sections") or [])
        except ValueError:
            self.shape = None
        if old:
            mem = self.before.setdefault(str(plan["ship"]), {})
            for g in {m["type_name"] for m in old.values()}:
                new = [dict(m["placement"]) for m in old.values() if m["type_name"] == g and key(m)[3]]
                mem[g] = (new + [p for p in mem.get(g) or [] if p not in new])[:8]      # one pair now, the other later: both are kept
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
                    return f"stopped with {k} of {n} switched, a {old[i]['type_name']} won't come off: {why}"
                gone.append((i, old.pop(i)))
            item = next((i["item_id"] for i in self.hold() if i["type_name"] == to), None)
            mid, why = self.gun(item, to, section, spot) if item else (None, f"no {to} in the hold")
            if not mid:
                back = 0
                for i, m in gone:
                    p, g = m["placement"], m["type_name"]; it = next((x["item_id"] for x in self.hold() if x["type_name"] == g), None)
                    if it and p.get("facing"):
                        back += bool(self.on(it, g, "install_exterior_module", [{q: p.get(q) or 0 for q in ("section_id", "x", "y", "level", "quarter_turns")} | {"facing": p["facing"]}])[0])
                return f"stopped with {k} of {n} switched: {why}" + (f", the {gone[0][1]['type_name']} is {'back where it was, check its links' if back == len(gone) else 'in your hold'}" if gone else "")
            guns.append(mid)
        for i in list(old):
            why = self.off(i)
            if why:
                return f"the {to}s are on, but a {old[i]['type_name']} won't come off: {why}"
        mem = self.before.setdefault(str(plan["ship"]), {})
        used = {(x, *k) for x, k in plan["picks"]}                # these are on again: what is left is where the ones still off were
        rest = [p for p in mem.get(to) or [] if (p["section_id"], p["x"], p["y"], p["level"], p["facing"]) not in used] if plan["layout"] == "before" else (mem.get(to) or [])[n:]
        mem[to] = rest
        save()
        self.say("linking Rack, Handling Room and Fire Control")
        now = self.mods()
        off_by = sum(key(now.get(g) or {}) != tuple(k) for g, (_, k) in zip(guns, plan["picks"]))
        bad = ([f"{off_by} couldn't go on the exact spot and {'is' if off_by == 1 else 'are'} right beside it"] if off_by else []) + self.feed(plan, guns)
        hold = self.hold()
        ammo = next((i for a in GUNS[to][1] for i in hold if i["type_name"] == a), None)
        said = ""
        if ammo:
            self.say(f"loading {ammo['type_name']}")
            said = reload(ammo["type_id"]) or ""
        else:
            bad.append(f"no {GUNS[to][1][0]} in your hold")
        return f"{s(len(guns), to)} on" + (f" · {said}" if said else "") + (" · " + "; ".join(dict.fromkeys(bad)) if bad else "")
