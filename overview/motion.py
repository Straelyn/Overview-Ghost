"""How fast the things on the overview move, for the Velocity, Transversal and Angular columns. The game gives only distance
and bearing (in steps of 0.1 degree), so it is worked out from where each thing was over the last few seconds.
"""
import math, re
from sigmem import _dir

KEEP_S, MIN_N, MIN_S, GAP_S = 8.0, 3, 3.0, 12.0
STEP = math.radians(0.1)
BLUR_MAX = 30.0            # m/s: where the bearing is rougher than this, a slow thing's speed stays blank
FIXED = re.compile(r"stargate|planet|moon|sun|lagrange|asteroid|rift|station|regolith", re.I)


class Motion:
    def __init__(self):
        self.key, self.t, self.was = None, 0, {}

    def observe(self, key, me, vel, objects, now):
        """Adds vel (its own speed), trans (m/s sideways to you) and ang (rad/s) to every row it can tell for. key: pilot and system."""
        if key != self.key or now - self.t > GAP_S:
            self.was = {}
        self.key, self.t, new = key, now, {}
        for o in objects:
            d = o.get("distance")
            if o.get("ghost") or o.get("scenery") or d is None or o.get("azimuth") is None or o.get("elevation") is None:
                continue
            b, u = str(o.get("ball_id")), _dir(o["azimuth"], o["elevation"])
            tr = new[b] = [x for x in self.was.get(b, ()) if now - x[0] <= KEEP_S] + [(now, [me[i] + u[i] * d for i in range(3)])]
            if FIXED.search(f"{o.get('group_name') or ''}"):
                v = [0.0, 0.0, 0.0]
            else:
                span = now - tr[0][0]
                if len(tr) < MIN_N or span < MIN_S:
                    continue
                tm = sum(t for t, _ in tr) / len(tr)
                den = sum((t - tm) ** 2 for t, _ in tr)
                p0 = tr[0][1]             # from there: a system's own coordinates are too big to multiply without losing metres
                v = [sum((t - tm) * (p[i] - p0[i]) for t, p in tr) / den for i in range(3)]
                blur = d * STEP * 1.2 / span + math.hypot(*vel) * 0.02 + 1
                if math.hypot(*v) < blur:
                    if blur > BLUR_MAX:
                        continue
                    v = [0.0, 0.0, 0.0]
            rel = [v[i] - vel[i] for i in range(3)]
            along = sum(rel[i] * u[i] for i in range(3))
            side = math.hypot(*(rel[i] - along * u[i] for i in range(3)))
            o["vel"], o["trans"], o["ang"] = round(math.hypot(*v), 1), round(side, 1), round(side / max(d, 1.0), 6)
        self.was = new
