"""The assemblies of a system: parked ones (nobody aboard) the overview has shown, each with the spot it was last seen at. The game only
lists what is near you, so the rest is memory. Kept in assemblies.json, only on this PC."""
import json, math, os, threading, time
from sigmem import thing

SAVE_S = 60
KEEP_S = 30 * 86400
NEAR_M = 20000             # this close to its spot, one that isn't on the overview is gone
MISSES = 3                 # after this many looks in a row
MAX_ROWS = 200


def parked(o):
    return o.get("type_name") == "Assembly" and bool(o.get("item_id")) and not o.get("ghost")


class Book:
    def __init__(self, path):
        self.path, self.lock, self.spots, self.live, self.miss, self.error, self.saved_t = path, threading.RLock(), {}, set(), {}, "", 0
        try:
            with open(path, encoding="utf-8") as f:
                for i, e in json.load(f)["spots"].items():
                    self.spots[str(i)] = {"sys": int(e["sys"]), "name": str(e["name"]), "owner": str(e.get("owner") or ""), "own": bool(e.get("own")),
                                          "pos": [float(v) for v in e["pos"]], "off": float(e.get("off") or 0), "seen": float(e["seen"])}
        except FileNotFoundError:
            pass
        except Exception:                                 # unreadable: set it aside instead of saving over it
            self.spots = {}
            try:
                os.replace(path, path + time.strftime(".broken-%Y%m%d-%H%M%S"))
            except OSError:
                pass

    def _save(self, now):
        self.spots = {i: e for i, e in self.spots.items() if now - e["seen"] < KEEP_S}
        self.saved_t = now
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"v": 1, "spots": self.spots}, f, ensure_ascii=False)
            os.replace(self.path + ".tmp", self.path)
            self.error = ""
        except OSError as e:
            self.error = f"assembly spots not saved: {e}"

    def observe(self, ship, objects, complete, now):
        """One pass of the overview. complete: the game listed everything near you, so what is missing is gone."""
        me, sysid = ship.get("position"), ship.get("solar_system_id")
        if not me or not sysid:
            return
        with self.lock:
            change, self.live = False, set()
            for o in objects:
                if not parked(o):
                    continue
                i = str(o["item_id"]); self.live.add(i); self.miss.pop(i, None)
                if o.get("pilot_name") or o.get("pilot_id") or not o.get("empty"):      # somebody flies it: no telling where it will be
                    change = self.spots.pop(i, None) is not None or change
                    continue
                t = thing(o, me)
                if not t:
                    continue
                e, new = self.spots.get(i), {"sys": sysid, "name": t["name"], "owner": str(o.get("owner_name") or "")[:60], "own": bool(o.get("own_tribe"))}
                if not e or e["sys"] != sysid or math.dist(e["pos"], t["pos"]) > 1000 + 2 * (e["off"] + t["off"]):
                    e = self.spots[i] = dict(new, pos=t["pos"], off=t["off"]); change = True
                elif t["off"] <= e["off"]:                # the closest look gives the best spot
                    e.update(pos=t["pos"], off=t["off"])
                e.update(new, seen=now)
            change = self.spots.pop(str(ship.get("ship_item_id")), None) is not None or change      # the one you fly
            for i, e in list(self.spots.items()):
                if complete and e["sys"] == sysid and i not in self.live and math.dist(e["pos"], me) < NEAR_M:
                    self.miss[i] = self.miss.get(i, 0) + 1
                    if self.miss[i] >= MISSES:
                        del self.spots[i], self.miss[i]; change = True
            if change or self.live and now - self.saved_t > SAVE_S:
                self._save(now)

    def rows(self, sysid):
        with self.lock:
            out = [dict(e, id="asm:" + i, live=i in self.live) for i, e in self.spots.items() if e["sys"] == sysid]
        return sorted(out, key=lambda r: -r["seen"])[:MAX_ROWS]

    def get(self, eid):
        with self.lock:
            e = self.spots.get(eid[4:])
            return dict(e, id=eid) if e else None

    def forget(self, eid):
        with self.lock:
            if self.spots.pop(eid[4:], None):
                self._save(time.time())
