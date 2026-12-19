"""OVERVIEW//GHOST: the overview as an always-on-top overlay window over the game.

Run: py overlay.py, or GhostOverview.exe (starts the overview server too, unless one already runs on port 8765)
The game must run Windowed or Borderless (Fixed Window); exclusive Fullscreen draws over every other window.
Drag the title bar to move, the bottom-right grip to resize; the window remembers where it was.
Mouse pass-through: a drag that starts outside the window (looking around in the game) passes through it until
the button is let go; Ctrl+Alt+O makes the whole window click-through until pressed again.
"""
import json, os, socket, threading, ctypes, time
import ctypes.wintypes as wt
import webview
import server

GEOM = os.path.join(server.DATA, "overlay-window.json")
geom = {"x": 40, "y": 120, "w": 760, "h": 460, "alpha": 0.9}
try:
    geom.update(json.load(open(GEOM)))
except Exception:
    pass

user32 = ctypes.windll.user32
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
through = {"manual": False, "applied": False}


def set_through(on):
    """Let the mouse fall through the window to whatever is under it (the game)."""
    h = hwnd()
    if not h or through["applied"] == on:
        return
    ex = user32.GetWindowLongW(h, GWL_EXSTYLE) | WS_EX_LAYERED
    user32.SetWindowLongW(h, GWL_EXSTYLE, (ex | WS_EX_TRANSPARENT) if on else (ex & ~WS_EX_TRANSPARENT))
    through["applied"] = on


def mouse_watch():
    """A press that starts outside the window is the game's (camera drag): pass it through until let go."""
    was_down, from_game = False, False
    pt, r = wt.POINT(), wt.RECT()
    while True:
        try:
            down = any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))  # left, right, middle
            if down and not was_down:
                h = hwnd()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.GetWindowRect(h, ctypes.byref(r))
                inside = r.left <= pt.x < r.right and r.top <= pt.y < r.bottom
                from_game = not inside
            if not down:
                from_game = False
            was_down = down
            set_through(through["manual"] or from_game)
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
            through["manual"] = not through["manual"]
            set_through(through["manual"])
            try:
                win.evaluate_js(f"window.setThrough && window.setThrough({str(through['manual']).lower()})")
            except Exception:
                pass


def save():
    try:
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

    def size(self):
        return [win.width, win.height]

    def resize(self, w, h):
        win.resize(max(360, int(w)), max(200, int(h)))

    def moved(self):
        save()


def port_busy():
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", server.PORT)) == 0


if not port_busy():
    threading.Thread(target=server.poll, daemon=True).start()
    threading.Thread(target=lambda: server.ThreadingHTTPServer(("127.0.0.1", server.PORT), server.H).serve_forever(),
                     daemon=True).start()

win = webview.create_window("OVERVIEW//GHOST", f"http://127.0.0.1:{server.PORT}/?overlay=1",
                            js_api=Api(), x=geom["x"], y=geom["y"], width=geom["w"], height=geom["h"],
                            frameless=True, easy_drag=False, on_top=True, resizable=True,
                            background_color="#0e1215", min_size=(360, 200))
def on_shown():
    set_alpha(geom["alpha"])
    # the watchers touch the window, so they start once it exists (started earlier, the window could stay hidden)
    threading.Thread(target=mouse_watch, daemon=True).start()
    threading.Thread(target=hotkey_watch, daemon=True).start()


win.events.shown += on_shown
win.events.moved += lambda *a: save()
win.events.resized += lambda *a: save()
win.events.closing += lambda: save()
webview.start()
