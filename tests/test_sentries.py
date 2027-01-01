"""Your own sentries: marked on the overview, remembered where they stand. Run: py -m unittest tests.test_sentries"""
import json, os, sys, tempfile, unittest
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(H, d))
import sentries, server as ov
SYS, FAR = 30022166, 30022141
ship = lambda x=0.0, s=SYS: {"position": [x, 0.0, 0.0], "solar_system_id": s}
row = lambda i, d=65790.0, t="Field Sentry": {"ball_id": "92" + str(i), "item_id": i, "type_name": t, "group_name": "Payload", "name": "", "distance": d, "azimuth": 0.0, "elevation": 0.0}
mine = lambda *ids: {"structures": [{"item_id": i, "name": "", "solar_system_id": s, "state": "unspecified", "type_id": 96099, "type_name": "Field Sentry", "is_network_node": False} for i, s in ids]}


class Sentries(unittest.TestCase):
    def setUp(self): self.path = os.path.join(tempfile.mkdtemp(), "sentries.json"); self.b = sentries.Book(self.path); self.n = 0
    def go(self, t, objs, ans, sh=None):
        def ask(): self.n += 1; return ans
        return self.b.observe(1, sh or ship(), objs, t, ask, "T.5XD.M61")

    def test_all_are_listed_and_the_one_here_gets_a_spot(self):
        self.go(0, [row(11), row(99)], mine((11, SYS), (12, SYS), (13, FAR))); r = {x["id"]: x for x in self.b.rows(1, {FAR: "D.TKQ.M11"})}
        self.assertEqual(len(r), 3); self.assertTrue(r["sentry:11"]["live"]); self.assertEqual(len(r["sentry:11"]["pos"]), 3); self.assertIsNone(r["sentry:12"]["pos"]); self.assertEqual(r["sentry:13"]["sys_name"], "D.TKQ.M11")

    def test_only_yours_are_marked(self):
        a, b = row(11), row(99); self.go(0, [a, b], mine((11, SYS))); self.assertTrue(a["own_tribe"] and a["mine"]); self.assertNotIn("own_tribe", b)
        with mock.patch.dict(ov.state, objects=[a, b]):
            self.assertTrue(ov.fire_ball(a["ball_id"])[1]); self.assertFalse(ov.fire_ball(b["ball_id"])[1])

    def test_the_spot_stays_when_you_leave_and_after_a_restart(self):
        self.go(0, [row(11)], mine((11, SYS))); self.b.at_site(1, "Tallyport", 1); self.go(2, [row(11)], mine((11, SYS))); self.go(20, [], mine((11, SYS)), ship(5e9))
        for b in (self.b, sentries.Book(self.path)):
            b.observe(1, ship(5e9), [], 200, lambda: mine((11, SYS))); r = b.rows(1)[0]; self.assertEqual((r["live"], r["site"]), (False, "Tallyport")); self.assertIsNotNone(r["pos"])

    def test_picked_up_is_gone_soon(self):
        self.go(0, [row(11)], mine((11, SYS))); self.go(3, [], mine()); self.go(9, [], mine()); self.assertEqual(self.b.rows(1), [])

    def test_a_new_one_shows_soon(self):
        self.go(0, [], mine()); self.go(5, [row(11)], mine((11, SYS))); self.go(9, [row(11)], mine((11, SYS))); self.assertTrue(self.b.rows(1)[0]["live"])

    def test_asked_seldom(self):
        for t in range(300): self.go(t, [row(11), row(99)], mine((11, SYS)))
        self.assertLessEqual(self.n, 6)

    def test_no_answer_changes_nothing(self):
        self.go(0, [row(11)], mine((11, SYS))); self.go(70, [row(11)], {"code": "timeout"}); self.assertEqual(len(self.b.rows(1)), 1)

    def test_moved_to_another_system(self):
        self.go(0, [row(11)], mine((11, SYS))); self.go(70, [], mine((11, FAR)), ship(0, FAR)); self.assertIsNone(self.b.rows(1)[0]["pos"])

    def test_go_to_and_unknown_spots(self):
        self.go(0, [row(11)], mine((11, SYS), (12, SYS))); q = lambda c, i: ov.rmem_cmd("rmem_" + c, {"id": f"sentry:{i}"})
        with mock.patch.object(ov, "my_sentries", self.b), mock.patch.dict(ov.client, pid=1), mock.patch.dict(ov.state, ship=ship()), mock.patch.object(ov, "point_at", lambda b, p: {"at": p}):
            self.assertEqual(len(q("point", 11)["at"]), 3); self.assertEqual(q("goto", 12)["code"], "gone"); self.assertEqual(q("forget", 11)["code"], "not_allowed")
            self.assertEqual(len(ov.sentry_rows()["rows"]), 2)

    def test_the_page_gets_its_data(self):
        """TEST72 opened with a dead overview: one known system name was enough to break everything the page asks for."""
        import http.server, threading, urllib.request
        self.go(0, [row(11)], mine((11, SYS), (13, FAR))); s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ov.H); threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(ov, "my_sentries", self.b), mock.patch.dict(ov.client, pid=1), mock.patch.dict(ov.sys_names, {SYS: "T.5XD.M61", FAR: "D.TKQ.M11"}), mock.patch.object(ov, "load_hostiles", lambda: None), \
                    mock.patch.object(ov, "clients", lambda: []), mock.patch.object(ov.tribe_places, "start", lambda: None), mock.patch.object(ov, "gp", mock.Mock(call=lambda *a, **k: {})):
                d = json.load(urllib.request.urlopen(f"http://127.0.0.1:{s.server_address[1]}/state", timeout=10))
        finally: s.shutdown(); s.server_close()
        self.assertEqual([r["sys_name"] for r in d["sentries"]["rows"]], ["T.5XD.M61", "D.TKQ.M11"])


if __name__ == "__main__": unittest.main()
