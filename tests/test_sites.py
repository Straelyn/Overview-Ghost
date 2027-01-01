"""The Sites tab and the speed columns. Run: py -m unittest tests.test_sites"""
import http.server, json, math, os, sys, threading, time, unittest, urllib.request
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(H, d))
import motion, sites, server as ov
SYS = 30022166
T = lambda i, n, d=1e12, k="site": {"target_id": i, "name": n, "distance": d, "kind": k}
LIST = [T(901418631, "Vestiges", 3e12), T(901418641, "Drifting Annex", 7e11), T(42352572, "S1P1"), T(48587652, "S1P1M4"), T(412352572, "S1P1L1"), T(60003350, "N.L6C.P41"), T(40141045, "T.5XD.M61 - S3"), T(30001175, "Far", None, "system")]
MAP = {"body": [{"caption": "Status", "text": "RESOLVED (Unvisited)"}, {"caption": "Local Temperature", "text": "1,028 K"}, {"caption": "Classification", "text": "RUINS"}]}


class Sites(unittest.TestCase):
    def test_kinds(self):
        r = {x["name"]: x["kind"] for x in sites.read(lambda c, **k: {"targets": LIST})}
        self.assertEqual(r, {"Vestiges": "Site", "Drifting Annex": "Site", "S1P1": "Planet", "S1P1M4": "Moon", "S1P1L1": "Lagrange point", "N.L6C.P41": "Stargate"})

    def test_all_pages_and_nearest_first(self):
        rows = [T(900000001 + i, f"Site {i}", 1000 - i) for i in range(130)]
        got = sites.read(lambda c, offset=0: {"targets": rows[offset:offset + 60], "truncated": offset + 60 < 130})
        self.assertEqual(len(got), 130); self.assertEqual(got[0]["d"], 871)

    def test_no_answer(self): self.assertIsNone(sites.read(lambda c, **k: {"code": "timeout"}))

    def test_facts(self):
        self.assertEqual(sites.facts(MAP), {"cls": "Ruins", "temp": 1028.0, "visited": False})
        self.assertIs(sites.facts({"body": [{"caption": "Status", "text": "VISITED"}]})["visited"], True); self.assertEqual(sites.facts({}), {"cls": "", "temp": None, "visited": None})


class Server(unittest.TestCase):
    def setUp(self):
        self.calls = []; me = [0.0, 0.0, 0.0]
        def call(c, **k):
            self.calls.append(c)
            return {"list_cast_targets": {"targets": LIST}, "get_map_info": MAP, "get_ship_state": {"position": me}, "get_direction": {"direction": [1, 0, 0], "distance": 3e12, "centre_distance": 3e12}}.get(c, {})
        fresh = {"pid": None, "sys": None, "pos": None, "t": 0.0, "tried": 0.0, "rows": [], "facts": {}, "busy": False, "open": 0.0, "error": ""}
        for p in (mock.patch.object(ov, "gp", mock.Mock(call=call)), mock.patch.object(ov, "on_own_client", lambda f: f), mock.patch.dict(ov.client, pid=1), mock.patch.dict(ov.site_list, fresh),
                  mock.patch.dict(ov.state, ship={"position": me, "solar_system_id": SYS, "in_space": True}), mock.patch.object(ov.time, "sleep", lambda s: None)):
            p.start(); self.addCleanup(p.stop)
    def settle(self, is_open=True):
        ov.sites_view(is_open)
        for _ in range(10 ** 6):
            if not ov.site_list["busy"]: break
        return ov.sites_view(False)

    def test_open_tab_gets_sites_with_facts(self):
        v = self.settle(); r = {x["name"]: x for x in v["rows"]}; self.assertTrue(v["read"]); self.assertEqual((r["Vestiges"]["cls"], r["Vestiges"]["temp"]), ("Ruins", 1028.0)); self.assertNotIn("cls", r["S1P1"])

    def test_closed_tab_reads_once_and_no_facts(self):
        self.settle(False); self.settle(False); self.assertEqual(self.calls.count("list_cast_targets"), 1); self.assertNotIn("get_map_info", self.calls)

    def test_other_system_hides_the_old_list(self):
        self.settle()
        with mock.patch.dict(ov.state, ship={"position": [0, 0, 0], "solar_system_id": 5, "in_space": True}), mock.patch.dict(ov.site_list, busy=True): self.assertEqual(ov.sites_view(True)["rows"], [])

    def test_cast_goes_at_the_site_itself(self):
        self.settle(); got = []; done = threading.Event()
        with mock.patch.object(ov, "cast_to", lambda p: (got.append(p), done.set(), "")[2]), mock.patch.object(ov, "jlog", lambda t: None):
            self.assertEqual(ov.rmem_cmd("rmem_goto", {"id": "site:901418631"}), {"started": True}); done.wait(3)
        self.assertEqual(ov.cast_aim(got[0], [0, 0, 0]), {"target_id": 901418631})

    def test_not_listed(self):
        self.settle(); self.assertEqual(ov.rmem_cmd("rmem_goto", {"id": "site:5"})["code"], "gone"); self.assertEqual(ov.rmem_cmd("rmem_forget", {"id": "site:901418631"})["code"], "not_allowed")


class Speeds(unittest.TestCase):
    def fly(self, pos, me=lambda t: [0.0, 0.0, 0.0], vel=(0, 0, 0), group="Modular", n=6, at=(1.7e11, 4.3e11, 5.9e11), t0=1798834000.123):
        m = motion.Motion()
        for k in range(n):
            t = 2.0 * k + 0.1234567 * math.sin(7 * k); a, p = me(t), pos(t); r = [p[i] - a[i] for i in range(3)]; d = math.hypot(*r)
            o = {"ball_id": 1, "distance": d, "group_name": group, "azimuth": round(math.degrees(math.atan2(r[2], r[0])), 1), "elevation": round(math.degrees(math.asin(r[1] / d)), 1)}
            m.observe(1, [a[i] + at[i] for i in range(3)], vel, [o], t0 + t)
        return o

    def test_a_ship_crossing(self):
        o = self.fly(lambda t: [10000.0, 0.0, 300.0 * t]); self.assertAlmostEqual(o["vel"], 300, delta=12); self.assertAlmostEqual(o["ang"], o["trans"] / o["distance"], places=4)
        self.assertGreater(o["trans"], 250)

    def test_you_fly_past_a_still_thing(self):
        o = self.fly(lambda t: [0.0, 0.0, 8000.0], lambda t: [200.0 * t - 2000, 0.0, 0.0], (200, 0, 0)); self.assertEqual(o["vel"], 0); self.assertAlmostEqual(o["trans"], 200, delta=2)

    def test_parked_beside_a_can(self):
        """In the real game this read 17,687 m/s: a system's coordinates are so big that the fit drowned in rounding."""
        for n in range(3, 9):
            o = self.fly(lambda t: [18.0, -6.0, 5.0], n=n); self.assertEqual((o["vel"], o["trans"], o["ang"]), (0, 0, 0))

    def test_far_and_slow_stays_blank(self): self.assertNotIn("vel", self.fly(lambda t: [2e6, 0.0, 10.0 * t]))
    def test_gates_need_no_readings(self): self.assertEqual(self.fly(lambda t: [1e12, 0.0, 0.0], group="Stargate", n=1)["vel"], 0)
    def test_too_few_readings(self): self.assertNotIn("vel", self.fly(lambda t: [9000.0, 0.0, 0.0], n=2))


if __name__ == "__main__": unittest.main()
