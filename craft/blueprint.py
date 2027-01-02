"""Load a ship from the Saints Forge Fitting Tool and turn it into Ghost Protocol build steps. Only reads; builds nothing.
  py craft/blueprint.py "<share link, fit code, or file with the exported JSON>" [--name "My ship"] [--json]
  py craft/blueprint.py --plan            what the game's own Plan mode (K) holds right now (asks the game once)
Saved to blueprints/<name>.json. Link format (the site's assembly8.js encode/decode):
  s node.type  j a.connector.b.connector.degrees  m node.type.x.level.y.turnx.turny.turnz[.port]  r root  o Torches flipped out"""
import argparse, json, os, re, sys
from urllib.parse import unquote
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
with open(os.path.join(HERE, "blueprint-data.json"), encoding="utf8") as _f: DATA = json.load(_f)
SECTION_CAP, MODULE_CAP, EXTERIOR_CAP, PLAN_SECTIONS, HOLD_M3 = 32, 200, 15, 8, 352.9   # biggest single ship hold
FACING = {(0, 0): "up", (180, 0): "down", (0, 90): "x+", (0, 270): "x-", (270, 0): "y+", (90, 0): "y-"}
POD, HATCH, HOLD, LOOT_ONLY = 95323, 98838, 98308, {95778}

def parse(text):
    """link, code or JSON -> {sections: {node: type}, joins: [[a, ca, b, cb, deg]], modules: [...], root}"""
    text = text.strip()
    if text.startswith("{"):
        o = json.loads(text); b = o.get("build", o)
    else:
        code = unquote(text.split("#")[-1])
        if code.startswith("game="): raise ValueError("this link was made from a live ship and lacks the Section rotations; open it on the site and use Share there")
        if not re.match(r"^s\d+\.\d+", code): raise ValueError("no ship in this link")
        parts = {p[0]: [[int(float(n)) for n in x.split(".")] for x in p[1:].split("_") if x] for p in code.split("~") if p}
        out = {x[0] for x in parts.get("o", [])}
        b = {"sections": {n: t for n, t in parts["s"]}, "joins": parts.get("j", []), "modules": []}
        for i, m in enumerate(parts.get("m", [])):
            m = m + [0] * (8 - len(m))
            e = {"section": m[0], "type": m[1], "at": m[2:5], "turn": [v * 90 for v in m[5:8]]}
            if len(m) > 8: e["port"] = m[8]
            if i in out: e["out"] = True
            b["modules"].append(e)
        if parts.get("r"): b["root"] = parts["r"][0][0]
    secs = {int(n): int(t) for n, t in b["sections"].items()}
    if not secs: raise ValueError("no Sections in this ship")
    root = b.get("root"); root = int(root) if root is not None and int(root) in secs else min(secs)
    return {"sections": secs, "joins": [list(map(int, j)) for j in b.get("joins", [])], "modules": b.get("modules", []), "root": root}

def steps(b):
    """(Sections in build order, modules as install arguments, problems)"""
    S, M, bad = DATA["sections"], DATA["modules"], []
    sname = lambda t: S.get(str(t), {}).get("name", f"unknown Section {t}")
    for n, t in b["sections"].items():
        if str(t) not in S: bad.append(f"Section {n}: type {t} is not in our data")
    used = {}
    for a, ca, c, cb, deg in b["joins"]:
        for n, k in ((a, ca), (c, cb)):
            if n not in b["sections"]: bad.append(f"a joint names Section {n}, which is missing"); continue
            if (n, k) in used: bad.append(f"Section {n} connector {k} is used twice")
            used[n, k] = 1
            d = S.get(str(b["sections"][n]))
            if d and k not in d["connectors"]: bad.append(f"Section {n} ({d['name']}) has no connector {k}")
        if deg % 90: bad.append(f"joint {a}-{c}: {deg} degrees is not a quarter turn")
    # A planned Section cannot join another planned one (pilot, 2027-01-01): each round only joins what is already attached.
    # So start from the Section that needs the fewest rounds; the Command Pod can sit in any Section, so the start is free to choose.
    def free_on(n): return [c for c in S.get(str(b["sections"][n]), {}).get("connectors", []) if (n, c) not in used]
    def rounds(n):
        far, line = {n: 1}, [n]
        for k in line:
            for a, _, c, _, _ in b["joins"]:
                for here, there in ((a, c), (c, a)):
                    if here == k and there in b["sections"] and there not in far: far[there] = far[k] + 1; line.append(there)
        return far
    start = min([n for n in b["sections"] if free_on(n)] or [b["root"]], key=lambda n: (-len(rounds(n)), max(rounds(n).values()), n != b["root"], n))
    far = rounds(start)
    order, seen, todo = [{"node": start, "round": 1, "type_id": b["sections"][start], "name": sname(b["sections"][start]), "on": None}], {start}, [start]
    while todo:
        n = todo.pop(0)
        for a, ca, c, cb, deg in b["joins"]:
            # the joint reads the same from both sides, so the rotation needs no change when the far end comes first
            for here, hc, there, tc in ((a, ca, c, cb), (c, cb, a, ca)):
                if here == n and there not in seen and there in b["sections"]:
                    seen.add(there); todo.append(there); t = b["sections"][there]
                    order.append({"node": there, "round": far[there], "type_id": t, "name": sname(t), "on": n, "connector_id": hc, "item_connector": tc, "rotation": deg % 360})
    for n in b["sections"]:
        if n not in seen: bad.append(f"Section {n} is not joined to the rest")
    mods = []
    for m in b["modules"]:
        t, (x, lv, y), (tx, ty, tz) = int(m["type"]), m["at"], [v % 360 for v in m["turn"]]
        d = M.get(str(t))
        if not d: bad.append(f"module type {t} is not in our data"); continue
        e = {"node": int(m["section"]), "type_id": t, "name": d["name"], "x": x, "y": y, "level": lv}
        if d["mount"] == "port": e.update(facing="port", quarter_turns=0, port=m.get("port"))
        elif d["placement"] == "interior": e.update(rotation=ty, tip_x=tx, tip_y=tz)
        elif (tx, tz) in FACING: e.update(facing=FACING[tx, tz], quarter_turns=ty // 90)
        else: bad.append(f"{d['name']}: turned in a way the hull does not take"); continue
        if m.get("out"): e["torch_out"] = True
        if (d["volume"] or 0) > HOLD_M3: e["by_hand"] = True
        mods.append(e)
    ext = sum("facing" in m for m in mods)
    if len(b["sections"]) > SECTION_CAP: bad.append(f"{len(b['sections'])} Sections, the game allows {SECTION_CAP}")
    if len(mods) > MODULE_CAP: bad.append(f"{len(mods)} modules, the game allows {MODULE_CAP}")
    if ext > EXTERIOR_CAP: bad.append(f"{ext} outside modules, the game allows {EXTERIOR_CAP}")
    free = free_on(start)
    have = {m["type_id"] for m in mods}
    if POD not in have: bad.append("no Command Pod: cannot fly once it is detached")
    if HATCH not in have: bad.append("no Hatch: cannot be boarded once it is detached")
    if not any(M[str(t)]["group"] == "Power Generator" for t in have): bad.append("no generator")
    if not free: bad.append("no Section has a free connector, so nothing to hang it on your ship by")
    for t in sorted(have & LOOT_ONLY): bad.append(f"{M[str(t)]['name']} cannot be built, only looted")
    return order, mods, free, bad

def over_limit(mods, room):
    """Indexes of the outside modules that have to wait until after the cut. The Hatch stays (no boarding without it); guns wait first, then small ones.
    Inside modules never wait (pilot, 2027-01-02): with too many of them the ship is built in pieces."""
    out = [i for i, m in enumerate(mods) if "facing" in m]
    out.sort(key=lambda i: (mods[i]["type_id"] != HATCH, DATA["modules"][str(mods[i]["type_id"])]["group"] == "Weapon", -(DATA["modules"][str(mods[i]["type_id"])]["volume"] or 0), i))
    return sorted(out[max(0, room):])
def stowable(mods, wait):
    """Whether what waits fits in the new ship's own Cargo Holds."""
    return sum(DATA["modules"][str(mods[i]["type_id"])]["volume"] or 0 for i in wait) <= .9 * 349.8 * sum(m["type_id"] == HOLD for m in mods)

def show(name, b):
    order, mods, free, bad = steps(b)
    print(f"{name}: {len(order)} Sections, {len(mods)} modules ({sum('facing' in m for m in mods)} outside), {max(s['round'] for s in order)} round(s)")
    for i, s in enumerate(order, 1):
        if i == 1 or s["round"] != order[i - 2]["round"]:
            n = sum(x["round"] == s["round"] for x in order); print(f"  Round {s['round']}: {n} at once" + (f", planned {PLAN_SECTIONS} at a time" if n > PLAN_SECTIONS else ""))
        print(f"  {i:2}. Section {s['node']}: {s['name']}" + ("  <- joins your ship; free connectors " + ", ".join(map(str, free)) if s["on"] is None else
              f"  on Section {s['on']} connector {s['connector_id']}, own connector {s['item_connector']}, rotation {s['rotation']}"))
    count = {}
    for m in mods: count[m["name"], bool(m.get("by_hand"))] = count.get((m["name"], bool(m.get("by_hand"))), 0) + 1
    print("  Modules: " + ", ".join(f"{q}x {n}" + (" (too big for a hold: moved from an empty one you have, or left in the machine)" if h else "") for (n, h), q in sorted(count.items())))
    print("  Problems: " + ("; ".join(bad) if bad else "none"))
    return {"name": name, "build": {**b, "sections": {str(k): v for k, v in b["sections"].items()}}, "sections": order, "modules": mods, "free_start_connectors": free, "problems": bad}

def main():
    p = argparse.ArgumentParser(); p.add_argument("fit", nargs="?"); p.add_argument("--name"); p.add_argument("--json", action="store_true"); p.add_argument("--plan", action="store_true")
    a = p.parse_args()
    if a.plan:
        sys.path.insert(0, ROOT); from gp import call
        r = call("get_build_plan")
        if "entries" not in r: sys.exit(f"the game did not answer: {r.get('message', r)}")
        for e in r["entries"]: print({k: e.get(k) for k in ("entry_id", "type_name", "anchor", "connector_id", "item_connector", "rotation", "state")})
        print(f"{len(r['entries'])} planned, {len(r['builders'])} builders"); return
    if not a.fit: p.error("give a link, a code or a file")
    text = open(a.fit, encoding="utf8").read() if len(a.fit) < 250 and os.path.isfile(a.fit) else a.fit
    try: o = show(a.name or "Fit from the site", parse(text))
    except (ValueError, KeyError, IndexError, TypeError) as e: sys.exit(f"Cannot read this fit: {e}")
    f = os.path.join(ROOT, "blueprints", re.sub(r"[^\w-]+", "-", o["name"]).strip("-").lower() + ".json")
    os.makedirs(os.path.dirname(f), exist_ok=True); json.dump(o, open(f, "w", encoding="utf8"), indent=1); print("  Saved:", f)
    if a.json: print(json.dumps(o, indent=1))
if __name__ == "__main__": main()
