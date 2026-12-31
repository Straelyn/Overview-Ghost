"""Can a fitted weapon point at something? The game's own rule (frontier/skillshot): a turret turns all the way round, but tilts only between a
lowest and a highest angle above the hull it stands on; Ghost Protocol's fire_weapon doesn't check it. Pure sums, nothing here talks to the game.

Ship frame: x left, y up, z ahead, the root Section's own. list_modules gives a facing in the frame of the weapon's Section, and nothing says
how that Section is rolled at its joint. So every roll counts, less those that would turn the boosters away from aft, and a weapon is only held
when it can't reach whichever is true."""
import math
import torchfit as tf

LOWEST = {"Cutting Laser": 0.0}      # sysBonePitchMin in its turret file, 0 when the file has none
OTHERS = -15.0                       # the lowest any gun in the game files goes
SLACK = 1.0                          # one that fires already keeps on until it is this far below, so it doesn't flicker at the edge
AFT = -0.9
SIDES = (("to your left", "to your right"), ("above you", "below you"), ("ahead of you", "behind you"))


def _facing(ship, q, m):
    p = m.get("placement") or {}
    a = ship.anchor(p.get("section_id"), (p.get("x"), p.get("y"), p.get("level"), p.get("facing"))) if p.get("facing") else None
    return tf.turned(tf.matrix(q), a[1]) if a else None


def _norm(v):
    n = math.hypot(*v) or 1.0
    return tuple(x / n for x in v)


def mounts(sections, modules):
    """{module id: the directions its base may point, in the ship's frame}. A weapon it can't place is left out: that one is never held."""
    ship = tf.Ship(sections)
    root = next((i for i, s in ship.cards.items() if s.get("root")), None)
    if root is None:
        return {}
    on = {}
    for m in modules:
        on.setdefault((m.get("placement") or {}).get("section_id"), []).append(m)
    turns, todo, out = {root: [(0.0, 0.0, 0.0, 1.0)]}, [root], {}
    for sec in todo:
        for j in ship.cards[sec].get("joints") or []:
            kid = j["section_id"]
            if kid in turns or kid not in ship.cards:
                continue
            a, b = ship.shape[sec]["joints"].get(str(j["connector"])), ship.shape[kid]["joints"].get(str(j["their_connector"]))
            if not a or not b:
                continue
            some = {}
            for q in turns[sec]:
                for f in tf.FLIPS:
                    k = tf.qmul(tf.qmul(tf.qmul(q, a[1]), f), tf.conj(b[1]))
                    some.setdefault(tuple(round(v, 1) for r in tf.matrix(k) for v in r), k)
            push = [m for m in on.get(kid, []) if "booster" in (m.get("type_name") or "").lower()]
            aft = [k for k in some.values() if push and all((_facing(ship, k, m) or (0, 0, 0))[2] < AFT for m in push)]
            turns[kid] = aft or list(some.values()); todo.append(kid)
    for sec, qs in turns.items():
        for m in on.get(sec, []):
            f = [_facing(ship, q, m) for q in qs]
            if f and all(f):
                out[m["module_id"]] = [_norm(v) for v in f]
    return out


def reaches(ways, name, to, firing=False):
    """ways: what mounts says for this weapon, None when unknown. to: where the target is, in the ship's frame. When in doubt, yes."""
    if not ways or not to:
        return True
    to = _norm(to)
    tilt = max(math.degrees(math.asin(max(-1.0, min(1.0, sum(a * b for a, b in zip(w, to)))))) for w in ways)
    return tilt >= LOWEST.get(name, OTHERS) - (SLACK if firing else 0.0)


def in_ship(d):
    """get_direction's reply as a direction in the ship's frame, None when it doesn't say."""
    s = d.get("ship_frame") or d
    v = [s.get(k) for k in ("ahead", "right", "up")]
    return None if any(not isinstance(x, (int, float)) for x in v) else (-v[1], v[2], v[0])


def better(ways):
    """Where the target should be for these weapons, in words. "" when that isn't sure."""
    if not ways or any(not w or len(w) != 1 for w in ways):
        return ""
    s = [sum(w[0][i] for w in ways) for i in range(3)]
    i = max(range(3), key=lambda k: abs(s[k]))
    return SIDES[i][s[i] < 0] if abs(s[i]) > 0.3 else ""
