"""What the ship on the Shipyard page still takes: all of it, and piece by piece. Worked out from the last look at the hold,
so the game is never asked anything for it."""
import eta


def left(pieces, records, holds, no=()):
    """What is still to be attached and fitted: ([Section names], [module names]) in building order. pieces = the plan of each piece
    (or of the whole ship), records = how far each one is, holds False = no Cargo Holds are made, no = names the pilot ignores."""
    secs, mods = [], []
    for p, S in zip(pieces, records):
        nodes, fitted = S.get("nodes") or {}, set(S.get("fitted") or []); cant = set(p.get("cant") or [])
        if not S.get("detached"): secs += [s["name"] for s in sorted(p["sections"], key=lambda s: s["round"]) if str(s["node"]) not in nodes]
        if not S.get("joined"): mods += [m["name"] for i, m in enumerate(p["modules"]) if i not in fitted and m["name"] not in cant and m["name"] not in no and (holds or not m.get("by_hand"))]
    return secs, mods


ATTACH_S, FIT_S = 60, 20      # attaching a Section, fitting a module


def rounds(pieces, records, holds, no=()):
    """What is still to be made, in the order it is built: [(piece, round or "modules", [names])]."""
    out = []
    for k, (p, S) in enumerate(zip(pieces, records)):
        secs = [s for s in p["sections"] if str(s["node"]) not in (S.get("nodes") or {})] if not S.get("detached") else []
        out += [(k, r, [s["name"] for s in secs if s["round"] == r]) for r in sorted({s["round"] for s in secs})]
        mods = left([p], [S], holds, no)[1]
        if mods: out.append((k, "modules", mods))
    return out


def times(c, J, jobs, ends, now, rows, goals, limits):
    """Seconds from now until each of rounds() is done: {"rounds": [[piece, round, seconds]], "items": [[piece, round, name, seconds]], "short": not all of the material is there}.
    None when this ship can't make one of the parts or it is too much to work out."""
    c.unit_m3, c._job_lost = (lambda *a: None), dict(c._job_lost)
    pend = c.pending_of(J, ready=True); have = {}
    facs, busy, owned, loose = eta.machines(c, jobs, ends, now); coming = loose + [x for v in owned.values() for x in v]
    items, of, lots, short = [], [], None, False
    try:
        for n, (_, r, names) in enumerate(rows):
            begin = len(items)
            for name in dict.fromkeys(names):
                rid = c.find_target(name); k = names.count(name)
                if name not in have: have[name] = c.hold.get(name, 0) + pend.get(name, 0)
                made = min(k, int(have[name] + 1e-6)); have[name] -= made; steps = []
                if k > made:
                    c.goal = (c.out_name(rid), goals(name)); st, missing, lots = c.plan(c.hold, pend, rid, k - made, lots); short = short or bool(missing)
                    steps = [eta.step(c, rr, runs, d, rr == rid) for d, rr, runs in c.merge_steps(st)]
                items.append({"steps": steps, "coming": coming if not items else [], "until": 0, "waits": list(range(begin)), "uses_own": []}); of.append((n, name))
        took = eta.simulate(items, facs, busy, *limits)
    except ValueError: return None
    out, each, hand = [], [], 0
    for n, (k, r, names) in enumerate(rows):
        for t, (o, name) in zip(took, of):      # by hand: what came before it, and this one
            if o == n: hand += names.count(name) * (FIT_S if r == "modules" else ATTACH_S); each.append([k, r, name, round(t + hand)])
        out.append([k, r, round(max(t for t, (o, _) in zip(took, of) if o == n) + hand)])
    return {"rounds": out, "items": each, "short": short}


def work_out(c, J, rows, count, goals=lambda n: {}):
    """c = an engine to count with (Engine.counter), J = {machine: job}, rows = rounds(), count = how many pieces.
    {"ores", "cant", "pieces": [{"ores", "cant", "sections": ores of just its Sections}], "items": [[piece, round, name, ores, cant]]}: each after what the ones before it use up.
    None: this ship can't make one of them, so there is nothing to go by."""
    c.unit_m3, c._job_lost = (lambda *a: None), dict(c._job_lost)      # the first would ask the game, the second belongs to the build
    pend = c.pending_of(J, ready=True); have = {n: c.hold.get(n, 0) + pend.get(n, 0) for _, _, names in rows for n in names}
    def open_(names):      # what is made already, or being made, needs nothing any more
        out = []
        for n in names:
            if have[n] >= 1: have[n] -= 1
            else: out.append(n)
        return out
    todo = [(k, r, open_(names)) for k, r, names in rows]; lots = None
    try: rid = {n: c.find_target(n) for *_, names in todo for n in names}
    except ValueError: return None
    lack = []      # (piece, round, name, what is missing for it)
    for k, r, names in todo:
        for n in dict.fromkeys(names):
            c.goal = (c.out_name(rid[n]), goals(n)); _, missing, lots = c.plan(c.hold, pend, rid[n], names.count(n), lots); lack.append((k, r, n, missing))
    def brief(missing, total=None):
        sh = c.shopping(missing, c.items, only=total and set(total)) if missing else {"ores": [], "cant": []}; ores = [{k: o[k] for k in ("ore", "units", "rocks", "note")} for o in sh["ores"]]
        for o in ores: o["units"] = min(o["units"], (total or {}).get(o["ore"], o["units"]))      # rounding up
        return {"ores": ores, "cant": sh["cant"]}
    of = lambda ok: [m for k, r, _, missing in lack if ok(k, r) for m in missing]
    out = brief(of(lambda k, r: True)); total = {o["ore"]: o["units"] for o in out["ores"]}
    out["pieces"] = [{**brief(of(lambda k, r: k == p), total), "sections": brief(of(lambda k, r: k == p and r != "modules"), total)["ores"]} for p in range(count)]
    out["items"] = [[k, r, n, [[o["ore"], o["units"]] for o in b["ores"]], [x["what"] for x in b["cant"]]] for k, r, n, missing in lack for b in [brief(missing, total)]]
    return out
