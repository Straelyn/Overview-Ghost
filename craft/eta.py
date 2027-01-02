"""How long the build queue still takes with the facilities this ship has: the plan's remaining jobs are handed out to them the way
the engine does it (engine.start_steps and engine.ahead), in a simulation that never talks to the game."""
import math

START_S = 6       # setting up one job takes about this long, one at a time (10 s before the engine stopped looking at the facilities after every start)
COLLECT_S = 4     # and so does collecting one
MOST = 6000       # jobs at most: past this the queue is too long to be worth working out


def fair(n, secs, others):
    """Runs for one idle facility out of n, so that it and the others that can make it (seconds each is still busy) are done together.
    Was: split over the idle ones only, so the first printer that came free got 1,000 Girders and the other three stood still."""
    if secs <= 0: return -(-n // (sum(w <= 0 for w in others) + 1))      # no run time known: over the idle ones
    wait, end = sorted(others), n * secs      # alone it takes this long
    for k, w in enumerate(wait, 1):
        if w >= end: break
        end = (n * secs + sum(wait[:k])) / (k + 1)
    return max(1, min(n, math.ceil(end / max(secs, .1) - 1e-6)))


def simulate(items, facs, busy, batch=10, min_job=45, lend=10):
    """items: in queue order, [{steps: [{runs, secs, facs: {kind: runs per job}, depth, takes: [(names, per run)], gives: {name: per run}, final}],
    coming: [(seconds, {name: amount})], waits: indexes of earlier items it must not be mixed with, uses_own: earlier items that take its product,
    until: seconds its own running jobs still need}]. facs: {kind: [module]}, busy: {module: seconds}.
    Returns [seconds until that item is made], or raises ValueError when no facility here can make a step."""
    free, hand, left = {m: busy.get(m, 0) for ms in facs.values() for m in ms}, 0.0, []
    for it in items:
        st = [dict(s, todo=s["runs"], began=0) for s in it["steps"] if s["runs"] > 0]
        for s in st:
            if not any(facs.get(f) for f in s["facs"]): raise ValueError(f"needs a working {' or '.join(s['facs'])}")
        made = {}
        for s in st:
            for n, q in s["gives"].items(): made[n] = made.get(n, 0) + q * s["runs"]
        for _, got in it["coming"]:
            for n, q in got.items(): made[n] = made.get(n, 0) + q
        for s in st:      # what the hold covers of each input: whatever the plan's own jobs don't make
            s["lots"] = [(names, per, sum(made.get(n, 0) for n in names)) for names, per in s["takes"] if per > 0]
            s["lots"] = [(names, per, new, max(0.0, per * s["runs"] - new)) for names, per, new in s["lots"] if new > 0]
        left.append({"steps": sorted(st, key=lambda s: -s["depth"]), "come": sorted(it["coming"], key=lambda c: c[0]), "got": {}, "end": it.get("until", 0), "it": it, "jobs": []})

    def can(x, s):
        """Runs of s that what is here by now covers."""
        n = s["todo"]
        for names, per, new, held in s["lots"]:
            got = sum(x["got"].get(k, 0) for k in names)
            if got < new - 1e-6: n = min(n, int((held + got) / per + 1e-6) - s["began"])
        return n

    done, t, count = [None] * len(items), 0.0, 0
    while True:
        for x in left:
            for c in [c for c in x["come"] if c[0] <= t]:
                x["come"].remove(c)
                for n, q in c[1].items(): x["got"][n] = x["got"].get(n, 0) + q
        for n, x in enumerate(left):
            if done[n] is None and not x["come"] and not any(s["todo"] for s in x["steps"]) and x["end"] <= t:
                done[n] = x["end"]
        at = next((n for n, d in enumerate(done) if d is None), None)
        if at is None: return [max(done[:n + 1]) for n in range(len(done))]
        kept = {}
        for n in range(at, len(left)):
            x = left[n]
            if done[n] is not None: continue
            if n > at and any(b >= at for b in x["it"]["waits"]): break
            for s in x["steps"]:
                if s["todo"] < 1 or n > at and s.get("final") and any(b >= at for b in x["it"]["uses_own"]): continue
                k = can(x, s)
                if k < 1 or s["gives"] and not s.get("refine") and k < min(batch, s["todo"], max(s["facs"].values())) and any(c[0] > t for c in x["come"]): continue
                idle = []
                for f, mx in s["facs"].items():
                    for m in facs.get(f, []):
                        if free[m] > t: continue
                        if n > at and m in kept: mx2 = min(mx, int(kept[m] / max(s["secs"], .1)))
                        else: mx2 = mx
                        if mx2 >= 1: idle.append((m in kept and n > at, m, mx2))
                idle.sort(key=lambda i: i[0])
                while k > 0 and idle:
                    _, m, mx = idle.pop(0)
                    q = max(1, min(mx, k, max(math.ceil(min_job / max(s["secs"], .1)), fair(k, s["secs"], [0] * len(idle) + [free[o] - t for f in s["facs"] for o in facs.get(f, []) if o != m and free[o] > t]))))
                    hand = max(hand, t) + START_S; end = hand + q * s["secs"] + COLLECT_S
                    free[m] = end; k -= q; s["todo"] -= q; s["began"] += q; x["end"] = max(x["end"], end); count += 1
                    x["come"].append((end, {a: b * q for a, b in s["gives"].items()}))
                    if count > MOST: raise ValueError("too long to work out")
            if n == at:      # one facility for each step still waiting stays free for this item, lent out until its parts are in
                first = min((c[0] for c in x["come"] if c[0] > t), default=t)
                for s in x["steps"]:
                    m = next((m for f in s["facs"] for m in facs.get(f, []) if s["todo"] > 0 and free[m] <= t and m not in kept), None)
                    if m is not None: kept[m] = first - t - lend
        nxt = [c for x in left for c, _ in x["come"] if c > t] + [f for f in free.values() if f > t] + [x["end"] for x in left if x["end"] > t]
        if not nxt: raise ValueError("nothing left to wait for")
        t = min(nxt)


def machines(E, jobs, ends, now):
    """(facs, busy) as simulate() wants them, and what the running jobs bring: {queue index: [(seconds, {name: amount})]} and the same for jobs of nobody."""
    shut = {j["module_id"] for j in jobs if (j.get("job") or {}).get("state") == "paused" or j.get("online") is False} | set(E.OFF) | set(E.far) | set(E.skip)
    facs = {f: ok for f, ms in E.FAC.items() for ok in [[m for m in ms if m not in shut]] if ok}
    busy, owned, loose = {}, {}, []
    for j in jobs:
        m, job = j["module_id"], j.get("job")
        if not job or m in shut or m in E.far_job: continue
        end = ends.get((m, job.get("job_id")))
        s = 0.0 if job.get("state") == "ready" else max(0.0, end - now if end else job.get("seconds_left") or 0)
        busy[m] = s + COLLECT_S; got = {}
        for x in job.get("makes") or []: got[x["type_name"]] = got.get(x["type_name"], 0) + x["quantity"]
        n = next((n for n, p in list(E.progs.items()) if m in p["jobs"]), None)
        loose.append((busy[m], got)) if n is None else owned.setdefault(n, []).append((busy[m], got))
    return facs, busy, owned, loose


def step(E, rid, runs, depth, final):
    r = E.REC[rid]
    return {"runs": runs, "secs": r.get("run_seconds") or 0, "facs": dict(r["facs"]), "depth": depth, "refine": r["kind"] == "refine", "final": final,
            "takes": [([i["name"]] if i.get("type_id") else [t["type_name"] for t in i.get("qualifying_types", [])], i["per_run"]) for i in r["inputs_per_run"]],
            "gives": {o["name"]: o["per_run"] for o in r["outputs_per_run"]}}


def from_engine(E, items, jobs, ends, now):
    """The engine's plan (items: with their steps as the Plan tab shows them) and the facilities, as simulate() wants them.
    Returns (indexes of the items it covers, their simulate() rows, facs, busy)."""
    facs, busy, owned, loose = machines(E, jobs, ends, now)
    at = [n for n, it in enumerate(items) if it.get("rid") is not None and not it.get("open") and not it.get("cant") and not it.get("finished")]
    rows = []
    for k, n in enumerate(at):
        it = items[n]; steps = [step(E, s["rid"], math.ceil(s["total"] - s["done"] - s["running"] - 1e-6), s["depth"], s["rid"] == it["rid"]) for s in it["steps"]]
        T, needs = E.out_name(it["rid"]), E.uses(it["rid"])
        before = [(b, items[a]["rid"]) for b, a in enumerate(at[:k])]
        mine = owned.get(n, [])
        rows.append({"steps": steps, "coming": mine + (loose if k == 0 else []), "until": max((c[0] for c in mine), default=0),
                     "waits": [b for b, r in before if E.out_name(r) == T or E.out_name(r) in needs], "uses_own": [b for b, r in before if T in E.uses(r)]})
    return at, rows, facs, busy
