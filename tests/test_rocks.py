"""Craft names every rock that holds an ore, not only the best one. Run: py -m unittest tests.test_rocks"""
import os, sys, unittest
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "craft")]
import engine as E
from highlight import Wants, families

KNOWN = {f for t in list(E.ROCKS.values()) + list(E.PART_OF.values()) if t != E.POCKET for f in families(t)}


class Rocks(unittest.TestCase):
    def test_brimstone_is_in_more_than_murk(self):
        t = E.found_in("Brimstone"); self.assertTrue(t.startswith("Murk; less in Ingot, Spar; a little in Grist"), t); self.assertIn("Mire", t)

    def test_names_are_real_and_named_once(self):
        for ore, (some, little) in E.LESS_IN.items():
            f = families(E.ROCKS[ore]) + families(some) + (families(little) if little else [])
            self.assertEqual(len(f), len(set(f)), ore); self.assertFalse(set(f) - KNOWN, ore)

    def test_the_others_read_as_before(self):
        self.assertTrue(E.found_in("Adamant").startswith("small part of Grist")); self.assertEqual(E.found_in("Bloom"), "Ingot"); self.assertIn("loot", E.found_in("Salvage"))

    def test_marks(self):
        w = Wants(E); shop = {"ores": [{"ore": "Brimstone", "units": 194, "alts": [], "covers": [{"what": "Copper"}]}]}; m = w.rocks(shop, {})
        self.assertTrue(m["Murk"]["strong"]); self.assertFalse(m["Ingot"]["strong"]); self.assertEqual(m["Ingot"]["tag"], "some Brimstone"); self.assertNotIn("Grist", m)
        self.assertEqual(w.to_mine(shop, {}), {"Murk": {"Brimstone"}})       # Mine still heads for the best rock by itself


if __name__ == "__main__": unittest.main()
