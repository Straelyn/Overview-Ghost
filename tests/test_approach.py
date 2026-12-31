"""Approach goes all the way in, also to what the game's own Approach refuses. No game is called."""
import io, json, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
for d in ("..", os.path.join("..", "overview")): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import server as ov


class Approach(unittest.TestCase):
    def press(self, refuse=None, **req):
        asked, out, body = [], [], json.dumps(dict(cmd="approach", ball_id="5", **req)).encode()
        def call(c, **a): asked.append((c, a.get("distance"))); return {"code": refuse} if c == "approach" and refuse else {}
        page = SimpleNamespace(path="/act", rfile=io.BytesIO(body), headers={"Content-Length": len(body)}, _send=lambda code, text: out.append((code, text)))
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)): ov.H.do_POST(page)
        self.assertEqual(out[0][0], 200); return asked

    def test_all_the_way_in(self): self.assertEqual(self.press(), [("approach", 1.0)]); self.assertEqual(self.press(distance=0), [("approach", 1.0)])
    def test_ships_and_drones_too(self): self.assertEqual(self.press("not_approachable"), [("approach", 1.0), ("fly_to", 1.0)])


if __name__ == "__main__": unittest.main()
