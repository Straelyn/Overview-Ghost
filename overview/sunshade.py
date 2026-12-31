"""Shade near a star: which spots lie behind a solid piece of rock or hull, seen from the sun.

Hulls are the convex pieces from get_collision_shapes, as corner points in metres from the ship. The big rocks of a
site come as hundreds of such pieces inside one object ("Dungeon Decor"), so this works on pieces, not on objects.
sun: unit direction from here TO the sun. Pure geometry, no game calls.
"""
import math
from rockshape import _dot, _sides, _triples

CLEAR_M = 150              # stay this far off the hull that gives the shade
CLOSE_M = 70               # or this far, when there is no shade otherwise
EDGE_M = 15                # and this far inside the edge of the shadow
WEAK_SUN = 0.05            # in a system with several suns: one with less than this share of the strongest one's heat doesn't count
SUN_WIDTH = 0.03           # a shadow narrows this much per metre behind the hull (a near star is a wide lamp)


def hulls(reply, skip=()):
    """[[corner, ...]] of every solid piece in the reply, without the objects at the indexes in skip."""
    out, rocks = [], []
    for n, o in enumerate(reply.get("objects") or []):
        if n in skip:
            continue
        for f in o.get("faces") or []:
            c = _triples(f)
            if len(c) >= 4:
                out.append(c)
        blocks = []                                       # a rock's thin blocks only throw a shadow together
        for b in o.get("boxes") or []:
            c = _triples(b)
            if len(c) == 4:
                m, x, y, z = c
                blocks += ([[m[i] + p * x[i] + q * y[i] + r * z[i] for i in range(3)] for p in (-1, 1) for q in (-1, 1) for r in (-1, 1)])
        if blocks:
            mid = [sum(p[i] for p in blocks) / len(blocks) for i in range(3)]
            other = next((r for r in rocks if math.dist(r[0], mid) < 900), None)
            if other:                                     # pieces of one Shocked rock
                other[1].extend(blocks)
            else:
                rocks.append((mid, blocks))
    return out + [r[1] for r in rocks]


def _outline(points):
    """Convex outline of 2D points, counter-clockwise."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts
    def half(ps):
        h = []
        for p in ps:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def _inside(line, p):
    """How far p is inside the outline; negative outside."""
    if len(line) < 3:
        return -1e9
    return min(((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / (math.hypot(b[0] - a[0], b[1] - a[1]) or 1)
               for a, b in zip(line, line[1:] + line[:1]))


def toward(pos, suns):
    """(the way to the light as a whole, [the way to each sun that counts]) from pos. Heat falls with the square of the distance."""
    rows = []
    for s in suns:
        d = math.dist(s, pos) or 1
        rows.append(([(s[i] - pos[i]) / d for i in range(3)], 1 / d ** 2))
    rows = [r for r in rows if r[1] >= WEAK_SUN * max(w for _, w in rows)]
    mid = [sum(u[i] * w for u, w in rows) for i in range(3)]
    n = math.hypot(*mid) or 1
    return [c / n for c in mid], [u for u, _ in rows]


def shade(pieces, pos, suns, r, **k):
    """The nearest spot out of every sun that counts, metres from the ship, or None. k: as for Shadows.best."""
    mid, each = toward(pos, suns)
    s, also = Shadows(pieces, mid), [Shadows(pieces, u) for u in each] if len(each) > 1 else ()
    return s.best(r, also=also, **k) or s.best(r, also=also, off=CLOSE_M, **k)      # a small rock's shadow is only wide enough close by


class Shadows:
    def __init__(self, pieces, sun):
        self.sun, (self.a, self.b) = sun, _sides(sun)
        self.rows = []
        for c in pieces:
            flat = [(_dot(p, self.a), _dot(p, self.b)) for p in c]
            along = [_dot(p, sun) for p in c]
            mid = [(min(p[i] for p in c) + max(p[i] for p in c)) / 2 for i in range(3)]
            self.rows.append((_outline(flat), min(along), max(along), mid, max(math.dist(mid, p) for p in c)))
        self.corners = pieces

    def cover(self, p, r):
        """Metres of shadow to spare around a ship of radius r at p; negative: some sun reaches it."""
        q, k = (_dot(p, self.a), _dot(p, self.b)), _dot(p, self.sun)
        return max((_inside(line, q) - r - SUN_WIDTH * (low - k) for line, low, _, _, _ in self.rows if low > k), default=-1e9)

    def gap(self, n, p):
        """At least this far from piece n; 0 or less when p may be inside it."""
        mid, size = self.rows[n][3], self.rows[n][4]
        far = math.dist(p, mid)
        if far > size + 500 or far < 1:
            return far - size
        out = [(p[i] - mid[i]) / far for i in range(3)]
        return max(max(_dot(p, v) - max(_dot(c, v) for c in self.corners[n]) for v in (out, self.sun, self.a, self.b)),
                   max(min(_dot(c, v) for c in self.corners[n]) - _dot(p, v) for v in (self.sun, self.a, self.b)))

    def free(self, p, r):
        return all(self.gap(n, p) > r for n in range(len(self.rows)))

    def clear_line(self, p, q):
        """No piece between p and q. The one q lies in, the rock itself, isn't in the way."""
        d = [q[i] - p[i] for i in range(3)]
        L = math.hypot(*d) or 1
        for n, (_, _, _, mid, size) in enumerate(self.rows):
            if math.dist(mid, q) < size / 2 or self.gap(n, q) <= 0:
                continue
            t = max(0.0, min(1.0, sum((mid[i] - p[i]) * d[i] for i in range(3)) / L ** 2))
            if math.dist(mid, [p[i] + t * d[i] for i in range(3)]) >= size:
                continue
            steps = range(int(max(0, t * L - size) // 25), int(min(L, t * L + size) // 25) + 1)
            if any(self.gap(n, [p[i] + 25 * k * d[i] / L for i in range(3)]) < 5 for k in steps):
                return False
        return True

    def best(self, r, near=None, reach=None, most=1e9, also=(), off=CLEAR_M):
        """The nearest good spot from the ship (at 0, 0, 0). near, reach: it must also have a free line to that rock within reach.
        also: other Shadows it must lie in too."""
        out = []
        for line, low, _, mid, size in self.rows:
            c = (sum(p[0] for p in line) / len(line), sum(p[1] for p in line) / len(line)) if line else (0, 0)
            k = low - r - off
            p = [c[0] * self.a[i] + c[1] * self.b[i] + k * self.sun[i] for i in range(3)]
            d = math.hypot(*p)
            if d > most or (near and math.dist(p, near) > reach):
                continue
            out.append((d, p))
        for d, p in sorted(out):
            if all(s.cover(p, r) >= EDGE_M for s in (self, *also)) and self.free(p, r) and (not near or self.clear_line(p, near)):
                return p
        return None
