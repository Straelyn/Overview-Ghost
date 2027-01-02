"""A ship too big to hang on yours in one go: which pieces to build it in, and how the new ship takes up the later ones.
Your base makes every piece (it has the refineries). The first piece can fly and be boarded; it docks to each later one and merges it."""
import itertools, math, time
import blueprint as B, shipgeo as G
MODS = B.DATA["modules"]
MOST = 4              # pieces
TRIES = 30            # cuts looked at closely (each takes a moment of geometry)
NEAR_M, CLEAR_M = 250, 20      # docking range; air left around a place before the next piece is built there
group = lambda m: MODS[str(m["type_id"])]["group"]
sec_t = lambda t: G.S[str(t)]["mass_kg"] / 1000
mod_t = lambda m: (MODS[str(m["type_id"])]["mass_kg"] or 0) / 1000
class Halt(Exception): "the pilot has to look at something"
class Wait(Halt): "goes on by itself once the pilot did something, or somebody left"
def grounded(mods, no):
    """Why a ship can't fly without the modules named in no, or ""."""
    lost = [(what, sorted({m["name"] for m in mods if group(m) == g})) for g, what in (("Power Generator", "power"), ("Propulsion", "engine")) if not any(group(m) == g and m["name"] not in no for m in mods)]
    return "; ".join(f"without the {' or '.join(n)} you ignored it has no {what}" if n else f"it has no {what}" for what, n in lost) + (", so it can't fly to the other pieces" if lost else "")
def bearing(r):
    """(ahead, right, up) from a get_direction reply, or None"""
    for v in [r, *(x for x in r.values() if isinstance(x, dict))]:
        if all(isinstance(v.get(k), (int, float)) for k in ("ahead", "right", "up")): return [v["ahead"], v["right"], v["up"]]
def out_of_way(r, was, reach):
    """Whether a loose piece has left the place it was cut from: far enough off, or your ship turned it well out of that side."""
    gap, now = r.get("surface_distance", r.get("distance")), bearing(r)
    if gap is not None and gap >= reach + CLEAR_M: return True
    return bool(was and now and gap is not None and gap >= CLEAR_M and sum(a * b for a, b in zip(was, now)) < -.3)

# ---------- planning ----------
def parts(nodes, joins):
    """The connected groups of nodes."""
    left, out = set(nodes), []
    while left:
        line = [min(left)]; left.discard(line[0])
        for n in line:
            for a, _, c, _, _ in joins:
                for h, o in ((a, c), (c, a)):
                    if h == n and o in left: left.discard(o); line.append(o)
        out.append(frozenset(line))
    return out
def can_lead(ms):
    """Can be boarded and flown."""
    g = {group(m) for m in ms}; t = {m["type_id"] for m in ms}
    return {B.POD, B.HATCH} <= t and {"Power Generator", "Propulsion"} <= g
def turns_static(ms): g = {group(m) for m in ms}; return {"Cast Controller", "Cast Torch"} <= g and B.POD not in {m["type_id"] for m in ms}      # no dock ever again
def order_of(groups, lead, cut):
    """[(group, the joint [a, ca, c, cb, deg] it hangs on by, a in an earlier one)], the leading one first. None when one of them hangs by two joints."""
    out, left = [(lead, None)], [g for g in groups if g is not lead]
    while left:
        have = set().union(*(g for g, _ in out)); hit = None
        for g in left:
            js = [[a, ca, c, cb, d] if a in have else [c, cb, a, ca, d] for a, ca, c, cb, d in cut if (a in have and c in g) or (c in have and a in g)]
            if len(js) > 1: return None
            if js: hit = (g, js[0]); break
        if not hit: return None
        out.append(hit); left.remove(hit[0])
    return out
def slides_in(b, row):
    """The later pieces reach their joint in a straight line without running into what is there."""
    start = min(row[0][0]); pl = G.layout(b["sections"], b["joins"], start); have = set(row[0][0])
    for g, (a, ca, *_) in row[1:]:
        q = pl[a][1]; out = G.rot(G.mat(G.qmul(q, G.joint(b["sections"][a], ca)["turn"])), (0, 1, 0)); still = [G.Shape(b["sections"][n], pl[n]) for n in have]
        for d in (3, 6, 10, 15, 20, 30, 45, 60):
            if any(G.Shape(b["sections"][n], (G.add(pl[n][0], tuple(v * d for v in out)), pl[n][1])).hits(s) for n in g for s in still): return False
        have |= g
    return True
def sub(b, g): return {"sections": {n: t for n, t in b["sections"].items() if n in g}, "joins": [j for j in b["joins"] if j[0] in g and j[2] in g], "modules": [m for m in b["modules"] if int(m["section"]) in g], "root": b["root"] if b["root"] in g else min(g)}
def split(b, mods, now, caps, spare, places):
    """The fewest pieces that each fit on the pilot's ship, or None. now, caps = (Sections, modules, outside ones) it has and may have; spare = most tons a place may
    still carry; places(build, Sections in order, tons) = where a piece can hang, best first."""
    by = {n: [m for m in mods if m["node"] == n] for n in b["sections"]}; seen, tries = {}, [0]; mass = {n: sec_t(t) + sum(map(mod_t, by[n])) for n, t in b["sections"].items()}
    def look(g):
        if g not in seen: tries[0] += 1; s = sub(b, g); o = B.steps(s); seen[g] = (s, o[0], o[1], places(s, o[0], sum(mass[n] for n in g)))
        return seen[g]
    def cheap(g, lead):
        ms = [m for n in g for m in by[n]]; out = sum("facing" in m for m in ms)
        if now[0] + len(g) > caps[0] or sum(mass[n] for n in g) > spare: return False
        if lead: wait = B.over_limit(ms, caps[2] - now[2]); return can_lead(ms) and now[2] < caps[2] and now[1] + len(ms) - len(wait) <= caps[1] and B.stowable(ms, wait)      # guns and the like that are over wait in its own Cargo Holds
        return now[1] + len(ms) <= caps[1] and now[2] + out <= caps[2] and not turns_static(ms)
    for k in range(1, MOST):
        found = []
        for cut in itertools.combinations(b["joins"], k):
            groups = parts(b["sections"], [j for j in b["joins"] if j not in cut])
            if len(groups) != k + 1: continue
            for lead in groups:
                if not cheap(lead, True) or not all(cheap(g, False) for g in groups if g is not lead): continue
                row = order_of(groups, lead, cut)
                if row: found.append((len(B.over_limit([m for n in lead for m in by[n]], caps[2] - now[2])), -len(lead), row))      # the least to fit afterwards, then the biggest one that flies: the least left to dock
        for _, _, row in sorted(found, key=lambda f: f[:2]):
            if tries[0] > TRIES: return None
            if slides_in(b, row) and all(look(g)[3] for g, _ in row): return [(*look(g), j, sum(mass[n] for n in g)) for g, j in row]
    return None
def apart(row):
    """(a place for each piece, for each piece the earlier ones that are in its way): places that leave each other alone, when there are any."""
    def shapes(x, p): pl = G.layout(x[0]["sections"], x[0]["joins"], x[1][0]["node"], p["at"]); return [G.Shape(x[0]["sections"][n], pl[n]) for n in pl]
    def free(s, o):      # the gap takes long to measure: only for what is close
        near = [(a, b) for a in s for b in o if any(math.dist(x[3], y[3]) < x[4] + y[4] + 4 for x in a.p for y in b.p)]
        return not any(a.hits(b) for a, b in near) and not any(a.gap(b) < 4 for a, b in near)
    got, best = [{} for _ in row], None
    def sh(k, i):
        if i not in got[k]: got[k][i] = shapes(row[k], row[k][3][i])
        return got[k][i]
    for first in range(min(6, len(row[0][3]))):
        pick, clear = [first], [[]]
        for k in range(1, len(row)):
            ps, low = row[k][3], None
            for i in range(len(ps)):
                bad = [j for j in range(k) if "at" not in ps[i] or "at" not in row[j][3][pick[j]] or not free(sh(k, i), sh(j, pick[j]))]
                if low is None or len(bad) < len(low[1]): low = i, bad
                if not bad: break
            pick.append(low[0]); clear.append(low[1])
        if best is None or sum(map(len, clear)) < sum(map(len, best[1])): best = pick, clear
        if not any(clear): break
    return [row[k][3][i] for k, i in enumerate(best[0])], best[1]
def reach(b, start):
    """How far the piece sticks out from where it hangs, in m."""
    pl = G.layout(b["sections"], b["joins"], start); return round(max(math.dist(pl[start][0], v) for n in pl for h in G.Shape(b["sections"][n], pl[n]).p for v in h[0]))

# ---------- the new ship takes up a later piece ----------
ENDS = {"blocked": "something is in the way", "cannot_move": "the ship can't move: fuel or power?", "timed_out": "it took too long", "cancelled": "docking was cancelled", "plan_ended": "docking mode ended", "failed": "the game ended it"}
class Joiner:
    """P = the plan with its pieces, S = their records (section ids, the loose ships' ids). Every step is read from the game again."""
    def __init__(self, P, S, call, save, say=print, nap=time.sleep, home=None):
        self.P, self.S, self.call, self.save, self.say, self.nap, self.home = P, S, call, save, say, nap, home or nap
    def read(self, cmd, key, **a):
        for n in range(4):
            r = self.call(cmd, **a)
            if key in r: return r
            self.nap(4)
        raise Halt(f"the game does not answer {cmd}: {str(r.get('message', r))[:200]}")
    def secs(self): return {s["section_id"]: s for s in self.read("list_sections", "sections")["sections"]}
    def ids(self, k): return set((self.S[k].get("nodes") or {}).values())
    def near(self, k, r=6500): return next((o for o in self.read("list_nearby", "objects", distance=r, skip_category_ids=[25])["objects"] if o["item_id"] == self.S[k].get("new_ship")), None)
    def note(self, secs):
        """Which pieces are on the ship you are aboard."""
        for k in range(1, len(self.S)):
            j = bool(self.ids(k)) and self.ids(k) <= set(secs)
            if j != bool(self.S[k].get("joined")): self.S[k]["joined"] = j; self.save(k)
    def board(self):
        """Be aboard the new ship: hop over when it floats within reach."""
        secs = self.secs()
        if self.ids(0) <= set(secs): return secs
        if self.ids(0) & set(secs): raise Halt("the new ship is not all there")
        if any(s.get("pilot_name") or s.get("npc") or s.get("targeting_me") for s in self.read("list_ships", "ships")["ships"]): raise Wait("somebody is near: not leaving your ship empty")
        o = self.near(0)
        if not o: raise Wait("the new ship is not within 6.5 km. Board it yourself and press this again")
        for _ in range(12):
            r = self.call("board_ship", ball_id=int(o["ball_id"])); self.nap(5); secs = self.secs()
            if self.ids(0) <= set(secs): self.say("You are aboard the new ship"); return secs
        raise Halt(f"could not board the new ship: {str(r.get('message', r))[:200]}. Use Board Ship in the space menu, then press this again")
    def next(self):
        """The first loose piece whose neighbor is aboard."""
        on = {n for k in range(len(self.S)) if k == 0 or self.S[k].get("joined") for n in self.S[k]["nodes"]}
        return next((k for k in range(1, len(self.S)) if self.S[k].get("detached") and not self.S[k].get("joined") and str(self.P["pieces"][k]["joint"][0]) in on), None)
    def turn_of(self, secs, k, ball):
        """How the piece sits at its joint, from where its free ports are. None when that can't be told."""
        p = self.P["pieces"][k]; a, ca, c, cb, _ = p["joint"]; b = self.P["build"]; types = {int(n): t for n, t in b["sections"].items()}; ids = {int(n): i for s in self.S if s is self.S[0] or s.get("joined") or s is self.S[k] for n, i in s["nodes"].items()}
        root = next((n for n, i in ids.items() if secs.get(i, {}).get("root")), None); r = self.call("list_dock_ports", ball_id=ball)
        if root is None or r.get("code"): return None
        back = {i: n for n, i in ids.items()}; mine = {int(n) for n in self.S[k]["nodes"]}; ports = {}
        for lane in r.get("lanes") or []:
            for x in lane.get("ship_ports") or []:
                n = back.get(x["port"][0]); at = x.get("position")
                if n in mine and at and str(x["port"][1]) in G.S[str(types[n])]["joints"]: ports[n, x["port"][1]] = [at[v] for v in "xyz"] if isinstance(at, dict) else at
        if not ports: return None
        tries = []
        for g in G.TURNS:
            pl = G.layout({n: types[n] for n in ids}, [[*j[:4], g] if {(j[0], j[1]), (j[2], j[3])} == {(a, ca), (c, cb)} else j for j in b["joins"]], root)
            tries.append((max(math.dist(G.add(G.rot(G.mat(pl[n][1]), G.joint(types[n], q)["at"]), pl[n][0]), at) for (n, q), at in ports.items()), g))
        tries.sort(); return tries[0][1] if tries[0][0] < .7 and tries[1][0] > 1.5 else None
    def join(self):
        """Dock to the next loose piece and merge it. Returns what is still loose."""
        secs = self.board(); self.note(secs); k = self.next()
        if k is None: self.say("There is no loose piece to take up"); return
        p = self.P["pieces"][k]; a, ca, c, cb, deg = p["joint"]; what = f"piece {k + 1}"
        ida, idc = next(s["nodes"][str(a)] for s in self.S if str(a) in s["nodes"]), self.S[k]["nodes"][str(c)]; o = self.near(k)
        if not o: raise Wait(f"{what} is not within 6.5 km of you")
        ball = int(o["ball_id"]); r = self.call("list_dock_ports", ball_id=ball)
        if r.get("code") == "too_far" or (r.get("detail") or {}).get("reason") == "too_far": raise Wait(f"fly to within {NEAR_M} m of {what}, with its joint in front of yours and nothing in between, and press this again")
        if r.get("code"): raise Halt(f"the game does not let you dock to {what}: {str(r.get('message', r))[:200]}")
        lanes = [x for x in r.get("lanes") or [] if x.get("kind") == "connect"]; mark = lambda key, port: next((x.get("mark") for l in lanes for x in l.get(key) or [] if list(x["port"]) == port), "not offered")
        for key, port, whose in (("ship_ports", [ida, ca], "your"), ("target_ports", [idc, cb], "its")):
            if mark(key, port) != "ready": raise Halt(f"{whose} connector for {what} is {mark(key, port)}")
        self.say(f"Docking to {what}: your {secs[ida]['name']} connector {ca}"); r = self.call("dock", ball_id=ball, ship_port=[ida, ca], target_port=[idc, cb])
        if r.get("code"): raise Halt(f"could not start docking: {str(r.get('message', r))[:200]}")
        if list(r.get("ship_port") or [ida, ca]) != [ida, ca] or list(r.get("target_port") or [idc, cb]) != [idc, cb]: self.call("cancel_docking"); raise Halt("the game chose other connectors: not docking")
        try:
            for _ in range(120):
                s = self.call("get_dock_status")
                if s.get("docked"): break
                st = (s.get("approach") or {}).get("state")
                if st in ENDS: raise Halt(f"docking to {what} ended: {ENDS[st]}")
                self.nap(2)
            else: raise Halt(f"docking to {what} ended: {ENDS['timed_out']}")
        except BaseException: self.call("cancel_docking"); raise      # never left flying in on its own
        self.nap = self.home; v = self.read("get_merge_preview", "mergeable")      # from here to the record of it: not half done
        if not v["mergeable"]: raise Halt(f"{what} can't be merged: {v.get('refusal_text') or v.get('refusal') or 'the game gives no reason'}. You are docked to it")
        if v.get("shed_section_ids"): raise Halt(f"merging {what} would leave Sections behind: not doing that. You are docked to it")
        r = self.call("merge_section")
        for _ in range(18):      # the list runs behind after a merge
            secs = self.secs()
            if self.ids(k) <= set(secs) and self.ids(0) <= set(secs): break
            self.nap(5)
        else: raise Halt(f"{what} was not merged: {str(r.get('message', r))[:200]}")
        self.note(secs); self.say(f"MERGED {what}")
        if not any(j["connector"] == ca and j["section_id"] == idc and j["their_connector"] == cb for j in secs[ida]["joints"]): raise Halt(f"{what} is merged, but not at its planned joint. Have a look at it")
        other = next((x for x in self.read("list_nearby", "objects", distance=NEAR_M, skip_category_ids=[25])["objects"] if x.get("type_name") == "Assembly"), None); t = self.turn_of(secs, k, int(other["ball_id"])) if other else None
        if t is None: self.say("I can't tell from here how it is turned: compare it with the Fitting Tool")
        elif t != deg % 360: self.S[k]["turned"] = t; self.save(k); raise Halt(f"{what} is merged, but turned {t}° instead of {deg % 360}°. Detach it in the game, roll your ship by the difference and dock to it again")
        else: self.say("It is turned as planned")
        return sum(not s.get("joined") for s in self.S[1:])
