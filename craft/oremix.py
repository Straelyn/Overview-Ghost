"""The least ore to mine that covers every material still short, all of it together: one unit of ore gives all its materials at once."""
import math


def least(give, hard):
    """Exact answer, in parts of units: give = {ore: {material: share of the whole need one unit gives}}, hard = {ore: what a unit costs}.
    Simplex on the mirrored problem, which needs no starting guess. Every material must come from some ore in give."""
    ores, mats = sorted(give), sorted({m for g in give.values() for m in g}); n, k = len(mats), len(ores)
    T = [[give[o].get(m, 0.0) for m in mats] + [float(i == j) for j in range(k)] + [float(hard[o])] for i, o in enumerate(ores)]
    base, goal = [n + i for i in range(k)], [-1.0] * n + [0.0] * (k + 1)
    for _ in range(5000):
        c = next((j for j in range(n + k) if goal[j] < -1e-9), None)
        if c is None: break
        rows = [(T[i][-1] / T[i][c], base[i], i) for i in range(k) if T[i][c] > 1e-13]
        if not rows: break
        r = min(rows)[2]; p = T[r][c]; T[r] = [v / p for v in T[r]]; base[r] = c
        for row in [T[i] for i in range(k) if i != r] + [goal]:
            f = row[c]
            if f:
                for j, v in enumerate(T[r]): row[j] -= f * v
    return {o: goal[n + i] for i, o in enumerate(ores) if goal[n + i] > 1e-9}


def whole(x, give, hard, per):
    """Rounded up to whole refining runs, without a run that rounding made needless."""
    u = {o: math.ceil(q / per[o] - 1e-6) * per[o] for o, q in x.items()}; mats = {m for g in give.values() for m in g}
    for m in mats:      # never short, whatever the arithmetic left behind
        lack = 1 - sum(q * give[o].get(m, 0) for o, q in u.items())
        if lack > 1e-9:
            o = max((o for o in give if give[o].get(m)), key=lambda o: (o in u, give[o][m] / hard[o])); u[o] = u.get(o, 0) + math.ceil(lack / (give[o][m] * per[o])) * per[o]
    for o in sorted(u, key=lambda o: -hard[o] * per[o]):
        if all(sum((q - (per[o] if a == o else 0)) * give[a].get(m, 0) for a, q in u.items()) >= 1 - 1e-9 for m in mats): u[o] -= per[o]
    return {o: q for o, q in u.items() if q > 0}


def mix(need, gives, hard, per, slack=1.1, few=3):
    """{ore: units} for need = {material: amount}, gives = {ore: {material: amount per unit}}. One kind of ore fewer is worth
    up to a tenth more digging (or a few units): every kind is another rock to find."""
    give = {o: {m: y / need[m] for m, y in g.items() if m in need and y > 0} for o, g in gives.items()}; give = {o: g for o, g in give.items() if g}
    cost = lambda u: sum(hard[o] * q for o, q in u.items())
    def solve(ores):
        g = {o: give[o] for o in ores}
        return whole(least(g, hard), g, hard, per) if {m for x in g.values() for m in x} == set(need) else None
    best = solve(give) if need else {}
    top = cost(best) * slack + few; tried = set()
    while True:
        o = min((o for o in best if o not in tried), key=lambda o: hard[o] * best[o], default=None)
        if o is None: return best
        tried.add(o); u = solve([a for a in give if a != o and (a in best or a not in tried)])
        if u and len(u) < len(best) and cost(u) <= top: best = u
