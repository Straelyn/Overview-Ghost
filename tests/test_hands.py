"""You fly, the app lets go. A made-up ship; run: py -m unittest tests.test_hands"""
import os, sys, threading, time, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as ov


class Ship:
    """What Ghost Protocol shows: fly_to flies until the pilot touches something."""
    def __init__(self, *a):
        self.log, self.keys, self.flight, self.end, self.assisted, self.speed, self.cast, self.lock = [], {}, None, "pilot took control", False, 200, None, threading.Lock()
    def pilot(self, **keys):
        self.keys = keys
        if self.flight: self.flight, self.end = None, "pilot took control"
        self.mark = len(self.log)
    def orders(self): return [c for c in self.log[self.mark:] if c in ov.HELM]
    def restart(self): pass
    def call(self, c, **a):
        with self.lock:
            if c in ov.HELM or c in ("deactivate_module", "cast_abort"): self.log.append(c)
            if c == "get_flight_input":
                k = dict(pitch=0.0, yaw=0.0, roll=0.0, horizontal_strafe=0.0, vertical_strafe=0.0, brake=0.0)
                if self.flight: k.update(yaw=1.0, roll=.5)        # the flight steers with the same keys
                return dict(k, **self.keys, assisted_flight=self.assisted, guided={"flight": self.flight, "last_end": self.end}, forward=[1, 0, 0], up=[0, 1, 0])
            if c == "fly_to": self.flight = "fly_to"; return {"issued": True}
            if c == "stop": self.flight, self.end = None, "stopped"; return {}
            if c == "get_direction": return {"distance": 9000.0, "direction": [1, 0, 0], "centre_distance": 9100.0, "angle_off_nose": 0}
            if c == "get_ship_state": return {"position": [0, 0, 0], "speed": 50, "max_speed": self.speed, "velocity": [50, 0, 0]}
            if c == "get_vitals": return {"capacitor": self.cap, "capacitor_capacity": 100.0}
            if c == "get_cast_status": return self.cast
            return {}


class Hands(unittest.TestCase):
    def fly(self, fn, act=None, wait=1.2, name="scoop"):
        """Run fn as a flight the way the app does; act(ship) after `wait` seconds. Returns the ship and how long it took to let go."""
        ship = Ship(); fn.__name__ = name; took = []
        with mock.patch.object(ov, "GP", lambda *a: ship), mock.patch.dict(ov.client, pid=77, name="x"), mock.patch.object(ov, "LOG", os.devnull), mock.patch.object(ov.main_gp, "call", ship.call):
            ov.job.by.pop(77, None); t = threading.Thread(target=ov.on_own_client(fn), daemon=True); t.start()
            if act:
                time.sleep(wait); act(ship); t0 = time.time(); t.join(4); took = time.time() - t0
            else: t.join(4)
            self.alive = t.is_alive(); ov.job.by[77]["stop"], self.why, self.status, self.stopped = True, ov.job.by[77]["why"], ov.job.by[77]["status"], ov.job.by[77]["stop"]; t.join(4)
        return ship, took

    def stubborn():
        """A flight that never looks and keeps sending orders."""
        ov.job.update(running=True, stop=False)
        while not ov.job["stop"]: ov.gp.call("fly_to", ball_id=1); time.sleep(.4)
        ov.gp.call("stop"); ov.job["running"] = False
    stubborn = staticmethod(stubborn)

    def test_no_more_orders_once_you_fly(self):
        ship, took = self.fly(lambda: self.stubborn(), lambda s: s.pilot(yaw=1.0))
        self.assertFalse(self.alive); self.assertLess(took, 1.5); self.assertEqual(self.why, ov.TOOK); self.assertIn(ov.TOOK, self.status)
        self.assertLessEqual(len(ship.orders()), 1, ship.orders()); self.assertNotIn("stop", ship.orders())       # at most the one already on its way, no braking

    def test_keys_while_nothing_flies(self):
        def idle():
            ov.job.update(running=True, stop=False)
            while not ov.job["stop"]: time.sleep(.05)
        for keys in ({"pitch": -1.0}, {"roll": .8}, {"vertical_strafe": 1.0}):
            ship, took = self.fly(lambda: idle(), lambda s, k=keys: s.pilot(**k)); self.assertFalse(self.alive); self.assertEqual(self.why, ov.TOOK); self.assertLess(took, 2.2)

    def test_not_fooled(self):
        def calm():           # an old "pilot took control" from before, its own flight and its own stop
            ov.job.update(running=True, stop=False); time.sleep(.6)
            for c in ("fly_to", "stop", "fly_to"): ov.gp.call(c, ball_id=1); time.sleep(.8)
            self.ok = not ov.job["stop"]
        self.fly(lambda: calm()); self.assertTrue(self.ok); self.assertEqual(self.why, "")

    def test_refused_because_a_key_is_held(self):
        h = ov.Hands(lambda c: {}, mock.Mock()); h.ordered("fly_to", {}, {"code": "refused", "message": "FlightKeysHeld: a turn key"}); self.assertTrue(h.taken)

    def test_cast_turn(self):
        st = lambda off, al, ok=False: {"plotted": True, "aligning": al, "plot": {"off_rad": off, "aligned": ok}}
        def seq(*S):
            h = ov.Hands(lambda c: {}, mock.Mock()); h.ordered("cast_plot", {}, {})
            for s in S: h.ordered("get_cast_status", {}, s)
            return h.taken
        self.assertFalse(seq(st(1, True), st(.5, True), st(.01, True, True), st(.01, False, True))); self.assertTrue(seq(st(1, True), st(.8, False)))
        self.assertTrue(seq(st(.5, None), st(.3, None), st(.6, None))); self.assertFalse(seq(st(1, None), st(.5, None), st(.4, None)))

    def test_orbit_keys_are_its_own(self):
        fi = lambda **k: dict(dict(pitch=0.0, yaw=0.0, roll=0.0, horizontal_strafe=0.0, vertical_strafe=0.0, guided={}, assisted_flight=False), **k)
        h = ov.Hands(None, mock.Mock()); h.quiet = 0; h.ordered("set_flight_input", {"yaw": .7, "pitch": -.2}, {}); now = time.time()
        for n in range(4): h.read(fi(yaw=.6, pitch=-.2), now + n)
        self.assertFalse(h.taken)
        for n in range(2): h.read(fi(yaw=-1.0), now + 5 + n)
        self.assertTrue(h.taken)

    def test_a_leap_you_let_go_stays_off(self):
        ship = Ship(); on, off = {"max_speed": 9000}, {"max_speed": 200}
        with mock.patch.object(ov, "gp", ship):
            for cap, over in ((80, [True]), (1, [False, False])):      # Mine too: it never presses your Leap again
                ship.cap, ship.log = cap, []; h = ov._tls.hands = ov.Hands(ship.call, mock.Mock()); st = {}
                try:
                    self.assertFalse(ov.leap_dropped(1, off, st)); self.assertEqual(ship.log, ["activate_module"]); ov.leap_dropped(1, on, st)      # not going yet: pressed
                    self.assertEqual([ov.leap_dropped(1, off, st) for _ in over], over); self.assertEqual(h.taken, over[-1])
                finally: ov._tls.hands = None

    def fi(self, **k):
        return dict(dict(pitch=0.0, yaw=0.0, roll=0.0, horizontal_strafe=0.0, vertical_strafe=0.0, brake=0.0, throttle=0.0, guided={"flight": None, "last_end": "arrived"}, assisted_flight=False), **k)

    def test_throttle_brake_and_your_own_leap_are_you(self):
        for k in ({"throttle": .4}, {"throttle": 1.0}, {"brake": 1.0}):
            h = ov.Hands(None, mock.Mock()); h.quiet = 0; now = time.time()
            h.read(self.fi(), now); self.assertFalse(h.taken); h.read(self.fi(**k), now + 1); self.assertTrue(h.taken, k)
        h = ov.Hands(None, mock.Mock()); h.ordered("fly_to", {}, {"code": "leap_engaged"}); self.assertTrue(h.taken)
        h = ov.Hands(None, mock.Mock()); h.ordered("fly_to", {}, {}); h.quiet = 0; h.read(self.fi(guided={"flight": None, "last_end": "leap engaged"}), time.time() + 1); self.assertTrue(h.taken)

    def test_one_hard_press_is_enough(self):
        h = ov.Hands(None, mock.Mock()); h.quiet = 0; h.read(self.fi(yaw=1.0), time.time()); self.assertTrue(h.taken)

    def test_our_own_leap_and_cast_are_not_you(self):
        for order in ("activate_module", "cast_commit", "jump"):
            h = ov.Hands(None, mock.Mock()); h.ordered(order, {}, {}); h.quiet = 0; now = time.time()
            for n, x in enumerate((0, 1.0, .2, 1.0)): h.read(self.fi(throttle=x), now + n)
            self.assertFalse(h.taken, order)
        h = ov.Hands(None, mock.Mock()); h.quiet = 0; now = time.time()       # already under way when it was started
        for n in range(3): h.read(self.fi(throttle=.7), now + n)
        self.assertFalse(h.taken)

    def test_your_leap_is_not_switched_off(self):
        ship = Ship()
        for ours, sent in ((False, []), (True, ["deactivate_module"])):
            ship.log = []; h = ov._tls.hands = ov.Hands(ship.call, mock.Mock()); h.taken, h.leaping = True, ours
            with mock.patch.object(ov.main_gp, "call", ship.call):
                try: ov.gp.call("deactivate_module", module_id=1); ov.gp.call("stop")
                finally: ov._tls.hands = None
            self.assertEqual(ship.log, sent)

    def test_stop_does_not_brake_twice_when_you_fly(self):
        for keys, stops in (({"yaw": 1.0}, 1), ({}, 2)):
            ship = Ship(); real = ship.call
            with mock.patch.object(ov.urgent, "call", real), mock.patch.object(ov, "leap_module", lambda: None), mock.patch.dict(ov.client, pid=78, name="x"), mock.patch.object(ov, "LOG", os.devnull):
                ov.stop_travel(); ship.keys = keys; time.sleep(.6)
            self.assertEqual(ship.log.count("stop"), stops, keys)

    def test_an_escape_of_its_own_ends_when_you_fly(self):
        def run():
            ov.job.update(running=True, stop=False); ov.gtfo.update(running=True, stop=False); ov._tls.hands.fleeing = True
            while not ov.gtfo["stop"]: time.sleep(.05)
            ov.gtfo["running"] = False
        ship, took = self.fly(lambda: run(), lambda s: s.pilot(yaw=1.0)); self.assertFalse(self.alive); self.assertLess(took, 1.5)

    def flee(self, temps, attackers):
        """What it does by the ship's heat: (why, casts, where it Leapt)."""
        leaps, casts, pos, temps = [], [], [0.0, 0.0, 0.0], list(temps)
        def call(c, **a):
            if c == "get_temperature": return {"internal": temps[0] if len(temps) == 1 else temps.pop(0)}
            if c == "get_ship_state": return {"position": list(pos)}
            if c == "get_flight_input": return self.fi(forward=[1, 0, 0])
            if c == "list_ships": return {"ships": [{"ball_id": i, "attacking_me": True} for i in range(len(attackers))]}
            if c == "get_direction": return {"direction": attackers[a["ball_id"]]}
            return {}
        def leap(p): leaps.append([round(x / 1000) for x in p]); pos[:] = p
        m = ov.MineTools.__new__(ov.MineTools); m.cast_out = lambda: casts.append(1) or ""
        with mock.patch.object(ov, "gp", SimpleNamespace(call=call)), mock.patch.object(ov, "leap_module", lambda: 1), mock.patch.object(ov, "leap_point", leap), mock.patch.object(ov, "LOG", os.devnull):
            ov.job.update(stop=False); return m.flee(), len(casts), leaps

    def test_too_hot_to_cast_leaps_away_first(self):
        self.assertEqual(self.flee([400], [[1, 0, 0]]), ("", 1, []))
        why, casts, leaps = self.flee([1257, 1200, 700], [[1, 0, 0]]); self.assertEqual((why, casts), ("", 1)); self.assertLess(leaps[0][0], -100)      # they are ahead: turns round
        self.assertEqual(self.flee([1257, 1200, 700], [[-1, 0, 0]])[2][0], [200, 0, 0])                    # they are behind: straight on
        why, casts, leaps = self.flee([1300], [[-1, 0, 0]]); self.assertEqual((why, casts, len(leaps)), ("too hot to cast", 0, ov.FLEE_LEAPS))


if __name__ == "__main__": unittest.main()
