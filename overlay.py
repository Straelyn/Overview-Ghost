"""OVERVIEW//GHOST: the overview as an always-on-top overlay window over the game.

Run: py overlay.py, or GhostOverview.exe (starts the overview server too, unless one already runs on port 8765)
The game must run Windowed or Borderless (Fixed Window); exclusive Fullscreen draws over every other window.
Drag the title bar to move, the bottom-right grip to resize; the window remembers where it was.
"""
import json, os, socket, threading, ctypes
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


def hwnd():
    try:
        return int(str(win.native.Handle.ToInt64()))
    except Exception:
        return user32.FindWindowW(None, "OVERVIEW//GHOST")


def set_alpha(a):
    h = hwnd()
    if not h:
        return
    user32.SetWindowLongW(h, GWL_EXSTYLE, user32.GetWindowLongW(h, GWL_EXSTYLE) | WS_EX_LAYERED)
    user32.SetLayeredWindowAttributes(h, 0, int(max(0.3, min(1.0, a)) * 255), LWA_ALPHA)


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
win.events.shown += lambda: set_alpha(geom["alpha"])
win.events.moved += lambda *a: save()
win.events.resized += lambda *a: save()
win.events.closing += lambda: save()
webview.start()
