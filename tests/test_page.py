"""The page's settings outlive the window. Run: py -m unittest tests.test_page"""
import http.server, json, os, re, sys, tempfile, threading, unittest, urllib.request
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(H, d))
import server as ov
UI = {"cl": [["name", True], ["vel", True]], "colw": {"obj": {"name": 154}}, "sort": "vel", "up": False, "odd": "</script>\u2028'\""}


class Page(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.f = os.path.join(t.name, "page.json")
        p = mock.patch.object(ov, "PAGE_FILE", self.f); p.start(); self.addCleanup(p.stop)
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ov.H); threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close); self.addCleanup(self.s.shutdown); self.url = f"http://127.0.0.1:{self.s.server_port}"
    def get(self): return urllib.request.urlopen(self.url + "/page.js", timeout=5).read().decode()
    def save(self, ui, **k): return json.load(urllib.request.urlopen(self.url + "/act", json.dumps(dict({"cmd": "page_save", "ui": ui}, **k)).encode(), timeout=5))

    def test_saved_and_handed_back(self):
        self.assertEqual(self.get(), ""); self.assertEqual(self.save(UI), {"saved": True}); js = self.get()
        self.assertEqual(json.loads(json.loads(js[js.index("', ") + 3:-2])), UI); self.assertNotIn("\u2028", js)

    def test_a_character_switch_does_not_lose_it(self):
        with mock.patch.dict(ov.client, pid=2): self.assertEqual(self.save(UI, **{"for": 1}), {"saved": True})

    def test_rubbish(self):
        self.assertIn("code", self.save([1])); self.assertIn("code", self.save({"x": "a" * 70000})); self.assertFalse(os.path.exists(self.f))
        open(self.f, "w").write("{broken"); self.assertEqual(self.get(), "")

    def test_narrow_windows_never_hide_the_buttons(self):
        """2.7.0 and 2.7.1 hid Go to and Mine on remembered rocks in windows under 820 px."""
        with open(os.path.join(ov.RES, "index.html"), encoding="utf-8") as f: css = f.read().split("</style>")[0]
        bad = [s for sel in re.findall(r"([^{}]+)\{display:none\}", css) for s in sel.split(",") if "#mrows td:nth-child" in s and ":not(.mb)" not in s]
        self.assertEqual(bad, [])

    def test_no_id_is_used_twice(self):
        ids = re.findall(r'\sid="([^"$]+)"', open(os.path.join(ov.RES, "index.html"), encoding="utf-8").read()); self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [])

    def test_the_page_loads_it_first(self):
        h = open(os.path.join(ov.RES, "index.html"), encoding="utf-8").read(); self.assertLess(h.index('src="/page.js"'), h.index("localStorage.getItem('gp-overview')"))


if __name__ == "__main__": unittest.main()
