"""The shared enemy list only comes over a safe line, and the tribe key is not kept as plain text. Run: py -m unittest tests.test_lists"""
import http.server, json, os, sys, tempfile, threading, unittest
from unittest import mock
H = os.path.dirname(os.path.abspath(__file__))
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(H, d))
import server as ov, places as pl
KEY = "tribe-key-0123456789"


class Lists(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = t.name
        for p in (mock.patch.object(ov, "SHARED_URL_FILE", os.path.join(t.name, "url.txt")), mock.patch.dict(ov.shared, url="", names=[], status="", thread=True)):
            p.start(); self.addCleanup(p.stop)

    def site(self):
        class S(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                to = {"/away": "http://example.invalid/x", "/near": "/list"}.get(self.path)
                self.send_response(302 if to else 200)
                if to: self.send_header("Location", to)
                self.end_headers()
                if not to: self.wfile.write(b"Raider Joe\n")
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), S); threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown); return f"http://127.0.0.1:{s.server_port}"

    def test_open_addresses_are_refused(self):
        for u in ("http://example.com/e.txt", "http://127.0.0.1.evil.example/", "http://localhost@evil.example/", "file:///c:/x", "https://", "ftp://a/b"):
            self.assertEqual(ov.set_shared_url(u).get("code"), "bad_url", u)
        self.assertFalse(os.path.exists(ov.SHARED_URL_FILE))

    def test_list_is_still_read_and_redirects_stay_safe(self):
        s = self.site(); ov.set_shared_url(s + "/near"); self.assertEqual(ov.shared["names"], ["Raider Joe"])
        ov.set_shared_url(s + "/away"); self.assertIn("could not read", ov.shared["status"]); self.assertEqual(ov.shared["names"], ["Raider Joe"])   # the last good list stays

    def test_an_old_http_address_is_read_over_https(self):
        for saved, used in (("http://example.com/e.txt", "https://example.com/e.txt"), ("https://a.example/e", "https://a.example/e"), ("http://localhost:1/e", "http://localhost:1/e")):
            with open(ov.SHARED_URL_FILE, "w") as f: f.write(saved)
            ov.shared["thread"] = False
            with mock.patch.object(ov, "shared_loop"): ov.start_shared()
            self.assertEqual(ov.shared["url"], used)

    def test_plain_key_is_locked_and_still_works(self):
        p = os.path.join(self.d, "sync.json")
        with open(p, "w") as f: json.dump({"url": "https://a.example/places.txt", "key": KEY}, f)
        for _ in range(2):                                      # the old file, then the locked one
            t = pl.Tribe(p); self.assertEqual((t.url, t.key), ("https://a.example/places.txt", KEY))
            with open(p) as f: self.assertNotIn(KEY, f.read())

    def test_new_key_is_locked_and_forgotten(self):
        p = os.path.join(self.d, "sync.json"); t = pl.Tribe(p)
        with mock.patch.object(t, "start"), mock.patch.object(t, "fetch"):
            t.set("https://a.example/p", KEY); self.assertNotIn(KEY, open(p).read()); self.assertEqual(pl.Tribe(p).key, KEY)
            self.assertEqual(t.set("http://a.example/p", KEY)["code"], "bad_url"); t.set("", ""); self.assertEqual(pl.Tribe(p).key, "")

    def test_a_key_that_cannot_be_locked_is_not_lost(self):
        p = os.path.join(self.d, "sync.json")
        with open(p, "w") as f: json.dump({"url": "https://a.example/p", "key": KEY}, f)
        with mock.patch.object(pl, "dpapi", side_effect=OSError): self.assertEqual(pl.Tribe(p).key, KEY)
        self.assertEqual(pl.Tribe(p).key, KEY)


if __name__ == "__main__": unittest.main()
