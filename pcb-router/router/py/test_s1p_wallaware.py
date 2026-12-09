"""PCBR_S1P_WALLAWARE (plan_planes.wall_bans / wall_dead's parse): our other-net items within WA_NEAR of a walled pad's
copper are banned (a site by its id, a stub by its facility); same-net items, join vias and far items are not.

  venv python -B test_s1p_wallaware.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shapely.geometry import Point  # noqa: E402

import plan_planes as pp  # noqa: E402

MM = 1e6


def main():
    pads = [{"x": 0, "y": 0, "layers": [0]}, {"x": int(10 * MM), "y": 0, "layers": [0]}]
    pad_core = {(0, 0): [(Point(0, 0), 0.25 * MM)], (1, 0): [(Point(10 * MM, 0), 0.25 * MM)]}
    routes = {"vias": [
        {"net": 7, "x": int(0.9 * MM), "y": 0, "dia": 400000},     # 0.9 - 0.25 - 0.2 = 0.45 mm: banned
        {"net": 7, "x": int(2.0 * MM), "y": 0, "dia": 400000},     # 1.55 mm: kept
        {"net": 3, "x": int(0.5 * MM), "y": 0, "dia": 400000},     # the walled net's own: kept
        {"net": 7, "x": int(0.6 * MM), "y": int(0.3 * MM), "dia": 400000},   # a join via: never banned
    ], "tracks": [
        {"net": 8, "a": (int(-1 * MM), int(0.7 * MM)), "b": (int(1 * MM), int(0.7 * MM)), "width": 200000},  # 0.35 mm
        {"net": 8, "a": (int(-1 * MM), int(2.0 * MM)), "b": (int(1 * MM), int(2.0 * MM)), "width": 200000},  # 1.65 mm
    ]}
    owner_v = [11, 12, 13, ("join", 0)]
    owner_t = [(1, 2), (1, 3)]
    f, s = pp.wall_bans({(3, 0)}, pads, pad_core, routes, owner_t, owner_v)
    assert s == {11}, s
    assert f == {(1, 2)}, f
    f, s = pp.wall_bans(set(), pads, pad_core, routes, owner_t, owner_v)
    assert not f and not s
    # wall_dead's parse: a run without the wallonly STAT is a failed run (None)
    d = tempfile.mkdtemp()
    fake = os.path.join(d, "fake_pcbr.py")
    with open(fake, "w") as fh:
        fh.write("import sys\nopen(sys.argv[3], 'w').write('PCBR-ROUTES 1\\nSTAT wallonly_cap 20000\\nSTAT wall_0 5,9,3,1,0\\n"
                 "STAT wall_1 6,10,2,0,0\\nSTAT wall_groups_dead 2\\nEND\\n')\n")
    sh = os.path.join(d, "fake_pcbr")
    with open(sh, "w") as fh:
        fh.write("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, fake))
    os.chmod(sh, 0o755)
    if os.name != "nt":
        got = pp.wall_dead(sh, d, None)
        assert got == {(5, 9), (6, 10)}, got
        assert not os.path.exists(os.path.join(d, "planes_wall.routes"))
    print("test_s1p_wallaware: ok")


main()
