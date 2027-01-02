"""The Suite must start everything Craft runs beside its page (TEST98 didn't: the Shipyard's list stayed empty). Run: py -m unittest tests.test_background"""
import os, re, unittest
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); read = lambda *p: open(os.path.join(HERE, *p), encoding="utf-8").read()


class Background(unittest.TestCase):
    def test_one_list_for_both(self):
        craft, suite = read("craft", "server.py"), read("suite.py")
        loops = re.search(r"for fn in \(([^)]*)\)", craft).group(1); self.assertIn("needs_loop", loops); self.assertIn("can_loop", loops); self.assertIn("idle_poll", loops)
        self.assertIn("cr.background()", suite); self.assertIn("    background()", craft); self.assertNotRegex(suite, r"target=cr\.")


if __name__ == "__main__": unittest.main()
