"""The sites of the system you are in that your ship can cast to, as the game's cast view lists them (list_cast_targets):
ruins, belts' sites, Tallyports and so on, and also planets, moons, Lagrange points and gates.
"""
import json
import os
import re
import time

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
    """What the star map's panel says about a site: {cls, temp}. It also says VISITED, but that
    stays for good once you have been there, so visits are kept in Visits instead."""
    b = {str(x.get("caption")): str(x.get("text") or "") for x in info.get("body") or []}
    m = re.match(r"\s*([\d,.]+)\s*K", b.get("Local Temperature", ""))
    return {"cls": b.get("Classification", "").capitalize()[:30], "temp": float(m.group(1).replace(",", "")) if m else None}


NEAR_M = 1e6              # this close to a site counts as being there (a cast lands a few km out)
VISIT_S = 24 * 3600       # ... and it counts for this long


class Visits:
    """When each pilot was last at a site: {pilot: {site id: time}}. Kept on this PC, forgotten after a day."""
    def __init__(self, path):
        self.path, self.d = path, {}
        try:
            with open(path, encoding="utf-8") as f:
                self.d = {str(p): {str(i): float(t) for i, t in v.items()} for p, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.d = {}

    def mark(self, pilot, rows, now=None):
        """Note the sites you are at, out of the rows just read."""
        now = now or time.time()
        at = {str(r["id"]): now for r in rows if r["kind"] == "Site" and r["d"] < NEAR_M}
        if not at or not pilot:
            return
        keep = {p: {i: t for i, t in v.items() if now - t < VISIT_S} for p, v in self.d.items()}
        keep[pilot] = dict(keep.get(pilot, {}), **at)
        self.d = {p: v for p, v in keep.items() if v}
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.d, f)
        os.replace(self.path + ".tmp", self.path)

    def when(self, pilot, tid, now=None):
        """When this pilot was last there, or None when that is over a day ago."""
        t = self.d.get(pilot, {}).get(str(tid))
        return t if t and (now or time.time()) - t < VISIT_S else None
