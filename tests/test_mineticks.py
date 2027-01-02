"""The mining ticker. No game is called. Run: py -m unittest tests.test_mineticks"""
import os, sys, tempfile, time, unittest
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "mineticks.py"))))
import damage, mineticks as mt
LINE = "[ 2026.12.19 12:41:55 ] (mining) <color=0x77ffffff>You mined <font size=12><color=0xffaaaa00>{}<color=0x77ffffff><font size=10> units of <color=0xffffffff><font size=12>{}<color=0x77ffffff><font size=10>\n"
P = lambda b, ore="Bloom", d=500: {"ball_id": b, "type_name": ore, "distance": d}


class Ticks(unittest.TestCase):
    def rows(t, v): return [(r["how"], r["ore"], r["n"]) for r in v["rows"]]

    def test_the_games_own_line(t):
        m = damage.parse_mined(LINE.format(3, "Crude - Old/Fine")); t.assertEqual((m["ore"], m["n"]), ("Crude - Old/Fine", 3)); t.assertEqual(time.gmtime(m["t"])[3:6], (12, 41, 55))
        t.assertEqual(damage.parse_mined(LINE.format("1,240", "Debris"))["n"], 1240)
        for x in ("", "[ 2026.12.19 12:41:55 ] (combat) <b>3</b> units of x", "[ 2026.12.19 12:41:55 ] (mining) nothing here"): t.assertIsNone(damage.parse_mined(x))

    def test_read_from_the_log_and_cleared(t):
        d = tempfile.mkdtemp(); f = os.path.join(d, "20261219_110328_1.txt"); open(f, "w").write("---\n  Listener: Me\n---\n" + LINE.format(3, "Noble") * 2)
        D = damage.Damage(d); D.view("Me"); t.assertEqual([m["n"] for m in D.mined("Me")[1]], [3, 3]); D.clear("Me"); t.assertEqual(D.mined("Me")[1], [])
        open(f, "a").write(LINE.format(2, "Noble")); D.view("Me"); t.assertEqual([m["n"] for m in D.mined("Me")[1]], [2]); t.assertEqual(D.mined("Who"), ("", []))

    def test_new_piles_while_cutting(t):
        T = mt.Ticks(); T.sight(1, 5, [P("a")], True, 100); t.assertEqual(T.view(1)["rows"], [])      # lay here already
        T.sight(1, 5, [P("a"), P("b"), P("c"), P("d", "Noble"), P("far", d=20000), P("x", "Metal Scraps")], True, 102); T.sight(1, 5, [P("b")], True, 104)
        t.assertEqual(sorted(t.rows(T.view(1))), [("cut", "Bloom", 2), ("cut", "Noble", 1)]); t.assertEqual(T.view(1)["piles"], 3); t.assertEqual(T.view(2)["rows"], [])
        T.sight(1, 5, [P("a"), P("b")], True, 106); t.assertEqual(T.view(1)["piles"], 3)      # out of one read and back: not new
        T.sight(1, 6, [P("z")], True, 108); t.assertEqual(T.view(1)["piles"], 3)      # another system

    def test_piles_just_before_the_beams_were_seen(t):
        T = mt.Ticks(); T.sight(1, 5, [], False, 100); T.sight(1, 5, [P("a")], False, 102); T.sight(1, 5, [P("a")], True, 106); t.assertEqual(T.view(1)["piles"], 1)
        T = mt.Ticks(); T.sight(1, 5, [], False, 100); T.sight(1, 5, [P("a")], False, 102); T.sight(1, 5, [P("a")], True, 130); t.assertEqual(T.view(1)["piles"], 0)      # somebody else's

    def test_totals_and_rate(t):
        T = mt.Ticks(); [T.aboard(1, "Bloom", 12, 1000 + 30 * i) for i in range(5)]; T.aboard(1, "Noble", 2, 1010); v = T.view(1, now=1120)
        t.assertEqual([(o["ore"], o["n"]) for o in v["ore"]], [("Bloom", 60), ("Noble", 2)]); t.assertEqual(v["sum"], 62); t.assertEqual(v["ore"][0]["min"], 30); t.assertEqual(v["rows"][0]["sum"], 60)
        t.assertIsNone(T.view(1, now=2000)["ore"][0]["min"]); T.clear(1); t.assertEqual(T.view(1)["rows"], [])

    def test_log_and_hold_are_not_counted_twice(t):
        T = mt.Ticks(); T.aboard(1, "Noble", 6, 1005); T.aboard(1, "Bloom", 4, 1005); T.aboard(1, "Noble", 9, 2000)
        v = T.view(1, [{"t": 1000, "ore": "Noble", "n": 3}, {"t": 1003, "ore": "Noble", "n": 3}], "f"); t.assertEqual({o["ore"]: o["n"] for o in v["ore"]}, {"Noble": 15, "Bloom": 4})

    def test_the_page_redraws_only_on_news(t):
        T = mt.Ticks(); T.aboard(1, "Bloom", 1, 1000); a = T.view(1, now=5000)["id"]; t.assertEqual(a, T.view(1, now=9000)["id"]); T.aboard(1, "Bloom", 1, 9000); t.assertNotEqual(a, T.view(1, now=9999)["id"])


if __name__ == "__main__": unittest.main()
