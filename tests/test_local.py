"""Other web pages open in a browser can't press the app's buttons. Run: py -m unittest tests.test_local"""
import http.client, json, os, sys, tempfile, threading, unittest
from http.server import ThreadingHTTPServer
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(H, ".."))
DATA = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
with mock.patch.dict(os.environ, GHOST_SUITE_DATA=DATA.name):
    import suite                                         # the pages as the Suite really serves them, both apps


class Local(unittest.TestCase):
    def setUp(self):
        self.ports = []
        for h in (suite.ov.H, suite.cr.H):
            s = ThreadingHTTPServer(("127.0.0.1", 0), h); threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown); self.ports.append(s.server_port)

    def ask(self, port, method="POST", path="/act", cmd="nothing_such", **headers):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10); self.addCleanup(c.close)
        c.request(method, path, json.dumps({"cmd": cmd}) if method == "POST" else None, headers)
        try: r = c.getresponse(); return r.status, r.read(), r.headers
        except ConnectionError: return 403, b"", {}          # refused before the rest was read: Windows may drop the line before the answer is through

    def test_other_pages_are_refused(self):
        for p in self.ports:
            for h in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:1"},
                      {"Origin": f"https://127.0.0.1:{p}"}, {"Host": f"evil.example:{p}", "Origin": f"http://evil.example:{p}"}, {"Host": f"evil.example:{p}"}):
                self.assertEqual(self.ask(p, **h)[0], 403, h)
                self.assertEqual(self.ask(p, "GET", "/", **h)[0], 403, h)

    def test_nothing_runs(self):
        """Stop, Cease fire and the Suite's own commands, which are answered before the overview sees them."""
        with mock.patch.object(suite.ov, "stop_travel") as stop, mock.patch.object(suite, "open_craft") as craft, mock.patch.object(suite, "craft_mine") as mine, \
             mock.patch.object(suite.cr.HUB, "act") as hub:
            for p in self.ports:
                for cmd in ("stop_travel", "cease", "suite_craft", "suite_mine", "hub_refuel"):
                    self.assertEqual(self.ask(p, cmd=cmd, Origin="http://evil.example", **{"Content-Type": "text/plain"})[0], 403)
        for m in (stop, craft, mine, hub): m.assert_not_called()

    def test_own_windows_and_programs_still_work(self):
        for p in self.ports:
            for h in ({}, {"Origin": f"http://127.0.0.1:{p}"}, {"Host": f"localhost:{p}", "Origin": f"http://localhost:{p}"}):
                self.assertNotEqual(self.ask(p, **h)[0], 403, h)
            code, _, h = self.ask(p, "GET", "/"); self.assertEqual(code, 200); self.assertIn("frame-ancestors", h["Content-Security-Policy"])
        with mock.patch.object(suite, "open_craft") as craft:
            self.ask(self.ports[0], cmd="suite_craft", Origin=f"http://127.0.0.1:{self.ports[0]}"); craft.assert_called_once()


if __name__ == "__main__": unittest.main()
