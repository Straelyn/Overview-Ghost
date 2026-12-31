"""What is left of a rock, from the game's collision shapes, and where to point a beam at it.

Points are metres from the rock's centre in world axes, the frame start_mining and aim_mining take.
A material map is a list of patches: where the Material Analyzer was aimed and which voxels that aim added.
The analyzer reads a patch about 100 m wide and up to 150 m deep, so the map is that coarse too.
"""
import math

HIDDEN_M = 120             # a piece this much farther away than its neighbours in view is behind them
CELL_M = 25                # of the pieces behind each other on one line of sight only the nearest can be hit
AGAIN_M = 20               # a new try after a miss stays this far from the old one
HOLE_M = 25               # rock this close to a beam's line is what it cuts next
GONE_M = 40                # no rock this close to a beam's line: that spot is cut through
PATCH_M = 50               # the analyzer's Scan Radius
RICH = 0.15                # a patch with this much of the wanted ore is always worth cutting; a rarer ore is judged against the rock itself


def _triples(x):
    """Every [x, y, z] in a nested list, however deep the corners sit."""
    if isinstance(x, dict):
        x = list(x.values())
    if isinstance(x, (list, tuple)):
        if len(x) == 3 and all(isinstance(v, (int, float)) for v in x):
            return [x]
        return [t for y in x for t in _triples(y)]
    return []


ROCK_M = 900               # the blocks of a rock lie within this of its centre (pieces of a Shocked rock share one centre)
BLOCK_M = 20               # a long block counts as several points, this far apart


def _blocks(o):
    """Points spread over every block of one object: a block is [centre, half axis, half axis, half axis]."""
    out = []
    for b in o.get("boxes") or []:
        c = _triples(b)
        if len(c) != 4:
            continue
        pts = [c[0]]
        for h in c[1:]:
            n = int(2 * math.hypot(*h) / BLOCK_M)
            if n:
                pts = [[p[i] + h[i] * (2 * k / n - 1) * n / (n + 1) for i in range(3)] for p in pts for k in range(n + 1)]
        out += pts
    return out


def rock_objects(reply, centre):
    """{index in the reply: its points} of the mineable pieces around centre. They carry other ball ids than the overview's."""
    out = {}
    for n, o in enumerate(reply.get("objects") or []):
        pts = _blocks(o)
        if pts and math.dist([sum(p[i] for p in pts) / len(pts) for i in range(3)], centre) <= ROCK_M:
            out[n] = pts
    return out


def _sides(u):
    h = [0, 1, 0] if abs(u[1]) < 0.9 else [1, 0, 0]
    a = [u[1] * h[2] - u[2] * h[1], u[2] * h[0] - u[0] * h[2], u[0] * h[1] - u[1] * h[0]]
    n = math.hypot(*a)
    a = [c / n for c in a]
    return a, [u[1] * a[2] - u[2] * a[1], u[2] * a[0] - u[0] * a[2], u[0] * a[1] - u[1] * a[0]]


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def front(points, u, far=None):
    """The pieces a beam meets first, seen along u from far metres before the rock's middle. Without far: from very far off."""
    a, b = _sides(u)
    best = {}
    for p in points:
        z = 1.0 if far is None else (far + _dot(p, u)) / far            # close up, beams fan out from the ship
        if z <= 0.02:
            continue
        k = (round(_dot(p, a) / z / CELL_M), round(_dot(p, b) / z / CELL_M))
        d = _dot(p, u) if far is None else math.hypot(*(far * u[i] + p[i] for i in range(3)))
        if k not in best or d < best[k][0]:
            best[k] = (d, p)
    if far is None:
        return [p for _, p in best.values()]
    # close up the near pieces lie farther apart in this view, and far ones would show through the gaps between them
    n = 2
    near = lambda k: min(best[c][0] for c in ((k[0] + i, k[1] + j) for i in range(-n, n + 1) for j in range(-n, n + 1)) if c in best)
    return [p for k, (d, p) in best.items() if d - near(k) < HIDDEN_M]


def beside(p, aim, u, far=None):
    """Metres from p to the line of a beam at aim."""
    if far:
        u = [far * u[i] + aim[i] for i in range(3)]
        n = math.hypot(*u) or 1.0
        u = [c / n for c in u]
    v = [p[i] - aim[i] for i in range(3)]
    k = _dot(v, u)
    return math.dist(v, [c * k for c in u])


def under(points, aim, u, far=None):
    """The piece a beam at aim meets now."""
    return min(points, key=lambda p: beside(p, aim, u, far))


def bottom(points, aim, u, far):
    """How far off the first rock on a beam's line is, down whatever hole is there; None when nothing is left on it."""
    return min((math.dist(p, [-far * c for c in u]) for p in points if beside(p, aim, u, far) <= HOLE_M), default=None)


def disc(u, r, step):
    """Without a shape: spots spread over the side of a ball of radius r that faces us."""
    a, b = _sides(u)
    n = int(r / step)
    return [[x * a[i] + y * b[i] - math.sqrt(max(0, r * r - x * x - y * y)) * u[i] for i in range(3)]
            for x in (step * k for k in range(-n, n + 1)) for y in (step * k for k in range(-n, n + 1)) if x * x + y * y <= (0.95 * r) ** 2]


def patches(points, u, most):
    """Aims that cover the front with overlapping patches, in rows, so the beam never has far to swing."""
    a, b = _sides(u)
    step, cells = PATCH_M * 1.4, {}
    for p in points:
        x, y = _dot(p, a), _dot(p, b)
        k = (round(x / step), round(y / step))
        d = math.hypot(x - k[0] * step, y - k[1] * step)
        if k not in cells or d < cells[k][0]:
            cells[k] = (d, p)
    keys = sorted(cells, key=lambda k: (k[0], k[1] if k[0] % 2 == 0 else -k[1]))
    if len(keys) > most:                                  # a huge rock: every so many, still spread over all of it
        keys = [keys[int(i * len(keys) / most)] for i in range(most)]
    return [cells[k][1] for k in keys]


def arc(a, b, step=math.pi / 3):
    """Directions from a round to b, in turns of at most step; a itself is left out. Exactly opposite: any way round."""
    c = max(-1.0, min(1.0, _dot(a, b)))
    side = [b[i] - c * a[i] for i in range(3)]
    n = math.hypot(*side)
    side = [x / n for x in side] if n > 1e-3 else _sides(a)[0]
    turn = math.acos(c)
    k = max(1, math.ceil(turn / step - 1e-6))
    return [[a[i] * math.cos(turn * j / k) + side[i] * math.sin(turn * j / k) for i in range(3)] for j in range(1, k + 1)]


def share(rockmap, p, ores):
    """How much of the rock around p is one of these ores, by the map; None where the map says nothing."""
    good = every = 0.0
    for q in rockmap:
        d = math.dist(q["at"], p)
        if d > 3 * PATCH_M:
            continue
        w = 1.0 if d <= PATCH_M else (PATCH_M / d) ** 4
        for ore, n in q["got"].items():
            every += w * n
            good += w * n if ore in ores else 0
    return good / every if every else None


def cells(points):
    """Where there is rock, in cells of PATCH_M: quick to ask for thousands of spots."""
    return {tuple(round(c / PATCH_M) for c in p) for p in points}


def run(rockmap, rock, p, u, ores):
    """How many metres of these ores a beam along u goes through from p before it meets something else. rock: from cells()."""
    n = 0
    while n < 40:
        q = [p[i] + u[i] * PATCH_M * n for i in range(3)]
        if n and tuple(round(c / PATCH_M) for c in q) not in rock:
            break
        s = share(rockmap, q, ores)
        if s is None:                                     # deep inside: what the nearest reading says
            g = min(rockmap, key=lambda m: math.dist(m["at"], q))["got"]
            s = sum(k for o, k in g.items() if o in ores) / (sum(g.values()) or 1)
        if s < 0.5 * (share(rockmap, p, ores) or 0):
            break
        n += 1
    return n * PATCH_M


def average(rockmap, ores):
    """How much of everything the map saw is one of these ores."""
    every = sum(n for q in rockmap for n in q["got"].values())
    return sum(n for q in rockmap for o, n in q["got"].items() if o in ores) / every if every else 0.0


def fresh(points, spent, u, far):
    """The points away from the spots where the map promised ore and none came."""
    return [p for p in points if all(beside(p, q, u, far) >= PATCH_M for q in spent)] if spent else points


def best_share(rockmap, points, ores):
    """The richest spot a beam can reach now."""
    return max((share(rockmap, p, ores) or 0 for p in points), default=0.0)


def pick(points, missed, u, far, rockmap=None, ores=None, rnd=None):
    """Where to aim next, or None when no spot is left. missed: spots that didn't bite or are cut through. What lies
    deeper on the same line is the same hole. u, far: direction and distance of the rock's middle."""
    ok = [p for p in points if all(beside(p, q, u, far) >= AGAIN_M for q in missed)]
    if ores and rockmap:
        rows = [(s, p) for s, p in ((share(rockmap, p, ores), p) for p in ok) if s and s >= min(RICH, average(rockmap, ores) / 2)]
        if not rows:
            return None
        best = max(s for s, _ in rows)
        ok = [p for s, p in rows if s >= 0.8 * best]
    return rnd.choice(ok) if ok else None
