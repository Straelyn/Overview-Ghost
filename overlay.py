"""OVERVIEW//GHOST: the overview as an always-on-top overlay window over the game.

Run: py overlay.py, or GhostOverview.exe (starts the overview server too, unless one already runs on port 8765)
The game must run Windowed or Borderless (Fixed Window); exclusive Fullscreen draws over every other window.
Drag the title bar to move, any edge or corner to resize; the window remembers where it was.
Mouse pass-through: the window only takes the mouse once the cursor has rested on it for a moment, so sweeping
across it while looking around in the game never gets caught; the Click-through button or Ctrl+Alt+O makes it
ignore the mouse entirely (rest on its badge to turn that off).
"""
import json, os, socket, threading, ctypes, time, sys, subprocess
import ctypes.wintypes as wt
import webview
import server
import updater

GEOM = os.path.join(server.DATA, "overlay-window.json")
geom = {"x": 40, "y": 120, "w": 760, "h": 460, "alpha": 0.9}
try:
    geom.update(json.load(open(GEOM)))
except Exception:
    pass

user32 = ctypes.windll.user32


def on_screen(g):
    """Pull a saved spot back onto the visible desktop (a minimized window sits at -32000 and used to get saved there,
    so the next launch opened off-screen: in the taskbar but never visible)."""
    SM_XV, SM_YV, SM_CXV, SM_CYV = 76, 77, 78, 79
    vx, vy = user32.GetSystemMetrics(SM_XV), user32.GetSystemMetrics(SM_YV)
    vw, vh = user32.GetSystemMetrics(SM_CXV) or 1920, user32.GetSystemMetrics(SM_CYV) or 1080
    g["w"] = int(min(max(360, g["w"]), vw)); g["h"] = int(min(max(200, g["h"]), vh))
    # the title bar must be reachable: at least 120 px of it inside the desktop
    if not (vx - g["w"] + 120 <= g["x"] <= vx + vw - 120 and vy <= g["y"] <= vy + vh - 40):
        g["x"], g["y"] = vx + 40, vy + 120
    return g


GWL_EXSTYLE, WS_EX_LAYERED, LWA_ALPHA = -20, 0x80000, 0x2


_hwnd = [0]


def hwnd():
    """The window's handle, looked up once (the mouse watcher asks 100 times a second)."""
    if _hwnd[0] and user32.IsWindow(_hwnd[0]):
        return _hwnd[0]
    try:
        h = int(str(win.native.Handle.ToInt64()))
    except Exception:
        h = user32.FindWindowW(None, "OVERVIEW//GHOST")
    _hwnd[0] = h
    return h


def set_alpha(a):
    h = hwnd()
    if not h:
        return
    user32.SetWindowLongW(h, GWL_EXSTYLE, user32.GetWindowLongW(h, GWL_EXSTYLE) | WS_EX_LAYERED)
    user32.SetLayeredWindowAttributes(h, 0, int(max(0.3, min(1.0, a)) * 255), LWA_ALPHA)


WS_EX_TRANSPARENT = 0x20
through = {"manual": False, "applied": False, "unlock": None}   # unlock = badge rect in window pixels
UNLOCK_DWELL_S = 0.7      # rest the cursor on the badge this long to turn click-through off


def set_manual(on):
    """Click-through on/off (button, badge hover or Ctrl+Alt+O); tells the page so the badge shows."""
    through["manual"] = on
    set_through(on)
    try:
        win.evaluate_js(f"window.setThrough && window.setThrough({str(on).lower()})")
    except Exception:
        pass


def set_through(on):
    """Let the mouse fall through the window to whatever is under it (the game)."""
    h = hwnd()
    if not h or through["applied"] == on:
        return
    ex = user32.GetWindowLongW(h, GWL_EXSTYLE) | WS_EX_LAYERED
    user32.SetWindowLongW(h, GWL_EXSTYLE, (ex | WS_EX_TRANSPARENT) if on else (ex & ~WS_EX_TRANSPARENT))
    through["applied"] = on


HOVER_S = 0.25            # the cursor must rest on the window this long before the window takes the mouse


def mouse_watch():
    """The window ignores the mouse (it goes to the game) unless the cursor has rested on it for HOVER_S.
    A fast sweep while looking around never gets caught; a press that starts in the game stays the game's
    until it is let go; a press on the window (buttons, moving, resizing) keeps the window until let go."""
    was_down, held_by_window, inside_t, dwell = False, False, 0.0, 0.0
    pt, r = wt.POINT(), wt.RECT()
    last = time.time()
    while True:
        try:
            now = time.time(); dt = now - last; last = now
            down = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))  # left, right, middle
            h = hwnd()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.GetWindowRect(h, ctypes.byref(r))
            inside = r.left <= pt.x < r.right and r.top <= pt.y < r.bottom
            if down and not was_down:
                held_by_window = inside and not through["applied"]
            if not down:
                held_by_window = False
            inside_t = inside_t + dt if (inside and (not down or held_by_window)) else 0.0
            was_down = down
            if through["manual"]:
                # click-through is on: the window can't be clicked, so resting on the badge turns it off
                u = through["unlock"]
                if u and not down and r.left + u[0] <= pt.x < r.left + u[0] + u[2] and r.top + u[1] <= pt.y < r.top + u[1] + u[3]:
                    dwell += dt
                    if dwell >= UNLOCK_DWELL_S:
                        dwell = 0.0
                        set_manual(False)
                else:
                    dwell = 0.0
                set_through(True)
            else:
                set_through(not (held_by_window or (inside and inside_t >= HOVER_S)))
        except Exception:
            pass
        time.sleep(0.01)


def hotkey_watch():
    """Ctrl+Alt+O toggles full click-through (the window can't be clicked then, so it needs a key)."""
    MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, WM_HOTKEY = 0x1, 0x2, 0x4000, 0x0312
    if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("O")):
        return
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY:
            set_manual(not through["manual"])


def save():
    try:
        h = hwnd()
        if h and (user32.IsIconic(h) or win.x <= -10000 or win.y <= -10000):
            return      # minimized: keep the last real spot
        geom.update(x=win.x, y=win.y, w=win.width, h=win.height)
        json.dump(geom, open(GEOM, "w"))
    except Exception:
        pass


class Api:
    def close(self):
        save()
        win.destroy()

    def minimize(self):
        win.minimize()

    def opacity(self, a):
        geom["alpha"] = float(a)
        set_alpha(geom["alpha"])
        save()
        return geom["alpha"]

    def get_opacity(self):
        return geom["alpha"]

    def resize_edge(self, edge):
        """Drag an edge or corner (edge = letters of n, s, e, w) until the mouse button is let go. Works in screen
        pixels straight on the window, so the opposite side stays put and display scaling doesn't matter."""
        h = hwnd()
        p0, p, r = wt.POINT(), wt.POINT(), wt.RECT()
        user32.GetCursorPos(ctypes.byref(p0))
        if not h or not user32.GetWindowRect(h, ctypes.byref(r)):
            return
        k = (user32.GetDpiForWindow(h) or 96) / 96
        min_w, min_h, last = int(360 * k), int(200 * k), None
        while any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02)):   # either one: buttons may be swapped
            user32.GetCursorPos(ctypes.byref(p))
            dx, dy = p.x - p0.x, p.y - p0.y
            x0, y0, x1, y1 = r.left, r.top, r.right, r.bottom
            if "w" in edge: x0 = min(x0 + dx, x1 - min_w)
            if "e" in edge: x1 = max(x1 + dx, x0 + min_w)
            if "n" in edge: y0 = min(y0 + dy, y1 - min_h)
            if "s" in edge: y1 = max(y1 + dy, y0 + min_h)
            if (x0, y0, x1, y1) != last:
                last = (x0, y0, x1, y1)
                user32.SetWindowPos(h, 0, x0, y0, x1 - x0, y1 - y0, 0x0004 | 0x0010)   # NOZORDER | NOACTIVATE
            time.sleep(0.012)
        save()

    def moved(self):
        save()

    def unlock_rect(self, rect):
        through["unlock"] = [int(v) for v in rect]

    def update(self):
        """The Update button: fetch the new version, start it, and close this one."""
        err = updater.apply_now()
        if err:
            return err
        save()
        server.gp.restart()
        threading.Timer(0.3, lambda: os._exit(0)).start()
        return None

    def click_through(self, on, rect=None):
        """The title bar button; rect = the badge's box (device pixels) where hovering turns it off again."""
        if rect:
            through["unlock"] = [int(v) for v in rect]
        set_manual(bool(on))
        return through["manual"]


SHORTCUT_NOTE = os.path.join(server.DATA, "desktop-shortcut.json")


def desktop_shortcut():
    """First run of the exe: put OVERVIEW GHOST on the desktop. Once per exe location: if the player deletes it, it stays gone,
    but an exe in a new place (a fresh download) makes or re-points it."""
    if not getattr(sys, "frozen", False):
        return
    exe = sys.executable
    try:
        note = json.load(open(SHORTCUT_NOTE))
    except Exception:
        note = {}
    if note.get("done") and note.get("target") == exe:
        return      # this exe already made one: if the player deleted it, it stays gone
    ps = ("$d=[Environment]::GetFolderPath('Desktop');$p=Join-Path $d 'OVERVIEW GHOST.lnk';"
          "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p);"
          "$s.TargetPath=$env:GO_EXE;$s.WorkingDirectory=(Split-Path $env:GO_EXE);$s.IconLocation=$env:GO_EXE+',0';"
          "$s.Description='OVERVIEW//GHOST overview overlay';$s.Save();Write-Output $p")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             env=dict(os.environ, GO_EXE=exe), capture_output=True, text=True, timeout=30,
                             creationflags=0x08000000).stdout.strip()
        if out:
            json.dump({"done": True, "target": exe, "lnk": out}, open(SHORTCUT_NOTE, "w"))
    except Exception:
        pass


def port_busy():
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", server.PORT)) == 0


updater.cleanup()
if "--updated" in sys.argv:
    for _ in range(60):           # the old version is closing: wait for it to let go of the port
        if not port_busy():
            break
        time.sleep(0.25)
elif not port_busy() and updater.at_launch(server.DATA):
    os._exit(0)                   # the new version is starting in our place

threading.Thread(target=desktop_shortcut, daemon=True).start()

if not port_busy():
    threading.Thread(target=server.poll, daemon=True).start()
    threading.Thread(target=lambda: server.ThreadingHTTPServer(("127.0.0.1", server.PORT), server.H).serve_forever(),
                     daemon=True).start()

on_screen(geom)
want = (geom["w"], geom["h"])      # the frameless window opens smaller than asked; on_shown puts this size back
win = webview.create_window("OVERVIEW//GHOST", f"http://127.0.0.1:{server.PORT}/?overlay=1",
                            js_api=Api(), x=geom["x"], y=geom["y"], width=geom["w"], height=geom["h"],
                            frameless=True, easy_drag=False, on_top=True, resizable=True,
                            background_color="#030506", min_size=(360, 200))
def game_watch():
    """Close with the game: once a game was seen, its exit (twice in a row, 2 s apart) closes the overview."""
    gone = 0
    while True:
        time.sleep(2)
        if server.game_running():
            gone = 0
        elif server.game["seen"]:
            gone += 1
            if gone >= 2:
                save()
                server.gp.restart()
                try:
                    win.destroy()
                finally:
                    os._exit(0)


def on_shown():
    set_alpha(geom["alpha"])
    h = hwnd()
    if h:   # make sure it comes up restored, on top and in front
        user32.ShowWindow(h, 9)     # SW_RESTORE
        user32.SetWindowPos(h, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)   # TOPMOST, NOSIZE|NOMOVE|SHOWWINDOW
        user32.SetForegroundWindow(h)
        r = wt.RECT()
        if user32.GetWindowRect(h, ctypes.byref(r)) and win.width:
            k = (r.right - r.left) / win.width      # saved sizes are in the window's own units, this call wants pixels
            user32.SetWindowPos(h, 0, 0, 0, round(want[0] * k), round(want[1] * k), 0x0002 | 0x0004 | 0x0010)   # NOMOVE | NOZORDER | NOACTIVATE
    # the watchers touch the window, so they start once it exists (started earlier, the window could stay hidden)
    threading.Thread(target=mouse_watch, daemon=True).start()
    threading.Thread(target=hotkey_watch, daemon=True).start()
    threading.Thread(target=game_watch, daemon=True).start()
    threading.Thread(target=updater.watch, daemon=True, args=(server.DATA, lambda info: win.evaluate_js(
        f"window.updateReady && window.updateReady({json.dumps(info['tag'])})"))).start()


win.events.shown += on_shown
win.events.moved += lambda *a: save()
win.events.resized += lambda *a: save()
win.events.closing += lambda: save()
win.events.closed += lambda: server.gp.restart()     # never leave ghostprotocol.exe running behind us
webview.start()
