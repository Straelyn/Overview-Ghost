"""Where the stars are, and where the ship is between them.

stars.bin: the star map's systems, one record each: id (uint32) and x, y, z in light-years (float32), in the axes
get_ship_state uses. Open space between the stars has no position on the map, but the game still says how far each
known system is from there (to 0.1 LY), and enough of those distances give the spot.
"""
import math, os, struct, sys

RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
LY = 9.4607304725808e15        # metres
MISFIT_LY = 0.5                # distances that disagree with the map by more than this: don't trust the answer
_at = {}


def star(sysid):
    """[x, y, z] of a system in light-years, or None when the map doesn't have it (open space, for one)."""
    if not _at:
        with open(os.path.join(RES, "stars.bin"), "rb") as f:
            _at.update((i, (x, y, z)) for i, x, y, z in struct.iter_unpack("<Ifff", f.read()))
    return _at.get(int(sysid or 0))


def _solve3(a, b):
    """a * x = b for a 3x3 matrix, or None when it has no single answer."""
    m = [list(a[i]) + [b[i]] for i in range(3)]
    for c in range(3):
        p = max(range(c, 3), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-6:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(3):
            if r != c:
                k = m[r][c] / m[c][c]
                m[r] = [m[r][j] - k * m[c][j] for j in range(4)]
    return [m[i][3] / m[i][i] for i in range(3)]


def locate(systems):
    """The spot that fits the distances of list_known_systems, or None when they don't pin one down."""
    pts = [(star(s.get("id")), s.get("distance_ly")) for s in systems or []]
    pts = [(p, float(d)) for p, d in pts if p and d is not None]
    if len(pts) < 5:                                # four can still leave two spots
        return None
    mid = [sum(p[k] for p, _ in pts) / len(pts) for k in range(3)]
    best = None
    # a poor first guess can settle on a mirror image, so start from a few places and keep the best fit
    for off in ((0, 0, 0), (60, 0, 0), (-60, 0, 0), (0, 60, 0), (0, -60, 0), (0, 0, 60), (0, 0, -60)):
        at = [mid[k] + off[k] for k in range(3)]
        for _ in range(100):
            a, b = [[0.0] * 3 for _ in range(3)], [0.0] * 3
            for p, d in pts:
                v = [at[k] - p[k] for k in range(3)]
                n = math.hypot(*v) or 1e-9
                u = [c / n for c in v]
                for i in range(3):
                    b[i] += u[i] * (d - n)
                    for j in range(3):
                        a[i][j] += u[i] * u[j]
            step = _solve3(a, b)
            if not step:
                break
            at = [at[k] + step[k] for k in range(3)]
            if math.hypot(*step) < 1e-6:
                break
        rms = math.sqrt(sum((math.dist(at, p) - d) ** 2 for p, d in pts) / len(pts))
        if best is None or rms < best[0]:
            best = (rms, at)
    return best[1] if best[0] <= MISFIT_LY else None
