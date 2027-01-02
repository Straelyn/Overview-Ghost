"""Joins the two apps: one pairing, a shared connection for Craft's idle reads, the Craft button and window."""
import io, json, math, os, threading, time, types
import loader, saints, suite_updater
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
windows = {"open_craft": lambda: None, "raise": lambda: None, "opacity": lambda a: a or 0.9}       # app.py fills these in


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


cr.ship_hint["fn"] = lambda: (ov.state.get("ship") or {}).get("ship_item_id") if ov.client["pid"] == cr.client["pid"] else None


def shopping_now():
    """The list Craft shows. An empty queue needs nothing, whatever the last list said."""
    E = cr.E
    return None if not cr.settings["queue"] else E.last_shopping if E.waiting and E.last_shopping else cr.work["shopping"]


def rock_marks():
    """Rocks to mark for the shopping list Craft shows."""
    try:
        marks = wants.rocks(shopping_now(), cr.E.last_have or {})
    except Exception as e:            # never worth losing the button's status over
        return {"error": str(e)}
    if cr.client["pid"] != ov.client["pid"]:
        for m in marks.values():
            m["title"] = f"{cr.client['name']}'s shopping list\n" + m["title"]
    return marks


# ---------- Mine and the remembered rocks, for the shopping list ----------
FINDS_MAX = 25
ov.craft_wants["fn"] = lambda items: wants.to_mine(shopping_now(), items)      # Mine asks this as the hold fills up


def rock_finds():
    """Remembered rocks that hold ore the shopping list still needs: this system's nearest first, then the nearest systems."""
    out = {"rocks": [], "mining": ov.mining.d(cr.client["pid"])["on"], "ready": False, "status": ov.job.d(cr.client["pid"])["status"]}
    try:
        out["ready"] = bool(wants.to_mine(shopping_now(), cr.E.last_have or {}))
        if not wants.ores:
            return out
        ship = (ov.state.get("ship") or {}) if ov.client["pid"] == cr.client["pid"] else {}
        here, me = ship.get("solar_system_id"), ship.get("position")
        star = ov.stars.star(here)
        rows = []
        for e in ov.rock_memory.known():
            m = wants.match(e["name"], e["kind"], e["mix"], cr.eng.CRUDE)
            if not m:
                continue
            at = ov.stars.star(e["sys"]) if e["sys"] != here else None
            km = math.dist(me, e["pos"]) / 1000 if me and e["sys"] == here else None
            ly = math.dist(star, at) if star and at else None
            rows.append({"id": e["id"], "name": e["name"], "kind": e["kind"], "sys_name": e["sys_name"] or str(e["sys"]), "here": e["sys"] == here,
                         "km": km, "ly": ly, "rank": m[0], "has": m[1], "scanned": bool(e["mix"]), "seen": e["seen"]})
        rows.sort(key=lambda r: (not r["here"], r["ly"] if r["ly"] is not None else 0 if r["here"] else 1e9, r["rank"], r["km"] or 0, -r["seen"]))
        out.update(rocks=rows[:FINDS_MAX], total=len(rows))
    except Exception as e:            # the shopping list is worth more than this part of it
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def craft_mine(req):
    """Craft's Mine buttons. They fly the ship the overview shows, so both windows must be on the same character."""
    if ov.client["pid"] != cr.client["pid"]:
        return {"code": "other_character", "message": f"the overview is on {ov.client['name'] or 'another character'}: pick the same one in both windows"}
    if req["cmd"] == "suite_mine_stop":
        ov.stop_travel()
        return {"note": "stopped"}
    if not (ov.state.get("ship") or {}).get("in_space"):
        return {"code": "not_in_space", "message": "you're not in space"}
    if req["cmd"] == "suite_point":
        return ov.rmem_cmd("rmem_point", req)
    if req.get("id"):
        return ov.mine_start({"mem": req["id"]})
    if not wants.to_mine(shopping_now(), cr.E.last_have or {}):
        return {"code": "nothing", "message": "nothing on the shopping list to mine: press Plan in the hub first"}
    return ov.mine_start({"craft": True})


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
  #mrows tr.want td.nm b{color:#8ff0bb}
</style>
<script>
(() => {
  const b = document.createElement('button');
  b.className = 'btn thrub'; b.id = 'craftb'; b.textContent = 'Hub';
  $('gpl').after(b);
  b.style.marginLeft = '8px';
  b.addEventListener('mousedown', e => e.stopPropagation());
  b.onclick = () => fetch('/act', {method:'POST', body: JSON.stringify({cmd:'suite_craft'})}).catch(() => {});
  let busy = '', sure = 0, want = {}, wantS = '{}';
  // rocks that hold ore the Craft shopping list needs: marked after every redraw of the rows
  // a scanned rock without the ore isn't marked, whatever its family usually holds
  const lacks = (o, w) => o.mix && Object.keys(o.mix).length && !w.ores.some(x => o.mix[x] >= .01);
  const mark = () => {
    const by = new Map(ctx.objs.map(o => [String(o.ball_id), o]));
    const mem = new Map((((data || {}).rockmem || {}).here || []).map(e => [e.id, Object.assign({group_name:'Asteroid'}, e)]));
    for (const tr of document.querySelectorAll('#rows tr[data-b], #mrows tr[data-rk]')){
      const o = tr.dataset.rk ? mem.get(tr.dataset.rk) : by.get(tr.dataset.b), nm = tr.querySelector('td.nm'), had = nm && nm.querySelector('.wt');
      if (had) had.remove();
      const f = o && nm && isRock(o) && ((o.name || '') + ' ' + (o.type_name || '')).split(/\\s+/).find(x => Object.hasOwn(want, x) && !lacks(o, want[x]));
      tr.classList.toggle('want', !!f && want[f].strong);
      if (!f) continue;
      const t = document.createElement('span'); t.className = 'wt'; t.textContent = want[f].tag; t.title = want[f].title; nm.append(t);
    }
  };
  // render() fills the rows, then ctx: the observer runs after both, before anything is painted
  for (const id of ['rows', 'mrows']) new MutationObserver(mark).observe($(id), {childList:true});
  const mb = document.createElement('button');
  mb.className = 'btn thrub'; mb.textContent = 'Mine for Craft';
  mb.title = "Mine the nearest rocks that hold what Craft's shopping list needs, one after the other, until the list is covered or the hold is full";
  $('rpost').before(mb);
  mb.onclick = () => { endHold = 0; placeCmd('suite_mine'); };
  const look = async () => { try {
    const s = await (await fetch('/suite')).json(); busy = s.craft;
    const w = JSON.stringify(s.want || {}); if (w !== wantS){ wantS = w; want = s.want || {}; mark(); }
    mb.disabled = !s.mine || ctx.jobOn;
    b.textContent = busy ? '\\u25cf Hub' : 'Hub';
    b.title = busy || 'Open the hub: cargo, industry, building, records and settings'; } catch(e) {} };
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


SAINTS = saints.Saints(ov)          # The Saints' site: does nothing until the pilot pastes a key


class OverviewPage(ov.H):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/suite":
            return self._send(200, json.dumps({"version": VERSION, "craft": craft_line(), "craft_client": cr.client["pid"], "want": rock_marks(),
                                               "mine": bool(ov.craft_wants["fn"](cr.E.last_have or {})),
                                               "shared_reads": cr.gp.shared, "craft_own_link": cr.gp.own.p is not None}))
        if path == "/saints":
            return self._send(200, json.dumps(dict(SAINTS.link.info(), by_hand=SAINTS.by_hand())))
        if path in ("/", "/index.html"):
            with open(os.path.join(ov.RES, "index.html"), encoding="utf-8") as f:
                html = f.read()
            head, end, tail = html.rpartition("</body>")
            return self._send(200, head + PAGE + saints.PAGE + end + tail, "text/html; charset=utf-8")
        super().do_GET()

    def do_POST(self):
        if self.path == "/act":
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n)
            try:
                req = json.loads(body or b"{}"); cmd = req.get("cmd")
            except Exception:
                req, cmd = {}, None
            if cmd == "suite_mine":
                if req.get("for") and req["for"] != ov.client["pid"]:
                    return self._send(200, json.dumps({"code": "switched", "message": f"just switched to {ov.client['name']}: nothing done, press it again"}))
                return self._send(200, json.dumps(craft_mine({"cmd": cmd})))
            if cmd in ("saints_key", "saints_switch", "saints_page"):
                return self._send(200, json.dumps(SAINTS.act(req, self.headers)))
            if cmd == "suite_opacity":           # the hub's Settings page: the overview window's see-through level
                a = req.get("a")
                return self._send(200, json.dumps({"alpha": windows["opacity"](a if isinstance(a, (int, float)) and 0.3 <= a <= 1 else None)}))
            if cmd in ("suite_craft", "suite_raise"):
                (open_craft if cmd == "suite_craft" else windows["raise"])()
                return self._send(200, json.dumps({"ok": True}))
            self.rfile = io.BytesIO(body)          # not ours: the overview reads it as usual
        super().do_POST()


ov.H = OverviewPage

CRAFT_PAGE = """
<style>
  .rk button{font-size:11px;letter-spacing:.06em;padding:3px 7px;margin-left:4px} .rk td:last-child{white-space:nowrap;text-align:right}
  .rk .far td{opacity:.72} .rkh{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
</style>
<script>
(() => {
  let R = null;
  const ago = t => { const s = Date.now()/1000 - t; return s<5400 ? Math.max(1, Math.round(s/60))+' min ago' : s<129600 ? Math.round(s/3600)+' h ago' : Math.round(s/86400)+' days ago'; };
  window.rocksHTML = () => {
    if (!R || (!R.ready && !R.rocks.length)) return '';
    let h = `<div class="sub rkh">Rocks you've seen with this ore ${R.mining ? '<button class="btn sm stop live" data-rock="stop">Stop mining</button>'
      : R.ready ? '<button class="btn sm go" data-rock="all" title="Mine the nearest rocks that hold what the list needs, one after the other, until it is covered or the hold is full">Mine</button>' : ''}</div>`;
    if (R.mining) h += `<div class="note">${esc(R.status)}</div>`;
    if (R.error) h += `<div class="note">${esc(R.error)}</div>`;
    if (!R.rocks.length) return h + '<div class="note">None remembered yet. The overview remembers every rock it lists from now on.</div>';
    h += '<table class="rk"><tr><th>Rock</th><th>Holds</th><th>Where</th><th>Seen</th><th></th></tr>' + R.rocks.map(r =>
      `<tr class="${r.here ? '' : 'far'}"><td class="ore">${esc(r.name)}</td><td>${esc(r.has)}${r.scanned ? ' <span class="alts">scanned</span>' : ''}</td>
      <td>${r.here ? r.km != null ? fmt(r.km) + ' km' : 'this system' : esc(r.sys_name) + (r.ly != null ? ' · ' + fmt(r.ly, 1) + ' LY' : '')}</td><td>${ago(r.seen)}</td>
      <td>${r.here ? (r.kind === 'rock' && !R.mining ? `<button class="btn sm" data-rock="mine" data-id="${esc(r.id)}">Mine</button>` : '') + `<button class="btn sm" data-rock="point" data-id="${esc(r.id)}">Point at</button>` : ''}</td></tr>`).join('') + '</table>';
    return h + (R.total > R.rocks.length ? `<div class="note">The nearest ${R.rocks.length} of ${R.total}.</div>` : '');
  };
  $('pane').addEventListener('click', async e => {
    const b = e.target.closest('button[data-rock]'); if (!b) return;
    const k = b.dataset.rock, r = await act({cmd: k === 'stop' ? 'suite_mine_stop' : k === 'point' ? 'suite_point' : 'suite_mine', id: b.dataset.id});
    msg(r.code ? r.message || r.code : r.note || (k === 'point' ? 'pointing at it in the game' : 'mining: watch the overview'), r.code ? 'bad' : 'good'); look();
  });
  const mb = document.createElement('button'); mb.className = 'btn'; mb.textContent = 'Mine'; $('buildb').after(mb);
  window.mineGo = () => mb.click();         // the same button on the hub's Home page
  window.mineBtn = () => R && (R.mining || R.ready) ? `<button class="btn ${R.mining ? 'stop live' : 'go'}" data-h="mine" title="${esc(mb.title)}">${R.mining ? 'Stop mining' : 'Mine for this list'}</button>` : '';
  mb.onclick = async () => {
    const r = await act({cmd: R && R.mining ? 'suite_mine_stop' : 'suite_mine'});
    msg(r.code ? r.message || r.code : r.note || 'mining: watch the overview', r.code ? 'bad' : 'good'); look();
  };
  const look = async () => {
    if (document.hidden) return;
    try { R = await (await fetch('/rocks')).json(); } catch(e) { return; }
    mb.textContent = R.mining ? 'Stop mining' : 'Mine'; mb.className = R.mining ? 'btn stop live' : 'btn' + (R.ready ? ' go' : '');
    mb.title = R.mining ? R.status : R.ready ? 'Go out and mine what the shopping list still needs, from the rocks this app knows' : 'Nothing on the shopping list to mine: press Plan first';
  };
  look(); setInterval(look, 2000);
})();
</script>
"""


class CraftPage(cr.H):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/rocks":
            return self._send(200, json.dumps(rock_finds()))
        if path in ("/", "/index.html"):
            with open(os.path.join(cr.RES, "index.html"), encoding="utf-8") as f:
                head, end, tail = f.read().rpartition("</body>")
            head = head.replace("<script>", f"<script>window.OV_URL = `http://${{location.hostname}}:{OV_PORT}/`;</script>\n<script>", 1)      # Records and Settings are the overview's own panels
            return self._send(200, head + CRAFT_PAGE + end + tail, "text/html; charset=utf-8")
        super().do_GET()

    def do_POST(self):
        if self.path == "/act":
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            try:
                req = json.loads(body or b"{}")
            except Exception:
                req = {}
            if req.get("cmd") in ("suite_mine", "suite_mine_stop", "suite_point"):
                return self._send(200, json.dumps(craft_mine(req)))
            self.rfile = io.BytesIO(body)          # not ours: Craft reads it as usual
        super().do_POST()


cr.H = CraftPage


def start_craft():
    SAINTS.link.start()
    cr.background()          # regular reads, "on board: enough for N", what the ship on the Shipyard page still takes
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
    links = [g for g in (cr.gp.own, ov.main_gp, ov.urgent.gp, *list(ov.action_gps)) if g]
    loader.let_go(lambda: (cr.gp.restart(), ov.gp.restart()), links)
