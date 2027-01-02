"""Which rocks to mark in the overview: the ones holding ore the Craft shopping list still needs.

It goes by the rock's family (Mire, Pitch...), from Craft's own table of what each family holds, not by an analyzer scan.
"""
import re


def plain(whats):
    """Craft's names for what is short, shortened: "Glass Formation (as Feldspar, one type per job)" -> "Feldspar"."""
    names = list(dict.fromkeys(m.group(1) if (m := re.search(r"\(as ([^,)]+)", w)) else w for w in whats))
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


def units(n):
    n = max(1, round(n))
    return f"{n:,} unit" + ("" if n == 1 else "s")


def families(text):
    return [f.strip() for f in text.split(",")]


class Wants:
    def __init__(self, eng):
        # ore -> rock families that are mostly it / that hold a smaller part of it
        self.main = {ore: families(t) for ore, t in eng.ROCKS.items() if t != eng.POCKET}
        self.part = {ore: families(t) for ore, t in eng.PART_OF.items()}
        for ore, (some, _) in eng.LESS_IN.items():              # a fair part is worth a mark; a little is not (nearly every rock has that)
            self.part.setdefault(ore, []).extend(families(some))
        self.list, self.base, self.ores = None, {}, {}

    def rocks(self, shopping, have):
        """{family: {"strong", "tag", "title"}} for a shopping list and the hold ({ore: units}).
        What was mined since the list was made comes off it; an ore with enough mined is no longer marked."""
        if shopping is not self.list:
            self.list, self.base = shopping, dict(have)         # the list already counts what was carried then
        got = lambda ore: max(0, have.get(ore, 0) - self.base.get(ore, 0))
        ores = {}                                               # every ore that would do -> how well (0 = the one asked for)
        found = {}                                              # family -> [(rank, tag, line)]
        asked = {p["ore"]: p["units"] for p in (shopping or {}).get("ores", [])}
        for p in (shopping or {}).get("ores", []):
            also = p.get("also", [])                            # and more that do, not shown in Craft's short list
            full = [a for a in p["alts"] if not a.get("only")] + also      # alternatives that cover all of it
            # an ore that is on the list for itself only stands in for another with what is mined beyond its own share
            spare = lambda o: got(o) if o == p["ore"] else max(0, got(o) - asked.get(o, 0))
            left = 1 - sum(spare(x["ore"]) / x["units"] for x in [p] + full if x["units"])
            if left <= 1e-9:
                continue
            ore, n = p["ore"], p["units"] * left
            use = plain(c["what"] for c in p["covers"])
            ores[ore] = 0
            for a in p["alts"]:
                ores.setdefault(a["ore"], 1 if a in full and not a.get("material") else 2)
            for f in self.main.get(ore, []):
                found.setdefault(f, []).append((0, f"{ore} {max(1, round(n)):,}", f"{ore}: {units(n)} still needed, for {use}"))
            for a in p["alts"]:
                for f in self.main.get(a["ore"], []):
                    what = a.get("material") or plain(a.get("only") or []) or use
                    found.setdefault(f, []).append((1, f"or {a['ore']}", f"{a['ore']}: {units(a['units'] * left)} would do instead of {ore}, for {what}"))
            for a in also:
                ores.setdefault(a["ore"], 1)
                for f in self.main.get(a["ore"], []):
                    found.setdefault(f, []).append((1, f"or {a['ore']}", f"{a['ore']}: {units(a['units'] * left)} would do instead of {ore}, for {use}"))
            for f in self.part.get(ore, []):
                found.setdefault(f, []).append((2, f"some {ore}", f"{ore}: {units(n)} still needed, for {use}. Only a small part of this rock, if any"))
        self.ores = ores
        out = {}
        for f, rows in found.items():
            rows = sorted(dict.fromkeys(rows), key=lambda r: r[0])
            best = [r for r in rows if r[0] == rows[0][0]]
            out[f] = {"strong": rows[0][0] == 0, "tag": " + ".join(dict.fromkeys(r[1] for r in best[:2])) + (" …" if len(best) > 2 else ""),
                      "title": "\n".join(r[2] for r in rows),
                      "ores": sorted(o for o in ores if f in self.main.get(o, []) + self.part.get(o, []))}
        return out

    def to_mine(self, shopping, have):
        """{rock family: {ores}} worth mining for the list: the ores asked for and those that cover the same need in full."""
        self.rocks(shopping, have)
        out = {}
        for ore, rank in self.ores.items():
            for f in self.main.get(ore, []) if rank < 2 else []:
                out.setdefault(f, set()).add(ore)
        return out

    def match(self, name, kind, mix, crude):
        """What a remembered rock has of the wanted ores: (rank, text), or None. Its scan counts for more than its family."""
        if kind == "rift":
            return (self.ores[crude], crude) if crude in self.ores else None
        if mix:
            got = sorted(((s, o) for o, s in mix.items() if o in self.ores and s > 0), reverse=True)
            if not got:
                return None                               # a trace still shows, but behind every rock that has more of it
            return (min(self.ores[o] + (0 if s >= 0.05 else 3) for s, o in got), ", ".join(f"{o} {s:.0%}" if s >= 0.01 else f"{o} {s:.1%}" for s, o in got))
        f = name.split(" ")[-1]
        got = sorted((r, o) for o, r in self.ores.items() if f in self.main.get(o, []))
        return (got[0][0], "mostly " + " or ".join(o for _, o in got)) if got else None
