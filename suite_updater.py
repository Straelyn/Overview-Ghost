"""Self-update from the newest GitHub release (exe builds only).

At launch: if GitHub has a newer release, its GhostSuite.exe is downloaded next to this one, checked against the
SHA-256 GitHub publishes for it, swapped in (a running exe can be renamed on Windows, not overwritten) and started;
this one exits. Any failure just keeps the current version. While running, a check every 3 hours offers the
update as a button instead of restarting under the player.
The folder (zip) version updates from GhostSuite.zip instead: it is unpacked into .update next to the exe, and the
unpacked copy starts, waits for this one to exit, puts its files in place (--install) and starts the updated app.
Start with --no-update (or create no-auto-update.txt in the app data folder) to turn it off.
"""
import hashlib, json, os, shutil, subprocess, sys, time, urllib.request, zipfile

from version import VERSION

REPO = "Straelyn/Overview-Ghost"
API = os.environ.get("GHOST_UPDATE_API") or f"https://api.github.com/repos/{REPO}/releases/latest"
ALLOWED = ("https://github.com/", "https://objects.githubusercontent.com/", "https://release-assets.githubusercontent.com/")
UA = {"User-Agent": "GhostSuite-updater", "Accept": "application/vnd.github+json"}
CHECK_EVERY_S = 3 * 3600

FROZEN = getattr(sys, "frozen", False)
HERE = os.path.dirname(os.path.abspath(sys.executable))
LIB = "_internal"             # PyInstaller's folder beside the exe in the zip version
FOLDER = FROZEN and os.path.normcase(os.path.abspath(getattr(sys, "_MEIPASS", ""))) == os.path.normcase(os.path.join(HERE, LIB))
ASSET = "GhostSuite.zip" if FOLDER else "GhostSuite.exe"
STAGE = os.path.join(HERE, ".update")
state = {"available": None, "status": "", "busy": False}


def vtuple(s):
    out = []
    for part in str(s).lstrip("vV").split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def latest(timeout=8):
    """The newest release's tag, download address, digest and size, or None."""
    req = urllib.request.Request(API, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    a = next((x for x in d.get("assets") or [] if x.get("name") == ASSET), None)
    if not a or d.get("draft") or d.get("prerelease"):
        return None
    return {"tag": d.get("tag_name") or "", "url": a.get("browser_download_url") or "",
            "digest": a.get("digest") or "", "size": a.get("size") or 0}


def newer(info):
    return bool(info) and vtuple(info["tag"]) > vtuple(VERSION)


def allowed_url(u):
    return u.startswith(ALLOWED) or (os.environ.get("GHOST_UPDATE_API") and u.startswith("http://127.0.0.1:"))


def download(info, timeout=90):
    """Download next to the running exe and verify it; returns the new file's path."""
    if not allowed_url(info["url"]):
        raise ValueError("download address is not GitHub")
    if not info["digest"].startswith("sha256:"):
        raise ValueError("GitHub gave no checksum for the file")
    exe = sys.executable
    tmp = exe + ".new"
    h = hashlib.sha256()
    req = urllib.request.Request(info["url"], headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            h.update(b)
            f.write(b)
    ok = h.hexdigest() == info["digest"].split(":", 1)[1].lower()
    if not ok or (info["size"] and os.path.getsize(tmp) != info["size"]):
        os.remove(tmp)
        raise ValueError("download didn't match GitHub's checksum")
    return tmp


def _launch(exe, *args):
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")   # the child unpacks its own files
    env.pop("_MEIPASS2", None)
    subprocess.Popen([exe, *args], env=env, close_fds=True, cwd=os.path.dirname(exe),
                     creationflags=0x00000008 | 0x00000200)     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _unpack_and_start(zip_path):
    """Folder version: unpack the new one beside this one and let it take over once this process has ended."""
    shutil.rmtree(STAGE, ignore_errors=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(STAGE)
        new = os.path.join(STAGE, "GhostSuite", "GhostSuite.exe")
        if not (os.path.isfile(new) and os.path.isdir(os.path.join(os.path.dirname(new), LIB))):
            raise ValueError("the update zip is incomplete")
        _launch(new, "--install", str(os.getpid()), sys.executable)
    except Exception:
        shutil.rmtree(STAGE, ignore_errors=True)
        raise
    finally:
        os.remove(zip_path)


def _wait_exit(pid, seconds):
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x100000, False, int(pid))                # SYNCHRONIZE
    if h:
        k.WaitForSingleObject(ctypes.c_void_p(h), int(seconds * 1000))
        k.CloseHandle(ctypes.c_void_p(h))


def _rename(a, b, tries=60):
    for n in range(tries):                                      # an antivirus scan can hold a file for a moment
        try:
            return os.replace(a, b)
        except OSError:
            if n == tries - 1:
                raise
            time.sleep(0.5)


def finish_install():
    """Runs in the freshly unpacked copy: swap its files in for the old version's, start that, exit.
    If anything fails, the old version is put back and started."""
    if not (FOLDER and "--install" in sys.argv):
        return
    pid, exe = sys.argv[sys.argv.index("--install") + 1:][:2]
    home = os.path.dirname(exe)
    pairs = [(os.path.join(home, LIB), os.path.join(HERE, LIB)), (exe, sys.executable)]
    moved, args = [], ["--updated"]
    try:
        _wait_exit(pid, 30)
        for old, _ in pairs:
            if os.path.isdir(old + ".old"):
                shutil.rmtree(old + ".old")
            _rename(old, old + ".old")
            moved.append(old)
        for old, new in pairs:
            (shutil.copytree if os.path.isdir(new) else shutil.copy2)(new, old)
    except Exception:
        for old in moved:
            if os.path.isdir(old):
                shutil.rmtree(old, ignore_errors=True)
            elif os.path.exists(old):
                os.remove(old)
            _rename(old + ".old", old)
        args.append("--no-update")                              # don't try again straight away
    _launch(exe, *args)
    os._exit(0)


def swap_and_start(new_path):
    """Put the new version where this one is and start it. The caller then exits."""
    if FOLDER:
        return _unpack_and_start(new_path)
    exe = sys.executable
    old = exe + ".old"
    try:
        os.remove(old)
    except OSError:
        pass
    os.replace(exe, old)          # the running exe can be renamed...
    try:
        os.replace(new_path, exe) # ...so the new one can take its name (shortcuts keep working)
    except OSError:
        os.replace(old, exe)
        raise
    _launch(exe, "--updated")


def cleanup():
    """Remove the previous version left behind by an update (it was still running then)."""
    if not FROZEN:
        return
    for p in (sys.executable + ".old", sys.executable + ".new"):
        for _ in range(10):
            try:
                os.remove(p)
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.5)
    if FOLDER:
        for p in (STAGE, os.path.join(HERE, LIB + ".old")):
            for _ in range(10):
                shutil.rmtree(p, ignore_errors=True)
                if not os.path.exists(p):
                    break
                time.sleep(0.5)


def disabled(data_dir):
    return (not FROZEN) or "--no-update" in sys.argv or os.path.exists(os.path.join(data_dir, "no-auto-update.txt"))


def at_launch(data_dir):
    """Returns True when an update was started and this process should exit now."""
    if disabled(data_dir):
        return False
    try:
        info = latest()
        if not newer(info):
            return False
        swap_and_start(download(info))
        return True
    except Exception as e:
        state["status"] = f"update check failed: {e}"
        return False


def watch(data_dir, on_found):
    """Every few hours: if a newer release appears, tell the page (on_found) instead of restarting mid-flight."""
    if disabled(data_dir):
        return
    while True:
        time.sleep(CHECK_EVERY_S)
        try:
            info = latest()
            if newer(info) and (not state["available"] or state["available"]["tag"] != info["tag"]):
                state["available"] = info
                on_found(info)
        except Exception:
            pass


def apply_now():
    """The Update button: download, swap and start the new version. Returns an error text, or None (then exit)."""
    info = state["available"]
    if not info or state["busy"]:
        return "no update waiting"
    state["busy"] = True
    try:
        swap_and_start(download(info))
        return None
    except Exception as e:
        state["status"] = f"update failed: {e}"
        return state["status"]
    finally:
        state["busy"] = False
