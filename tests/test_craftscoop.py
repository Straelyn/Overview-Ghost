"""Craft's own scoop: you fly, it lets go. No game is called."""
import os, sys, unittest
for d in ("..", os.path.join("..", "craft")): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), d))
import engine


class Scoop(unittest.TestCase):
    def go(self, at=None, **keys):
        """at: the look at which the pilot does something."""
        log, st = [], {"looks": 0, "d": 9000.0, "flight": None, "end": "arrived", "left": 1}
        def call(c, **a):
            if c in ("fly_to", "stop", "take"): log.append(c)
            if c == "fly_to": st["flight"] = "fly_to"
            if c == "stop": st["flight"] = None
            if c == "take": st["left"] = 0
            if c == "list_nearby": return {"objects": [{"ball_id": 1, "type_name": "Bitumen", "distance": st["d"]}] if st["left"] else []}
            if c == "list_cargo": return {"containers": [{"free": 100}]}
            if c == "get_direction": st["d"] -= 1000; return {"distance": st["d"]}
            if c == "get_flight_input":
                st["looks"] += 1
                if at is not None and st["looks"] >= at and not st.get("you"): st.update(you=len(log), flight=None, end="pilot took control")
                return dict({"assisted_flight": False, "guided": {"flight": st["flight"], "last_end": st["end"]}}, **(keys if st.get("you") is not None else {}))
            return {}
        e = engine.Engine.__new__(engine.Engine)
        e.call, e.say, e.wait, e.check, e.read_cargo = call, lambda *a: None, lambda s: None, lambda: None, lambda: None
        try: e.scoop(10000); out = "done"
        except engine.Stopped: out = "stopped"
        return out, log, e.took

    def setUp(self):
        self.was = engine.is_pile; engine.is_pile = lambda o: True
    def tearDown(self): engine.is_pile = self.was

    def test_left_alone(self): self.assertEqual(self.go(), ("done", ["fly_to", "stop", "take"], False))
    def test_you_fly_on_the_way(self): self.assertEqual(self.go(3, yaw=1.0), ("stopped", ["fly_to"], True))
    def test_you_fly_already(self): self.assertEqual(self.go(1, yaw=1.0), ("stopped", [], True))


if __name__ == "__main__": unittest.main()
