"""You can type how many to craft. The typing itself is checked in a browser; this keeps the pieces in place.
Run: py -m unittest tests.test_amounts"""
import os, re, sys, unittest
H = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(H, "..", "craft", "index.html"), encoding="utf-8") as f: PAGE = f.read()


class Amounts(unittest.TestCase):
    def test_every_amount_is_a_box(self):
        for title in ("Type how many runs to make", "Type how many you want", "Type how many kg to make"): self.assertIn(title, PAGE)
        self.assertNotIn('<span class="qty" title="Runs">', PAGE)

    def test_a_total_is_rounded_up_to_full_runs(self): self.assertIn("Math.ceil(v / (t.per || 1) - 1e-9)", PAGE)

    def test_build_waits_for_the_amount_but_stop_never_does(self):
        waits = re.search(r"if \(saving && \[([^\]]*)\]", PAGE).group(1); self.assertIn("'build'", waits); self.assertNotIn("stop", waits)


if __name__ == "__main__": unittest.main()
