"""The link to The Saints' site with a made-up game and site. Run from suite: py -m unittest tests.test_saints"""
import base64, json, os, sys, tempfile, threading, time, types, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.join(sys.path[0], 'overview'))
import rocks, saints, saints_link


class Slot:
    def __init__(self, **d): self.by = {1: d}
    def __getitem__(self, k): return self.by[1][k]
    def __setitem__(self, k, v): self.by[1][k] = v


def key(app="test", days=9):
    b = base64.urlsafe_b64encode(json.dumps({"k": "app", "a": app, "exp": (time.time() + days * 86400) * 1000, "p": 7}).encode()).decode().rstrip("=")
    return b + "." + "x" * 30


class Site(BaseHTTPRequestHandler):
    got = []
    def log_message(self, *a): pass
    def answer(self):
        n = int(self.headers.get("Content-Length") or 0); Site.got.append((self.path, json.loads(self.rfile.read(n) or b"null"), self.headers.get("Authorization")))
        b = json.dumps({"ok": True, "saved": [], "rev": 1, "cart": None}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    do_GET = do_POST = answer


class Game:
    asked = None
    def __init__(self): self.asked = []
    def call(self, c, **a):
        self.asked.append(c)
        return {"get_character_sheet": {"character_id": 7}, "get_ship_state": {"solar_system_id": 30000001, "ship_item_id": 5, "type_id": 9, "ship_name": "S"},
                "list_known_systems": {"systems": [], "total_matching": 0, "here": {"id": 30000001, "name": "A.BCD.EFG"}},
                "get_system_map": {"composition": [{"category": "Metallic", "fraction": 1}]}, "list_cargo": {"items": [{"type_id": 3, "quantity": 2}]}}.get(c, {})


def reading(share, ore):
    return {"analyzed_share": share, "analyzed": 900, "solid": 1200, "snr": 5, "materials": [{"type_name": ore, "share": .9, "variant": {"variant_id": ore + "-210", "bands": []}}, {"type_name": "Ochre", "share": .1, "variant": None}]}


READS = {"get_character_sheet", "get_ship_state", "get_route", "list_cargo", "list_sections", "list_modules", "list_my_structures", "list_known_systems", "get_system_map", "get_map_info", "list_nearby", "list_cast_targets", "get_direction"}


class Saints(unittest.TestCase):
    def setUp(self):
        Site.got = []; self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Site); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.g = Game(); self.dir = tempfile.TemporaryDirectory()
        self.ov = types.SimpleNamespace(DATA=self.dir.name, main_gp=self.g, client={"pid": 1}, clients=lambda: [{"pid": 1, "name": "P"}], _pid_alive=lambda p: True, _tls=threading.local(),
                                        rk=rocks, ROCK_PIECES_M=3000, rock_memory=types.SimpleNamespace(scanned=lambda b, r: None, lock=threading.RLock(), all={}, live={}),
                                        gtfo=Slot(running=False), fire=Slot(on=False), job=Slot(running=False), mining=Slot(on=False), cut=Slot(on=False), mine_log=types.SimpleNamespace(add=lambda r: None), hand_mining=types.SimpleNamespace(status=lambda: ""), rock_site={})
        for k, v in (("PAUSE_S", 0), ("REST_S", .02)):
            p = mock.patch.object(saints, k, v); p.start(); self.addCleanup(p.stop)
        self.s = saints.Saints(self.ov, site=f"http://127.0.0.1:{self.srv.server_port}")

    def tearDown(self): self.srv.shutdown(); self.srv.server_close(); self.dir.cleanup()

    def test_nothing_without_a_key_or_switched_off(self):
        self.s.link.once(); self.ov.mine_log.add({"t": 1}); self.assertEqual((self.g.asked, Site.got), ([], []))
        self.assertEqual(self.s.link.set_key("nonsense")["code"], "bad_key")
        self.s.link.set_key(key()); self.s.link.switch(False); self.s.link.once(); self.assertEqual((self.g.asked, Site.got), ([], []))

    def test_a_round(self):
        self.assertNotIn("code", self.s.link.set_key(key())); self.s.link.once()
        self.assertEqual(self.s.link.said, "up to date"); self.assertLessEqual(set(self.g.asked), READS)
        self.assertTrue({"/api/rocks", "/api/records"} <= {p for p, _, _ in Site.got}, Site.got)
        self.assertNotIn(b"xxxxx", __import__("pathlib").Path(self.dir.name, "saints-key.dat").read_bytes()); self.assertNotIn("key", self.s.link.info())

    def test_waits_while_the_ship_works_then_goes_on(self):
        for slot, k in ((self.ov.job, "running"), (self.ov.mining, "on"), (self.ov.cut, "on")):
            self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}; self.g.asked.clear(); Site.got.clear(); slot[k] = True
            t = threading.Thread(target=self.s.link.once, daemon=True); t.start(); time.sleep(.2)
            self.assertEqual((self.g.asked, Site.got), ([], [])); self.assertIn("waiting for", self.s.link.said)
            slot[k] = False; t.join(8); self.assertFalse(t.is_alive()); self.assertEqual(self.s.link.said, "up to date"); self.assertTrue(Site.got)

    def test_fire_and_gtfo_end_the_round(self):
        for slot, k in ((self.ov.gtfo, "running"), (self.ov.fire, "on")):
            self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}; self.g.asked.clear(); self.ov.job["running"] = True
            t = threading.Thread(target=self.s.link.once, daemon=True); t.start(); time.sleep(.1); slot[k] = True; t.join(5)
            self.assertFalse(t.is_alive()); self.assertEqual(self.g.asked, []); slot[k] = False; self.ov.job["running"] = False

    def test_switching_off_ends_a_waiting_round(self):
        self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}; self.ov.job["running"] = True
        t = threading.Thread(target=self.s.link.once, daemon=True); t.start(); time.sleep(.1); self.s.link.switch(False); t.join(5); self.assertFalse(t.is_alive()); self.assertEqual(Site.got, [])

    def rock(self, ball, name="Shocked Mire", x=0, share=.3, ore="Greenstone"):
        i = f"rock{ball}"; m = self.ov.rock_memory
        m.all[i] = {"id": i, "kind": "rock", "name": name, "sys": 30000001, "pos": [x, 0, 0], "first": int(ball)}; m.live[ball] = i
        m.scanned(ball, reading(share, ore))

    def test_sends_analyzer_scans_when_they_stop_growing(self):
        self.rock("1"); self.assertEqual(self.s.link.mem["scans"], {})      # no key: nothing kept
        now = [time.time()]; self.s.link.clock = lambda: now[0]; self.s.link.set_key(key()); scans = lambda: [b for p, b, _ in Site.got if p == "/api/scans"]
        self.rock("1", share=.2); self.rock("2", x=900, share=.4); self.rock("3", name="Grist", x=1500, share=.02); self.g.asked.clear()
        self.assertEqual(self.g.asked, []); self.s.link.once(); self.assertEqual(scans(), [])                     # just scanned: it may still grow
        now[0] += 200; self.s.link.once(); got = scans(); self.assertEqual(len(got), 1); b = got[0]                 # two pieces are one rock, 2% says too little
        self.assertEqual((b["name"], b["pieces"], b["system_id"], b["mix"][0]["name"]), ("Shocked Mire", 2, 30000001, "Greenstone")); self.assertFalse({"by", "system", "pos"} & set(b))
        now[0] += 200; self.s.link.once(); self.assertEqual(len(scans()), 1)                                       # not twice
        self.rock("1", share=.9); now[0] += 200; self.s.link.once(); self.assertEqual([x["id"] for x in scans()], [b["id"]] * 2)      # more analyzed: the same rock again
        if os.environ.get("SAINTS_SAMPLE"): json.dump(scans(), open(os.environ["SAINTS_SAMPLE"], "w"))

    def test_send_rock_scan_button(self):
        site = self.ov.rock_site; m = self.ov.rock_memory; self.assertIn("Connect first", site["why_not"]())
        i = "rock1"; m.all[i] = {"id": i, "kind": "rock", "name": "Grist", "sys": 30000001, "pos": [0, 0, 0], "first": 1}; m.live["1"] = i
        r = reading(.02, "Greenstone"); s = rocks.summary("Grist", [r], "", "A.BCD.EFG"); send = lambda ball="1": site["send"](ball, r, 30000001, s)
        self.assertFalse(send()[0]); self.assertEqual(Site.got, []); self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}; self.assertEqual(site["why_not"](), "")
        ok, said = send(); self.assertEqual(ok, "test"); self.assertIn("didn't store", said); got = [b for p, b, _ in Site.got if p == "/api/scans"]; self.assertEqual((len(got), got[0]["analyzed"], got[0]["name"]), (1, .02, "Grist"))
        self.assertFalse({"by", "system", "pos"} & set(got[0])); self.rock("1", name="Grist", share=.3); auto = self.s.link.mem["scans"]; self.assertEqual(list(auto), [got[0]["id"]])      # the same rock when more goes by itself
        self.assertIn("doesn't know", send("9")[1])
        with mock.patch.object(Site, "do_POST", lambda h: h.send_error(429)): self.assertEqual(send(), (False, "the site takes no more scans today"))
        self.s.link.switch(False); self.assertIn("off", send()[1])
        if os.environ.get("SAINTS_SAMPLE"): json.dump(got, open(os.environ["SAINTS_SAMPLE"], "w"))

    def test_what_you_do_by_hand_goes_too(self):
        now = [time.time()]; self.s.link.clock = lambda: now[0]; self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}
        self.ov.mine_log.add({"t": now[0] - 200, "rock": "Deep Pitch", "secs": 120, "ore": {"Bitumen": {"n": 60, "m3": 60}}, "beams": [[0, True, False]] * 2, "lasers": 2, "by_hand": True})
        self.ov.hand_mining.status = lambda: "Grist: 5 Floe"; self.rock("1", name="Grist", share=.03); self.assertEqual(self.s.by_hand(), "Mining by hand, Grist: 5 Floe · Grist 3.0% analyzed, sent from 5%")
        self.rock("1", name="Grist", share=.3); self.assertNotIn("sent from", self.s.by_hand()); now[0] += 200; self.s.link.once()
        run = next(b for p, b, _ in Site.got if p == "/api/quarry")["runs"][0]; self.assertEqual((run["rock"], run["ores"], run["cuts"], run["minutes"]), ("Deep Pitch", {"Bitumen": 60}, 2, 2.0))
        self.assertEqual(len([1 for p, _, _ in Site.got if p == "/api/scans"]), 1)

    def test_cargo_never_goes_under_the_ship_you_left(self):      # The Saints' report on TEST35
        self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}; call, ship = self.g.call, [5]
        def c(cmd, **a):
            r = call(cmd, **a)
            if cmd == "get_ship_state": r = dict(r, ship_item_id=ship[0])
            if cmd == "list_cargo": ship[0] = 6                      # changed ships while the hold was read
            return r
        self.g.call = c; self.s.link.once(); mine = lambda: [r["body"]["thing"] for p, b, _ in Site.got if p == "/api/records" for r in b["put"] if r["kind"] == "stock"]
        self.assertEqual(mine(), []); self.s.link.once(); self.assertEqual(mine(), ["6"])

    def space(self, pos, far, close=None, lay=(900000001, 900000002)):
        """Puts the ship at pos: far = what the cast list shows {site: m}, close = {site: m} for get_direction."""
        call = Game.call
        def c(cmd, **a):
            r = call(self.g, cmd, **a)
            if cmd == "get_ship_state": r = dict(r, in_space=True, position=pos)
            if cmd == "get_map_info": r = {"celestials": [{"item_id": i, "kind": "site", "name": n} for i, n in zip(lay, ("Ruins", "Crossing"))]}
            if cmd == "list_cast_targets": r = {"count": len(far), "targets": [{"target_id": i, "kind": "site", "name": "x", "distance": d} for i, d in far.items()][a.get("offset", 0):][:60]}
            if cmd == "get_direction": r = {"centre_distance": close[a["ball_id"]]} if a["ball_id"] in (close or {}) else {"code": "unknown_object"}
            return r
        self.g.call = c

    def test_a_scan_names_its_site_only_when_sure(self):
        A, B = 900000001, 900000002; now = [time.time()]; self.s.link.clock = lambda: now[0]; self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}
        def round_(): now[0] += 200; self.s.link.once(); self.assertEqual(self.s.link.said, "up to date")
        def sent(ball): Site.got.clear(); self.rock(ball, name="Grist", x=int(ball) * 9000); round_(); round_(); return [b.get("site") for p, b, _ in Site.got if p == "/api/scans"]
        self.space([0, 0, 0], {A: 3e5, B: 5e9}); round_(); self.assertEqual(sent("1"), [{"name": "Ruins", "n": 0}])          # in the list, 300 km away
        self.space([0, 9e4, 0], {B: 5e9}, {A: 4e3}); round_(); self.assertEqual(sent("2"), [{"name": "Ruins", "n": 0}])        # nearer than 10 km: missing from the list, the game confirms it
        self.space([9e9, 0, 0], {A: 5e9, B: 5e9}); round_(); self.assertEqual(sent("3"), [None])                             # empty space
        self.space([9.1e9, 0, 0], {B: 5e9}, {A: 5e9}); round_(); self.assertEqual(sent("4"), [None])                         # missing but far away
        self.space([9.2e9, 0, 0], {A: 5e9, B: 5e9}); round_(); self.space([9.3e9, 0, 0], {B: 5e9}); round_(); self.assertEqual(sent("5"), [None])      # the site is gone from the game

    def test_moving_away_before_the_next_look_gives_no_site(self):
        A, B = 900000001, 900000002; now = [time.time()]; self.s.link.clock = lambda: now[0]; self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}
        self.space([0, 0, 0], {A: 3e5, B: 5e9}); now[0] += 200; self.s.link.once(); now[0] += 10; self.rock("1", name="Grist"); self.space([5e9, 0, 0], {A: 5e9, B: 3e5}); now[0] += 200; self.s.link.once(); now[0] += 200; self.s.link.once()
        self.assertEqual([b.get("site") for p, b, _ in Site.got if p == "/api/scans"], [None])

    def test_the_button_scan_gets_its_site_later(self):
        A, B = 900000001, 900000002; now = [time.time()]; self.s.link.clock = lambda: now[0]; self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}
        self.space([0, 0, 0], {A: 3e5, B: 5e9}); now[0] += 200; self.s.link.once(); m = self.ov.rock_memory; m.all["rock1"] = {"id": "rock1", "kind": "rock", "name": "Grist", "sys": 30000001, "pos": [0, 0, 0], "first": 1}; m.live["1"] = "rock1"
        r = reading(.3, "Greenstone"); self.assertEqual(self.ov.rock_site["send"]("1", r, 30000001, rocks.summary("Grist", [r], "", "A.BCD.EFG"))[0], "test"); m.scanned("1", r)
        for _ in range(4): now[0] += 200; self.s.link.once()
        got = [b for p, b, _ in Site.got if p == "/api/scans"]; self.assertEqual([b.get("site") for b in got], [None, {"name": "Ruins", "n": 0}]); self.assertEqual(got[0]["id"], got[1]["id"])

    def test_staying_put_asks_the_cast_list_once(self):
        now = [time.time()]; self.s.link.clock = lambda: now[0]; self.s.link.set_key(key()); self.s.known = {(1, "P"): 7}; self.space([0, 0, 0], {900000001: 3e5, 900000002: 5e9})
        for _ in range(5): now[0] += 60; self.s.link.once()
        self.assertEqual(self.g.asked.count("list_cast_targets"), 1)

    def test_only_this_window_may_press(self):
        self.assertEqual(self.s.act({"cmd": "saints_switch", "on": True}, {"Origin": "http://evil.example", "Host": "127.0.0.1:8767"})["code"], "not_allowed")
        self.assertNotIn("code", self.s.act({"cmd": "saints_switch", "on": False}, {"Origin": "http://127.0.0.1:8767", "Host": "127.0.0.1:8767"}))


if __name__ == "__main__":
    unittest.main()
