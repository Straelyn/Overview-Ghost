"""The ship building bot, planning half. It only reads: nothing is planned, printed or moved in the game.
  py craft/shipbot.py "<Fitting Tool share link, code or JSON file>" [--name "My ship"]
Says where the new ship hangs on yours, the rounds, the modules, what has to be made and what you are short of."""
import argparse, itertools, json, os, re, sys
import blueprint as B, shipgeo as G
from engine import Engine
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODS, JOINTS, ALL_WAYS, WAYS = B.DATA["modules"], os.path.join(ROOT, "ship-joints.json"), 3, 64
class CantPlan(Exception): "why there is no plan"

def read(call, cmd, key, **a):
    r = call(cmd, **a)
    if key not in r: raise CantPlan(f"the game did not answer {cmd}: {str(r.get('message', r))[:200]}")
    return r

def my_ship(call):
    """(sections as listed, root id, joins without turns)"""
    r = read(call, "list_sections", "sections"); secs = {s["section_id"]: s for s in r["sections"]}; joins = {}
    for s in r["sections"]:
        for j in s["joints"]: joins[tuple(sorted((s["section_id"], j["section_id"])))] = (s["section_id"], j["connector"], j["section_id"], j["their_connector"])
    return r, secs, next(i for i, s in secs.items() if s["root"]), list(joins.values())

def around(types, joins, turns, key, sid):
    """Seen from Section sid at the origin: every place each other Section can be in, for joints whose turn is not known. {id: [Shape]}"""
    ways, line, prev = {sid: [((0.0, 0.0, 0.0), (0, 0, 0, 1))]}, [sid], {sid: None}
    for n in line:
        for j in joins:
            a, ca, c, cb = j
            for h, hc, o, oc in ((a, ca, c, cb), (c, cb, a, ca)):
                if h != n or o in ways: continue
                t = turns.get(key(j)); new = []
                for p in ways[n]:
                    for g in G.TURNS if t is None else (t,): new.append(G.mate(p, G.joint(types[n], hc), G.joint(types[o], oc), g))
                seen = {}
                for p in new: seen.setdefault(tuple(round(v, 1) for v in (*p[0], *(abs(x) for x in p[1]))), p)
                ways[o] = list(seen.values())[:WAYS]; line.append(o)
    return {o: [G.Shape(types[o], p) for p in w] for o, w in ways.items()}

def find_places(b, order, secs, root, joins, joints=JOINTS):
    """Every way to hang the new ship on a free connector without touching ours, best first. Joints with an unknown turn are tried all four ways
    and a place only counts if it is clear in every one."""
    turns = {}
    if os.path.isfile(joints):
        with open(joints, encoding="utf8") as f: turns = json.load(f)
    types = {i: s["type_id"] for i, s in secs.items()}; key = lambda j: f"{min(j[0], j[2])}-{max(j[0], j[2])}"
    unknown = [j for j in joins if key(j) not in turns]; ours = []
    exact = len(unknown) <= ALL_WAYS
    for g in itertools.product(G.TURNS, repeat=len(unknown)) if exact else ():
        t = {**turns, **{key(j): d for j, d in zip(unknown, g)}}
        pl = G.layout(types, [[*j, t[key(j)]] for j in joins], root); sh = {i: G.Shape(types[i], pl[i]) for i in pl}
        if not any(sh[x].hits(sh[y]) for x, y in itertools.combinations(sh, 2)): ours.append((pl, sh))
    if exact and not ours:      # what is on file is not about this ship any more: go without it
        turns, unknown, exact = {}, joins, False
    depth, line = {root: 0}, [root]
    for n in line:
        for a, _, c, _ in joins:
            for h, o in ((a, c), (c, a)):
                if h == n and o not in depth: depth[o] = depth[n] + 1; line.append(o)
    start, used = order[0]["node"], {(n, k) for a, ca, c, cb, _ in b["joins"] for n, k in ((a, ca), (c, cb))}
    own = [int(c) for c in G.S[str(b["sections"][start])]["joints"] if (start, int(c)) not in used]; out = []
    for sid, s in secs.items():
        about = None if exact else around(types, joins, turns, key, sid)
        for c in s["free_connectors"]:
            pj = G.joint(s["type_id"], c)
            for k in own:
                cj = G.joint(b["sections"][start], k)
                if pj["kind"] != cj["kind"]: continue
                for g in G.TURNS:
                    bad, gap, up = 0.0, 1e9, 1
                    for pl, sh in ours if exact else [({sid: ((0.0, 0.0, 0.0), (0, 0, 0, 1))}, about)]:
                        new = G.layout(b["sections"], b["joins"], start, G.mate(pl[sid], pj, cj, g)); ns = {n: G.Shape(b["sections"][n], p) for n, p in new.items()}
                        for i, y in sh.items():
                            ys = [y] if exact else y; hit = sum(any(x.hits(q) for x in ns.values()) for q in ys) / len(ys); bad = max(bad, hit)
                            if bad == 1: break
                            if not hit: gap = min([gap] + [x.gap(q) for n, x in ns.items() for q in ys if (n, i) != (start, sid)])
                        if exact and bad: bad = 1.0; break
                        up = min(up, G.mat(new[start][1])[1][1])
                    if bad < 1: out.append({"section_id": sid, "on": s["name"], "connector_id": c, "item_connector": k, "rotation": g, "gap_m": round(float(gap), 1) if gap < 1e9 else 0.0, "upright": bool(up > .9), "depth": depth[sid], "risk": round(bad, 2)})
    out.sort(key=lambda p: (p["risk"], -min(p["gap_m"], 6), not p["upright"], p["depth"], -p["gap_m"]))     # 6 m of air is plenty; then upright, then close to the root
    return out, unknown, ""

def read_fit(text):
    """(fit, Sections in order, modules, problems) without asking the game. Raises CantPlan."""
    try: b = B.parse(text); order, mods, free, bad = B.steps(b)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise CantPlan(str(e) if str(e).startswith(("this link", "no ship", "no Sections")) else "can't read a ship from that. Use Share in the Fitting Tool and paste the whole link")
    if any("is not in our data" in x or "missing" in x or "no connector" in x or "not joined" in x for x in bad): raise CantPlan("this fit cannot be built: " + "; ".join(bad))
    if not free: raise CantPlan("no Section of this fit has a free connector, so there is nothing to hang it on your ship by")
    return b, order, mods, bad

def make_plan(call, text, name, E=None, joints=JOINTS, leave=()):
    """Everything about building this fit on the ship you are aboard. Only reads. Raises CantPlan."""
    b, order, mods, bad = read_fit(text)
    head, secs, root, joins = my_ship(call); ext = sum("facing" in m for m in mods); stop, warn, caps, later = [], [], [], []
    for x in bad:
        if "only looted" not in x: (warn if x.startswith(("no Command Pod", "no Hatch", "no generator")) else stop).append(x)
    strange = [s["name"] for s in secs.values() if str(s["type_id"]) not in G.S]
    if strange: raise CantPlan("your ship has Sections this app doesn't know yet: " + ", ".join(strange))
    for what, now, add, cap in (("Sections", len(secs), len(order), B.SECTION_CAP), ("modules", head["interior_modules"] + head["exterior_modules"], len(mods), B.MODULE_CAP), ("outside modules", head["exterior_modules"], ext, head.get("exterior_limit") or B.EXTERIOR_CAP)):
        if what == "outside modules" and now + add > cap and now < cap and any(m["type_id"] == 98308 for m in mods): later = B.over_limit(mods, cap - now); add -= len(later)
        caps.append([what, now, add, cap])
        if now + add > cap: stop.append(f"{now + add} {what} while joined, the game allows {cap}" + ("; the new ship has no Cargo Hold to store the rest in" if what == "outside modules" else ""))
    places, unknown, why = find_places(b, order, secs, root, joins, joints)
    mass = sum(G.S[str(t)]["mass_kg"] for t in b["sections"].values()) / 1000 + sum(MODS[str(m["type_id"])]["mass_kg"] or 0 for m in mods) / 1000
    fits = [p for p in places if secs[p["section_id"]]["load_t"] is None or secs[p["section_id"]]["load_t"] + mass <= secs[p["section_id"]]["limit_t"]]
    place = fits[0] if fits else None
    if not place: stop.append(why or ("no free connector has room for it" if not places else "every place with room is too weak for its weight"))
    elif place["risk"]: warn.append("the game doesn't say how your Sections are turned, so the place for the new ship is a good guess. It takes the next best one if the game says it doesn't fit")
    if E is None:
        E = Engine(call, lambda m: None, skip=leave)
        if not E.load(): raise CantPlan("no printers or Assemblers on this ship")
    want, have, queue, makes, cant, hand = {}, {}, [], [], [], {m["name"] for m in mods if m.get("by_hand")}
    for x in order + mods: want[x["name"]] = want.get(x["name"], 0) + 1
    for i in read(call, "list_cargo", "items")["items"]: have[i["type_name"]] = have.get(i["type_name"], 0) + i["quantity"]
    for n, q in want.items():
        got, facs = int(min(q, have.get(n, 0))), []
        if q > got:
            try: r = E.find_target(n); queue.append((r, q - got)); facs = [f for f in E.REC[r]["facs"] if f in E.FAC]
            except ValueError:
                if any(s["name"] == n for s in order): stop.append(f"nothing on this ship makes {n}")
                else: cant.append(n)
        makes.append({"name": n, "n": q, "have": got, "facs": facs, "hold": n in hand})
    P = E.plan_queue(queue); secsum, runs = {}, {}
    for it in P["items"]:
        for s in it["steps"]: runs[s["rid"]] = runs.get(s["rid"], 0) + s["runs"]
    for r, n in runs.items():
        f = next((f for f in E.REC[r]["facs"] if f in E.FAC), None)
        if f: secsum[f] = secsum.get(f, 0) + n * (E.REC[r].get("run_seconds") or 0) / len(E.FAC[f])
    sh = P["shopping"]; short = {it["name"]: [m["what"] for m in it["missing"]] for it in P["items"] if it["missing"]}
    return {"name": name, "build": {**b, "sections": {str(k): v for k, v in b["sections"].items()}}, "place": place, "others": fits[1:200], "sections": order, "modules": mods,
            "queue": [[E.out_name(r), r, q] for r, q in queue], "shopping": sh, "short": short, "stop": stop, "cant": cant, "warn": warn, "caps": caps, "later": later, "mass_t": round(mass), "places": len(fits), "unknown": len(unknown),
            "makes": makes, "parts": [[E.REC[r]["name"], n] for r, n in sorted(runs.items(), key=lambda t: -t[1]) if not any(r == q for q, _ in queue)],
            "minutes": round(max(secsum.values()) / 60) if secsum else 0, "busiest": max(secsum, key=secsum.get) if secsum else None}

def ore_lines(sh):
    for o in sh["ores"]:
        yield f"{o['units']:,} {o['ore']} from {o['rocks']}" + ("; or instead " + ", ".join(f"about {x['units']:,} {x['ore']}" for x in o["alts"]) if o["alts"] else "")
    for c in sh["cant"]: yield f"{c['what']} x{c['short']:,.0f}: get it elsewhere"

def main():
    sys.path.insert(0, ROOT); import gp
    ap = argparse.ArgumentParser(); ap.add_argument("fit"); ap.add_argument("--name", default="Fit from the site"); ap.add_argument("--leave", type=int, nargs="*", default=[], help="module ids of machines to leave alone"); a = ap.parse_args(); text = a.fit
    if len(a.fit) < 250 and os.path.isfile(a.fit):
        with open(a.fit, encoding="utf8") as f: text = f.read()
    try: p = make_plan(gp.full, text, a.name, leave=a.leave)
    except CantPlan as e: sys.exit(str(e))
    print(f"=== {p['name']}: {len(p['sections'])} Sections, {len(p['modules'])} modules, {max(s['round'] for s in p['sections'])} rounds ===")
    for what, now, add, cap in p["caps"]: print(f"  {what}: {now} + {add} = {now + add} of {cap}" + ("" if now + add <= cap else "  TOO MANY"))
    if p["later"]: print("  stored in the new ship's own hold and fitted after the cut: " + ", ".join(p["modules"][i]["name"] for i in p["later"]))
    if p["place"]: q = p["place"]; print(f"  hangs on {q['on']} connector {q['connector_id']}, by its own connector {q['item_connector']}, rotation {q['rotation']}: {q['gap_m']} m clear{', upright' if q['upright'] else ''}{', a guess' if q['risk'] else ''}; {p['places']} places fit; about {p['mass_t']:,} t")
    for s in p["sections"]: print(f"  round {s['round']}: {s['name']}")
    for m in p["makes"]: print(f"  {m['n']} x {m['name']}" + (f" ({m['have']} aboard)" if m["have"] else "") + ("  on " + " or ".join(m["facs"]) if m["facs"] else ""))
    print("parts: " + ", ".join(f"{n} x {r}" for r, n in p["parts"]) + f"\nmachine time: at least {p['minutes']} minutes ({p['busiest']})\nshort of: " + ("; ".join(ore_lines(p["shopping"])) or "nothing"))
    print("in the way: " + ("; ".join(p["stop"] + [f"nothing here makes {n}" for n in p["cant"]]) or "nothing") + ("\nmind: " + "; ".join(p["warn"]) if p["warn"] else ""))
    f = os.path.join(ROOT, "blueprints", re.sub(r"[^\w-]+", "-", a.name).strip("-").lower() + ".plan.json")
    with open(f, "w", encoding="utf8") as h: json.dump(p, h, indent=1)
    print("saved:", f)
if __name__ == "__main__": main()
