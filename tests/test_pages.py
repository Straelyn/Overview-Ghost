"""The scripts of both pages must be valid: one wrong quote leaves a window stuck on "starting..." (TEST98 and TEST99). Needs node. Run: py -m unittest tests.test_pages"""
import os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is not installed")
class Pages(unittest.TestCase):
    def check(self, *path): self.valid(open(os.path.join(HERE, *path), encoding="utf-8").read(), path)
    def valid(self, s, path):
        got = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", s, re.S); self.assertTrue(got, path)
        for js in got:
            with tempfile.TemporaryDirectory() as d:
                f = os.path.join(d, "page.js"); open(f, "w", encoding="utf-8").write(js)
                r = subprocess.run([NODE, "--check", f], capture_output=True, text=True, encoding="utf-8"); self.assertEqual(r.returncode, 0, f"{path}: {r.stderr[:600]}")
    def test_hub(self): self.check("craft", "index.html")
    def test_overview(self): self.check("overview", "index.html")
    def test_suite_additions(self):
        for f in ("suite.py", "saints.py"):      # what they add to the pages: the blocks that start on a line of their own
            s = open(os.path.join(HERE, f), encoding="utf-8").read(); self.valid("".join(m.group(0) for m in re.finditer(r"^<script>\n.*?</script>", s, re.S | re.M)), f)


if __name__ == "__main__": unittest.main()
