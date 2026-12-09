"""q2pin.py (Q2 driver, Part 7; the Part 6 check N1, N2): run a judge script with the router code of the pinned code
tree. The 3.7 pre-flight (box/jenv.py check) takes router kicad_step from sys.path, else from the router folder beside
the judge code, which no plan pins. The driver runs it through this file:

  python -I -B q2pin.py <pinned router py folder> <unpinned router folder> <script> [arguments...]

The script runs as `python <script> arguments` would run it (sys.argv, sys.path[0] the script's folder, __main__),
with the pinned router folder next on sys.path. After it ends, any module loaded from the unpinned folder makes the
exit 3 with a line saying so (the driver then has no reading, and stops). One JSON line on stderr names the router
modules loaded and their files."""
import json
import os
import runpy
import sys


def main():
    rpy, loose, script = sys.argv[1:4]
    sys.argv = [script] + sys.argv[4:]
    sys.path[0] = os.path.dirname(os.path.abspath(script))
    sys.path.insert(1, rpy)
    rc = 0
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except BaseException:  # noqa: BLE001  (Part 10 C8: any other end still gets the unpinned-module check first)
        import traceback
        traceback.print_exc()
        rc = 1
    sys.stdout.flush()
    pin = os.path.normcase(os.path.abspath(rpy)) + os.sep
    bad = os.path.normcase(os.path.abspath(loose)) + os.sep
    seen, wrong = {}, {}
    for name, m in sorted(list(sys.modules.items())):
        f = getattr(m, "__file__", None)
        if not f:
            continue
        nf = os.path.normcase(os.path.abspath(f))
        if nf.startswith(pin):
            seen[name] = f
        elif nf.startswith(bad):
            wrong[name] = f
    sys.stderr.write(json.dumps({"q2pin": {"router_py": rpy, "loaded": seen, "unpinned": wrong}}) + "\n")
    if wrong:
        sys.stdout.write("q2pin: %s loaded router code from %s, which no plan pins: %s\n" % (script, loose, wrong))
        return 3
    return rc


if __name__ == "__main__":
    sys.exit(main())
