"""The hub's Ship page over its own web address, with a pretend ship. Run: py -W ignore -m unittest tests.test_ships"""
import json, os, sys, tempfile, threading, time, unittest, urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock
sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
import server as s, engine
from ships import Ships
from test_shipbuild import Game, LINK


class World(Game):
    """The pretend game with the bits only the app asks for."""
    def __init__(g, **k): super().__init__(**k); g.sec[50]["free"] = [1, 3, 4, 5, 6, 7]
    def do_list_sections(g):
        r = super().do_list_sections()
        for x in r["sections"]: x.update(root=x["section_id"] == 50, name=f"Section {x['section_id']}", load_t=100, limit_t=90000, type_name="General")
        return {"interior_modules": 1, "exterior_modules": g.outside(), "exterior_limit": 15, **r}


class ShipsTest(unittest.TestCase):
    def setUp(t):
        t.g = g = World(); t.d = tempfile.mkdtemp()
        keep = dict(s.settings), dict(s.view), dict(s.work)
        for p in (mock.patch.object(s, "DATA", t.d), mock.patch.object(s, "gp", mock.Mock(call=g.call)), mock.patch.object(s.E, "call", g.call), mock.patch.object(s, "save_settings", lambda: None), mock.patch.object(s, "keep_hold", lambda: None),
                  mock.patch.object(s, "who", lambda *a: None), mock.patch.object(s, "log", lambda m: None), mock.patch.object(s, "clients", lambda: []), mock.patch.object(engine.Engine, "wait", lambda e, x: (e.check(), g.nap(x))[0]), mock.patch.object(Ships, "nap", lambda h, x: (s.E.check(), g.nap(x))[0]), mock.patch("time.sleep", lambda x: None)):
            p.start(); t.addCleanup(p.stop)
        s.settings.update(skip=[], ships={}); s.work.update(running=None, loaded=False, last=None); s.E.stop.clear()
        p = mock.patch.object(s, "SHIPS", Ships(s)); p.start(); t.addCleanup(p.stop)
        t.web = ThreadingHTTPServer(("127.0.0.1", 0), s.H); threading.Thread(target=t.web.serve_forever, daemon=True).start(); t.addCleanup(t.web.server_close); t.addCleanup(t.web.shutdown)
        def back():
            for d, k in zip((s.settings, s.view, s.work), keep): d.clear(); d.update(k)
            s.E.REC = {}; s.E.hold = None; s.E.stop.clear()
        t.addCleanup(back)
    def ask(t, path, body=None):
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{t.web.server_port}{path}", data=json.dumps(body).encode() if body is not None else None), timeout=20) as r: return json.loads(r.read())
    def ships(t): return t.ask("/state")["ships"]
    def act(t, cmd, **a): return t.ask("/act", {"cmd": "ship_" + cmd, **a})
    def wait(t):
        e = threading.Event()
        for _ in range(4000):
            if not s.work["running"]: return s.work["last"]
            e.wait(.005)
        raise AssertionError("never ends")
    def do(t, cmd, **a): r = t.act(cmd, **a); t.assertIn("started", r, r); return t.wait()
    def planned(t, **a): r = t.do("plan", fit=LINK, name="My Ship", **a); t.assertNotEqual(r["cls"], "bad", r); return t.ships()["open"]

    def test_from_link_to_own_ship(t):
        t.assertIsNone(t.ships()["open"]); o = t.planned()
        t.assertEqual((o["id"], o["stage"], o["stop"]), ("my-ship", "planned", [])); t.assertEqual(len(o["sections"]), 2); t.assertTrue(o["place"]["on"]); t.assertFalse(getattr(t.g, "made", {}))
        r = t.do("build", id="my-ship"); t.assertIn("still joined", r["text"]); o = t.ships()["open"]
        t.assertEqual(o["stage"], "building"); t.assertTrue(all(x["on"] for x in o["sections"])); t.assertEqual([m["name"] for m in o["modules"] if m["fitted"] < m["n"]], ["Cargo Hold"])
        t.assertEqual(t.act("detach", id="my-ship", sure=True)["code"], "no"); t.assertEqual(t.act("detach", id="my-ship")["code"], "no"); t.assertEqual(len(t.g.sec), 3)       # never without looking first
        t.do("check", id="my-ship"); c = t.ships()["open"]["cut"]; t.assertEqual(c["sections"], 2); t.assertEqual(c["missing"], ["Cargo Hold"]); t.assertFalse(c["no_way"]); t.assertEqual(len(t.g.sec), 3)
        t.assertEqual(t.act("detach", id="my-ship")["code"], "no"); t.do("detach", id="my-ship", sure=True); t.assertEqual(list(t.g.sec), [50]); o = t.ships()["open"]; t.assertEqual(o["stage"], "detached"); t.assertEqual([m["name"] for m in o["modules"] if m["fitted"] < m["n"]], ["Cargo Hold"])
        t.assertIsNone(t.ships()["open"]["cut"]); t.assertEqual(t.act("plan", fit=LINK, name="my ship")["code"], "no")       # its record isn't overwritten
    def test_stop_and_go_on(t):
        t.planned(); real, n = t.g.call, [0]
        def call(cmd, **a):
            r = real(cmd, **a); n[0] += cmd == "deliver_section"
            if n[0] == 1 and cmd == "deliver_section": t.ask("/act", {"cmd": "stop"})
            return r
        s.gp.call = call; r = t.do("build", id="my-ship"); t.assertIn("stopped", r["text"]); t.assertEqual(t.g.made, {98357: 1} if 98357 in t.g.made else {99409: 1})
        s.SHIPS = Ships(s); t.do("build", id="my-ship"); o = t.ships()["open"]; t.assertTrue(all(x["on"] for x in o["sections"])); t.assertEqual(len(t.g.sec), 3); t.assertTrue(all(v == 1 for k, v in t.g.made.items() if k != 95324))
    def test_one_task_at_a_time(t):
        t.planned(); s.work["running"] = "build"; t.assertEqual(t.act("build", id="my-ship")["code"], "busy"); t.assertEqual(t.act("plan", fit=LINK, name="x")["code"], "busy"); s.work["running"] = None
    def test_bad_input(t):
        for f in ("", "hello", "https://example.com/#game=1", "{", "[]", '{"sections":5}', "s1.2"): t.assertEqual(t.act("plan", fit=f, name="a")["code"], "no", f)
        for i in ("../settings", "", None, 5, "nope"):
            for c in ("open", "build", "check", "detach", "finish", "forget", "plan"):
                if c != "plan" or i: t.assertIn(t.act(c, id=i, sure=True).get("code"), ("gone", "no"), (c, i))
        t.assertEqual(t.act("nonsense")["code"], "unknown"); t.assertEqual(t.act("set", holds="can")["code"], "no"); t.assertIsNone(s.work["running"])
    def test_settings_are_used(t):
        t.planned(); t.act("set", holds="none", skip=False); x = t.ships(); t.assertEqual((x["holds"], x["skip"]), ("none", False)); t.act("set", skip=True); t.do("build", id="my-ship"); t.assertNotIn(98308, t.g.made)
    def test_forget_and_names(t):
        t.planned(); t.assertEqual(t.act("forget", id="my-ship")["code"], "no"); t.assertIn("note", t.act("forget", id="my-ship", sure=True)); t.assertEqual(t.ships()["list"], [])
        t.do("plan", fit=LINK, name="Корабль"); t.do("plan", fit=LINK, name=""); L = t.ships()["list"]; t.assertEqual(len(L), 2); t.assertIn("Корабль", [x["name"] for x in L]); t.do("plan", id=L[0]["id"]); t.assertEqual(len(t.ships()["list"]), 2)
    def test_no_material_waits_or_skips(t):
        t.g.cargo = {k: 25 for k in t.g.cargo}; o = t.planned(); t.assertTrue(any(m["short"] for m in o["modules"])); r = t.do("build", id="my-ship"); t.assertTrue(r["text"])
    def test_industry_page_keeps_off(t):
        s.work["running"] = "ship build"; s.SHIPS.E = mock.Mock(skip={12})
        with t.assertRaises(PermissionError): s.HUB.free_hand({"module_id": 11})
        s.HUB.free_hand({"module_id": 12}); s.work["running"] = None
    def test_a_lost_character_is_told(t):
        s.gp.call = lambda cmd, **a: {"code": "offline", "message": "game closed"}; r = t.do("plan", fit=LINK, name="a"); t.assertEqual(r["cls"], "bad"); t.assertEqual(t.ships()["list"], [])
if __name__ == "__main__": unittest.main()
