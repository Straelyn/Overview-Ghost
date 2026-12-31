"""The Saints' site in Ghost Suite: who is flying, the panel with the key, the switch. saints_link.py does the reading and sending."""
import json, math, threading, time, urllib.error, urllib.request, webbrowser
import saints_link

PAGE_URL = saints_link.SITE + "/connect"
PAUSE_S = 1.5              # between two questions to the game: asking faster made it stutter
REST_S = 2                 # how often to look whether the pilot is done mining or flying


class Saints:
    def __init__(self, ov, site=saints_link.SITE):
        self.ov, self.known = ov, {}
        self.link = saints_link.Link(ov.DATA, self.ask, self.who, site=site, pause=PAUSE_S, busy=self.busy)
        log = ov.mine_log.add

        def add(row):                                  # Mine's own log first; ours may never get in its way
            log(row)
            try:
                self.link.mined(row)
            except Exception:
                pass
        ov.mine_log.add = add
        self.reads, self.latest, keep = {}, None, ov.rock_memory.scanned

        def scanned(ball, r):                          # the same for what the analyzer found: the overview and Mine read it anyway
            keep(ball, r)
            try:
                self.scan(ball, r)
            except Exception:
                pass
        ov.rock_memory.scanned = scanned
        ov.rock_site.update(why_not=self.why_not, send=self.send_scan)

    def rock_of(self, ball, r):
        """(what the overview remembers of this rock, our own name for it), or (None, "")."""
        m = self.ov.rock_memory
        with m.lock:
            e = m.all.get(m.live.get(str(ball)))
            if not e or e["kind"] != "rock":
                return None, ""
            rock = e["id"]
            if e["name"].startswith("Shocked "):
                near = [x for x in m.all.values() if x["sys"] == e["sys"] and x["name"] == e["name"] and math.dist(x["pos"], e["pos"]) <= self.ov.ROCK_PIECES_M]
                rock = min(near, key=lambda x: (x["first"], x["id"]))["id"] + "|" + str((r["materials"][0].get("variant") or {}).get("variant_id"))
            return e, rock

    def why_not(self):
        """Why the Send rock scan button can't send, or ""."""
        return "Connect first: paste your key in the hub, under Settings" if not self.link.key else "" if self.link.mem["on"] else "The Saints link is off: turn it on in the hub, under Settings"

    def send_scan(self, ball, r, system, s):
        """The Send rock scan button: this scan, now. Returns (did it go, what to say); "test" when it was only checked. Under the same name as the reports that
        go by themselves, so the site has each rock once. It keeps off the link's own thread and its state."""
        why, link = self.why_not(), self.link
        if why:
            return False, why
        e, rock = self.rock_of(ball, r)
        if not e:
            return False, "the overview doesn't know this rock yet, try again in a few seconds"
        key, about = link.key, link._about(link.key)
        i, amount, now = saints_link.sha(f"{about.get('p')}|{rock}")[:16], s["voxels"] * s["analyzed"], link.clock()
        body = {"id": i, "at": saints_link.utc(now), "system_id": system or e["sys"], **{k: s[k] for k in ("name", "pieces", "analyzed", "mix", "traits")}, "voxels": round(s["voxels"])}
        req = urllib.request.Request(link.site + "/api/scans", json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "GhostSuite"})
        try:
            with urllib.request.build_opener(saints_link._NoRedirect).open(req, timeout=15) as f:
                a = json.loads(f.read(1 << 20))
        except urllib.error.HTTPError as x:
            try:
                a = json.loads(x.read(1 << 20))
            except ValueError:
                a = {}
            why = str((a.get("why") or a.get("error") if isinstance(a, dict) else "") or "")[:160]
            return False, {401: "this key no longer works, get a new one", 429: "the site takes no more scans today"}.get(x.code) or why or f"the site answered {x.code}"
        except (OSError, ValueError):
            return False, "the site can't be reached"
        if not isinstance(a, dict) or not a.get("ok"):
            return False, str(a.get("why") or "the site gave no clear answer")[:160] if isinstance(a, dict) else "the site gave no clear answer"
        with link.lock:
            if link.key == key and amount >= link.mem["scans"].get(i, {}).get("amount", 0):      # it needn't go again by itself
                link.mem["scans"][i] = {"t": now, "amount": amount}
                link._save()
        if a.get("dry") or about.get("a") == "test":
            return "test", "was checked and is fine. Test key: the site didn't store it"
        return True, "was there already" if a.get("unchanged") else "is on the Saints' site" + (", waiting for a second report: something in it is new" if a.get("waits") else "")

    def scan(self, ball, r):
        """One reading of a rock near the ship. The pieces of a Shocked rock go together, told apart as Send rock scan does it."""
        if not self.link.key or not self.link.mem["on"]:
            self.reads.clear()
            return
        if not self.ov.rk.analyzed(r):
            return
        e, rock = self.rock_of(ball, r)
        if not e:
            return
        got = self.reads.pop(rock, {})
        if (r.get("analyzed_share") or 0) >= (got[e["id"]].get("analyzed_share") or 0) if e["id"] in got else len(got) < self.ov.rk.PIECES_MAX:      # a wiped analysis doesn't undo a better one
            got[e["id"]] = r
        self.reads[rock] = got
        for old in list(self.reads)[:-50]:
            del self.reads[old]
        s = self.ov.rk.summary(e["name"], list(got.values()), "", "")
        if not self.latest or self.latest[0] != rock or self.latest[2] != s["analyzed"]:
            self.latest = (rock, e["name"], s["analyzed"], time.time())
        self.link.scanned(rock, e["sys"], s)

    def by_hand(self):
        """What the panel says about mining and analyzing by hand right now."""
        out, x, least = [], self.latest, saints_link.SCAN_LEAST
        now = self.ov.hand_mining.status()
        if now:
            out.append("Mining by hand, " + now)
        if x and time.time() - x[3] < 300:
            out.append(f"{x[1]} {x[2]:.1%} analyzed" + ("" if x[2] >= least else f", sent from {least:.0%}"))
        return " · ".join(out)

    def who(self):
        """(character number, name) of the pilot whose action this is (Mine runs on its own client), else of the one the overview shows.
        (0, "") while he is not in the game: then nothing may ask it, that would start ghostprotocol.exe in the launcher's way."""
        own = getattr(self.ov._tls, "pid", None)
        pid = own or self.ov.client["pid"]
        name = next((c["name"] for c in self.ov.clients() if c["pid"] == pid), None)
        if not pid or not name or not self.ov._pid_alive(pid):
            return 0, ""
        if (pid, name) not in self.known:
            i = (own and getattr(self.ov._tls, "gp", None) or self.ov.main_gp).call("get_character_sheet").get("character_id")
            if not i or (not own and self.ov.client["pid"] != pid):
                return 0, ""
            self.known[(pid, name)] = i
        return self.known[(pid, name)], name

    def busy(self):
        """Fire or GTFO is running: the game's one connection is theirs."""
        return bool(self.ov.gtfo["running"] or self.ov.fire["on"])

    def working(self):
        """Mine, a flight, the autopilot, Scoop or the salvage lasers are at work, for any character: they need the game quick."""
        return any(d["running"] for d in list(self.ov.job.by.values())) or any(d["on"] for s in (self.ov.mining, self.ov.cut) for d in list(s.by.values()))

    def ask(self, cmd, **args):
        """One question to the game, on the site's own thread. It waits until the ship is done, so a long round goes on where it was."""
        said, rested = self.link.said, False
        while self.working() and not self.busy() and self.link.mem["on"]:
            self.link.said, rested = "waiting for your ship to be done", True
            time.sleep(REST_S)
        if rested:
            self.link.said = said
        if self.busy() or not self.link.mem["on"] or not self.who()[0]:      # the link looks at the same things next, and stops the round
            return {"code": "busy"}
        return self.ov.main_gp.call(cmd, **args)

    def act(self, req, headers):
        """What the panel's buttons send. Only this page may: another web page in a browser can post here too."""
        if headers.get("Origin") not in (None, "http://" + headers.get("Host", "")) or not headers.get("Host", "").startswith(("127.0.0.1:", "localhost:")):
            return {"code": "not_allowed", "message": "only from this window"}
        cmd = req.get("cmd")
        if cmd == "saints_page":
            threading.Thread(target=webbrowser.open, args=(PAGE_URL,), daemon=True).start()
            return {"note": "opened in your browser"}
        if cmd == "saints_switch":
            self.link.switch(req.get("on") is True)
            return {"note": "sending" if req.get("on") is True else "not sending"}
        try:
            return self.link.set_key(req.get("key"))
        except OSError as e:
            return {"code": "failed", "message": f"key not saved: {e}"}


PAGE = """
<style>
  .saints{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:6px 8px;font-size:11px;border-bottom:1px solid var(--line2);flex:0 1 auto;max-height:38vh;overflow-y:auto}
  .saints[hidden]{display:none}
  .saints input{flex:1;min-width:120px;background:#0b0f12;border:1px solid var(--line2);color:var(--text);padding:3px 6px;font:inherit}
  /* small window: over the list instead of pushing it out, never over Stop and GTFO; the app's name gives way, not the close button */
  @media (max-height:480px){ .saints{position:absolute;top:28px;left:1px;right:1px;z-index:6;background:#0c1114} .saints .hint{display:none} }
  @media (max-width:400px){ .title b{flex:0 1 auto;min-width:0;overflow:hidden} }
  .saints .ln{flex-basis:100%} .saints .dim{color:var(--dim)} .saints .ok{color:#7c7} .saints .bad{color:#ff8a82}
</style>
<script>
(() => {
  const b = document.createElement('button');
  b.className = 'btn thrub'; b.id = 'saintsb'; b.textContent = 'Saints'; b.title = "Send what you find to The Saints' Map and Lab";
  ($('craftb') || $('gpl')).after(b);
  b.addEventListener('mousedown', e => e.stopPropagation());
  const p = document.createElement('div'); p.className = 'saints'; p.hidden = true;
  p.innerHTML = `<span class="ln hint">Sends the systems you find, what is in them, the rocks you scan and what you mine to The Saints' Map and Lab. Your ship, hold and place too: only you see those.</span>
    <input id="saintsk" type="password" autocomplete="off" spellcheck="false" placeholder="Paste your key"><button class="btn thrub" id="saintsc">Connect</button>
    <button class="btn thrub" id="saintsg" title="thesaintsforge.com/connect: log in, press Allow, copy the key">Get a key</button><button class="btn thrub" id="saintso" hidden></button>
    <span class="ln" id="saintss"></span><span class="ln dim" id="saintsh"></span><span class="ln dim" id="saintsl"></span>`;
  $('kpanel').after(p);
  let S = {};
  const act = async (cmd, extra) => { try { const r = await (await fetch('/act', {method:'POST', body: JSON.stringify(Object.assign({cmd}, extra))})).json();
    msg(r.message || r.note || '', r.code ? 'bad' : 'good'); look(); return !r.code; } catch(e) { msg('server not reachable', 'bad'); return false; } };
  const draw = () => {
    const on = S.has_key && S.on, s = $('saintss'), dead = S.has_key && !S.on && /^this key/.test(S.said), calm = /^(|up to date|reading the game|waiting for .*)$/.test(S.said);
    s.textContent = !S.has_key ? 'Not connected.' : !S.on ? (dead ? S.said : 'Off. Nothing is sent.')
      : (S.test ? 'Test key: everything is checked, nothing is stored. ' : 'Connected. ') + (S.said === 'up to date' ? `Up to date, ${S.systems_told} system${S.systems_told === 1 ? '' : 's'} told.` : S.said === 'reading the game' ? 'Reading the game. The first time can take an hour on a big star map.' : S.said || 'Waiting for the game.') + (S.until ? ` Key works until ${S.until}.` : '');
    s.className = 'ln ' + (on && calm ? 'ok' : on || dead ? 'bad' : 'dim');
    $('saintso').hidden = !S.has_key; $('saintso').textContent = S.on ? 'Switch off' : 'Switch on';
    $('saintsh').textContent = on && S.by_hand || '';
    const l = S.list; $('saintsl').textContent = l && l.lines.length ? `Lab, ${l.name}: ` + l.lines.filter(x => x.still > 0).map(x => `${x.name} ${Math.ceil(x.still)} ${x.unit}`).join(' · ') : '';
  };
  const look = async () => { try { S = await (await fetch('/saints')).json(); draw(); b.textContent = S.has_key && S.on ? '\\u25cf Saints' : 'Saints'; } catch(e) {} };
  b.onclick = () => { p.hidden = !p.hidden; look(); };
  $('saintsc').onclick = async () => { const k = $('saintsk'); if (!k.value.trim()) return msg('paste the key first', 'bad'); if (await act('saints_key', {key: k.value})) k.value = ''; };
  $('saintsk').addEventListener('keydown', e => { if (e.key === 'Enter') $('saintsc').click(); });
  $('saintsg').onclick = () => act('saints_page');
  $('saintso').onclick = () => act('saints_switch', {on: !S.on});
  look(); setInterval(() => { if (!document.hidden) look(); }, 5000);
})();
</script>
"""
