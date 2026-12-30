"""What is left of a rock, from the game's collision shapes, and where to point a beam at it.

Points are metres from the rock's centre in world axes, the frame start_mining and aim_mining take.
A material map is a list of patches: where the Material Analyzer was aimed and which voxels that aim added.
The analyzer reads a patch about 100 m wide and up to 150 m deep, so the map is that coarse too.
"""
import math

CELL_M = 25                # of the pieces behind each other on one line of sight only the nearest can be hit
APART_M = 40               # two beams, or a new try after a miss, stay this far from each other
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


def front(points, u):
    """The pieces a beam along u meets first."""
    a, b = _sides(u)
    best = {}
    for p in points:
        k = (round(_dot(p, a) / CELL_M), round(_dot(p, b) / CELL_M))
        d = _dot(p, u)
        if k not in best or d < best[k][0]:
            best[k] = (d, p)
    return [p for _, p in best.values()]


def under(points, aim, u):
    """The piece a beam at aim meets now."""
    def side(p):
        v = [p[i] - aim[i] for i in range(3)]
        k = _dot(v, u)
        return math.dist(v, [c * k for c in u])
    return min(points, key=side)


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


def average(rockmap, ores):
    """How much of everything the map saw is one of these ores."""
    every = sum(n for q in rockmap for n in q["got"].values())
    return sum(n for q in rockmap for o, n in q["got"].items() if o in ores) / every if every else 0.0


def best_share(rockmap, points, ores):
    """The richest spot a beam can reach now."""
    return max((share(rockmap, p, ores) or 0 for p in points), default=0.0)


def pick(points, taken, missed, rockmap=None, ores=None, rnd=None):
    """Where to aim next, or None when no spot is left. taken: where other beams are; missed: spots that didn't bite."""
    ok = [p for p in points if all(math.dist(p, q) >= APART_M for q in taken) and all(math.dist(p, q) >= APART_M / 2 for q in missed)]
    if ores and rockmap:
        rows = [(s, p) for s, p in ((share(rockmap, p, ores), p) for p in ok) if s and s >= min(RICH, average(rockmap, ores) / 2)]
        if not rows:
            return None
        best = max(s for s, _ in rows)
        ok = [p for s, p in rows if s >= 0.8 * best]
    return rnd.choice(ok) if ok else None
