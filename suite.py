"""Joins the two apps: one pairing, a shared connection for Craft's idle reads, the Craft button and window."""
import json, os, threading, time, types
import loader, suite_updater
from loader import CR_PORT, OV_PORT, listening
from highlight import Wants
from version import VERSION

PROGRAM = os.environ.get("GHOST_SUITE_PROGRAM") or "ghost-suite"     # the one name this app pairs under in the game
OLD_PORTS = {8765: "OVERVIEW//GHOST", 8775: "CRAFT//GHOST"}
# Craft reads that are quick and safe to send down the overview's connection while Craft is idle
LIGHT = {"get_ship_state", "list_industry", "list_cargo", "list_landmarks"}
OWN_IDLE_S = 60           # Craft's own connection is closed after this long without use

loader.copy_settings()
overview = loader.App("overview", GHOST_OVERVIEW_PROGRAM=PROGRAM, GHOST_OVERVIEW_PORT=str(OV_PORT))
craft = loader.App("craft", GHOST_CRAFT_PROGRAM=PROGRAM, GHOST_CRAFT_PORT=str(CR_PORT))


def apply_update():
    """Either window's Update button. The new version takes over, so never in the middle of a Craft task."""
    if cr.work["running"]:
        return f"Craft: stop the {cr.work['running']} first"
    err = suite_updater.apply_now()
    if not err:
        cr.gp.restart(); ov.gp.restart()         # the caller ends this process: leave no ghostprotocol.exe behind
    return err


# Both apps get this app's updater in place of their own, which would swap this exe for the separate app's
stand_in = types.ModuleType("updater")
stand_in.state = suite_updater.state
stand_in.cleanup = stand_in.finish_install = lambda: None             # app.py does these, and the check at launch
stand_in.at_launch = lambda data_dir: False
stand_in.watch = lambda data_dir, on_found: suite_updater.watch(loader.BASE, on_found)
stand_in.apply_now = apply_update
overview.mods["updater"] = craft.mods["updater"] = stand_in
ov = overview.load("server")
cr = craft.load("server")
ov.VERSION += f" (Ghost Suite {VERSION})"                             # shown when you hover the title
cr.VERSION += f" (Ghost Suite {VERSION})"


def old_apps():
    return [name for port, name in OLD_PORTS.items() if listening(port)]


# ---------- one connection while Craft is idle ----------
class CraftGP:
    """Craft's link to the game. Idle on the character the overview shows, its light reads use the overview's
    connection. A build, plan or scoop (and any other character) gets a connection of its own, so the overview
    never waits behind Craft and following another window never moves a build."""
    def __init__(self, own):
        self.own, self.used, self.shared = own, 0.0, 0

    def call(self, cmd, **args):
        pid = cr.client["pid"]
        if cmd in LIGHT and pid and not cr.work["running"] and ov.client["pid"] == pid:
            r = ov.main_gp.call(cmd, **args)
            if ov.client["pid"] == pid:                # else the overview switched characters meanwhile: ask again
                self.shared += 1
                return r
        self.used = time.time()
        return self.own.call(cmd, **args)

    def restart(self):
        self.own.restart()

    def tidy(self):
        """Close Craft's own ghostprotocol.exe when nothing has used it for a while."""
        if self.own.p is not None and not cr.work["running"] and time.time() - self.used > OWN_IDLE_S:
            self.own.restart()


cr.gp = CraftGP(cr.gp)
cr.E.call = cr.gp.call


def tidy_loop():
    while True:
        time.sleep(10)
        cr.gp.tidy()


# ---------- one pairing ----------
SCOPES = ",".join(dict.fromkeys((ov.SCOPES + "," + cr.SCOPES).split(",")))
ov.SCOPES = cr.SCOPES = SCOPES
_ov_pair, _cr_pair = ov.pair, cr.pair


def ov_pair():
    _ov_pair()
    if ov.pairing["status"] == "paired":
        cr.pairing.update(need=False, status="paired")
        cr.gp.restart(); cr.view["t"] = 0


def cr_pair():
    _cr_pair()
    if cr.pairing["status"] == "paired":
        ov.gp.restart(); ov.perm["t"] = 0


ov.pair, cr.pair = ov_pair, cr_pair


# ---------- never two Crafts at the same facilities ----------
_cr_run = cr.run


def cr_run(kind, fn):
    if kind != "plan" and listening(8775):
        return {"code": "busy", "message": "the separate CRAFT//GHOST is open: close it first"}
    return _cr_run(kind, fn)


cr.run = cr_run


# ---------- the overview page gets a Craft button ----------
windows = {"open_craft": lambda: None, "raise": lambda: None}       # app.py fills these in


def craft_line():
    """What Craft is doing, for the button's tooltip."""
    w = cr.work
    if not w["running"]:
        return ""
    item = w["item"]
    q = cr.settings["queue"]
    name = q[item]["name"] if isinstance(item, int) and 0 <= item < len(q) else None
    who = cr.client["name"]
    return f"{w['running']} running" + (f": {name}" if name else "") + (f" ({who})" if who else "")


wants = Wants(cr.eng)


def rock_marks():
    """Rocks to mark for the shopping list Craft shows. An empty queue needs nothing, whatever the last list said."""
    try:
        if not cr.settings["queue"]:
            return {}
        E = cr.E
        shopping = E.last_shopping if E.waiting and E.last_shopping else cr.work["shopping"]
        marks = wants.rocks(shopping, E.last_have or {})
    except Exception as e:            # never worth losing the button's status over
        return {"error": str(e)}
    if cr.client["pid"] != ov.client["pid"]:
        for m in marks.values():
            m["title"] = f"{cr.client['name']}'s shopping list\n" + m["title"]
    return marks


def open_craft():
    """Show Craft, on the character the overview shows unless it is busy with another one."""
    if not cr.work["running"] and ov.client["pid"] and ov.client["pid"] != cr.client["pid"]:
        cr.switch_client(ov.client["pid"])
    windows["open_craft"]()


PAGE = """
<style>
  tbody tr.want td{background:rgba(96,214,150,.13)} tbody tr.want td.nm{color:#8ff0bb}
  tbody tr.want.sel td{background:rgba(96,214,150,.24)}
  .wt{font-size:10px;padding:0 4px;margin-left:5px;border:1px solid rgba(96,214,150,.3);color:#79b796}
  tr.want .wt{border-color:rgba(96,214,150,.75);color:#8ff0bb}
</style>
<script>
(() => {
  const b = document.createElement('button');
  b.className = 'btn thrub'; b.id = 'craftb'; b.textContent = 'Craft';
  $('gpl').after(b);
  b.style.marginLeft = '8px';
  b.addEventListener('mousedown', e => e.stopPropagation());
  b.onclick = () => fetch('/act', {method:'POST', body: JSON.stringify({cmd:'suite_craft'})}).catch(() => {});
  let busy = '', sure = 0, want = {}, wantS = '{}';
  // rocks that hold ore the Craft shopping list needs: marked after every redraw of the rows
  const mark = () => {
    const by = new Map(ctx.objs.map(o => [String(o.ball_id), o]));
    for (const tr of $('rows').querySelectorAll('tr[data-b]')){
      const o = by.get(tr.dataset.b), nm = tr.querySelector('td.nm'), had = nm && nm.querySelector('.wt');
      if (had) had.remove();
      const f = o && nm && isRock(o) && ((o.name || '') + ' ' + (o.type_name || '')).split(/\\s+/).find(x => Object.hasOwn(want, x));
      tr.classList.toggle('want', !!f && want[f].strong);
      if (!f) continue;
      const t = document.createElement('span'); t.className = 'wt'; t.textContent = want[f].tag; t.title = want[f].title; nm.append(t);
    }
  };
  // render() fills the rows, then ctx: the observer runs after both, before anything is painted
  new MutationObserver(mark).observe($('rows'), {childList:true});
  const look = async () => { try {
    const s = await (await fetch('/suite')).json(); busy = s.craft;
    const w = JSON.stringify(s.want || {}); if (w !== wantS){ wantS = w; want = s.want || {}; mark(); }
    b.textContent = busy ? '\\u25cf Craft' : 'Craft';
    b.title = busy || 'Open CRAFT//GHOST'; } catch(e) {} };
  look(); setInterval(look, 2000);
  // closing the overview closes the whole app, so a running build asks for a second press
  document.addEventListener('click', e => {
    if (!e.target.closest('#wclose') || !busy || Date.now() - sure < 5000) return;
    e.stopPropagation(); e.preventDefault(); sure = Date.now();
    msg('Craft: ' + busy + '. Press close again to stop it and quit', 'bad');
  }, true);
})();
</script>
"""


class OverviewPage(ov.H):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/suite":
            return self._send(200, json.dumps({"version": VERSION, "craft": craft_line(), "craft_client": cr.client["pid"], "want": rock_marks(),
                                               "shared_reads": cr.gp.shared, "craft_own_link": cr.gp.own.p is not None}))
        if path in ("/", "/index.html"):
            with open(os.path.join(ov.RES, "index.html"), encoding="utf-8") as f:
                html = f.read()
            head, end, tail = html.rpartition("</body>")
            return self._send(200, head + PAGE + end + tail, "text/html; charset=utf-8")
        super().do_GET()

    def do_POST(self):
        if self.path == "/act":
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n)
            try:
                cmd = json.loads(body or b"{}").get("cmd")
            except Exception:
                cmd = None
            if cmd in ("suite_craft", "suite_raise"):
                (open_craft if cmd == "suite_craft" else windows["raise"])()
                return self._send(200, json.dumps({"ok": True}))
            import io
            self.rfile = io.BytesIO(body)          # not ours: the overview reads it as usual
        super().do_POST()


ov.H = OverviewPage


def start_craft():
    threading.Thread(target=cr.idle_poll, daemon=True).start()
    threading.Thread(target=cr.can_loop, daemon=True).start()          # "on board: enough for N" in the queue
    srv = cr.ThreadingHTTPServer(("127.0.0.1", CR_PORT), cr.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=tidy_loop, daemon=True).start()


def shut_down():
    """Let a running build put its queue away, then let go of every ghostprotocol.exe."""
    if cr.work["running"]:
        cr.E.stop.set()
        for _ in range(40):
            if not cr.work["running"]:
                break
            time.sleep(0.1)
    cr.gp.restart(); ov.gp.restart()
