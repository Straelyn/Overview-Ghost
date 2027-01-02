"""Closing must not wait for a game that is slow to answer (both windows hung gray). Run: py -m unittest tests.test_closing"""
import os, sys, threading, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import loader


class Link:
    def __init__(s): s.lock, s.killed, s.p = threading.Lock(), 0, s
    def kill(s): s.killed += 1
    def restart(s):
        with s.lock: s.kill()


class Closing(unittest.TestCase):
    def test_quick_game(s):
        g = Link(); loader.let_go(g.restart, [g]); s.assertEqual(g.killed, 1)
    def test_game_that_does_not_answer(s):
        g, h = Link(), Link(); g.lock.acquire(); t = time.time()
        loader.let_go(lambda: (g.restart(), h.restart()), [g, h], 0.3); s.assertLess(time.time() - t, 1); s.assertEqual((g.killed, h.killed), (1, 1)); g.lock.release()


if __name__ == "__main__": unittest.main()
