"""Builds dist\\GhostSuite.exe (one file) and dist\\GhostSuite.zip (a plain folder). Every release needs BOTH, under exactly
these names: each version updates itself from its own kind. Run: py build.py   (py build.py --sync only copies the apps in)

overview\\ and craft\\ are copies of the two apps. When their own folders sit next to this one, they are copied in fresh first.
"""
import glob, os, re, shutil, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
APPS = (("overview", ["index.html", "stars.bin", "sounds"]), ("craft", ["index.html", "stats-data.json"]))
SKIP = {"updater.py", "make_stats.py"}            # suite_updater.py stands in for both updaters


def sync():
    for app, extra in APPS:
        src, dst = os.path.join(root, app), os.path.join(here, app)
        if not os.path.isfile(os.path.join(src, "server.py")):
            continue                              # a plain clone of this repo: use the copies in it
        shutil.rmtree(dst, ignore_errors=True); os.makedirs(dst)
        for p in glob.glob(os.path.join(src, "*.py")) + [os.path.join(src, x) for x in extra]:
            if os.path.basename(p) in SKIP:
                continue
            (shutil.copytree if os.path.isdir(p) else shutil.copy2)(p, os.path.join(dst, os.path.basename(p)))


def options():
    own, imports, args = {"updater"}, set(), []
    for app, extra in APPS:
        for f in glob.glob(os.path.join(here, app, "*.py")):
            own.add(os.path.splitext(os.path.basename(f))[0])
            args += ["--add-data", f"{f};{app}"]
            # the apps are loaded at run time, so PyInstaller can't see what they import: list it here
            for line in re.findall(r"^\s*(?:import|from)\s+([^\n#]+)", open(f, encoding="utf-8").read(), re.M):
                for part in line.split(" import ")[0].split(","):
                    name = part.split(" as ")[0].strip()
                    if re.fullmatch(r"[A-Za-z_][\w.]*", name): imports.add(name)
        for x in extra:
            p = os.path.join(here, app, x)
            args += ["--add-data", f"{p};{app}/{x}" if os.path.isdir(p) else f"{p};{app}"]
    for m in sorted(imports - own): args += ["--hidden-import", m]
    return args


def build(kind, dist, *more):
    work = os.path.join(here, "build", kind)
    subprocess.check_call([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", f"--{kind}", "--windowed", "--noupx", "--name", "GhostSuite",
        "--icon", os.path.join(here, "icon.ico"), "--distpath", dist, "--workpath", work, "--specpath", work, *options(), os.path.join(here, "app.py")])


sync()
if "--sync" not in sys.argv:
    dist = os.path.join(here, "dist"); folder = os.path.join(dist, "zip")
    build("onefile", dist)
    build("onedir", folder)
    shutil.make_archive(os.path.join(dist, "GhostSuite"), "zip", folder, "GhostSuite")
