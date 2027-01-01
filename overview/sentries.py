"""Your deployed sentries, wherever they are. The game lists them with their solar system but not their spot (list_my_structures,
2027-01-01), so the spot of each is remembered whenever the overview shows it. Kept in sentries.json, only on this PC.
"""
import json, os, re, threading, time
from sigmem import thing

LOOK_S = 60                # the game is asked this often (0.25 s each time)...
SOON_S = 8                 # ...and sooner when one was just put out or picked up
SAVE_S = 60
KEEP_S = 60 * 86400        # a spot nobody's list has shown for this long is dropped


def is_sentry(o):
    return bool(re.search(r"sentry|turret", str(o.get("type_name") or ""), re.I))


class Book:
    def __init__(self, path):
        self.path, self.lock, self.spots, self.error, self.saved_t = path, threading.RLock(), {}, "", 0      # spots: item id -> where it was last seen
        self.by = {}                                      # client pid -> {"t": when asked, "rows": its sentries, "near": ids on the overview now}
        try:
            with open(path, encoding="utf-8") as f:
                for i, e in json.load(f)["spots"].items():
                    self.spots[str(i)] = {"sys": int(e["sys"]), "sys_name": str(e.get("sys_name") or ""), "pos": [float(v) for v in e["pos"]],
                                          "off": float(e.get("off") or 0), "site": str(e.get("site") or ""), "seen": float(e["seen"])}
        except FileNotFoundError:
            pass
        except Exception:                                 # unreadable: set it aside instead of saving over it
            self.spots = {}
            try:
                os.replace(path, path + time.strftime(".broken-%Y%m%d-%H%M%S"))
            except OSError:
                pass

    def _of(self, pid):
        return self.by.setdefault(pid, {"t": -1e9, "rows": [], "near": set()})

    def _save(self, now):
        self.spots = {i: e for i, e in self.spots.items() if now - e["seen"] < KEEP_S}
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"v": 1, "spots": self.spots}, f, ensure_ascii=False)
            os.replace(self.path + ".tmp", self.path)
            self.error = ""
        except OSError as e:
            self.error = f"sentry spots not saved: {e}"
        self.saved_t = now

    def observe(self, pid, ship, objects, now, ask, sys_name=None):
        """One pass of the overview. ask(): the game's list of your structures. Marks the ones that are yours, and returns them."""
        me, sysid = ship.get("position"), ship.get("solar_system_id")
        seen = {str(o["item_id"]): o for o in objects if o.get("item_id") and is_sentry(o)}
        with self.lock:
            b = self._of(pid)
            mine = {r["item"] for r in b["rows"]}
            b["changed"] = b.get("changed") or bool((set(seen) - b.get("others", set()) - mine) or (b["near"] - set(seen)))
            due = now - b["t"] >= (SOON_S if b["changed"] else LOOK_S)
        if due:
            r = ask()
            with self.lock:
                b.update(t=now, changed=False)
                if isinstance(r.get("structures"), list):      # no answer: what we knew still stands
                    b["rows"] = [{"item": str(x["item_id"]), "type": str(x.get("type_name") or "Sentry"), "name": str(x.get("name") or ""), "sys": x.get("solar_system_id"),
                                  "state": x.get("state") if x.get("state") not in (None, "unspecified") else ""} for x in r["structures"] if is_sentry(x)]
                    mine = {x["item"] for x in b["rows"]}
                    b["others"] = set(seen) - mine            # someone else's: no reason to ask again
        with self.lock:
            b["near"], new, got = set(seen) & mine, False, []
            for i in b["near"]:
                o = seen[i]; o["own_tribe"] = o["mine"] = True
                got.append(o)
                t = thing(o, me) if me and sysid else None
                if not t:
                    continue
                e = self.spots.get(i)
                if not e or e["sys"] != sysid or max(abs(a - c) for a, c in zip(e["pos"], t["pos"])) > 2000 + e["off"] + t["off"]:
                    e = self.spots[i] = {"sys": sysid, "sys_name": "", "pos": t["pos"], "off": t["off"], "site": "", "seen": now}; new = True
                elif t["off"] <= e["off"]:                    # the closest look gives the best spot
                    e.update(pos=t["pos"], off=t["off"])
                e.update(seen=now, sys_name=sys_name or e["sys_name"])
            if new or b["near"] and now - self.saved_t > SAVE_S:
                self._save(now)
            return got

    def lacks_site(self, pid):
        with self.lock:
            return any(not self.spots[i]["site"] for i in self._of(pid)["near"] if i in self.spots)

    def at_site(self, pid, name, now):
        with self.lock:
            for i in self._of(pid)["near"]:
                if i in self.spots and not self.spots[i]["site"]:
                    self.spots[i]["site"] = str(name)[:60]; self.saved_t = min(self.saved_t, now - SAVE_S - 1)

    def rows(self, pid, names=None):
        """For the page: every sentry of this character. pos is None while its spot isn't known."""
        out = []
        with self.lock:
            b = self._of(pid)
            for r in b["rows"]:
                e = self.spots.get(r["item"])
                e = e if e and e["sys"] == r["sys"] else None      # picked up and put out in another system since
                out.append({"id": "sentry:" + r["item"], "name": r["name"] or r["type"], "type": r["type"], "sys": r["sys"], "state": r["state"], "live": r["item"] in b["near"],
                            "sys_name": (names or {}).get(r["sys"]) or (e or {}).get("sys_name") or "", "pos": e and e["pos"], "site": e["site"] if e else "", "seen": e and e["seen"]})
        return out

    def get(self, pid, eid):
        return next((r for r in self.rows(pid) if r["id"] == eid), None)
