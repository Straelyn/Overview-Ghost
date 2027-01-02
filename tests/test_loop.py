"""The overview's main loop against a pretend running game: one full pass must get through. 2.7.3 and 2.7.4 crashed in it, and every
other test was happy, because none ran it. In a process of its own, with an empty data folder. Run: py -m unittest tests.test_loop"""
import ast, glob, json, os, subprocess, sys, tempfile, unittest
H = os.path.dirname(os.path.abspath(__file__))
SRC = next(d for d in (os.path.join(H, "..", "overview"), os.path.join(H, "..")) if os.path.exists(os.path.join(d, "server.py")))

PASS = r'''
import json, os, sys, threading, time
from unittest import mock
sys.frozen, sys._MEIPASS = True, sys.argv[1]      # as in the exe: its data goes in LOCALAPPDATA, here an empty folder
sys.path.insert(0, sys.argv[1]); import server as ov
assert ov.DATA.startswith(sys.argv[2]), ov.DATA
SHIP = {"in_space": True, "ship_name": "Test", "ship_item_id": 7, "solar_system_id": 30022166, "position": [1.7e11, 4.3e11, 5.9e11], "velocity": [0, 0, 0], "speed": 0}
ROWS = [{"ball_id": 11, "item_id": 21, "name": "Ingot", "type_name": "Ingot", "group_name": "Asteroid", "distance": 900.0, "lootable": False},
        {"ball_id": 12, "item_id": 22, "name": "Dowser", "type_name": "Dowser", "group_name": "Combat Drone", "distance": 9000.0, "lootable": False}]
SITES = [{"target_id": 901418631, "name": "Vestiges", "distance": 20000.0, "kind": "site"}]
say = {"get_ship_state": SHIP, "list_overview": {"objects": ROWS, "total": 2}, "list_targets": {"locked": [], "locking": []}, "list_cast_targets": {"targets": SITES}}
call = lambda c, **k: json.loads(json.dumps(say.get(c, {})))
os.makedirs(ov.DATA, exist_ok=True)
class Done(BaseException): pass
n = [0]
def rest(t=None):
    n[0] += 1
    if n[0] > 2: raise Done
with mock.patch.object(ov, "gp", mock.Mock(call=call)), mock.patch.object(ov, "urgent", mock.Mock(call=call)), mock.patch.object(ov, "game_running", lambda: True), \
     mock.patch.object(ov, "pick_client", lambda: ov.client.update(pid=1, name="Ann")), mock.patch.object(ov, "follow_loop", lambda: None), \
     mock.patch.object(ov, "on_own_client", lambda f: f), mock.patch.object(ov.wake_poll, "wait", rest):
    try: ov.poll()
    except Done: pass
    assert ov.state["ok"] and len(ov.state["objects"]) == 2, ov.state
    ov.sites_view(True); end = time.time() + 5
    while ov.site_list["busy"] and time.time() < end: time.sleep(0.01)
    assert ov.sites_view(False)["rows"][0]["been"], ov.site_list
print("PASSED")
'''


class Loop(unittest.TestCase):
    def test_passes_with_the_game_running(self):
        with tempfile.TemporaryDirectory() as t:
            env = dict(os.environ, GHOST_SUITE_DATA=t, LOCALAPPDATA=t)
            r = subprocess.run([sys.executable, "-c", PASS, SRC, t], capture_output=True, text=True, env=env, timeout=50)
            self.assertIn("PASSED", r.stdout, r.stderr[-1500:])

    def test_no_name_means_two_things(self):
        """A second top-level `visits = ...` quietly replaced the first one."""
        for f in glob.glob(os.path.join(SRC, "*.py")):
            with open(f, encoding="utf-8") as h: body = ast.parse(h.read()).body
            seen = {}
            for n in body:
                names = [n.name] if isinstance(n, (ast.FunctionDef, ast.ClassDef)) else [x.id for t in n.targets for x in ([t] if isinstance(t, ast.Name) else getattr(t, "elts", [])) if isinstance(x, ast.Name)] if isinstance(n, ast.Assign) else []
                for x in names: self.assertNotIn(x, seen, f"{os.path.basename(f)}: {x} on line {seen.get(x)} and {n.lineno}"); seen[x] = n.lineno


if __name__ == "__main__": unittest.main()
