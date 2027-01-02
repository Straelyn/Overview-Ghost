"""The picture on the Shipyard page: where your Sections are, and where the new ones go. Same sums as the builder (shipgeo); never asks the game."""
import itertools, math
import shipgeo as G
FLAT, _mesh = 0.03, {}      # corners this close to a face's plane (m) belong to it

def _faces(v):
    out = {}
    for a, b, c in itertools.combinations(range(len(v)), 3):
        u, w = [v[b][k] - v[a][k] for k in range(3)], [v[c][k] - v[a][k] for k in range(3)]
        n = (u[1]*w[2] - u[2]*w[1], u[2]*w[0] - u[0]*w[2], u[0]*w[1] - u[1]*w[0]); L = math.sqrt(sum(x*x for x in n))
        if L < 1e-3: continue
        n = [x / L for x in n]; d = [sum(p*q for p, q in zip(x, n)) for x in v]; o = d[a]
        for s in (1, -1):
            if all(s * (x - o) <= FLAT for x in d): out.setdefault(tuple(i for i, x in enumerate(d) if abs(x - o) <= FLAT), [s * x for x in n])
    return {f: n for f, n in out.items() if not any(set(f) < set(g) for g in out)}

def _box(t):
    """A stand-in for a Section without a shape on file: a box around its connectors."""
    p = [j["at"] for j in G.S[str(t)]["joints"].values()] or [(0, 0, 0)]; lo, hi = [min(-3, *(x[k] for x in p), 0) for k in range(3)], [max(3, *(x[k] for x in p), 0) for k in range(3)]
    return [list(c) for c in itertools.product(*zip(lo, hi))]

def mesh(t):
    """{"tri": [x, y, z, nx, ny, nz, ...], "line": [x, y, z, ...]} of one Section type, from the game's own coarse shapes."""
    if t not in _mesh:
        tri, line = [], []
        for v in [h["v"] for h in G.S[str(t)]["hulls"]] or [_box(t)]:
            for f, n in _faces(v).items():
                m = [sum(v[i][k] for i in f) / len(f) for k in range(3)]; u = [v[f[0]][k] - m[k] for k in range(3)]; w = (n[1]*u[2] - n[2]*u[1], n[2]*u[0] - n[0]*u[2], n[0]*u[1] - n[1]*u[0])
                on = lambda i, x: sum((v[i][k] - m[k]) * x[k] for k in range(3)); o = sorted(f, key=lambda i: math.atan2(on(i, w), on(i, u)))
                for i, j in zip(o[1:], o[2:]):
                    for c in (o[0], i, j): tri += [round(x, 2) for x in v[c]] + [round(x, 3) for x in n]
                for i, j in zip(o, o[1:] + o[:1]): line += [round(x, 2) for x in (*v[i], *v[j])]
        _mesh[t] = {"tri": tri, "line": line}
    return _mesh[t]

def scene(own, turns, P, place, nodes):
    """own = list_sections' Sections (of the ship you are aboard), turns = {"id-id": degrees}, P = the plan of the piece, place = where it hangs,
    nodes = {node: section id} attached so far. Every Section with its place, and what state it is in:
    own / on (new, attached) / now (the next to go on) / next (made in the same round) / later."""
    own = {s["section_id"]: s for s in own if str(s["type_id"]) in G.S}; types = {i: s["type_id"] for i, s in own.items()}; joins, unsure = {}, set()
    for i, s in own.items():
        for j in s["joints"]:
            a, b = i, j["section_id"]; k = f"{min(a, b)}-{max(a, b)}"
            if b in own and k not in joins:
                if k not in turns: unsure |= {a, b}
                joins[k] = [a, j["connector"], b, j["their_connector"], turns.get(k, 0)]
    root = next((i for i, s in own.items() if s["root"]), None); at = G.layout(types, list(joins.values()), root) if root else {}
    nodes = {int(n): i for n, i in nodes.items() if i in at}; S = sorted(P["sections"], key=lambda s: s["round"]); first = next((s for s in S if s["node"] not in nodes), None); news = {i: n for n, i in nodes.items()}
    out = [{"id": str(i), "node": news.get(i), "t": types[i], "name": s["name"], "kind": s["type_name"], "state": "on" if i in news else "own", "at": p} for i, s in own.items() if (p := at.get(i))]
    done = {n: (at[i], own[i]["name"]) for n, i in nodes.items()}; alone = not (place and place["section_id"] in at); todo = [s for s in S if s["node"] not in nodes]
    if alone: out, done, unsure = [], {}, set()      # another ship, or this piece hangs on nothing yet: show the piece by itself
    for s in todo + todo if not alone else S + S:      # twice: one may be listed before the one it hangs on
        if s["node"] in done: continue
        if s["on"] is None:
            if alone: done[s["node"]] = (((0.0, 0.0, 0.0), (0, 0, 0, 1)), s["name"]); join = None
            else: a, c, k, g, where = at[place["section_id"]], place["connector_id"], place["item_connector"], place["rotation"], own[place["section_id"]]; t = where["type_id"]; join = (a, t, c, k, g, where["name"])
        elif s["on"] in done: a, name = done[s["on"]]; t = P["build"]["sections"][str(s["on"])]; join = (a, t, s["connector_id"], s["item_connector"], s["rotation"], name)
        else: continue
        row = {"id": f"n{s['node']}", "node": s["node"], "t": s["type_id"], "name": s["name"], "kind": s["name"], "state": "now" if s is first else "next" if first and s["round"] == first["round"] else "later"}
        if join:
            a, t, c, k, g, name = join; pj = G.joint(t, c); done[s["node"]] = (G.mate(a, pj, G.joint(s["type_id"], k), g), s["name"])
            row.update(joint=G.add(G.rot(G.mat(a[1]), pj["at"]), a[0]), on=name, on_new=s["on"] is not None, connector=c, own_connector=k, turn=g)
        out.append({**row, "at": done[s["node"]][0]})
    r = lambda p: [[round(x, 3) for x in p[0]], [round(x, 6) for x in p[1]]]
    return {"sections": [{**x, "at": r(x["at"]), **({"joint": [round(v, 2) for v in x["joint"]]} if "joint" in x else {})} for x in out], "mesh": {str(x["t"]): mesh(x["t"]) for x in out}, "alone": alone,
            "unsure": sorted(own[i]["name"] for i in unsure)}
