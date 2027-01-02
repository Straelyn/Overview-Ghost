"""OVERVIEW//GHOST: an EVE-style overview for EVE Frontier, fed by Ghost Protocol.

One persistent `ghostprotocol mcp` connection (no exe spawn per read), polled every POLL_S seconds:
list_overview + list_targets + get_ship_state = 3 light reads per pass.
Serves the page on http://127.0.0.1:8765  (run: py server.py)
"""
import collections, json, math, re, subprocess, threading, time, os, sys, glob, hashlib, urllib.request, difflib, base64
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from version import VERSION
import places as pl
import sigmem
import stars
import torchfit
import rocks as rk
import damage as dm
import arcs
import guard as gd
import rockmem as rm
import motion
import sentries
import sites
import mining as mn
import handmine
import minelog
import mineticks
import rearm
import rockshape as rs
import sunshade as ss
import assemblies
import autopilot as ap
import routes

FROZEN = getattr(sys, "frozen", False)
# Files shipped with the app (index.html): next to this file, or inside the exe when built with PyInstaller.
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
# Files the app writes (window position, travel log).
DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "GhostOverview") if FROZEN \
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs")
os.makedirs(DATA, exist_ok=True)
# The name this app pairs under in the game (Settings > GHOST PROTOCOL lists it).
PROGRAM = os.environ.get("GHOST_OVERVIEW_PROGRAM") or "ghost-overview"
SCOPES = "observe,nav,combat,ship,ui,cargo,industry"   # read the grid; fly (approach, orbit); lock; Leap module; Point at lines; Scoop; Mine
NO_WINDOW = 0x08000000 if os.name == "nt" else 0   # no console window flashing up for ghostprotocol.exe


def find_exe():
    """ghostprotocol.exe of the running game: each client writes registry/<client>.json with its install root."""
    env = os.environ.get("GHOSTPROTOCOL_EXE")
    if env and os.path.isfile(env):
        return env
    reg = os.environ.get("FRONTIER_CLIENT_API_REGISTRY") or os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "frontier-client-api", "registry")
    best = None
    for f in glob.glob(os.path.join(reg, "*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
            exe = os.path.join(d.get("root", ""), "bin64", "ghostprotocol.exe")
            if os.path.isfile(exe) and (best is None or d.get("heartbeat", 0) > best[0]):
                best = (d.get("heartbeat", 0), exe)
        except Exception:
            pass
    if best:
        return best[1]
    for root in (r"C:\CCP\EVE Frontier", os.path.expandvars(r"%ProgramFiles%\CCP\EVE Frontier")):
        for exe in glob.glob(os.path.join(root, "*", "bin64", "ghostprotocol.exe")):
            return exe
    return None


def _pid_alive(pid):
    """True while that process runs (Windows: open it and ask whether it has ended)."""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x100000 | 0x1000, False, int(pid))   # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102            # WAIT_TIMEOUT = still running
        finally:
            k.CloseHandle(h)
    except Exception:
        return True


game = {"pid": None, "seen": False}


def game_running():
    """The pid of a running game client (registry files can outlive a crash, so the pid is checked)."""
    reg = os.environ.get("FRONTIER_CLIENT_API_REGISTRY") or os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "frontier-client-api", "registry")
    if game["pid"] and _pid_alive(game["pid"]):
        return game["pid"]
    game["pid"] = None
    for f in glob.glob(os.path.join(reg, "*.json")):
        try:
            pid = json.load(open(f, encoding="utf-8")).get("pid")
            if pid and _pid_alive(pid):
                game.update(pid=pid, seen=True)
                return pid
        except Exception:
            pass
    return None


# ---------- several game clients: one overview, a button per logged-in character ----------
CHAR_FILE = os.path.join(DATA, "character.txt")   # the character you picked last
client = {"pid": None, "name": None, "list": [], "t": 0}


def clients():
    """Running game clients from the registry (pid checked, since a crash can leave its file), oldest first."""
    if time.time() - client["t"] < 3:
        return client["list"]
    reg = os.environ.get("FRONTIER_CLIENT_API_REGISTRY") or os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "frontier-client-api", "registry")
    out = []
    for f in glob.glob(os.path.join(reg, "*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
            if d.get("pid") and _pid_alive(d["pid"]):
                out.append({"pid": int(d["pid"]), "name": d.get("character_name") or f"client {d['pid']}",
                            "started": d.get("started_at") or 0})
        except Exception:
            pass
    out.sort(key=lambda c: c["started"])
    client.update(list=[{"pid": c["pid"], "name": c["name"]} for c in out], t=time.time())
    return client["list"]


# Follow the game window in front: whichever client you're looking at is the one the overview shows.
FOLLOW_FILE = os.path.join(DATA, "follow.json")
FOLLOW_S = 0.25           # how often to look which window is in front (asks Windows, not the game)
FOLLOW_HOLD_S = 0.5       # it has to stay in front this long, so alt-tabbing past a client doesn't switch
follow = {"on": True, "want": None, "front": None, "hold": False}
wake_poll = threading.Event()
try:
    follow["on"] = json.load(open(FOLLOW_FILE, encoding="utf-8")).get("on") is not False
except Exception:
    pass


def front_pid():
    """The process whose window is in front."""
    try:
        import ctypes
        import ctypes.wintypes as wt
        u, p = ctypes.windll.user32, wt.DWORD()
        u.GetForegroundWindow.restype = wt.HWND
        u.GetWindowThreadProcessId(wt.HWND(u.GetForegroundWindow()), ctypes.byref(p))
        return p.value or None
    except Exception:
        return None


def follow_step(pid, since, now):
    """One look at the window in front. since: when it came to the front."""
    if pid != follow["front"]:
        follow.update(front=pid, hold=False)      # another window came up: a character picked by hand no longer holds
        return now
    if follow["on"] and not follow["hold"] and now - since >= FOLLOW_HOLD_S and pid != client["pid"] and \
            len(client["list"]) > 1 and any(c["pid"] == pid for c in client["list"]):
        follow["want"] = pid                      # the grid loop makes the switch, between two reads
        wake_poll.set()
    return since


def follow_loop():
    since = time.time()
    while True:
        since = follow_step(front_pid(), since, time.time())
        time.sleep(FOLLOW_S)


def set_follow(on):
    with open(FOLLOW_FILE, "w", encoding="utf-8") as f:
        json.dump({"on": bool(on)}, f)
    follow.update(on=bool(on), hold=False)
    return {"note": "showing whichever game window is in front" if on else "staying on the character you pick"}


def pick_client():
    """Keep following the chosen character; if it logged off, take the one you used last, else the first."""
    cl = clients()
    if any(c["pid"] == client["pid"] for c in cl):
        return
    want = None
    try:
        want = open(CHAR_FILE, encoding="utf-8").read().strip().lower()
    except Exception:
        pass
    pick = next((c for c in cl if want and c["name"].lower() == want), None) or (cl[0] if cl else None)
    switch_client(pick["pid"] if pick else None, save=False)


def switch_client(pid, save=True):
    """Point Ghost Protocol at another client and forget everything about the old one's grid."""
    c = next((c for c in clients() if c["pid"] == pid), None)
    if pid is not None and not c:
        return {"code": "no_client", "message": "that game client is not running any more"}
    if pid == client["pid"]:
        return {"client": pid}
    client.update(pid=pid, name=c["name"] if c else None)
    if save and c:
        with open(CHAR_FILE, "w", encoding="utf-8") as f:
            f.write(c["name"])
    main_gp.restart()                 # the view follows the new client; running actions keep their own connection
    memory.clear()
    coll.update(t=0, sys=None, objects=[], reach=None, every=None)
    pilots.update(t=0, balls=frozenset(), ships=[])
    crew.__init__()
    sigs.update(t=0, list=[])
    sig_memory.reset()
    perm["t"] = 0
    global prev
    prev = {}
    state.update(ship={}, objects=[], targets=None, kos=[], error=None)
    return {"client": pid}


def pid_args():
    return ["--pid", str(client["pid"])] if client["pid"] else []


# ---------- grid visits: the alarm sounds once per pilot and visit ----------
VISIT_M = 1000000         # this far from where the visit began is another grid (casts start at this distance too)
visits = {}               # client pid -> {n, sys, pos, away}


def grid_visit(ship):
    """Number of the current stay on a grid. It goes up when you come back into space, change system or end up far
    away. A read that failed says nothing, so it changes nothing."""
    v = visits.setdefault(client["pid"], {"n": 1, "sys": None, "pos": None, "away": False})
    if ship.get("in_space") is False:
        v["away"] = True
    pos, sysid = ship.get("position"), ship.get("solar_system_id")
    if ship.get("in_space") and pos and sysid:
        if v["pos"] and (v["away"] or sysid != v["sys"] or math.dist(pos, v["pos"]) > VISIT_M):
            v["n"] += 1; v["pos"] = None
        v["away"] = False
        if not v["pos"]:
            v.update(pos=pos, sys=sysid)
    return v["n"]


mine_ticks = mineticks.Ticks()
damage = dm.Damage(clear_file=os.path.join(DATA, "damage-cleared.json"))

sys_names = {}            # solar_system_id -> name (list_landmarks gives it; once per system)


def system_name(sysid):
    if not sysid:
        return None
    if sysid not in sys_names:
        r = gp.call("list_landmarks", kind="sun")
        if r.get("solar_system_name"):
            sys_names[sysid] = r["solar_system_name"]
            suns = r.get("landmarks") or []
            if suns and sysid not in sun_cache:
                sun_cache[sysid] = [x["position"] for x in suns if x.get("position")]
        else:
            return None
    return sys_names[sysid]


PORT = int(os.environ.get("GHOST_OVERVIEW_PORT") or 8765)
POLL_S = 2.0
SCOOP_POLL_S = 4.0        # while Scoop reads what is around as well
POLL_REST_MAX_S = 5.0
COLL_S = 6.0      # list_collision_objects costs the client time (game allows one per 2 s); read every 6 s
COLL_REACH = 20000.0
APPROACH_M = 1.0          # hull to hull: all the way in. 0 would mean the game's own default gap
ACTIONS = {"approach", "lock_target", "unlock_target", "select_target"}


class GP:
    def __init__(self, pid=None):
        self.pid = pid            # None: follow the selected client; a pid: an action's own connection to that client
        self.lock = threading.Lock()
        self.p = None
        self.n = 0
        self.unpaired = False
        self.started = 0

    def _start(self):
        exe = find_exe()
        if not exe:
            raise FileNotFoundError("game_not_found")
        self.started = time.time()
        self.unpaired = False
        target = ["--pid", str(self.pid)] if self.pid else pid_args()
        self.p = subprocess.Popen([exe, "--program", PROGRAM] + target + ["mcp"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  creationflags=NO_WINDOW)
        err = self.err = []
        p = self.p

        def drain():                  # keep the last lines it writes to stderr (and never let that pipe fill up)
            for line in p.stderr:
                err.append(line); del err[:-20]
        threading.Thread(target=drain, daemon=True).start()
        try:
            self._init_rpc()
        except RuntimeError:
            # A character that never paired this program: ghostprotocol exits at once with not_paired on stderr.
            for _ in range(20):
                if p.poll() is not None:
                    break
                time.sleep(0.05)
            time.sleep(0.1)
            if "not_paired" in "".join(err):
                self.unpaired = True
                self.p = None
                return
            raise

    def _init_rpc(self):
        self._rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "overview", "version": "1"}})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.p.stdin.flush()
        # An unpaired program is offered only Ghost Protocol's general tools, none of the game's commands
        # (calls then fail "unknown command").
        tools = (self._rpc("tools/list", {}).get("result") or {}).get("tools") or []
        self.unpaired = not any(t.get("name") == "get_ship_state" for t in tools)

    def _rpc(self, method, params):
        self.n += 1
        rid = self.n
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("ghostprotocol closed")
            msg = json.loads(line)
            if msg.get("id") == rid:
                return msg

    def call(self, cmd, **args):
        with self.lock:
            for attempt in (1, 2):
                try:
                    if self.unpaired and time.time() - self.started < 10:   # look again only now and then
                        return {"code": "not_paired", "message": REASONS["not_paired"]}
                    if self.unpaired or self.p is None or self.p.poll() is not None:
                        self.restart_nolock(); self._start()
                    if self.unpaired:
                        return {"code": "not_paired", "message": REASONS["not_paired"]}
                    msg = self._rpc("tools/call", {"name": cmd, "arguments": args})
                    if "error" in msg:
                        return plain_error(dict(msg["error"]))
                    res = msg["result"]
                    text = "".join(c.get("text", "") for c in res.get("content", []))
                    try:
                        out = json.loads(text)
                    except Exception:
                        out = {"code": "error" if res.get("isError") else "text", "message": text[:300]}
                    if res.get("isError") and isinstance(out, dict):
                        out.setdefault("code", "error")
                    return plain_error(out)
                except Exception as e:
                    try:
                        self.p.kill()
                    except Exception:
                        pass
                    self.p = None
                    if attempt == 2:
                        if str(e) == "game_not_found":
                            return {"code": "game_not_found", "message": REASONS["game_not_found"]}
                        return {"code": "offline", "message": str(e)[:200]}

    def restart_nolock(self):
        try:
            self.p and self.p.kill()
        except Exception:
            pass
        self.p = None

    def restart(self):
        with self.lock:
            self.restart_nolock()


REASONS = {
    "debug_lines_off": "turn on \"Let programs draw debug lines\" in the game's External Programs settings",
    "DeniedTargetInvulnerable": "the game won't lock it: target is invulnerable",
    "no_autohelm": "Approach needs an auto-approach module fitted and online",
    "not_approachable": "this can't be approached",
    "unresolved": "not resolved yet: fly closer or scan it",
    "warp_replaced": "casting does this now",
    "too_close": "too close to cast",
    "not_locked": "it isn't locked",
    "not_paired": "not paired with the game yet: press Pair, then click Allow in the game",
    "game_not_found": "EVE Frontier isn't running, or Ghost Protocol is off (game Settings > GHOST PROTOCOL > Allow external programs)",
}


def plain_error(out):
    """Turn Ghost Protocol's error shapes into {code, message} with the game's reason up front."""
    if not isinstance(out, dict) or "code" not in out:
        return out
    det = (out.get("data") or {}).get("detail") or {}
    reason = det.get("game_reason") or det.get("reason") or (out.get("data") or {}).get("code") or out.get("code")
    if isinstance(reason, int):
        reason = "error"
    return {"code": str(reason), "message": REASONS.get(str(reason), out.get("message") or "")}


# ---------- one connection per character for actions ----------
# The overview reads the grid through main_gp (the selected client). Leap, Find shade, Orbit, Fire and Point at
# each run on a connection of their own to the client they started on, so switching characters doesn't stop them.
_tls = threading.local()
main_gp = GP()
action_gps = set()


FLIGHTS = {"leap_to", "orbit", "find_shade", "goto_place", "warp_to", "cast_toward", "cast_gate", "cast_site", "scoop", "scoop_one", "dock_at", "mine", "autopilot"}
MOVES = {"fly_to", "approach", "activate_module", "set_throttle", "dock", "berth", "cast_plot", "cast_commit", "start_mining", "aim_mining"}


class Urgent:
    """A connection of its own, kept open for the stop buttons only: they never wait behind the overview's reads
    or for a new ghostprotocol.exe to start."""
    def __init__(self):
        self.gp, self.pid, self.busy = None, None, False

    def warm(self):
        """From the poll loop: open it, or reopen it, off to the side."""
        pid, g = client["pid"], self.gp
        if self.busy or main_gp.unpaired or (g and self.pid == pid and g.p is not None and g.p.poll() is None):
            return
        self.busy = True

        def go():
            try:
                new = GP(pid)
                if new.call("get_ship_state").get("code") in ("offline", "not_paired", "game_not_found") or pid != client["pid"]:
                    new.restart(); time.sleep(3); return
                self.gp, self.pid = new, pid
                if g:
                    g.restart()
            finally:
                self.busy = False
        threading.Thread(target=go, daemon=True).start()

    def call(self, cmd, **args):
        g = self.gp
        return (g if g and self.pid == client["pid"] and g.p is not None else main_gp).call(cmd, **args)

    def restart(self):
        g, self.gp = self.gp, None
        if g:
            g.restart()


urgent = Urgent()


TOOK = "you took the controls"
HELM = {"fly_to", "approach", "activate_module", "set_throttle", "set_flight_input", "dock", "berth", "cast_plot", "cast_commit", "stop"}      # orders that move the ship
HANDS_S = 0.5             # how often a flight looks whether you are flying
KEY_MIN = 0.2             # a flight key held at least this far, in two looks running, is you
KEY_SURE = 0.6            # and this far, in one
STEP_MIN = 0.05           # the throttle going up by this much without an order of ours is you, or your Leap


def keys_held(fi, sent=None):
    """How far the pilot holds a flight key (0 to 1). sent: the (yaw, pitch) Orbit holds itself."""
    v = lambda k: fi.get(k) or 0.0
    keys = max(abs(v("roll")), abs(v("horizontal_strafe")), abs(v("vertical_strafe")))
    if sent:                                              # yours replace them
        return max(keys, abs(v("yaw") - sent[0]) - 0.4, abs(v("pitch") - sent[1]) - 0.4)
    return max(keys, abs(v("yaw")), abs(v("pitch"))) if fi.get("assisted_flight") is False else keys


class Hands:
    """One flight's watch on the pilot. The moment you fly yourself the flight is over: no more orders, not even a Stop, which
    would brake the ship in your hands."""
    def __init__(self, ask, let_go):
        self.ask, self.let_go = ask, let_go
        self.taken = self.flying = self.turning = self.sent = False
        self.off = None           # while a cast turns the ship: the closest it came to the plot
        self.armed = None         # when our last fly_to was accepted: how it ends then says something about you
        self.quiet = time.time() + 1; self.seen = 0.0; self.n = 0; self.lock = threading.Lock()
        self.leaping = self.casting = self.fleeing = False      # our Leap is on; our cast moves the ship; Mine is getting out
        self.steps = None         # throttle and brake at the last look

    def take(self):
        if not self.taken:
            self.taken = True; self.let_go()

    def look(self, docking=False):
        t = time.time(); fi = self.ask("get_flight_input")
        if isinstance(fi, dict) and not fi.get("code"):
            with self.lock:
                self.read(fi, t, docking)

    def read(self, fi, t, docking=False):
        self.seen = max(self.seen, t)
        g = fi.get("guided") or {}
        was, self.flying = self.flying, bool(g.get("flight"))
        steps, self.steps = self.steps, None
        if self.flying:
            self.n = 0; return
        end = str(g.get("last_end") or "").lower()
        if self.armed and t > self.armed + 0.3 and (end.startswith("pilot took") or "leap" in end):       # you pressed a key, or your own Leap
            return self.take()
        if was:
            self.quiet = max(self.quiet, t + 1.5)         # the keys the flight itself held spring back
        if docking or self.turning or t < self.quiet:     # the game turns the ship: its keys are not yours
            self.n = 0; return
        if not (self.leaping or self.casting):            # those move the throttle by themselves
            self.steps = (fi.get("throttle") or 0.0, fi.get("brake") or 0.0)
            if steps and any(b > a + STEP_MIN for a, b in zip(steps, self.steps)):
                return self.take()
        keys = keys_held(fi, self.sent)
        self.n = self.n + 1 if keys > KEY_MIN else 0
        if self.n >= 2 or keys > KEY_SURE:
            self.take()

    def ordered(self, cmd, args, r):
        """What our own orders do to the readings."""
        r = r if isinstance(r, dict) else {}
        if "flightkeysheld" in (str(r.get("code")) + str(r.get("message"))).lower():
            return self.take()                            # refused because you hold a flight key
        if r.get("code") == "leap_engaged" and not self.leaping:
            return self.take()                            # or because you are Leaping
        with self.lock:
            if cmd == "get_cast_status":
                p = r.get("plot") or {}; on = r.get("aligning", p.get("aligning")); off = p.get("off_rad")
                away = off is not None and self.off is not None and off > self.off + 0.15      # turning away from the plot again
                self.off = off if self.off is None else self.off if off is None else min(self.off, off)
                if self.turning and p.get("aligned") is False and r.get("plotted") and (away or self.turning == "seen" and on is False):
                    self.turning = False; self.quiet = time.time() + 1; self.take()       # flying takes the helm back
                elif self.turning and on:
                    self.turning = "seen"
            elif cmd in HELM or cmd in ("cast_abort", "deploy_cast", "deactivate_module", "set_flight_mode", "jump"):
                now = time.time()
                self.quiet, self.n = max(self.quiet, now + 1.5) if cmd != "set_flight_input" else self.quiet, 0 if cmd != "set_flight_input" else self.n
                self.armed = now if cmd == "fly_to" and not r.get("code") else None
                self.turning, self.off = cmd == "cast_plot" and args.get("align", True) and not r.get("code"), None
                self.leaping = cmd == "activate_module" and not r.get("code") or self.leaping and cmd not in ("deactivate_module", "stop")
                self.casting, self.steps = cmd in ("cast_commit", "deploy_cast", "jump") and not r.get("code"), None
                self.sent = (args.get("yaw") or 0.0, args.get("pitch") or 0.0) if cmd == "set_flight_input" else False


def watch_hands(h, over, *mine):
    """Beside a flight, on its connection: a flight that is busy with something else lets go just as fast."""
    _tls.gp, _tls.pid, _tls.who = mine
    while not over.wait(HANDS_S) and not h.taken:
        if not job["stop"] and time.time() - h.seen > HANDS_S / 2:
            h.look(job["docking"])


class Router:
    """gp.call goes to the calling action's own connection, else to the selected client's."""
    def call(self, cmd, **args):
        to, h = (getattr(_tls, "gp", None) or main_gp), getattr(_tls, "hands", None)
        if h and cmd in HELM:
            if not h.taken and not job["stop"] and (cmd in ("fly_to", "stop") or time.time() - h.seen > 0.3):
                h.look(job["docking"])                    # just before an order: never on top of you
            if h.taken:
                return {"code": "stopped", "message": TOOK}
        if h and h.taken and cmd == "deactivate_module" and not h.leaping:
            return {"code": "stopped", "message": TOOK}   # the Leap that is on is yours, not ours
        if cmd in MOVES and getattr(_tls, "flight", False) and job["stop"]:
            return {"code": "stopped", "message": "stopped"}      # Stop came first: this flight gives no more orders
        r = to.call(cmd, **args)
        if h:
            h.ordered(cmd, args, r)
        return r

    def restart(self):
        """Let go of every ghostprotocol.exe (game closed, app closing)."""
        main_gp.restart(); urgent.restart()
        for g in list(action_gps):
            g.restart()


gp = Router()


def others_busy():
    """What the characters you're not viewing are doing (their actions keep running): [{pid, name, text}]."""
    names = {c["pid"]: c["name"] for c in clients()}
    out = []
    for pid in set(job.by) | set(fire.by) | set(cut.by) | set(gtfo.by):
        if pid == client["pid"] or pid not in names:
            continue
        j, f, g, c = job.d(pid), fire.d(pid), gtfo.d(pid), cut.d(pid)
        bits = [x for x in ((g["status"] if g["running"] else ""), (j["status"] if j["running"] else ""), (f["status"] if f["on"] else ""), (c["status"] if c["on"] else "")) if x]
        if bits:
            out.append({"pid": pid, "name": names[pid], "text": " · ".join(bits)})
    return out


def on_own_client(fn):
    """Wrap an action so it runs on its own connection to the client selected right now."""
    pid, name = client["pid"], client["name"]

    def run(*a):
        own = GP(pid) if pid else None
        if own:
            action_gps.add(own)
        _tls.gp, _tls.pid, _tls.who, _tls.flight = own, pid, name, fn.__name__ in FLIGHTS
        over, h = threading.Event(), None
        if _tls.flight:
            d = job.d(pid); d["why"] = ""
            def let_go():
                d.update(why=TOOK, stop=True)
                if h.fleeing:                             # Mine was casting out by itself: that ends too
                    gtfo.d(pid)["stop"] = True
            h = _tls.hands = Hands((own or main_gp).call, let_go)
            threading.Thread(target=watch_hands, args=(h, over, own, pid, name), daemon=True).start()
        try:
            return fn(*a)
        finally:
            over.set()
            if h and h.taken and TOOK not in str(job["status"]):
                jlog(f"{TOOK}: the app let go")
            _tls.gp = _tls.pid = _tls.who = _tls.hands = None; _tls.flight = False
            if own:
                action_gps.discard(own)
                own.restart()
    return run


class Slot:
    """Per-character state (job, fire, point): an action thread sees its own character's, everything else
    (the page, the buttons) sees the selected character's."""
    def __init__(self, **defaults):
        self.defaults, self.by = defaults, {}

    def d(self, pid=None):
        pid = pid or getattr(_tls, "pid", None) or client["pid"]
        if pid not in self.by:
            self.by[pid] = dict(self.defaults)
        return self.by[pid]

    def __getitem__(self, k): return self.d()[k]
    def __setitem__(self, k, v): self.d()[k] = v
    def __contains__(self, k): return k in self.d()
    def get(self, k, default=None): return self.d().get(k, default)
    def update(self, *a, **k): self.d().update(*a, **k)
state = {"ok": False, "t": 0, "ship": None, "targets": None, "objects": [], "error": "starting"}
prev = {}  # ball_id -> (distance, time)
coll = {"t": 0, "sys": None, "objects": [], "reach": None, "every": None}
COLL_SLOW_S = 0.8         # a scan slower than this stalls the game (Dungeon Decor sites: 3.5 s at 20 km)
COLL_SMALL = 5000         # ... so such systems are scanned only this far (0.2 s there)
COLL_BUDGET = 0.04        # and never more than this share of the game's time
perm = {"t": 0, "denied": {}}  # action -> message, for actions this program's pairing does not allow


def check_perms():
    """Which overlay actions the pairing refuses (scope_denied); re-checked every 60 s."""
    if time.time() - perm["t"] < 60:
        return
    r = gp.call("available_commands")
    cmds = r.get("commands")
    if isinstance(cmds, list):
        alias = {"start_mining": "mine", "draw_line": "point_at", "take": "scoop", "load_charge": "reload", "dock": "dock", "activate_module": "repair"}       # page action named after the game command it needs
        perm["denied"] = {alias.get(c["name"], c["name"]): c.get("message", "") for c in cmds
                          if (c.get("name") in ACTIONS or c.get("name") in alias) and c.get("reason") == "scope_denied"}
        perm["t"] = time.time()


def collidables(ship):
    """Hulls you can fly into within COLL_REACH, cached COLL_S seconds."""
    now = time.time()
    if coll["sys"] != ship.get("solar_system_id"):
        coll.update(t=0, sys=ship.get("solar_system_id"), objects=[], reach=COLL_REACH, every=COLL_S)
    if job["running"]:
        return coll["objects"]        # travelling: keep the game free for the flight
    if now - coll["t"] >= coll["every"]:
        t0 = time.time()
        r = gp.call("list_collision_objects", reach=coll["reach"])
        took = time.time() - t0
        if took > COLL_SLOW_S and coll["reach"] > COLL_SMALL:
            coll["reach"] = COLL_SMALL
        coll["every"] = max(COLL_S, took / COLL_BUDGET)
        if "objects" in r:
            coll.update(t=now, objects=r["objects"])
        elif r.get("code") != "too_soon":
            coll.update(t=now, objects=[])
    return coll["objects"]


def is_effect(c):
    """Effect volumes, not hulls: screen-effect anchors and sphere-only clouds (rift fuel spills)."""
    tn = (c.get("type_name") or "").lower()
    if tn.startswith("postprocess"):
        return True
    solid = (c.get("pieces") or 0) + (c.get("boxes") or 0)
    spheres = c.get("spheres") or 0
    return solid == 0 and (spheres > 50 or (c.get("radius") or 0) < 5)


def is_invisible(c):
    """Hulls with nothing to see: unnamed set dressing the client holds, and site-wide decor meshes."""
    tn = (c.get("type_name") or "").lower()
    return not tn or "decor" in tn


# ---------- pilot tribes, from public data ----------
# The game withholds another player's tribe, but Cycle 8 keeps every pilot on the public Sui chain: the Character
# entity's id is derived from the in-game pilot id, and its identity component holds tribe_id. CCP's public World API
# names the tribe. Verified 2026-12-19 against get_tribe in game.
# Chain ids: CCP's live world-contracts deployment (release 1.1.31, Sui testnet).
C8_REGISTRY = "0x38c29224449f6ddac6ea6c0d0680ebb318c4c373daeb25d6847e9c366f0e2ac8"
C8_CORE = "0x69391a9f041505d76bca1377f013a71c3330512925a2ba8b66585cd459a63c68"
C8_TENANT = "stillness"
SUI_GQL = "https://graphql.testnet.sui.io/graphql"
WORLD_API = "https://world-api-stillness.live.pub.evefrontier.com/v2/tribes/"
TRIBE_FILE = os.path.join(DATA, "tribes.json")
TRIBE_TTL = 6 * 3600          # re-check a pilot's tribe after this long (people change tribes)
RETRY_S = 300                 # a failed look-up is tried again after this long
tribes = {"pilots": {}, "names": {}, "queue": [], "mine": None, "busy": False}
try:
    _tf = json.load(open(TRIBE_FILE, encoding="utf-8"))
    tribes["pilots"].update(_tf.get("pilots", {})); tribes["names"].update(_tf.get("names", {}))
except Exception:
    pass


def _uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F; n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _bstr(x):
    x = x.encode(); return _uleb(len(x)) + x


def _addr(h):
    return bytes.fromhex(h[2:].rjust(64, "0"))


def _struct_tag(a, mod, name, params=()):
    return b"\x07" + _addr(a) + _bstr(mod) + _bstr(name) + _uleb(len(params)) + b"".join(params)


def pilot_object_id(game_id):
    """Chain object id of a pilot's Character entity (sui derived object keyed EntityKey{id, tenant})."""
    key = int(game_id).to_bytes(8, "little") + _bstr(C8_TENANT)
    tag = _struct_tag("0x2", "derived_object", "DerivedObjectKey", [_struct_tag(C8_CORE, "entity_key", "EntityKey")])
    data = b"\xf0" + _addr(C8_REGISTRY) + len(key).to_bytes(8, "little") + key + tag
    return "0x" + hashlib.blake2b(data, digest_size=32).hexdigest()


def _http_json(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json", "user-agent": "overview-ghost"})
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.loads(r.read().decode())


def lookup_tribe(game_id):
    """-> tribe id, or None when the chain has no Character entity (or no identity) for this pilot.
    Raises when the chain can't be read (network, GraphQL error)."""
    q = ("query($a:SuiAddress!){object(address:$a){dynamicFields(first:50){nodes{value{... on MoveValue{type{repr} json}}}}}}")
    d = _http_json(SUI_GQL, {"query": q, "variables": {"a": pilot_object_id(game_id)}})
    if d.get("errors") and not d.get("data"):
        raise RuntimeError(str(d["errors"])[:200])
    for n in (((d.get("data") or {}).get("object") or {}).get("dynamicFields") or {}).get("nodes") or []:
        v = n.get("value") or {}
        if "identity::Identity" in ((v.get("type") or {}).get("repr") or ""):
            return ((v.get("json") or {}).get("inner") or {}).get("tribe_id")
    return None


def tribe_name(tid):
    k = str(tid)
    if k not in tribes["names"]:
        try:
            t = _http_json(WORLD_API + k)
            tribes["names"][k] = {"name": t.get("name") or k, "ticker": t.get("nameShort") or ""}
        except Exception:
            return None
    return tribes["names"][k]


crew = gd.Crew()          # who is in your tribe, by the game's own member list
tribe_list = {"t": 0, "list": []}


def all_tribes():
    """Every tribe CCP's World API knows (name + ticker), cached for an hour."""
    if time.time() - tribe_list["t"] > 3600 or not tribe_list["list"]:
        out, off = [], 0
        while True:
            d = _http_json(WORLD_API.rstrip("/") + f"?limit=1000&offset={off}")
            page = d.get("data") or []
            out += [{"id": str(t.get("id")), "name": t.get("name") or "", "ticker": t.get("nameShort") or ""} for t in page]
            if len(page) < 1000:
                break
            off += 1000
        tribe_list.update(t=time.time(), list=out)
    return tribe_list["list"]


def check_tribe_entries(names):
    """For each 'tribe:' line: does it name a real tribe (by name or ticker)? Suggest close ones when not."""
    lines = [n[6:].strip() for n in names if n.lower().startswith("tribe:")]
    if not lines:
        return []
    try:
        tl = all_tribes()
    except Exception as e:
        return [{"entry": x, "ok": None, "note": "could not reach CCP's tribe list to check"} for x in lines]
    by = {}
    for t in tl:
        by.setdefault(t["name"].lower(), t)
        if t["ticker"]:
            by.setdefault(t["ticker"].lower(), t)
    out = []
    for x in lines:
        t = by.get(x.lower())
        if t:
            out.append({"entry": x, "ok": True, "name": t["name"], "ticker": t["ticker"]})
        else:
            keys = list(by)
            close = difflib.get_close_matches(x.lower(), keys, n=3, cutoff=0.6)
            sug = []
            for k in close:
                tt = by[k]
                lab = f'{tt["name"]} [{tt["ticker"]}]' if tt["ticker"] else tt["name"]
                if lab not in sug:
                    sug.append(lab)
            out.append({"entry": x, "ok": False, "suggest": sug})
    return out


def tribe_worker():
    """One lookup at a time, off the poll thread, so a slow chain read never stalls the overview."""
    if tribes["mine"] is None:
        t = gp.call("get_tribe")
        if t.get("tribe_id"):
            tribes["mine"] = str(t["tribe_id"]); tribe_name(t["tribe_id"])
    while tribes["queue"]:
        pid = tribes["queue"].pop(0)
        try:
            tid = lookup_tribe(pid)
            if tid is not None:
                tribe_name(tid)
            tribes["pilots"][pid] = {"tribe": str(tid) if tid is not None else None, "t": time.time(),
                                     "status": "ok" if tid is not None else "none"}
        except Exception as e:
            tribes["pilots"][pid] = {"tribe": None, "t": time.time() - TRIBE_TTL + RETRY_S, "status": "error",
                                     "error": str(e)[:120]}
        time.sleep(0.3)
    try:
        json.dump({"pilots": tribes["pilots"], "names": tribes["names"]}, open(TRIBE_FILE, "w", encoding="utf-8"))
    except Exception:
        pass
    tribes["busy"] = False


def tribe_of(pid):
    """Cached tribe for a pilot id (queues a look-up when missing or stale).
    status: ok | pending (not looked up yet) | none (no record on chain) | error (look-up failed, retry_s)."""
    if not pid:
        return None
    pid = str(pid)
    c = tribes["pilots"].get(pid)
    if (c is None or time.time() - c["t"] > TRIBE_TTL) and pid not in tribes["queue"]:
        tribes["queue"].append(pid)
    if tribes["queue"] and not tribes["busy"]:
        tribes["busy"] = True
        threading.Thread(target=tribe_worker, daemon=True).start()
    if not c:
        return {"status": "pending"}
    st = c.get("status") or ("ok" if c.get("tribe") else "none")
    if st == "error":
        return {"status": "error", "retry_s": max(0, int(c["t"] + TRIBE_TTL - time.time())), "error": c.get("error")}
    if not c.get("tribe"):
        return {"status": "none"}
    n = tribes["names"].get(c["tribe"]) or {}
    return {"status": "ok", "id": c["tribe"], "name": n.get("name") or c["tribe"], "ticker": n.get("ticker") or "",
            "mine": c["tribe"] == tribes["mine"], "named": bool(n)}


# ---------- known hostiles (KOS list) ----------
# One pilot name per line in hostiles.txt (case ignored, # starts a comment), so a tribe can share the same file.
# A ship whose pilot is on the list is flagged kos; the page raises an alarm when one comes on grid.
HOSTILES_FILE = os.path.join(DATA, "hostiles.txt")
hostiles = {"mtime": None, "names": [], "keys": frozenset()}


def load_hostiles():
    try:
        mt = os.path.getmtime(HOSTILES_FILE)
    except OSError:
        hostiles.update(mtime=None, names=[], keys=frozenset()); return
    if mt == hostiles["mtime"]:
        return
    names = []
    with open(HOSTILES_FILE, encoding="utf-8") as f:
        for line in f:
            n = norm_hostile(line)
            if n and n.lower() not in {x.lower() for x in names}:
                names.append(n)
    hostiles.update(mtime=mt, names=names, keys=frozenset(n.lower() for n in names))


def norm_hostile(n):
    n = str(n).split("#")[0].strip()[:80]
    if n.lower().startswith("tribe:"):
        n = "tribe: " + n[6:].strip()
    return n


def save_hostiles(names):
    seen, out = set(), []
    for n in names:
        n = norm_hostile(n)
        if n and n.lower() not in seen:
            seen.add(n.lower()); out.append(n)
    with open(HOSTILES_FILE, "w", encoding="utf-8") as f:
        f.write("# OVERVIEW//GHOST known hostiles: one pilot name per line\n" + "".join(n + "\n" for n in out))
    hostiles["mtime"] = None; load_hostiles()
    return hostiles["names"]


# Alarm sounds: arrival plays when a hostile comes on grid, swarm when 2 or more are on grid.
# The user's own file (DATA/alarm-<kind>.*, set with Choose sound) wins; else the bundled default (sounds/<kind>.*):
# arrival = Pixabay notification (Pixabay Content License), swarm = the author's own clip.
SOUND_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".ogg": "audio/ogg"}
SOUND_KINDS = ("arrival", "swarm")
SOUND_MAX = 5 * 1024 * 1024


def own_sound(kind):
    for ext in SOUND_TYPES:
        f = os.path.join(DATA, f"alarm-{kind}{ext}")
        if os.path.isfile(f):
            return f
    return None


def sound_file(kind):
    if kind not in SOUND_KINDS:
        return None
    f = own_sound(kind)
    if f:
        return f
    for ext in SOUND_TYPES:
        f = os.path.join(RES, "sounds", f"{kind}{ext}")
        if os.path.isfile(f):
            return f
    return None


def sounds():
    out = {}
    for k in SOUND_KINDS:
        f = sound_file(k)
        if f:
            out[k] = f"/sound/{k}?v={int(os.path.getmtime(f))}"
    out["own"] = [k for k in SOUND_KINDS if own_sound(k)]
    return out


def set_sound(kind, name, b64):
    """Save the user's chosen file as their alarm (or clear it with b64 None to go back to the default)."""
    if kind not in SOUND_KINDS:
        return {"code": "bad_kind"}
    ext = os.path.splitext(name or "")[1].lower()
    if b64 is not None and ext not in SOUND_TYPES:
        return {"code": "bad_type", "message": "use an .mp3, .m4a, .wav or .ogg file"}
    raw = base64.b64decode(b64) if b64 is not None else None
    if raw is not None and len(raw) > SOUND_MAX:
        return {"code": "too_big", "message": "sound files up to 5 MB"}
    for e in SOUND_TYPES:   # one file per alarm
        f = os.path.join(DATA, f"alarm-{kind}{e}")
        if os.path.isfile(f):
            os.remove(f)
    if raw is not None:
        with open(os.path.join(DATA, f"alarm-{kind}{ext}"), "wb") as fh:
            fh.write(raw)
    return {"sounds": sounds()}


# ---------- shared list: a text file at a URL (the tribe's Discord sync, a GitHub file...), read every 5 min ----------
SHARED_URL_FILE = os.path.join(DATA, "hostiles-url.txt")
SHARED_S = 300
SHARED_MAX = 256 * 1024
shared = {"url": "", "names": [], "keys": frozenset(), "t": 0, "status": "", "thread": False, "wake": threading.Event()}


def fetch_shared():
    url = shared["url"]
    if not url:
        shared.update(names=[], keys=frozenset(), status="", t=0); return
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "OverviewGhost", "Cache-Control": "no-cache"})
        with urllib.request.build_opener(pl.SecureOnly).open(req, timeout=10) as r:
            raw = r.read(SHARED_MAX + 1)
        if len(raw) > SHARED_MAX:
            raise ValueError("file too big (over 256 KB)")
        names, seen = [], set()
        for line in raw.decode("utf-8", "replace").splitlines():
            n = norm_hostile(line)
            if n and n.lower() not in seen:
                seen.add(n.lower()); names.append(n)
        shared.update(names=names, keys=frozenset(seen), t=time.time(), status="ok")
    except Exception as e:
        shared["status"] = f"could not read it: {getattr(e, 'reason', None) or e}"   # keep the last good list


def shared_loop():
    while True:
        fetch_shared()
        shared["wake"].wait(SHARED_S)
        shared["wake"].clear()


def start_shared():
    if shared["thread"]:
        return
    try:
        url = open(SHARED_URL_FILE, encoding="utf-8").read().strip()
        if url.lower().startswith("http://") and not pl.safe_url(url):      # saved before only https was taken: the same list, read safely
            url = "https://" + url[7:]
        shared["url"] = url
    except OSError:
        pass
    shared["thread"] = True
    threading.Thread(target=shared_loop, daemon=True).start()


def set_shared_url(url):
    url = (url or "").strip()
    if url and not pl.safe_url(url):
        return {"code": "bad_url", "message": "the shared list URL must start with https://"}
    with open(SHARED_URL_FILE, "w", encoding="utf-8") as f:
        f.write(url)
    shared["url"] = url
    start_shared()
    fetch_shared()
    return {"shared": shared_info()}


def shared_info():
    nt = sum(1 for n in shared["names"] if n.lower().startswith("tribe:"))
    return {"url": shared["url"], "pilots": len(shared["names"]) - nt, "tribes": nt, "status": shared["status"],
            "age_s": int(time.time() - shared["t"]) if shared["t"] else None}


def flag_hostiles(objs):
    load_hostiles()
    start_shared()
    on_grid = []
    keys = hostiles["keys"] | shared["keys"]
    tkeys = {k[6:].strip() for k in keys if k.startswith("tribe:")}
    own_t = {k[6:].strip() for k in hostiles["keys"] if k.startswith("tribe:")}
    for o in objs:
        pn = o.get("pilot_name")
        by_name = bool(pn) and pn.lower() in keys
        by_tribe = bool(o.get("tribe")) and (o["tribe"].lower() in tkeys or (o.get("tribe_ticker") or "").lower() in tkeys)
        o["kos"] = by_name or by_tribe
        o["kos_why"] = "pilot" if by_name else ("tribe" if by_tribe else None)
        # only on the shared list: the right-click menu can't remove it (edit the Discord pin instead)
        if by_name:
            o["kos_shared"] = pn.lower() not in hostiles["keys"]
        elif by_tribe:
            o["kos_shared"] = not (o["tribe"].lower() in own_t or (o.get("tribe_ticker") or "").lower() in own_t)
        if o["kos"] and not o.get("ghost"):
            on_grid.append({"name": pn, "ball_id": str(o.get("ball_id")), "distance": o.get("distance"),
                            "ticker": o.get("tribe_ticker") or "", "why": o["kos_why"]})
    return on_grid


pilots = {"t": 0, "balls": frozenset(), "ships": []}
PILOTS_S = 10             # re-read who flies what at least this often, or at once when a new ship appears


def merge_pilots(objs):
    """list_ships names who flies each ship (pilot_name) and who owns it; the overview only has the hull's name."""
    ships_now = frozenset(str(o.get("ball_id")) for o in objs
                          if any(w in ((o.get("type_name") or "") + (o.get("group_name") or "")).lower()
                                 for w in ("assembly", "modular", "ship")))
    if not (ships_now <= pilots["balls"]) or time.time() - pilots["t"] >= PILOTS_S:
        r = gp.call("list_ships")
        if "ships" in r:
            pilots.update(t=time.time(), balls=ships_now, ships=r["ships"])
    r = {"ships": pilots["ships"]}
    if pilots["ships"]:
        crew.read(gp.call)
    by_ball = {str(o.get("ball_id")): o for o in objs}
    for sh in r.get("ships") or []:
        o = by_ball.get(str(sh.get("ball_id")))
        if o is None or sh.get("npc"):
            continue
        o["player"] = True
        o["pilot_name"] = sh.get("pilot_name")
        o["owner_name"] = sh.get("owner_name") or None
        o["iff"] = sh.get("iff")
        o["pilot_id"] = sh.get("pilot_id")
        tr = tribe_of(sh.get("pilot_id"))
        if tr:
            o["tribe_status"] = tr["status"]
            if tr["status"] == "ok":
                o["tribe"], o["tribe_ticker"], o["own_tribe"] = tr["name"], tr["ticker"], tr["mine"]
            elif tr["status"] == "error":
                o["tribe_retry"] = tr["retry_s"]
        o["empty"] = sh.get("pilot_name") is None
        if crew.has(sh.get("owner_id")) or crew.has(sh.get("pilot_id")) or sh.get("iff") == "friendly":
            o["own_tribe"] = True         # assemblies too: Fire and the menu refuse them


def merge_collidables(objs, ship):
    by_ball = {str(o.get("ball_id")): o for o in objs}
    own = ship.get("radius") or 0
    for c in collidables(ship):
        b = str(c.get("ball_id"))
        if b == str(ship.get("ball_id")) or is_effect(c):
            continue
        surf = max(0.0, (c.get("gap") or 0) - own)  # gap is from our centre; make it surface-to-surface like the overview
        o = by_ball.get(b)
        if o is None and is_invisible(c):
            continue
        if o is None:
            tn = c.get("type_name") or ""
            o = {"ball_id": b, "type_name": tn or "Unnamed hull", "name": "",
                 "group_name": "Set dressing" if not tn else "Collidable", "distance": surf, "scenery": True}
            objs.append(o)
            by_ball[b] = o
        o["collide"] = True
        o["radius"] = c.get("radius")
        o["hull_gap"] = surf
    objs.sort(key=lambda o: o.get("distance") if o.get("distance") is not None else 1e30)


# ---------- remembered ships: a d-scan resolves a blob, then it drops back to a signature ----------
REMEMBER_S = 600          # keep a lost ship this long after it was last placed (resolved or on a matched signature)
MATCH_MIN_M = 20000       # a signature within its blur (or this, if bigger) of where the ship was counts as that ship
memory = {}               # ball_id -> {"obj": last row, "pos": [x,y,z], "t": time placed, "sys": system}


def world_dir(az, el):
    """list_overview's bearing is in world axes: azimuth = atan2(z, x), elevation = asin(y)."""
    a, e = math.radians(az), math.radians(el)
    return [math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)]


def _sig_fields(sg):
    d = sg.get("direction") or sg.get("world_direction") or [0, 0, 0]
    blur = sg.get("blur_radius") or sg.get("blur") or sg.get("radius") or 0
    sid = sg.get("scan_id") or sg.get("id") or sg.get("signature_id")
    return d, sg.get("distance") or 0, blur, sid


def remember_and_match(objs, ship, sigs, now, known=None):
    """Remember where each player ship was while resolved; when it drops back to a blob, keep its row on the
    matching signature (or as last seen) instead of letting it vanish. Unmatched blobs get rows of their own.
    known: scan_id -> what the signature memory has on it."""
    me = ship.get("position") or [0, 0, 0]
    sysid = ship.get("solar_system_id")
    here = {str(o.get("ball_id")) for o in objs}
    for o in objs:
        if o.get("player") and o.get("azimuth") is not None and o.get("distance") is not None:
            u = world_dir(o["azimuth"], o["elevation"])
            memory[str(o["ball_id"])] = {"obj": dict(o), "pos": [me[i] + u[i] * o["distance"] for i in range(3)],
                                         "t": now, "sys": sysid}
    blobs = []
    for sg in sigs:
        d, dist, blur, sid = _sig_fields(sg)
        blobs.append({"sg": sg, "pos": [me[i] + d[i] * dist for i in range(3)], "dist": dist, "dir": d,
                      "blur": blur, "sid": sid, "used": False})
    for b, m in list(memory.items()):
        if m["sys"] != sysid or now - m["t"] > REMEMBER_S:
            memory.pop(b); continue
        if b in here:
            continue
        best = None
        for bl in blobs:
            if bl["used"]:
                continue
            gap = math.dist(bl["pos"], m["pos"])
            if gap <= max(bl["blur"] * 1.5, MATCH_MIN_M) and (best is None or gap < best[0]):
                best = (gap, bl)
        row = dict(m["obj"])
        row.pop("rate", None); row.pop("collide", None)
        if best:
            bl = best[1]; bl["used"] = True
            m["pos"], m["t"] = bl["pos"], now
            row.update(distance=bl["dist"], ghost="sig", scan_id=bl["sid"], blur=bl["blur"],
                       azimuth=round(math.degrees(math.atan2(bl["dir"][2], bl["dir"][0])), 1),
                       elevation=round(math.degrees(math.asin(max(-1, min(1, bl["dir"][1])))), 1))
        else:
            row.update(distance=math.dist(me, m["pos"]), ghost="lost", seen_s=int(now - m["t"]))
        objs.append(row)
    for bl in blobs:
        if bl["used"]:
            continue
        sg, k = bl["sg"], (known or {}).get(str(bl["sid"]))
        objs.append({"ball_id": f"sig:{bl['sid']}", "type_name": "Signature", "group_name": "Signature",
                     "name": sg.get("title") or "Signature", "distance": bl["dist"], "ghost": "blob",
                     "scan_id": bl["sid"], "blur": bl["blur"], "count": sg.get("count"), "bars": sg.get("bars"),
                     "mem": k["id"] if k else None, "known": sigmem.label(k) if k else "", "hint": sig_memory.hint(k) if k else "",
                     "azimuth": round(math.degrees(math.atan2(bl["dir"][2], bl["dir"][0])), 1),
                     "elevation": round(math.degrees(math.asin(max(-1, min(1, bl["dir"][1])))), 1)})
    objs.sort(key=lambda o: o.get("distance") if o.get("distance") is not None else 1e30)


SIG_S = 6                 # signatures change slowly: read them every 6 s, not every pass
sigs = {"t": 0, "list": []}
sig_memory = sigmem.Memory(os.path.join(DATA, "signatures.json"))     # every signature seen, per system; stays on this PC
sig_known = {}            # scan_id -> remembered entry, for the signatures live right now


SITE_NEAR_M = 2e7          # the nearest site is where you are when it is this close (20,000 km; sites of one belt are far more apart)
SITE_ASK_S, SITE_TRIES = 60, 3      # the game lists cast targets slowly: asked beside the overview, seldom, and not for ever at one spot
sig_site = {"sys": None, "pos": None, "name": None, "t": 0, "tries": 0, "busy": False}


def site_here(ship):
    """The name of the site the ship is at, or None while it isn't known. Asks the game once per spot, on its own thread."""
    s, pos, sysid, now = sig_site, ship.get("position"), ship.get("solar_system_id"), time.time()
    if not pos or not sysid:
        return None
    if s["sys"] != sysid or math.dist(s["pos"], pos) > SITE_NEAR_M:
        s.update(sys=sysid, pos=pos, name=None, tries=0)
    if s["name"] is None and not s["busy"] and s["tries"] < SITE_TRIES and now - s["t"] > (SITE_ASK_S if s["tries"] else 0):
        s.update(busy=True, t=now, tries=s["tries"] + 1)
        threading.Thread(target=on_own_client(ask_site), args=(client["pid"], sysid, pos), daemon=True).start()
    return s["name"]


def ask_site(pid, sysid, pos):
    try:
        rows = [t for t in gp.call("list_cast_targets").get("targets") or [] if int(t.get("target_id") or 0) >= SITE_IDS and t.get("distance") is not None]
        best = min(rows, key=lambda t: t["distance"], default=None)
        if best and best["distance"] <= SITE_NEAR_M and best.get("name") and client["pid"] == pid and sig_site["sys"] == sysid and sig_site["pos"] == pos:
            sig_site["name"] = str(best["name"])[:60]
    except Exception:                     # only a name: never worth a message
        pass
    finally:
        sig_site["busy"] = False


def note_signatures(pid, ship, ship_t, seen, whole, now):
    """Read the signatures when it's time, and let the memory work out what appeared and what went away.
    seen: the overview's own rows, before hulls and remembered ships are added to them."""
    global sig_known
    if client["pid"] != pid:              # you picked another character while the grid was being read
        return
    fresh, dt = None, 0.0
    if now - sigs["t"] >= SIG_S:
        r, t0 = gp.call("list_signatures"), time.time()
        if client["pid"] != pid:          # another character by now: its signatures don't belong to this ship's spot
            return
        fresh = r.get("signatures")
        sigs.update(t=now, list=fresh or [])
        dt = t0 - ship_t
    try:
        near = any((_sig_fields(s)[1] or 0) <= sigmem.SITE_M for s in fresh or [])      # only a grid with signatures needs its site's name
        sig_known = sig_memory.observe(ship, seen, fresh, now, dt, whole, ship.get("solar_system_name"), site_here(ship) if near else None)
    except Exception as e:                # never worth losing the overview over
        sig_known = {}
        sig_memory.error = f"signature memory: {type(e).__name__}: {e}"


# ---------- remembered rocks ----------
rock_memory = rm.Memory(os.path.join(DATA, "rocks-seen.json"))     # every rock and rift listed, per system; stays on this PC
ROCK_SCAN_S = 10          # look at one rock's analysis this often...
ROCK_SCAN_M = 15000       # ...of those close enough to have been analyzed from here
rock_scans = {"t": 0, "at": {}}       # when each rock's analysis was last looked at


def mined_view():
    f, log = damage.mined(client["name"])
    return mine_ticks.view(client["pid"], log, f)


def note_mining(pid, ship, now):
    """Keep the mining log for what you mine by hand."""
    try:
        hand_mining.observe(pid, ship, now, bool(mining.d(pid)["on"] or cut.d(pid)["on"]))
        hand_mining.error = ""
    except Exception as e:                # never worth losing the overview over
        hand_mining.error = f"mining by hand: {type(e).__name__}: {e}"


def note_rocks(pid, ship, seen, whole, now):
    """Remember the rocks on the list and what your Material Analyzer found on them, and put that on their rows."""
    try:
        got = rock_memory.observe(ship, seen, now, whole, ship.get("solar_system_name"))
        near = [o for o in seen if o.get("group_name") == "Asteroid" and not o.get("ghost") and (o.get("distance") or 1e9) <= ROCK_SCAN_M]
        if near and now - rock_scans["t"] >= ROCK_SCAN_S:
            at = rock_scans["at"] = {b: t for b, t in rock_scans["at"].items() if b in got}
            b = str(min(near[:12], key=lambda o: at.get(str(o["ball_id"]), 0))["ball_id"])       # the one not looked at the longest
            rock_scans["t"] = at[b] = now
            r = gp.call("get_rock_analysis", ball_id=b)
            me, d = gp.call("get_ship_state").get("position"), gp.call("get_direction", ball_id=b)
            if client["pid"] == pid:
                rock_memory.scanned(b, r)
                if me and d.get("centre_distance") and "direction" in d and (ship.get("speed") or 0) < 100:
                    rock_memory.placed(b, [me[i] + d["direction"][i] * d["centre_distance"] for i in range(3)])
        for o in seen:
            e = got.get(str(o.get("ball_id")))
            if e:
                o["rock"], o["mix"], o["holds"], o["mapped"] = e["id"], e["mix"], rm.holds(e["mix"]), len(e["map"])
    except Exception as e:                # never worth losing the overview over
        rock_memory.error = f"rock memory: {type(e).__name__}: {e}"


ROCK_SHORT_M = 5000       # Go to a remembered rock ends this far from it: beside it, not in it


def rock_stop(e, me):
    u = _norm([me[i] - e["pos"][i] for i in range(3)])
    return {"name": e["name"], "sys": e["sys"], "sys_name": e["sys_name"], "pos": [e["pos"][i] + u[i] * ROCK_SHORT_M for i in range(3)]}


my_sentries = sentries.Book(os.path.join(DATA, "sentries.json"))      # where your own sentries stand, in this system and others


def note_sentries(pid, ship, objs, now):
    """Marks your own sentries on the overview (Fire leaves them alone) and remembers where they are."""
    try:
        my_sentries.observe(pid, ship, objs, now, lambda: gp.call("list_my_structures"), ship.get("solar_system_name"))
        if my_sentries.lacks_site(pid):
            name = site_here(ship)
            if name:
                my_sentries.at_site(pid, name, now)
    except Exception as e:                # never worth losing the overview over
        my_sentries.error = f"sentries: {type(e).__name__}: {e}"


def sentry_rows():
    names = {p["sys"]: p["sys_name"] for p in own_places.list if p.get("sys_name")}
    return {"rows": my_sentries.rows(client["pid"], {**names, **{k: v for k, v in list(sys_names.items()) if v}}), "error": my_sentries.error}


# ---------- the assemblies of this system ----------
# Three sources: parked ones remembered from the overview, structures your transponder matches and your own structures. The game gives the
# last two for the whole system, but is only asked while the Structures tab is open.
ASM_S, ASM_RETRY_S = 60, 10
my_asm = assemblies.Book(os.path.join(DATA, "assemblies.json"))
asm_list = {"pid": None, "sys": None, "t": 0.0, "tried": 0.0, "rows": [], "busy": False, "error": ""}


def note_assemblies(ship, objs, complete, now):
    try:
        my_asm.observe(ship, objs, complete, now)
    except Exception as e:                # never worth losing the overview over
        my_asm.error = f"assemblies: {type(e).__name__}: {e}"


def asm_view(is_open):
    s, sysid, now = asm_list, (state.get("ship") or {}).get("solar_system_id"), time.time()
    here = bool(sysid) and (s["pid"], s["sys"]) == (client["pid"], sysid)
    if is_open and sysid and not s["busy"] and (not here or now - s["t"] > ASM_S) and now - s["tried"] > ASM_RETRY_S:
        s.update(busy=True, tried=now)
        threading.Thread(target=on_own_client(ask_asm), args=(client["pid"], sysid), daemon=True).start()
    mine = my_asm.rows(sysid)
    shown = {r["id"][4:] for r in mine} | {str(o.get("item_id")) for o in state.get("objects") or []}      # each only once
    return {"rows": mine + [r for r in (s["rows"] if here else []) if r["id"][4:] not in shown], "error": my_asm.error or s["error"]}


def ask_asm(pid, sysid):
    s = asm_list
    try:
        got, bad, seen = [], "", set()
        for c in ("list_visible_structures", "list_my_structures"):
            r = gp.call(c)
            if not isinstance(r.get("structures"), list):
                bad = "the game didn't list the structures: trying again"
                continue
            for x in r["structures"]:
                i = str(x.get("item_id") or "")
                if not i or i in seen or sentries.is_sentry(x) or c == "list_my_structures" and x.get("solar_system_id") != sysid:
                    continue
                seen.add(i)
                yours = c == "list_my_structures" or bool(x.get("yours") or x.get("mine"))
                got.append({"id": "vis:" + i, "name": str(x.get("name") or x.get("type_name") or x.get("type") or "Structure")[:80], "owner": "yours" if yours else "matches your transponder",
                            "own": yours, "sys": sysid, "d": x.get("distance"), "state": x.get("state") if x.get("state") not in (None, "unspecified") else ""})
        if client["pid"] == pid and (state.get("ship") or {}).get("solar_system_id") == sysid:
            if bad and (s["pid"], s["sys"]) != (pid, sysid):
                s.update(rows=[])
            s.update(pid=pid, sys=sysid, error=bad, **({} if bad else {"rows": got, "t": time.time()}))
    except Exception as e:
        s["error"] = f"structures: {type(e).__name__}: {e}"
    finally:
        s["busy"] = False


def asm_spot(eid):
    """One of these as the rest of the app takes a spot, or None when it isn't known where it is."""
    ship = state.get("ship") or {}
    if eid.startswith("asm:"):
        e = my_asm.get(eid)
        return e and dict(e, sys_name=(system_name(e["sys"]) if e["sys"] else "") or "", holds="")
    r = next((x for x in asm_list["rows"] if x["id"] == eid), None)
    if not r or r["sys"] != ship.get("solar_system_id") or asm_list["pid"] != client["pid"]:
        return None
    at = seen_at(r["id"][4:])
    return at and {"id": eid, "name": r["name"], "sys": r["sys"], "sys_name": ship.get("solar_system_name") or "", "holds": "", "pos": at[0], "skin": at[1]}


def seen_at(ball):
    """(centre of a thing the game can point at, how far its surface is from there), or None."""
    me, d = gp.call("get_ship_state").get("position"), gp.call("get_direction", ball_id=ball)
    if not me or "direction" not in d or d.get("distance") is None:
        return None
    cd = d.get("centre_distance") or d["distance"]
    return [me[i] + d["direction"][i] * cd for i in range(3)], max(0.0, cd - d["distance"])


# ---------- Cast to (right-click; warp_* in the code, there is no warp in the game): land a chosen distance from anything ----------
WARP_KM = range(10, 101, 10)
WARP_DONE_M = 3000        # after a Leap: near enough


def warp_ref(ref):
    """What the menu was opened on: {name, sys, pos, skin}. ValueError says why not."""
    ref, here = str(ref or ""), (state.get("ship") or {}).get("solar_system_id")
    kind, _, rest = ref.partition(":")
    if kind == "ball":
        row = next((o for o in state.get("objects") or [] if str(o.get("ball_id")) == rest), None)
        at = seen_at(rest) if row and rest.isdigit() else None
        e = at and {"name": row.get("pilot_name") or row.get("name") or row.get("type_name") or "it", "sys": here, "pos": at[0], "skin": at[1]}
    elif kind == "place":
        e = own_places.get(rest) or tribe_places.get(rest)
    elif kind == "sig":
        e = sig_memory.get(rest); e = e and dict(e, name=e.get("title") or e.get("name") or "the signature")
    elif kind == "site":
        e = site_spot(rest); at = e and seen_at(rest); e = at and dict(e, pos=at[0], skin=at[1])
    elif kind in ("asm", "vis"):
        e = asm_spot(ref)
    elif kind == "sentry":
        e = my_sentries.get(client["pid"], ref)
    else:
        e = rock_memory.get(ref)
    if not e or not e.get("pos"):
        raise ValueError("can't tell where that is right now: try again")
    if e["sys"] != here:
        raise ValueError(f"{e['name']} is in another system")
    return e


def warp_spot(ref, km):
    """The spot km from the thing's surface, on your side of it."""
    if isinstance(km, bool) or km not in WARP_KM:
        raise ValueError("pick 10 to 100 km")
    e, me = warp_ref(ref), gp.call("get_ship_state").get("position")
    if not me:
        raise ValueError("no ship position")
    gap, d = (e.get("skin") or 0) + km * 1000.0, math.dist(me, e["pos"])
    u = [(me[i] - e["pos"][i]) / d for i in range(3)] if d > 1 else [0.0, 1.0, 0.0]
    return {"name": f"{km} km from {e['name']}", "sys": e["sys"], "sys_name": "", "pos": [e["pos"][i] + u[i] * gap for i in range(3)], "exact": True,
            "of": e["name"], "thing": e["pos"], "skin": e.get("skin") or 0}, me


def warp_cmd(cmd, req):
    ref, km = req.get("ref"), req.get("km")
    try:
        p, me = warp_spot(ref, km)
    except ValueError as e:
        return {"code": "no_warp", "message": str(e)}
    far = math.dist(me, p["pos"])
    if cmd == "warp_check":
        if far <= CAST_MIN_M:
            return {"near": True}
        q = sun_quote(p, me); q["risks"] += hull_risk()
        if q.get("arrival") is not None and not ap.whole(q):
            q["risks"].append(f"only {q['arrival']:.1%} likely to arrive whole")
        return {"near": False, "leap": far <= GOTO_MAX_M, "name": p["name"], "quote": q}
    if job["running"]:
        return {"code": "busy", "message": "already travelling: Stop first"}
    job.update(running=True, stop=False, status=f"going to {p['name']}")
    if str(ref).startswith("ball:") and far <= CAST_MIN_M and math.dist(me, p["thing"]) - p["skin"] > km * 1000:
        go, args = leap_to, (str(ref)[5:], km * 1000.0)      # follows it if it moves
    else:
        go, args = warp_to, (p,)
    threading.Thread(target=on_own_client(go), args=args, daemon=True).start()
    return {"started": True}


def warp_to(p):
    """Land the chosen distance from something: a cast over 400 km, a Leap below, at normal speed for the last bit of a short trip."""
    job.update(running=True, stop=False)
    try:
        def at():
            sh = gp.call("get_ship_state")
            if "position" not in sh:
                raise RuntimeError("no ship position")
            if sh.get("solar_system_id") != p["sys"]:
                raise RuntimeError(f"{p['of']} is in another system")
            return sh["position"]
        off = lambda: math.dist(at(), p["pos"])
        end = lambda: jlog(f"{max(0, math.dist(at(), p['thing']) - p['skin']) / 1000:,.1f} km from {p['of']}")
        d = off()
        if d > CAST_MIN_M:
            why = cast_there(p)
            if job["stop"]:
                return
            d = off()
            if why and d > GOTO_MAX_M:
                return jlog(f"can't cast to {p['name']}: {why}")
            if why:
                jlog(f"no cast ({why}): Leaping instead")
            elif d <= LEAP_MIN_M or d > GOTO_MAX_M:
                return end()
        if d > LEAP_MIN_M:
            leap_point(p["pos"])
            if job["stop"]:
                return
            d = off()
            if d > LEAP_MIN_M * 1.5:
                gp.call("stop")
                return jlog(f"stopped {d / 1000:,.0f} km short: {job['status']}")
        if d > WARP_DONE_M:
            r = gp.call("fly_to", ball_id=0, x=p["pos"][0], y=p["pos"][1], z=p["pos"][2], distance=100, go_around=True)
            if r.get("code"):
                return jlog("can't fly there: " + str(plain_error(r).get("message", r["code"])))
            jlog(f"{d / 1000:,.1f} km to go: flying the last bit")
            time.sleep(2)
            while not job["stop"]:
                fi = gp.call("get_flight_input")
                if not fi.get("code") and not (fi.get("guided") or {}).get("flight"):
                    break
                time.sleep(2)
        if not job["stop"]:
            end()
    except Exception as e:
        jlog(f"stopped on error: {e}")
    finally:
        job["running"] = False
        if job["stop"]:
            jlog("stopped")


# ---------- what the page remembers ----------
# The app's window is a private one: it forgets its own storage when it closes. So the page's settings (columns, widths,
# sorting, distances...) are kept here, and handed back before the page starts.
PAGE_FILE, PAGE_MAX = os.path.join(DATA, "page.json"), 60000
page_lock = threading.Lock()


def page_save(ui):
    if not isinstance(ui, dict) or len(json.dumps(ui)) > PAGE_MAX:
        return {"code": "bad_request", "message": "those settings can't be saved"}
    with page_lock:
        tmp = PAGE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ui, f)
        os.replace(tmp, PAGE_FILE)
    return {"saved": True}


def page_js():
    """A script for the top of the page: fills an empty storage with what was saved."""
    try:
        with open(PAGE_FILE, encoding="utf-8") as f:
            ui = json.load(f)
        if not isinstance(ui, dict):
            return ""
    except (OSError, ValueError):
        return ""
    return "if (!localStorage.getItem('gp-overview')) localStorage.setItem('gp-overview', " + json.dumps(json.dumps(ui)) + ");"


# ---------- the sites you can cast to ----------
SITES_S, SITES_SOON_S, SITES_MOVED_M = 60, 6, 1e9      # the list is read this often while it is open, and sooner once you are somewhere else
SITES_OPEN_S = 8
SITES_LANDED_M, SITES_SLOW = 3e5, 1e5      # moved this far and no longer casting (m/s): see which site you are at, also with the list closed
site_visits = sites.Visits(os.path.join(DATA, "site-visits.json"))
site_list = {"pid": None, "sys": None, "pos": None, "t": 0.0, "tried": 0.0, "rows": [], "facts": {}, "busy": False, "open": 0.0, "error": ""}


def sites_view(is_open):
    """For the page: the sites of this system. Starts a fresh reading on its own thread when it is time for one."""
    s, ship, now = site_list, state.get("ship") or {}, time.time()
    sysid, pos = ship.get("solar_system_id"), ship.get("position")
    if is_open:
        s["open"] = now
    here = bool(sysid) and s["sys"] == sysid and s["pid"] == client["pid"]
    if sysid and pos and ship.get("in_space") and not s["busy"]:
        landed = here and math.dist(s["pos"], pos) > SITES_LANDED_M and (ship.get("speed") or 0) < SITES_SLOW
        stale = not here or landed or (is_open and (now - s["t"] > SITES_S or math.dist(s["pos"], pos) > SITES_MOVED_M
                                          or any(r["kind"] == "Site" and r["id"] not in s["facts"] for r in s["rows"])))
        if stale and now - s["tried"] > SITES_SOON_S:
            s.update(busy=True, tried=now)
            threading.Thread(target=on_own_client(ask_sites), args=(client["pid"], client["name"], sysid, pos), daemon=True).start()
    return {"rows": [dict(r, been=site_visits.when(client["name"], r["id"]), **s["facts"].get(r["id"], {})) for r in s["rows"]] if here else [], "read": here, "error": s["error"]}


def ask_sites(pid, name, sysid, pos):
    s = site_list
    try:
        same = lambda: client["pid"] == pid and (state.get("ship") or {}).get("solar_system_id") == sysid
        rows = sites.read(gp.call)
        if not same():
            return
        if rows is None:
            s["error"] = "the game didn't list any sites: trying again"
            return
        if s["sys"] != sysid or s["pid"] != pid:
            s["facts"] = {}
        else:                             # the game leaves out what is within 10 km: a site that is gone from the list may be the one you are at
            ids = {r["id"] for r in rows}
            for r in [r for r in s["rows"] if r["kind"] == "Site" and r["id"] not in ids][:5]:
                d = gp.call("get_direction", ball_id=r["id"]).get("distance")
                if d is not None and d < sites.NEAR_M:
                    rows.insert(0, dict(r, d=d))
            if not same():
                return
        s.update(pid=pid, sys=sysid, pos=pos, t=time.time(), rows=rows, error="")
        site_visits.mark(name, rows)
        for r in rows:                    # once per site, and only while somebody looks at the list
            if r["kind"] != "Site" or r["id"] in s["facts"]:
                continue
            if time.time() - s["open"] > SITES_OPEN_S or not same():
                break
            info = gp.call("get_map_info", item_id=r["id"])
            s["facts"][r["id"]] = sites.facts(info) if not info.get("code") else {}
            time.sleep(0.25)
    except Exception as e:
        s["error"] = f"sites: {type(e).__name__}: {e}"
    finally:
        s["busy"] = False


def site_spot(tid):
    """A listed site as cast_to takes it, or None when it isn't listed or the game can't say where it is."""
    ship = state.get("ship") or {}
    r = next((x for x in site_list["rows"] if str(x["id"]) == tid), None)
    if not r or site_list["sys"] != ship.get("solar_system_id") or site_list["pid"] != client["pid"]:
        return None
    me, d = gp.call("get_ship_state").get("position"), gp.call("get_direction", ball_id=r["id"])
    if not me or "direction" not in d:
        return None
    cd = d.get("centre_distance") or d["distance"]
    return {"id": "site:" + tid, "name": r["name"], "sys": site_list["sys"], "sys_name": ship.get("solar_system_name") or "", "holds": "", "target": r["id"],
            "pos": [me[i] + d["direction"][i] * cd for i in range(3)]}


def cast_site(p):
    """Cast to a site the way the game's cast view does: the game picks the landing spot."""
    job.update(running=True, stop=False)
    try:
        why = cast_there(p)
        if not job["stop"]:
            jlog(f"can't cast to {p['name']}: {why}" if why else f"landed at {p['name']}")
    except Exception as e:
        jlog(f"cast stopped: {e}")
    finally:
        job["running"] = False
        if job["stop"]:
            jlog("stopped")


def sun_blocks(near, passing, q):
    """Must a cast go around that sun? As for gates: always below SUN_FLOWN_M, and below SUN_NEVER_M with any chance of breaking."""
    return passing and (near < SUN_FLOWN_M or near < SUN_NEVER_M and not ap.whole(q))


def note_round(q, me, to, who="cast"):
    """The quote of a cast that goes around a sun: what both casts take, and not ok when the fuel won't do for both."""
    q["notes"].append("goes around the sun with an extra cast")
    if not q["ok"] and not q["settle_s"]:
        return q                                          # it can't cast at all, and that is what the page says
    pilot = ap.Pilot(PilotTools(who), keep=0)
    try:
        via = pilot.way_round(me, to)
        if not via:
            raise ap.Stop("no way around the sun from here: cast somewhere else first")
        c = pilot.round_cost(me, via, to)
        if c["short"]:
            raise ap.Stop(c["short"])
        q.update(fuel_kg=c["fuel"], charge_s=c["charge_s"])
        q["notes"][-1] += ", so this is for both casts"
    except ap.Stop as e:
        q.update(ok=False, settle_s=0, why=str(e))
    return q


def sun_quote(p, me):
    """The cast's quote with what the suns do to it, in words: risks (think twice) and notes (good to know)."""
    q = dict(cast_quote(p, me), risks=[], notes=[])
    try:
        t = MineTools(); suns, to = t.suns() or suns_sure(gp.call("get_ship_state").get("solar_system_id")), p["pos"]
        if sun_blocks(*suns_gap(me, to, suns), q):
            note_round(q, me, to)
        k, line = t.heat_k(), gp.call("get_temperature").get("overheat_at") or 500
        there = sun_heat(k, to, suns) if k and suns else 0
        if there > mn.HOT_K:
            q["risks"].append(f"about {there:,.0f} K there in open sun" + (f", and {line:,.0f} K starts to hurt you" if there > line - mn.OWN_K else ""))
    except Exception as e:
        q["risks"].append("can't see where the suns are right now" if type(e) is LookupError else f"couldn't check the sun ({type(e).__name__})")
    return q


def cast_there(p):
    """cast_to for Go to: looks at every sun first, and goes around one in the way with an extra cast, as the autopilot does.
    Until 2.7.5 it cast straight at a saved place whatever stood between."""
    pilot, turns = ap.Pilot(PilotTools("cast"), keep=0), 0
    try:
        while True:
            sh = pilot.ship(); me, sysid = sh["position"], sh["solar_system_id"]
            suns = suns_sure(sysid)
            near, passing = suns_gap(me, p["pos"], suns)
            close = passing and near < SUN_NEVER_M
            if close or turns:                            # the Capacitors may need filling, and only a full quote tells the chance of breaking
                d = math.dist(me, p["pos"]); part = max(0.0, d - CAST_SHORT_M) / d
                if p.get("exact"):
                    part = 1.0
                aim = {"target": p["target"]} if p.get("target") else {"pos": [me[i] + (p["pos"][i] - me[i]) * part for i in range(3)]}
            if not close or near >= SUN_FLOWN_M and not sun_blocks(near, passing, pilot.ready(aim, p["name"], True)):
                if turns and not close:
                    pilot.ready(aim, p["name"], True)
                return cast_to(p)
            turns += 1
            no = f"the way there runs {near / LIGHT_S:,.0f} light-seconds past a sun"
            if turns > 2:
                return no
            pilot.detour(me, p["pos"], no, p["name"])
    except LookupError:
        return "can't see where the suns are, so it won't cast blind: try again"
    except ap.Stop as e:
        return str(e).replace("the gate", p["name"])


def rmem_cmd(cmd, req):
    if cmd == "rmem_list":
        return {"entries": rock_memory.of_system(int(req.get("sys") or 0))}
    if cmd == "rmem_clear":
        n = rock_memory.clear(int(req.get("sys") or 0))
        return {"note": f"forgot {n} rock{'' if n == 1 else 's'}"}
    eid = str(req.get("id") or "")
    if eid.startswith("sentry:"):
        e = my_sentries.get(client["pid"], eid)
        if not e or not e["pos"]:
            return {"code": "gone", "message": "that sentry's spot isn't known"}
        if cmd not in ("rmem_point", "rmem_quote", "rmem_goto"):
            return {"code": "not_allowed"}
    elif eid.startswith("site:"):
        if cmd not in ("rmem_point", "rmem_quote", "rmem_goto", "rmem_spot"):
            return {"code": "not_allowed"}
        e = site_spot(eid[5:])
        if not e:
            return {"code": "gone", "message": "the game doesn't list that site right now: try again"}
    elif eid.startswith(("asm:", "vis:")):
        if cmd == "rmem_forget" and eid.startswith("asm:"):
            my_asm.forget(eid)
            return {"note": "forgot it"}
        if cmd not in ("rmem_point", "rmem_quote", "rmem_goto", "rmem_spot"):
            return {"code": "not_allowed"}
        e = asm_spot(eid)
        if not e:
            return {"code": "gone", "message": "the game doesn't say where that is right now: try again"}
    else:
        e = rock_memory.get(eid)
    if not e:
        return {"code": "gone", "message": "that rock isn't remembered any more"}
    if cmd == "rmem_forget":
        rock_memory.forget(e["id"])
        return {"note": "forgot " + e["name"]}
    if cmd == "rmem_spot":
        p = pl.make(e["name"], e["holds"], e["sys"], e["sys_name"], e["pos"])
        return {"note": "saved to Places: " + p["name"]} if own_places.add([p]) else \
            {"code": "not_saved", "message": f"not saved: already there, or the list is full ({pl.KEEP_MAX})"}
    if (state.get("ship") or {}).get("solar_system_id") != e["sys"]:
        return {"code": "other_system", "message": f"{e['name']} is in {e['sys_name'] or 'another system'}"}
    if cmd == "rmem_point":
        return point_at(None, e["pos"])
    if cmd == "rmem_quote":
        me = gp.call("get_ship_state").get("position")
        if not me:
            return {"code": "no_position", "message": "no ship position"}
        p = e if e.get("target") else rock_stop(e, me)
        return {"quote": sun_quote(p, me)}
    if cmd == "rmem_goto":
        if job["running"]:
            return {"code": "busy", "message": "already travelling: Stop first"}
        me = (state.get("ship") or {}).get("position")
        if not me:
            return {"code": "no_position", "message": "no ship position"}
        job["running"] = True
        go, to = (cast_site, e) if e.get("target") else (goto_place, rock_stop(e, me))
        threading.Thread(target=on_own_client(go), daemon=True, args=(to,)).start()
        return {"started": True}
    return {"code": "not_allowed"}


def sig_cmd(cmd, req):
    eid = str(req.get("id") or "")
    if cmd == "sig_list":
        return {"entries": sig_memory.of_system(int(req.get("sys") or 0))}
    if cmd == "sig_clear":
        n = sig_memory.clear(int(req.get("sys") or 0))
        return {"note": f"forgot {n} signature{'' if n == 1 else 's'}"}
    e = sig_memory.get(eid)
    if not e:
        return {"code": "gone", "message": "that signature isn't remembered any more"}
    if cmd == "sig_forget":
        sig_memory.forget(eid)
        return {"note": "forgot " + e["title"]}
    if cmd == "sig_point":
        if (state.get("ship") or {}).get("solar_system_id") != e["sys"]:
            return {"code": "other_system", "message": f"{e['title']} is in another system"}
        return point_at(None, e["pos"])
    return {"code": "not_allowed"}


def poll_rest(took, scooping):
    """How long to leave the game alone after a pass. A site full of wrecks makes a pass slow, and going on at once made it
    stutter (a tribemate's report, 2026-12-30): then a pass may take a third of the time at most. Never blind for long, though."""
    return max(0.2, (SCOOP_POLL_S if scooping else POLL_S) - took, min(POLL_REST_MAX_S, 2 * took))


moving = motion.Motion()


def poll():
    global prev
    threading.Thread(target=follow_loop, daemon=True).start()
    while True:
        t0 = time.time()
        wake_poll.clear()
        if not game_running():
            # no game: let go of ghostprotocol.exe (it runs from the game's bin64; holding it can get in the way
            # of the launcher) and don't start it again until a game is up
            gp.restart()
            state.update(ok=False, t=time.time(), ship={}, objects=[], targets=None, need_pair=False,
                         error="game not running")
            time.sleep(3)
            continue
        pick_client()
        want, follow["want"] = follow["want"], None
        if want and follow["on"] and not follow["hold"]:
            switch_client(want)
        now_on = client["pid"]
        check_perms()
        urgent.warm()
        ship = gp.call("get_ship_state")
        ship_t = time.time()
        if ship.get("solar_system_id"):
            ship["solar_system_name"] = system_name(ship["solar_system_id"])
            note_route(now_on, ship["solar_system_id"])
        visit = grid_visit(ship)
        if not ship.get("code"):
            note_mining(now_on, ship, time.time())
        if ship.get("in_space"):
            ov = gp.call("list_overview", limit=500, ships_first=True)
            tg = gp.call("list_targets")
            objs = ov.get("objects") or []
            if client["pid"] != now_on:          # you picked another character during this read: don't mix the two
                continue
            merge_pilots(objs)
            seen = list(objs)
            merge_collidables(objs, ship)
            now = time.time()
            if "objects" in ov:
                note_signatures(now_on, ship, ship_t, seen, not ov.get("truncated"), now)
                note_rocks(now_on, ship, seen, not ov.get("truncated"), now)
                if client["pid"] != now_on:
                    continue
                mine_ticks.sight(now_on, ship.get("solar_system_id"), [o for o in seen if is_pile(o)], bool(mining.d(now_on)["on"] or hand_mining.rec and hand_mining.pid == now_on), now)
            repair_look(now_on)
            note_sentries(now_on, ship, objs, now)
            if "objects" in ov:
                note_assemblies(ship, objs, not ov.get("truncated"), now)
            remember_and_match(objs, ship, sigs["list"], now, sig_known)
            if ship.get("position") and "objects" in ov:
                try:
                    moving.observe((now_on, ship.get("solar_system_id")), ship["position"], ship.get("velocity") or [0, 0, 0], objs, now)
                except Exception:         # only three columns: never worth losing the overview over
                    pass
            kos = flag_hostiles(objs)
            if client["pid"] != now_on:
                continue
            if "objects" in ov:
                gtfo_watch(kos)
            nxt = {}
            for o in objs:
                if o.get("ghost"):
                    continue
                b = str(o.get("ball_id"))
                d = o.get("distance")
                if b in prev and d is not None:
                    pd, pt = prev[b]
                    if now - pt > 0.2:
                        o["rate"] = (d - pd) / (now - pt)  # + opening, - closing
                if d is not None:
                    nxt[b] = (d, now)
            prev = nxt
            err = ov.get("code") if "objects" not in ov else None
            state.update(need_pair=False)
            state.update(ok=err is None, t=now, ship=ship, targets=tg if "locked" in tg else None,
                         objects=objs, kos=kos, visit=[now_on, visit], total=ov.get("total"), coll_t=coll["t"], denied=perm["denied"], coll_reach=coll["reach"] or COLL_REACH, error=(ov.get("message") if err else None))
        else:
            sig_memory.reset(); rock_memory.reset()
            state.update(ok=False, t=time.time(), ship=ship, objects=[], targets=None, kos=[],
                         need_pair=ship.get("code") == "not_paired",
                         error=ship.get("message") or ("docked / not in space" if "in_space" in ship else "no game"))
        wake_poll.wait(poll_rest(time.time() - t0, client["pid"] in job.by and job.by[client["pid"]]["running"] and job["status"].startswith("scoop")))


# ---------- Leap travel (Cycle 8 has no warp) ----------
LEAP_MIN_M = 20000        # Leap only for targets farther than this; nearer ones use Approach
BRAKE_M = 8000            # let go this far before the stop point, plus LEAD_S of travel (mine.py: brake eats ~13 km)
LEAD_S = 4.0
LOG = os.path.join(DATA, "overview-leap.log")
# why: who set stop. tells: this job writes its own last line (Scoop). end: Scoop's last result, kept for the page
job = Slot(running=False, status="", stop=False, why="", tells=False, end=None, docking=False)


def jlog(msg, keep=True, show=True):
    if show:                      # else for the file only: the page has its own words for it
        job["status"] = msg
    if not keep:                  # shown on the page only
        return
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


# ---------- braking: each ship coasts by its own time constant ----------
# Speed eases off exponentially (EVE-style physics): v(t) = v0 * exp(-t/tau), so letting go at speed v the ship
# coasts about tau * v before it is slow. Under Leap it speeds up by the same law, v = vmax * (1 - exp(-t/tau)),
# so tau is measured on every trip, before letting go: heavier ships and full holds show a bigger tau.
BRAKE_FILE = os.path.join(DATA, "leap-brake.json")
LEAP_TICK = 0.35          # seconds between reads while Leaping (no faster: it makes the game stutter)
BRAKE_PAD_M = 2000        # let go this much earlier than the estimate on top
LET_GO_S = 0.25           # the game takes about this long to let go of the Leap
DEFAULT_TAU = 9.0         # seconds, when nothing is measured or stored yet (cautious)


def _brake_db():
    try:
        return json.load(open(BRAKE_FILE))
    except Exception:
        return {}


class Brake:
    """Per trip: collects (time, speed) while the Leap speeds up, fits tau, and says when to let go.
    After the trip, records how far the ship really coasted so the next trip in this ship is corrected."""

    def __init__(self, ship):
        self.key = str(ship.get("ship_item_id") or ship.get("type_name") or "ship")
        self.saved = _brake_db().get(self.key, {})
        self.samples = []
        self.tau_fit = None
        self.line, self.last = self.fit(self.saved.get("runs") or []), None
        self.sure = False                                # this trip's own tau is good enough to go by
        ks = sorted(self.saved.get("ks") or [1.03])
        self.k = min(1.1, max(0.92, ks[len(ks) // 2]))   # real coast against tau * (v - 100), about 1 for every ship so far

    def slope(self):
        """Metres of coast per m/s, None until tau was measured. This trip's own beats any average of old ones: tau goes with the
        ship's mass, and the hold changes that from trip to trip (2026-12-31: 5.1 s, then 9.1, then 5.3 in the same ship)."""
        t = self.tau_fit if self.sure else self.saved.get("sure_tau")
        return self.k * t if t else None

    @staticmethod
    def fit(runs):
        """(metres per m/s, metres) from how far this ship really coasted before: coast = a * (v - 100) + b. None until it has 3 stops."""
        if len(runs) < 3:
            return None
        xs, ys = [max(1.0, r[0] - 100) for r in runs], [r[1] for r in runs]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        den = sum((x - mx) ** 2 for x in xs)
        a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if max(xs) - min(xs) > 400 else None
        if a is None or not 0.6 * my / mx < a < 1.1 * my / mx:      # too alike, or odd: go by the average
            a = 0.92 * my / mx
        return a, my - a * mx

    def let_go(self, togo, v):
        """togo: metres to the stop point. None = keep going, else seconds to wait before letting go."""
        t, last = time.time(), self.last
        self.last = (t, v)
        rate = self.slope() or (self.line or [None])[0]
        if not rate:
            return 0 if togo < self.coast(v) else None
        gain = max(0.0, (v - last[1]) / max(0.05, t - last[0])) if last else 0.0      # still speeding up: each second adds coast too
        left = togo - self.coast(v)
        wait = left / max(1.0, v + rate * gain)
        tick = min(1.5, t - last[0]) if last else 0       # how long a round really takes: the next one must not come too late
        return max(0.0, wait) if wait < max(LEAP_TICK + 0.15, tick + 0.1) else None

    def sample(self, v, vmax):
        if vmax > 500 and 0.08 * vmax < v < 0.92 * vmax:
            self.samples.append((time.time(), math.log(vmax - v)))
            if len(self.samples) >= 4 and self.samples[-1][0] - self.samples[0][0] > 1.5:
                ts, ys = [p[0] for p in self.samples], [p[1] for p in self.samples]
                mt, my = sum(ts) / len(ts), sum(ys) / len(ys)
                den = sum((t - mt) ** 2 for t in ts)
                slope = sum((t - mt) * (y - my) for t, y in zip(ts, ys)) / den if den else 0
                if slope < 0:
                    self.tau_fit = min(60.0, max(1.0, -1 / slope))
                    r2 = den * slope ** 2 / (sum((y - my) ** 2 for y in ys) or 1)
                    self.sure = len(ts) >= 6 and ts[-1] - ts[0] > 2 and r2 > 0.98      # a clean run-up: no knock, no lag

    def tau(self):
        t = self.tau_fit or self.saved.get("tau") or DEFAULT_TAU
        return t * self.saved.get("ratio", 1.1)          # learned correction (starts 10% cautious)

    def coast(self, v):
        if self.slope():
            return (self.slope() + LET_GO_S) * v          # to a standstill: under 100 m/s it still drifts tau * 100 m
        if self.line:
            return max(0.0, self.line[0] * max(0.0, v - 100) + self.line[1])
        return self.tau() * max(0.0, v - 100) + BRAKE_PAD_M + v * (LEAP_TICK + 0.3)   # + travel until the next read

    def learn(self, v0, coasted):
        """coasted = metres from letting go to under 100 m/s, at release speed v0."""
        t = self.tau_fit or self.saved.get("tau") or DEFAULT_TAU
        if v0 < 400 or coasted <= 0 or not 1.5 < coasted / (v0 - 100) < 40:      # bumped into something, or barely moving
            return
        ratio = coasted / (t * (v0 - 100))
        old = self.saved.get("ratio", 1.1)
        ks, sure_tau = list(self.saved.get("ks") or []), self.tau_fit if self.sure else self.saved.get("sure_tau")
        k = (coasted - LET_GO_S * v0) / (t * (v0 - 100))
        if self.sure and 0.8 < k < 1.25:                 # further off: it bumped into something on the way
            ks = ks[-7:] + [round(k, 3)]
        db = _brake_db()
        db[self.key] = {"tau": round(t, 2), "ratio": round(min(3.0, max(0.5, 0.4 * old + 0.6 * ratio)), 3),
                        "last_v": round(v0), "last_coast_m": round(coasted),
                        "ks": ks, "sure_tau": round(sure_tau, 2) if sure_tau else None,
                        "runs": ((db.get(self.key) or {}).get("runs") or [])[-7:] + [[round(v0), round(coasted)]]}
        try:
            json.dump(db, open(BRAKE_FILE, "w"), indent=1)
        except Exception:
            pass
        jlog(f"braking learned: tau {t:.1f} s, coasted {coasted/1000:.1f} km from {v0:,.0f} m/s")


def settle(brake, v0, p0):
    """After letting go: wait until slow, then teach the brake how far the ship really coasted."""
    sh = {}
    for _ in range(90):
        sh = gp.call("get_ship_state")
        if job["stop"]:                      # Stop, or you are flying: this coast teaches nothing
            return
        if (sh.get("speed") or 0) < 100:
            break
        time.sleep(0.5)
    if p0 and "position" in sh:
        brake.learn(v0, math.dist(p0, sh["position"]))


def leap_module():
    mods = gp.call("list_modules").get("modules", [])
    leaps = [m for m in mods if m.get("type_name") == "Leap" and m.get("online")]
    return leaps[0]["module_id"] if leaps else None


CLEAR_STEPS = 4           # step aside this often before giving up on a clear line


def off_course(ship, to):
    """Knocked aside: moving well off the line to the target (to: unit direction). Only at Leap speed."""
    vel = ship.get("velocity") or [0, 0, 0]
    v = math.hypot(*vel)
    return v > 250 and sum(vel[i] * to[i] for i in range(3)) / v < 0.8


def dropped():
    """The game let go of the turn we ordered (it does while a cast is still landing): order it again. False when you took over."""
    g = gp.call("get_flight_input").get("guided")
    return bool(g) and not g.get("flight") and not str(g.get("last_end") or "").startswith("pilot took")


def clear_way(turn, far, target=None):
    """Before a Leap: is the line ahead free for the whole hull? When a rock is in the way (2026-12-30: it leapt into the one it
    was parked at), fly out from behind it first. turn: turns the nose onto the target. Returns "" or why not."""
    for n in range(CLEAR_STEPS + 1):
        why = turn()
        if job["stop"]:
            return "stopped"
        if why:
            return why
        me = gp.call("get_ship_state")
        r = gp.call("look_around", directions="six", reach=max(1000, min(50000, far)), width=(me.get("radius") or 50) + 20)
        looks = {l["name"]: l for l in r.get("looks") or []}
        hit = looks.get("ahead")
        if not hit or hit.get("distance") is None or hit["distance"] > far - 500 or target and str(hit.get("ball_id")) == str(target):
            return ""                                     # free, or the game can't tell
        if n == CLEAR_STEPS or not me.get("position"):
            break
        jlog(f"{hit.get('type_name') or 'something'} is in the way, {hit['distance'] / 1000:,.1f} km ahead: flying clear of it first")
        a, d, side, step = hit["direction"], {}, None, 800
        if hit.get("ball_id"):
            d = gp.call("get_direction", ball_id=hit["ball_id"])
        if d.get("centre_distance") and d["centre_distance"] - (d.get("distance") or 0) < 3000:      # a rock: out past its edge, the short way
            c = [x * d["centre_distance"] for x in d["direction"]]
            k = sum(c[i] * a[i] for i in range(3))
            off = [c[i] - a[i] * k for i in range(3)]
            if math.hypot(*off) > 20:
                side = _norm([-x for x in off])
            step = max(200, d["centre_distance"] - d["distance"] + 200 - math.hypot(*off))
        if not side:
            free = max((looks[s] for s in ("right", "left", "up", "down") if s in looks), key=lambda l: 1e9 if l.get("distance") is None else l["distance"], default=None)
            if not free or (free.get("distance") or 1e9) < 300:
                break
            side = free["direction"]
        p = [me["position"][i] + side[i] * step for i in range(3)]
        if gp.call("fly_to", ball_id=0, x=p[0], y=p[1], z=p[2], distance=30, go_around=True).get("code"):
            break
        t_end = time.time() + 120
        while time.time() < t_end and not job["stop"]:
            time.sleep(1.5)
            g = gp.call("get_flight_input").get("guided") or {}
            if not g.get("flight"):
                if str(g.get("last_end") or "").startswith("pilot took"):
                    job["stop"] = True                    # you grabbed the controls
                break
        gp.call("stop")
    return "something is in the way, not leaping"


def leap_dropped(leap, sh, st):
    """The Leap isn't on. Press it (again) while it never got going, or when the energy ran out. Else you let go of it, so it stays
    off and the flight ends. True: the flight is over."""
    if (sh.get("max_speed") or 0) >= 500:
        st["on"] = True; return False
    if st.get("on"):
        v = gp.call("get_vitals"); cap = v.get("capacitor_capacity") or 0
        dry = cap and (v.get("capacitor") or 0) < 0.05 * cap
        h = getattr(_tls, "hands", None)
        if not dry:
            if h:
                h.take()
            else:
                job.update(stop=True, why=TOOK)
            return True
    gp.call("activate_module", module_id=leap)
    return False


def leap_to(ball, gap):
    """Turn onto the target, hold Leap, let go BRAKE_M + LEAD_S of travel before gap, brake, fly the rest."""
    job.update(running=True, stop=False)
    leap = None
    try:
        d = gp.call("get_direction", ball_id=ball)
        if "distance" not in d:
            return jlog("can't see the target: " + plain_error(d).get("message", ""))
        dist = d["distance"]
        if dist <= max(gap, LEAP_MIN_M):
            gp.call("fly_to", ball_id=ball, distance=gap, go_around=True)
            return jlog(f"close already ({dist/1000:.0f} km): flying the rest")
        leap = leap_module()
        if not leap:
            return jlog("no online Leap module")
        jlog(f"aligning on target, {dist/1000:,.0f} km")
        bad = {}

        def turn():
            r = gp.call("fly_to", ball_id=ball, distance=gap)
            if r.get("code"):
                bad["why"] = "can't turn onto it: " + r.get("message", r["code"]); return
            t_end = time.time() + ALIGN_S
            while not job["stop"]:
                if gp.call("get_direction", ball_id=ball).get("angle_off_nose", 99) < 3:
                    break
                if time.time() > t_end:                   # never Leap with the nose somewhere else
                    bad["why"] = "the ship couldn't turn onto it in time"; return
                time.sleep(1)
                if dropped():
                    gp.call("fly_to", ball_id=ball, distance=gap)
        why = clear_way(lambda: turn() or bad.get("why"), dist, ball)
        if job["stop"]:
            return
        if bad or why:
            gp.call("stop")
            return jlog(bad.get("why") or why)
        r = gp.call("activate_module", module_id=leap)
        if r.get("code"):
            return jlog("Leap refused: " + r.get("message", r["code"]))
        d0 = gp.call("get_direction", ball_id=ball).get("distance", dist)
        deadline = time.time() + d0 / 2000 + 30
        last = d0
        brake, v, p_rel, held = Brake(gp.call("get_ship_state")), 0, None, {}
        while time.time() < deadline and not job["stop"]:
            time.sleep(LEAP_TICK)
            t_ask = time.time()
            at = gp.call("get_direction", ball_id=ball); d = at.get("distance")
            t_read = (t_ask + time.time()) / 2
            sh = gp.call("get_ship_state")
            v = sh.get("speed") or 0
            brake.sample(v, sh.get("max_speed") or 0)
            if d is None:
                jlog("target lost: letting go"); break
            jlog(f"leaping: {d/1000:,.0f} km to go at {v:,.0f} m/s (coast ~{brake.coast(v)/1000:,.0f} km)")
            p_rel = sh.get("position")
            hold = brake.let_go(d - gap - v * (time.time() - t_read), v)      # it flew on since the distance was read
            if hold is not None:
                time.sleep(hold)
                p_rel = [p_rel[i] + (sh.get("velocity") or [0, 0, 0])[i] * hold for i in range(3)] if p_rel else None
                break
            if at.get("direction") and off_course(sh, at["direction"]):
                jlog("knocked off course: letting go"); break
            if d > last + 200:
                jlog("gap opening (passed it): letting go"); break
            last = d
            if leap_dropped(leap, sh, held):
                break
        gp.call("deactivate_module", module_id=leap)
        leap = None
        gp.call("stop")
        settle(brake, v, p_rel)
        if job["stop"]:
            return
        d = gp.call("get_direction", ball_id=ball).get("distance")
        if d is not None and d > gap + 1000:
            gp.call("fly_to", ball_id=ball, distance=gap, go_around=True)
            jlog(f"Leap done, {d/1000:,.1f} km out: flying the last bit")
        else:
            jlog(f"arrived, {0 if d is None else d/1000:,.1f} km out")
    except Exception as e:
        jlog(f"stopped on error: {e}")
    finally:
        if leap:
            gp.call("deactivate_module", module_id=leap)
            gp.call("stop")
        if job["stop"]:
            jlog("stopped")
        job["running"] = False


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


ORBIT_STEP_DEG = 25       # aim this far ahead round the circle
ORBIT_TICK_S = 3.0        # re-aim every few seconds (3 light reads per tick)


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


LEAP_TICK_S = 0.4         # at Leap speed, re-aim every few tenths of a second (the client sends 4 key changes/s)
STEER_GAIN = 3.0          # full stick at ~19 deg off


def _keys(yaw=0.0, pitch=0.0):
    return gp.call("set_flight_input", yaw=yaw, pitch=pitch, roll=0.0, brake=0.0,
                   vertical_strafe=0.0, horizontal_strafe=0.0)


def orbit(ball, gap):
    """No orbit command in Ghost Protocol: aim at a point a little ahead on the circle, re-aimed every tick.
    Normal speed: fly_to that point. While Leap is held fly_to is refused (leap_engaged), so steer with the
    flight keys instead (manual flight), and hand back to fly_to when Leap is let go."""
    job.update(running=True, stop=False)
    axis = None
    manual = False            # we switched Assisted Flight off to steer with keys
    had = True                # what it was before
    try:
        jlog(f"orbiting at {gap/1000:,.0f} km")
        while not job["stop"]:
            t0 = time.time()
            d = gp.call("get_direction", ball_id=ball)
            sh = gp.call("get_ship_state")
            if "distance" not in d or not sh.get("position"):
                jlog("target lost: orbit ended"); break
            me = sh["position"]
            v = sh.get("speed") or 0
            leaping = (sh.get("max_speed") or 0) > 500
            u = d["direction"]                                  # ship -> target
            tgt = [me[i] + u[i] * d["centre_distance"] for i in range(3)]
            R = gap + (d["centre_distance"] - d["distance"])   # surface gap -> centre radius
            r = _norm([-x for x in u])                          # target -> ship
            if axis is None:                                    # orbit plane: keep the current motion's sense
                vel = sh.get("velocity") or [0, 0, 0]
                axis = _cross(r, vel) if math.sqrt(_dot(vel, vel)) > 5 else [0, 1, 0]
                if math.sqrt(_dot(_cross(axis, r), _cross(axis, r))) < 1e-3:
                    axis = [1, 0, 0]
                axis = _norm(axis)
            t = _norm(_cross(axis, r))
            # aim further round the circle the faster we go (about 3 s of travel, 25..100 deg)
            step = max(ORBIT_STEP_DEG, min(100.0, math.degrees(v * 3.0 / max(R, 1.0))))
            a = math.radians(step)
            p = _norm([r[i] * math.cos(a) + t[i] * math.sin(a) for i in range(3)])
            way = [tgt[i] + p[i] * R for i in range(3)]
            if job["stop"]:
                break
            if not leaping:
                if manual:                                      # Leap let go: release keys, Assisted Flight back
                    _keys(); gp.call("set_flight_mode", assisted=had); manual = False
                res = gp.call("fly_to", ball_id=0, x=way[0], y=way[1], z=way[2], distance=100, go_around=True)
                if "leap" in (str(res.get("code", "")) + str(res.get("message", ""))).lower():
                    leaping = True
                elif res.get("code"):
                    jlog("orbit refused: " + res.get("message", res["code"])); break
            if leaping:
                if not manual:
                    had = gp.call("get_flight_input").get("assisted_flight") is not False
                    m = gp.call("set_flight_mode", assisted=False)
                    if m.get("code"):
                        jlog("can't steer under Leap: " + m.get("message", m["code"])); break
                    manual = True
                fi = gp.call("get_flight_input")
                fwd, up = fi.get("forward"), fi.get("up")
                if not fwd or not up:
                    time.sleep(LEAP_TICK_S); continue
                right = _cross(fwd, up)                         # the game's frame: right = forward x up
                w = _norm([way[i] - me[i] for i in range(3)])
                ahead = _dot(w, fwd)
                ang_r = math.atan2(_dot(w, right), ahead)
                ang_u = math.atan2(_dot(w, up), ahead)
                yaw = -max(-1.0, min(1.0, ang_r * STEER_GAIN))   # -1 = nose right
                pitch = -max(-1.0, min(1.0, ang_u * STEER_GAIN))  # -1 = nose up
                k = _keys(yaw, pitch)
                if k.get("code"):
                    jlog("keys refused: " + k.get("message", k["code"])); break
            jlog(f"orbiting at {gap/1000:,.0f} km{' (Leap)' if leaping else ''}: now {d['distance']/1000:,.1f} km, {v:,.0f} m/s")
            time.sleep(max(0.05, (LEAP_TICK_S if leaping else ORBIT_TICK_S) - (time.time() - t0)))
    except Exception as e:
        jlog(f"orbit stopped on error: {e}")
    finally:
        if manual:
            _keys()
            gp.call("set_flight_mode", assisted=had)
        if job["stop"]:
            gp.call("stop")   # a re-aim may have gone out just as Stop was pressed
            jlog("stopped")
        job["running"] = False


pairing = {"running": False, "status": ""}


def pair():
    """Ask the game to pair this app (the player clicks Allow in the game)."""
    pairing.update(running=True, status="waiting for you to click Allow in the game…")
    try:
        exe = find_exe()
        if not exe:
            pairing["status"] = REASONS["game_not_found"]; return
        p = subprocess.run([exe, "--program", PROGRAM] + pid_args() + ["pair", "--scopes", SCOPES], capture_output=True, text=True,
                           timeout=300, creationflags=NO_WINDOW)
        out = (p.stdout or "") + (p.stderr or "")
        if '"scopes"' in out and p.returncode == 0:
            pairing["status"] = "paired"
            gp.restart()
            perm["t"] = 0
        else:
            pairing["status"] = "pairing failed: " + out.strip()[:200]
    except subprocess.TimeoutExpired:
        pairing["status"] = "pairing timed out: press Pair again"
    except Exception as e:
        pairing["status"] = f"pairing failed: {e}"
    finally:
        pairing["running"] = False


# ---------- Find shade: park on the far side of a solid hull from the sun ----------
SHADE_MIN_R = 40          # hulls smaller than this (bounding radius, m) cast too small a shadow to hide in
SHADE_MAX_R = 5000        # bigger bounding spheres are site-wide meshes (Dungeon Decor: 83 km of invisible pieces)
SHADE_MARGIN = 400        # stop this far past the hull's bounding sphere


SHADE_RANGE = 150000      # look this far for something to hide behind (Leap covers the trip)


def shade_kind_ok(o):
    """A real, visible, still thing: not scenery/decor, not a ship, drone or signature."""
    tn = ((o.get("type_name") or "") + " " + (o.get("group_name") or "")).lower()
    return (not o.get("scenery") and not o.get("player") and not o.get("ghost")
            and not any(w in tn for w in ("decor", "set dressing", "ship", "modular", "assembly", "drone",
                                          "frigate", "destroyer", "cruiser", "rogue", "npc")))


def shade_ok(o):
    """A real, visible hull of a sane size (radius known)."""
    r = o.get("radius") or 0
    return shade_kind_ok(o) and SHADE_MIN_R <= r <= SHADE_MAX_R


def hull_radius(o):
    """Radius from the collision data when it is within 20 km, else centre distance minus surface distance."""
    if o.get("radius"):
        return o["radius"]
    d = gp.call("get_direction", ball_id=str(o["ball_id"]))
    if "centre_distance" in d and "distance" in d:
        return max(0.0, d["centre_distance"] - d["distance"])
    return 0
sun_cache = {}            # solar_system_id -> [the position of each sun]


def suns_pos(sysid):
    """Where every sun of the system is; some systems have several."""
    if sysid not in sun_cache:
        suns = [s["position"] for s in gp.call("list_landmarks", kind="sun").get("landmarks") or [] if s.get("position")]
        if not suns:
            return []
        sun_cache[sysid] = suns
    return sun_cache[sysid]


def suns_sure(sysid):
    """suns_pos, but a failed read never passes for "no sun". [] only when the game says so itself, as between the systems. Raises LookupError when it won't say."""
    for n in range(4):
        suns = suns_pos(sysid)
        if suns:
            return suns
        r = gp.call("list_landmarks", kind="sun")
        if isinstance(r.get("landmarks"), list) and not r.get("code") and not r["landmarks"]:
            return []
        if n < 3:
            time.sleep(1)
    raise LookupError("can't see where the suns are")


def sun_heat(k, pos, suns):
    """How hot it is at pos in full sun. The suns' heat adds up (T^4 = k^4 x the sum of 1/d^2): fits 8 sites of a system with three
    suns to 0.5 K with a strength for each, to 17 K with one for all, as here (2026-12-31)."""
    return k * sum(1 / max(1.0, math.dist(pos, s)) ** 2 for s in suns) ** .25


def suns_gap(me, to, suns):
    """sun_gap for the sun this line comes closest to, those on the way first."""
    return min((sun_gap(me, to, s) for s in suns), key=lambda g: (not g[1], g[0]), default=(0, False))


def shade_geom(ship, ball):
    """The hull's centre and the unit direction pointing away from the sun; None if unseen."""
    me = ship["position"]
    d = gp.call("get_direction", ball_id=ball)
    if "direction" not in d:
        return None
    cd = d.get("centre_distance") or d.get("distance")
    c = [me[i] + d["direction"][i] * cd for i in range(3)]
    suns = suns_pos(ship.get("solar_system_id"))
    if not suns:
        return None
    return c, [-x for x in ss.toward(c, suns)[0]]


def shade_spot(ship, ball, radius):
    """World point straight behind the hull from the sun, just outside its bounding sphere; None if unseen."""
    g = shade_geom(ship, ball)
    if not g:
        return None
    c, a = g
    return [c[i] + a[i] * (radius + SHADE_MARGIN) for i in range(3)]


SHADE_APPROACH_M = 1200   # the Leap aims this far out from the hull on the shade side; the slow leg is short
SHADE_CLEAR_M = 1500      # the Leap's straight line keeps at least this far off the hull


def seg_gap(s, e, c):
    """Closest distance from point c to the segment s-e."""
    d = [e[i] - s[i] for i in range(3)]
    L2 = sum(v * v for v in d) or 1
    t = max(0.0, min(1.0, sum((c[i] - s[i]) * d[i] for i in range(3)) / L2))
    return math.dist(c, [s[i] + d[i] * t for i in range(3)])


def shade_approach(ship_pos, c, a, r):
    """Where to Leap to: on the shade side, swung round toward the ship just enough that the straight line there
    misses the hull. Tries 0..90 degrees round from the shade axis."""
    rel = [ship_pos[i] - c[i] for i in range(3)]
    side = [rel[i] - a[i] * sum(rel[j] * a[j] for j in range(3)) for i in range(3)]
    if math.sqrt(sum(v * v for v in side)) < 1:
        side = _cross(a, [0, 1, 0]) if abs(a[1]) < 0.9 else _cross(a, [1, 0, 0])
    side = _norm(side)
    R = r + SHADE_APPROACH_M
    for deg in range(0, 91, 10):
        t = math.radians(deg)
        u = [a[i] * math.cos(t) + side[i] * math.sin(t) for i in range(3)]
        p = [c[i] + u[i] * R for i in range(3)]
        if seg_gap(ship_pos, p, c) >= r + SHADE_CLEAR_M:
            return p, deg
    return [c[i] + side[i] * R for i in range(3)], 90


def leap_point(p):
    """Leap in a straight line to a point (same axes as get_ship_state), letting go in time to brake there."""
    if _leap_point(p) == "off" and not job["stop"]:       # it bumped into something: line up again, once
        _leap_point(p)


def _leap_point(p):
    leap = leap_module()
    if not leap:
        jlog("no online Leap module: flying at normal speed"); return
    try:
        bad = {}

        def turn():
            r = gp.call("fly_to", ball_id=0, x=p[0], y=p[1], z=p[2], distance=0)
            if r.get("code"):
                bad["why"] = "can't turn onto it: " + plain_error(r).get("message", r["code"]); return
            t_end = time.time() + ALIGN_S
            while not job["stop"]:
                sh = gp.call("get_ship_state"); fwd = gp.call("get_flight_input").get("forward")
                if fwd and "position" in sh:
                    to = _norm([p[i] - sh["position"][i] for i in range(3)])
                    if math.degrees(math.acos(max(-1, min(1, sum(fwd[i] * to[i] for i in range(3)))))) < 3:
                        break
                if time.time() > t_end:
                    bad["why"] = "the ship couldn't turn onto it in time"; return
                time.sleep(1)
                if dropped():
                    gp.call("fly_to", ball_id=0, x=p[0], y=p[1], z=p[2], distance=0)
        here = gp.call("get_ship_state").get("position")
        why = clear_way(lambda: turn() or bad.get("why"), math.dist(here, p) if here else 50000)
        if job["stop"]:
            return
        if bad or why:
            jlog(bad.get("why") or why); return
        gp.call("stop"); time.sleep(0.3)          # end the alignment fly_to, or the Leap would cancel it anyway
        r = gp.call("activate_module", module_id=leap)
        if r.get("code"):
            jlog("Leap refused: " + plain_error(r).get("message", r["code"])); return
        sh = gp.call("get_ship_state")
        far = math.dist(sh["position"], p) if "position" in sh else 0
        last, deadline = 1e30, time.time() + max(120, far / 2000 + 30)
        brake, v, p_rel, held = Brake(sh), 0, None, {}
        while time.time() < deadline and not job["stop"]:
            time.sleep(LEAP_TICK)
            sh = gp.call("get_ship_state")
            d, v = math.dist(sh["position"], p), sh.get("speed") or 0
            brake.sample(v, sh.get("max_speed") or 0)
            p_rel = sh["position"]
            jlog(f"leaping: {d/1000:,.0f} km to go at {v:,.0f} m/s (coast ~{brake.coast(v)/1000:,.0f} km)")
            hold = brake.let_go(d, v)
            if hold is not None:
                time.sleep(hold)
                p_rel = [p_rel[i] + (sh.get("velocity") or [0, 0, 0])[i] * hold for i in range(3)]
                break
            if off_course(sh, _norm([p[i] - sh["position"][i] for i in range(3)])) and d > 3000:
                jlog("knocked off course: letting go"); return "off"
            if d > last + 200:
                break
            last = d
            if leap_dropped(leap, sh, held):
                break
    finally:
        gp.call("deactivate_module", module_id=leap)
        gp.call("stop")
        try:
            settle(brake, v, p_rel)
        except NameError:               # left before the Leap started
            pass


def near_shade(ship):
    """A shaded spot behind any solid piece within 8 km, scenery included, or None."""
    suns = suns_pos(ship.get("solar_system_id"))
    if not suns:
        return None
    me = ship["position"]
    q = gp.call("get_collision_shapes", reach=8000, max_triangles=15000)
    p = ss.shade(ss.hulls(q), me, suns, ship.get("radius") or 50, most=8000)
    return [me[i] + p[i] for i in range(3)] if p else None


def find_shade(ball=None):
    job.update(running=True, stop=False)
    try:
        ship = gp.call("get_ship_state")
        if "position" not in ship:
            return jlog("shade: no ship position")
        t0 = gp.call("get_temperature")
        spot = None if ball else near_shade(ship)
        if spot:
            jlog(f"shade: flying {math.dist(ship['position'], spot) / 1000:.1f} km behind the nearest solid rock")
            r = gp.call("fly_to", ball_id=0, x=spot[0], y=spot[1], z=spot[2], distance=30, go_around=True)
            time.sleep(1)
            while not r.get("code") and not job["stop"] and (gp.call("get_flight_input").get("guided") or {}).get("flight"):
                time.sleep(2)
            if job["stop"]:
                return
            gp.call("stop"); time.sleep(3)
            e0, e1 = t0.get("external") or 0, gp.call("get_temperature").get("external") or 0
            if e1 < max(100, e0 / 2):
                return jlog(f"shade: outside {e0:.0f} K -> {e1:.0f} K (in shade)")
            jlog("shade: still sunny there, trying a bigger one"); ship = gp.call("get_ship_state")
        if ball:
            rows = [o for o in state.get("objects") or [] if str(o.get("ball_id")) == str(ball) and shade_ok(o)]
            if not rows:
                return jlog("shade: can't hide behind that one (scenery, a ship, or too small / too big)")
        else:
            rows = [o for o in state.get("objects") or [] if shade_kind_ok(o)
                    and (o.get("distance") or 1e30) <= SHADE_RANGE]
            rows = sorted(rows, key=lambda o: o.get("hull_gap") or o.get("distance") or 1e30)[:10]
            for o in rows:
                o["radius"] = hull_radius(o)
            rows = [o for o in rows if shade_ok(o)]
        if not rows:
            return jlog("shade: no rock or structure within %d km to hide behind (scenery doesn't count)" % (SHADE_RANGE // 1000))
        best = None
        for o in rows:
            p = shade_spot(ship, str(o["ball_id"]), o.get("radius") or SHADE_MIN_R)
            if p:
                dd = math.dist(ship["position"], p)
                r = o.get("radius") or 0
                drifting = "drift" in (o.get("type_name") or "").lower()
                score = dd * (1 if r >= 150 and not drifting else 3)   # big, still rocks give real cover
                if best is None or score < best[3]:
                    best = (dd, o, p, score)
        if not best:
            return jlog("shade: can't place the sun or the hull")
        dd, o, p, _ = best
        name = o.get("name") or o.get("type_name") or "hull"
        if dd > LEAP_MIN_M:
            c, a = shade_geom(ship, str(o["ball_id"]))
            ap, deg = shade_approach(ship["position"], c, a, o.get("radius") or SHADE_MIN_R)
            jlog(f"shade: Leaping to the shade side of {name} ({dd/1000:.0f} km" + (f", {deg} deg round it)" if deg else ")"))
            for _ in range(2):                            # a Leap that ended early leaves a long crawl: once more
                leap_point(ap)
                if job["stop"]:
                    return
                ship = gp.call("get_ship_state")
                if math.dist(ship["position"], ap) < 5000:
                    break
            p = shade_spot(ship, str(o["ball_id"]), o.get("radius") or SHADE_MIN_R) or p
        jlog(f"shade: flying behind {name}. Don't press Leap now: it ends the flight")
        r = gp.call("fly_to", ball_id=0, x=p[0], y=p[1], z=p[2], distance=50, go_around=True)
        if r.get("code"):
            return jlog("shade: " + plain_error(r).get("message", r.get("code")))
        time.sleep(2)
        while not job["stop"]:
            fi = gp.call("get_flight_input").get("guided") or {}
            if not fi.get("flight"):
                break
            time.sleep(2)
        if job["stop"]:
            return
        gp.call("stop")
        time.sleep(3)
        t1 = gp.call("get_temperature")
        e0, e1 = t0.get("external"), t1.get("external")
        end = fi.get("last_end") or "done"
        if e0 is not None and e1 is not None:
            verdict = "in shade" if e1 < e0 - 1 else ("already in shade" if e1 < 50 else "no cooler here")
            jlog(f"shade: {end} behind {name}: outside {e0:.0f} K -> {e1:.0f} K ({verdict})")
        else:
            jlog(f"shade: {end} behind {name}")
    finally:
        job["running"] = False


# ---------- Point at: a line in space from the ship to the object (no API turns the camera) ----------
POINT_S = 10              # how long the line follows the object
POINT_TICK = 0.7
POINT_FAR_M = 500000
point = Slot(until=0, ball=None, row=None)


def _point_end(me):
    """World point of the object: by ball id when the game can see it, else from the row's bearing (signatures)."""
    if point.get("pos"):                 # a saved place: only the direction matters, so keep the line short
        v = [point["pos"][i] - me[i] for i in range(3)]
        d = math.sqrt(sum(c * c for c in v))
        return [me[i] + v[i] * min(1.0, POINT_FAR_M / d) for i in range(3)] if d > 1 else None
    b = point["ball"]
    if b and not str(b).startswith("sig:"):
        d = gp.call("get_direction", ball_id=str(b))
        if "direction" in d:
            cd = d.get("centre_distance") or d.get("distance") or 0
            return [me[i] + d["direction"][i] * cd for i in range(3)]
    o = point["row"] or {}
    if o.get("azimuth") is not None and o.get("distance") is not None:
        u = world_dir(o["azimuth"], o["elevation"])
        return [me[i] + u[i] * o["distance"] for i in range(3)]
    return None


def point_loop():
    first = True
    while time.time() < point["until"]:
        sh = gp.call("get_ship_state")
        me = sh.get("position")
        end = _point_end(me) if me else None
        if end:
            r = gp.call("draw_line", x1=me[0], y1=me[1], z1=me[2], x2=end[0], y2=end[1], z2=end[2],
                        color="#ffb43aff", width=3.0, seconds=POINT_TICK * 2, key="overview-point")
            if first:
                point["result"] = r
                first = False
            if r.get("code"):
                break
        time.sleep(POINT_TICK)
    point["running"] = False


def point_at(ball, pos=None):
    row = None if pos else next((o for o in state.get("objects") or [] if str(o.get("ball_id")) == str(ball)), None)
    point.update(ball=ball, row=row, pos=pos, until=time.time() + POINT_S, result=None)
    if not point.get("running"):
        point["running"] = True
        threading.Thread(target=on_own_client(point_loop), daemon=True).start()
    for _ in range(20):                  # wait for the first draw so a refusal reaches the page
        if point.get("result") is not None or not point.get("running"):
            break
        time.sleep(0.1)
    r = point.get("result") or {}
    return r if r.get("code") else {"note": f"pointing for {POINT_S} s"}


# ---------- saved places ----------
CAST_MIN_M = 400000       # Go to: Leap up to here, cast (the game's hop) beyond (the user's rule); index.html has it too, as CAST_M
GATE_MIN_M = 1000000      # Cast to gate: only from this far
GOTO_MAX_M = 2000000      # when a cast isn't possible, Leap this far at most (~7 minutes)
CAST_SHORT_M = 2000       # land this far short, so a cast never aims into what stands at the place
ALIGN_S = 120             # give a heavy ship this long to turn onto the plot
own_places = pl.Store(os.path.join(DATA, "places.json"))
tribe_places = pl.Tribe(os.path.join(DATA, "places-sync.json"))


def places_info():
    tribe_places.start()
    return {"own": own_places.list, "tribe": tribe_places.list, "sync": tribe_places.info()}


def place_save(req):
    """Save where the ship is, where an object is (its centre), or where a remembered signature is."""
    if req.get("sig"):
        return sig_save(str(req["sig"]))
    sh = gp.call("get_ship_state")
    me, sysid = sh.get("position"), sh.get("solar_system_id")
    if not me or not sysid:
        return {"code": "no_position", "message": plain_error(sh).get("message") if sh.get("code") else "not in space"}
    pos, name, note = me, req.get("name"), req.get("note") or ""
    ball = req.get("ball_id")
    if ball:
        row = next((o for o in state.get("objects") or [] if str(o.get("ball_id")) == str(ball)), None)
        d = {} if str(ball).startswith("sig:") else gp.call("get_direction", ball_id=str(ball))
        if "direction" in d:
            cd = d.get("centre_distance") or d.get("distance") or 0
            pos = [me[i] + d["direction"][i] * cd for i in range(3)]
        elif row and row.get("azimuth") is not None and row.get("distance") is not None:
            u = world_dir(row["azimuth"], row["elevation"])
            pos = [me[i] + u[i] * row["distance"] for i in range(3)]
            note = note or "rough spot (from a signature)"
        else:
            return {"code": "unknown_object", "message": "can't see it any more, so its spot is unknown"}
        name = name or (row or {}).get("name") or (row or {}).get("type_name")
    p = pl.make(name or time.strftime("Place %b %d %H:%M"), note, sysid, system_name(sysid), pos)
    if not own_places.add([p]):
        return {"code": "not_saved", "message": f"not saved: already there, or the list is full ({pl.KEEP_MAX})"}
    return {"note": "saved " + p["name"]}


def sig_save(eid):
    """A signature's spot, named after what it turned out to be. Works from any system: the entry holds its own."""
    e = sig_memory.get(eid)
    if not e:
        return {"code": "gone", "message": "that signature isn't remembered any more"}
    what = e["label"].removeprefix("= ")
    p = pl.make(f"{what[:50]} ({e['title']})" if what else f"Signature {e['title']}",
                "" if e["label"].startswith("= ") and e["count"] == 1 else "rough spot (from a signature)", e["sys"], e["sys_name"], e["pos"])
    if not own_places.add([p]):
        return {"code": "not_saved", "message": f"not saved: already there, or the list is full ({pl.KEEP_MAX})"}
    return {"note": "saved to Places: " + p["name"]}


def cast_aim(p, me):
    """What to cast at: a site of the game's own (p["target"], a stargate), or a hop to just short of the place."""
    if p.get("target"):
        return {"target_id": p["target"]}
    if p.get("exact"):                                    # a spot already picked clear of everything
        return {"target_id": 0, "distance": math.dist(me, p["pos"]), "x": p["pos"][0], "y": p["pos"][1], "z": p["pos"][2]}
    return {"target_id": 0, "distance": math.dist(me, p["pos"]) - CAST_SHORT_M, "x": p["pos"][0], "y": p["pos"][1], "z": p["pos"][2]}


def cast_quote(p, me):
    """The game's own quote for the cast: {ok, why, charge_s, fuel_kg, fuel_held_kg, arrival, settle_s}."""
    q = gp.call("get_cast_quote", **cast_aim(p, me))
    if q.get("code"):
        return {"ok": False, "why": plain_error(q).get("message") or str(q["code"]), "settle_s": 0}
    settle, ok = q.get("settle_left_s") or 0, bool(q.get("castable"))
    return {"ok": ok, "why": "" if ok else str(q.get("why_not") or "the game won't cast there"), "settle_s": settle,
            "charge_s": q.get("charge_s"), "transit_s": q.get("transit_s"), "fuel_kg": q.get("fuel_kg"), "fuel_held_kg": q.get("fuel_held_kg"), "arrival": q.get("arrival")}


def cast_turn(name):
    """Wait while the ship turns onto the plot. Returns "" once aligned, or why it won't be."""
    jlog(f"cast: turning onto {name}")
    t_end = time.time() + ALIGN_S
    while not job["stop"]:
        st = gp.call("get_cast_status")
        if (st.get("plot") or {}).get("aligned"):
            return ""
        if "plotted" in st and not st["plotted"]:
            return "the plot was dropped"
        if time.time() > t_end:
            return "the ship couldn't turn onto it in time"
        time.sleep(1)
    return "stopped"


def cast_to(p):
    """Cast to just short of the place. Returns "" once landed, or why it didn't happen."""
    me = gp.call("get_ship_state").get("position")
    if not me:
        return "no ship position"
    q = cast_quote(p, me)
    t_end = time.time() + 60
    while q["settle_s"] > 0 and time.time() < t_end and not job["stop"]:
        jlog(f"cast: Emitters settling, {q['settle_s']:.0f} s left")
        time.sleep(min(5, q["settle_s"] + 0.5))
        q = cast_quote(p, me)
    if job["stop"]:
        return "stopped"
    if not q["ok"]:
        return q["why"]
    gp.call("stop")
    me = gp.call("get_ship_state").get("position") or me
    d0 = math.dist(me, p["pos"])
    committed = done = False
    try:
        r = gp.call("cast_plot", **cast_aim(p, me))
        if r.get("code"):
            return plain_error(r).get("message") or str(r["code"])
        why = cast_turn(p["name"])
        if why:
            return why
        committed = True                     # from here a failed answer may still be a cast: abort on the way out
        r = gp.call("cast_commit")
        if r.get("code") and r["code"] not in ("timeout", "pipe_error"):
            return plain_error(r).get("message") or str(r["code"])
        charging = False
        t_end = time.time() + (q.get("charge_s") or 20) + (q.get("transit_s") or 5) + 60
        while time.time() < t_end:
            if job["stop"]:
                a = gp.call("cast_abort")
                if not a.get("code"):
                    done = True
                    return "stopped"
                # already under way: see it land, then stop there
            st, sh = gp.call("get_cast_status"), gp.call("get_ship_state")
            ph = st.get("phase") or {}
            pos = sh.get("position")
            if pos and math.dist(pos, me) > d0 / 4:      # the old phase stays after a cast, so go by where the ship is
                if ph.get("name") in (None, "landing") and not ph.get("left_s"):
                    done = True
                    return "stopped" if job["stop"] else ""
                jlog("cast: landing")
            elif st.get("charging"):
                charging = True
                jlog("cast: charging" + (f", {ph['left_s']:.0f} s left" if ph.get("name") == "charge" and ph.get("left_s") else ""))
            elif charging and ph.get("name") == "stopped":
                done = True
                return "the game stopped the charge"
            time.sleep(1)
        return "no landing seen: check the game"
    finally:
        if not done:                         # never leave a plot or a charge behind
            gp.call("cast_abort")


# ---------- cast to a stargate ----------
# The game casts to the gate as a site and picks the landing spot beside it. A hop at the gate's own position would
# end inside its hull (18 km from centre to surface), and the game says such a cast is sure to break.
SUN_FLOWN_M = 7.5e8       # the autopilot goes straight past the sun down to here: a cast 7.7e8 m from one arrived whole (2026-12-30)
COLD_NAME = re.compile(r"(S\d+)?P\d+L\d")      # a planet's Lagrange point: P1L4, or S1P1L4 in a system with several suns
SUN_NEVER_M = 5e9         # a cast that breaks near a star can strand the ship: too hot (800 K) to cast out again
HULL_CLEAR_M = 5000       # casts made right beside a big hull have failed and still burned the fuel
LIGHT_S = 299792458.0


def gate_place(ball):
    """The stargate of an overview row as something cast_to can take, or why not."""
    o = next((x for x in state.get("objects") or [] if str(x.get("ball_id")) == str(ball) and not x.get("ghost")), None)
    if not o:
        raise ValueError("it isn't on the overview any more")
    if o.get("group_name") != "Stargate" or not o.get("item_id"):
        raise ValueError("that isn't a stargate")
    me = gp.call("get_ship_state").get("position")
    d = gp.call("get_direction", ball_id=str(ball))
    if not me or "direction" not in d:
        raise ValueError("can't see it right now: try again")
    if d["distance"] < GATE_MIN_M:
        raise ValueError(f"only {d['distance'] / 1000:,.0f} km away: use Leap to instead")
    cd = d.get("centre_distance") or d["distance"]
    return {"name": o.get("name") or "the stargate", "ball": str(ball), "target": o["item_id"],
            "pos": [me[i] + d["direction"][i] * cd for i in range(3)]}, me


def sun_gap(me, to, sun):
    """(closest the straight line gets to the sun, True when that is on the way and not at one of its ends)."""
    seg = [to[i] - me[i] for i in range(3)]
    k = sum((sun[i] - me[i]) * seg[i] for i in range(3)) / (sum(c * c for c in seg) or 1)
    near = math.dist(sun, [me[i] + max(0.0, min(1.0, k)) * seg[i] for i in range(3)])
    return near, 0 < k < 1 and near < 0.9 * min(math.dist(sun, me), math.dist(sun, to))


def near_hull():
    """The big hull that stands too close to cast from here, or None."""
    return next((o for o in sorted(state.get("objects") or [], key=lambda o: o.get("distance") or 0)
                 if not o.get("ghost") and not o.get("player") and (o.get("collide") or o.get("group_name") == "Stargate")
                 and (o.get("radius") or 1000) >= 100 and (o.get("distance") or 1e18) < HULL_CLEAR_M), None)


def hull_risk():
    """[text] when a big hull stands too close to cast from here."""
    hull = near_hull()
    return [f"{hull.get('name') or hull.get('type_name') or 'a hull'} is only {hull['distance'] / 1000:.1f} km away: get 5 km clear"] if hull else []


def gate_check(p, me):
    """The quote plus what could go wrong on this line: {.., risks: [text]}; not ok when it must not be flown."""
    q = dict(cast_quote(p, me), risks=[], notes=[])
    suns = suns_pos((gp.call("get_ship_state")).get("solar_system_id"))
    if suns:
        near, passing = suns_gap(me, p["pos"], suns)
        if passing and (near < SUN_FLOWN_M or near < SUN_NEVER_M and not ap.whole(q)):
            return note_round(q, me, p["pos"])
    if not ap.whole(q):
        q["risks"].append(f"only {q['arrival']:.1%} likely to arrive whole")
    if near_hull():
        q["notes"].append("gets clear of what's next to you first")
    return q


def cast_gate(ball, accepted):
    """Cast to the stargate and land right beside it, as the autopilot does. accepted: how many risks the button showed
    when you pressed it the second time."""
    try:
        p, me = gate_place(ball)
        q = gate_check(p, me)
        if not q["ok"] and not q["settle_s"]:
            return jlog(f"can't cast to {p['name']}: {q['why']}")
        if len(q["risks"]) > accepted:
            return jlog(f"not casting to {p['name']}, something changed: {'; '.join(q['risks'])}")
        name = re.sub(r"^Stargate \((.*)\)$", r"\1", p["name"])
        why, good = ap.Pilot(PilotTools("cast"), keep=0, risky=bool(q["risks"])).land(p["ball"], p["target"], name)      # the fuel is up to you here
        if not good and "took the controls" not in why:
            gp.call("stop")
        if not job["stop"]:
            jlog(f"landed {why}" if good else f"can't cast to {p['name']}: {why}")
    except Exception as e:
        jlog(f"cast stopped: {e}")
    finally:
        job["running"] = False
        if job["stop"]:
            jlog("stopped")


# ---------- the route and the autopilot ----------
ROUTE_S = 30              # read the route again this often, and at once in a new system
route = {"pid": None, "sys": None, "t": 0.0, "v": None}


def note_route(pid, sysid):
    """From the poll loop: your route as the game's autopilot panel has it."""
    if (route["pid"], route["sys"]) == (pid, sysid) and time.time() - route["t"] < ROUTE_S:
        return
    r = gp.call("get_route")
    moved = (route["pid"], route["sys"]) != (pid, sysid)
    route.update(pid=pid, sys=sysid, t=time.time(), v=None if r.get("code") else ap.view(r, sysid))
    if moved and stars.star(sysid):
        learn_gates()


gate_links = routes.Links(os.path.join(DATA, "gate-links.json"))
gate_lock = threading.Lock()


def learn_gates(full=False):
    """Remember which systems the gates your map knows lead to. The game lists 25 at a time; full: get the others too, by letters of their names."""
    r = gp.call("list_known_systems", reachable_only=True, limit=25)
    here = r.get("here") or {}
    if r.get("code") or not here.get("id") or not stars.star(here["id"]):
        return
    rows, total = {x["id"]: x for x in r.get("systems") or []}, r.get("total_matching") or 0
    if full:
        for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
            if len(rows) >= total or job["stop"]:
                break
            rows.update((x["id"], x) for x in gp.call("list_known_systems", reachable_only=True, limit=25, query=c).get("systems") or [])
    with gate_lock:
        gate_links.learn(here["id"], here.get("name") or str(here["id"]), list(rows.values()), len(rows) >= total)


def far_way(here, goal, most=None):
    """The best way to a system the game knows no gates to: {ok, why, legs, casts, text, torches, held, fuel}."""
    def no(why):
        return {"ok": False, "why": why}
    learn_gates(full=True)
    at = galaxy_at(here)
    if not stars.star(goal["id"]):
        return no(f"{goal['name']} isn't on the star map")
    if not at:
        return no("can't work out where you are on the star map")
    cap = gp.call("get_vitals").get("capacitor_capacity") or 0
    kit = kit_count()
    reach, limit, laid = cast_reach(TOWARD_MAX_LY, cap, kit) if cap else (0, "no Capacitors are online", 0)
    reach = min(reach, most or reach)
    with gate_lock:
        gate_links.names.setdefault(goal["id"], goal["name"])
        legs = routes.find(gate_links, here, at, goal["id"], reach if reach >= 1 else 0, stars.star)
    if not legs:
        return no(f"no known stargates lead to {goal['name']}, and your ship can't cast there: {limit or 'it is out of reach'}")
    w = {"ok": True, "why": "", "legs": legs, "casts": sum(l["casts"] for l in legs), "text": routes.words(legs), "reach": reach}
    if w["casts"] and laid:
        w.update(torches=w["casts"] * laid, held=torches_held())
        if w["held"] < w["torches"]:
            return dict(w, ok=False, why=f"the way to {goal['name']} takes {w['casts']} cast{'s' if w['casts'] != 1 else ''} and {w['torches']} Torches, you have {w['held']} ({w['text']})")
    elif w["casts"]:
        ly = sum(l.get("ly") or 0 for l in legs)
        one = min(reach, ly)
        q = gp.call("get_cast_quote", target_id=0, distance=one * stars.LY)
        v = gp.call("get_vitals")
        w["fuel"] = (q.get("fuel_kg") or 0) * ly / one if one else 0
        left = (v.get("fuel") or 0) - ap.KEEP_FUEL * (v.get("fuel_capacity") or 0)
        if w["fuel"] > left:
            return dict(w, ok=False, why=f"the way to {goal['name']} burns about {w['fuel']:,.0f} kg of fuel, you can spend {max(0, left):,.0f} ({w['text']})")
    return w


def route_view():
    return route["v"] if route["pid"] == client["pid"] else None


class PilotTools:
    """What autopilot.py needs from here, on the job's own thread and connection."""
    def __init__(self, who="autopilot"):
        self.who = who
        self.pid, self.call, self.leap_point, self.cast, self.docked = getattr(_tls, "pid", None), gp.call, leap_point, cast_to, docked

    def say(self, text):
        jlog(text.replace("autopilot:", self.who + ":", 1), keep=" left" not in text and " to go" not in text and "filling" not in text)

    def sleep(self, s):
        nap(job, s)

    def stopped(self):
        return job["stop"]

    def hull(self):
        """What stands too close to cast. The overview knows rocks and ruins too, but only for the character it shows."""
        g = next((l for l in gp.call("list_landmarks", kind="stargate").get("landmarks") or [] if (l.get("distance") or 0) < HULL_CLEAR_M), None)
        return g or (near_hull() if client["pid"] == self.pid else None)

    def suns(self):
        return suns_pos(gp.call("get_ship_state").get("solar_system_id"))

    def unsafe(self, me, to):
        near, passing = suns_gap(me, to, self.suns())
        return f"the way to the gate runs {near / LIGHT_S:,.0f} light-seconds past the sun: cast somewhere else first" if passing and near < SUN_FLOWN_M else ""

    def sunny(self, me, to):
        """Does this line pass near enough to the sun that going around may help?"""
        near, passing = suns_gap(me, to, self.suns())
        return passing and near < SUN_NEVER_M

    def changed(self):
        route["t"] = 0.0; wake_poll.set()

    # casts between systems
    def way(self, here, goal, most):
        jlog("autopilot: working out the way", keep=False)
        return far_way(here, goal, most)

    @staticmethod
    def spot(leg):
        return {"sys": leg["id"], "sys_name": leg["name"], "name": leg["name"]}

    def toward(self, leg, most):
        return toward_plan(self.spot(leg), most, pilot=True)

    def far_ready(self, leg, plan):
        return toward_ready(self.spot(leg), plan)

    def far_fly(self, leg, plan):
        """One cast into the leg's system, or toward it. Your route is left as it was, whatever happens."""
        ways = lambda: [x["solar_system_id"] for x in gp.call("get_route").get("waypoints") or [] if x.get("solar_system_id")]
        before, why = ways(), "stopped"
        try:
            why = toward_fly(self.spot(leg), plan)
        finally:
            if plan["into"]:
                if leg["id"] not in before or not why and gp.call("get_ship_state").get("solar_system_id") == leg["id"]:
                    gp.call("remove_waypoint", system=str(leg["id"]))      # only there so the game would cast to it
                elif ways() != before:
                    for w in before[before.index(leg["id"]) + 1:]:
                        gp.call("remove_waypoint", system=str(w)); gp.call("add_waypoint", system=str(w))
        return why


def autopilot(casts=0):
    why, good = "", False
    try:
        why, good = ap.Pilot(PilotTools(), casts=casts).run()
    except Exception as e:
        why = f"error, {type(e).__name__}: {e}"
    finally:
        if "took the controls" not in why and not good:
            gp.call("stop")
        if job["stop"]:
            why, good = job["why"] or "told to stop", False
        text = "Autopilot" + (": " if good else " stopped: ") + why
        jlog(text)
        job["end"] = {"id": time.time(), "at": time.strftime("%H:%M"), "text": text, "bad": not good}
        job["tells"] = False
        job["running"] = False


def autopilot_start(casts=0):
    """casts: how many casts between systems the button showed when you pressed it again."""
    if job["running"]:
        return {"code": "busy", "message": "already travelling: Stop first"}
    if fire["on"] or cut["on"]:
        return {"code": "busy", "message": "your lasers are in use: cease fire first"}
    job.update(running=True, stop=False, why="", tells=True, status="autopilot: reading your route")
    threading.Thread(target=on_own_client(autopilot), args=(casts,), daemon=True).start()
    return {"started": True}


def autopilot_plan():
    """What the route takes where no gates lead all the way, before you agree to it."""
    if job["running"]:
        return {"code": "busy", "message": "already travelling: Stop first"}
    job["stop"] = False
    sh = gp.call("get_ship_state")
    here = sh.get("solar_system_id")
    if docked():
        return {"code": "docked", "message": "you're docked: undock first"}
    if not here or not sh.get("position"):
        return {"code": "no_position", "message": "no ship position"}
    v = ap.view(gp.call("get_route"), here)
    if not v:
        return {"code": "no_route", "message": "no route set: pick a destination on the star map first"}
    if v["next"]:
        return {"plan": {"ok": True, "casts": 0}}
    return {"plan": dict(far_way(here, v["goal"]), goal=v["goal"]["name"])}


# ---------- cast toward a place in another system ----------
# One cast per press: as far as the ship can go along the straight line to the place's star, landing in open space
# between the stars, or into the system itself once it's in range. Laid Torches (a Torch Ejector and Torches in the
# hold) and fitted ones are both quoted, and whichever reaches farther is used.
CHARGE_USE = 0.98         # plan on this much of a full Capacitor: the need drifts a little between quote and cast
FUEL_USE = 0.70           # fitted Torches burn fuel for every light-year: keep 30% of what's in the tank
TOWARD_MAX_LY = 500       # nothing casts farther than this, so don't ask
RECHARGE_S = 900          # wait this long at most for the Capacitors to fill


def torches_held():
    r = gp.call("list_cargo")
    return sum(int(i.get("quantity") or 0) for i in r.get("items") or [] if i.get("type_name") == "Cast Torch")


def kit_count():
    """How many Torches a laid cast takes here, 0 when the ship can't lay any."""
    q = gp.call("get_cast_quote", target_id=0, distance=stars.LY, lanterns=3)
    if q.get("code") == "not_the_kit":                 # "...quotes that many: pass lanterns 4"
        m = re.search(r"lanterns (\d+)", str(q.get("message") or ""))
        return int(m[1]) if m else 0
    return 0 if q.get("code") else 3


def galaxy_at(sysid):
    """Where the ship is on the star map (light-years), or None."""
    return stars.star(sysid) or stars.locate(gp.call("list_known_systems", limit=25).get("systems"))


def toward_fits(q, cap):
    """Why this quote can't be cast even with full Capacitors, or "". The charge held right now doesn't count."""
    if q.get("code"):
        return str(q.get("message") or q["code"])
    if q.get("walled"):
        return f"it needs {q.get('wall_mw') or 0:.0f} MW of spare generator power, you have {q.get('spare_mw') or 0:.1f}"
    if q.get("no_generator"):
        return "no generator is running to burn the fuel"
    if q.get("over_capacity"):
        return "the ship is heavier than its Torches can carry"
    if (q.get("temperature_k") or 0) + (q.get("heat_k") or 0) > (q.get("heat_limit_k") or 1e9):
        return "the ship is too hot"
    rating = (q.get("reaches") or {}).get("lantern_rating")
    if rating and (q.get("distance") or 0) > rating:
        return "it's past the Torches' rating"
    if q.get("fuel_short") or (q.get("fuel_kg") or 0) > (q.get("fuel_held_kg") or 0) * FUEL_USE:
        return f"it burns {q.get('fuel_kg') or 0:,.0f} kg of fuel, you have {q.get('fuel_held_kg') or 0:,.0f}"
    if (q.get("charge_need") or 0) > cap * CHARGE_USE:
        return f"it needs {q['charge_need']:,.0f} MJ, your Capacitors hold {cap:,.0f}"
    return ""


def toward_reach(kit, want, cap):
    """(the farthest hop up to want light-years with full Capacitors, why no farther)."""
    def ask(ly):
        q = gp.call("get_cast_quote", target_id=0, distance=ly * stars.LY, **({"lanterns": kit} if kit else {}))
        return toward_fits(q, cap), q
    hi = min(want, TOWARD_MAX_LY)
    limit, q = ask(hi)
    if not limit:
        return hi, ""
    if q.get("code"):
        return 0, limit
    lo, guess = 0, hi * min(1, cap * CHARGE_USE / (q.get("charge_need") or 1e9)) * 0.995   # the need grows evenly with distance
    for _ in range(8):
        why, q = ask(guess)
        if why:
            hi, limit = guess, why
        else:
            lo = guess
            if hi - lo < 0.5 or (q.get("charge_need") or 0) > cap * CHARGE_USE * 0.97:
                break
        guess = (lo + hi) / 2
        if guess < 1:
            break
    return lo, limit


def rated_ly(kit):
    """How far the Torches' rating lets a laid cast go: its own quote leaves that out, but the fitted Torches' quote has it. None: unknown."""
    far = (gp.call("get_cast_quote", target_id=0, distance=stars.LY).get("reaches") or {}).get("lantern_rating")
    try:
        n = len(torches_fitted()) if far else 0
    except RuntimeError:
        n = 0
    return far / stars.LY * kit / n if n else None


def cast_reach(total, cap, kit):
    """(light-years one cast goes, up to total; why no farther; Torches laid for it, 0 for the fitted ones)."""
    reach, limit, laid = 0, "", 0
    for k in ([kit] if kit else []) + [0]:
        if reach and toward_fits(gp.call("get_cast_quote", target_id=0, distance=(reach + 1) * stars.LY), cap):
            break                                   # the fitted ones don't get past the laid ones: no need to search
        r, why = toward_reach(k, total, cap)
        most = rated_ly(k) if k and r >= 1 else None
        if most and r > most * 0.98:
            r, why = most * 0.98, "it's past the Torches' rating"
        if r > reach:
            reach, limit, laid = r, why, k
        limit = limit or why
        if reach >= total:
            break
    return reach, limit, laid


def toward_plan(p, most=None, pilot=False):
    """The next cast toward the place's system: {ok, why, ly, total, left, into, kit, torches, casts, .., risks}.
    most: no farther than this. pilot: for the autopilot, which also gets where to aim, and goes around the sun itself."""
    def no(why):
        return {"ok": False, "why": why, "risks": []}
    sh = gp.call("get_ship_state")
    me, here = sh.get("position"), sh.get("solar_system_id")
    if not me or not here:
        return no("no ship position")
    if docked():
        return no("you're docked: undock first")
    to = stars.star(p["sys"])
    if not to:
        return no(f"{p['sys_name'] or 'that spot'} isn't on the star map")
    at = galaxy_at(here)
    if not at:
        return no("can't work out where you are on the star map")
    if here == p["sys"]:
        return no("you're already there")
    total = math.dist(at, to)
    u = [(to[i] - at[i]) / total for i in range(3)] if total else [1.0, 0.0, 0.0]
    kit = kit_count()
    # the game's own distance to that system has to agree, or the line would point the wrong way
    into = gp.call("get_cast_quote", target_id=p["sys"], **({"lanterns": kit} if kit else {}))
    if into.get("distance") and abs(into["distance"] / stars.LY - total) > 1:
        return no(f"the game says {into['distance'] / stars.LY:,.1f} LY to {p['sys_name']}, the star map says {total:,.1f}")
    if into.get("distance"):
        total = into["distance"] / stars.LY         # just outside the system the map is too coarse
    cap = gp.call("get_vitals").get("capacitor_capacity") or 0
    if not cap:
        return no("can't read your Capacitors")
    reach, limit, laid = cast_reach(total, cap, kit)
    if most and reach > most:
        reach, limit = most, "it's past the Torches' rating"
    if reach < min(1, total):
        return no(limit or "the ship can't cast between the stars")
    lan = {"lanterns": laid} if laid else {}
    plan = {"ok": True, "why": "", "risks": [], "total": total, "kit": laid, "into": False, "at": at, "u": u}
    if reach >= total:
        q = into if laid == kit else gp.call("get_cast_quote", target_id=p["sys"], **lan)
        why = toward_fits(q, cap)
        if why:
            return no(f"{p['sys_name'] or 'it'} is in range, but the game won't cast into it: {why}")
        plan.update(into=True, ly=total, left=0, casts=0)
        if q.get("arrival") is not None and q["arrival"] < 0.995:
            plan["risks"].append(f"only {q['arrival']:.0%} likely to arrive whole")
    else:
        plan.update(ly=reach, left=total - reach, casts=math.ceil((total - reach) / reach))
        q = gp.call("get_cast_quote", target_id=0, distance=reach * stars.LY, **lan)
    plan.update({k: q.get(k) for k in ("charge_need", "charge_held", "charge_s", "transit_s", "fuel_kg", "settle_left_s")})
    if laid:
        plan["torches"] = max(0, torches_held() - laid)
        if plan["torches"] < plan["casts"] * laid:
            plan["risks"].append(f"{plan['torches']} Torches left after this, about {plan['casts'] * laid} needed to get there: you could be stranded")
    elif plan["casts"] and (q.get("fuel_kg") or 0) * (plan["casts"] + 1) > (q.get("fuel_held_kg") or 0):
        plan["risks"].append("not enough fuel for the casts after this one: you could be stranded")
    suns = suns_pos(here)
    plan["aim"] = [me[i] + u[i] * max([1e13] + [3 * math.dist(me, s) for s in suns or []]) for i in range(3)]
    if suns and pilot:
        near, passing = suns_gap(me, plan["aim"], suns)
        if passing and (near < SUN_FLOWN_M or near < SUN_NEVER_M and not ap.whole(q)):
            return dict(no(f"the way there runs {near / LIGHT_S:,.0f} light-seconds past the sun"), sun=True, aim=plan["aim"])
    elif suns:
        near, passing = suns_gap(me, [me[i] + u[i] * 1e15 for i in range(3)], suns)
        if passing and near < SUN_NEVER_M:
            return no(f"the way there runs {near / LIGHT_S:,.0f} light-seconds past the sun: cast somewhere else first")
        if passing and near < SUN_NEVER_M * 10:
            plan["risks"].append(f"passes {near / LIGHT_S:,.0f} light-seconds from the sun")
    plan["risks"] += hull_risk()
    return plan


def toward_aim(p, plan):
    if plan["into"]:
        return {"target_id": p["sys"]}
    me = gp.call("get_ship_state").get("position")
    if not me:
        raise RuntimeError("no ship position")
    return dict(zip("xyz", (me[i] + plan["u"][i] * 1e13 for i in range(3))), target_id=0, distance=plan["ly"] * stars.LY)


def toward_ready(p, plan):
    """Wait for the Emitters and the Capacitors. Returns "" when the game would cast now, or why it won't."""
    lan = {"lanterns": plan["kit"]} if plan["kit"] else {}
    t_end, most = time.time() + RECHARGE_S, 0
    while not job["stop"]:
        q = gp.call("get_cast_quote", **toward_aim(p, plan), **lan)
        if q.get("castable"):
            plan["q"] = q
            return ""
        need, held, settle = q.get("charge_need") or 0, q.get("charge_held") or 0, q.get("settle_left_s") or 0
        if q.get("code") or not (settle or need > held):
            return str(q.get("message") or q.get("why_not") or "the game won't cast there")
        if held > most + 1:                         # still filling: a big bank takes longer
            most, t_end = held, time.time() + RECHARGE_S
        if time.time() > t_end:
            return f"the Capacitors never filled ({held:,.0f} of {need:,.0f} MJ)"
        jlog(f"cast: Emitters settling, {settle:.0f} s left" if settle else f"cast: Capacitors filling, {held:,.0f} of {need:,.0f} MJ", keep=False)
        time.sleep(4)
    return "stopped"


def toward_fly(p, plan):
    """Make the cast. Returns "" once the ship is in another system or in open space, or why it isn't."""
    start = gp.call("get_ship_state").get("solar_system_id")
    if plan["into"]:                                # the game casts only into the last system of your route
        listed = lambda: any(str(t.get("target_id")) == str(p["sys"]) for t in gp.call("list_cast_targets").get("targets") or [])
        r = {} if listed() else gp.call("add_waypoint", system=str(p["sys"]))
        if r.get("code"):                           # it's a stop on the way already: make it the last one
            gp.call("remove_waypoint", system=str(p["sys"]))
            r = gp.call("add_waypoint", system=str(p["sys"]))
        for _ in range(5):
            if listed():
                break
            time.sleep(1)
        else:
            return "it wouldn't go on your route" + (f": {r.get('message')}" if r.get("message") else "")
    done = False
    try:
        if plan["kit"]:
            r = gp.call("deploy_cast", **toward_aim(p, plan))
        else:
            gp.call("stop")
            r = gp.call("cast_plot", **toward_aim(p, plan))
            if not r.get("code"):
                why = cast_turn(p["sys_name"] or p["name"])
                if why:
                    return why
                r = gp.call("cast_commit")
        if r.get("code") and r["code"] not in ("timeout", "pipe_error", "offline"):    # those may still be a cast
            plan["rating"] = "LanternRating" in json.dumps(r)
            return plain_error(r).get("message") or str(r["code"])
        charging = asked = False
        t_end = time.time() + (plan.get("charge_s") or 20) + (plan.get("transit_s") or 0) + 120
        while time.time() < t_end:
            sh = gp.call("get_ship_state")
            if sh.get("solar_system_id") not in (None, start):
                done = True
                return ""
            if job["stop"] and not asked:
                asked = True
                if not gp.call("cast_abort").get("code"):
                    done = True
                    return "stopped"
                jlog("cast: too late to stop, it's on its way")
            st = gp.call("get_cast_status")
            ph = st.get("phase") or {}
            if st.get("charging"):
                charging = True
                if not asked:
                    jlog("cast: charging" + (f", {ph['left_s']:.0f} s left" if ph.get("name") == "charge" and ph.get("left_s") else ""), keep=False)
            elif charging and ph.get("name") == "stopped":
                done = True
                return "the game stopped the charge"
            elif charging and not asked:
                jlog("cast: on its way", keep=False)
            time.sleep(1)
        return "no landing seen: check the game"
    finally:
        if not done:
            gp.call("cast_abort")


def cast_toward(p, accepted):
    """One cast toward the place's system. accepted: how many risks the button showed when you pressed it again."""
    name = p["sys_name"] or p["name"]
    try:
        jlog(f"cast toward {name}: checking")
        plan = toward_plan(p)
        if job["stop"]:
            return
        if not plan["ok"]:
            return jlog(f"can't cast toward {name}: {plan['why']}")
        if len(plan["risks"]) > accepted:
            return jlog(f"not casting toward {name}, something changed: {'; '.join(plan['risks'])}")
        why = toward_ready(p, plan) or toward_fly(p, plan)
        if why:
            return None if job["stop"] else jlog(f"can't cast toward {name}: {why}")
        jlog("cast: landing")
        t_end, sh = time.time() + 60, {}
        while time.time() < t_end:                  # the new system takes a few seconds to load
            sh = gp.call("get_ship_state")
            if sh.get("position"):
                break
            time.sleep(2)
        if sh.get("solar_system_id") == p["sys"]:
            jlog(f"landed in {name}: Go to takes you to {p['name']}")
        else:
            at = galaxy_at(sh.get("solar_system_id"))
            left = math.dist(at, stars.star(p["sys"])) if at else None
            held = f", {torches_held()} Torches left" if plan["kit"] else ""
            jlog((f"landed: {left:,.1f} LY to {name}" if left is not None else f"landed short of {name}") + held + ". Press Cast toward again to go on")
        job["stop"] = False                         # a Stop pressed too late has nothing left to stop
    except Exception as e:
        jlog(f"cast stopped: {e}")
    finally:
        job["running"] = False
        if job["stop"]:
            jlog("stopped")


# ---------- Set torches: move three Cast Torches to their best spots ----------
TORCH_FILE = os.path.join(DATA, "torches-before.json")      # where they were before the last move
HEAVY_ORE_T = 7.683        # tons in a cubic meter of Noble, the heaviest ore (show_info, 2026-12-30; Bloom 7.4, most 1 to 4)
FULL_SPARE = 1.02          # a full hold can't get heavier, only the fuel can
torch_plans = {}                                            # client pid -> the plan last shown


def torches_fitted(mods=None):
    if mods is None:
        for n in range(4):
            r = gp.call("list_modules")
            if not r.get("code"):
                break
            time.sleep(1)
        if r.get("code"):
            raise RuntimeError(plain_error(r).get("message") or r["code"])      # no answer must not pass for "none fitted"
        mods = r.get("modules") or []
    return {m["module_id"]: m for m in mods if m.get("type_name") == "Cast Torch"}


def torches_loose():
    for n in range(4):
        r = gp.call("list_cargo")
        if not r.get("code"):
            break
        time.sleep(1)
    if r.get("code"):
        raise RuntimeError(plain_error(r).get("message") or r["code"])
    return [int(i["item_id"]) for i in r.get("items") or [] if i.get("type_name") == "Cast Torch"]


def torch_quote():
    """A short hop's quote, for the bubble the fitted Torches make now. {} without one."""
    q = gp.call("get_cast_quote", target_id=0, distance=GTFO_KM[0] * 1000)
    return {} if q.get("code") else q


def torch_spots(item, sec, want=None):
    """{(x, y, level, facing): [quarter turns]} free on a Section, as the game lists them. want: stop once these are seen."""
    out, off = {}, 0
    while True:
        r = gp.call("list_exterior_spots", item_id=item, section_id=sec, offset=off)
        if r.get("code"):
            raise RuntimeError(plain_error(r).get("message") or r["code"])
        rows = r.get("spots") or []
        for s in rows:
            out.setdefault((s["x"], s["y"], s["level"], s["facing"]), []).append(s["quarter_turns"])
        off += 60
        if not rows or off >= (r.get("count") or 0) or (want and all(w in out for w in want)):
            return out
        time.sleep(0.1)


def torch_where(plan):
    words = {"up": "top", "down": "underside", "x+": "side", "x-": "side", "y+": "front", "y-": "back"}
    n = {}
    for k, _ in plan["picks"]:
        w = words.get(k[3], k[3]); n[w] = n.get(w, 0) + 1
    return f"{plan['section']} ({', '.join(f'{c} {w}' for w, c in n.items())})"


def torch_busy():
    """Why the Torches must stay where they are right now, or ""."""
    d = docked()
    if d or d is None:
        return "undock first" if d else "can't tell whether you're docked"
    st = gp.call("get_cast_status")
    if st.get("charging") or ((st.get("phase") or {}).get("left_s") or 0) > 0:
        return "a cast is under way"
    return ""


def hold_room():
    """Cubic meters still free in the hold, or None when the game doesn't say."""
    r = gp.call("list_cargo")
    c = r.get("containers")
    return None if r.get("code") or not isinstance(c, list) else sum(max(0, x.get("free") or 0) for x in c)


def torch_plan(full_hold=False):
    """Work out the best spots. {ok, why | note, moves, ...}; the plan itself is kept for the second press. Changes nothing.
    full_hold: for what the ship weighs once the room left in its hold is filled with the heaviest ore, not for what it weighs now."""
    pid = client["pid"]
    torch_plans.pop(pid, None)
    no = lambda why: {"ok": False, "why": why}
    why = torch_busy()
    if why:
        return no(why)
    secs, r = gp.call("list_sections"), gp.call("list_modules")
    if secs.get("code") or r.get("code"):
        return no(plain_error(secs if secs.get("code") else r).get("message"))
    mods = r.get("modules") or []
    fitted, loose = torches_fitted(mods), torches_loose()
    if len(fitted) + len(loose) < 3:
        return no(f"three Cast Torches are needed to aim a cast, you have {len(fitted) + len(loose)}")
    full = (secs.get("exterior_modules") or 0) >= (secs.get("exterior_limit") or 15)
    if (secs.get("exterior_limit") or 15) - (secs.get("exterior_modules") or 0) + len(fitted) < 3:
        return no("no room outside: take off another exterior module first")
    rows = [x for s in gp.call("get_ship_stats").get("sections") or [] for x in s.get("stats") or []]
    mass = next((x.get("value") for x in rows if x.get("label") == "Mass"), None)
    if not mass:
        return no("the game doesn't say how heavy the ship is")
    mass /= 1000
    if full_hold:
        room = hold_room()
        if room is None:
            return no("the game doesn't say how much room is left in your hold")
        heavy = mass + room * HEAVY_ORE_T
        need = max(mass, heavy * FULL_SPARE / torchfit.SPARE)       # best() adds SPARE itself
    else:
        heavy = need = mass
    now = torch_quote() if fitted else {}
    try:
        ship = torchfit.Ship(secs["sections"], mods)
        near = lambda s, k: any((m.get("placement") or {}).get("section_id") == s and
                                math.dist(ship.anchor(s, k)[0], (ship.anchor(s, torch_key(m)) or ((9e9,) * 3,))[0]) < 6 for m in fitted.values())
        only, best = {}, None
        for turn in range(3):
            best = torchfit.best(ship, need, False, budget=9 if turn == 0 else 6, only=only, seed=turn + 1)
            if not best or full or not loose or best["section_id"] in only:
                break
            s, want = best["section_id"], [k for k, _ in best["picks"]]
            ask = [k for k in want if not near(s, k)]          # a spot beside a fitted Torch opens up once that one is off
            free = torch_spots(loose[0], s, ask) if ask else {}
            if all(k in free for k in ask):
                break
            only[s] = set(free) | {k for k in ship.anchors[s] if near(s, k)}
            best = None
    except ValueError as e:
        return no(str(e))
    if not best:
        return no(f"found no spot for three Torches that carries a full hold ({heavy:,.0f} t): try it with Now" if full_hold
                  else "found no spot for three Torches that keeps the whole ship inside the bubble")
    fuel, cap = torchfit.fuel_kg(best["cap"]), (now.get("capacity_kg") or 0) / 1000
    card = next(s for s in secs["sections"] if s["section_id"] == best["section_id"])
    plan = {"ship": gp.call("get_ship_state").get("ship_item_id"), "section_id": best["section_id"], "section": card["name"], "picks": best["picks"],
            "cap": best["cap"], "mass": heavy, "full": bool(full_hold), "fitted": sorted(fitted), "ship_obj": ship}
    out = {"ok": True, "where": torch_where(plan), "fuel_kg": round(fuel), "cap_t": round(best["cap"]), "mass_t": round(heavy), "full": bool(full_hold),
           "off": len(fitted), "stow": max(0, len(fitted) - 3), "now_kg": round(torchfit.fuel_kg(cap, len(fitted))) if cap else None,
           "now_ok": bool(now.get("castable"))}
    if now.get("castable") and need * torchfit.SPARE <= cap * 1.02 and cap <= best["cap"] * 1.06 and len(fitted) == 3:
        return dict(out, best=True)
    torch_plans[pid] = plan
    return out


def torch_key(m):
    p = m.get("placement") or {}
    return p.get("x"), p.get("y"), p.get("level"), p.get("facing")


def torch_off(mid):
    """Take one Torch off, into the hold. "" when it's there."""
    r = gp.call("uninstall_module", module_id=mid)
    for _ in range(8):
        time.sleep(1.2)
        if mid not in torches_fitted():
            return ""
    return plain_error(r).get("message") or "it is still fitted"


def torch_on(item, sec, key, turns):
    """Fit one Torch and switch it on. "" when it's done."""
    was, why = set(torches_fitted()), "the game didn't fit it"
    for qt in turns:
        r = gp.call("install_exterior_module", item_id=item, section_id=sec, x=key[0], y=key[1], level=key[2], facing=key[3], quarter_turns=qt)
        refused = r.get("code") in ("game_error", "error", "refused", "no_fit")
        for _ in range(2 if refused else 8):            # a late answer may still have fitted it
            time.sleep(1.2)
            new = [m for k, m in torches_fitted().items() if k not in was]
            if new:
                if not new[0].get("online"):
                    r = gp.call("set_module_online", module_id=new[0]["module_id"], online=True)
                    if r.get("code"):
                        return "it is fitted but won't come online: " + str(plain_error(r).get("message"))
                return ""
        why = plain_error(r).get("message") or why
        if not refused:
            break
    return why


def set_torches():
    """The second press: move the Torches as shown, one at a time. Stop ends it between two Torches."""
    plan, done = torch_plans.pop(client["pid"] if getattr(_tls, "pid", None) is None else _tls.pid, None), 0
    try:
        if not plan:
            return jlog("torches: press Set torches again for a new plan")
        why = torch_busy()
        old = torches_fitted()
        if not why and (gp.call("get_ship_state").get("ship_item_id") != plan["ship"] or sorted(old) != plan["fitted"]):
            why = "the ship or its Torches changed since the plan was made: press Set torches again"
        if why:
            return jlog(f"torches not moved: {why}")
        with open(TORCH_FILE, "w", encoding="utf-8") as f:
            json.dump([{"module_id": k, "placement": m.get("placement")} for k, m in old.items()], f, indent=1)
        ship, sec, keys = plan["ship_obj"], plan["section_id"], [k for k, _ in plan["picks"]]
        spot = lambda k: ship.anchor(sec, k)[0]

        def gap(m, k):          # how far a fitted Torch is from a wanted spot
            a = ship.anchor(sec, torch_key(m)) if (m.get("placement") or {}).get("section_id") == sec else None
            return math.dist(a[0], spot(k)) if a else 1e9

        def put_back(mid, item):
            p = old[mid].get("placement") or {}
            if not p.get("facing"):
                return "it is in your hold"
            w = torch_on(item, p["section_id"], (p["x"], p["y"], p["level"], p["facing"]), [p["quarter_turns"]])
            return "put back where it was" if not w else "it is in your hold"
        for n, k in enumerate(keys):
            if job["stop"]:
                return jlog(f"torches: stopped with {done} of 3 moved" + (". Don't cast like this: press Set torches again" if done else ""))
            jlog(f"torches: {'moving' if plan['fitted'] else 'fitting'} {n + 1} of 3")
            in_way = sorted(old, key=lambda m: gap(old[m], k))
            off = [m for m in in_way if gap(old[m], k) < torchfit.FOOT] or in_way[:1]
            last = None
            for mid in off:
                w = torch_off(mid)
                if w:
                    return jlog(f"torches: stopped with {done} of 3 moved, one won't come off: {w}")
                last = mid, old.pop(mid)
            hold = torches_loose()
            if not hold:
                return jlog(f"torches: stopped with {done} of 3 moved, no Torch in the hold")
            item = last[0] if last and last[0] in hold else hold[0]
            free = torch_spots(item, sec, [k])
            w = torch_on(item, sec, k, sorted(free[k])) if k in free else "the game doesn't offer that spot"
            if w:
                tail = ""
                if last:
                    old[last[0]] = last[1]; tail = ", " + put_back(last[0], item)
                return jlog(f"torches: stopped with {done} of 3 moved: {w}{tail}. Don't cast like this: press Set torches again")
            done += 1
        for mid in list(old):
            w = torch_off(mid)
            if w:
                return jlog(f"torches: 3 are set, but a spare one won't come off: {w}")
        time.sleep(2)
        q = torch_quote(); cap = (q.get("capacity_kg") or 0) / 1000
        if not cap:
            return jlog("torches set, but the game gives no cast quote yet: check that they and the Torchlighter are online")
        if abs(cap / plan["cap"] - 1) < 0.03 and not q.get("over_capacity"):
            note = "" if q.get("castable") else f", can't cast right now: {q.get('why_not') or 'see the cast card'}"
            return jlog(f"torches set: {cap:,.0f} t bubble for {plan['mass']:,.0f} t {'with a full hold' if plan['full'] else 'of ship'}, about {torchfit.fuel_kg(cap):.0f} kg to open a cast{note}")
        seen = torchfit.lobes_seen(ship, sec, keys, cap)
        flip = [n for n, o in enumerate(seen) if o] if seen else []
        jlog(f"torches set, but the bubble is {cap:,.0f} t instead of {plan['cap']:,.0f}: " +
             (f"{len(flip)} of them grow{'s' if len(flip) == 1 else ''} out of the hull. Set every Torch to into the hull (R in the fitting view)" if flip
              else "check that all three are set to into the hull (R in the fitting view)"))
    except Exception as e:
        jlog(f"torches: stopped with {done} of 3 moved: {e}")
    finally:
        job["running"] = False
        job["stop"] = False


# ---------- Switch guns ----------
REARM_FILE = os.path.join(DATA, "guns-before.json")         # where guns were when they came off, per ship
rearm_plans = {}                                            # client pid -> (the plan last shown, when)
try:
    guns_before = json.load(open(REARM_FILE, encoding="utf-8"))
    guns_before = guns_before if isinstance(guns_before, dict) else {}
except Exception:
    guns_before = {}


def rearmer():
    return rearm.Rearm(gp.call, time.sleep, lambda t: jlog("guns: " + t), lambda: job["stop"], guns_before)


def rearm_save():
    with open(REARM_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(guns_before, f)
    os.replace(REARM_FILE + ".tmp", REARM_FILE)


def rearm_plan(to, layout, side=None, only=None):
    """What Switch guns would do. Changes nothing; the plan is kept for the second press."""
    rearm_plans.pop(client["pid"], None)
    try:
        why = torch_busy()
        if why:
            raise rearm.No(why)
        p = rearmer().plan(to, layout, side, only)
    except rearm.No as e:
        return {"ok": False, "why": str(e)}
    rearm_plans[client["pid"]] = p, time.time()
    return {"ok": True, "text": p["text"], "notes": p["notes"]}


LOADOUT_FILE = os.path.join(DATA, "loadouts.json")          # {ship: {list: [loadout], sel, last, on}}
LOADOUTS_MAX, UNSAVED = 12, "Last fit"
try:
    loadouts = json.load(open(LOADOUT_FILE, encoding="utf-8"))
    loadouts = loadouts if isinstance(loadouts, dict) else {}
except Exception:
    loadouts = {}


def loadouts_of(ship=None):
    return loadouts.setdefault(str(ship or gp.call("get_ship_state").get("ship_item_id")), {"list": [], "sel": None, "last": None, "on": None})


def loadouts_save():
    with open(LOADOUT_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(loadouts, f)
    os.replace(LOADOUT_FILE + ".tmp", LOADOUT_FILE)


def loadout_next(d):
    """What a left click puts on: the picked one, or when that is on already, the one before."""
    names = [x["name"] for x in d["list"]]
    return next((n for n in (d["sel"], d["last"]) if n in names and n != d["on"]), None)


def loadouts_view():
    """For the page's button. Reads nothing from the game."""
    d = loadouts.get(str((state.get("ship") or {}).get("ship_item_id")))
    return {"n": len(d["list"]), "on": d["on"], "next": loadout_next(d)} if d else {"n": 0, "on": None, "next": None}


def loadout_words(x):
    n = {}
    for g in x["guns"]: n[g["type"]] = n.get(g["type"], 0) + 1
    return ", ".join(rearm.s(c, t) for t, c in n.items())


def loadout_cmd(cmd, req):
    """The right-click list: read, pick, save, delete. None of it moves a gun."""
    ship = gp.call("get_ship_state")
    if not ship.get("ship_item_id"):
        return {"code": "no_ship", "message": plain_error(ship).get("message") or "can't read your ship"}
    d, name = loadouts_of(ship["ship_item_id"]), " ".join(str(req.get("name") or "").split())[:24]
    try:
        if cmd == "loadout_list":
            d["on"] = rearmer().worn(d["list"])
        elif cmd == "loadout_save":
            if not name:
                return {"code": "no_name", "message": "type a name for it first"}
            x = rearmer().snapshot(name)
            if name not in [y["name"] for y in d["list"]] and len(d["list"]) >= LOADOUTS_MAX:
                return {"code": "full", "message": f"{LOADOUTS_MAX} loadouts are the most: delete one first"}
            was = d["on"] or d["sel"]
            d["list"] = [x if y["name"] == name else y for y in d["list"]] if name in [y["name"] for y in d["list"]] else d["list"] + [x]
            d.update(on=name, sel=name, last=was if was != name else d["last"])
        elif name not in [y["name"] for y in d["list"]]:
            return {"code": "gone", "message": "that loadout isn't saved for this ship"}
        elif cmd == "loadout_pick":
            was = d["on"] or d["sel"]
            d.update(sel=name, last=was if was and was != name else d["last"])
        elif cmd == "loadout_del":
            d["list"] = [y for y in d["list"] if y["name"] != name]
            d.update({k: None for k in ("sel", "last", "on") if d[k] == name})
        loadouts_save()
    except rearm.No as e:
        return {"code": "no", "message": str(e)}
    return {"list": [{"name": x["name"], "text": loadout_words(x), "on": x["name"] == d["on"], "sel": x["name"] == d["sel"]} for x in d["list"]], "next": loadout_next(d)}


def switch_loadout(name):
    """The left click: put this loadout on."""
    try:
        why = torch_busy()
        if why:
            return jlog("loadout: " + why)
        R, d = rearmer(), loadouts_of()
        R.say = lambda t: jlog("loadout: " + t)
        x = next((x for x in d["list"] if x["name"] == name), None)
        if not x:
            return jlog("loadout: that one isn't saved for this ship")
        was = R.worn(d["list"])
        if was is None and name != UNSAVED:                       # never lose a fit that wasn't saved
            try:
                old = R.snapshot(UNSAVED)
                d["list"] = [y for y in d["list"] if y["name"] != UNSAVED] + [old]; was = UNSAVED; d["on"] = was
            except rearm.No:
                pass                                              # nothing on
        ok, said = R.equip(x, rearm_reload)
        d["on"] = name if ok else R.worn(d["list"])
        if ok and was != name and name == d["sel"]:
            d["last"] = was or d["last"]
        elif ok and name != d["sel"] and name != d["last"]:
            d.update(last=d["sel"], sel=name)
        loadouts_save()
        jlog("loadout: " + said)
    except Exception as e:
        jlog(f"loadout: {e}")
    finally:
        job["running"] = False
        job["stop"] = False


def rearm_reload(type_id, only=None):
    if reload_job["on"]:
        return "a reload was running already: press Reload guns"
    reload_job.update(on=True, status="")
    reload_with(type_id, only)                                     # clears "on" itself
    return reload_job["status"]


def switch_guns():
    """The second press."""
    try:
        p, t = rearm_plans.pop(getattr(_tls, "pid", None) or client["pid"], (None, 0))
        why = torch_busy()
        if not p or time.time() - t > 180:
            why = "the plan is too old: press Switch guns again"
        said = why or rearmer().run(p, rearm_save, rearm_reload)
        if not why:
            d = loadouts_of()
            if d["list"]:                                         # the guns on now may be another loadout, or none of them
                d["on"] = rearmer().worn(d["list"]); loadouts_save()
        jlog("guns: " + said)
    except Exception as e:
        jlog(f"guns: stopped: {e}")
    finally:
        job["running"] = False
        job["stop"] = False


# ---------- GTFO: an emergency cast to open space ----------
# It goes straight ahead, so there's no turn to wait for: only the charge, and the game forming the Aperture after it.
# Short on purpose: 5,000 light-seconds takes twice as long to charge.
GTFO_KM = (100000, 50000, 30000)      # the farthest of these the ship can pay for
GTFO_TRIES = 3
FLEE_KM = 10000                       # Mine under attack: at least this far, out of everyone's reach
FLEE_MAX_KM = 5e8                     # and at most this far, to land where the sun gives no more than FLEE_K
FLEE_K = 350
GTFO_GIVE_UP_S = 180
gtfo = Slot(running=False, status="", stop=False, why="")
GTFO_FILE = os.path.join(DATA, "gtfo.json")
gtfo_auto = {"on": False, "who": None, "seen": frozenset()}
try:
    gtfo_auto["on"] = json.load(open(GTFO_FILE, encoding="utf-8")).get("auto") is True
except Exception:
    pass


CAST_HOT_K = 780          # hotter than this and no cast starts (the game draws the line at 800 K, the cast's own heat included)


def gtfo_log(msg):
    gtfo["status"] = "GTFO: " + msg
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "GTFO: " + msg + "\n")
    except Exception:
        pass


def docked():
    """True, False, or None when the game doesn't say. (The game would let a docked ship cast.)"""
    if (gp.call("get_ship_state") or {}).get("berthed"):
        return True
    r = gp.call("available_commands")
    if not isinstance(r.get("commands"), list):
        return None
    return bool((r.get("situation") or {}).get("docked_anywhere")) or \
        any(c.get("reason") == "docked" for c in r["commands"] if c.get("name") == "stop")


def gtfo_quote(want=GTFO_KM[0]):
    """(quote, km) for the farthest hop straight ahead the ship can make, or (None, why not)."""
    shaky, why = None, "no answer from the game"
    for km in (want, *(k for k in GTFO_KM if k < want)):
        q = gp.call("get_cast_quote", target_id=0, distance=km * 1000)
        if q.get("code"):
            why = plain_error(q).get("message") or str(q["code"])
            if q["code"] in ("offline", "not_paired", "game_not_found", "scope_denied", "no_casting_vector"):
                break
            continue
        if q.get("castable") or q.get("settle_left_s"):
            if (q.get("arrival") if q.get("arrival") is not None else 1) >= 0.5:
                return q, km
            shaky = shaky or (q, km)          # likely to break on the way: still off grid, so better than staying
        else:
            why = q.get("why_not") or why
    return shaky or (None, why)


def gtfo_far():
    """How far straight ahead to cast to land somewhere cold, in km, or None when that way only leads into the heat."""
    try:
        t = MineTools()
        if not t.suns() or not t.heat_k():
            return GTFO_KM[0]                 # nothing to go by: as it always did
        return t.cold_ahead(GTFO_KM[0])
    except Exception:
        return GTFO_KM[0]


heat_of, heat_asked = {}, set()               # system -> how hot its star is; read on arrival, so GTFO needn't ask first


def heat_ready():
    try:
        MineTools().heat_k()
    except Exception:
        pass


def gtfo_wait(s):
    """Sleep, but wake up at once when cancelled. True when cancelled."""
    t_end = time.time() + s
    while time.time() < t_end and not gtfo["stop"]:
        time.sleep(min(0.25, max(0.01, t_end - time.time())))
    return gtfo["stop"]


def gtfo_cast(me, step, km=GTFO_KM[0]):
    """One try, fast: plot and commit at once, and only ask what's wrong when the game refuses.
    Returns "gone", "stopped", or why it failed."""
    done, t_end = False, time.time() + GTFO_GIVE_UP_S
    joined = False                            # a cast that was already under way: watched like our own, but it may be ending
    try:
        while True:
            # no turning: it casts wherever the Emitters point now, and anywhere will do
            r = gp.call("cast_plot", target_id=0, distance=km * 1000, align=False)
            step("plot")
            if gtfo["stop"]:
                return "stopped"
            if not r.get("code"):
                r = gp.call("cast_commit")
                step("commit")
            if not r.get("code") or r["code"] in ("timeout", "pipe_error", "offline"):
                break
            why = plain_error(r).get("message") or str(r["code"])
            st = gp.call("get_cast_status")
            if st.get("charging") or (st.get("phase") or {}).get("left_s"):
                joined = True                     # it may be one that is just being cancelled (2026-12-30): see it out, never take it for granted
                break
            q, km2 = gtfo_quote(km)
            if q is None:
                return str(km2)
            settle = q.get("settle_left_s") or 0
            if time.time() > t_end or (settle <= 0 and km2 >= km):
                return why                        # nothing the quote explains: the game just won't
            km = min(km, km2)
            t_settled = time.time() + settle
            while time.time() < t_settled:        # nothing can cast before the Emitters settle
                left = t_settled - time.time()
                gtfo_log(f"Emitters settling, {left:.0f} s until it can charge")
                if gtfo_wait(min(1, left)):
                    return "stopped"
        gtfo_log("charging")
        me = gp.call("get_ship_state").get("position") or me
        charging, idle, t_end = False, 0, time.time() + 120
        while time.time() < t_end:
            st = gp.call("get_cast_status")
            ph = st.get("phase") or {}
            name, left = ph.get("name"), ph.get("left_s")
            if gtfo["stop"] and not gp.call("cast_abort").get("code"):
                done = True
                return "stopped"                  # else the charge is done and it can't be called back
            pos = gp.call("get_ship_state").get("position")
            if me and pos and math.dist(pos, me) > (1e6 if joined else km * 500):
                done = True
                step("jump")
                gtfo_log(f"out: {math.dist(pos, me) / 1000:,.0f} km from where you were")
                return "gone"
            tail = f", {left:.0f} s left" if left else ""
            idle = idle + 1 if joined and not st.get("charging") and not left else 0
            if idle >= 3:
                done = True
                return "the cast under way was called off"
            if name == "charge":
                charging = True
                gtfo_log("charging" + tail)
            elif charging and name == "stopped":
                done = True
                return "the game stopped the charge"
            elif charging and name == "formation":
                gtfo_log("locked in, the Aperture is forming" + tail)
            elif charging and name:
                gtfo_log("going")
            time.sleep(0.5)
        return "no jump seen"
    finally:
        if not done:
            gp.call("cast_abort")


def gtfo_run(why):
    """Drop everything and cast away. why: "" for the button, else the hostile who set it off."""
    t0, times = time.time(), []

    def step(name):
        times.append(f"{name} {time.time() - t0:.1f}")
    try:
        gtfo_log(f"{why} on grid, leaving" if why else "leaving")
        d = docked()
        step("docked?")
        if d or (d is None and why):
            return gtfo_log("you're docked, so it stays put" if d else "can't tell whether you're docked, so press the button yourself")
        if job["running"]:                    # a flight, Leap, Orbit or Scoop has the helm: take it back
            job["why"] = "GTFO took over"
            job["stop"] = True
            leap = leap_module()
            if leap:
                gp.call("deactivate_module", module_id=leap)
            gp.call("stop")
            t_end = time.time() + 8
            while job["running"] and time.time() < t_end and not gtfo["stop"]:
                time.sleep(0.2)
            step("job stopped")
        me = gp.call("get_ship_state").get("position")
        km = gtfo_far()
        step("how far")
        if km is None:                        # the sun is that way: turning takes longer, but landing in it with nothing to hide behind kills
            gtfo_log("the sun is straight ahead: turning to a cold spot instead")
            job["stop"] = gtfo["stop"]
            h = _tls.hands = Hands(gp.call, lambda: None if h.casting else job.update(stop=True, why=TOOK))      # only its turning would fight you: once it charges, steer as you like
            over = threading.Event()
            threading.Thread(target=watch_hands, args=(h, over, getattr(_tls, "gp", None), _tls.pid, _tls.who), daemon=True).start()
            try:
                bad = MineTools().escape()
            finally:
                over.set(); _tls.hands = None
            step("turned and cast")
            if bad and h.taken and not h.casting and not gtfo["stop"]:
                return gtfo_log(TOOK + ", so it stopped turning the ship. Point away from the sun and press GTFO again")
            if not bad:
                return gtfo_log("out, somewhere cold")
            if gtfo["stop"]:
                return gtfo_log("cancelled")
            gtfo_log(f"{bad}: straight ahead then, and it will be hot there")
            km = GTFO_KM[0]
        for n in range(GTFO_TRIES):
            r = gtfo_cast(me, step, km)
            if r == "gone":
                return
            if r == "stopped" or gtfo["stop"]:
                return gtfo_log("cancelled")
            if n + 1 < GTFO_TRIES:
                gtfo_log(f"{r}: trying again")
                if gtfo_wait(1):
                    return gtfo_log("cancelled")
        t = gp.call("get_temperature").get("internal") or 0
        gtfo_log(f"CAN'T CAST: {r}" + (f". The ship is at {t:,.0f} K: Leap away, and press again below {CAST_HOT_K} K" if t >= CAST_HOT_K else ""))
    except Exception as e:
        gtfo_log(f"failed: {e}")
    finally:
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "GTFO timing (s): " + ", ".join(times) + "\n")
        except Exception:
            pass
        if not job["running"]:
            job["stop"] = False
        gtfo["running"] = False


def gtfo_start(why=""):
    if gtfo["running"]:
        return False
    gtfo.update(running=True, stop=False, why=why, status="GTFO: leaving")
    threading.Thread(target=on_own_client(gtfo_run), args=(why,), daemon=True).start()
    return True


def gtfo_watch(kos):
    """Called on every read of the grid: leave when a hostile shows up who wasn't there on the last one."""
    who = (client["pid"], client["name"])
    now = frozenset(k["name"].lower() for k in kos if k.get("name") and k["name"] != client["name"])
    here = (state.get("ship") or {}).get("solar_system_id")
    if here and here not in heat_asked:
        heat_asked.add(here)
        threading.Thread(target=on_own_client(heat_ready), daemon=True).start()
    first = gtfo_auto["who"] != who           # just started, or you switched characters: only look around
    new = now - gtfo_auto["seen"]
    gtfo_auto.update(who=who, seen=now)
    if gtfo_auto["on"] and new and not first:
        k = min((k for k in kos if (k.get("name") or "").lower() in new), key=lambda k: k.get("distance") or 0)
        gtfo_start(k["name"])


def gtfo_set_auto(on):
    with open(GTFO_FILE, "w", encoding="utf-8") as f:
        json.dump({"auto": bool(on)}, f)
    gtfo_auto["on"] = bool(on)
    return {"note": "GTFO will go off when a hostile lands on grid" if on else "automatic GTFO is off"}


def goto_place(p):
    """Cast to a saved place over 400 km away, Leap when it's over 20 km, then fly the rest."""
    job.update(running=True, stop=False)
    try:
        def ship_at():
            sh = gp.call("get_ship_state")
            if "position" not in sh:
                raise RuntimeError("no ship position")
            if sh.get("solar_system_id") != p["sys"]:
                raise RuntimeError(f"{p['name']} is in another system")
            return math.dist(sh["position"], p["pos"])
        d = ship_at()
        if d > CAST_MIN_M:
            why = cast_there(p)
            if job["stop"]:
                return
            d = ship_at()
            if why and d > GOTO_MAX_M:
                return jlog(f"can't cast to {p['name']}: {why}")
            if not why:
                jlog(f"landed {d/1000:,.1f} km from {p['name']}")
                if d > GOTO_MAX_M:
                    return
            else:
                jlog(f"no cast ({why}): Leaping instead")
        if d > LEAP_MIN_M:
            leap_point(p["pos"])
            if job["stop"]:
                return
            d = ship_at()
            if d > LEAP_MIN_M * 1.5:
                gp.call("stop")
                return jlog(f"stopped {d/1000:,.0f} km short of {p['name']}: {job['status']}")
        for attempt in range(4):
            r = gp.call("fly_to", ball_id=0, x=p["pos"][0], y=p["pos"][1], z=p["pos"][2], distance=100, go_around=True)
            if r.get("code"):
                return jlog("can't fly there: " + plain_error(r).get("message", r["code"]))
            jlog(f"{d/1000:,.1f} km out: flying the last bit to {p['name']}")
            t_fly = time.time()
            time.sleep(2)
            while not job["stop"]:
                fi = gp.call("get_flight_input")
                g = fi.get("guided") or {}
                if not fi.get("code") and not g.get("flight"):
                    break
                time.sleep(2)
            # just after a cast the game may still be ending the landing, which drops the flight: go again
            if job["stop"] or not str(g.get("last_end") or "").startswith("the game took") or time.time() - t_fly > 10:
                break
            time.sleep(4)
            if job["stop"]:
                break
        if not job["stop"]:
            jlog(f"{p['name']}: {g.get('last_end') or 'done'}, {ship_at()/1000:,.1f} km away")
    except Exception as e:
        jlog(f"stopped on error: {e}")
    finally:
        job["running"] = False
        if job["stop"]:
            jlog("stopped")


def place_cmd(cmd, req):
    pid = str(req.get("id") or "")
    if cmd == "place_save":
        return place_save(req)
    if cmd == "place_import":
        got = pl.from_text(req.get("text"))
        if not got:
            return {"code": "no_places", "message": "no place code in that text (it starts with [place])"}
        n = own_places.add(got)
        return {"note": f"added {n} place{'' if n == 1 else 's'}" + (f", {len(got)-n} already there" if n < len(got) else "")}
    if cmd == "place_sync":
        return tribe_places.set(req.get("url"), req.get("key"))
    if cmd == "place_edit":
        return {"note": "saved"} if own_places.edit(pid, req.get("name"), req.get("note")) else {"code": "gone", "message": "that place is gone"}
    if cmd == "place_remove":
        return {"note": "removed"} if own_places.remove(pid) else {"code": "gone", "message": "that place is gone"}
    p = own_places.get(pid) or tribe_places.get(pid)
    if not p:
        return {"code": "gone", "message": "that place is gone"}
    if cmd == "place_code":
        return {"code_line": pl.to_code(p)}
    if cmd == "place_route":
        r = gp.call("add_waypoint", system=str(p["sys"])); route["t"] = 0.0
        return plain_error(r) if r.get("code") else {"note": f"{p['sys_name'] or p['sys']} added to your route"}
    if cmd == "place_toward_quote":
        return {"plan": toward_plan(p)}
    if cmd == "place_toward":
        if job["running"]:
            return {"code": "busy", "message": "already travelling: Stop first"}
        job.update(running=True, stop=False, status="cast: checking")
        threading.Thread(target=on_own_client(cast_toward), args=(p, int(req.get("risks") or 0)), daemon=True).start()
        return {"started": True}
    if (state.get("ship") or {}).get("solar_system_id") != p["sys"]:
        return {"code": "other_system", "message": f"{p['name']} is in another system"}
    if cmd == "place_point":
        return point_at(None, p["pos"])
    if cmd == "place_quote":
        me = gp.call("get_ship_state").get("position")
        return {"quote": sun_quote(p, me)} if me else {"code": "no_position", "message": "no ship position"}
    if cmd == "place_goto":
        if job["running"]:
            return {"code": "busy", "message": "already travelling: Stop first"}
        job["running"] = True
        threading.Thread(target=on_own_client(goto_place), args=(p,), daemon=True).start()
        return {"started": True}
    return {"code": "not_allowed"}


# ---------- rock scans: send what your Material Analyzer found to the Saints' site ----------
rock_site = {"why_not": lambda: "this version has no link to the Saints' site", "send": None}      # filled in by Ghost Suite (saints.py)
rock_ready = {}           # post id -> (time, summary, ball ids), shown to you and waiting for the second press
rock_done = {}            # ball id -> share analyzed when it was sent: the same scan isn't sent twice
ROCK_NEAR = 10            # nothing selected: look for an analyzed rock among this many nearest
ROCK_PIECES_M = 3000      # pieces of one Shocked rock lie this close together


def rock_posted(ball, r):
    return (r.get("analyzed_share") or 0) <= rock_done.get(str(ball), -1) + 0.01


def rock_find(ball):
    """The analyzed rock to post (the selected one, else the nearest) with the other pieces of it: (row, {ball: reading})."""
    rows = [o for o in state.get("objects") or [] if o.get("group_name") == "Asteroid" and not o.get("ghost")]
    rows.sort(key=lambda o: o.get("distance") or 0)
    pick = [o for o in rows if str(o["ball_id"]) == str(ball)] if ball else rows[:ROCK_NEAR]
    if not pick:
        raise ValueError("select an asteroid" if ball else "no asteroid around")
    old = False
    for o in pick:
        r = gp.call("get_rock_analysis", ball_id=str(o["ball_id"]))
        if rk.analyzed(r):
            if ball or not rock_posted(o["ball_id"], r):
                break
            old = True
        if r.get("code") in ("scope_denied", "offline", "not_paired", "game_not_found"):
            raise ValueError(r.get("message") or r["code"])
    else:
        if old:
            raise ValueError("you already sent the scans near you")
        raise ValueError("nothing analyzed on it yet: hold your Material Analyzer on it first" if ball
                         else "no analyzed rock near you: scan one with your Material Analyzer first")
    got = {str(o["ball_id"]): r}

    def at(x):
        u = world_dir(x["azimuth"], x["elevation"])
        return [c * x["distance"] for c in u]
    if (o.get("name") or "").startswith("Shocked ") and o.get("azimuth") is not None:
        main = (r["materials"][0].get("variant") or {}).get("variant_id")
        for x in rows:
            if len(got) >= rk.PIECES_MAX:
                break
            if x is o or x.get("name") != o["name"] or x.get("azimuth") is None or math.dist(at(x), at(o)) > ROCK_PIECES_M:
                continue
            q = gp.call("get_rock_analysis", ball_id=str(x["ball_id"]))
            if rk.analyzed(q) and main in [(m.get("variant") or {}).get("variant_id") for m in q["materials"]]:
                got[str(x["ball_id"])] = q
    return o, got


def rock_cmd(cmd, req):
    if cmd == "rock_preview":
        if rock_site["why_not"]():
            return {"code": "not_set_up", "message": rock_site["why_not"]()}
        o, got = rock_find(req.get("ball_id"))
        if all(rock_posted(b, r) for b, r in got.items()):
            return {"code": "posted", "message": "you already sent this scan"}
        sysid = (state.get("ship") or {}).get("solar_system_id")
        s = rk.summary(o.get("name") or o.get("type_name") or "Rock", list(got.values()), "", system_name(sysid) if sysid else "")
        now = time.time()
        for k in [k for k, v in rock_ready.items() if now - v[0] > 60]:
            del rock_ready[k]
        rid = os.urandom(6).hex()
        rock_ready[rid] = (now, (str(o["ball_id"]), got[str(o["ball_id"])], sysid, s), {b: r.get("analyzed_share") or 0 for b, r in got.items()})
        return {"id": rid, "line": rk.line(s) + (f", in {s['system']}" if s["system"] else "")}
    if cmd == "rock_post":
        _, scan, balls = rock_ready.pop(str(req.get("id")), (0, None, None))
        if not scan:
            return {"code": "expired", "message": "press Send rock scan again"}
        ok, said = rock_site["send"](*scan)
        if not ok:
            return {"code": "not_sent", "message": "not sent: " + said}
        if ok != "test":                               # with the Test key nothing was stored: it can go again with the real one
            rock_done.update(balls)
        return {"note": f"{scan[3]['name']} {said}"}
    return {"code": "not_allowed"}


# ---------- Fire: keep every weapon on the active target (hit-scan guns aim at its centre, slugs are led) ----------
FIRE_TICK = 0.6           # seconds between aim updates; single-shot guns fire again as soon as they are ready
# ball: shoot this one, locked or not; None = the active target. held: beams that are on. ask: an assembly without
# an owner that you were asked about, and when
fire = Slot(on=False, status="", stop=False, ball=None, held=(), ask=(None, 0))
cleared = set()           # assemblies without a known owner that you said to shoot (second press)
ASK_S = 10.0


def nap(slot, seconds):
    """Sleep that ends at once when the slot is told to stop."""
    end = time.time() + seconds
    while not slot["stop"] and time.time() < end:
        time.sleep(0.04)


def fire_sure(ball):
    """A second press on the assembly you were asked about: it's not yours, shoot it."""
    b, t = fire["ask"]
    if b and str(ball) == b and time.time() - t < ASK_S:
        cleared.add(b)
    fire["ask"] = (None, 0)


def guns_off():
    """Let go of every beam now, on the urgent connection; the loops stop by themselves."""
    beams, drills = list(fire["held"]) + list(cut["held"]), list(mining["held"])
    fire["stop"], cut["stop"] = fire["on"], cut["on"]
    if mining["on"]:
        job["stop"] = True
    for m in beams:
        urgent.call("stop_weapon", module_id=m)
    for m in drills:
        urgent.call("stop_mining", module_id=m)


def fire_ball(ball):
    """The row to shoot without a lock, checked: (ball id, None) or (None, why not)."""
    o = next((x for x in state.get("objects") or [] if str(x.get("ball_id")) == str(ball)), None) if ball else None
    if not o:
        return None, "select what to shoot first (no lock needed), or lock it and Make active"
    if o.get("ghost"):
        return None, "that's only a last known spot: nothing there to shoot"
    if o.get("own_tribe"):
        return None, "that's yours or your tribe's: not firing"
    return str(o["ball_id"]), None


GUNS_S = 2.0              # re-read the weapons this often: a reloading or just-onlined gun rejoins
FIRE_GIVE_UP_S = 15.0     # stop when no gun could fire for this long
WAIT_CODES = ("empty", "offline", "cooldown")
# Beam reach by module type, from the game files (neotypeproperty "Range" rolls per crafted module: Cutting Laser
# 9.9-14.4 km; players see ~12 km). Fire holds beams until the target is this close: out of reach they light up and do nothing.
# Railgun: 45 km, times the slug's range roll (0.90 at worst).
REACH_M = {"Cutting Laser": 12500, "Railgun": 40500}
# Shots that fly (the charge's maxVelocity in the game files, m/s). The slug keeps your ship's own speed, so the lead
# comes from how the target moves relative to you: the same sum as the game's lead marker. No entry = hit-scan.
SHOT_MPS = {"Railgun": 8000.0}
# Readings come in up to ~0.3 s early or late (measured 2026-12-26: a ship at constant speed reads 72-152 m/s over
# 1.5 s), so the motion is a straight-line fit over a long watch, started over only when the target really turns.
TRACK_S = 7.0             # the target's motion is measured over this long...
TRACK_MIN_S = 2.0         # ... and a slug waits until it has been watched at least this long
TRACK_MIN_N = 5           # ... with this many readings
TURN_M = 25.0             # this far off the line sideways = it turned (uneven timing only shifts readings along the line)
SLUG_TICK = 0.3           # look this often while slugs are led
SLUG_GAP_S = 1.5          # after a slug, leave that gun alone this long (it needs 2.8-4.4 s): more readings instead
SEND_S = 0.05             # a shot's way to the server
REFIRE_GAP_S = 1.5        # a dropped beam only takes again after a stop and a short pause


def track_fit(track):
    """Straight line through [(time, offset from us)]: (mean time, offset then, velocity relative to us)."""
    n = len(track)
    tm = sum(t for t, _ in track) / n
    den = sum((t - tm) ** 2 for t, _ in track) or 1e-9
    return tm, [sum(p[i] for _, p in track) / n for i in range(3)], \
        [sum((t - tm) * p[i] for t, p in track) / den for i in range(3)]


def off_line(fit, p):
    """How far p lies sideways from the fitted path (metres)."""
    _, at, v = fit
    d = [p[i] - at[i] for i in range(3)]
    sp2 = _dot(v, v)
    k = _dot(d, v) / sp2 if sp2 > 1 else 0
    return math.sqrt(sum((d[i] - k * v[i]) ** 2 for i in range(3)))


def track_add(track, t, p):
    """The track with a new reading; only the newest ones are kept once the last two both lie off the old path."""
    track = [s for s in track if t - s[0] <= TRACK_S] + [(t, p)]
    if len(track) >= TRACK_MIN_N + 2:
        fit = track_fit(track[:-2])
        if all(off_line(fit, q) > TURN_M for _, q in track[-2:]):
            return track[-3:]
    return track


def rel_motion(track):
    """The path to lead by (see track_fit), None until the target has been watched long enough."""
    if len(track) < TRACK_MIN_N or track[-1][0] - track[0][0] < TRACK_MIN_S:
        return None
    return track_fit(track)


def lead_dir(p, v, speed):
    """Unit direction that puts a shot flying at speed on a target at offset p moving at v (both relative to us);
    None if it can't catch it."""
    a, b, c = _dot(v, v) - speed * speed, 2 * _dot(p, v), _dot(p, p)
    if a >= 0 or c <= 0:
        return None                                # the target outruns the slug
    t = (-b - math.sqrt(b * b - 4 * a * c)) / (2 * a)
    return _norm([p[i] + v[i] * t for i in range(3)])


def weapons():
    """Fitted modules that fire with fire_weapon: {module id: {name, mode, ready, why}} (ready = can fire now)."""
    out = {}
    for m in gp.call("list_abilities").get("modules") or []:
        act = next((a for a in m.get("abilities") or [] if "fire_weapon" in (a.get("commands") or [])), None)
        if not act:
            continue
        why = None if m.get("online") else "offline"
        if why is None and not act.get("usable"):
            why = act.get("reason") or "not ready"
        out[m["module_id"]] = {"name": m.get("name") or "weapon", "mode": m.get("fire_mode") or "single",
                               "reach": REACH_M.get(m.get("type_name") or m.get("name") or ""),
                               "speed": SHOT_MPS.get(m.get("type_name") or m.get("name") or ""),
                               "active": bool(m.get("active")), "why": why}
    return out


BEAM_TRACK_S = 3.5        # a beam follows turns: only the newest readings count
BEAM_TICK = 0.05          # hardly a pause while the target slides out from under the beam (2026-12-31: a Dowser took one graze per aim)
BEAM_MOVES_M = 10.0       # it moves less than this between two aims: straight at it is fine, at the calm pace


def beam_aim(track, hold, lag):
    """Where to point a beam that then stays put for hold seconds: (unit direction, metres of lead). The middle of the way it goes until then."""
    new = [s for s in track if track[-1][0] - s[0] <= BEAM_TRACK_S]
    last = track[-1][1]
    if len(new) < 2 or new[-1][0] - new[0][0] < 0.5:
        return _norm(last), 0.0
    tm, at, v = track_fit(new)
    ahead = time.time() + lag / 2 + SEND_S + hold / 2 - tm
    p = [at[i] + v[i] * ahead for i in range(3)]
    u, w = _norm(p), _norm(last)
    lead = math.dist(u, w) * math.hypot(*last)
    side = math.sqrt(max(0.0, _dot(v, v) - _dot(v, w) ** 2))      # how fast it crosses
    return (u, lead) if side * (hold + FIRE_TICK) > BEAM_MOVES_M else (w, 0.0)


NO_ARC = "can't point at it from here"
TOOLS = ("extractor", "analyzer")         # they fire like guns, but pull crude and read rocks: never at an enemy


def arms():
    """What Fire shoots with: the weapons and Cutting Lasers, not the tools."""
    return {m: g for m, g in weapons().items() if not any(t in g["name"].lower() for t in TOOLS)}


ARC_S = 300               # work out again after this long which way each weapon stands: you may have refitted
arc_memory = {}           # client -> (when, its weapons, {weapon: ways its base may point})


def arc_ways(guns):
    """Which way each weapon's base points on this ship. {} when that can't be worked out: then nothing is held for its arc."""
    pid = getattr(_tls, "pid", None) or client["pid"]
    old = arc_memory.get(pid)
    if old and old[1] == set(guns) and time.time() - old[0] < ARC_S:
        return old[2]
    try:
        secs, mods = gp.call("list_sections").get("sections"), gp.call("list_modules").get("modules")
        ways = arcs.mounts(secs, mods) if secs and mods else {}
    except (ValueError, KeyError, TypeError, AttributeError):
        ways = {}
    arc_memory[pid] = (time.time(), set(guns), ways)
    return ways


SIGHT_S = 3.0             # look this often whether something stands between us and the target
SIGHT_W = 60              # the guns sit off the ship's centre: a beam this wide should fit through too
SHOT_LOG = os.path.join(DATA, "shots.jsonl")      # every slug with its aim, on this PC only: to compare with the combat log


def line_of_sight(ball, dist):
    """(state, what): state "blocked" (something fills the straight line), "tight" (only a thin line fits), "clear" or None (unknown)."""
    for width, st in ((0, "blocked"), (SIGHT_W, "tight")):
        r = gp.call("look_around", ball_id=str(ball), reach=min(50000, max(1000, dist + 1000)), width=width)
        t = next((l for l in r.get("looks") or [] if "clear" in l), None)
        if not t:
            return None, ""
        if not t["clear"] and t.get("ball_id"):
            what = t.get("type_name") or "scenery"
            if what == "Dungeon Decor" or what.startswith("Unnamed type"):
                what = "scenery"
            return st, f"{what} at {(t.get('distance') or 0) / 1000:.1f} km"
    return "clear", ""


def log_shot(**row):
    try:
        if os.path.exists(SHOT_LOG) and os.path.getsize(SHOT_LOG) > 2_000_000:
            os.replace(SHOT_LOG, SHOT_LOG + ".old")
        with open(SHOT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def hold_why(risk):
    return risk if risk in (gd.GAME_DOWN, "can't read your tribe's member list") else \
        f"{risk} is in the line of fire" if risk not in unowned() else \
        f"{risk} is in the line of fire and may be a tribemate's (if it's an enemy's, press Fire on it twice)"


def unowned():
    """Names of the assemblies around whose owner the game doesn't give."""
    return {o.get("name") or o.get("type_name") for o in state.get("objects") or [] if o.get("player") and not o.get("own_tribe")
            and not o.get("owner_name") and not o.get("pilot_name")}


def fire_loop():
    end = time.time() + 5
    while cut["on"] and time.time() < end:        # Fire takes the lasers over from Salvage
        cut["stop"] = True; time.sleep(0.1)
    held = fire["held"] = set()                   # beams we are holding
    guard = gd.Guard(gp.call, gd.Crew(), cleared)
    rest = {}                                     # beam -> time it may fire again after the game dropped it
    track, tracked = [], None                     # recent (time, offset) of the target, and whose they are
    lag = 0.2                                     # how long a fire call takes
    stay, aimed = 0.8, {}                         # how long a beam stays on one aim, and when each was last aimed
    sight, sight_t, axes = (None, ""), 0, {}      # is the way clear, when we looked, and how the ship lies
    try:
        guns, guns_t = arms(), time.time()
        if not guns:
            fire["status"] = "fire: no weapon fitted"; return
        ways = arc_ways(guns)
        last_ok = time.time()
        name, crossing = "target", False
        while not fire["stop"]:
            viewed = getattr(_tls, "pid", None) == client["pid"]
            # the overview already reads the selected client's targets; another character's are read here
            act = fire["ball"]
            if not act:
                tg = (state.get("targets") if viewed else gp.call("list_targets")) or {}
                act = tg.get("active")
            if not act:
                fire["status"] = "fire: no target left"; break
            guard.refresh()
            no = guard.target(act)
            if no and no[0] == "own":
                fire["status"] = f"NOT firing: {no[1]} is yours or your tribe's"; break
            if no and no[0] == "unknown":
                fire["ask"] = (str(act), time.time())
                fire["status"] = f"NOT firing: the game doesn't say whose {no[1]} is, it may be a tribemate's. Press Fire again to shoot it anyway"; break
            if crossing and act == tracked:           # between two looks, by its path alone: twice the aims for the same reads
                for mid in list(held):
                    aim, lead = beam_aim(track, stay, lag)
                    if fire["stop"] or guard.line(act, aim, d.get("centre_distance") or dist, guns.get(mid, {}).get("reach"), led=lead > BEAM_MOVES_M):
                        break                            # the next look deals with it
                    gp.call("aim_weapon", module_id=mid, x=aim[0], y=aim[1], z=aim[2])
                    now = time.time(); stay += 0.3 * (min(now - aimed.get(mid, now - stay), 1.5) - stay); aimed[mid] = now
            if time.time() - guns_t >= GUNS_S:
                fresh = arms()
                if fresh:
                    if set(fresh) != set(guns):
                        ways = arc_ways(fresh)
                    guns, guns_t = fresh, time.time()
            t0 = time.time()
            d = gp.call("get_direction", ball_id=str(act))
            if "direction" not in d:
                fire["status"] = "fire: target gone"; break
            if act != tracked:
                track, tracked, sight_t = [], act, 0
            seen = (t0 + time.time()) / 2
            off = [c * (d.get("centre_distance") or d.get("distance") or 0) for c in d["direction"]]
            track = track_add(track, seen, off)
            x, y, z = d["direction"]
            if viewed:
                name = next((o.get("pilot_name") or o.get("name") or o.get("type_name") for o in state.get("objects") or []
                             if str(o.get("ball_id")) == str(act)), name)
            waiting = {}
            dist = d.get("distance", 0) or 0
            if time.time() - sight_t >= SIGHT_S and any(g.get("speed") and not g["why"] and dist <= (g.get("reach") or dist)
                                                        for g in guns.values()):
                sight, sight_t = line_of_sight(act, dist), time.time()
                axes = gp.call("get_flight_input")
            crossing, to = False, arcs.in_ship(d)
            for mid, g in guns.items():
                if fire["stop"]:
                    break
                ax, ay, az = x, y, z
                if g.get("reach") and dist > g["reach"]:
                    if mid in held:
                        gp.call("stop_weapon", module_id=mid); held.discard(mid)
                    waiting[mid] = f"out of reach (~{g['reach'] / 1000:g} km)"
                    last_ok = time.time()                    # not a failure: it fires once the target is close enough
                    continue
                if not arcs.reaches(ways.get(mid), g["name"], to, mid in held):
                    if mid in held:
                        gp.call("stop_weapon", module_id=mid); held.discard(mid); rest[mid] = time.time() + REFIRE_GAP_S
                    waiting[mid] = NO_ARC; last_ok = time.time(); continue      # fires by itself once the ship has turned
                if not g.get("speed"):
                    (ax, ay, az), lead = beam_aim(track, stay, lag)
                    crossing = crossing or lead > 0
                    risk = guard.line(act, (ax, ay, az), d.get("centre_distance") or dist, g.get("reach"), led=lead > BEAM_MOVES_M)
                    if risk:
                        if mid in held:
                            gp.call("stop_weapon", module_id=mid); held.discard(mid); rest[mid] = time.time() + REFIRE_GAP_S
                        waiting[mid] = "HOLDING: " + hold_why(risk); last_ok = time.time(); continue
                if g["mode"] == "beam" and mid in held:
                    r = gp.call("aim_weapon", module_id=mid, x=ax, y=ay, z=az)
                    now = time.time()
                    stay += 0.3 * (min(now - aimed.get(mid, now - stay), 1.5) - stay); aimed[mid] = now
                    if r.get("code") == "not_firing":
                        # the game let go: a straight refire doesn't take, so stop it and fire fresh after a pause
                        held.discard(mid); gp.call("stop_weapon", module_id=mid); rest[mid] = time.time() + REFIRE_GAP_S
                    else:
                        last_ok = time.time()
                    continue
                if time.time() < rest.get(mid, 0):
                    continue
                if g["why"] in ("empty", "offline"):
                    waiting[mid] = g["why"]; continue      # rejoins once the re-read says it can fire
                if g.get("speed"):
                    if sight[0] == "blocked":
                        waiting[mid] = f"holding: {sight[1]} is in the way"; last_ok = time.time(); continue
                    fit = rel_motion(track)
                    if fit is None:
                        waiting[mid] = "taking aim"; continue
                    tm, at, v = fit
                    late = time.time() + lag / 2 + SEND_S - tm      # where it is when the slug leaves
                    aim = lead_dir([at[i] + v[i] * late for i in range(3)], v, g["speed"])
                    if aim is None:
                        waiting[mid] = "target too fast to lead"; continue
                    ax, ay, az = aim
                    risk = guard.line(act, aim, d.get("centre_distance") or dist, g.get("reach"), led=True)
                    if risk:
                        waiting[mid] = "HOLDING: " + hold_why(risk); last_ok = time.time(); continue
                if fire["stop"]:
                    break
                t1 = time.time()
                r = gp.call("fire_weapon", module_id=mid, x=ax, y=ay, z=az)
                code = r.get("code")
                if g.get("speed"):
                    lag += 0.3 * (min(time.time() - t1, 1.0) - lag)
                    if not code:
                        rest[mid] = time.time() + SLUG_GAP_S
                        log_shot(t=round(time.time(), 2), gun=str(mid), target=name, ball=str(act), range=round(dist),
                                 to=[round(c, 5) for c in (x, y, z)], aim=[round(c, 5) for c in (ax, ay, az)],
                                 v=[round(c, 1) for c in v], watched=round(track[-1][0] - track[0][0], 1), lag=round(lag, 2),
                                 fwd=axes.get("forward"), up=axes.get("up"), sight=sight)
                if not code:
                    last_ok = time.time()
                    if g["mode"] == "beam":
                        held.add(mid); aimed[mid] = time.time()
                elif code == "cooldown":
                    last_ok = time.time()                    # firing, just between shots
                elif code in ("not_a_weapon", "unknown_module"):
                    g["why"] = code; waiting[mid] = code
                else:
                    if code in WAIT_CODES:
                        g["why"] = code
                    waiting[mid] = plain_error(r).get("message", code) if code not in WAIT_CODES else code
            if time.time() - last_ok > FIRE_GIVE_UP_S:
                fire["status"] = "fire stopped, no gun could fire: " + \
                                 "; ".join(f"{guns[m]['name']} {w}" for m, w in waiting.items()); break
            firing = len(guns) - len(waiting)
            if waiting and all(str(w).startswith("out of reach") for w in waiting.values()) and len(waiting) == len(guns):
                fire["status"] = f"holding fire: {name} at {dist / 1000:,.1f} km, out of reach (~{max(g['reach'] for g in guns.values() if g.get('reach')) / 1000:g} km): get closer"
                nap(fire, FIRE_TICK); continue
            if waiting and len(waiting) == len(guns) and NO_ARC in waiting.values():
                side = arcs.better([ways.get(m) for m, w in waiting.items() if w == NO_ARC])
                fire["status"] = f"holding fire: no gun can point at {name} from here. " + (f"Turn so it's {side}" if side else "Turn the ship")
                nap(fire, FIRE_TICK); continue
            fire["status"] = f"{'firing at' if firing else 'holding fire on'} {name} ({d.get('distance', 0)/1000:,.1f} km) · {firing}/{len(guns)} guns" + \
                             (" · " + "; ".join(f"{guns[m]['name']} {w}" for m, w in waiting.items()) if waiting else "") + \
                             (f" · tight shot past {sight[1]}: some slugs will hit it" if sight[0] == "tight" else "")
            hold = next((w for w in waiting.values() if str(w).startswith("HOLDING")), None)
            if hold:                             # the warning goes first: the page's line is short
                fire["status"] = f"{hold} · {firing}/{len(guns)} guns firing at {name}"
            if crossing and held:
                nap(fire, BEAM_TICK); continue
            nap(fire, SLUG_TICK if any(g.get("speed") and not g["why"] for g in guns.values()) else FIRE_TICK)
    except Exception as e:
        fire["status"] = f"fire stopped on error: {e}"
    finally:
        for mid in held:
            gp.call("stop_weapon", module_id=mid)
        if fire["stop"]:
            fire["status"] = "ceased fire"
        fire.update(on=False, stop=False, ball=None, held=())


# ---------- Salvage: hold the Cutting Lasers on the debris a wreck leaves, until it's cut up ----------
CUTTABLE = "Cuttable Container Debris"    # "Salvageable Debris": what lasers cut. The wreck beside it is only looted
CUT_NEAR_M = 1000         # a wreck's own debris lies this close to it
CUT_TICK = 1.0
CUT_CHECK_S = 4.0         # look this often whether the beams really bite
CUT_TRIES = 6             # fresh starts for a beam that is drawn but cuts nothing, before giving up on it
CUT_WAIT_S = 20.0         # stop when no laser could fire for this long
CUT_WHY = {"NoCharges": "no lens loaded", "NotEnoughEnergy": "capacitor too low", "TooHot": "overheated",
           "MiningLaserTooWeak": "lens too weak for this"}
CUT_DONE = "MiningTargetYieldsNothing"     # the game's word for a piece that is cut out. It stays on grid, so nothing else shows it
cut_out = {}              # pieces cut out: ball id -> when
cut = Slot(on=False, status="", stop=False, held=())
mine_log = minelog.Log(os.path.join(DATA, "mining-log.jsonl"))
hand_mining = handmine.HandMining(lambda *a, **k: gp.call(*a, **k), rock_memory, lambda row: mine_log.add(row))      # looked up when used: the Saints link listens in on it
hand_mining.tick = mine_ticks.aboard
mining = Slot(on=False, held={})      # the lasers Mine holds: module id -> where on the rock


def cut_target(ball):
    """What to cut for a right-clicked row: the debris itself, or the piece nearest to a wreck."""
    rows = [o for o in state.get("objects") or [] if not o.get("ghost")]
    o = next((x for x in rows if str(x["ball_id"]) == str(ball)), None)
    if not o:
        raise ValueError("it's no longer there")
    if o.get("group_name") == CUTTABLE:
        return str(o["ball_id"])

    def at(x):
        return [k * x["distance"] for k in world_dir(x["azimuth"], x["elevation"])]
    near = [(math.dist(at(x), at(o)), str(x["ball_id"])) for x in rows
            if x.get("group_name") == CUTTABLE and x.get("azimuth") is not None and str(x["ball_id"]) not in cut_out] if o.get("azimuth") is not None else []
    near = [n for n in near if n[0] <= CUT_NEAR_M]
    if not near:
        raise ValueError("nothing left to cut at this wreck: lasers only cut Salvageable Debris, the wreck itself is looted")
    return min(near)[1]


def cut_look(held, ball, far):
    """What one read says of the cut: "done" (the game says nothing is left), "on" (the beam ends on the piece), "through" (it goes past
    where the piece is) or ""."""
    b = gp.call("get_beam_state", module_id=max(held, key=held.get))
    if any(f.get("reason") == CUT_DONE and f.get("module_id") in held and f.get("at", 0) > held[f["module_id"]] for f in b.get("failures") or []):
        return "done"
    if str(b.get("hit_ball_id")) == str(ball):
        return "on"
    return "through" if b.get("firing") and not b.get("hit_ball_id") and (b.get("reach") or 0) > far + 1000 else ""


def cut_gone(ball, dist):
    """Is the piece off the grid? get_direction still answers for one that has just been cut up (2026-12-31), the list doesn't."""
    r = gp.call("list_nearby", distance=dist + 2000)
    if r.get("truncated"):
        r = gp.call("list_nearby", distance=dist + 2000, skip_group_ids=sorted({o["group_id"] for o in r.get("objects") or [] if o.get("group_id") and o.get("group_name") != CUTTABLE})[:50])
    return "objects" in r and not r.get("truncated") and all(str(o.get("ball_id")) != str(ball) for o in r["objects"])


def cut_loop(ball):
    held, rest, tries, note = {}, {}, {}, {}       # held: laser -> time it was fired
    cut["held"] = held
    guard = gd.Guard(gp.call, gd.Crew(), cleared)
    try:
        def lasers():
            return {m: g for m, g in weapons().items() if g["name"] == "Cutting Laser"}
        guns, guns_t = lasers(), time.time()
        if not guns:
            cut["status"] = "salvage: no Cutting Laser fitted"; return
        if all(g["why"] == "offline" for g in guns.values()):
            cut["status"] = "salvage: your Cutting Lasers are offline, bring them online first"; return
        me = (gp.call("get_ship_state").get("radius") or 0)
        last_ok, checked, seen, dropped_one = time.time(), time.time(), False, False
        while not cut["stop"]:
            d = gp.call("get_direction", ball_id=ball)
            if "direction" not in d:
                cut["status"] = "salvage: all cut up, Scoop picks up the pieces" if seen else "salvage: it's no longer there"; return
            now, dist = time.time(), d.get("distance") or 0
            look = cut_look(held, ball, d.get("centre_distance") or dist) if held else ""
            seen = seen or look == "on"
            if look == "done" or (look == "through" or dropped_one) and cut_gone(ball, dist):      # every laser goes off at once, no second try
                cut_out[str(ball)] = now
                cut["status"] = "salvage: all cut up, Scoop picks up the pieces" if seen or look == "done" else "salvage: it's no longer there"; return
            dropped_one = False
            if dist > REACH_M["Cutting Laser"]:
                for m in list(held):
                    gp.call("stop_weapon", module_id=m)
                held.clear(); last_ok = now
                cut["status"] = f"salvage: {dist / 1000:,.1f} km away, lasers reach ~{REACH_M['Cutting Laser'] / 1000:g} km: get closer"
                nap(cut, CUT_TICK); continue
            if now - guns_t >= GUNS_S:
                guns, guns_t = lasers() or guns, now
            u, cd = d["direction"], d.get("centre_distance") or dist
            size = max(0.0, cd - dist - me)
            side = _norm(_cross(u, [0, 1, 0] if abs(u[1]) < 0.9 else [1, 0, 0]))
            guard.refresh()
            no = guard.target(ball)
            risk = no[1] if no else guard.line(ball, u, cd, REACH_M["Cutting Laser"])
            if risk:
                for m in list(held):
                    gp.call("stop_weapon", module_id=m)
                    held.pop(m); rest[m] = now + REFIRE_GAP_S
                last_ok = now
                cut["status"] = "salvage lasers HOLDING: " + hold_why(risk) + ". Move so the line is clear"
                nap(cut, CUT_TICK); continue
            check = now - checked >= CUT_CHECK_S
            if check:
                checked = now
            for m, g in guns.items():
                if cut["stop"]:
                    break
                if tries.get(m, 0) > CUT_TRIES:
                    continue
                # a retry aims a little off the centre: a beam that didn't take there often does beside it
                k = 0.3 * size * (0, 1, -1)[tries.get(m, 0) % 3]
                aim = _norm([u[i] * cd + side[i] * k for i in range(3)])
                if m in held:
                    r = gp.call("aim_weapon", module_id=m, x=aim[0], y=aim[1], z=aim[2])
                    lost = r.get("code") == "not_firing"
                    if check and not lost and now - held[m] >= CUT_CHECK_S:
                        b = gp.call("get_beam_state", module_id=m)
                        fails = [CUT_WHY.get(f["reason"], f["reason"]) for f in b.get("failures") or []
                                 if f.get("module_id") == m and f.get("at", 0) > now - CUT_CHECK_S - 1]
                        on = str(b.get("hit_ball_id")) == str(ball)      # "hitting" flickers while the beam still lies on it
                        if b.get("hitting") and str(b.get("hit_ball_id") or ball) != ball:
                            note[m] = "something is in the way"
                        elif on or b.get("hitting") or (b.get("last_damage_at") or 0) > now - CUT_CHECK_S:
                            note.pop(m, None); tries[m] = 0; last_ok = now; seen = True; continue
                        else:
                            note[m] = fails[-1] if fails else "beam isn't biting, trying again"
                        if (b.get("heat") or {}).get("overheated"):
                            note[m] = "overheated"; rest[m] = now + (b["heat"].get("release_in_s") or 10) + 1; last_ok = rest[m]
                        else:
                            tries[m] = tries.get(m, 0) + 1
                        lost = True
                    if lost:
                        dropped_one = True               # is there anything left? Looked up before it fires again
                        held.pop(m); gp.call("stop_weapon", module_id=m); rest[m] = max(rest.get(m, 0), now + REFIRE_GAP_S)
                    continue
                if now < rest.get(m, 0):
                    continue
                if g["why"] and g["why"] != "cooldown":
                    note[m] = "already firing, let go of it first" if g["why"] == "active" else g["why"]; continue
                r = gp.call("fire_weapon", module_id=m, x=aim[0], y=aim[1], z=aim[2])
                if not r.get("code"):
                    held[m] = now; note.pop(m, None)
                elif r["code"] != "cooldown":
                    note[m] = plain_error(r).get("message", r["code"])
            why = "; ".join(sorted(set(note.values())))
            if all(tries.get(m, 0) > CUT_TRIES for m in guns) or time.time() - last_ok > CUT_WAIT_S and not held:
                cut["status"] = "salvage stopped: " + (why or "no laser could fire"); return
            cut["status"] = f"salvaging ({dist / 1000:,.1f} km) · {len(held)}/{len(guns)} lasers" + (" · " + why if why else "")
            nap(cut, CUT_TICK / 2)
        cut["status"] = "salvage lasers off"
    except Exception as e:
        cut["status"] = f"salvage stopped on error: {e}"
    finally:
        for m in held:
            gp.call("stop_weapon", module_id=m)
        cut.update(on=False, stop=False, held=())


# ---------- Reload guns: fill every Charge Rack with its lens or ammo, and top up its Coolant bay ----------
RELOAD_WAIT_S = 4.0       # loading takes a moment: wait this long for the rack or the cargo count to change
reload_job = Slot(on=False, status="")


def is_bulk(t):
    """Coolant and Propellant Grain go into a rack's bay, not its slots, and never into a gun."""
    n = (t.get("type_name") or "").lower()
    return "coolant" in n or "propellant" in n


def rack_room(rack):
    """Slots a reload can fill: the free ones and those holding a spent unit (a reload clears these into cargo)."""
    return max(0, (rack.get("slots") or 0) - (rack.get("slots_used") or 0)) + sum(bool(u.get("spent")) for u in rack.get("units") or [])


def rack_types(ch, fed):
    """What to load into a rack's slots, best first. fed = {type id: name} the Handling Rooms linked to this rack
    are set to: only those can be fired, the one with the fewest spares first. A rack with no room linked gets more
    of what it holds, or if it's empty, whatever there is most of in cargo."""
    good = [u["type_id"] for u in ch["rack"].get("units") or [] if not u.get("spent")]
    held = list(dict.fromkeys(u["type_id"] for u in ch["rack"].get("units") or []))
    avail = {a["type_id"]: a for a in ch.get("available") or [] if not is_bulk(a) and (a.get("quantity") or 0) > 0}
    if fed:
        want = sorted(fed, key=good.count)
    else:
        want = held or sorted(avail, key=lambda t: -avail[t]["quantity"])[:1]
    return [avail[t] for t in want if t in avail]


def rack_rooms():
    """{rack id: [Handling Room ids it supplies]} from the ship's module links; None if they can't be read."""
    r = gp.call("list_module_links")
    if "modules" not in r:
        return None
    return {m["module_id"]: [x["module_id"] for p in m.get("ports") or [] if p.get("direction") == "output"
                             for x in p.get("linked") or []] for m in r["modules"]}


def load_and_wait(mid, ch, t):
    """Load one type into a rack. Returns (charges read afterwards, how many left the cargo, the game's refusal)."""
    def count(c):
        return sum(a.get("quantity") or 0 for a in c.get("available") or [] if a["type_id"] == t["type_id"])
    before = count(ch)
    r = gp.call("load_charge", module_id=mid, type_id=t["type_id"])
    if r.get("code"):
        return ch, 0, r.get("message") or r["code"]
    end = time.time() + RELOAD_WAIT_S
    while time.time() < end:
        time.sleep(0.5)
        now = gp.call("list_charges", module_id=mid)
        if now.get("rack"):
            ch = now
            if count(now) < before:
                break
    return ch, max(0, before - count(ch)), None


def reload_turrets(mods):
    """No Charge Rack on the ship: load each online gun straight from cargo. Only empty or spent guns and part-used
    ammo are touched: loading puts what was in the gun back into cargo. Never Coolant or propellant, which would push the lens out."""
    done, notes, guns = [], [], []
    for m in mods:
        if m.get("group_name") not in ("Weapon", "Extractor") or m.get("type_name") == "Handling Room" or not m.get("online"):
            continue
        ch = gp.call("list_charges", module_id=m["module_id"])
        if "available" in ch and not ch.get("rack"):
            guns.append((m["module_id"], m.get("type_name") or "gun", ch))
        elif ch.get("code") not in (None, "no_charges"):
            notes.append(f"{m.get('type_name')}: {ch.get('message') or ch['code']}")
    same = {name: ch["loaded"]["type_id"] for _, name, ch in guns if ch.get("loaded")}      # what guns of this kind use
    for mid, name, _ in guns:
        ch = gp.call("list_charges", module_id=mid)              # the gun before may have used up the cargo
        cur = ch.get("loaded") or {}
        if (cur.get("health") or 0) > 0:
            continue                                             # a lens with life left
        avail = {a["type_id"]: a for a in ch.get("available") or [] if not is_bulk(a) and (a.get("quantity") or 0) > 0}
        want = cur.get("type_id") or same.get(name)
        t = avail.get(want) if want else max(avail.values(), key=lambda a: a["quantity"], default=None)
        ammo = bool(cur) and cur.get("health") is None           # rounds, not a lens
        if not t:
            if not ammo:
                notes.append(f"{name}: no {cur.get('type_name') or 'lens or ammo for it'} in cargo")
            continue
        r = gp.call("load_charge", module_id=mid, type_id=t["type_id"])
        if r.get("code"):
            notes.append(f"{name}: {r.get('message') or r['code']}"); continue
        end, had = time.time() + RELOAD_WAIT_S, cur.get("quantity") or 0
        ok = False
        while not ok and time.time() < end:
            time.sleep(0.5)
            now = gp.call("list_charges", module_id=mid).get("loaded") or {}
            ok = now.get("quantity", 0) > had if ammo else bool(now) and now.get("health") != 0
        if ok:
            done.append(f"{name} +{t['type_name']}")
        elif not ammo:                                           # ammo that didn't grow was already full
            notes.append(f"{name}: {t['type_name']} didn't load")
    if not guns and not notes:
        return "reload: no Charge Rack and no gun that takes lenses or ammo"
    return ("reloaded: " + "; ".join(done) if done else "guns already loaded" if not notes else "nothing loaded") + \
           (" · " + "; ".join(notes) if notes else "")


def top_up(mid, ch, got, why):
    """Propellant and Coolant for a rack's bay. Adds to got and why, returns the charges read afterwards."""
    bulk = [x for x in ch.get("available") or [] if is_bulk(x) and (x.get("quantity") or 0) > 0]
    bulk.sort(key=lambda x: "coolant" in x["type_name"].lower())     # propellant first: without it nothing fires
    for x in bulk:
        ch, n, err = load_and_wait(mid, ch, x)
        if n:
            got.append(f"{n:g} {x['type_name']}")
        elif "HoldFull" not in str(err):                         # a full bay is as it should be
            why.append(f"{x['type_name']}: {err or 'none taken, the bay may be full'}")
    return ch, any("coolant" in x["type_name"].lower() for x in bulk)


def tank(rack, links):
    """How full (%) the emptiest Coolant tank is that this rack refills. Each Handling Room has one; its guns' beam state shows it."""
    low = 101
    for room in (links or {}).get(rack) or []:
        for gun in links.get(room) or []:
            try:
                c = gp.call("get_beam_state", module_id=gun).get("coolant") or {}
            except Exception:                                    # only decides the order: never a reason not to load
                continue
            if c.get("percent") is not None:
                low = min(low, c["percent"]); break
    return low


def fill_bays(racks, links):
    """Coolant and propellant for every online rack [(id, name)], whatever ammo was picked, the driest first: one load takes
    all a bay can hold, so with little Coolant the order decides who gets it. Returns (what went in, what was wrong)."""
    done, notes, cool = [], [], False
    for mid, name in sorted(racks, key=lambda r: tank(r[0], links)) if len(racks) > 1 else racks:
        ch, got, why = gp.call("list_charges", module_id=mid), [], []
        if not ch.get("rack"):
            notes.append(f"{name}: {ch.get('message') or ch.get('code')}"); continue
        _, had = top_up(mid, ch, got, why)
        if not had:
            why.append("no Coolant left in cargo" if cool else "no Coolant in cargo")
        cool = cool or had
        if got:
            done.append(f"{name} +" + " +".join(got))
        if why:
            notes.append(f"{name}: " + ", ".join(why))
    return done, notes


def ammo_places():
    """Everything aboard that takes lenses or ammo: online Charge Racks with the Handling Rooms they supply, and online
    guns no rack feeds. Returns (places, notes); a place is {id, name, ch, rooms: {room: what get_room_ammo says}} (rooms None for a gun)."""
    r = gp.call("list_modules")
    if "modules" not in r:
        raise ValueError(r.get("message") or r.get("code") or "the game doesn't list your modules")
    links = rack_rooms()
    if links is None:
        raise ValueError("the game doesn't say what your racks feed, try again")
    mods, places, notes = {m["module_id"]: m for m in r["modules"]}, [], []
    racks = [m for m in r["modules"] if (m.get("type_name") or "").endswith(" Rack")]
    fed = {gun for m in racks for room in links.get(m["module_id"], []) for gun in links.get(room, [])}     # a rack's guns load themselves
    for m in r["modules"]:
        mid, name = m["module_id"], m.get("type_name") or "gun"
        rack = m in racks
        if name == "Handling Room" or not rack and (m.get("group_name") not in ("Weapon", "Extractor") or mid in fed):
            continue
        if not m.get("online"):
            if rack:
                notes.append(f"{name} is offline")
            continue
        ch = gp.call("list_charges", module_id=mid)
        if rack and ch.get("rack"):
            rooms = {x: gp.call("get_room_ammo", module_id=x) for x in links.get(mid, []) if (mods.get(x) or {}).get("type_name") == "Handling Room"}
            places.append({"id": mid, "name": name, "ch": ch, "rooms": rooms})
        elif not rack and "available" in ch:
            places.append({"id": mid, "name": name, "ch": ch, "rooms": None})
        elif ch.get("code") not in (None, "no_charges"):
            notes.append(f"{name}: {ch.get('message') or ch['code']}")
    return places, notes


def room_takes(a, t):
    """Can this Handling Room be set to ammo type t (or is it already)?"""
    return t in [(a.get("current") or {}).get("type_id")] + [c.get("type_id") for c in a.get("choices") or []]


def ammo_list():
    """The Reload menu: every lens and ammo type aboard that something on the ship can use, and where it goes."""
    places, notes = ammo_places()
    types = {}
    for p in places:
        rack, here = p["ch"].get("rack"), {}
        for a in p["ch"].get("available") or []:
            if not is_bulk(a) and (a.get("quantity") or 0) > 0:
                here[a["type_id"]] = (a.get("type_name"), a["quantity"], 0)
        for u in (rack or {}).get("units") or []:
            if not u.get("spent"):
                n, cargo, in_rack = here.get(u["type_id"], (u.get("type_name"), 0, 0))
                here[u["type_id"]] = (n, cargo, in_rack + 1)
        for t, (name, cargo, in_rack) in here.items():
            if p["rooms"] and not any(room_takes(a, t) for a in p["rooms"].values()):
                continue
            e = types.setdefault(t, {"type_id": t, "name": name or str(t), "cargo": 0, "racked": 0, "into": {}, "set": False})
            e["cargo"] = max(e["cargo"], cargo)               # every place sees the same cargo
            e["racked"] += in_rack
            e["into"][p["name"]] = e["into"].get(p["name"], 0) + 1
            now = [(a.get("current") or {}).get("type_id") for a in p["rooms"].values()] if p["rooms"] else [(p["ch"].get("loaded") or {}).get("type_id")]
            e["set"] = e["set"] or t in now
    out = sorted(types.values(), key=lambda e: e["name"])
    for e in out:
        e["into"] = [f"{n} x{k}" if k > 1 else n for n, k in e["into"].items()]
    return {"types": out, "notes": notes, "places": len(places)}


def other_spares(ch, t):
    return any(not u.get("turret_id") and not u.get("spent") and u["type_id"] != t for u in ch["rack"].get("units") or [])


def switch_rack(p, t, name):
    """Put type t in a rack whatever it was set to: its rooms are set to t, spares of other types go back to cargo, then
    it is filled, and guns still holding something else get t. Returns (what was done, what was wrong)."""
    mid, ch, got, why, free = p["id"], p["ch"], [], [], None
    ok = [x for x, a in p["rooms"].items() if room_takes(a, t)]
    for x in ok:
        a = p["rooms"][x]
        if (a.get("current") or {}).get("type_id") == t:
            continue
        r = gp.call("set_room_ammo", module_id=x, type_id=t)
        if r.get("code") and r["code"] != "already_set":
            return got, [f"its Handling Room won't switch to {name}: {r.get('message') or r['code']}"]
        got.append(f"set to {name}")
        if next((c.get("cannot_fire") for c in a.get("choices") or [] if c.get("type_id") == t), None):
            why.append(f"some of its guns can't fire {name}")
    if p["rooms"] and not ok:
        return got, [f"its Handling Room can't feed {name}"]

    def read():
        c = gp.call("list_charges", module_id=mid)
        if not c.get("rack"):
            raise ValueError(f"{p['name']}: {c.get('message') or c.get('code')}")
        return c
    had = sum(u["type_id"] == t and not u.get("spent") for u in ch["rack"].get("units") or [])
    for _ in range(3):                                           # the guns' old lenses come back as spares once the new ones are in
        ch = read()
        new = next((a for a in ch.get("available") or [] if a["type_id"] == t and (a.get("quantity") or 0) > 0), None)
        if other_spares(ch, t):
            r = gp.call("unload_charge", module_id=mid)           # takes out t's spares too: they go back in below
            if r.get("code") and r["code"] != "empty":
                free = f"the old ones can't go to cargo: {r.get('message') or r['code']}"
            else:
                end = time.time() + RELOAD_WAIT_S
                while time.time() < end:
                    time.sleep(0.5)
                    ch = read()
                    if not other_spares(ch, t):
                        break
            new = next((a for a in ch.get("available") or [] if a["type_id"] == t and (a.get("quantity") or 0) > 0), None)
        if not new or not rack_room(ch["rack"]):
            break
        ch, k, err = load_and_wait(mid, ch, new)
        if err or not k:
            free = err or free
            break
    ch = read()
    for u in ch["rack"].get("units") or []:                      # a gun that kept its old lens: out with it, and one of the new ones in
        if u.get("turret_id") and u["type_id"] != t and any(x["type_id"] == t and not x.get("turret_id") and not x.get("spent") for x in ch["rack"]["units"]):
            r = gp.call("unload_charge", module_id=u["turret_id"])
            if not r.get("code"):
                time.sleep(1)
                r = gp.call("load_turret_from_rack", module_id=u["turret_id"])
            if r.get("code") and r["code"] != "not_held_empty":
                why.append(f"a gun still has {u.get('type_name') or 'the old one'}: {r.get('message') or r['code']}")
    ch = read()
    good = [u for u in ch["rack"].get("units") or [] if u["type_id"] == t and not u.get("spent")]
    if len(good) > had:
        got.append(f"{len(good) - had} {name}")
    if not good:
        why.append(f"no {name} went in" + (f": {free}" if free else ""))
    elif free:
        why.append(free)
    elif rack_room(ch["rack"]):
        k = rack_room(ch["rack"])
        why.append(f"{k} slot{'' if k == 1 else 's'} unfilled, no more {name} in cargo")
    if not got and good and not why:
        got.append(f"{name} was in already")
    return got, why


def reload_with(t, only=None):
    """The Reload menu's pick: this type into every rack and gun aboard that takes it (only: just these module ids)."""
    done, notes = [], []
    try:
        places, notes = ammo_places()
        if only is not None:
            places = [p for p in places if p["id"] in only]
        name, hit = "", False
        for p in places:
            p["ch"] = ch = gp.call("list_charges", module_id=p["id"])      # the one before may have used up the cargo
            rack = ch.get("rack")
            x = next((a for a in (ch.get("available") or []) + ((rack or {}).get("units") or []) if a["type_id"] == t and a.get("quantity") != 0), None)
            if not x or not rack and p["rooms"] is not None:
                continue
            name = x.get("type_name") or name
            if rack:
                if p["rooms"] and not any(room_takes(a, t) for a in p["rooms"].values()):
                    continue
                hit = True
                reload_job["status"] = f"reloading {p['name']} with {name}"
                got, why = switch_rack(p, t, name)
            else:
                hit = True
                reload_job["status"] = f"reloading {p['name']} with {name}"
                cur = ch.get("loaded") or {}
                if cur.get("type_id") == t and (cur.get("health") or 0) > 0:
                    got, why = [f"{name} was in already ({cur['health'] * 100:.0f}%)"], []
                else:
                    _, k, err = load_and_wait_gun(p["id"], ch, t)
                    got, why = ([name], []) if k else ([], [err or f"{name} didn't load"])
            if got:
                done.append(f"{p['name']} (" + ", ".join(got) + ")")
            if why:
                notes.append(f"{p['name']}: " + ", ".join(why))
        if not hit:
            notes.insert(0, "that ammo isn't aboard any more, or nothing online takes it")
        racks = [(p["id"], p["name"]) for p in places if p["rooms"] is not None]
        if racks:                                                # every rack, also those that don't take the picked ammo
            reload_job["status"] = "reloading Coolant"
            a, b = fill_bays(racks, rack_rooms())
            done += a; notes += b
        reload_job["status"] = ("reloaded: " + "; ".join(done) if done else "nothing loaded") + (" · " + "; ".join(notes) if notes else "")
    except Exception as e:
        reload_job["status"] = f"reload stopped on error: {e}"
    finally:
        reload_job["on"] = False


def load_and_wait_gun(mid, ch, t):
    """Load a gun no rack feeds. Returns (charges read afterwards, did it load, the game's refusal)."""
    was = ch.get("loaded") or {}
    r = gp.call("load_charge", module_id=mid, type_id=t)
    if r.get("code"):
        return ch, False, r.get("message") or r["code"]
    end = time.time() + RELOAD_WAIT_S
    while time.time() < end:
        time.sleep(0.5)
        ch = gp.call("list_charges", module_id=mid)
        now = ch.get("loaded") or {}
        if now.get("type_id") == t and now.get("health") != 0 and (was.get("type_id") != t or was.get("health") == 0 or (now.get("quantity") or 0) > (was.get("quantity") or 0)):
            return ch, True, None
    full = was.get("type_id") == t and was.get("health") is None       # rounds that didn't grow: it was full
    return ch, full, None


def reload_guns():
    done, notes = [], []
    try:
        r = gp.call("list_modules")
        if "modules" not in r:
            reload_job["status"] = f"reload: {r.get('message') or r.get('code')}"; return
        racks, fed = [], {}                                       # fed: Handling Room -> {type id: name} it feeds
        for m in r["modules"]:
            name = m.get("type_name") or ""
            if name == "Handling Room":
                a = gp.call("get_room_ammo", module_id=m["module_id"]).get("current")
                if a:
                    fed[m["module_id"]] = {a["type_id"]: a.get("type_name")}
            elif name.endswith(" Rack"):
                if not m.get("online"):
                    notes.append(f"{name} is offline"); continue
                ch = gp.call("list_charges", module_id=m["module_id"])
                if ch.get("rack"):
                    racks.append((m["module_id"], name, ch))
                elif ch.get("code") != "no_charges":
                    notes.append(f"{name}: {ch.get('message') or ch.get('code')}")
        if not racks:
            # racks fitted but offline still feed the guns, so only a ship with none loads them directly
            reload_job["status"] = "reload: " + "; ".join(notes) if notes else reload_turrets(r["modules"]); return
        links = rack_rooms()
        # emptiest rack first, so it gets the spares when cargo is short
        racks.sort(key=lambda x: sum(not u.get("spent") for u in x[2]["rack"].get("units") or []) / max(1, x[2]["rack"].get("slots") or 1))
        for i, (mid, name, _) in enumerate(racks, 1):
            reload_job["status"] = f"reloading {name} ({i}/{len(racks)})"
            ch = gp.call("list_charges", module_id=mid)          # the rack before may have used up the cargo
            if not ch.get("rack"):
                notes.append(f"{name}: {ch.get('message') or ch.get('code')}"); continue
            got, why = [], []
            mine = {t: n for room, a in fed.items() if links is None or room in links.get(mid, []) for t, n in a.items()}
            if links is None:                                    # can't tell whose is whose: keep what suits this rack
                here = {x["type_id"] for x in (ch.get("available") or []) + (ch["rack"].get("units") or [])}
                mine = {t: n for t, n in mine.items() if t in here}
            types = rack_types(ch, mine)
            for t in types:
                if not rack_room(ch["rack"]):
                    break
                ch, n, err = load_and_wait(mid, ch, t)
                if n:
                    got.append(f"{n:g} {t['type_name']}")
                elif err:
                    why.append(err)
            if rack_room(ch["rack"]) and not why:
                n = rack_room(ch["rack"])
                names = [x for x in mine.values() if x] or \
                    [u["type_name"] for u in ch["rack"].get("units") or [] if u.get("type_name")][:1]
                other = [x["type_name"] for x in ch.get("available") or [] if not is_bulk(x) and x["type_id"] not in mine]
                why.append(f"{n} slot{'' if n == 1 else 's'} unfilled, no {'more ' if types else ''}{' or '.join(names) or 'lens or ammo for it'} in cargo"
                           + (f" (you have {', '.join(other)}: right-click Reload guns to switch)" if mine and other and not types else ""))
            if got:
                done.append(f"{name} +" + " +".join(got))
            if why:
                notes.append(f"{name}: " + ", ".join(why))
        reload_job["status"] = "reloading Coolant"
        a, b = fill_bays([(mid, name) for mid, name, _ in racks], links)
        done += a; notes += b
        reload_job["status"] = ("reloaded: " + "; ".join(done) if done else "nothing loaded") + \
                               (" · " + "; ".join(notes) if notes else "")
    except Exception as e:
        reload_job["status"] = f"reload stopped on error: {e}"
    finally:
        reload_job["on"] = False


# ---------- Repair: every repair unit on, one after the other, or every one off ----------
REPAIR_LOOK_S = 10        # the button also follows what you switch by hand: looked at this often (0.25 s a look), seldomer in flight and on a ship without any
REPAIR_TICK_S, REPAIR_FOR_S = 2.0, 40.0      # a unit stops only at the end of its cycle: waited for this long
repair = Slot(t=0, n=0, on=0, want=None, busy=False, until=0, status="")
repair_lock = threading.Lock()      # so a press just as the work ends is never lost
REPAIR_CYCLE_S = 12.0     # a plain Section Repair Unit's Duration (Show Info, 2027-01-01); each one built differs a little
DURATION = 73             # that attribute's id


def repair_cycle(mid):
    """Seconds one cycle of this unit takes, as Show Info gives it for the fitted one."""
    try:
        r = gp.call("show_info", item_id=mid)
        a = next((x for x in r.get("attributes") or [] if x.get("attribute_id") == DURATION), {})
        m = re.match(r"\s*([\d.,]+)\s*s", str(a.get("value") or ""))
        s = float(m.group(1).replace(",", "")) if m else 0
    except Exception:                     # only the spacing: the other units must start all the same
        s = 0
    return s if 1 <= s <= 120 else REPAIR_CYCLE_S


def repair_units(d):
    """The ship's repair units, and what the page shows of them. None when the game doesn't say."""
    r = gp.call("list_modules")
    d["t"] = time.time()
    if "modules" not in r:
        return None
    units = [m for m in r["modules"] if m.get("group_name") == "Repairer"]
    d.update(n=len(units), on=sum(bool(m.get("active")) for m in units))
    return units


def repair_look(pid):
    """From the overview's own loop: what the repair units do now."""
    d = repair.d(pid)
    every = REPAIR_LOOK_S if d["n"] and not job.d(pid)["running"] else 3 * REPAIR_LOOK_S
    if not d["busy"] and time.time() - d["t"] >= every:
        repair_units(d)


def repair_set(d):
    """Works toward the last thing you pressed (d["want"]) until every unit does it."""
    told, tries, why, was, units = set(), {}, {}, None, []
    gap, turn = None, 0.0                 # started this far apart, so their repairs land evenly over a cycle; turn: when the next may start
    try:
        while True:
            want = d["want"]
            if want != was:
                was, tries, why = want, {}, {}
            units = repair_units(d)
            if units is None:
                d["status"] = "repair: the game didn't answer, press it again"; break
            if not units:
                d["status"] = "no repair unit on this ship"; break
            waiting = False
            for m in units:
                i, r = m["module_id"], None
                if d["want"] != want:
                    break                                         # pressed again meanwhile: that counts
                if want and not m.get("active"):
                    told.discard(i)
                    if m.get("offline_reason"):
                        why[i] = m["offline_reason"]; continue
                    if tries.get(i, 0) >= 3:
                        continue
                    waiting = True
                    if time.time() < turn and m.get("online"):
                        continue
                    tries[i] = tries.get(i, 0) + 1
                    if not m.get("online"):
                        r = gp.call("set_module_online", module_id=i, online=True)
                        if r.get("code") or r.get("offline_reason"):
                            why[i] = r.get("offline_reason") or plain_error(r).get("message") or r["code"]; continue
                        if time.time() < turn:
                            tries[i] -= 1; continue               # powered up already, for when its turn comes
                    at = time.time()
                    r = gp.call("activate_module", module_id=i)
                    if r.get("code") or not r.get("active"):
                        why[i] = plain_error(r).get("message") or r.get("code") or r.get("note") or "it didn't start"
                        continue
                    why.pop(i, None)
                    if gap is None:
                        can = sum(not x.get("offline_reason") for x in units)
                        gap = repair_cycle(i) / can if can > 1 else 0.0
                        d["until"] = max(d["until"], at + gap * can + REPAIR_FOR_S)
                    turn = at + gap
                elif want and i in told:
                    waiting = True                                # told to stop a moment ago: it starts again once it has
                elif not want and m.get("active"):
                    waiting = True
                    if i not in told:
                        r = gp.call("deactivate_module", module_id=i)
                        if not r.get("code"):
                            told.add(i)
                        elif r["code"] != "not_active":
                            why[i] = plain_error(r).get("message") or r["code"]
            if d["want"] != want:
                continue
            n, on = d["n"], d["on"]
            if not waiting or time.time() > d["until"]:
                left = [why[m["module_id"]] for m in units if bool(m.get("active")) != want and m["module_id"] in why]
                note = " · " + "; ".join(sorted(set(left))) if left else ""
                with repair_lock:
                    if d["want"] != want:
                        continue
                    d.update(busy=False, status=(f"repair on: {on} of {n} running" if want else f"repair off: {on} of {n} still running" if on else "repair off") + note)
                return
            if d["want"] != want:
                continue
            d["status"] = ("starting the repair units" + (f", one every {gap:.1f} s".replace(".0 s", " s") + f" ({d['on']} of {d['n']} running)" if gap else "")) if want else "repair units stop at the end of their cycle"
            rest = time.time() + (min(REPAIR_TICK_S, max(0.1, turn - time.time())) if want and turn > time.time() else REPAIR_TICK_S)
            while d["want"] == want and time.time() < rest:       # pressed again: at once
                time.sleep(max(0.05, min(0.25, rest - time.time())))
    except Exception as e:
        d["status"] = f"repair stopped on error: {e}"
    d["busy"] = False


# ---------- Scoop: pick up everything loose around the ship ----------
TAKE_M = 2200             # take (the harpoon) reaches 2.5 km; fly closer to anything beyond this
SCOOP_MIN_M, SCOOP_MAX_M = 100, 100000
REEL_S = 9.0              # a pile that hasn't come closer for this long after a take isn't coming aboard
IN_REEL = 2               # orders open at a time: the harpoon brings in one after the other and drops what is more (2026-12-30: 16 orders, 10 piles)
SCOOP_TICK_S = 3.0        # between two looks at what is around; each look costs the game more the more lies there
GAME_SHARE = 0.25         # so when looks are slow, they come further apart: at most this part of the time goes into them
SCOOP_REST_MAX_S = 10.0
HOLD_EVERY_S = 30.0       # reading a hold with many stacks is slow too: this often, and when a pile doesn't come
REEL_MAX_S = 30.0         # and one still on its way gets this long in all
NO_SHOW = "didn't come aboard"
SCOOP_MISSES = 5          # this many piles in a row that never came aboard: something is wrong, stop
SCOOP_READS = 5           # a failed read of what's around is tried this often before giving up
SCOOP_EMPTY = 3           # done only after this many reads in a row with nothing left: a single read can come back short


def is_pile(o):
    """Loose things take picks up: ore piles, cut debris pieces and salvage. Whole rocks, cans and wrecks are left alone."""
    cat, grp = o.get("category_name"), o.get("group_name")
    if grp == CUTTABLE or (o.get("type_name") or "").lower().startswith("salvageable"):
        return False                    # must be cut first: take refuses it, only the pieces come aboard
    if cat in ("Module", "Charge", "Material"):
        return True                     # a fitted part has no place of its own in space: this one floats free
    if cat in ("Asteroid", "Commodity") and grp not in ("Asteroid", "Cuttable Container Debris", "Rift"):
        return True
    return grp in ("Salvage", "Salvageable Debris") or "salvage" in (o.get("type_name") or "").lower()


def is_turret(o):
    """A deployed gun: Cycle 8's Field Sentry, older turrets."""
    return bool(re.search(r"sentry|turret", f"{o.get('type_name') or ''} {o.get('group_name') or ''}".lower())) and "drone" not in (o.get("group_name") or "").lower()


def my_turrets(rng):
    """Ball ids of your own deployed guns. Scoop goes for these only: flying up to somebody else's is a good way to get shot."""
    r = gp.call("list_nearby", distance=rng, mine=True)
    return {str(o["ball_id"]) for o in r.get("objects") or [] if is_turret(o)}


def left_alone():
    """What the last look saw and Scoop doesn't take, for its message: "2 Field Sentry (not listed as yours), Can"."""
    out = [f"{f'{n} ' if n > 1 else ''}{t}" for t, n in list_piles.left.most_common(3)]
    return ", ".join(out) + (", ..." if len(list_piles.left) > 3 else "")


def list_piles(rng, skip=None, own=()):
    """Every loose pile within rng. A reply holds 100 objects at most: when more are around, ask again without
    the groups that hold no piles (whole rocks, ships...). skip: a set that remembers those groups for the next time."""
    skip = set() if skip is None else skip
    for _ in range(4):
        r = gp.call("list_nearby", distance=rng, **({"skip_group_ids": sorted(skip)[:50]} if skip else {}))
        if "objects" not in r:
            raise RuntimeError(r.get("message") or r.get("code") or "can't read what's around")
        objs = r["objects"]
        piles = [o for o in objs if is_pile(o) or str(o["ball_id"]) in own]
        if not skip:
            list_piles.left = collections.Counter((o.get("type_name") or "something unnamed") + (" (not listed as yours)" if is_turret(o) else "")
                                                  for o in objs if o not in piles and o.get("distance", 1e18) <= rng)
        more = {o["group_id"] for o in objs if o.get("group_id") and not (own and is_turret(o))} - {o.get("group_id") for o in piles} - skip
        if not r.get("truncated") or not more:
            break
        skip |= more
    return [o for o in piles if o.get("distance", 1e18) <= rng]


list_piles.left = collections.Counter()


def scoop_piles(rng, skip=None, own=()):
    """list_piles, tried again when the game doesn't answer for a moment."""
    for n in range(1, SCOOP_READS + 1):
        try:
            return list_piles(rng, skip, own)
        except RuntimeError as e:
            if n == SCOOP_READS or job["stop"]:
                raise
            jlog(f"scoop: the game didn't answer ({e}), trying again")
            time.sleep(2)


def fly_to_pile(ball, name, watch=None):
    """Get within harpoon reach. Returns "" or why not."""
    d = gp.call("get_direction", ball_id=ball)
    if d.get("distance", 0) > LEAP_MIN_M:
        me = gp.call("get_ship_state").get("position")
        if me and d.get("direction"):
            cd = d.get("centre_distance") or d["distance"]
            leap_point([me[i] + d["direction"][i] * cd for i in range(3)])
            if job["stop"]:
                return "stopped"
    r = gp.call("fly_to", ball_id=ball, distance=1500, go_around=True)
    if r.get("code"):
        return r.get("message") or r["code"]
    try:
        time.sleep(1)
        looked = time.time()
        while not job["stop"]:
            if watch and time.time() - looked > 5:
                looked = time.time(); watch()
            d = gp.call("get_direction", ball_id=ball)
            if "distance" not in d:
                return "it's gone"
            if d["distance"] < TAKE_M:
                return ""
            jlog(f"scoop: {d['distance']/1000:,.1f} km to {name}", keep=False)
            fi = gp.call("get_flight_input")
            g = fi.get("guided") or {}
            if not fi.get("code") and not g.get("flight"):
                end = str(g.get("last_end") or "the flight ended")
                if end.startswith("pilot took"):
                    job["stop"] = True          # you grabbed the controls: hand the ship back, don't fight for it
                    return "you took the controls"
                return end
            time.sleep(2)
        return "stopped"
    finally:
        gp.call("stop")


def scoop(rng, part=None):
    """Take every loose pile within rng of where the ship is now, nearest first.
    part: a dict to put the outcome in, when Mine calls this as one of its steps and keeps the job for itself."""
    if part is None:
        job.update(running=True, stop=False, why="", tells=True)
    n, skipped, tries, sent, misses, empty = 0, {}, {}, {}, 0, 0
    groups, hold_t, spent = set(), -1e9, 0.0       # groups without piles; when the hold was read; seconds the last look took
    rest = lambda: nap(job, min(SCOOP_REST_MAX_S, max(SCOOP_TICK_S, spent * (1 / GAME_SHARE - 1))))
    fails = {}                                     # pile -> flights or takes that failed: one more try each
    wanted = (part or {}).get("wanted") or ()      # Mine: the ore it is after comes first, then the nearest
    order = lambda o: (o.get("type_name") not in wanted, o["distance"])
    alone = False                                  # the last round: only the ones that didn't come, one at a time
    end = ""

    def failed(b, name, why):
        fails[b] = fails.get(b, 0) + 1
        if fails[b] >= 2:
            skipped[b] = why; jlog(f"scoop: skipping {name}: {why}")
        else:
            jlog(f"scoop: {name}: {why}, trying again")
            time.sleep(1.5)
    try:
        jlog(f"scoop: looking within {rng/1000:g} km")
        for _ in range(SCOOP_READS):
            start = me = gp.call("get_ship_state").get("position")
            if start or job["stop"]:
                break
            time.sleep(2)
        if not start and not job["stop"]:
            end = "the game doesn't say where your ship is"; return
        first = None
        own = set() if part is not None else my_turrets(rng)      # Mine leaves the guns you put out to guard you
        while not job["stop"]:
            if part and part.get("watch"):
                part["watch"]()                        # Mine: who is around. Raises when it has to hide or get out
            # a missed read keeps the last known place: taking it for "not moved" shrinks the circle and drops piles
            t0 = time.time()
            me = gp.call("get_ship_state").get("position") or me
            moved = math.dist(me, start)
            piles = {str(o["ball_id"]): o for o in scoop_piles(rng + moved, groups, own)}
            if wanted and part.get("only"):
                piles = {b: o for b, o in piles.items() if o.get("type_name") in wanted}
            now = time.time(); spent = now - t0
            if first is None:
                first = set(piles)
            for b in list(sent):                       # what became of the ones we fired at
                f = sent[b]
                if b not in piles:
                    f["gone"] += 1
                    if f["gone"] >= 2:             # missing from two reads in a row: one read can drop a pile by chance
                        del sent[b]; n += 1; misses = 0
                    continue
                f["gone"] = 0
                d = piles[b]["distance"]
                if now - f["t"] > REEL_S:
                    if d < f["d"] - 50 and now - f["t0"] < REEL_MAX_S:
                        f.update(t=now, d=d); continue      # slow, but still being reeled in
                    del sent[b]; hold_t = -1e9     # is it the hold?
                    if tries[b] >= 2:
                        skipped[b] = NO_SHOW; misses += 1
            if misses >= SCOOP_MISSES:
                end = f"{misses} piles in a row didn't come aboard (hold full?)"; break
            # what was in range at the start, plus new ones that surely are: the ship moves, the circle doesn't
            todo = [o for b, o in piles.items() if b not in skipped and b not in sent
                    and (b in first or o["distance"] + moved <= rng)]
            if not todo:
                if sent:
                    jlog(f"scoop: reeling in the last ones ({n} aboard, {len(sent)} to go)", keep=False)
                    empty = 0; rest(); continue
                late = [b for b, w in skipped.items() if w == NO_SHOW and b in piles]
                if late and not alone:                 # their order got lost: pressing Scoop again always got them (2026-12-31)
                    alone, misses = True, 0
                    for b in late:
                        del skipped[b]; tries[b] = 0
                    jlog(f"scoop: going back for {len(late)} that didn't come aboard"); continue
                empty += 1
                if empty < SCOOP_EMPTY:
                    rest(); continue
                break
            empty = 0
            if sum(not f["gone"] for f in sent.values()) >= (1 if alone else IN_REEL):
                jlog(f"scoop: reeling in ({n} aboard, {len(todo) + len(sent)} to go)", keep=False)
                rest(); continue
            if now - hold_t >= HOLD_EVERY_S:
                room, hold_t = gp.call("list_cargo").get("containers"), now
                if room and sum(max(0, c.get("free") or 0) for c in room) < 1:
                    end = "hold full"; break
            p = min(todo, key=order)
            b, name = str(p["ball_id"]), p.get("type_name") or p.get("name") or "pile"
            if p["distance"] > TAKE_M:
                why = fly_to_pile(b, name, part and part.get("watch"))
                if job["stop"]:
                    end = why if why != "stopped" else ""; break
                if why:
                    failed(b, name, why); continue
            r = gp.call("take", ball_id=b)
            if r.get("code"):
                why = str(r.get("message") or r["code"])
                low = (str(r["code"]) + " " + why).lower()
                if "not allowed" in low or "scope" in low:
                    end = "not allowed yet: press Pair with game"; break
                if "docked" in low or r["code"] in ("offline", "not_paired", "game_not_found", "not_in_space"):
                    end = why; break
                if any(w in low for w in ("full", "notenoughcargo", "notenoughspace", "not enough cargo",
                                          "not enough space", "not enough room", "capacity", "no room", "overload")):
                    end = f"hold full ({why})"; break
                if "cannot be taken" in low or "not_takeable" in low:
                    skipped[b] = why; jlog(f"scoop: skipping {name}: {why}"); continue
                failed(b, name, why); continue     # too far, out of energy...: often fine a moment later
            # to go = everything not aboard yet, the ones on their way in too, so a second try doesn't push it up
            jlog(f"scoop: taking {name} ({n} aboard, {len(todo) + len(sent)} to go)")
            now = time.time()
            sent[b] = {"t0": now, "t": now, "d": p["distance"], "gone": 0}; tries[b] = tries.get(b, 0) + 1
            more = [o for o in todo if o is not p and o["distance"] <= TAKE_M - 200]
            if more and not alone and sum(not f["gone"] for f in sent.values()) < IN_REEL:      # a second one from the same look
                p = min(more, key=order); b = str(p["ball_id"])
                if not gp.call("take", ball_id=b).get("code"):
                    jlog(f"scoop: taking {p.get('type_name') or 'pile'} ({n} aboard, {len(todo) + len(sent) - 1} to go)")
                    sent[b] = {"t0": now, "t": now, "d": p["distance"], "gone": 0}; tries[b] = tries.get(b, 0) + 1
            rest()
    except mn.Stop as e:                               # from watch: Mine deals with it
        end = str(e)
        raise
    except Exception as e:
        end = f"error, {e}"
    finally:
        # the reason comes first: the page's line is short and cuts off the end
        why = (job["why"] or end or "told to stop") if job["stop"] else end
        counts = f"{n} pile{'' if n == 1 else 's'} aboard"
        if sent:
            counts += f", {len(sent)} more on the way in"
        if skipped:
            counts += f", {len(skipped)} left ({next(reversed(skipped.values()))})"
        if why:
            text = f"Scoop stopped: {why} · {counts}"
        elif not n and not skipped:
            text = f"Scoop: nothing to take within {rng/1000:g} km" + (f". Left alone: {left_alone()}" if list_piles.left else "")
        else:
            text = f"Scoop done: nothing more to take within {rng/1000:g} km · {counts}"
        jlog(text)
        if part is None:
            job["end"] = {"id": time.time(), "at": time.strftime("%H:%M"), "text": text, "bad": bool(why)}
            job["tells"] = False
            job["running"] = False
        else:
            part.update(why=why, n=n)


def scoop_one(ball):
    """Right-click > Scoop: this one thing, whoever's it is. The harpoon for loose things and turrets, Take All for cans and wrecks."""
    job.update(running=True, stop=False, why="", tells=True)
    name, end, good = "it", "", ""
    try:
        r = gp.call("list_overview", ball_id=int(ball)); o = next(iter(r.get("objects") or []), None)
        if not o:
            end = r.get("message") or "it's gone"; return
        name = o.get("type_name") or o.get("name") or "it"
        jlog(f"scoop: {name}")
        if o.get("distance", 0) > SCOOP_MAX_M:
            end = f"it is more than {SCOOP_MAX_M/1000:g} km away"; return
        for n in (1, 2):
            if (gp.call("get_direction", ball_id=ball).get("distance") or 0) > TAKE_M:
                why = fly_to_pile(ball, name)
                if job["stop"] or why:
                    end = "" if why == "stopped" else why; return
            r = gp.call("loot" if o.get("lootable") else "take", ball_id=ball)
            if r.get("code") == "not_takeable" and not o.get("lootable"):
                end = "the game doesn't let you take it"; return
            if r.get("code"):
                end = str(r.get("message") or r["code"]); return
            if o.get("lootable"):
                good = f"Scoop: emptied {name}" if not r.get("cargo_full") else ""
                end = "" if good else f"hold full, {name} still has some left"; return
            t0, gone = time.time(), 0
            while time.time() - t0 < (REEL_S if n == 1 else REEL_S * 2) and not job["stop"]:
                nap(job, 1.5)
                gone = gone + 1 if "distance" not in gp.call("get_direction", ball_id=ball) else 0
                if gone >= 2:                      # one read can miss it by chance
                    good = f"Scoop: {name} is aboard"; return
            if job["stop"]:
                return
        end = f"{name} didn't come aboard (hold full?)"
    except Exception as e:
        end = f"error, {e}"
    finally:
        if job["stop"]:
            good = ""; end = job["why"] or end or "told to stop"
        text = good or f"Scoop stopped: {end}"
        jlog(text)
        job["end"] = {"id": time.time(), "at": time.strftime("%H:%M"), "text": text, "bad": not good}
        job["tells"] = False; job["running"] = False


# ---------- Mine: fly to a rock, cut it, take the ore, go on to the next (mining.py) ----------
SITE_IDS = sites.SITE_IDS


FLEE_LEAPS, FLEE_LEAP_M = 4, 200000      # too hot to cast: so many Leaps at most, each this far


class MineTools:
    """What mining.py needs from here. Made on the job's own thread, so everything goes to that character's client."""
    def __init__(self):
        self.pid, self.memory, self.held = getattr(_tls, "pid", None), rock_memory, mining["held"]
        self.guard = gd.Guard(gp.call, gd.Crew(), cleared)
        self.call, self.leap_point, self.piles, self.log = gp.call, leap_point, list_piles, mine_log.add
        self.tick = lambda ore, n: mine_ticks.aboard(self.pid or client["pid"], ore, n)

    def stopped(self):
        return job["stop"]

    def say(self, text):
        jlog(text, keep=" lasers · " not in text and " km to " not in text and " · spot " not in text)

    def sleep(self, seconds):
        nap(job, seconds)

    def lasers(self):
        return [m for m, g in weapons().items() if g["name"] == "Cutting Laser" and g["why"] != "offline"]

    def analyzers(self):
        return [m["module_id"] for m in gp.call("list_modules").get("modules") or [] if m.get("type_name") == "Material Analyzer" and m.get("online")]

    # travel, for Mine
    def sysid(self):
        if not getattr(self, "_sys", None):               # one job stays in one system
            self._sys = gp.call("get_ship_state").get("solar_system_id")
        return self._sys

    def friend(self, s):
        """Is this player of your tribe?"""
        crew = self.guard.crew
        return crew.read(gp.call) and crew.has(s.get("pilot_id"))

    def heal(self):
        """Use a Homeostatic Inoculation. True when it took."""
        for i in gp.call("list_cargo").get("items") or []:
            if i.get("type_name") == "Homeostatic Inoculation" and i.get("item_id"):
                r = gp.call("use_item", item_id=i["item_id"])
                jlog("mining: used a Homeostatic Inoculation" if not r.get("code") else "mining: the Homeostatic Inoculation didn't take: " + str(r.get("message") or r["code"]))
                return not r.get("code")
        return False

    def lag(self):
        """Seconds the game takes to answer now (the middle one of three)."""
        took = []
        for _ in range(3):
            t = time.time(); gp.call("get_temperature"); took.append(time.time() - t)
        return sorted(took)[1]

    def suns(self):
        return suns_pos(self.sysid())

    def places(self):
        """(cold spots [{id, name, pos}], heat constant, sites [{id, name}]), read once per system in as few calls as possible: each can take seconds."""
        s = self.sysid()
        if getattr(self, "_places", (None,))[0] != s:
            marks = {str(m.get("name")): m["position"] for m in gp.call("list_landmarks").get("landmarks") or [] if m.get("position")}
            rows = [{"id": int(t["target_id"]), "name": str(t.get("name") or "a site"), "d": t.get("distance") or 0} for t in gp.call("list_cast_targets").get("targets") or []]
            suns, me, k = suns_pos(s), gp.call("get_ship_state").get("position"), 0
            sites = sorted((r for r in rows if r["id"] >= SITE_IDS), key=lambda r: r["d"])
            for r in sites[:4] if suns and me else []:
                d = gp.call("get_direction", ball_id=r["id"])
                m = next((str(b.get("text")) for b in gp.call("get_map_info", item_id=r["id"]).get("body") or [] if b.get("caption") == "Local Temperature"), "")
                try:
                    r["pos"] = [me[i] + d["direction"][i] * d["centre_distance"] for i in range(3)]
                    k = float(m.split()[0].replace(",", "")) / sun_heat(1, r["pos"], suns); break
                except (KeyError, ValueError, IndexError):
                    pass
            cold = [dict(r, pos=marks[r["name"]]) for r in rows if r["id"] < SITE_IDS and r["name"] in marks and COLD_NAME.match(r["name"])]
            if k and cold:                                # anything missed: ask again next time
                self._places = (s, cold, k, sites)
            return cold, k, sites
        return self._places[1:]

    def sun_k(self, pos):
        """How hot a site at pos is, or None when the game doesn't say."""
        k, suns = self.places()[1], self.suns()
        return sun_heat(k, pos, suns) if suns and k else None

    def sites(self):
        rows = self.places()[2]
        for r in rows:
            if "pos" not in r:
                me, d = gp.call("get_ship_state").get("position"), gp.call("get_direction", ball_id=r["id"])
                if me and "direction" in d:
                    r["pos"] = [me[i] + d["direction"][i] * (d.get("centre_distance") or d["distance"]) for i in range(3)]
        return [r for r in rows if "pos" in r]

    def cast(self, pos, name, target=None):
        """Returns "" once landed, or why not. Never on a line that runs close past the sun."""
        me, suns = gp.call("get_ship_state").get("position"), self.suns()
        if not me or not suns:
            return "no ship or sun position"
        near, passing = suns_gap(me, pos, suns)
        if passing and near < SUN_NEVER_M:
            return "the way there runs too close past the sun"
        q = cast_quote({"pos": pos, "target": target, "exact": True}, me)
        if q.get("arrival") is not None and q["arrival"] < 0.995:
            return "something stands where the ship would land"
        return cast_to({"name": name, "pos": pos, "target": target} if target else {"name": name, "pos": pos, "exact": True})

    def escape(self):
        """Cast to somewhere cold, the quickest one to turn to. Returns "" once there."""
        me, suns, f = gp.call("get_ship_state").get("position"), self.suns(), gp.call("get_flight_input").get("forward")
        if not me or not suns or not f:
            return "no ship or sun position"
        rows, (cold, k, _) = [], self.places()
        for r in cold:
            d = math.dist(me, r["pos"])
            if d < 2e10 or sun_heat(k, r["pos"], suns) > 260:
                continue
            near, passing = suns_gap(me, r["pos"], suns)
            if not passing:
                rows.append((-sum(f[i] * (r["pos"][i] - me[i]) / d for i in range(3)), r))
        why = "no cold spot to cast to"
        for _, r in sorted(rows, key=lambda x: x[0])[:2]:
            why = self.cast(r["pos"], r["name"], r["id"])
            if not why or job["stop"]:
                return why
        return why

    def heat_k(self):
        s = self.sysid()
        if not heat_of.get(s):
            heat_of[s] = self.places()[1]
        return heat_of[s]

    def cold_ahead(self, km=FLEE_KM):
        """How far straight ahead (km) the nearest spot lies that isn't hot in full sun, or None: then the ship has to turn.
        A short hop from a hot site comes down in the open sun, with nothing to hide behind."""
        me, suns, f, k = gp.call("get_ship_state").get("position"), self.suns(), gp.call("get_flight_input").get("forward"), self.heat_k()
        if not me or not suns or not f or not k:
            return None
        while km <= FLEE_MAX_KM:
            to = [me[i] + f[i] * km * 1000 for i in range(3)]
            if sun_heat(k, to, suns) <= FLEE_K:
                return None if suns_gap(me, to, suns)[1] else km
            km *= 1.25
        return None

    def too_hot(self):
        return (gp.call("get_temperature").get("internal") or 0) >= CAST_HOT_K

    def flee(self):
        """Get out. Too hot to cast: Leap away from them until it isn't. Returns "" once out, or why not. You touch the controls: it's over."""
        h = getattr(_tls, "hands", None)
        if h:
            h.fleeing = True
        try:
            for _ in range(FLEE_LEAPS):
                if not self.too_hot():
                    why = self.cast_out()
                    if not why or job["stop"] or not self.too_hot():
                        return why
                if not self.leap_away():
                    break
            return "you took over" if job["stop"] else "too hot to cast" if self.too_hot() else self.cast_out()
        finally:
            if h:
                h.fleeing = False

    def leap_away(self):
        """One Leap away from whoever is after us, straight ahead when that is good enough: turning takes time. False when it can't."""
        me, f = gp.call("get_ship_state").get("position"), gp.call("get_flight_input").get("forward")
        if job["stop"] or not me or not f or not leap_module():
            return False
        ways = []
        for s in [s for s in gp.call("list_ships").get("ships") or [] if s.get("attacking_me") or s.get("targeting_me") or s.get("npc")][:6]:
            d = gp.call("get_direction", ball_id=s["ball_id"]).get("direction")
            if d:
                ways.append(d)
        away = _norm([-sum(w[i] for w in ways) for i in range(3)]) if ways and math.hypot(*(sum(w[i] for w in ways) for i in range(3))) > .1 else f
        if sum(f[i] * away[i] for i in range(3)) > 0.3:
            away = f
        jlog("mining: too hot to cast, Leaping away from them")
        leap_point([me[i] + away[i] * FLEE_LEAP_M for i in range(3)])
        now = gp.call("get_ship_state").get("position")
        return not job["stop"] and bool(now) and math.dist(now, me) > 5000

    def cast_out(self):
        """Under attack: cast straight ahead at once, no turning, as far as it takes to land somewhere cold. Returns "" once out."""
        far = None if gtfo["running"] else self.cold_ahead()
        if not far:
            return self.escape()
        q = gp.call("get_cast_quote", target_id=0, distance=far * 1000)
        clear = q.get("castable") is not False and not q.get("code") and (q.get("arrival") if q.get("arrival") is not None else 1) >= 0.5     # else a rock is right ahead: turn away from it
        if not clear:
            return self.escape()
        t0, times = time.time(), []
        gtfo.update(running=True, stop=False, why="", status="GTFO: leaving")       # shows as GTFO, and its button cancels it
        try:
            why = gtfo_cast(gp.call("get_ship_state").get("position"), lambda n: times.append(f"{n} {time.time() - t0:.1f}"), far)
        finally:
            gtfo["running"] = False
            jlog("mining: getting out took (s): " + ", ".join(times))
        if why == "stopped":
            return "you cancelled it"
        if why != "gone":
            return self.escape()
        t_end = time.time() + 30                          # down first: the next cast can't be plotted before that
        while time.time() < t_end and not job["stop"]:
            ph = gp.call("get_cast_status").get("phase") or {}
            if ph.get("name") in (None, "landing") and not ph.get("left_s"):
                break
            time.sleep(1)
        if (gp.call("get_temperature").get("external") or 0) > mn.HOT_K and not job["stop"]:
            bad = self.escape()
            if bad:
                jlog("mining: out of reach, but it's hot here and no cold spot worked: " + bad)
        return ""

    wanted, only = (), False                              # ore types Scoop takes first, or takes alone
    def scoop(self, rng, watch=None):
        part = {"watch": watch, "wanted": self.wanted, "only": self.only}
        scoop(rng, part)
        return part["why"], bool(part["why"])

    def hostiles(self):
        kos = state.get("kos") if client["pid"] == self.pid else None
        return ", ".join(str(k["name"]) for k in kos[:3]) if kos else ""


craft_wants = {"fn": None}        # the Suite puts Craft's shopping list here: {items on board} -> {rock family: {ores}}


def mine(plan):
    why, good = "", False
    try:
        miner = mn.Miner(MineTools(), plan)
        why, good = miner.run_map() if plan.get("map") else miner.run()
    except Exception as e:
        why = f"error, {type(e).__name__}: {e}"
    finally:
        for m in list(mining["held"]):
            gp.call("stop_mining", module_id=m)
        if not any(w in why for w in ("took the controls", "moved away")):
            gp.call("stop")
        if job["stop"]:
            why, good = job["why"] or why or "you took the controls", False
        text = ("Mapping" if plan.get("map") else "Mining") + (" done: " if good else " stopped: ") + (why or "told to stop")
        jlog(text)
        job["end"] = {"id": time.time(), "at": time.strftime("%H:%M"), "text": text, "bad": not good}
        mining.update(on=False, held={})
        job["tells"] = False
        job["running"] = False


def mine_start(req):
    """ball_id: this rock. mem: this remembered one. craft: whatever the shopping list needs. more: go on to others like it."""
    if job["running"]:
        return {"code": "busy", "message": "already travelling: Stop first"}
    if fire["on"] or cut["on"]:
        return {"code": "busy", "message": "your lasers are in use: cease fire first"}
    plan = {"more": bool(req.get("more") or req.get("craft"))}
    if req.get("craft"):
        fn = craft_wants["fn"]
        if not fn:
            return {"code": "no_craft", "message": "Craft isn't part of this app: use GHOST SUITE"}
        plan["wants"] = fn
    if req.get("mem"):
        e = rock_memory.get(str(req["mem"]))
        if not e:
            return {"code": "gone", "message": "that rock isn't remembered any more"}
        if e["kind"] != "rock":
            return {"code": "not_a_rock", "message": "Cutting Lasers don't mine rifts"}
        if (state.get("ship") or {}).get("solar_system_id") != e["sys"]:
            return {"code": "other_system", "message": f"{e['name']} is in {e['sys_name'] or 'another system'}"}
        ball = rock_memory.ball_of(e["id"])
        plan.update({"ball": ball} if ball else {"mem": e["id"], "pos": e["pos"]}, name=e["name"])
    elif req.get("ball_id"):
        o = next((x for x in state.get("objects") or [] if str(x.get("ball_id")) == str(req["ball_id"])), None)
        if not o or o.get("ghost") or o.get("group_name") != "Asteroid":
            return {"code": "not_a_rock", "message": "select an asteroid first"}
        plan.update(ball=str(o["ball_id"]), name=o.get("name") or o.get("type_name"))
    elif not req.get("craft"):
        return {"code": "not_a_rock", "message": "select an asteroid first"}
    if req.get("map"):
        if not plan.get("ball"):
            return {"code": "too_far", "message": "go to the rock first: only one on your grid can be mapped"}
        plan.update(map=True, more=False)
    if req.get("ore"):
        if not plan.get("ball") or not rock_memory.map_of(plan["ball"]):
            return {"code": "no_map", "message": "map this rock first"}
        ore, seen = str(req["ore"])[:80], rock_memory.map_of(plan["ball"])
        part = rs.average(seen, {ore})
        if not part:
            return {"code": "not_mapped", "message": f"the map shows no {ore}: map the rock again from another side"}
        best = rs.best_share(seen, [q["at"] for q in seen], {ore})
        plan["about"] = (f"{ore}: {part:.1%} of the mapped rock, up to {best:.1%} in the best spot" + (
            "; spread evenly, so aiming won't help much" if best < 1.5 * part else "") + f". Expect about {1 / best - 1:,.0f} m³ of other rock per m³ there" if best < .5 else f"{ore}: up to {best:.0%} in the best spot")
        jlog(plan["about"])
        plan.update(ore=ore, more=False)
    if plan["more"] and not req.get("craft"):
        plan["like"] = rm.family(plan["name"])
    job.update(running=True, stop=False, why="", tells=True, status=("mapping" if plan.get("map") else "mining") + ": getting ready")
    mining.update(on=True, held={})
    threading.Thread(target=on_own_client(mine), args=(plan,), daemon=True).start()
    return {"started": True}


# ---------- Dock: fly close, then the game's own Dock, always pinned to a Docking Clamp ----------
DOCK_CLOSE_M = 50.0           # fly this close in the pilot's own view first: the game's dock forces its Docking Cam
DOCK_NEAR_M = (50.0, 25.0)    # and closer still when dock says too far (it measures port to port)
DOCK_LEAP_M = 2500            # a Leap there ends this far from the hull
DOCK_S = 240                  # give up on one flight in after this long
DOCK_PAIRS = 3                # clamp pairs to fly before giving up (one that can't close hangs a few metres off)
CLAMP_LANES = ("dock", "quay")   # both use your Docking Clamps; the third lane, connect, joins Section ports: never used
DOCK_ENDS = {"blocked": "something is in the way", "cannot_move": "the ship can't move (fuel or power?)", "timed_out": "it took too long",
             "cancelled": "docking was cancelled", "plan_ended": "docking mode ended", "failed": "the game ended it",
             "slipped": "the magnet caught the ship, then lost it: press Dock again"}
DOCK_SLIP_S = 10              # caught but neither docked nor held for this long: the magnet lost it


def dock_fly(ball, near):
    """Fly to within near metres. Returns "" once the flight is over, or why it can't go on."""
    r = gp.call("fly_to", ball_id=ball, distance=near, go_around=True)
    if r.get("code"):
        return r.get("message") or r["code"]
    time.sleep(1)
    while not job["stop"]:
        d = gp.call("get_direction", ball_id=ball)
        if "distance" not in d:
            return "it's gone"
        jlog(f"dock: {d['distance']/1000:,.2f} km to go", keep=False)
        fi = gp.call("get_flight_input")
        g = fi.get("guided") or {}
        if not fi.get("code") and not g.get("flight"):
            end = str(g.get("last_end") or "")
            if end.startswith("pilot took"):
                job["stop"] = True              # you grabbed the controls: hand the ship back
            return "" if end.startswith("arrived") else end or "the flight ended"
        time.sleep(2)
    return "stopped"


def dock_ask(ball, pair):
    """Commit a dock on this pair of ports. Returns "" once it's under way, or why not."""
    r = gp.call("dock", ball_id=ball, ship_port=pair[0], target_port=pair[1])
    if r.get("code"):
        return r.get("message") or r["code"]
    if [str(x) for x in r.get("ship_port") or []] != [str(x) for x in pair[0]]:
        gp.call("cancel_docking")               # never let it go in on a port we didn't name
        return "the game chose another port than your Docking Clamp"
    return ""


def dock_follow():
    """Watch the flight in. Returns "" once docked, or the state it ended in."""
    t_end, loose = time.time() + DOCK_S, None
    while time.time() < t_end and not job["stop"]:
        s = gp.call("get_dock_status")
        if s.get("docked"):
            return ""
        if s.get("code") in ("offline", "not_paired", "game_not_found", "scope_denied"):
            return s.get("message") or s["code"]
        st = (s.get("approach") or {}).get("state")
        if st in DOCK_ENDS:
            return st
        if st == "captured" and not s.get("magnet"):     # the flight is over, so nothing would bring it back
            loose = loose or time.time()
            if time.time() - loose > DOCK_SLIP_S:
                return "slipped"
        else:
            loose = None
        gap = s.get("gap")
        jlog("docking" + (": the magnet has it" if s.get("magnet") == "captured" else f": {gap:,.0f} m between the ports" if gap is not None else ""), keep=False)
        time.sleep(2)
    return "stopped" if job["stop"] else "timed_out"


def dock_pairs(ball):
    """Your Docking Clamps against the ports they fit on the target, the ready ones: (pairs, why there are none)."""
    for near in DOCK_NEAR_M + (None,):
        r = gp.call("list_dock_ports", ball_id=ball)
        if r.get("code") != "too_far" or near is None:
            break
        why = dock_fly(ball, near)
        if why or job["stop"]:
            return [], why or "stopped"
    if r.get("code"):
        return [], r.get("message") or r["code"]
    pairs, mine, theirs = [], [], []
    for lane in r.get("lanes") or []:
        if lane.get("kind") in CLAMP_LANES:
            a, b = lane.get("ship_ports") or [], lane.get("target_ports") or []
            mine += a; theirs += b
            pairs += [(x["port"], y["port"]) for x in a for y in b if x.get("mark") == y.get("mark") == "ready"]
    if pairs:
        return pairs, ""
    marks = {p.get("mark") for p in mine}
    return [], ("it has no free port for a Docking Clamp" if not theirs else
                "your ship has no free Docking Clamp" if not mine else
                "your Docking Clamp is offline" if marks == {"offline"} else
                "your Docking Clamp doesn't fit any free port on it from here")


def berth_at(ball):
    """A Refuge takes the ship in through its own Dock. Returns "" or why not."""
    b = gp.call("get_berth", ball_id=ball)
    if b.get("code"):
        return b.get("message") or b["code"]
    no = b.get("berth_unavailable")
    if no:
        return no.get("message") or no.get("reason") or "it doesn't offer Dock"
    rng = b.get("access_range") or 250.0
    if gp.call("get_direction", ball_id=ball).get("distance", 0) > rng * 0.9:
        why = dock_fly(ball, rng * 0.6)
        if why:
            return why
        if job["stop"]:
            return "stopped"
    r = gp.call("berth", ball_id=ball)
    return (r.get("message") or r["code"]) if r.get("code") else ""


def dock_at(ball, name, refuge):
    """Leap when it's far, fly close, dock with a Docking Clamp. Never by Section ports, which connect Assemblies."""
    job.update(running=True, stop=False)
    started = done = False
    try:
        if docked():
            return jlog("you're docked already: undock first")
        d = gp.call("get_direction", ball_id=ball)
        if "distance" not in d:
            return jlog("can't dock: " + (d.get("message") or "can't see it"))
        jlog(f"docking at {name}, {d['distance']/1000:,.1f} km away")
        if d["distance"] > LEAP_MIN_M:
            me = gp.call("get_ship_state").get("position")
            if me and d.get("direction"):
                short = d["distance"] - DOCK_LEAP_M         # brake short of the hull, not at its centre
                leap_point([me[i] + d["direction"][i] * short for i in range(3)])
            if job["stop"]:
                return
            d = gp.call("get_direction", ball_id=ball)
            if d.get("distance", 1e12) > LEAP_MIN_M * 1.5:
                gp.call("stop")
                return jlog(f"not docked, stopped far from {name}: {job['status']}")
        if refuge:
            why = berth_at(ball)
            done = not why
        else:
            if d["distance"] > DOCK_CLOSE_M * 1.3:
                why = dock_fly(ball, DOCK_CLOSE_M)
                if job["stop"]:
                    return
                if why and not why.startswith("blocked"):       # held up on the way: dock may still reach from here
                    return jlog("not docked: " + why)
            pairs, why = dock_pairs(ball)
            flown = 0
            for pair in pairs:
                if job["stop"] or flown >= DOCK_PAIRS:
                    break
                started = job["docking"] = True
                why = dock_ask(ball, pair)
                if why:                         # this pair is refused: the next one may do
                    continue
                flown += 1
                why = dock_follow()
                done = not why
                if why != "blocked":            # only a pair that can't close is worth another pair
                    break
                gp.call("cancel_docking")
                job["docking"] = False; nap(job, 1.6)      # flying it in yourself? Then there is no next try
        if done:
            jlog(f"docked at {name}")
        elif not job["stop"]:
            jlog("not docked: " + DOCK_ENDS.get(why, why))
    except Exception as e:
        jlog(f"stopped on error: {e}")
    finally:
        job["docking"] = False
        if started and not done:
            gp.call("cancel_docking")
        if job["stop"] and not done:
            jlog("stopped")
        job["running"] = False


halt = {"n": 0}           # counts Stop presses and new orders


def stop_travel():
    """Stop everything at once: guns first, then the ship, over the urgent connection."""
    tells = job["tells"]                  # Scoop says itself why it stopped: don't write over that
    job["why"] = "you pressed Stop"
    job["stop"] = True                    # from here the running flight gives no more orders (Router)
    gtfo["stop"] = True
    halt["n"] += 1
    if fire["on"] or cut["on"] or mining["on"]:
        guns_off()
    r = urgent.call("stop")               # also lets go of a Leap
    if job["docking"]:
        urgent.call("cancel_docking")
    if not tells:
        jlog("stopped")

    def again():                          # an order may have been on its way when Stop came in
        fi = urgent.call("get_flight_input")
        if not fi.get("code") and not (fi.get("guided") or {}).get("flight") and keys_held(fi) > KEY_MIN:
            return                        # you're flying already: no second brake
        leap = leap_module()
        if leap and not later():
            urgent.call("deactivate_module", module_id=leap)
        if not later():
            urgent.call("stop")
    n = halt["n"]

    def later():                          # you've started something new since
        return halt["n"] != n or (job["running"] and not job["stop"])
    threading.Timer(0.3, again).start()
    return r


def from_here(headers):
    """Only the app's own windows (and programs on this PC, which send no Origin) may talk to it: any web page open in a
    browser can post to 127.0.0.1 too. Host is checked as well: a page can point its own name at 127.0.0.1."""
    host = headers.get("Host", "")
    return host.rpartition(":")[0] in ("127.0.0.1", "localhost") and headers.get("Origin") in (None, "http://" + host)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def parse_request(self):
        """Runs before every do_GET / do_POST, also those of the Suite's own pages on top of this one."""
        if not super().parse_request():
            return False
        if from_here(self.headers):
            return True
        self.close_connection = True
        self._send(403, json.dumps({"code": "not_allowed", "message": "only from this window"}))
        return False

    def _send(self, code, body, ctype="application/json"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "frame-ancestors http://127.0.0.1:* http://localhost:*")     # no other web page may show this one in a frame
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/state"):
            load_hostiles()
            return self._send(200, json.dumps(dict(state, route=route_view(), job={"running": job["running"], "status": job["status"], "end": job["end"]},
                                                   fire={"on": fire["on"], "status": fire["status"], "ball": fire["ball"]},
                                                   cut={"on": cut["on"], "status": cut["status"]}, mining=mining["on"], minelog={"rows": mine_log.summary(), "error": mine_log.error},
                                                   sentries=sentry_rows(), assemblies=asm_view("structs=1" in self.path), sites=sites_view("sites=1" in self.path),
                                                   rockmem=rock_memory.info((state.get("ship") or {}).get("solar_system_id")),
                                                   reload={"on": reload_job["on"], "status": reload_job["status"]},
                                                   repair={"n": repair["n"], "on": repair["want"] if repair["busy"] else repair["on"] > 0, "running": repair["on"], "busy": repair["busy"], "status": repair["status"]},
                                                   pairing=pairing, program=PROGRAM, hostiles=hostiles["names"], shared=shared_info(), version=VERSION,
                                                   follow=follow["on"], clients=clients(), client=client["pid"], others=others_busy(),
                                                   places=places_info(), sigmem=sig_memory.info((state.get("ship") or {}).get("solar_system_id")), gtfo={"running": gtfo["running"], "status": gtfo["status"], "why": gtfo["why"], "auto": gtfo_auto["on"]}, rocks={"why_not": rock_site["why_not"]()}, sounds=sounds(), damage=damage.view(client["name"]), mined=mined_view(), loadout=loadouts_view())))
        if self.path.split("?")[0] == "/page.js":
            return self._send(200, page_js(), "text/javascript; charset=utf-8")
        if self.path.startswith("/sound/"):
            f = sound_file(self.path.split("/")[2].split("?")[0])
            if not f:
                return self._send(404, "{}")
            with open(f, "rb") as fh:
                return self._send(200, fh.read(), SOUND_TYPES[os.path.splitext(f)[1]])
        if self.path.split("?")[0] in ("/", "/index.html"):
            with open(os.path.join(RES, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        self._send(404, "{}")

    def do_POST(self):
        if self.path != "/act":
            return self._send(404, "{}")
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception:
            return self._send(400, json.dumps({"code": "bad_json"}))
        cmd = req.get("cmd")
        if cmd == "page_save":
            try:
                return self._send(200, json.dumps(page_save(req.get("ui"))))
            except OSError as e:
                return self._send(200, json.dumps({"code": "failed", "message": f"not saved: {e}"}))
        if cmd in ("stop_travel", "cease") and req.get("for") and req["for"] != client["pid"]:
            pid = req["for"]                     # the view just moved on: stop the character the page still showed as well
            for slot in (fire, cut) + ((job, gtfo) if cmd == "stop_travel" else ()):
                if pid in slot.by:
                    slot.d(pid)["stop"] = bool(slot.d(pid).get("on") or slot.d(pid).get("running"))
        elif req.get("for") and client["pid"] and req["for"] != client["pid"]:
            # the page still showed the other character's grid when you clicked
            return self._send(200, json.dumps({"code": "switched", "message": f"just switched to {client['name']}: nothing done, press it again"}))
        if cmd == "follow":
            try:
                return self._send(200, json.dumps(set_follow(req.get("on") is True)))
            except OSError as e:
                return self._send(200, json.dumps({"code": "failed", "message": f"not saved: {e}"}))
        if cmd == "sound_set":
            return self._send(200, json.dumps(set_sound(req.get("kind"), req.get("name"), req.get("b64"))))
        if str(cmd).startswith("place_"):
            try:
                return self._send(200, json.dumps(place_cmd(cmd, req)))
            except (OSError, ValueError) as e:
                return self._send(200, json.dumps({"code": "failed", "message": f"didn't work: {e}"}))
        if str(cmd).startswith("sig_"):
            try:
                return self._send(200, json.dumps(sig_cmd(cmd, req)))
            except (TypeError, ValueError):
                return self._send(400, json.dumps({"code": "bad_request"}))
        if str(cmd).startswith("rmem_"):
            try:
                return self._send(200, json.dumps(rmem_cmd(cmd, req)))
            except (TypeError, ValueError):
                return self._send(400, json.dumps({"code": "bad_request"}))
        if cmd == "autopilot":
            try:
                return self._send(200, json.dumps(autopilot_start(max(0, int(req.get("casts") or 0)))))
            except (TypeError, ValueError):
                return self._send(400, json.dumps({"code": "bad_request"}))
        if cmd == "autopilot_plan":
            return self._send(200, json.dumps(autopilot_plan()))
        if cmd == "mine":
            return self._send(200, json.dumps(mine_start(req)))
        if str(cmd).startswith("rock_"):
            try:
                return self._send(200, json.dumps(rock_cmd(cmd, req)))
            except (OSError, ValueError) as e:
                return self._send(200, json.dumps({"code": "failed", "message": str(e)}))
        if cmd == "client":
            try:
                r = switch_client(int(req.get("pid")))
                follow.update(hold=True, want=None)   # yours until another window comes to the front
                wake_poll.set()
                return self._send(200, json.dumps(r))
            except (TypeError, ValueError):
                return self._send(400, json.dumps({"code": "bad_pid"}))
        if cmd == "hostile_url":
            return self._send(200, json.dumps(set_shared_url(req.get("url"))))
        if cmd in ("hostile_add", "hostile_remove", "hostile_set"):
            load_hostiles(); cur = list(hostiles["names"])
            if cmd == "hostile_set":
                cur = [n for n in (req.get("names") or [])][:2000]
            elif cmd == "hostile_add":
                cur.append(req.get("name") or "")
            else:
                cur = [n for n in cur if n.lower() != norm_hostile(req.get("name") or "").lower()]
            saved = save_hostiles(cur)
            return self._send(200, json.dumps({"hostiles": saved, "tribe_check": check_tribe_entries(saved)}))
        if cmd == "pair":
            if not pairing["running"]:
                threading.Thread(target=pair, daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "dscan":
            mods = gp.call("list_modules").get("modules", [])
            sc = next((m["module_id"] for m in mods if m.get("type_name") == "Directional Scanner" and m.get("online")), None)
            if not sc:
                return self._send(200, json.dumps({"code": "no_scanner", "message": "no online Directional Scanner fitted"}))
            args = {"module_id": sc, "angle": float(req.get("angle") or 5.0)}
            if req.get("scan_id") is not None:
                args["scan_id"] = req["scan_id"]
            return self._send(200, json.dumps(gp.call("directional_scan", **args)))
        if cmd == "gtfo":
            if gtfo["running"] and req.get("cancel") is False:
                return self._send(200, json.dumps({"ok": True}))      # pressed to get out, and it already is getting out
            if gtfo["running"]:
                gtfo["stop"] = job["stop"] = True          # job too: it may be turning to a cold spot
                return self._send(200, json.dumps({"note": "cancelling GTFO"}))
            gtfo_start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "gtfo_auto":
            try:
                return self._send(200, json.dumps(gtfo_set_auto(req.get("on") is True)))
            except OSError as e:
                return self._send(200, json.dumps({"code": "failed", "message": f"not saved: {e}"}))
        if cmd == "cease":                       # only ever stops: the Fire button is a toggle, and clicking that twice would fire again
            guns_off()
            return self._send(200, json.dumps({"note": "ceasing fire"}))
        if cmd == "fire":
            if fire["on"]:
                guns_off()
                return self._send(200, json.dumps({"note": "ceasing fire"}))
            if mining["on"]:
                return self._send(200, json.dumps({"code": "busy", "message": "Mine is using your lasers: press Stop first"}))
            ball = None
            fire_sure((state.get("targets") or {}).get("active") or req.get("ball_id"))
            if not (state.get("targets") or {}).get("active"):
                ball, why = fire_ball(req.get("ball_id"))
                if why:
                    return self._send(200, json.dumps({"code": "no_target", "message": why}))
            fire.update(on=True, stop=False, ball=ball, status="opening fire")
            threading.Thread(target=on_own_client(fire_loop), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd in ("fire_at", "salvage") and mining["on"]:
            return self._send(200, json.dumps({"code": "busy", "message": "Mine is using your lasers: press Stop first"}))
        if cmd == "fire_at":
            ball, why = fire_ball(req.get("ball_id"))
            if why:
                return self._send(200, json.dumps({"code": "no_target", "message": why}))
            fire_sure(ball)
            fire["ball"] = ball                              # already firing: just swing over to this one
            if not fire["on"]:
                fire.update(on=True, stop=False, status="opening fire")
                threading.Thread(target=on_own_client(fire_loop), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "salvage":
            if cut["on"]:
                guns_off()
                return self._send(200, json.dumps({"note": "salvage lasers off"}))
            if fire["on"]:
                return self._send(200, json.dumps({"code": "busy", "message": "Fire is using your guns: cease fire first"}))
            try:
                ball = cut_target(req.get("ball_id"))
            except ValueError as e:
                return self._send(200, json.dumps({"code": "no_target", "message": str(e)}))
            cut.update(on=True, stop=False, status="salvage lasers on")
            threading.Thread(target=on_own_client(cut_loop), args=(ball,), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "ammo_list":
            try:
                return self._send(200, json.dumps(ammo_list()))
            except ValueError as e:
                return self._send(200, json.dumps({"code": "no_ammo_list", "message": str(e)}))
        if cmd == "reload":
            if reload_job["on"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already reloading"}))
            reload_job.update(on=True, status="reloading guns")
            t = req.get("type_id")
            threading.Thread(target=on_own_client(reload_with if t else reload_guns), args=(int(t),) if t else (), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "repair":
            d = repair.d()
            with repair_lock:
                d.update(want=req.get("on") is True, until=time.time() + REPAIR_FOR_S)      # said outright, so a second click can't turn it round
                fresh = not d["busy"]
                if fresh:
                    d.update(busy=True, status="")
            if fresh:
                threading.Thread(target=on_own_client(repair_set), args=(d,), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "point_at":
            return self._send(200, json.dumps(point_at(req.get("ball_id"))))
        if cmd == "stop_travel":
            return self._send(200, json.dumps(stop_travel()))
        if cmd == "orbit":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            gap = float(req.get("distance") or 0) or 5000.0
            threading.Thread(target=on_own_client(orbit), args=(str(req.get("ball_id")), gap), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "shade":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            threading.Thread(target=on_own_client(find_shade), args=(req.get("ball_id"),), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "dock":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            ball = str(req.get("ball_id"))
            o = next((x for x in state.get("objects") or [] if str(x["ball_id"]) == ball and not x.get("ghost")), None)
            if not o:
                return self._send(200, json.dumps({"code": "gone", "message": "it isn't on the overview any more"}))
            refuge = "refuge" in f"{o.get('group_name')} {o.get('type_name')}".lower()
            threading.Thread(target=on_own_client(dock_at), args=(ball, o.get("name") or o.get("type_name") or "it", refuge), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "torch_plan":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "busy: Stop first"}))
            try:
                p = torch_plan(req.get("full") is True)
                jlog("torches: " + ("can't: " + str(p.get("why")) if not p["ok"] else "fine where they are" if p.get("best") else f"plan ready, {p['where']}, waiting for the second press"), show=False)
                return self._send(200, json.dumps({"plan": p}))
            except Exception as e:
                return self._send(200, json.dumps({"code": "no_plan", "message": f"can't work out the torches: {e}"}))
        if cmd == "torch_set":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "busy: Stop first"}))
            job.update(running=True, stop=False, status="torches: checking")
            threading.Thread(target=on_own_client(set_torches), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd in ("loadout_list", "loadout_save", "loadout_pick", "loadout_del"):
            if job["running"] and cmd != "loadout_pick":
                return self._send(200, json.dumps({"code": "busy", "message": "busy: Stop first"}))
            return self._send(200, json.dumps(loadout_cmd(cmd, req)))
        if cmd == "loadout_go":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "busy: Stop first"}))
            job.update(running=True, stop=False, status="loadout: checking")
            threading.Thread(target=on_own_client(switch_loadout), args=(str(req.get("name")),), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "rearm_look":
            try:
                return self._send(200, json.dumps({"guns": rearmer().choices()}))
            except Exception as e:
                return self._send(200, json.dumps({"code": "no_guns", "message": str(e)}))
        if cmd in ("rearm_plan", "rearm_go"):
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "busy: Stop first"}))
            if cmd == "rearm_plan":
                try:
                    return self._send(200, json.dumps({"plan": rearm_plan(str(req.get("to")), str(req.get("layout")), req.get("side"), req.get("only") if isinstance(req.get("only"), list) else None)}))
                except Exception as e:
                    return self._send(200, json.dumps({"code": "no_plan", "message": f"can't work it out: {e}"}))
            job.update(running=True, stop=False, status="guns: checking")
            threading.Thread(target=on_own_client(switch_guns), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd in ("warp_check", "warp_go"):
            return self._send(200, json.dumps(warp_cmd(cmd, req)))
        if cmd == "gate_quote":
            try:
                return self._send(200, json.dumps({"quote": gate_check(*gate_place(req.get("ball_id")))}))
            except ValueError as e:
                return self._send(200, json.dumps({"code": "no_cast", "message": str(e)}))
        if cmd == "gate_cast":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            job.update(running=True, stop=False, status="cast: checking")
            threading.Thread(target=on_own_client(cast_gate), args=(str(req.get("ball_id")), int(req.get("risks") or 0)), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "damage_clear":
            mine_ticks.clear(client["pid"])
            return self._send(200, json.dumps(damage.clear(client["name"])))
        if cmd == "scoop":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            try:
                rng = float(req.get("distance"))
            except (TypeError, ValueError):
                rng = 0
            if not SCOOP_MIN_M <= rng <= SCOOP_MAX_M:     # also refuses NaN
                return self._send(200, json.dumps({"code": "bad_range", "message": "type a range from 0.1 to 100 km"}))
            threading.Thread(target=on_own_client(scoop), args=(rng,), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "scoop_one":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            ball = str(req.get("ball_id") or "")
            if not ball.isdigit():
                return self._send(200, json.dumps({"code": "no_target", "message": "pick something in the list first"}))
            job.update(running=True, stop=False, status="scoop: on it")
            threading.Thread(target=on_own_client(scoop_one), args=(ball,), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd == "leap_to":
            if job["running"]:
                return self._send(200, json.dumps({"code": "busy", "message": "already travelling: Stop first"}))
            gap = float(req.get("distance") or 0) or 2000.0
            threading.Thread(target=on_own_client(leap_to), args=(str(req.get("ball_id")), gap), daemon=True).start()
            return self._send(200, json.dumps({"started": True}))
        if cmd not in ACTIONS:
            return self._send(400, json.dumps({"code": "not_allowed"}))
        args = {"ball_id": str(req.get("ball_id"))}
        if cmd == "approach":
            args["distance"] = float(req.get("distance") or 0) or APPROACH_M
            halt["n"] += 1
        n = halt["n"]
        r = gp.call(cmd, **args)
        if cmd == "approach" and halt["n"] == n and r.get("code") in ("not_approachable", "no_autohelm", "refused"):
            # NPCs and pilots fly themselves, so the game's Approach refuses them: steer there by hand instead
            f = gp.call("fly_to", ball_id=args["ball_id"], distance=args["distance"], go_around=True)
            if not f.get("code"):
                f["note"] = "steering by hand (the game won't Approach this)"
            r = f
        if cmd == "approach" and halt["n"] != n and job["stop"]:
            urgent.call("stop")                  # Stop was pressed while this was on its way
        self._send(200, json.dumps(r))


if __name__ == "__main__":
    threading.Thread(target=poll, daemon=True).start()
    print(f"Overview on http://127.0.0.1:{PORT}  (poll {POLL_S}s, Ctrl+C to stop)", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
