"""Where a module goes when the game does not offer the spot the website planned. Cells are (x, level, y); turning rules as on the site."""
AXIS = {"x": (2, 1), "l": (0, 2), "y": (0, 1)}      # the two directions in a face, by the axis the face looks along
def _turn(c, n):
    (x, l, y), (tx, rot, ty) = c, n
    for _ in range(tx // 90 % 4): l, y = y, -l
    for _ in range(ty // 90 % 4): x, l = l, -x
    for _ in range(rot // 90 % 4): x, y = -y, x
    return x, l, y
def cells(box, s):
    """The cells a module of this box fills at spot s: an inside one, or (with facing) the hull cells an outside one sits on."""
    at = (s["x"], s["level"], s["y"]); L, H, W = box
    if "facing" not in s:
        n = (s.get("tip_x", 0), s.get("rotation", 0), s.get("tip_y", 0)); c = [_turn((x, l, y), n) for x in range(L) for l in range(H) for y in range(W)]
    else:
        a, b = AXIS["l" if s["facing"] in ("up", "down") else s["facing"][0]]; c = []
        for i in range(L):
            for j in range(W):
                u, v = i, j
                for _ in range(s.get("quarter_turns", 0) % 4): u, v = -v, u
                d = [0, 0, 0]; d[a], d[b] = u, v; c.append(d)
    return frozenset(tuple(p + q for p, q in zip(at, d)) for d in c)
def nearest(box, want, listed, taken=(), keep_turn=False):
    """(spot, same place?) of the listed spot closest to want, or None. An outside module stays on its side of the hull; taken = cells other
    planned modules need; keep_turn = it must point the way it was planned (engines)."""
    goal, turn = cells(box, want), ("quarter_turns",) if "facing" in want else ("rotation", "tip_x", "tip_y")
    mid = lambda c: [sum(p[k] for p in c) / len(c) for k in (0, 1, 2)]
    m, best = mid(goal), None
    for s in listed:
        if s.get("facing") != want.get("facing"): continue
        same_turn = all(s.get(k, 0) == want.get(k, 0) for k in turn)
        if keep_turn and not same_turn: continue
        c = cells(box, s)
        if c != goal and c & set(taken): continue
        k = (round(sum((p - q) ** 2 for p, q in zip(mid(c), m)), 3), c != goal, not same_turn)
        if best is None or k < best[0]: best = (k, s, c == goal)
    return best and (best[1], best[2])
