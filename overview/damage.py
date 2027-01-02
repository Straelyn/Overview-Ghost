"""Damage in and out, read from the game's own combat log (Documents\\Frontier\\logs\\Gamelogs), one file per login.

The log names each enemy but gives no id, so several enemies with one name share a running total.
Hits are told apart by the color the game writes them in, so other game languages work too.
"""
import calendar, collections, json, os, re, threading, time

KEEP = 100                # hits kept per list
LOOK_S = 3                # look for a newer log this often (a relog starts one)
OUT, IN = "0xff00ffff", "0xffcc0000"
HIT = re.compile(r"^\[ [\d.]+ ([\d:]+) \] \(combat\) <color=(0x\w+)><b>([\d.,\s]+)</b>.*?<b><color=0xffffffff>(.*?)</b>(.*)$")
MINED = re.compile(r"^\[ ([\d.]+ [\d:]+) \] \(mining\) \D*?([\d.,]+) (?:\D* )?units? of (.+?)\s*$")
FILE = re.compile(r"^\d{8}_\d{6}_\d+\.txt$")


def documents():
    """The Documents folder, wherever Windows (or OneDrive) keeps it."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])
    except OSError:
        return os.path.join(os.path.expanduser("~"), "Documents")


def who(raw):
    """'Some Pilot [Hull][TAG](Hull)' -> ('Some Pilot', 'TAG'); an NPC's name stays as it is."""
    name = raw.split("[")[0].strip() or raw.strip()
    tags = re.findall(r"\[([^\]]*)\]", raw)
    return name, tags[-1] if tags and raw.rstrip().endswith(")") else ""


def parse(line):
    """One log line -> {dir, t, n, key, name, tag, how} or None when it isn't a hit."""
    m = HIT.match(line)
    if not m or m[2] not in (OUT, IN):
        return None
    how = [x.strip() for x in re.sub(r"<[^>]*>", "", m[5]).split(" - ") if x.strip()]
    name, tag = who(m[4])
    return {"dir": "out" if m[2] == OUT else "in", "t": m[1], "n": int(re.sub(r"\D", "", m[3]) or 0),
            "key": m[4].strip(), "name": name, "tag": tag, "how": how}


def parse_mined(line):
    """'You mined 3 units of Crude' -> {t: Unix seconds, ore, n} or None. English game only: other languages fall back on what comes aboard."""
    if "(mining)" not in line:
        return None
    m = MINED.match(re.sub(r" +", " ", re.sub(r"<[^>]*>", " ", line)))
    if not m:
        return None
    try:
        t = calendar.timegm(time.strptime(m[1], "%Y.%m.%d %H:%M:%S"))      # the game's clock is UTC
    except ValueError:
        return None
    return {"t": t, "ore": m[3], "n": int(re.sub(r"\D", "", m[2]) or 0)}


class Damage:
    def __init__(self, folder=None, clear_file=None):
        self.folder = folder or os.path.join(documents(), "Frontier", "logs", "Gamelogs")
        self.clear_file = clear_file
        self.lock, self.logs, self.names, self.found = threading.Lock(), {}, {}, {}
        try:
            self.cleared = json.load(open(clear_file, encoding="utf-8"))
        except Exception:
            self.cleared = {}

    def _listener(self, f):
        if f not in self.names:
            with open(os.path.join(self.folder, f), encoding="utf-8", errors="replace") as fh:
                head = fh.read(600)
            m = re.search(r"Listener: (.+)", head)
            if not m:
                return None            # still being written: look again next time
            self.names[f] = m[1].strip()
        return self.names[f]

    def _file(self, name):
        """The newest log of this character."""
        t, f = self.found.get(name, (0, None))
        if time.time() - t < LOOK_S:
            return f
        f = None
        try:
            for x in sorted((x for x in os.listdir(self.folder) if FILE.match(x)), reverse=True)[:40]:
                if self._listener(x) == name:
                    f = x; break
        except OSError:
            pass
        self.found[name] = (time.time(), f)
        return f

    @staticmethod
    def _empty(pos=0):
        return {"pos": pos, "seq": 0, "per": {"out": {}, "in": {}}, "sum": {"out": 0, "in": 0}, "mined": collections.deque(maxlen=3000),
                "hits": {"out": collections.deque(maxlen=KEEP), "in": collections.deque(maxlen=KEEP)}}

    def _read(self, f):
        s = self.logs.get(f)
        if s is None:
            s = self.logs[f] = self._empty(self.cleared.get(f, 0))
        with open(os.path.join(self.folder, f), "rb") as fh:
            fh.seek(s["pos"])
            new = fh.read()
        new = new[:new.rfind(b"\n") + 1]           # a half-written line waits for the next read
        s["pos"] += len(new)
        for line in new.decode("utf-8", "replace").splitlines():
            h = parse(line)
            if h:
                d, per = h.pop("dir"), s["per"]
                k = h.pop("key")
                per[d][k] = h["sum"] = per[d].get(k, 0) + h["n"]
                s["sum"][d] += h["n"]; s["seq"] += 1
                s["hits"][d].appendleft(h)
                continue
            m = parse_mined(line)
            if m:
                s["mined"].append(m)
        return s

    def view(self, name):
        """What the page shows for this character: newest hits first, each with that enemy's total so far."""
        with self.lock:
            f = self._file(name) if name else None
            if not f:
                return {"log": False}
            try:
                s = self._read(f)
            except OSError:
                return {"log": False}
            return {"log": True, "id": f"{f}:{s['seq']}", "sum": dict(s["sum"]), "out": list(s["hits"]["out"]), "in": list(s["hits"]["in"])}

    def mined(self, name):
        """(the log's file, what it says you mined [{t, ore, n}]), as of the last view."""
        with self.lock:
            f = self._file(name) if name else None
            return f or "", list((self.logs.get(f) or {}).get("mined") or ())

    def clear(self, name):
        with self.lock:
            f = self._file(name) if name else None
            if not f:
                return {"code": "no_log", "message": "no combat log for this character yet"}
            pos = self._read(f)["pos"]
            self.logs[f] = self._empty(pos)
            self.cleared = {f: pos, **{k: v for k, v in list(self.cleared.items())[:9] if k != f}}
            if self.clear_file:
                try:
                    with open(self.clear_file, "w", encoding="utf-8") as fh:
                        json.dump(self.cleared, fh)
                except OSError:
                    pass
        return {"note": "damage lists cleared"}
