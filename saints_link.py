"""Connects Ghost Suite to The Saints' site: the Map, the Alchemy Lab, the Fitting Tool. Free to use and change.

One file, standard library only. It reads the game through your own gp.call and sends over https to one address. It never flies,
fires, moves items or draws anything: every command below is a reading one and needs only the "observe" permission.

    link = saints_link.Link(DATA, gp.call, who)    # DATA: your data folder. who(): (character number, name) of the pilot shown now, (0, "") without a game
                                                   # busy=: a function that says True while the pilot fights or flees; then the game is asked nothing
    link.start()                                   # its own quiet thread, one look a minute. Does nothing until the pilot pastes a key
    link.set_key(text); link.switch(True/False)    # for your settings page; info() is what the page may show (never the key)
    link.mined(row)                                # after Mine has written a line of mining-log.jsonl
    link.scanned(rock, system, summary)            # what the Material Analyzer found on a rock: your own rocks.summary(). Asks the game nothing
    link.info()["list"]                            # the pilot's shopping list from the Alchemy Lab, read again every five minutes

The key is made for this app alone: thesaintsforge.com/connect, "Ghost Suite", Allow. With it go Map reports, facts about systems,
scanned rocks with the site they were at, mining runs and the pilot's own place, ship, hold and bases (only the pilot sees those), and the Lab's shopping list comes back.
To try it out, take the Test key from the same page: every report is checked and answered, and nothing is stored.
A part that the site does not have yet answers 403, 404 or 503. That is no error: it is asked again an hour later.
"""
import base64, ctypes, hashlib, json, math, os, re, threading, time, urllib.error, urllib.request

SITE = "https://www.thesaintsforge.com"
MATERIALS = {"Metallic", "Silicate", "Carbonaceous", "Sulfide", "Volatile"}
SALVAGE = {"Debris", "Salvaged Materials", "Burnt Salvage", "Cinderwrack"}
STATES = {"PRISTINE", "SETTLED", "DEVASTATED"}
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
CYCLE8 = 1797379200                 # 2026-12-16 00:00 UTC: the site refuses anything older
LOOK_S, HERE_S, LIST_S, SHIP_S, CART_S = 60, 900, 3600, 300, 300
DAY, WEEK, PAUSE_S = 86400, 7 * 86400, 1.0             # one question a second at most: asked faster, the game stutters
OLDER_A_ROUND = 5                      # systems the pilot was in before, a round: the backlog of a new key goes out in minutes
NAMES_A_ROUND, RUNS_FULL = 20, 20      # calls for the star map a round; so many finished rocks go before the quarter of an hour is over
SCAN_S, SCAN_LEAST, SCANS_A_ROUND, SCANS_KEPT = 180, 0.05, 10, 300      # a scan goes when it has not grown for three minutes; less than a twentieth of a rock says little about it
AT_M, MOVED_M = 1_000_000, 20_000      # at a site: within 1,000 km of its middle (the next one is a million km away); looked at again after 20 km
APP, KEYS = "ghost-suite", ("ghost-suite", "test")          # the keys this file takes: its own, and the test key
KEY = re.compile(r"[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}")
NAME = re.compile(r"([A-Z0-9]{3}[|-][A-Z0-9]{3}|[A-Z0-9]\.[A-Z0-9]{3}\.[A-Z0-9]{3})")


def utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def text_ok(s, n=80):
    return isinstance(s, str) and 0 < len(s.strip()) and len(s) <= n and not re.search(r"[\x00-\x1f\x7f<>]", s)


def number(v):
    """Ids come as a number or as a string of digits."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def is_system(v):
    return 30_000_000 <= number(v) <= 39_999_999


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def rows(answer, field):
    v = answer.get(field) if isinstance(answer, dict) else None
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


# ---------- game answers -> what the site takes ----------
def composition(system_map):
    """get_system_map: the rock make-up. None when it is not all there: the site refuses shares that don't add up to 1."""
    mix = {}
    for c in rows(system_map, "composition"):
        m, f = c.get("category"), c.get("fraction")
        if m not in MATERIALS or m in mix or not isinstance(f, (int, float)) or not 0 <= f <= 1:
            return None
        mix[m] = f
    return mix if mix and abs(sum(mix.values()) - 1) <= 0.02 else None


def sites(map_info):
    """get_map_info: how many of each kind of site."""
    n = {}
    for c in rows(map_info, "celestials"):
        if c.get("kind") == "site" and text_ok(c.get("name")):
            n[c["name"]] = n.get(c["name"], 0) + 1
    return dict(sorted(n.items())[:60])


def spots(map_info):
    """get_map_info: every site and stargate by its id: (name, which one of that name, in the game's own order)."""
    n, out = {}, {}
    for c in rows(map_info, "celestials"):
        name, kind = c.get("name"), str(c.get("kind")).lower()
        if kind in ("site", "stargate") and text_ok(name, 60) and number(c.get("item_id")):
            out[number(c["item_id"])] = (kind, name, n.get(name, 0))
            n[name] = n.get(name, 0) + 1
    return out


def tag(site):
    return f"@{site['name']}#{site['n']}" if site else ""


def rocks(nearby):
    """list_nearby: one row per kind of rock with how many. Debris is left out."""
    n = {}
    for o in rows(nearby, "objects"):
        t = number(o.get("type_id"))
        if o.get("category_name") == "Asteroid" and "Debris" not in str(o.get("group_name")) and t > 0:
            n[t] = {"type_id": t, "n": n.get(t, {"n": 0})["n"] + 1}
    return [n[t] for t in sorted(n)][:100]


def facts(sysid, system_map, map_info, ids):
    """What a system is, besides its rocks: where its gates lead, its state, its star. ids: system name -> number."""
    out = []

    def add(kind, key, value=None):
        out.append({"system": sysid, "kind": kind, "key": key, **({} if value is None else {"value": value})})
    ends = set()
    for c in rows(map_info, "celestials"):
        if str(c.get("kind")).lower() == "stargate":
            to = ids.get(re.sub(r"^STARGATE \((.*)\)$", r"\1", str(c.get("name")).strip().upper()))
            if to and to != sysid:
                ends.add(to)
    for to in sorted(ends):
        add("gate", str(to))
    state = next((c.get("text") for f in ("header", "chips") for c in rows(map_info, f) if c.get("text") in STATES), None)
    if state:
        add("state", state)
    star = next((str(c.get("text")).strip() for c in rows(map_info, "body") if c.get("caption") == "Spectral Class"), "")
    if re.fullmatch(r"[A-Z][A-Za-z]{0,3}\d{0,2}", star):
        add("star", star)
    for kind, field, lo, hi in (("infestation", "infestation_index", 1, 6), ("mass", "resource_potential", 1, 5), ("crude", "crude_umbra", 0, 10)):
        v = system_map.get(field) if isinstance(system_map, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == int(v) and lo <= v <= hi:
            add(kind, kind, int(v))
    return out


def hold(cargo):
    """list_cargo: one row a type; the game lists every stack on its own."""
    n = {}
    for i in rows(cargo, "items"):
        t, q = number(i.get("type_id")), i.get("quantity")
        if t > 0 and isinstance(q, (int, float)) and q > 0:
            n[t] = n.get(t, 0) + q
    return [{"type": t, "n": round(n[t], 3)} for t in sorted(n) if round(n[t], 3) > 0][:2000]


def ship_words(section_list, module_list):
    """list_sections + list_modules: the ship as the Fitting Tool reads it. None when the game shows no ship."""
    secs = rows(section_list, "sections")
    if not secs:
        return None
    place = {number(s.get("section_id")): i for i, s in enumerate(secs)}
    joints, inside, outside, ports, lost = [], [], [], [], 0
    for me, s in enumerate(secs):
        for j in rows(s, "joints"):
            mine, theirs, other = number(j.get("connector")), number(j.get("their_connector")), place.get(number(j.get("section_id")))
            if other is not None and (me < other or (me == other and mine < theirs)):       # both Sections name the joint: keep it once
                joints.append([me, mine, other, theirs])
    for m in rows(module_list, "modules"):
        p = m.get("placement")
        at = place.get(number(p.get("section_id"))) if isinstance(p, dict) else None
        if at is None:
            lost += 1
            continue
        row = [at, number(m.get("type_id")), number(p.get("x")), number(p.get("y")), number(p.get("level"))]
        if isinstance(p.get("port"), list) and len(p["port"]) == 2:
            ports.append(row + [p["port"][1]])
        elif p.get("facing"):
            outside.append(row + [p["facing"], number(p.get("quarter_turns")), -1 if m.get("offline_reason") == "misaligned" else 1 if m.get("online") else 0])
        else:
            inside.append(row + [number(p.get(k)) for k in ("rotation", "tip_x", "tip_y")])
    return {"v": 1, "r": next((i for i, s in enumerate(secs) if s.get("root")), 0), "s": [number(s.get("type_id")) for s in secs],
            "j": joints, "i": inside, "o": outside, "p": ports, "n": lost}


def run_of(row, character):
    """One line of mining-log.jsonl as a mining run for the Alchemy Lab, or None when nothing came of it."""
    ores = {o: int(g["n"]) for o, g in (row.get("ore") or {}).items() if int(g.get("n") or 0) >= 1}
    hits = sum(1 for b in row.get("beams") or [] if b[1])
    if not ores or not hits or (row.get("secs") or 0) < 6 or row["t"] < CYCLE8:
        return None
    start = utc(row["t"])[:-1]
    kind = "rift" if all(o.startswith("Crude") for o in ores) else "salvage" if all(o in SALVAGE for o in ores) else "rock"
    return {"id": sha(f"{character}|{start}")[:12], "kind": kind, "rock": row["rock"], "start": start, "end": utc(row["t"] + row["secs"])[:-1],
            "cuts": hits, "ores": ores, "minutes": round(row["secs"] / 60, 1), "full": 0}


# ---------- the key, kept the way Windows keeps passwords: only this Windows user can read the file ----------
def _dpapi(data, lock):
    if os.name != "nt":
        return data

    class Blob(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("p", ctypes.POINTER(ctypes.c_char))]
    raw = ctypes.create_string_buffer(data, len(data))
    a, b = Blob(len(data), ctypes.cast(raw, ctypes.POINTER(ctypes.c_char))), Blob()
    f = ctypes.windll.crypt32.CryptProtectData if lock else ctypes.windll.crypt32.CryptUnprotectData
    if not f(ctypes.byref(a), None, None, None, None, 1, ctypes.byref(b)):
        raise OSError("Windows could not lock or unlock the key")
    try:
        return ctypes.string_at(b.p, b.n)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(b.p, ctypes.c_void_p))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):              # a key never follows to another address
        return None


OWN = ("names", "told", "facts", "recs", "walk")            # what is kept for each character on its own


class Off(Exception):
    """Stop this round: the site does not answer, or not yet."""


class Link:
    def __init__(self, folder, call, who, site=SITE, pause=PAUSE_S, clock=time.time, busy=lambda: False):
        self._game, self._who, self.site, self.pause, self.clock, self.me = call, who, site, pause, clock, (0, "")
        self.busy, self.walk, self.using = busy, None, ""
        self.keyfile, self.file = os.path.join(folder, "saints-key.dat"), os.path.join(folder, "saints-link.json")
        self.lock, self.wake = threading.RLock(), threading.Event()
        self.said, self.refused, self.not_yet, self.again, self.fails, self.when, self.cart = "", False, {}, 0, 0, {}, None
        self.been, self.site_at = [], (0, 0)          # (when, pilot, system, site) of the last looks; the site the rocks around were last told for
        self.lay, self.spot = (0, {}), None           # what the map of this system lists; where the ship was last: (pilot, system, position, id, what the list left out)
        self.mem = {"on": False, "runs": [], "scans": {}, "pilot": "", "others": {}, **{k: {} for k in OWN}}
        try:
            with open(self.file, encoding="utf-8") as f:
                self.mem.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.key = ""
        try:
            with open(self.keyfile, "rb") as f:
                self.key = _dpapi(f.read(), False).decode()
        except (OSError, ValueError):
            pass

    # ----- for your settings page -----
    def set_key(self, text):
        """The pilot pasted a key. An empty text forgets it."""
        text = str(text or "").strip()
        with self.lock:
            if not text:
                self.key = ""
                self._forget(False)
                try:
                    os.remove(self.keyfile)
                except OSError:
                    pass
                self._save()
                return {"note": "the Saints' site is off"}
            if not KEY.fullmatch(text) or self._about(text).get("k") != "app" or self._about(text).get("a") not in KEYS:
                return {"code": "bad_key", "message": "that is not the Ghost Suite key from thesaintsforge.com/connect"}
            if (self._about(text).get("exp") or 0) <= self.clock() * 1000:
                return {"code": "old_key", "message": "that key has run out: get a new one on thesaintsforge.com/connect"}
            with open(self.keyfile, "wb") as f:
                f.write(_dpapi(text.encode(), True))
            self.key, self.said, self.again, self.not_yet, self.when, self.cart, self.walk = text, "", 0, {}, {}, None, None
            self._forget(True)
            self._save()
        self.wake.set()
        return {"note": "connected to the Saints' site"}

    def _forget(self, on):
        """Another key can be another account, or the test key that stored nothing: everything is told anew, for every character."""
        self.mem.update(on=on, others={}, scans={}, **{k: {} for k in OWN})

    def _turn(self, pilot):
        """Two game windows, two characters: each has its own star map and its own memory of what was sent."""
        pilot, last = str(pilot), self.mem["pilot"]
        if pilot == last:
            return
        with self.lock:
            if last:
                self.mem["others"][last] = {k: self.mem[k] for k in OWN}
            if last or pilot in self.mem["others"]:
                self.mem.update(self.mem["others"].pop(pilot, None) or {k: {} for k in OWN})
            self.mem["pilot"] = pilot
        self._anew()

    def _anew(self):
        """What is read of the game starts over. What only the site sees (runs, the shopping list) keeps its time."""
        self.walk = None
        for k in ("list", "here", "ship"):
            self.when.pop(k, None)

    def switch(self, on):
        with self.lock:
            self.mem["on"], self.said = bool(on), ""
            self._save()
        self.wake.set()

    def info(self):
        a = self._about(self.key)
        return {"on": self.mem["on"], "has_key": bool(self.key), "test": a.get("a") == "test",
                "until": utc(a["exp"] / 1000)[:10] if a.get("exp") else "", "said": self.said,
                "systems_told": len(self.mem["told"]), "runs_waiting": len(self.mem["runs"]), "list": self.cart if self.key else None}

    def mined(self, row):
        """Keep a finished rock for the next round. The pilot's runs wait for a keeper's yes on the site before the tribe sees them."""
        if not self.key or not self.mem["on"]:        # not connected: nothing is read, nothing is kept
            return
        run = run_of(row, self._who()[0])
        if run:
            with self.lock:
                self.mem["runs"] = (self.mem["runs"] + [run])[-200:]
                self._save()

    def scanned(self, rock, system, s):
        """What the Material Analyzer found on one rock so far. rock: your own name for it, always the same; s: rocks.summary() of it."""
        if not self.key or not self.mem["on"] or s["analyzed"] < SCAN_LEAST:
            return
        i, amount = sha(f"{self._about(self.key).get('p')}|{rock}")[:16], s["voxels"] * s["analyzed"]
        with self.lock:
            kept = self.mem["scans"]
            old = kept.get(i, {})
            if amount <= old.get("amount", 0) * 1.01:     # nothing new, but where it is was not known yet, and now it is: told again, with that
                if "site" in old or "body" in old or not self.been or self.been[-1][2] != system or not self.been[-1][3]:
                    return
                amount = old["amount"]
            kept[i] = {"t": self.clock(), "amount": amount, "told": old.get("told", 0 if "body" in old else old.get("amount", 0)), **({"site": old["site"]} if "site" in old else {}), "body": {"id": i, "at": utc(self.clock()), "system_id": system, **{k: s[k] for k in ("name", "pieces", "analyzed", "mix", "traits")}, "voxels": round(s["voxels"])}}
            for old in sorted(kept, key=lambda k: kept[k]["t"])[:-SCANS_KEPT]:
                del kept[old]

    def build_list(self):
        """The Lab's shopping list as last read: {name, lines: [{sec, name, still, need, unit}]}, or None."""
        return self.cart

    # ----- the thread -----
    def start(self):
        threading.Thread(target=self._loop, name="saints-link", daemon=True).start()

    def _loop(self):
        while True:
            self.wake.wait(LOOK_S)
            self.wake.clear()
            try:
                self.once()
            except Exception as e:                    # the overview must go on without it
                self.said = f"{type(e).__name__}"

    def once(self):
        """One round. Everything is read first, then sent; what could not be sent goes with a later round."""
        now = self.clock()
        if not self.mem["on"] or self._about(self.key).get("k") != "app" or now < self.again or self.busy():
            return
        self.me, self.using = self._who(), self.key
        if not number(self.me[0]):
            return
        self._turn(number(self.me[0]))
        if not any(t > now for t in self.not_yet.values()):
            self.said = "up to date" if self.said == "up to date" else "reading the game"
        try:
            ship = self._ask("get_ship_state")
            here = number(ship.get("solar_system_id"))
            if not is_system(here):                   # logging in, or on the way between two systems
                return
            if self.walk or self._due("list", LIST_S, now, self.me[0]):
                self._names(now)
            site = self._place(here, ship).get("site")
            if site or self.site_at[0] != here:           # another site: look around there too, not only every quarter of an hour
                self.site_at = (here, tag(site))
            if self._due("here", HERE_S, now, self.site_at):
                self._system(here, now, True)
            else:
                self._older(now, here)
            if self._due("cart", CART_S, now):
                self.cart = (self._web("/api/buildcart") or {}).get("cart")
            self._account(now)
            n = len(self.mem["runs"])                 # every sending is a write in the site's store, and a day has only so many: the first goes at once, then together
            if n and (self._due("runs", HERE_S, now) or (n >= RUNS_FULL and self._about(self.key).get("a") == APP)):
                self.when["runs"] = (now, None)
                r = self._web("/api/quarry", {"runs": self.mem["runs"][:40]})
                if self.refused or (r is not None and not r.get("dry")):     # what the site refuses as wrong is not sent for ever
                    self.mem["runs"] = self.mem["runs"][40:]
            self._scans(now)
            self.fails, self.said = 0, self.said if self.said.startswith("part") else "up to date"
        except Off as e:
            self.said = str(e)
        finally:
            with self.lock:
                self._save()

    def _where(self, t, system):
        """The site the ship was at at that time, None when that is not sure: the look before and the look after must say the same."""
        before, after = next((b for b in reversed(self.been) if b[0] <= t), None), next((b for b in self.been if b[0] >= t), None)
        return before[3] if before and after and before[1:] == after[1:] and before[2] == system else None

    def _scans(self, now):
        with self.lock:
            for x in self.mem["scans"].values():
                if "body" in x and "site" not in x:
                    site = self._where(x["t"], x["body"]["system_id"])
                    if site:
                        x["site"] = site
            due = [(i, x) for i, x in self.mem["scans"].items() if x.get("body") and now - x["t"] >= SCAN_S][:SCANS_A_ROUND]
        for i, x in due:
            news = x["amount"] > x.get("told", 0) or "site" in x
            if news and now - x["t"] < DAY - 600 and self._web("/api/scans", {**x["body"], **({"site": x["site"]} if "site" in x else {})}) is None and not self.refused:
                return                                    # not now: they wait, for a day at most
            with self.lock:
                if self.mem["scans"].get(i) is x:         # not scanned further meanwhile
                    self.mem["scans"][i] = {k: x[k] for k in ("t", "amount", "site") if k in x}

    def _due(self, what, every, now, here=None):
        t, at = self.when.get(what, (-1e12, None))
        if now - t < every and at == here:
            return False
        self.when[what] = (now, here)
        return True

    # ----- the Map: names -----
    def _names(self, now):
        """Every system on the pilot's star map. The game gives 25 a call. Names look like ABC|123, so the rest is asked by what stands
        before the | (or - or .), only where a system is still missing, and by any letter if that was not enough. A big map takes several rounds and goes on where it stopped; once a week everything is read again."""
        names, last = self.mem["names"], self.mem["walk"]
        w = self.walk = self.walk or {"todo": [""], "asked": set(), "total": 0, "all": now - last.get("at", 0) > WEEK}
        if "held" not in w:
            w["held"] = {} if w["all"] else {int(k): n["name"].upper() for k, n in names.items()}
        held, left = w["held"], NAMES_A_ROUND
        while w["todo"] and left:
            q = w["todo"][0]
            if q in w["asked"]:
                w["todo"].pop(0)
                continue
            a = self._ask("list_known_systems", query=q, limit=25)
            if not isinstance(a.get("systems"), list):      # refused: the same question again next round
                break
            left -= 1
            w["asked"].add(w["todo"].pop(0))
            got, h = rows(a, "systems"), a.get("here") if isinstance(a.get("here"), dict) else {}
            many, here = number(a.get("total_matching")) or len(got), number(h.get("id"))
            if q == "" and len([i for i in held if i != here]) > many:      # we hold more than the map has: another Cycle, all anew
                held.clear()
                w["all"] = True
            for s in got + ([dict(h, visited=True)] if h else []):
                i, name = number(s.get("id") or s.get("solar_system_id")), str(s.get("name") or "").strip()
                if is_system(i) and name:
                    held[i], old = name.upper(), names.get(str(i), {})
                    names[str(i)] = {"name": name, "visited": bool(s.get("visited")), "sent": old.get("sent", 0) if old.get("name") == name else 0,
                                     **({} if NAME.fullmatch(name) else {"odd": 1}), **({"region": s["region"]} if text_ok(s.get("region")) else {})}
            others = [n for i, n in held.items() if i != here]              # the game leaves the pilot's own system out of its count
            if q == "":
                w["total"] = many
            if len(others) + (0 if w["all"] else last.get("short", 0)) >= w["total"]:
                w["todo"] = []
            elif many > len(got) and sum(q in n for n in others) < many:
                w["todo"] += list("|-.") if not q else [c + q for c in ALPHABET] + ([] if q[-1] in "|-." else [q + c for c in ALPHABET])
            w["short"] = max(0, w["total"] - len(others))
            if not w["todo"] and w["short"] > (0 if w["all"] else last.get("short", 0)) and "A" not in w["asked"]:
                w["todo"] = list(ALPHABET)
        if not w["todo"]:
            if w["all"]:
                self.mem["walk"] = {"at": now, "short": w["short"]}
            elif w["short"] > last.get("short", 0):         # not all found with what we knew: next time from the start
                self.mem["walk"] = {}
            self.walk = None
        new = [int(k) for k, n in names.items() if not n["sent"] and not n.get("odd")]
        for part in (new[n:n + 250] for n in range(0, len(new), 250)):
            if self._web("/api/rocks", {"detected": [self._named(i) for i in part], "at": utc(now)}) is not None:
                for i in part:
                    names[str(i)]["sent"] = 1

    def _named(self, i):
        n = self.mem["names"][str(i)]
        return {"id": i, "name": n["name"], **({"region": n["region"]} if n.get("region") else {})}

    # ----- the Map: what a system holds -----
    def _older(self, now, here):
        """Systems the pilot has been in before: a few a round, each once a week."""
        left = OLDER_A_ROUND
        for k, n in list(self.mem["names"].items()):
            if n["visited"] and not n.get("odd") and int(k) != here and now - self.mem["told"].get(k, {}).get("look", 0) > WEEK:
                if not left or self.not_yet.get("/api/rocks", 0) > self.clock():      # the site takes no more for now: they keep their turn
                    return
                left -= 1
                self._system(int(k), now, False)

    def _system(self, i, now, here):
        k = str(i)
        if self.mem["names"].get(k, {}).get("odd"):   # a name the site does not take
            return
        smap = self._ask("get_system_map", solar_system_id=i)
        minfo = self._ask("get_map_info", system=k, item_id=0)
        if here and minfo:
            self.lay = (i, spots(minfo))
        near = self._ask("list_nearby", distance=500000, category_ids=[25]) if here else {}
        if here:                                      # jumped meanwhile: nothing of this may go under the old name
            end = self._ask("get_ship_state")
            if number(end.get("solar_system_id")) != i:
                self.when.pop("here", None)
                return
            if k not in self.mem["names"]:            # a system the star map did not list yet
                self.when.pop("list", None)
                self.when.pop("here", None)           # and look at it again right after the list, not in a quarter of an hour
                return
        old, site = self.mem["told"].get(k, {}), self._still(end) if here else None
        mix, kinds, seen = composition(smap), sites(minfo), rocks(near)
        key, fresh = json.dumps([mix, kinds], sort_keys=True), now - old.get("full", 0) < DAY
        same = fresh and key == old.get("key")
        told, name = {str(x) for x in old.get("kinds", [])} if fresh else set(), lambda r: f"{r['type_id']}{tag(site)}"
        if same:                                      # within a day only a kind of rock not told yet makes a report, and it goes alone
            seen, mix, kinds = [r for r in seen if name(r) not in told], None, {}
        body = {"system": self._named(i), "at": utc(now), **({"composition": mix} if mix else {}), **({"sites": kinds} if kinds else {}), **({"rocks": seen} if seen else {}), **({"site": site} if seen and site else {})}
        new = dict(old, look=now)
        if len(body) > 2 and self._web("/api/rocks", body) is not None:
            new.update(key=key, kinds=sorted(told | {name(r) for r in seen}), full=old["full"] if same else now)
        self.mem["told"][k] = new
        f = facts(i, smap, minfo, {n["name"].upper(): int(x) for x, n in self.mem["names"].items()})
        mark = sha(json.dumps(f))
        if f and self.mem["facts"].get(k) != mark and self._web("/api/galaxy", {"at": utc(now), "facts": f[:200]}) is not None:
            self.mem["facts"][k] = mark

    def _place(self, here, ship):
        """Which site or stargate the ship is at, {} when at none. Asked only after the ship has moved. The game lists where a cast can go with how far it is,
        but leaves out what is nearer than 10 km: the one missing from the list is then the one the ship is at, unless it was missing 20 km from here too."""
        me, last, pos = self.me[0], self.spot, ship.get("position")
        if not last or last[:2] != (me, here):
            last = (me, here, None, 0, [])
        if ship.get("in_space") and isinstance(pos, list) and len(pos) == 3:
            if last[2] is None or math.dist(pos, last[2]) > MOVED_M:
                far, off = {}, 0
                while off < 300:
                    a = self._ask("list_cast_targets", offset=off)
                    if not isinstance(a.get("targets"), list):        # refused: not known, which is not "at none"
                        return self._spot(last)
                    far.update({number(t.get("target_id")): t["distance"] for t in rows(a, "targets") if isinstance(t.get("distance"), (int, float))})
                    off += 60
                    if number(a.get("count")) <= off:
                        break
                if self.lay[0] != here:
                    self.lay = (here, spots(self._ask("get_map_info", system=str(here), item_id=0)))
                lay = self.lay[1]
                near = min((i for i in far if i in lay), key=far.get, default=0)
                gone = [i for i in lay if i not in far] if far else []
                new = [i for i in gone if i not in last[4]]
                at = near if near and far[near] <= AT_M else 0
                if not at and len(new) == 1:          # missing can also mean gone, or never offered: only the game's own distance makes it sure
                    d = self._ask("get_direction", ball_id=new[0]).get("centre_distance")
                    at = new[0] if isinstance(d, (int, float)) and d <= AT_M else 0
                last = (me, here, pos, at, gone)
        self.spot = last                              # docked at a base: still where the ship was
        at = self._spot(last)
        self.been = self.been[-200:] + [(self.clock(), me, here, at.get("site"))]
        return at

    def _still(self, ship):
        """The site of the last look, None when the ship is no longer where it was then."""
        last, pos = self.spot, ship.get("position")
        if not last or not self.been or not last[2] or (ship.get("in_space") and (not isinstance(pos, list) or len(pos) != 3 or math.dist(pos, last[2]) > MOVED_M)):
            return None
        return self.been[-1][3]

    def _spot(self, last):
        kind, name, n = self.lay[1].get(last[3], ("", "", 0)) if self.lay[0] == last[1] else ("", "", 0)
        if kind == "stargate":
            to = re.sub(r"^STARGATE \((.*)\)$", r"\1", name.strip().upper())
            to = next((int(i) for i, x in self.mem["names"].items() if x["name"].upper() == to), 0)
            return {"gate": to} if to else {}
        return {"site": {"name": name, "n": n}} if kind else {}

    # ----- the pilot's own things: only he sees them. The Map, the Lab and the Fitting Tool all read them -----
    def _account(self, now):
        ship = self._ask("get_ship_state")            # read anew: the round may have waited for minutes since it began
        here = number(ship.get("solar_system_id"))
        if not is_system(here):
            return
        pilot, me, want, thing = self._about(self.key).get("p"), number(self.me[0]), {}, str(number(ship.get("ship_item_id")) or "")

        def put(what, of, kind, name, body):
            want[sha(f"{pilot}|{APP}|{what}|{of}")[:32]] = (kind, re.sub(r"[\x00-\x1f\x7f<>]", "", str(name or ""))[:80], body)
        trip = {"system": here}
        if thing:
            trip["thing"] = thing
            if number(ship.get("type_id")):
                trip["ship"] = number(ship["type_id"])
        trip.update(self._place(here, ship))
        stops = [number(w.get("solar_system_id")) for w in rows(self._ask("get_route"), "waypoints") if is_system(w.get("solar_system_id"))][:200]
        if stops:
            trip.update(to=stops[-1], stops=stops)
        put("trip", me, "trip", self.me[1], trip)
        if thing:
            c = self._ask("list_cargo")
            if isinstance(c.get("items"), list):      # an answer without a list is no empty hold
                put("hold", thing, "stock", ship.get("ship_name"), {"place": "ship", "thing": thing, "items": hold(c)})
        if self._due("ship", SHIP_S, now, thing):
            words = ship_words(self._ask("list_sections"), self._ask("list_modules")) if thing else None
            if words:
                put("ship", thing, "ship", ship.get("ship_name"), dict(words, thing=thing))
            for s in rows(self._ask("list_my_structures"), "structures"):
                t, x = number(s.get("type_id")), str(number(s.get("item_id")) or "")
                if t and x and s.get("state") != "destroyed":
                    put("structure", x, "structure", s.get("name"), {"type": t, "thing": x, **({"system": number(s["solar_system_id"])} if is_system(s.get("solar_system_id")) else {})})
        end = self._ask("get_ship_state")
        if (end.get("ship_item_id"), end.get("solar_system_id")) != (ship.get("ship_item_id"), ship.get("solar_system_id")):
            self.when.pop("ship", None)               # another ship or place meanwhile: nothing of this may go under the old one
            return
        for _ in range(2):                            # the second time only after the site told a newer number
            due = []
            for i, (kind, name, body) in want.items():
                had, h = self.mem["recs"].get(i, {}), sha(name + json.dumps(body, sort_keys=True))
                if had.get("hash") != h and (kind == "trip" or now - had.get("at", 0) >= 300 or "hash" not in had):
                    due.append((i, h, {"id": i, "kind": kind, "name": name, "body": body, "at": utc(now), **({"base": had["rev"]} if had.get("rev") else {})}))
            due = due[:20]
            if not due:
                return
            r = self._web("/api/records", {"put": [d[2] for d in due]}, keep=(409,))
            if r is None:
                return
            for i, h, _x in due:
                if i in (r.get("saved") or []) and not r.get("dry"):
                    self.mem["recs"][i] = {"rev": r["rev"], "hash": h, "at": now}
            for c in r.get("conflicts") or []:
                self.mem["recs"][c["id"]] = {"rev": c.get("rev") or 0, "at": 0}
            if not r.get("conflicts") or r.get("dry"):
                return

    # ----- the game and the site -----
    def _ask(self, cmd, **args):
        """An answer of the game, {} when it refused: a missing answer never becomes "nothing there"."""
        if self.pause:
            time.sleep(self.pause)
        self._steady()
        a = self._game(cmd, **args)
        self._steady()
        return a if isinstance(a, dict) and "code" not in a else {}

    def _steady(self):
        """Before and after every question: the same pilot, the game still there, no fight, not switched off meanwhile."""
        self._same_key()
        if self.busy():
            self._anew()
            raise Off("waiting for a quiet moment")
        i = self._who()[0]
        if i != self.me[0]:                           # another game window by now: two pilots are never mixed
            self._anew()
            raise Off("another character: starting over" if i else "waiting for the game")

    def _same_key(self):
        if not self.mem["on"] or self.key != self.using:
            raise Off("")

    def _web(self, path, body=None, keep=()):
        """The site's answer; None: refused as wrong, or this part of the site is not there yet. Raises Off when the round is over."""
        self.refused = False
        if self.not_yet.get(path, 0) > self.clock():
            return None
        self._same_key()
        req = urllib.request.Request(self.site + path, None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
                                     headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json", "User-Agent": "GhostSuite"})
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=15) as r:
                a = json.loads(r.read(1 << 20))
                self._same_key()                      # another key meanwhile: what this one was told is not noted for the new one
                return a if isinstance(a, dict) and a.get("ok") else self._later(path)
        except urllib.error.HTTPError as e:
            try:
                a = json.loads(e.read(1 << 20))
            except ValueError:
                a = None
            if e.code in keep and isinstance(a, dict):
                return a
            if e.code == 401:
                self.mem["on"] = False
                raise Off("this key no longer works: get a new one on thesaintsforge.com/connect") from None
            if e.code == 429:                         # only this part has had enough for today; the others go on
                self.not_yet[path] = (int(self.clock()) // DAY + 1) * DAY + 60
                self.said = "part of it goes on after midnight UTC"
                return None
            if e.code == 400:
                self.refused = True
                self.said = "part of a report was refused: " + str((a or {}).get("why") or (a or {}).get("error") or "")[:120]
                return None
            if e.code < 500 or e.code == 503:
                if e.code == 403 and path == "/api/rocks":      # the Map is what every key may fill: say why it does not
                    self.said = "part of it is not taken: " + str((a or {}).get("why") or "")[:120]
                return self._later(path)
            why = f"the site answered {e.code}"
        except ValueError:                            # a page instead of an answer: the site does not have this part yet
            return self._later(path)
        except OSError:
            why = "the site cannot be reached"
        self.again = self.clock() + 60 * (1, 2, 5, 10)[min(self.fails, 3)]
        self.fails += 1
        raise Off(why + ": trying again by itself")

    def _later(self, path):
        self.not_yet[path] = self.clock() + 3600

    @staticmethod
    def _about(key):
        """What a key says about itself: k kind, a app, exp end (ms), p pilot number. The site alone checks the signature."""
        try:
            b = key.split(".")[0]
            return json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
        except (ValueError, AttributeError):
            return {}

    def _save(self):
        try:
            with open(self.file + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.mem, f)
            os.replace(self.file + ".tmp", self.file)
        except OSError:
            pass
