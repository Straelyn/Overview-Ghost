"""The mining log: one line per rock Mine worked on, in mining-log.jsonl, only on this PC. And what it adds up to per kind of rock."""
import json, os, threading


class Log:
    def __init__(self, path):
        self.path, self.lock, self.rows, self.error = path, threading.Lock(), [], ""
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        self.rows.append(r) if isinstance(r, dict) and r.get("rock") else None
                    except ValueError:
                        pass                              # a line cut off by a crash: the others still count
        except OSError:
            pass

    def add(self, row):
        with self.lock:
            self.rows.append(row)
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                self.error = ""
            except OSError as e:                          # never worth stopping the mining for
                self.error = f"mining log not saved: {e}"

    def summary(self):
        """Per rock name, best first: rocks worked on, what they gave, m³ a minute at the rock, beams that hit, how often it was cut short."""
        by = {}
        with self.lock:
            for r in self.rows:
                s = by.setdefault(r["rock"], {"rock": r["rock"], "n": 0, "done": 0, "min": 0.0, "m3": 0.0, "ore": {}, "hit": 0, "miss": 0, "last": 0})
                s["n"] += 1; s["done"] += r.get("end") == "done"
                s["min"] += (r.get("secs") or 0) / 60; s["last"] = max(s["last"], r.get("t") or 0)
                for o, g in (r.get("ore") or {}).items():
                    s["ore"][o] = s["ore"].get(o, 0) + g["n"]; s["m3"] += g.get("m3") or 0
                for f in r.get("beams") or []:
                    s["hit" if f[1] else "miss"] += 1
        for s in by.values():
            s["rate"] = s["m3"] / s["min"] if s["min"] >= 0.5 else None
        return sorted(by.values(), key=lambda s: -(s["rate"] or 0))
