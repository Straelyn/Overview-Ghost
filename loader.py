"""Loads OVERVIEW//GHOST and CRAFT//GHOST side by side in one process, straight from their own folders.

Both apps have files with the same names (server.py, updater.py, version.py), so each app is imported with only
its own folder in view and its modules are then put away under a prefix. Neither app's files are changed.
"""
import contextlib, glob, importlib, json, os, shutil, socket, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
FROZEN = getattr(sys, "frozen", False)
ROOT = sys._MEIPASS if FROZEN else HERE                           # holds overview/ and craft/
REAL_LOCAL = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
BASE = os.environ.get("GHOST_SUITE_DATA") or os.path.join(REAL_LOCAL, "GhostSuite")
OV_PORT, CR_PORT = 8767, 8777                                     # the separate apps use 8765 and 8775


def listening(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def let_go(restart, links, wait=1.0):
    """Closing: let go of the game properly, but don't wait for an answer it is slow to give (that froze both windows).
    restart waits its turn behind a call in progress; after `wait` seconds the links are just ended."""
    t = threading.Thread(target=restart, daemon=True)
    t.start(); t.join(wait)
    if t.is_alive():
        for g in links:
            try:
                g.p and g.p.kill()
            except Exception:
                pass                                              # gone already


def last_used(folder):
    """When anything in a settings folder last changed; 0 when there is none."""
    try:
        return max((e.stat().st_mtime for e in os.scandir(folder) if e.is_file() and not e.name.endswith(".log")), default=0)
    except OSError:
        return 0


def copy_settings():
    """First run: start from the settings of the separate apps (or the test version, whichever was used last).
    Copies only; the originals are never written."""
    if os.environ.get("GHOST_SUITE_DATA"):
        return                                                    # a test run starts clean
    for name in ("GhostOverview", "GhostCraft"):
        src = max((os.path.join(REAL_LOCAL, name), os.path.join(REAL_LOCAL, "GhostSuiteTest", name)), key=last_used)
        dst = os.path.join(BASE, name)
        if os.path.isdir(dst) or not os.path.isdir(src):
            continue
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.log", "desktop-shortcut.json", "no-auto-update.txt", "*.ico"))


@contextlib.contextmanager
def app_view(folder, env):
    """While an app is imported it sees itself as an installed exe: files in its folder, data under BASE."""
    old_env = {k: os.environ.get(k) for k in env}
    had_frozen, had_mei = getattr(sys, "frozen", None), getattr(sys, "_MEIPASS", None)
    bytecode = sys.dont_write_bytecode
    os.environ.update(env)
    sys.frozen, sys._MEIPASS, sys.dont_write_bytecode = True, folder, True
    sys.path.insert(0, folder)
    try:
        yield
    finally:
        sys.path.remove(folder)
        sys.dont_write_bytecode = bytecode
        for k, v in old_env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        for attr, v in (("frozen", had_frozen), ("_MEIPASS", had_mei)):
            delattr(sys, attr) if v is None else setattr(sys, attr, v)


class App:
    """One app's folder and its modules, kept apart from the other app's."""
    def __init__(self, folder, **env):
        self.folder = os.path.join(ROOT, folder)
        self.names = {os.path.splitext(os.path.basename(f))[0] for f in glob.glob(os.path.join(self.folder, "*.py"))}
        self.env = dict(env, LOCALAPPDATA=BASE)
        self.mods = {}

    def load(self, name):
        away = {n: sys.modules.pop(n) for n in list(self.names) if n in sys.modules}
        sys.modules.update(self.mods)
        try:
            with app_view(self.folder, self.env):
                m = importlib.import_module(name)
        finally:
            for n in self.names:
                if n in sys.modules:
                    self.mods[n] = sys.modules.pop(n)
            sys.modules.update(away)
        return m


def no_shortcut(data_dir):
    """The overlay puts OVERVIEW GHOST on the desktop on its first run: tell it that is done, or it would point
    the player's own shortcut at this app, which makes a GHOST SUITE one instead."""
    with open(os.path.join(data_dir, "desktop-shortcut.json"), "w") as f:
        json.dump({"done": True, "target": sys.executable}, f)
