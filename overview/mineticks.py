"""The mining ticker: what comes off the rocks and rifts, line by line, like the damage lists.

Three sources, none of which costs the game an extra read:
- the game's own log, where it writes "You mined 3 units of ..." (one line per laser cycle; rifts, and rocks whose ore goes straight aboard)
- new ore piles the overview sees while your lasers are on a rock: how much is in one shows only once it is aboard
- the hold, which the mining log reads anyway while you mine: the exact units that came aboard
"""
import collections, threading, time
from handmine import ORES

KEEP = 100                # lines the page gets
NEAR_M = 15000            # piles farther than this are not yours
LATE_S = 8                # the look at your beams comes every 5 s: piles from just before it still count
SAME_S = 20               # a rise of the hold this close to log lines for the same ore is the same ore
RATE_S = 300              # units a minute go by the last five minutes...
LIVE_S = 60               # ... and are shown only while something still comes in


class Ticks:
    def __init__(self):
        self.lock, self.by = threading.Lock(), {}

    def _of(self, pid):
        return self.by.setdefault(pid, {"rows": collections.deque(maxlen=3000), "seq": 0, "sys": None, "seen": set(), "new": {}})

    def _add(self, s, **row):
        s["rows"].append(row); s["seq"] += 1

    def sight(self, pid, sysid, piles, cutting, now=None):
        """The ore piles around, from one read of the overview. cutting: this character's lasers are on a rock."""
        now = now or time.time()
        piles = {str(o["ball_id"]): o["type_name"] for o in piles if o.get("type_name") in ORES and (o.get("distance") or 0) <= NEAR_M}
        with self.lock:
            s = self._of(pid)
            if s["sys"] != sysid:                         # what lies here already is not yours
                s.update(sys=sysid, seen=set(piles), new={}); return
            s["new"] = {b: x for b, x in s["new"].items() if now - x[0] <= LATE_S}
            s["new"].update((b, (now, o)) for b, o in piles.items() if b not in s["seen"])
            s["seen"].update(piles)
            if cutting and s["new"]:
                for ore, n in collections.Counter(o for _, o in s["new"].values()).items():
                    self._add(s, t=now, ore=ore, n=n, how="cut")
                s["new"] = {}

    def aboard(self, pid, ore, n, now=None):
        """The hold holds this much more of it."""
        with self.lock:
            self._add(self._of(pid), t=now or time.time(), ore=ore, n=n, how="aboard")

    def clear(self, pid):
        with self.lock:
            s = self._of(pid); s["rows"].clear(); s["seq"] += 1

    def view(self, pid, log=(), log_id="", now=None):
        """{id, rows: newest first, ore: [{ore, n, min}], sum}. log: the game log's own lines [{t, ore, n}]."""
        now = now or time.time()
        with self.lock:
            s = self._of(pid); mine, seq = list(s["rows"]), s["seq"]
        at = {}
        for r in log: at.setdefault(r["ore"], []).append(r["t"])
        rows = [dict(r, how="log") for r in log] + [r for r in mine if r["how"] == "cut" or not any(-SAME_S <= r["t"] - t <= SAME_S for t in at.get(r["ore"], ()))]
        rows.sort(key=lambda r: r["t"]); per, out = {}, []
        for r in rows:
            o = per.setdefault(r["ore"], {"ore": r["ore"], "n": 0, "piles": 0, "got": []})
            if r["how"] == "cut": o["piles"] += r["n"]
            else: o["n"] += r["n"]; o["got"].append((r["t"], r["n"]))
            out.append({"at": time.strftime("%H:%M:%S", time.gmtime(r["t"])), "ore": r["ore"], "n": round(r["n"], 1), "how": r["how"], "sum": round(o["n"], 1)})
        for o in per.values():
            got = [(t, n) for t, n in o.pop("got") if now - t <= RATE_S]
            first = min((t for t, _ in got), default=now)
            o["min"] = round(sum(n for _, n in got) / max(1, (now - first) / 60), 1) if got and now - got[-1][0] <= LIVE_S else None
            o["n"] = round(o["n"], 1)
        ore = sorted(per.values(), key=lambda o: (-o["n"], -o["piles"]))
        live = any(o["min"] is not None for o in ore)
        return {"id": f"{log_id}:{seq}:{len(log)}" + (f":{now // 10:.0f}" if live else ""), "rows": out[::-1][:KEEP], "ore": ore, "sum": round(sum(o["n"] for o in ore), 1), "piles": sum(o["piles"] for o in ore)}
