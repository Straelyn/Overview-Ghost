"""Saved places: a name, a note, the solar system and a point in it (metres, get_ship_state's axes).

Your own places live in places.json. A place travels as one readable line, made to survive a Discord message:
    [place] Name | 30000001 System name | x y z | note
The tribe's list is a page of such lines behind a key (discord-sync). It is kept in memory only.
"""
import base64, ctypes, json, os, re, threading, time, urllib.error, urllib.parse, urllib.request, uuid

NAME_MAX, NOTE_MAX, KEEP_MAX = 60, 160, 1000
SYNC_S = 300
SYNC_MAX = 256 * 1024
FAR = 1e15                 # no solar system reaches this far (metres)
# the system's name may hold a | (FEN|011), so it runs up to the last " | " before three whole numbers
LINE = re.compile(r"\[place\]\s*([^|\n]*?)\s*\|\s*(\d{1,12})\b[ \t]*(.*?)\s*\|\s*(-?\d{1,16})[ ,]+(-?\d{1,16})[ ,]+(-?\d{1,16})"
                  r"[ \t]*(?:\|[ \t]*(.*))?$", re.I)


def clean(s, n):
    """One line, without the characters that would break the code line or that Discord eats as formatting."""
    s = re.sub(r"[\x00-\x1f\x7f|*`~\\<>]+", " ", str(s or "")).replace("[place]", "")
    return re.sub(r"\s+", " ", s).strip()[:n].strip()


def make(name, note, sysid, sys_name, pos):
    p = [float(v) for v in pos]
    if len(p) != 3 or not all(abs(v) < FAR for v in p) or int(sysid) <= 0:       # nan and inf fail this too
        raise ValueError("bad position")
    return {"id": uuid.uuid4().hex[:12], "name": clean(name, NAME_MAX) or "Unnamed place", "note": clean(note, NOTE_MAX),
            "sys": int(sysid), "sys_name": re.sub(r"[\x00-\x1f\x7f]+", " ", str(sys_name or "")).strip()[:60],
            "pos": [round(v) for v in p], "t": int(time.time())}


def to_code(p):
    return f"[place] {p['name']} | {p['sys']} {p['sys_name']}".rstrip() + " | " + " ".join(str(v) for v in p["pos"]) \
        + (f" | {p['note']}" if p["note"] else "")


def from_text(text):
    """Every place line in a pasted text (a whole Discord message is fine)."""
    out = []
    for line in str(text or "").splitlines()[:5000]:
        m = LINE.search(line.strip().strip("`").strip())
        if m:
            try:
                out.append(make(m[1], m[7], m[2], m[3], m.group(4, 5, 6)))
            except ValueError:
                pass
        if len(out) >= KEEP_MAX:
            break
    return out


def same(a, b):
    return a["sys"] == b["sys"] and a["name"].lower() == b["name"].lower() and a["pos"] == b["pos"]


class Store:
    def __init__(self, path):
        self.path, self.lock, self.list = path, threading.RLock(), []
        try:
            with open(path, encoding="utf-8") as f:
                for p in json.load(f):
                    q = make(p["name"], p.get("note"), p["sys"], p.get("sys_name"), p["pos"])
                    q.update(id=str(p.get("id") or q["id"]), t=p.get("t") or q["t"])
                    self.list.append(q)
        except FileNotFoundError:
            pass
        except Exception:                       # unreadable: set it aside instead of saving over it
            self.list = []
            try:
                os.replace(path, path + time.strftime(".broken-%Y%m%d-%H%M%S"))
            except OSError:
                pass

    def _save(self, new):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(new, f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)
        self.list = new                         # only once it is on disk

    def get(self, pid):
        return next((p for p in self.list if p["id"] == pid), None)

    def add(self, places):
        with self.lock:
            new, n = list(self.list), 0
            for p in places:
                if len(new) >= KEEP_MAX:
                    break
                if not any(same(p, q) for q in new):
                    new.append(p)
                    n += 1
            if n:
                self._save(new)
            return n

    def edit(self, pid, name, note):
        with self.lock:
            if not self.get(pid):
                return False
            self._save([dict(p, name=clean(name, NAME_MAX) or p["name"], note=clean(note, NOTE_MAX)) if p["id"] == pid else p
                        for p in self.list])
            return True

    def remove(self, pid):
        with self.lock:
            if not self.get(pid):
                return False
            self._save([p for p in self.list if p["id"] != pid])
            return True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):        # a redirect would carry the key to another address
        return None


class SecureOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):        # following on is fine, but never to an open http:// address
        return super().redirect_request(req, fp, code, msg, headers, newurl) if safe_url(newurl) else None


def safe_url(url):
    """https, or this PC itself: nobody on the way can read or change what comes back."""
    try:
        u = urllib.parse.urlsplit(url)
        return bool(u.hostname) and (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")))
    except ValueError:
        return False


def dpapi(data, lock):
    """Lock or unlock a key the way Windows keeps passwords: only this Windows user can read it."""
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


class Tribe:
    """The tribe's list: read with a key every few minutes, never written to disk."""
    def __init__(self, path):
        self.path, self.list, self.t, self.status = path, [], 0, ""
        self.url = self.key = ""
        self.wake, self.started, self.lock = threading.Event(), False, threading.Lock()
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.url, self.key = str(d.get("url") or ""), str(d.get("key") or "")
            if d.get("locked"):
                self.key = dpapi(base64.b64decode(d["locked"]), False).decode()
            elif self.key:                          # saved as plain text up to 2.8.0: lock it now
                self._save(self.url, self.key)
        except Exception:
            pass

    def _save(self, url, key):
        text = json.dumps({"url": url, "locked": base64.b64encode(dpapi(key.encode(), True)).decode() if key else ""})
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(self.path + ".tmp", self.path)

    def start(self):
        if not self.started:
            self.started = True
            threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            self.fetch()
            self.wake.wait(SYNC_S)
            self.wake.clear()

    def set(self, url, key):
        url, key = str(url or "").strip(), str(key or "").strip()
        if url:
            u = urllib.parse.urlsplit(url)
            if not safe_url(url):
                return {"code": "bad_url", "message": "the tribe list address must start with https://"}
            if not key and u.hostname != urllib.parse.urlsplit(self.url).hostname:
                return {"code": "no_key", "message": "type the tribe key too"}   # never send a saved key to a new address
            key = key or self.key
            if not key:
                return {"code": "no_key", "message": "type the tribe key too"}
            if not re.fullmatch(r"[\x21-\x7e]{1,200}", key):
                return {"code": "bad_key", "message": "the key can't have spaces or special letters"}
        else:
            key = ""
        self._save(url, key)
        with self.lock:
            self.url, self.key, self.list, self.t, self.status = url, key, [], 0, ""
        self.start()
        self.fetch()
        return {"tribe": self.info()}

    def fetch(self):
        url, key = self.url, self.key
        if not url:
            return
        got, drop, status = None, False, "ok"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OverviewGhost", "Authorization": "Bearer " + key,
                                                       "Cache-Control": "no-cache"})
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
                raw = r.read(SYNC_MAX + 1)
            if len(raw) > SYNC_MAX:
                raise ValueError("list too big (over 256 KB)")
            got = [dict(p, tribe=True) for p in from_text(raw.decode("utf-8", "replace"))]
            for i, p in enumerate(got):
                p["id"] = "t:" + uuid.uuid5(uuid.NAMESPACE_URL, to_code(p)).hex[:12] + f":{i}"
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                drop, status = True, "wrong key: ask for the current one"
            else:
                status = f"could not read it: the address answered {e.code}"
        except Exception as e:
            status = f"could not read it: {getattr(e, 'reason', None) or e}"
        with self.lock:
            if (url, key) != (self.url, self.key):       # changed meanwhile: this answer is for the old one
                return
            self.status = status
            if got is not None:
                self.list, self.t = got, time.time()
            elif drop:
                self.list, self.t = [], 0

    def get(self, pid):
        return next((p for p in self.list if p["id"] == pid), None)

    def info(self):
        return {"url": self.url, "has_key": bool(self.key), "count": len(self.list), "status": self.status,
                "age_s": int(time.time() - self.t) if self.t else None}
