"""What the materials do to a module's stats: the game's own production formulas, followed from the finished module
through its parts down to each material slot (the same data and method as the Ore to Module guide).

stats-data.json is cut from the guide's data by make_stats.py. After a game patch it can be out of date: a recipe that
no longer matches is skipped, and the planner then goes by amount alone, as it does for things without such stats."""
import json, math

LOWER = {"Duration", "Reactivation Delay", "Railgun Reactivation Delay", "Activation Cost", "Temperature Bonus", "Powergrid Usage",
         "Fuel Thermal Inefficiency", "Fuel Containment Burden", "Fuel Volatility", "Volatility", "Volatility Damage",
         "Active Fuel Rate Per Thruster", "Passive EM Signature", "Active EM Signature Multiplier", "IFF EM Bloom",
         "Beam Ramp Duration", "Asteroid Specialization Duration Multiplier", "Capacitor Need Bonus", "Power Draw",
         "Timing Jitter", "Capacitor Self-Discharge"}
MASS = 142
MUST = 3          # a starred stat ("must have") has at least this weight
STEP = 0.005      # half a percent: closer than this is as good
CAP = 0.25        # of two starred stats, one that swings by 190% counts like one that swings by this much
EVEN = 0.02       # starred stats together this close: the one starred first decides


# What a plate or a Girder is like as a material. On its own that does nothing for a ship; what it leads to does.
MATTER = {"Emissivity", "Strength", "Stiffness", "Toughness", "Density", "Thermal Conductivity"}


def weights(goals):
    """The weights for comparing stacks of one material: next to a starred stat the others hardly count, and the one starred first a little more."""
    star = [n for n, v in (goals or {}).items() if v >= MUST]
    return {n: (110 if len(star) > 1 and n == star[0] else 100) if n in star else v for n, v in (goals or {}).items()}


def listed(l): return l[0] if len(l) == 1 else ", ".join(l[:-1]) + " and the " + l[-1]


def interp(bp, x):
    if not bp: return None
    if x <= bp[0][0]: return bp[0][1]
    for (x0, y0), (x1, y1) in zip(bp, bp[1:]):
        if x <= x1: return y0 + (y1 - y0) * (x - x0) / ((x1 - x0) or 1)
    return bp[-1][1]


class StatBook:
    def __init__(self, path):
        D = json.load(open(path, encoding="utf-8"))
        self.P, self.TR, self.S, self.R, self.DER = D["props"], D["traits"], D["subs"], D["recipes"], D["der"]
        self.sid = {v["n"]: k for k, v in self.S.items()}
        self.pid = {}
        for k, v in self.P.items(): self.pid.setdefault(v["n"], int(k))
        self.fit, self.struct = set(D["fittable"]), set(D["struct"])
        self.by_out = {}
        for k, r in self.R.items():
            for i, o in enumerate(r["o"]): self.by_out.setdefault(o["n"], (k, i))
        self.first = dict(self.by_out)
        self._stats, self._typ = {}, {}

    def made_in(self, name):
        """The kinds of facility that make this, by the guide's data. [] when it isn't in there."""
        return sorted({f for r in self.R.values() if any(o["n"] == name for o in r["o"]) for f in r.get("f") or []})

    def use(self, recipes):
        """Go by the recipes this ship really uses: {output name: recipe id}."""
        self.by_out = dict(self.first)
        for name, rid in recipes.items():
            r = self.R.get(str(rid))
            i = next((i for i, o in enumerate(r["o"]) if o["n"] == name), None) if r else None
            if i is not None: self.by_out[name] = (str(rid), i)
        self._stats, self._typ = {}, {}

    # ---------- the formulas ----------
    def mid(self, sid, pid):
        r = self.S[sid]["p"].get(str(pid))
        return (r[0] + r[1]) / 2 if r else None

    def usual(self, sid, slot):
        """A typical stack of this material carries every trait the slot asks for."""
        for t in slot.get("t", []):
            for pid, lo, hi in (self.TR.get(str(t)) or {}).get("w", []):
                v = self.mid(sid, pid)
                if v is None: return False
                e = 1e-6 * max(1, abs(v))
                if (lo is not None and v < lo - e) or (hi is not None and v > hi + e): return False
        return True

    def _choice(self, rid, slot, c):
        key = f"{rid}:{slot['i']}"; c["used"].add(key)
        sid = c["picks"].get(key)
        if sid in slot["c"]: return sid
        pool = [s for s in slot["c"] if self.usual(s, slot)] or slot["c"]
        ni = self.sid.get("Nickel-iron")
        return ni if ni in pool else pool[0]

    def _slot(self, rid, i, pid, c, depth):
        slot = next((s for s in self.R[rid]["s"] if s["i"] == i), None)
        if not slot: return None
        if "c" in slot: return self.mid(self._choice(rid, slot, c), pid) if slot["c"] else None
        return self._item(slot["item"], pid, c, depth + 1) if slot.get("item") else None

    def _item(self, name, pid, c, depth=0):
        if (name, int(pid)) in c["over"]: return c["over"][(name, int(pid))]
        if depth > 6 or name not in self.by_out: return None
        rid, oi = self.by_out[name]
        x = next((x for x in self.R[rid]["x"] if x["p"] == int(pid) and x["o"] == oi), None)
        if not x:
            d = next((d for d in self.DER if d["p"] == int(pid) and any(m[0] == name for m in d["mods"])), None)
            return self._der(d, name, c, depth + 1) if d and depth < 6 else None
        up = lambda v: 10 ** v if x.get("e10") and v is not None else v
        if x["op"] == "fixed": return up(x["fv"])
        if x["op"] == "propertyCube": return None
        def read(s):
            v = self._slot(rid, s[0], s[1], c, depth)
            if v is None or not s[3]: return v
            return math.log10(v) if v > 0 else None
        if x["op"] in ("breakpointTable", "preserve"):
            v = read(x["src"][0]) if x["src"] else None
            return None if v is None else up(v if x["op"] == "preserve" else interp(x.get("bp") or [], v))
        v = x.get("c") or 0
        for s in x["src"]:
            a = read(s)
            if a is None: return None
            v += (1 if s[2] is None else s[2]) * a
        return up(v)

    def _der(self, d, name, c, depth=0):
        """One stat of a finished module."""
        if d.get("rx"): return self._item(name, d["p"], c, depth)
        if name not in self.by_out: return None
        rid = self.by_out[name][0]; parts = []
        for tid, sp, coef, red, lg in d["t"]:
            T, vs = self.TR.get(str(tid)) or {"items": []}, []
            for s in self.R[rid]["s"]:
                v = None
                if "c" in s and tid in s["t"]:
                    if s["c"]: v = self.mid(self._choice(rid, s, c), sp)
                    elif s.get("ci") or T["items"]:
                        key = self.R[rid]["o"][0]["n"].split(" ")[0]
                        it = s["ci"][0] if s.get("ci") else next((x for x in T["items"] if key in x), T["items"][0])
                        v = self._item(it, sp, c, depth + 1)
                elif s.get("item") in T["items"] and s.get("item"): v = self._item(s["item"], sp, c, depth + 1)
                if v is not None: vs.append(v)
            v = (sum(vs) if red == "sum" else sum(vs) / len(vs)) if vs else None
            if v is not None and lg: v = math.log10(v) if v > 0 else None
            parts.append(None if v is None else (v, 1 if coef is None else coef))
        if None in parts:      # an input this module has no part for: the game keeps the listed value
            return next((m[1] for m in d["mods"] if m[0] == name), None) if any(parts) else None
        if d["op"] == "linearCombination": return (d.get("c") or 0) + sum(k * v for v, k in parts)
        if d["op"] == "multiply": return math.prod(v for v, _ in parts)
        return interp(d["bp"], parts[0][0]) if parts else None

    # ---------- what a build can be asked for ----------
    def _defs(self, item):
        """The stats of this item that its materials change."""
        if item in self._stats: return self._stats[item]
        out = []
        if item in self.by_out:
            ds = [d for d in self.DER if any(m[0] == item for m in d["mods"])]
            if item in self.fit or item in self.struct:
                rid, oi = self.by_out[item]; have = {d["p"] for d in ds}
                ds += [{"rx": 1, "p": x["p"], "n": self.P[str(x["p"])]["n"], "u": self.P[str(x["p"])]["u"]} for x in self.R[rid]["x"]
                       if x["o"] == oi and x["p"] != MASS and x["p"] not in have and x["op"] not in ("fixed", "propertyCube")]
            for d in ds:
                c = self._ctx({}); v = self._der(d, item, c)
                if v is not None and any(self._moves(item, d, k) for k in c["used"]) and d["n"] not in [x["n"] for x in out]: out.append(d)
        self._stats[item] = out
        return out

    def _moves(self, item, d, key):
        rid, i = key.split(":"); slot = next(s for s in self.R[rid]["s"] if s["i"] == int(i))
        vs = [self._val(d, item, self._ctx({key: s})) for s in slot["c"]]; vs = [v for v in vs if v is not None]
        return len(vs) > 1 and max(vs) - min(vs) > 1e-6 * max(abs(max(vs)), abs(min(vs)))

    @staticmethod
    def _ctx(picks, over=None):
        return {"picks": picks, "over": over or {}, "used": set()}

    def _val(self, d, item, c):
        v = self._der(d, item, c)
        return 10 ** v if v is not None and d.get("rx") and self.P[str(d["p"])]["log"] else v

    def stats(self, item):
        """[{name, lower, use, why}]: what the stat picker offers. lower = less of it is better. use: "yes" = a number the ship
        goes by, "via" = it counts through what it leads to (why), "none" = it leads to nothing in the game's formulas."""
        ds = self._defs(item); return [dict({"name": d["n"], "lower": d["n"] in LOWER}, **self._effect(item, d, {x["n"] for x in ds})) for d in ds]

    def _effect(self, item, d, names):
        n = d["n"]
        if n == "Load Rating": return {"use": "yes", "why": "how much weight this Section can carry"}
        if n not in MATTER or item not in self.struct: return {"use": "yes", "why": ""}
        if "Load Rating" in names:      # a Section: nothing is made out of it
            own = next(x for x in self.R[self.by_out[item][0]]["x"] if self.P[str(x["p"])]["n"] == "Load Rating")
            return {"use": "via", "why": "only through Load Rating, which goes up with it"} if d["p"] in [s[1] for s in own.get("src") or []] else {"use": "none", "why": ""}
        to = self.feeds(item, d["p"])
        return {"use": "via" if to else "none", "why": "counts for the " + listed(to) if to else ""}

    def feeds(self, part, pid):
        """What this stat of a part leads to in the things made out of it: ["Load Rating of Sections", "Hull HP of Structural Brace"]."""
        got = {}
        for r in self.R.values():
            slots = {s["i"]: s for s in r["s"] if s.get("item") == part}
            if not slots: continue
            for x in r["x"]:
                n = self.P[str(x["p"])]["n"]
                if n not in MATTER and any(s[0] in slots and s[1] == pid for s in x.get("src") or []): got.setdefault("weight" if x["p"] == MASS else n, set()).add(r["o"][x["o"]]["n"])
            traits = {t for s in slots.values() for t in s["t"]}
            for d in self.DER:
                made = {o["n"] for o in r["o"]} & {m[0] for m in d["mods"]}
                if made and any(t[0] in traits and t[1] == pid for t in d.get("t") or []): got.setdefault(d["n"], set()).update(made)
        secs = {i for i in self.struct if i.startswith("Exclave ")}
        return [f"{n} of " + " and ".join((["Sections"] if items & secs else []) + sorted(items - secs)[:3]) for n, items in sorted(got.items())]

    def _wanted(self, item, goals):
        """[(stat, weight)]. Nothing picked: every stat counts the same, except on plain structural parts, whose numbers
        (density, stiffness) are not better or worse by themselves."""
        ds = self._defs(item); w = [(d, goals[d["n"]]) for d in ds if (goals or {}).get(d["n"])]
        return w or ([] if item in self.struct else [(d, 1) for d in ds])

    def values(self, item, picks, over=None):
        return {d["n"]: self._val(d, item, self._ctx(picks, over)) for d in self._defs(item)}

    def _score(self, item, goals, picks, over=None):
        """How much better than a typical build, summed over the wanted stats (0.05 = 5%), by weight."""
        t = self._typ.get(item)
        if t is None: t = self._typ[item] = self.values(item, {})
        s = 0.0; w = self._wanted(item, goals)
        for d, k in w:
            v, ref = self._val(d, item, self._ctx(picks, over)), t.get(d["n"])
            if v is None or not ref: continue
            s += k * (v - ref) / abs(ref) * (-1 if d["n"] in LOWER else 1)
        return s / (sum(k for _, k in w) or 1)

    def slot(self, rid, index, made):
        """The formula slot behind a recipe's 'any item' input, or None when the data doesn't match this game's recipe."""
        r = self.R.get(str(rid))
        if not r or not any(o["n"] in made for o in r["o"]): return None
        return next((s for s in r["s"] if s["i"] == index and s.get("c")), None)

    def rank(self, item, goals, rid, slot, mats, picks):
        """{material: score} for this slot when it changes a wanted stat of the item, else {}."""
        key, out = f"{rid}:{slot['i']}", {}
        c = self._ctx(picks)
        for d, _ in self._wanted(item, goals): self._der(d, item, c)
        if key not in c["used"]: return {}
        score = lambda g: {m: self._score(item, g, {**picks, key: self.sid[m]}) for m in mats if self.sid.get(m) in slot["c"]}
        have = {d["n"] for d in self._defs(item)}
        star, rest = ({n: v for n, v in (goals or {}).items() if n in have and (v >= MUST) == s} for s in (True, False))
        if len(star) > 1: score, one = lambda g: self._share(list(g), one) if g is star else one(g), score
        if not star: out = score(goals)
        elif not rest: out = score(star)
        else:      # a must comes first, whatever the others gain: they only choose between what is as good for it
            a, b = score(star), score(rest)
            if a:
                far = 2 + (max(b.values()) - min(b.values())) / STEP
                out = {m: round(a[m] / STEP) * STEP * far + b[m] for m in a}; low = min(out.values())
                out = {m: v - low for m, v in out.items()}      # never below 0: a material without a score counts as worst
        return out if len(out) > 1 and max(out.values()) - min(out.values()) > 1e-6 else {}

    @staticmethod
    def _share(stars, score):
        """{material: score} for several starred stats, which can pull apart (range against damage): the one that gains the most over all
        of them. When that is about even, the stat starred first decides, then the next."""
        by = [score({n: MUST}) for n in stars]; total = {}
        for s in by:
            span = max(s.values(), default=0) - min(s.values(), default=0); k = min(1, CAP / span) if span else 0
            for m, v in s.items(): total[m] = total.get(m, 0) + v * k
        if not total: return {}
        top = max(total.values()); near = [m for m in total if total[m] >= top - EVEN]
        order = sorted({tuple(round(s[m] / STEP) for s in by) for m in near})
        return {**total, **{m: top + 2 * STEP * order.index(tuple(round(s[m] / STEP) for s in by)) for m in near}}

    def clash(self, item, goals, rid, slot, mats, use, picks):
        """Starred stats that pull apart here: [{"stat", "better": the material best for it, "stats": what that changes in the starred stats}],
        for every starred stat the material in use isn't best for."""
        star, out = [n for n, v in (goals or {}).items() if v >= MUST], []
        if len(star) < 2 or self.sid.get(use) not in slot["c"]: return out
        for n in star:
            s = self.rank(item, {n: MUST}, rid, slot, mats, picks); B = max(s, key=s.get) if s else None
            if B is None or s[B] - s.get(use, 0) <= STEP: continue
            ch = [c for c in self.compare(item, rid, slot, use, B, picks) if c["name"] in star]
            if any(not c["good"] for c in ch): out.append({"stat": n, "better": B, "stats": ch})
        return out

    def compare(self, item, rid, slot, a, b, picks):
        """What changes in the item's stats with material b instead of a: [{name, pct, good}], biggest first."""
        key = f"{rid}:{slot['i']}"; va, vb = (self.values(item, {**picks, key: self.sid[m]}) for m in (a, b)); out = []
        for n, x in va.items():
            y = vb.get(n)
            if x and y is not None and abs(y - x) / abs(x) >= 0.005:
                out.append({"name": n, "pct": (y - x) / abs(x) * 100, "good": (y < x) == (n in LOWER)})
        return sorted(out, key=lambda s: -abs(s["pct"]))

    def score_part(self, item, goals, part, deltas):
        """Score of the finished item when this part comes out with these changes {property name: amount} from its listed values."""
        over = {}
        for n, dv in deltas.items():
            pid = self.pid.get(n); v = self._item(part, pid, self._ctx({})) if pid is not None else None
            if v is None: continue
            if self.P[str(pid)]["log"]:
                x = 10 ** v + dv
                if x <= 0: continue
                over[(part, pid)] = math.log10(x)
            else: over[(part, pid)] = v + dv
        return self._score(item, weights(goals), {}, over)
