"""The way to a system nobody's stargates lead to: known gates as far as they help, casts for the gaps.

The game only says which systems its gates reach from where you are. Every path it shows is remembered here (gate-links.json),
so gates on the far side of a gap count too once you have been there.
"""
import heapq, json, math, os

CAST_COST = 8          # one cast between the stars counts as much as this many gate jumps: it takes Torches, or a lot of fuel
MARGIN = 0.97          # plan on this much of the ship's reach: a landing in open space is never exactly on the line


class Links:
    def __init__(self, path):
        self.path, self.near, self.names = path, {}, {}        # id -> ids a gate leads to; id -> name
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.names = {int(i): str(n) for i, n in d["names"].items()}
            for a, b in d["links"]: self.join(int(a), int(b))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def join(self, a, b):
        self.near.setdefault(a, set()).add(b); self.near.setdefault(b, set()).add(a)

    def learn(self, here, name, rows, whole):
        """rows: list_known_systems' systems with their stargate_jumps and via (names). whole: that is every system the gates reach."""
        before = json.dumps(self.data(), sort_keys=True)
        rows = [r for r in rows if r.get("id") and r.get("stargate_jumps")]
        self.names.update({r["id"]: r["name"] for r in rows}); self.names[here] = name
        ids = {n: i for i, n in self.names.items()}
        if whole:                                              # a gate that is gone: forget it
            for o in self.near.get(here, set()) - {r["id"] for r in rows if r["stargate_jumps"] == 1}:
                self.near[here].discard(o); self.near[o].discard(here)
        for r in rows:
            way = [here] + [ids.get(n) for n in r.get("via") or []] + [r["id"]]
            if len(way) != r["stargate_jumps"] + 1: continue   # the path wasn't told in full
            for a, b in zip(way, way[1:]):
                if a and b: self.join(a, b)
        if json.dumps(self.data(), sort_keys=True) != before: self.save()

    def data(self):
        return {"names": {str(i): n for i, n in self.names.items()}, "links": sorted([a, b] for a, s in self.near.items() for b in s if a < b)}

    def save(self):
        try:
            with open(self.path + ".new", "w", encoding="utf-8") as f: json.dump(self.data(), f)
            os.replace(self.path + ".new", self.path)
        except OSError:
            pass


def by_gates(links, here, goal):
    """The systems to jump through to goal, fewest first, or None."""
    came, line = {here: None}, [here]
    for n in line:
        if n == goal:
            way = []
            while n != here: way.append(n); n = came[n]
            return way[::-1]
        for o in sorted(links.near.get(n, ())):
            if o not in came: came[o] = n; line.append(o)
    return None


def find(links, here, at, goal, reach, star):
    """Legs to goal: [{kind: gate|cast, id, name, ly, casts}]. Gates all the way when they lead there; else the mix that costs least.
    here: the system's id (open space has no gates), at: where that is in light-years, reach: light-years per cast, star(id) -> spot."""
    name = lambda i: links.names.get(i) or str(i)
    way = by_gates(links, here, goal)
    if way is not None:
        return [{"kind": "gate", "id": i, "name": name(i), "casts": 0} for i in way]
    if not reach or reach <= 0 or not at:
        return None
    spots = {i: s for i in {*links.near, goal} if i != here and links.near.get(i, i == goal) and (s := star(i))}
    spots[here] = at
    if goal not in spots: return None
    best, came, todo, done = {here: (0, 0)}, {}, [((0, 0), here)], set()      # cost, then light-years cast
    while todo:
        c, n = heapq.heappop(todo)
        if n in done: continue
        if n == goal: break
        done.add(n); gates = links.near.get(n, ())
        for o, spot in spots.items():
            if o in done: continue
            if o in gates: new, leg = (c[0] + 1, c[1]), {"kind": "gate", "casts": 0}
            else:
                ly = math.dist(spots[n], spot); k = max(1, math.ceil(ly / (reach * MARGIN) - 1e-9)) if ly > reach else 1
                new, leg = (c[0] + k * CAST_COST, c[1] + ly), {"kind": "cast", "casts": k, "ly": ly}
            if o not in best or new < best[o]:
                best[o] = new; came[o] = (n, leg); heapq.heappush(todo, (new, o))
    legs, n = [], goal
    while n != here:
        p, leg = came[n]; legs.append({**leg, "id": n, "name": name(n)}); n = p
    return legs[::-1]


def words(legs):
    """3 jumps to A.B, cast 41 LY to C.D (2 casts), 1 jump to E.F"""
    out, k = [], 0
    for n, l in enumerate(legs):
        if l["kind"] == "gate":
            k += 1
            if n + 1 == len(legs) or legs[n + 1]["kind"] != "gate": out.append(f"{k} jump{'s' if k != 1 else ''} to {l['name']}"); k = 0
        else: out.append(f"cast {l['ly']:,.0f} LY to {l['name']}" + (f" ({l['casts']} casts)" if l["casts"] > 1 else ""))
    return ", then ".join(out)
