"""Where Sections sit and whether they run into each other. Same sums as the Saints Forge Fitting Tool (assembly8.js: layout, sectionOverlaps)."""
import math
from blueprint import DATA
S = DATA["sections"]; OVERLAP_M = 1.0; TURNS = (0, 90, 180, 270)

def qmul(a, b):
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return (aw*bx + ax*bw + ay*bz - az*by, aw*by - ax*bz + ay*bw + az*bx, aw*bz + ax*by - ay*bx + az*bw, aw*bw - ax*bx - ay*by - az*bz)
def conj(q): return (-q[0], -q[1], -q[2], q[3])
def mat(q):
    x, y, z, w = q
    return ((1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)), (2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)), (2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)))
def rot(M, v): return tuple(r[0]*v[0] + r[1]*v[1] + r[2]*v[2] for r in M)
def add(a, b): return (a[0]+b[0], a[1]+b[1], a[2]+b[2])
def mate(place, pj, cj, deg):
    """Place of a Section whose joint cj meets joint pj of a placed one, turned deg about the joint (reads the same from both sides)."""
    pos, q = place; h = math.radians(deg) / 2
    r = qmul(qmul(qmul(q, pj["turn"]), qmul((1, 0, 0, 0), (0, math.sin(h), 0, math.cos(h)))), conj(cj["turn"]))
    n = math.sqrt(sum(v*v for v in r)); r = tuple(v/n for v in r); a, b = rot(mat(q), pj["at"]), rot(mat(r), cj["at"])
    return (pos[0]+a[0]-b[0], pos[1]+a[1]-b[1], pos[2]+a[2]-b[2]), r
def joint(t, k): return S[str(t)]["joints"][str(k)]
def layout(sections, joins, start, at=None):
    """{node: (position, rotation)} from start outwards; joins = [[a, ca, b, cb, deg]]"""
    place, line = {start: at or ((0.0, 0.0, 0.0), (0, 0, 0, 1))}, [start]
    for n in line:
        for a, ca, b, cb, deg in joins:
            for h, hc, o, oc in ((a, ca, b, cb), (b, cb, a, ca)):
                if h == n and o not in place and o in sections:
                    place[o] = mate(place[n], joint(sections[n], hc), joint(sections[o], oc), deg); line.append(o)
    return place
class Shape:
    """The game's coarse shapes of one placed Section: (corners, face directions, edge directions, middle, radius)."""
    def __init__(self, t, place):
        pos, q = place; M = mat(q); self.p = []
        for h in S[str(t)]["hulls"]:
            v = [add(rot(M, p), pos) for p in h["v"]]; m = tuple(sum(c) / len(v) for c in zip(*v))
            self.p.append((v, [rot(M, n) for n in h["n"]], [rot(M, e) for e in h["e"]], m, max(math.dist(p, m) for p in v)))
    def hits(self, o): return any(_meet(a, b) for a in self.p for b in o.p)
    def gap(self, o): return min(math.dist(x, y) for a in self.p for b in o.p for x in a[0] for y in b[0])      # corner to corner, rough
def _axes(a, b):
    yield from a[1]; yield from b[1]
    for x, y, z in a[2]:
        for u, v, w in b[2]:
            p, q, r = y*w - z*v, z*u - x*w, x*v - y*u; n = math.sqrt(p*p + q*q + r*r)
            if n > 1e-6: yield p/n, q/n, r/n
def _meet(a, b):
    if math.dist(a[3], b[3]) > a[4] + b[4]: return False
    for x, y, z in _axes(a, b):      # one direction in which they are apart is enough
        s, t = [p[0]*x + p[1]*y + p[2]*z for p in a[0]], [p[0]*x + p[1]*y + p[2]*z for p in b[0]]
        if min(max(s), max(t)) - max(min(s), min(t)) <= OVERLAP_M: return False
    return True

def solve_turns(sections, joins, root, ports):
    """Turns of attached joints from the port positions list_dock_ports gives: ports = {(node, connector): [x, y, z]} -> ({(a, b): deg}, [unsolved])"""
    known, unsure, place, line = {}, [], {root: ((0.0, 0.0, 0.0), (0, 0, 0, 1))}, [root]
    for n in line:
        for a, ca, b, cb in joins:
            for h, hc, o, oc in ((a, ca, b, cb), (b, cb, a, ca)):
                if h != n or o in place: continue
                mine = {c: p for (m, c), p in ports.items() if m == o}; tries = []
                for g in TURNS:
                    pl = mate(place[n], joint(sections[n], hc), joint(sections[o], oc), g); M = mat(pl[1])
                    tries.append((max([math.dist(add(rot(M, joint(sections[o], c)["at"]), pl[0]), p) for c, p in mine.items()] or [99]), g, pl))
                tries.sort(key=lambda t: t[0])
                if tries[0][0] < 0.5 and tries[1][0] > 1.5: known[min(a, b), max(a, b)] = tries[0][1]; place[o] = tries[0][2]; line.append(o)
                else: unsure.append((min(a, b), max(a, b)))
    return known, unsure
