"""Where three Cast Torches do best on this ship. Pure sums on what Ghost Protocol lists; nothing here talks to the game.

Each Torch grows an 80 m sphere, into the hull or out of it, and the bubble is the smallest ellipsoid round all of them.
A fitted cast needs the whole ship inside the bubble and the bubble big enough for the ship's mass; what it burns grows
with the bubble's size. So the best layout is the smallest bubble that does both. The game doesn't say how each Section is
rolled at its joint, so the ship has to fit whatever the rolls are, and all three Torches go on one Section (their
places relative to each other are then known for sure). Three, because three always share a plane: a fourth that is off
that plane spoils the aim.
Section shapes, joints and hull anchors: sections.json, from the game's own data."""
import itertools, json, math, os, random, time

R = 80.0                  # a Torch's sphere, m
TIP = 2.2                 # it starts at the Torch's tip, this far off the hull
LOBE_T = 5000.0           # one sphere carries this much
CELL_BALL = math.sqrt(3)  # the ball round one 2 m hull cell
SPARE = 1.08              # room for this much more mass than the ship has now
SNUG = 0.03               # keep the hull this share of the bubble's half-length away from its edge
MIN_HEIGHT = 4.0          # the triangle of Torches must be at least this wide, or the cast can't aim
FOOT = 3.5                # Torches closer than this would touch
SECTIONS = None


def data():
    global SECTIONS
    if SECTIONS is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sections.json"), encoding="utf-8") as f:
            SECTIONS = json.load(f)["sections"]
    return SECTIONS


# ---------- turning and joining Sections ----------
def qmul(a, b):
    return (a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
            a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2])


def conj(q): return (-q[0], -q[1], -q[2], q[3])


def matrix(q):
    x, y, z, w = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)), (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def turned(m, v): return tuple(m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3))


FLIPS = [qmul((1.0, 0.0, 0.0, 0.0), (0.0, math.sin(a / 2), 0.0, math.cos(a / 2))) for a in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]


class Ship:
    """sections: list_sections' cards. fitted: list_modules' modules. Raises ValueError with the reason when a Section isn't known."""
    def __init__(self, sections, fitted=()):
        self.cards = {s["section_id"]: s for s in sections}
        unknown = sorted({s.get("type_name") or str(s["type_id"]) for s in sections if str(s["type_id"]) not in data()})
        if unknown:
            raise ValueError(f"no shape on file for {', '.join(unknown)}")
        self.shape = {i: data()[str(s["type_id"])] for i, s in self.cards.items()}
        self.cells, self.shells, self.hulls, self.anchors = {}, {}, {}, {}
        for i, s in self.shape.items():
            o, c = s["origin"], s["cells"]
            self.cells[i] = [tuple(o[k] + (c[n + k] + 0.5) * 2 for k in range(3)) for n in range(0, len(c), 3)]
        self.extra = {i: [] for i in self.cards}      # what else is mounted outside has to fit in too
        self.taken = {i: {} for i in self.cards}      # (x, y, level, facing) -> type name
        for m in fitted:
            p = m.get("placement") or {}
            if p.get("facing") and p.get("section_id") in self.cards:
                k = (p["x"], p["y"], p["level"], p["facing"])
                self.taken[p["section_id"]][k] = m["type_name"]
                a = self.anchor(p["section_id"], k)
                if a and m["type_name"] != "Cast Torch":
                    self.extra[p["section_id"]].append(tuple(u + v for u, v in zip(a[0], a[1])))

    def anchor(self, sec, key):
        """(where it is, which way it points) for a hull anchor (x, y, level, facing), or None."""
        if sec not in self.anchors: self.anchors[sec] = {tuple(s[:4]): (s[4], s[5]) for s in self.shape[sec]["spots"]}
        return self.anchors[sec].get(key)

    def depth(self, sec):
        """How many joints to the farthest Section."""
        far, todo = {sec: 0}, [sec]
        for s in todo:
            for j in self.cards[s].get("joints") or []:
                if j["section_id"] in self.cards and j["section_id"] not in far: far[j["section_id"]] = far[s] + 1; todo.append(j["section_id"])
        return max(far.values())

    def shell(self, sec):
        """The Section's outer cells (two Sections that overlap do so there first) and its outermost points."""
        if sec not in self.shells:
            c = self.shape[sec]["cells"]; have = {tuple(c[n:n + 3]) for n in range(0, len(c), 3)}
            deep = lambda x, y, z: all(q in have for q in ((x + 1, y, z), (x - 1, y, z), (x, y + 1, z), (x, y - 1, z), (x, y, z + 1), (x, y, z - 1)))
            skin = [p for n, p in enumerate(self.cells[sec]) if not deep(*c[3 * n:3 * n + 3])]
            self.shells[sec] = skin, corners(skin + self.extra[sec], WAYS[::4])
        return self.shells[sec]

    def around(self, home, stop=lambda: False):
        """(outermost points, all points) the ship can take up, seen from Section home, over all the rolls that don't push
        Sections into each other."""
        if home in self.hulls: return self.hulls[home]
        out, seen = set(), {home}

        def walk(sec, pos, q, came, boxes):
            for j in self.cards[sec].get("joints") or []:
                kid = j["section_id"]
                if kid == came or kid not in self.cards: continue
                a, b = self.shape[sec]["joints"].get(str(j["connector"])), self.shape[kid]["joints"].get(str(j["their_connector"]))
                if not a or not b: raise ValueError("a joint isn't in the shapes on file")
                if len(boxes) > 20 or len(out) > 400000: raise ValueError("too many Sections to work out")
                port, pq = tuple(p + v for p, v in zip(pos, turned(matrix(q), a[0]))), qmul(q, a[1])
                seen.add(kid); skin, tips = self.shell(kid); back = conj(b[1])
                for f in FLIPS:
                    if stop(): return
                    kq = qmul(qmul(pq, f), back); m = matrix(kq); c = turned(m, b[0]); kx, ky, kz = (p - v for p, v in zip(port, c))
                    (r0, r1, r2), (r3, r4, r5), (r6, r7, r8) = m
                    ox, oy, oz = kx + 0.5, ky + 0.5, kz + 0.5; g = set(); hit = False
                    for x, y, z in skin:
                        k = (math.floor(ox + r0 * x + r1 * y + r2 * z), math.floor(oy + r3 * x + r4 * y + r5 * z), math.floor(oz + r6 * x + r7 * y + r8 * z))
                        if any(k in o for o in boxes): hit = True; break
                        g.add(k)
                    if hit: continue
                    out.update((round(kx + r0 * x + r1 * y + r2 * z, 1), round(ky + r3 * x + r4 * y + r5 * z, 1), round(kz + r6 * x + r7 * y + r8 * z, 1)) for x, y, z in tips)
                    walk(kid, (kx, ky, kz), kq, sec, boxes + [g])
        skin, tips = self.shell(home); out.update(tips)
        walk(home, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), None, [{tuple(math.floor(v + 0.5) for v in p) for p in skin}])
        if stop(): return None
        if len(seen) < len(self.cards): raise ValueError("not every Section's joint is listed")
        out = list(out)
        self.hulls[home] = corners(out, WAYS[::3]), out
        return self.hulls[home]


WAYS = []                 # directions spread evenly over a sphere
for _i in range(600):
    _z = 1 - 2 * (_i * 7 % 600 + 0.5) / 600; _r = math.sqrt(1 - _z * _z); _a = (_i * 7 % 600) * math.pi * (3 - math.sqrt(5)); WAYS.append((_r * math.cos(_a), _r * math.sin(_a), _z))


def corners(points, ways):
    """The points that lie farthest out, one per direction."""
    keep = set()
    for a, b, c in ways:
        d = [a * x + b * y + c * z for x, y, z in points]; keep.add(points[d.index(max(d))])
    return list(keep)


# ---------- the bubble ----------
SIDES = [tuple(v / math.sqrt(x * x + y * y + z * z) for v in (x, y, z)) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if x or y or z]


def bubble(centers, tol=1e-3):
    """(share of one sphere's volume, center, M): the ellipsoid the game puts round these spheres. A point p is inside when
    (p-c)'M(p-c) <= 1. As the client does it: the smallest one round 26 points on each sphere, blown up until the spheres are in."""
    if len(centers) == 1: return 1.0, centers[0], (1 / R ** 2, 0, 0, 1 / R ** 2, 0, 1 / R ** 2)
    o = centers[0]
    P = [(c[0] - o[0] + R * s[0], c[1] - o[1] + R * s[1], c[2] - o[2] + R * s[2]) for c in centers for s in SIDES]
    n = len(P); u = [1 / n] * n
    for step in range(3000):
        sx = sy = sz = xx = xy = xz = yy = yz = zz = 0.0
        for w, (x, y, z) in zip(u, P):
            if w:
                a, b, c = w * x, w * y, w * z
                sx += a; sy += b; sz += c; xx += a * x; xy += a * y; xz += a * z; yy += b * y; yz += b * z; zz += c * z
        a, b, d, e, f, g = xx - sx * sx, xy - sx * sy, xz - sx * sz, yy - sy * sy, yz - sy * sz, zz - sz * sz
        A, B, C = e * g - f * f, d * f - b * g, b * f - d * e; det = a * A + b * B + d * C
        m0, m1, m2, m3, m4, m5 = A / det, B / det, C / det, (a * g - d * d) / det, (b * d - a * f) / det, (a * e - b * b) / det
        K = []
        for x, y, z in P:
            x -= sx; y -= sy; z -= sz
            K.append(1 + x * (m0 * x + 2 * (m1 * y + m2 * z)) + y * (m3 * y + 2 * m4 * z) + z * m5 * z)
        hi = max(K); lo = min(k for k, w in zip(K, u) if w > 0)
        if max(hi / 4 - 1, 1 - lo / 4) <= tol: break
        if hi / 4 - 1 >= 1 - lo / 4 or lo <= 1: at = K.index(hi); add = (hi - 4) / (4 * (hi - 1))
        else:
            at = next(i for i, k in enumerate(K) if k == lo and u[i] > 0); add = -min((4 - lo) / (4 * (lo - 1)), u[at] / (1 - u[at]))
        keep = 1 - add; u = [w * keep for w in u]; u[at] += add
        if u[at] < 1e-15: u[at] = 0.0
    M = [v / 3 for v in (m0, m1, m2, m3, m4, m5)]; c = (sx, sy, sz)
    far = max(1.0, max(out_of(M, tuple(q[k] - o[k] - c[k] for k in range(3))) for q in centers))
    M = tuple(v / far for v in M)
    det = M[0] * (M[3] * M[5] - M[4] ** 2) - M[1] * (M[1] * M[5] - M[4] * M[2]) + M[2] * (M[1] * M[4] - M[3] * M[2])
    return 1 / math.sqrt(det) / R ** 3, tuple(c[k] + o[k] for k in range(3)), M


def times(M, v): return (M[0] * v[0] + M[1] * v[1] + M[2] * v[2], M[1] * v[0] + M[3] * v[1] + M[4] * v[2], M[2] * v[0] + M[4] * v[1] + M[5] * v[2])


def out_of(M, rel):
    """How far the sphere at rel (from the center) reaches, squared, by the ellipsoid's own measure: walks to its farthest point."""
    best = 0.0
    for s in SIDES:
        w = s
        for _ in range(12):
            g = times(M, tuple(rel[k] + R * w[k] for k in range(3))); l = math.hypot(*g)
            if l < 1e-12: break
            w = tuple(v / l for v in g)
        p = tuple(rel[k] + R * w[k] for k in range(3)); g = times(M, p); best = max(best, p[0] * g[0] + p[1] * g[1] + p[2] * g[2])
    return best


def shortest(M):
    """The ellipsoid's shortest half-length: 1 / sqrt of M's largest eigenvalue."""
    q = (M[0] + M[3] + M[5]) / 3; p2 = (M[0] - q) ** 2 + (M[3] - q) ** 2 + (M[5] - q) ** 2 + 2 * (M[1] ** 2 + M[2] ** 2 + M[4] ** 2)
    if p2 < 1e-24: return 1 / math.sqrt(q)
    p = math.sqrt(p2 / 6); B = [(M[0] - q) / p, M[1] / p, M[2] / p, (M[3] - q) / p, M[4] / p, (M[5] - q) / p]
    det = B[0] * (B[3] * B[5] - B[4] ** 2) - B[1] * (B[1] * B[5] - B[4] * B[2]) + B[2] * (B[1] * B[4] - B[3] * B[2])
    return 1 / math.sqrt(q + 2 * p * math.cos(math.acos(max(-1, min(1, det / 2))) / 3))


def sticks_out(b, hull):
    """How far the ship reaches past the bubble: 0 or less means it fits."""
    _, c, M = b; top = 0.0
    m0, m1, m2, m3, m4, m5 = M; cx, cy, cz = c
    for x, y, z in hull:
        x -= cx; y -= cy; z -= cz
        d = x * (m0 * x + 2 * (m1 * y + m2 * z)) + y * (m3 * y + 2 * m4 * z) + z * m5 * z
        if d > top: top = d
    return math.sqrt(top) - (1 - CELL_BALL / shortest(M))


def lobe(anchor, out):
    """The middle of a Torch's sphere. out: it grows away from the hull (the R switch on the Torch); a new Torch starts into it."""
    p, n = anchor; s = TIP + R if out else TIP - R
    return tuple(p[k] + s * n[k] for k in range(3))


def height(a, b, c):
    """The triangle's smallest height."""
    sides = [math.dist(a, b), math.dist(b, c), math.dist(a, c)]; s = sum(sides) / 2
    return 2 * math.sqrt(max(0, s * (s - sides[0]) * (s - sides[1]) * (s - sides[2]))) / max(sides)


def fuel_kg(cap_t, torches=3): return 55 * cap_t / LOBE_T + 5 * torches      # what opening a cast in the same system burns


PAIR = []                 # the bubble round two spheres 0, 4, 8... m apart, in shares: a third sphere never makes it smaller


def at_least(centers):
    """A quick lower limit for the bubble's share, to skip hopeless layouts without working them out."""
    if not PAIR: PAIR.extend(bubble([(0, 0, 0), (4.0 * n, 0, 0)], 1e-3)[0] * 0.98 for n in range(60))
    return PAIR[min(59, int(max(math.dist(a, b) for a, b in itertools.combinations(centers, 2)) / 4))]


def judge(ship, hull, sec, picks, mass_t, tol=1e-3):
    """picks: [(key, out)...] on one Section. {cap, out, ok}"""
    b = bubble([lobe(ship.anchor(sec, k), o) for k, o in picks], tol)
    cap, over = b[0] * LOBE_T, sticks_out(b, hull)
    return {"cap": cap, "over": over, "ok": over <= -SNUG and cap >= mass_t * SPARE}


def best(ship, mass_t, flips, budget=10.0, only=None, stop=lambda: False, seed=1):
    """The smallest good bubble: {section_id, picks, cap, over}, or None. flips: Torches may be switched to grow out of the hull.
    only: {section: set of free keys} where the game has said which spots are free."""
    rnd, t0, found, hulls = random.Random(seed), time.time(), None, {}
    floor = max(LOBE_T, mass_t * SPARE)
    secs = []
    for s in ship.cards:
        busy = [ship.anchor(s, k)[0] for k, t in ship.taken[s].items() if t != "Cast Torch" and ship.anchor(s, k)]
        keys = [tuple(a[:4]) for a in ship.shape[s]["spots"] if all(math.dist(a[4], b) >= FOOT for b in busy)]
        if only and s in only: keys = [k for k in keys if k in only[s]]
        if len(keys) >= 3: secs.append((s, keys))
    # not all of them, or there's no time to look closely: the one with the most room for Torches, and the two nearest the middle
    secs.sort(key=lambda x: ship.depth(x[0]))
    roomy = max(secs, key=lambda x: len(x[1]), default=None)
    secs = [roomy] + [x for x in secs if x is not roomy][:2] if roomy else []
    memo = {}

    def rate(s, picks, beat=9e9):
        k = (s, tuple(sorted(picks)))
        if k not in memo:
            pos = [ship.anchor(s, p[0])[0] for p in picks]
            if min(math.dist(a, b) for a, b in itertools.combinations(pos, 2)) < FOOT or height(*pos) < MIN_HEIGHT: memo[k] = (9e9, None)
            elif at_least([lobe(ship.anchor(s, a), o) for a, o in picks]) * LOBE_T > beat: return 9e9, None
            else:
                j = judge(ship, hulls[s][0], s, picks, mass_t, 1e-2)
                memo[k] = (j["cap"] + 4e5 * max(0, j["over"] + SNUG + 0.004) + 20 * max(0, mass_t * SPARE - j["cap"]), j)
        return memo[k]
    near = {}

    def close(s, keys, k):
        if (s, k) not in near:
            at = ship.anchor(s, k)[0]; near[s, k] = sorted(keys, key=lambda q: math.dist(at, ship.anchor(s, q)[0]))[1:16]
        return near[s, k]
    turn = 0
    while secs and time.time() - t0 < budget and not stop():
        s, keys = secs[turn % len(secs)]; turn += 1
        again = found and turn > len(secs) and rnd.random() < .5      # half the time: start from the best so far, a little changed
        if again: s = found[1]["section_id"]; keys = next(k for x, k in secs if x == s)
        if s not in hulls: hulls[s] = ship.around(s, stop)
        if stop(): break
        cur = [(k, flips and rnd.random() < .5) for k in rnd.sample(keys, 3)]; dry = 0
        # the two Torches farthest apart decide most of the bubble's size: start from two that make it about right, the third beside one
        mid = [lobe(ship.anchor(s, k), o) for k, o in cur]
        fit = [k for k in rnd.sample(keys, min(80, len(keys))) if 0.85 < at_least([mid[0], lobe(ship.anchor(s, k), cur[1][1])]) * LOBE_T / floor < 1.05]
        if fit:
            cur[1] = (rnd.choice(fit), cur[1][1]); beside = rnd.choice(cur[:2])
            cur[2] = (rnd.choice(close(s, keys, beside[0])), beside[1])
        if again: cur = list(found[1]["picks"]); cur[rnd.randrange(3)] = (rnd.choice(keys), False)
        if len({c[0] for c in cur}) < 3: continue
        val = rate(s, cur)[0]
        while dry < 18 and time.time() - t0 < budget and not stop():
            i = rnd.randrange(3); k, o = cur[i]
            if flips and rnd.random() < .2: new = (k, not o)
            elif rnd.random() < .7:
                new = (rnd.choice(close(s, keys, k)), o)
            else: new = (rnd.choice(keys), flips and rnd.random() < .5)
            if any(new[0] == c[0] for n, c in enumerate(cur) if n != i): dry += 1; continue
            t = cur[:i] + [new] + cur[i + 1:]; v = rate(s, t, val)[0]
            if v < val - 1: cur, val, dry = t, v, 0
            else: dry += 1
        j = rate(s, cur)[1]
        if j and (found is None or val < found[0]):
            j = judge(ship, hulls[s][1], s, cur, mass_t)
            if j["ok"]:
                found = (val, dict(j, section_id=s, picks=sorted(cur)))
                if j["cap"] < floor * 1.01: break      # it can't get much smaller
    return found[1] if found else None


def lobes_seen(ship, sec, keys, cap_t):
    """Which of these Torches grow out of the hull, going by the bubble the game reports: a tuple of True/False, or None when no
    mix (or more than one) comes within 2%."""
    fits = [o for o in itertools.product((False, True), repeat=len(keys))
            if abs(bubble([lobe(ship.anchor(sec, k), x) for k, x in zip(keys, o)])[0] * LOBE_T / cap_t - 1) < 0.02]
    return fits[0] if len(fits) == 1 else None
