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
        self.list, self.base = None, {}

    def rocks(self, shopping, have):
        """{family: {"strong", "tag", "title"}} for a shopping list and the hold ({ore: units}).
        What was mined since the list was made comes off it; an ore with enough mined is no longer marked."""
        if shopping is not self.list:
            self.list, self.base = shopping, dict(have)         # the list already counts what was carried then
        got = lambda ore: max(0, have.get(ore, 0) - self.base.get(ore, 0))
        found = {}                                              # family -> [(rank, tag, line)]
        for p in (shopping or {}).get("ores", []):
            full = [a for a in p["alts"] if not a.get("only")]  # alternatives that cover all of it
            left = 1 - sum(got(x["ore"]) / x["units"] for x in [p] + full if x["units"])
            if left <= 1e-9:
                continue
            ore, n = p["ore"], p["units"] * left
            use = plain(c["what"] for c in p["covers"])
            for f in self.main.get(ore, []):
                found.setdefault(f, []).append((0, f"{ore} {max(1, round(n)):,}", f"{ore}: {units(n)} still needed, for {use}"))
            for a in p["alts"]:
                for f in self.main.get(a["ore"], []):
                    what = a.get("material") or plain(a.get("only") or []) or use
                    found.setdefault(f, []).append((1, f"or {a['ore']}", f"{a['ore']}: {units(a['units'] * left)} would do instead of {ore}, for {what}"))
            for f in self.part.get(ore, []):
                found.setdefault(f, []).append((2, f"some {ore}", f"{ore}: {units(n)} still needed, for {use}. Only a small part of this rock, if any"))
        out = {}
        for f, rows in found.items():
            rows = sorted(dict.fromkeys(rows), key=lambda r: r[0])
            best = [r for r in rows if r[0] == rows[0][0]]
            out[f] = {"strong": rows[0][0] == 0, "tag": " + ".join(dict.fromkeys(r[1] for r in best[:2])) + (" …" if len(best) > 2 else ""),
                      "title": "\n".join(r[2] for r in rows)}
        return out
