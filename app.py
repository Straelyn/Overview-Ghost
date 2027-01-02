"""GHOST SUITE: OVERVIEW//GHOST + CRAFT//GHOST in one app. Run: py app.py, or GhostSuite.exe

The overview is the main window; its Craft button opens Craft in a window of its own. Closing Craft only hides it,
so a build goes on. Closing the overview closes everything.
"""
import ctypes, json, os, subprocess, sys, threading, time, urllib.request
import suite_updater
suite_updater.finish_install()    # zip version only: started by an update to put the new files in place
import loader

TITLE = "GHOST SUITE"


def tell(text):
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40 | 0x40000)     # information, on top


suite_updater.cleanup()
if "--updated" in sys.argv:
    for _ in range(60):           # the old version is closing: wait for it to let go of the ports
        # 8765: the separate overview (up to 1.6.20) updates itself into this app
        if not any(map(loader.listening, (loader.OV_PORT, loader.CR_PORT, 8765))):
            break
        time.sleep(0.25)
if loader.listening(loader.OV_PORT):              # already running: bring that one up instead
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{loader.OV_PORT}/act", data=b'{"cmd":"suite_raise"}', timeout=5).read()
    except Exception:
        pass
    os._exit(0)
if "--updated" not in sys.argv and suite_updater.at_launch(loader.BASE):
    os._exit(0)                   # the new version is starting in our place

import webview
import suite

CRAFT_GEOM = os.path.join(suite.cr.DATA, "window.json")
old = suite.old_apps()
if old and "--beside-old" not in sys.argv:
    tell(f"{' and '.join(old)} {'is' if len(old) == 1 else 'are'} still open.\n\n"
         "Close the separate apps first, so two copies never control the same ship, then start this one again.")
    os._exit(0)


def desktop_shortcut():
    """First run of the exe: put GHOST SUITE on the desktop. Once per exe location: if the player deletes it, it stays
    gone, but an exe in a new place (a fresh download) makes or re-points it."""
    if not loader.FROZEN or os.environ.get("GHOST_SUITE_DATA"):      # not for test runs
        return
    exe, path = sys.executable, os.path.join(loader.BASE, "desktop-shortcut.json")
    try:
        note = json.load(open(path))
    except Exception:
        note = {}
    if note.get("done") and note.get("target") == exe:
        return
    ps = ("$d=[Environment]::GetFolderPath('Desktop');$p=Join-Path $d 'GHOST SUITE.lnk';"
          "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p);"
          "$s.TargetPath=$env:GS_EXE;$s.WorkingDirectory=(Split-Path $env:GS_EXE);$s.IconLocation=$env:GS_EXE+',0';"
          "$s.Description='OVERVIEW//GHOST and CRAFT//GHOST in one';$s.Save();Write-Output $p")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             env=dict(os.environ, GS_EXE=exe), capture_output=True, text=True, timeout=30,
                             creationflags=0x08000000).stdout.strip()
        if out:
            json.dump({"done": True, "target": exe, "lnk": out}, open(path, "w"))
    except Exception:
        pass


threading.Thread(target=desktop_shortcut, daemon=True).start()
suite.start_craft()

# The overlay script builds its window and ends in webview.start(): hold that back until both windows are set up
loader.no_shortcut(suite.ov.DATA)
real_start, webview.start = webview.start, lambda *a, **k: None
try:
    overlay = suite.overview.load("overlay")
finally:
    webview.start = real_start
main = overlay.win

craft = {"win": None, "quit": False}
lock = threading.Lock()


def craft_save():
    w = craft["win"]
    try:
        if w and w.x > -5000 and w.y > -5000:
            json.dump({"x": w.x, "y": w.y, "w": w.width, "h": w.height}, open(CRAFT_GEOM, "w"))
    except Exception:
        pass


def craft_closing():
    craft_save()
    if craft["quit"]:
        return None
    threading.Thread(target=craft["win"].hide, daemon=True).start()
    return False                                  # keep the window (and a running build), just out of sight


def open_craft():
    with lock:
        w = craft["win"]
        if w:
            w.show(); w.restore()
            return
        g = {"x": 80, "y": 80, "w": 1120, "h": 720}
        try:
            g.update(json.load(open(CRAFT_GEOM)))
        except Exception:
            pass
        if g["x"] < -5000 or g["y"] < -5000:
            g.update(x=80, y=80)
        w = craft["win"] = webview.create_window("GHOST//HUB", f"http://127.0.0.1:{suite.CR_PORT}/", x=g["x"], y=g["y"],
                                                 width=g["w"], height=g["h"], min_size=(560, 380), background_color="#030506")
        w.events.closing += craft_closing


def closing():
    craft["quit"] = True
    craft_save()
    for w in (craft["win"], main):                # out of sight at once: letting go of a slow game can take seconds
        try:
            w and w.hide()
        except Exception:
            pass
    suite.shut_down()


suite.windows.update({"open_craft": open_craft, "raise": lambda: (main.show(), main.restore()),
                      "opacity": lambda a: overlay.Api().opacity(a) if a else overlay.geom["alpha"]})
main.events.closing += closing
main.events.closed += lambda: os._exit(0)         # takes the Craft window with it
webview.start()
os._exit(0)
