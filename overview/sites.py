"""The sites of the system you are in that your ship can cast to, as the game's cast view lists them (list_cast_targets):
ruins, belts' sites, Tallyports and so on, and also planets, moons, Lagrange points and gates.
"""
import re

SITE_IDS = 900000000       # cast targets from here on are sites; below are planets, moons, Lagrange points, stars and gates
PAGES_MAX = 10             # 60 a page
KINDS = ((r"(S\d+)?P\d+L\d+", "Lagrange point"), (r"(S\d+)?P\d+M\d+", "Moon"), (r"(S\d+)?P\d+", "Planet"), (r".* - S\d+", "Star"))


def kind_of(tid, name):
    if tid >= SITE_IDS:
        return "Site"
    return next((k for p, k in KINDS if re.fullmatch(p, name)), "Stargate")


def read(call):
    """Every cast target in this system, nearest first: [{id, name, kind, d}]. None when the game doesn't answer.
    Stars are left out (nobody wants to land there), and so is the other system your route leads to."""
    out, skip = {}, 0
    for _ in range(PAGES_MAX):
        r = call("list_cast_targets", offset=skip) if skip else call("list_cast_targets")
        got = r.get("targets")
        if not isinstance(got, list):
            return None
        for t in got:
            if t.get("kind") == "system" or t.get("distance") is None or not t.get("target_id"):
                continue
            tid, name = int(t["target_id"]), str(t.get("name") or "a site")[:60]
            kind = kind_of(tid, name)
            if kind != "Star":
                out[tid] = {"id": tid, "name": name, "kind": kind, "d": t["distance"]}
        skip += len(got)
        if not r.get("truncated") or not got:
            break
    return sorted(out.values(), key=lambda x: x["d"])


def facts(info):
    """What the star map's panel says about a site: {cls, temp, visited}."""
    b = {str(x.get("caption")): str(x.get("text") or "") for x in info.get("body") or []}
    m = re.match(r"\s*([\d,.]+)\s*K", b.get("Local Temperature", ""))
    s = b.get("Status", "").upper()
    return {"cls": b.get("Classification", "").capitalize()[:30], "temp": float(m.group(1).replace(",", "")) if m else None,
            "visited": None if not s else "UNVISITED" not in s and "VISITED" in s}
