"""PCBR_POUR_RELAY: pour_relay's routes edit, counts, keep inputs, R1 geometry and strip pre-check, per-tool caps, V and S
on synthetic boards (no KiCad, no pcbr), pipeline._pour_relay's guard / screen / sign-off / keep / fallback / put-back /
budgets on a fake work dir (the plan, `pcbr check` and signoff.signoff are fakes), the switch and its source, and
(with --h40 <dir>) the plan on H40 Q3bA's pull files (read only): the four M1 edits.

  python -I -B test_pour_relay.py [<harness dir>] [--tmp <dir on D:>] [--h40 <H40 work files dir>]

The harness dir (kicad_env, evaluate) only has to be importable. Every case writes into a fresh folder under --tmp
(default: the system temp). PCBR_TEST_KEEP=1 (py/testkeep.py; it needs a --tmp on D:): nothing is deleted, the suite's
own removals and the production code's in the suite's work dirs are set aside. Prints one line per failed check and a
RESULT line; exit 1 on any failure.
"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testkeep  # noqa: E402  PCBR_TEST_KEEP=1: set aside, never delete; read before PCBR_* is cleared


def _opt(name):
    if name in sys.argv:
        i = sys.argv.index(name)
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return v
    return None


TMPBASE = _opt("--tmp")
H40 = _opt("--h40")
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
HARN_ARG = ARGS[0] if ARGS else None
if HARN_ARG:
    sys.path.insert(0, HARN_ARG)
for k in [k for k in os.environ if k.startswith("PCBR_") and k != testkeep.ENV]:
    os.environ.pop(k)
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_pour_relay", TMPBASE)
if testkeep.KEEP:   # the production code's own removals in the suite's work dirs are set aside too
    shutil.rmtree, os.remove, os.unlink = testkeep.rmtree, testkeep.remove, testkeep.remove
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import pour_relay as R  # noqa: E402
import signoff  # noqa: E402

FAILS = []
N_CHECKS = [0]


def check(cond, msg):
    N_CHECKS[0] += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL", msg)


MM = 1000000
HEAD = "PCBR-ROUTES 1\nSOURCE 0000000000000001\nSTAGE opt\n"
T0 = "T 1 0 0 150000 - 0 0 1000000 0"
T1 = "T 2 1 0 150000 - 0 500000 1000000 500000"
T2 = "T 2 1 0 150000 - 1000000 500000 2000000 500000"
V0 = "V 1 0 1000000 0 450000 100000 -"
V1 = "V 2 0 2000000 500000 450000 100000 -"
ROUTES = HEAD + "\n".join([T0, T1, T2, V0, V1]) + "\nVFLASH 1 0,1\nARC 2 1 1500000 600000\nSTAT x 1\nEND\n"


# ---------------------------------------------------------------- pure functions
def pure():
    # apply_ops_routes: deletions, new T after the last T, new V after the last V, ARC / VFLASH renumbered, STAT
    new_t = {"net": 1, "layer": 0, "pid": 0, "width": 150000, "a": (0, 0), "b": (500000, 500000)}
    new_v = {"net": 1, "sid": 0, "x": 500000, "y": 500000, "dia": 450000, "drill": 100000}
    out = R.apply_ops_routes(ROUTES, [{"del_t": [0], "del_v": [0], "add_t": [new_t], "add_v": [new_v]}])
    lines = out.strip().split("\n")
    check(lines[3:9] == [T1, T2, "T 1 0 0 150000 - 0 0 500000 500000", V1, "V 1 0 500000 500000 450000 100000 -",
                         "VFLASH 0 0,1"] and lines[9] == "ARC 1 1 1500000 600000"
          and lines[-2:] == ["STAT pourrelay_ops 1", "END"] and "STAT x 1" in lines, "apply: %r" % lines)
    r = pcbr_io.read_routes(_tmpfile(out))
    check(len(r["tracks"]) == 3 and len(r["vias"]) == 2 and r["vias"][0].get("flashed") == [0, 1]
          and r["arcs"][0]["t0"] == 1, "apply: reads back")
    check(R.apply_ops_routes(ROUTES, []).replace("STAT pourrelay_ops 0\n", "") == ROUTES, "apply: no op = same text")
    try:
        R.apply_ops_routes(ROUTES, [{"del_t": [2]}])
        check(False, "apply: an ARC over a deleted chord must refuse")
    except R.EditRefused:
        pass
    out = R.apply_ops_routes(ROUTES, [{"del_v": [1]}])
    check("VFLASH" not in out and V1 not in out and V0 in out, "apply: the VFLASH of a deleted via goes")
    try:
        R.apply_ops_routes(ROUTES, [{"add_t": [dict(new_t, b=(500000, 400000))]}])
        check(False, "apply: a non-octilinear track must refuse")
    except R.EditRefused:
        pass
    check(R.octilinear((0, 0), (25000, 25000)) and R.octilinear((0, 0), (0, 5)) and not R.octilinear((0, 0), (0, 0))
          and not R.octilinear((0, 0), (25000, 50000)), "octilinear")
    # mm -> nm exact (never truncation)
    check(R.mm_fast("112.575") == 112575000 and R.mm_fast("-0.0000005") == R.mm_nm("-0.0000005")
          and R.mm_fast("89.79") == 89790000 and R.mm_fast("1e-3") == 1000 and R.mm_nm("0.1234565") == 123456,
          "mm -> nm")
    # VIOL keys by record content (review 乙3)
    base = Counter({("clearance", "T1", "P5", "In1.Cu"): 1})
    m = R.viol_by_content(base, ROUTES)
    check(m == Counter({("clearance", T1, "P5", "In1.Cu"): 1}), "viol by content: %r" % m)
    shifted = R.apply_ops_routes(ROUTES, [{"del_t": [0]}])
    check(R.viol_by_content(Counter({("clearance", "T0", "P5", "In1.Cu"): 1}), shifted) == m,
          "viol by content: the same record under a new label is the same key")
    # counts: any severity; capped copper types
    row = {"drc_by_type": {"warning:isolated_copper": 3, "error:isolated_copper": 1, "warning:via_dangling": 2},
           "drc_capped_types": ["warning:lib_footprint_issues", "error:clearance"]}
    check(R.iso_count(row) == 4 and R.vd_count(row) == 2 and R.capped_types(row) == ["clearance"]
          and R.capped_types({"drc_capped_types": ["warning:lib_footprint_issues"]}) == [], "counts / capped")
    # run centre: the longest run of consecutive passes, its centre (an even run: the smaller shift)
    check(R.run_centre({2: "pass", 3: "pass", 4: "pass", 5: "pass", 6: "pass", 7: "fresh"}) == (4, [2, 3, 4, 5, 6])
          and R.run_centre({1: "pass", 2: "pass", 3: "illegal", 4: "pass", 5: "pass", 6: "pass", 7: "pass"}) == (5, [4, 5, 6, 7])
          and R.run_centre({1: "pass", 2: "illegal", 3: "pass"}) == (1, [1])
          and R.run_centre({1: "kept", 2: "illegal"}) == (None, None), "run centre")
    # R1 geometry: end points unchanged, 45-degree jogs of the shift's length, the run shifted toward the strip
    it = R.Item(kind="track", shape=("K", 112700000, 89375000, 112700000, 92875000, 75000))
    segs = R.r1_segments(it, {"axis": "v", "c": 112700000, "side": -1}, 4)
    check(segs == [((112700000, 89375000), (112600000, 89475000)), ((112600000, 89475000), (112600000, 92775000)),
                   ((112600000, 92775000), (112700000, 92875000))] and all(R.octilinear(a, b) for a, b in segs),
          "R1 segments (M1 E2 at k 4): %r" % segs)
    it = R.Item(kind="track", shape=("K", 5000000, 1000000, 1000000, 1000000, 75000))
    segs = R.r1_segments(it, {"axis": "h", "c": 1000000, "side": 1}, 2)
    check(segs[0][0] == (5000000, 1000000) and segs[-1][1] == (1000000, 1000000) and segs[1][0] == (4950000, 1050000)
          and segs[1][1] == (1050000, 1050000), "R1 segments, horizontal, reversed: %r" % segs)
    # per-tool caps (review 甲1): R1 and S at their full caps leave R2 its full cap; the board cap per tool
    ctx = object.__new__(R.Ctx)
    ctx.n_isl, ctx.n_board = {}, {"R1": 0, "S": 0, "R2": 0, "V": 0}
    for _ in range(R.CAP_ISLAND):
        ctx.count("R1", 0)
        ctx.count("S", 0)
    capped = []
    for tool in ("R1", "S"):
        try:
            ctx.count(tool, 0)
        except R.CapOut:
            capped.append(tool)
    check(capped == ["R1", "S"] and ctx.left("R2", 0) == R.CAP_ISLAND, "caps: R2 keeps its cap %r" % ctx.n_isl)
    for ii in (1, 2, 3):
        for _ in range(R.CAP_ISLAND):
            ctx.count("R1", ii)
    check(ctx.left("R1", 4) == 0 and ctx.left("R2", 4) == R.CAP_ISLAND and ctx.left("S", 4) == R.CAP_ISLAND,
          "caps: the board cap per tool (R1 %d)" % ctx.n_board["R1"])
    # cells and unconnected per net by item uuid on our own board (never by the description)
    drc = {"unconnected_items": [{"items": [{"uuid": "a", "description": "Pad [GND]", "pos": {"x": 1.0, "y": 1.0}},
                                            {"uuid": "b", "pos": {"x": 1.0, "y": 1.0}}]},
                                 {"items": [{"uuid": "c", "description": "Track [WRONG]", "pos": {"x": 50.0, "y": 50.0}}]},
                                 {"items": [{"uuid": "zz", "description": "Track [X]", "pos": {"x": 0.0, "y": 0.0}}]}]}
    check(R.net_unconnected(drc, {"a": 1, "b": 1, "c": 2}, {1: "GND", 2: "SIG"}) == {"GND": 1, "SIG": 1, "?": 1},
          "unconnected per net by uuid")
    board = {"nets": [{"name": ""}, {"name": "GND"}, {"name": "SIG"}], "zones": [{"net": 1}], "pads": [], "fps": []}
    check(R.cells(drc, board) == {"pg|bga": 0, "pg|out": 1, "sig|bga": 0, "sig|out": 2}, "cells: %r" % R.cells(drc, board))
    # out.kicad_pro's min_connection
    p = _tmpfile(json.dumps({"board": {"design_settings": {"rules": {"min_connection": 0.2}}}}))
    check(R.min_connection_nm(p) == 200000 and R.min_connection_nm(_tmpfile("{}")) == 0, "min_connection")
    # the line-based board reader on a small KiCad 9 text
    pcb = _tmpfile(PCB_TEXT)
    b = R.parse_pcb(pcb)
    z = b["zones"][0]
    check(b["nets"] == {0: "", 1: "GND", 2: "+3V3"} and b["vias"] == {"11111111-1111-1111-1111-111111111111": {"net": 2, "x": 106200000, "y": 108125000}}
          and b["uuid_net"]["22222222-2222-2222-2222-222222222222"] == 1 and z["uuid"] == "33333333-3333-3333-3333-333333333333"
          and z["net"] == 1 and z["layers"] == ["In1.Cu"] and z["priority"] == 105 and z["min_thickness"] == 254000
          and z["clearance"] == 200000 and z["island_mode"] == 1 and z["outline"] == [[(115420000, 89230000), (116030000, 89230000), (116030000, 89790000)]]
          and len(z["fills"]) == 2 and z["fills"][0]["island"] and not z["fills"][1]["island"]
          and z["fills"][0]["lazy"].pts() == [(115420000, 89230000), (116030000, 89230000), (116030000, 89790000)], "parse_pcb: %r" % (b,))


PCB_TEXT = """(kicad_pcb
\t(version 20241229)
\t(net 0 "")
\t(net 1 "GND")
\t(net 2 "+3V3")
\t(footprint "C"
\t\t(layer "F.Cu")
\t\t(pad "1" smd rect
\t\t\t(at 0 0)
\t\t\t(net 1 "GND")
\t\t\t(uuid "22222222-2222-2222-2222-222222222222")
\t\t)
\t)
\t(via
\t\t(at 106.2 108.125)
\t\t(size 0.45)
\t\t(drill 0.1)
\t\t(layers "F.Cu" "B.Cu")
\t\t(net 2)
\t\t(uuid "11111111-1111-1111-1111-111111111111")
\t)
\t(zone
\t\t(net 1)
\t\t(net_name "GND")
\t\t(layer "In1.Cu")
\t\t(uuid "33333333-3333-3333-3333-333333333333")
\t\t(priority 105)
\t\t(connect_pads yes
\t\t\t(clearance 0.2)
\t\t)
\t\t(min_thickness 0.254)
\t\t(fill yes
\t\t\t(thermal_gap 0.508)
\t\t\t(island_removal_mode 1)
\t\t)
\t\t(polygon
\t\t\t(pts
\t\t\t\t(xy 115.42 89.23) (xy 116.03 89.23) (xy 116.03 89.79)
\t\t\t)
\t\t)
\t\t(filled_polygon
\t\t\t(layer "In1.Cu")
\t\t\t(island)
\t\t\t(pts
\t\t\t\t(xy 115.42 89.23) (xy 116.03 89.23) (xy 116.03 89.79)
\t\t\t)
\t\t)
\t\t(filled_polygon
\t\t\t(layer "In1.Cu")
\t\t\t(pts
\t\t\t\t(xy 1 1) (xy 2 1) (xy 2 2)
\t\t\t)
\t\t)
\t)
)
"""


def _tmpfile(text):
    fd, p = tempfile.mkstemp(prefix="pr_", suffix=".txt", dir=TMPBASE)
    with os.fdopen(fd, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    return p


# ---------------------------------------------------------------- the strip pre-check (a stub context)
def precheck():
    from shapely.geometry import box

    class Z:
        def desc(self, z, L):
            return {}
        by_uuid = {"z": {"min_width": 254000}}

    class S:
        class R:
            @staticmethod
            def resolve(*a):
                return 125000

        @staticmethod
        def desc(it):
            return {}

    ctx = type("C", (), {"zones": Z(), "sc": S()})()
    cut = R.Item(kind="track", shape=("K", 112700000, 89375000, 112700000, 92875000, 75000))
    strip = {"zone": "z", "layer": 7, "geom": box(112220000, 90390000, 112499500, 92678249)}
    geo, why = R.r1_precheck(ctx, strip, cut)
    check(geo is not None and geo["k_min"] == 2 and geo["side"] == -1 and geo["axis"] == "v", "pre-check: the strip passes %r" % (why,))
    # piece 1's leg (0.48 x 1.0 mm, next to a horizontal T5376 and the diagonal T5377): no R1 what-if
    leg = {"zone": "z", "layer": 0, "geom": box(113520000, 102902188, 114002705, 103900000)}
    cut_h = R.Item(kind="track", shape=("K", 113000000, 104000000, 114500000, 104000000, 75000))
    cut_d = R.Item(kind="track", shape=("K", 113000000, 102500000, 113400000, 102900000, 75000))
    g1, w1 = R.r1_precheck(ctx, leg, cut_h)
    g2, w2 = R.r1_precheck(ctx, leg, cut_d)
    check(g1 is None and w1.startswith("not narrow") and g2 is None and w2 == "not axis-aligned", "pre-check: the leg fails %r %r" % (w1, w2))
    wide = {"zone": "z", "layer": 7, "geom": box(111890000, 90390000, 112499500, 92678249)}
    check(R.r1_precheck(ctx, wide, cut)[1].startswith("not narrow"), "pre-check: a 0.61 mm strip (>= 2 x min width) fails")
    mid = {"zone": "z", "layer": 7, "geom": box(112000000, 90390000, 112499500, 92678249)}
    g3, _w3 = R.r1_precheck(ctx, mid, cut)
    check(g3 is not None and g3["k_min"] == 10, "pre-check: a 0.50 mm strip needs k 10 (the arithmetic)")
    short = {"zone": "z", "layer": 7, "geom": box(112220000, 90390000, 112499500, 91000000)}
    check(R.r1_precheck(ctx, short, cut)[1].startswith("not elongated"), "pre-check: a short patch is not a strip")
    far = {"zone": "z", "layer": 7, "geom": box(111900000, 90390000, 112100000, 92678249)}
    check(R.r1_precheck(ctx, far, cut)[1].startswith("not beside"), "pre-check: a strip away from the track")


# ---------------------------------------------------------------- synthetic boards (V, S, legality)
class Pts:
    def __init__(self, ring):
        self.ring = ring

    def pts(self):
        return self.ring


def sq(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def syn_board(zones=(), pads=(), n=4):
    layers = [{"name": "F.Cu", "role": "S"}] + [{"name": "In%d.Cu" % k, "role": "P"} for k in range(1, n - 1)] + [{"name": "B.Cu", "role": "S"}]
    return {"layers": layers, "nets": [{"name": "", "cls": 0}, {"name": "GND", "cls": 0}, {"name": "B", "cls": 0}, {"name": "SIG", "cls": 0}],
            "rules": {"min_clearance": 125000, "hole_clearance": 125000, "hole_to_hole": 250000, "copper_edge_clearance": 0},
            "class_nc_clr": [], "crules": [], "spans": [{"top": 0, "bot": n - 1, "kind": "through"}], "diffpairs": [], "lrules": [],
            "trackrules": [{"cls": 0, "rid": 0, "layers": list(range(n)), "pid_opt": 0, "clr": 125000, "hclr": 125000, "eclr": 400000}],
            "profiles": [{"width": 150000, "clr": 125000}],
            "viarules": [{"cls": 0, "sid": 0, "rid": 0, "dia": 450000, "drill": 100000, "clr": 125000, "hclr": 125000, "h2h": 250000, "eclr": 400000}],
            "regions": [], "pairclr": [], "fps": [{"ref": "U1", "nettie": False, "vip": False}],
            "pads": [{"fp": 0, "attr": "smd", "x": x, "y": y, "num": str(k + 1),
                      "cu": [{"shape": ("C", x, y, 150000), "net": net, "layer": L, "clr": 0, "hclr": 0}]}
                     for k, (net, L, x, y) in enumerate(pads)],
            "graphics": [], "holes": [], "edges": [], "keepouts": [], "outline": [],
            "zones": [{"net": net, "layers": [L], "outline": [[ring]], "fills": [(L, [ring])], "clr": 200000, "min_width": 100000, "prio": 0}
                      for (u, net, L, ring) in zones]}


def syn_pcb(zones=(), vias=None, n=4):
    names = ["F.Cu"] + ["In%d.Cu" % k for k in range(1, n - 1)] + ["B.Cu"]
    return {"nets": {0: "", 1: "GND", 2: "B", 3: "SIG"}, "vias": dict(vias or {}), "uuid_net": {},
            "zones": [{"uuid": u, "net": net, "net_name": ["", "GND", "B", "SIG"][net], "layers": [names[L]], "priority": 0,
                       "min_thickness": 100000, "clearance": 200000, "island_mode": 1, "island_area_min": None, "keepout": False,
                       "outline": [ring], "fills": [{"layer": names[L], "island": False, "lazy": Pts(ring)}]}
                      for (u, net, L, ring) in zones]}


def routes_of(tracks=(), vias=()):
    return {"tracks": [dict(t) for t in tracks], "vias": [dict(v) for v in vias], "arcs": [], "open": [], "stats": {}}


def tr(net, L, a, b, flags=""):
    return {"net": net, "layer": L, "pid": 0, "width": 150000, "flags": flags, "a": a, "b": b}


def vtool():
    VD = {"violations": [{"type": "via_dangling", "items": [{"uuid": "u0"}]}], "unconnected_items": []}
    via = {"net": 2, "sid": 0, "x": 0, "y": 0, "dia": 450000, "drill": 100000, "flags": ""}
    zone = [("zB", 2, 0, sq(-2 * MM, -2 * MM, 2 * MM, 2 * MM))]

    def run(tracks, flags="", pads=(), zones=zone):
        board = syn_board(zones=zones, pads=pads)
        pcb = syn_pcb(zones=zones, vias={"u0": {"net": 2, "x": 0, "y": 0}})
        ctx = R.Ctx(board, routes_of(tracks, [dict(via, flags=flags)]), pcb, VD, 0, None, None)
        rec = []
        ops = R.v_pass(ctx, rec)
        return ops, rec
    one = [tr(2, 0, (0, 0), (MM, 0)), tr(2, 0, (0, 0), (0, MM))]
    ops, rec = run(one)
    check(len(ops) == 1 and ops[0]["del_v"] == [0] and rec[0].get("contact_layers") == [0], "V: tracks and own-net fill on one layer: dropped %r" % rec)
    ops, rec = run(one, zones=())
    check(len(ops) == 1, "V: tracks on one layer, no zone: dropped %r" % rec)
    ops, rec = run(one + [tr(2, 3, (0, 0), (MM, 0))])
    check(not ops and rec[0]["why"] == "own-net copper on two layers", "V: a second-layer track: kept %r" % rec)
    ops, rec = run(one, pads=[(2, 3, 0, 0)])
    check(not ops and rec[0]["why"] == "own-net copper on two layers", "V: an own-net pad on another layer: kept %r" % rec)
    ops, rec = run(one, flags="F")
    check(not ops and rec[0]["why"] == "not movable", "V: flag F: kept %r" % rec)
    ops, rec = run([tr(2, 0, (100000, 0), (MM, 0)), tr(2, 0, (0, 0), (0, MM))])
    check(not ops and rec[0]["why"] == "a track meets the land off centre", "V: a track end off the centre (not joined without it): kept %r" % rec)


def stool():
    """S on a synthetic layer: GND live zone G1 (pad) | zone B of another net | GND patch G2 (no pad, the island). The
    strap crosses B: with B's pad only above the strap the part of B below it dies (refused); with a pad below too
    the strap is kept"""
    G1 = ("zG1", 1, 0, sq(int(0.2 * MM), 0, int(1.4 * MM), 3 * MM))
    B = ("zB", 2, 0, sq(int(1.6 * MM), 0, int(2.8 * MM), 3 * MM))
    G2 = ("zG2", 1, 0, sq(3 * MM, int(1.2 * MM), 4 * MM, int(2.2 * MM)))
    drc = {"violations": [{"type": "isolated_copper", "items": [{"uuid": "zG2"}]}], "unconnected_items": []}
    out = {}
    for name, pads in (("split", [(1, 0, int(0.8 * MM), int(1.5 * MM)), (2, 0, int(2.2 * MM), int(2.7 * MM))]),
                       ("kept", [(1, 0, int(0.8 * MM), int(1.5 * MM)), (2, 0, int(2.2 * MM), int(2.7 * MM)), (2, 0, int(2.2 * MM), int(0.3 * MM))])):
        board = syn_board(zones=[G1, B, G2], pads=pads)
        pcb = syn_pcb(zones=[G1, B, G2])
        pl = R.plan(board, routes_of(), pcb, drc, 0)
        out[name] = pl
        isl = pl["islands"][0] if pl["islands"] else {}
        stl = [t for t in isl.get("tools", []) if t.get("tool") == "S"]
        if name == "split":
            check(not pl["ops"] and stl and stl[0].get("cured") and stl[0].get("fresh") and isl.get("why") == "no cure",
                  "S: the displaced fill of another net splits: refused %r" % isl)
        else:
            ok = len(pl["ops"]) == 1 and pl["ops"][0]["kind"] == "S"
            check(ok, "S: kept when nothing dies %r" % isl)
            if ok:
                op = pl["ops"][0]
                ends = (op["add_t"][0]["a"], op["add_t"][-1]["b"])
                from shapely.geometry import Point, Polygon
                w = op["add_t"][0]["width"]
                in_g1 = Polygon(G1[3]).buffer(-w / 2.0).contains(Point(ends[0]))
                in_g2 = Polygon(G2[3]).buffer(-w / 2.0).contains(Point(ends[1]))
                check(w == 150000 and op["add_t"][0]["pid"] == 0 and in_g1 and in_g2
                      and R.seg_len([(t["a"], t["b"]) for t in op["add_t"]]) <= R.S_MAX_LEN,
                      "S: both ends inside fill by half the width, class width %r" % (ends,))
    # width = max(class width, min_connection)
    board = syn_board(zones=[G1, B, G2], pads=[(1, 0, int(0.8 * MM), int(1.5 * MM)), (2, 0, int(2.2 * MM), int(2.7 * MM)),
                                               (2, 0, int(2.2 * MM), int(0.3 * MM))])
    pl = R.plan(board, routes_of(), syn_pcb(zones=[G1, B, G2]), drc, 200000)
    check(pl["ops"] and all(t["width"] == 200000 for t in pl["ops"][0]["add_t"]), "S: min_connection above the class width sets the width")
    # determinism: two plans byte-equal
    pl2 = R.plan(board, routes_of(), syn_pcb(zones=[G1, B, G2]), drc, 200000)
    check(json.dumps(pl, sort_keys=True) == json.dumps(pl2, sort_keys=True), "plan determinism (synthetic)")
    # the deadline: a plan past it says wall_bound and holds no op
    pl3 = R.plan(board, routes_of(), syn_pcb(zones=[G1, B, G2]), drc, 0, deadline=0.0, clock=lambda: 1.0)
    check(pl3["wall_bound"] and pl3["ops"] == [], "plan: past its deadline: wall_bound, no op")
    # exact legality: a new track at the clearance passes, 1 nm closer fails
    board = syn_board(pads=[(3, 0, 0, 0)])
    sc = R.Scene(board, routes_of(), R.Rules(board))
    y_ok = 150000 + 125000 + 75000
    ok1 = R.check_track(sc, 1, 0, 150000, (-MM, y_ok), (MM, y_ok), 125000, 125000)[0]
    ok2 = R.check_track(sc, 1, 0, 150000, (-MM, y_ok - 1), (MM, y_ok - 1), 125000, 125000)[0]
    check(ok1 and not ok2, "legality: exact at the clearance")


# ---------------------------------------------------------------- the keep rule
def keep_table():
    best = {"unconnected": 171, "drc_route_errors": 0, "drc_by_type": {"warning:isolated_copper": 3, "warning:via_dangling": 1,
            "error:clearance": 0}, "c2_drc_clean_pipeline": False, "c3_vias_wl": False, "ref_unconnected": 0}
    cells = {"pg|bga": 1, "pg|out": 2, "sig|bga": 3, "sig|out": 4}

    def r2(iso=0, vd=0, u=171, clr=0, cap=None, **kw):
        r = {"unconnected": u, "drc_route_errors": 0,
             "drc_by_type": {"warning:isolated_copper": iso, "warning:via_dangling": vd, "error:clearance": clr},
             "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "ref_unconnected": 999}
        if cap:
            r["drc_capped_types"] = cap
        r.update(kw)
        return r

    def ex(ca=None, ua=None, nets=("SYS_SDA",)):
        return {"cells_a": ca or dict(cells), "cells_b": dict(cells), "unc_a": ua or {"SYS_SDA": 1}, "unc_b": {"SYS_SDA": 1},
                "nets": list(nets)}
    check(P._relay_keep(r2(), best, ex()) == (True, None), "keep: all four lower, nothing else up")
    check(not P._relay_keep(r2(clr=1), best, ex())[0], "keep: islands lower but another type higher: refused")
    check(not P._relay_keep(r2(u=172), best, ex())[0], "keep: U higher: refused")
    check(not P._relay_keep(r2(), best, ex(ca=dict(cells, **{"sig|out": 5})))[0], "keep: sig cell higher with U equal: refused")
    check(not P._relay_keep(r2(), best, ex(ua={"SYS_SDA": 2}))[0], "keep: a touched net's unconnected count higher: refused")
    check(P._relay_keep(r2(), best, ex(ua={"SYS_SDA": 1, "OTHER": 9}))[0], "keep: an untouched net is not read here")
    check(not P._relay_keep(r2(iso=3, vd=1), best, ex())[0] and P._relay_keep(r2(iso=3, vd=0), best, ex())[0],
          "keep: isolated_copper + via_dangling strictly lower")
    check(not P._relay_keep(r2(cap=["error:clearance"]), best, ex())[0], "keep: a capped copper type: refused")
    # no judge-side input: the rule's result does not move with c2 / c3 / ref_* / human_* fields
    flip = r2(c2_drc_clean_pipeline=False, c3_vias_wl=False, ref_unconnected=0, human_vias=1)
    check(P._relay_keep(flip, best, ex()) == P._relay_keep(r2(), best, ex()), "keep: judge-side fields not read")
    import inspect
    for fn in (P._relay_keep, P._pour_relay, P._s6_relay_slot):
        src = inspect.getsource(fn)
        src = src[src.index('"""', src.index('"""') + 3) + 3:] if '"""' in src else src   # code after the docstring
        bad = [t for t in ("ref_", "c1_", "c2_", "c3_", "c5_", "all4", "human_", "row.json") if t in src]
        check(not bad, "no judge-side key in %s: %r" % (fn.__name__, bad))
    with open(os.path.join(HERE, "pour_relay.py"), encoding="utf-8") as f:
        psrc = f.read()
    bad = [t for t in ("ref_", "c2_", "c3_", "human_", "row.json", "out_stats", "judge") if t in psrc]
    check(not bad, "pour_relay.py names no judge-side input %r" % bad)


# ---------------------------------------------------------------- pipeline._pour_relay on a fake work dir
OPS = [{"kind": "R1", "island": 1, "zone": "zb", "layer": 7, "area": 0.62, "nets": ["UART0_CTS"], "del_t": [1], "del_v": [],
        "add_t": [{"net": 2, "layer": 1, "pid": 0, "width": 150000, "a": (0, 500000), "b": (500000, 500000)},
                  {"net": 2, "layer": 1, "pid": 0, "width": 150000, "a": (500000, 500000), "b": (1000000, 500000)}], "add_v": []},
       {"kind": "V", "island": None, "zone": None, "layer": None, "area": 0.0, "nets": ["+3V3"], "del_t": [], "del_v": [0],
        "add_t": [], "add_v": []}]
PLAN = {"ops": OPS, "islands": [{"zone": "zb", "layer": 7, "how": "kicad_flag", "area_mm2": 0.62, "cure": "R1"}], "skipped": [],
        "counts": {"what_ifs": {"R1": 5}}, "wall_bound": False}
BOARD = {"nets": [{"name": ""}, {"name": "+3V3"}, {"name": "UART0_CTS"}], "zones": [], "pads": [], "fps": [], "holes": []}


def row0(iso=3, vd=1):
    return {"unconnected": 171, "drc_route_errors": 0,
            "drc_by_type": {"warning:isolated_copper": iso, "warning:via_dangling": vd, "error:clearance": 0},
            "time_s": 1000.0, "t_signoff_s": 20.0, "s6_anchor": {"ran": True}}


def res_row(ops, iso=None, u=171, clearance=0):
    k = set(ops)
    return {"unconnected": u, "drc_route_errors": 0,
            "drc_by_type": {"warning:isolated_copper": 3 - (1 if "R1" in k else 0) if iso is None else iso,
                            "warning:via_dangling": 0 if "V" in k else 1, "error:clearance": clearance},
            "t_signoff_s": 21.0}


def setup(base_unc=()):
    wd = tempfile.mkdtemp(prefix="pr_", dir=TMPBASE)
    with open(os.path.join(wd, "opt.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write(ROUTES)
    with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii", newline="\n") as f:
        f.write("before\n")
    with open(os.path.join(wd, "out.kicad_pro"), "w", encoding="ascii", newline="\n") as f:
        f.write("{}\n")
    os.makedirs(os.path.join(wd, "drc"))
    with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii") as f:
        f.write(json.dumps({"before": 1, "unconnected_items": list(base_unc)}) + "\n")
    return wd


def snapshot(wd):
    out = {}
    for root, _dirs, files in os.walk(wd):
        for n in files:
            p = os.path.join(root, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, wd)] = f.read()
    return out


def ops_in(text):
    k = []
    if "T 2 1 0 150000 - 0 500000 500000 500000" in text:
        k.append("R1")
    if V0 not in text:
        k.append("V")
    return tuple(k)


def run_case(name, plan_res=PLAN, result_of=None, row=None, room=1e9, det_budget=None, s6_nom=None, plan_exc=None,
             signoff_exc=None, signoff_exc_at=None, viol=None, unc_of=None, base_unc=(), rc_of=None):
    wd = setup(base_unc)
    before = snapshot(wd)
    calls = {"plan": 0, "signoff": [], "where": [], "checks": [], "deadline": None}

    def fake_plan(board, routes, pcb, drc, min_conn, deadline=None, clock=None):
        calls["plan"] += 1
        calls["deadline"] = deadline
        check(len(routes["tracks"]) == 3 and min_conn == 0 and drc.get("before") == 1, "%s: plan inputs" % name)
        if plan_exc is not None:
            raise plan_exc
        return json.loads(json.dumps(plan_res))

    def fake_check(pcbr, board_file, routes, report, log, wd_):
        with open(routes, encoding="ascii") as f:
            text = f.read()
        k = ops_in(text)
        calls["checks"].append(k)
        rc = rc_of(k) if rc_of else 0
        log.append({"cmd": ["pcbr.exe", "check"], "rc": rc})   # _run's log entry (the rc the step reads)
        if rc not in (0, 1):
            return None   # as _stitch_check: rc outside (0, 1) -> None
        c = Counter({("clearance", "P1", "P2", "F.Cu"): 1})
        if viol and viol in k:
            c[("clearance", "T3", "P9", "In1.Cu")] += 1
        return c

    def fake_signoff(wd_, orig, routes_path, time_s=None, out=None, judge_dir=None, where="S6"):
        with open(routes_path, encoding="ascii") as f:
            text = f.read()
        k = ops_in(text)
        calls["signoff"].append(k)
        calls["where"].append(where)
        check(routes_path == os.path.join(wd, "opt_pr.routes"), "%s: sign-off routes" % name)
        with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii", newline="\n") as f:
            f.write("after %r\n" % (k,))
        testkeep.rmtree(os.path.join(wd, "drc"))
        os.makedirs(os.path.join(wd, "drc"))
        with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii", newline="\n") as f:
            f.write(json.dumps({"after": list(k), "unconnected_items": (unc_of(k) if unc_of else [])}) + "\n")
        if signoff_exc is not None and (signoff_exc_at is None or len(calls["signoff"]) == signoff_exc_at):
            raise signoff_exc
        r = dict(result_of(k) if result_of else res_row(k))
        r["time_s"] = round(time_s + 20.0, 2)
        return r

    def fake_wall(row_, t_start, sign_s):
        rf = (lambda: room(calls)) if callable(room) else (lambda: room)   # a callable room: a clock that runs out
        return {"room": rf, "w_sign": lambda: 70.0, "sign_s": sign_s, "stopped": None, "end_s": 2940.0}

    def fake_parse(path):
        return {"nets": {1: "+3V3", 2: "UART0_CTS"}, "uuid_net": {"u1": 1, "u2": 2}, "zones": [], "vias": {}}

    old = (R.plan, P._stitch_check, signoff.signoff, P._stitch_wall, P.kicad_lock, pcbr_io.read_board, R.parse_pcb)
    R.plan, P._stitch_check, signoff.signoff, P._stitch_wall = fake_plan, fake_check, fake_signoff, fake_wall
    P.kicad_lock = contextlib.nullcontext
    pcbr_io.read_board = lambda path: BOARD
    R.parse_pcb = fake_parse
    res_exc = None
    kw6 = {}
    logl = []
    try:
        r = P._s6_relay_slot(wd, "orig.kicad_pcb", os.path.join(wd, "board.pcbr"), "pcbr.exe", row or row0(), logl, wd, "S6",
                             0.0, det_budget, s6_nom, kw6)
        rec = kw6.get("relay")
    except BaseException as e:  # noqa: BLE001
        if isinstance(e, Exception):
            raise
        r, rec, res_exc = None, None, e
    finally:
        R.plan, P._stitch_check, signoff.signoff, P._stitch_wall, P.kicad_lock, pcbr_io.read_board, R.parse_pcb = old
    after = snapshot(wd)
    with open(os.path.join(wd, "opt.routes"), encoding="ascii") as f:
        final = f.read()
    res = {"row": r, "rec": rec, "final": final, "calls": calls, "exc": res_exc, "before": before, "after": after, "log": logl,
           "pre": os.path.exists(os.path.join(wd, "opt_pr_pre.routes")),
           "same": all(after.get(k) == v for k, v in before.items())}
    testkeep.rmtree(wd, ignore_errors=True)
    return res


def pipeline_cases():
    # 1. the guard: no isolated_copper -> no plan, no file read or written, no charge
    r = run_case("guard", row=row0(iso=0, vd=4), det_budget=1000.0, s6_nom=30.0)
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and r["calls"]["checks"] == [] and r["rec"]["why"] == "no isolated_copper"
          and r["rec"]["skipped"] is None and r["after"] == r["before"] and r["row"]["s6_relay"] is r["rec"]
          and r["rec"]["t_relay_det_s"] == 0.0 and r["row"]["t_relay_det_s"] == 0.0, "guard: %r" % r["rec"])
    masked = ("s6_relay", "t_relay_det_s", "time_s", "c5_time", "c5_m1", "all4_pipeline")
    check({k: v for k, v in r["row"].items() if k not in masked} == {k: v for k, v in row0(iso=0, vd=4).items() if k not in masked},
          "guard: the row is the row (V does not act without islands)")
    # 2. the batch kept: both ops in opt.routes, S6's own as opt_pr_pre.routes, the row the new sign-off's
    r = run_case("batch", det_budget=1000.0, s6_nom=30.0)
    check(r["calls"]["signoff"] == [("R1", "V")] and r["rec"]["kept"] and r["rec"]["ops_kept"] == 2 and r["rec"]["why"] is None,
          "batch: %r %r" % (r["calls"], r["rec"]))
    check(ops_in(r["final"]) == ("R1", "V") and r["pre"] and r["after"]["opt_pr_pre.routes"].decode() == ROUTES
          and "STAT pourrelay_ops 2" in r["final"] and r["after"]["out.kicad_pcb"] == b"after ('R1', 'V')\n", "batch: files")
    check(r["row"]["drc_by_type"]["warning:isolated_copper"] == 2 and r["rec"]["before"]["iso"] == 3 and r["rec"]["after"]["vd"] == 0
          and r["row"]["s6_anchor"] == {"ran": True} and r["calls"]["where"] == ["S6 relay"], "batch: row")
    check(r["rec"]["t_relay_det_s"] == P.RELAY_PLAN_DET_S + 2 * P.RELAY_CHECK_DET_S + 30.0 and r["calls"]["checks"] == [(), ("R1", "V")],
          "batch: det spend (plan + base and batch checks + one sign-off) %r" % r["rec"]["t_relay_det_s"])
    check(abs(r["row"]["time_s"] - (1000.0 + r["rec"]["s"])) < 0.02, "batch: time_s")
    check(r["calls"]["deadline"] is not None, "batch: the plan has a deadline")
    # 3. fallback: the batch raises clearance (R1's fault); V first alone is kept, then V + R1 refused
    r = run_case("fallback", result_of=lambda k: res_row(k, clearance=1 if "R1" in k else 0))
    check(r["calls"]["signoff"] == [("R1", "V"), ("V",), ("R1", "V")], "fallback: sign-offs %r" % r["calls"]["signoff"])
    check(r["rec"]["kept"] and r["rec"]["ops_kept"] == 1 and ops_in(r["final"]) == ("V",)
          and r["after"]["out.kicad_pcb"] == b"after ('V',)\n" and [t.get("kept") for t in r["rec"]["tries"]] == [False, True, False]
          and r["rec"]["tries"][0]["why"].startswith("drc type up: error:clearance"), "fallback: partial keep %r" % r["rec"]["tries"])
    # 4. a touched net's unconnected count up: refused (net read by uuid on our own board)
    r = run_case("unc_up", base_unc=[{"items": [{"uuid": "u1"}]}],
                 unc_of=lambda k: [{"items": [{"uuid": "u2" if "R1" in k else "u1"}]}])
    check(r["calls"]["signoff"] == [("R1", "V"), ("V",), ("R1", "V")] and ops_in(r["final"]) == ("V",)
          and "net unconnected up: UART0_CTS" in r["rec"]["tries"][0]["why"], "unc_up: %r" % r["rec"]["tries"])
    # 5. every attempt worse: nothing kept, every file as it was
    r = run_case("worse", result_of=lambda k: res_row(k, u=172))
    check(not r["rec"]["kept"] and len(r["calls"]["signoff"]) == 3 and r["final"] == ROUTES and not r["pre"] and r["same"]
          and r["row"]["unconnected"] == 171, "worse: %r" % r["rec"])
    # 6. put-back: a forced sign-off failure leaves every file byte-equal to before the step, the row the pre-step row
    r = run_case("signfail", signoff_exc=RuntimeError("kicad died"))
    check(r["same"] and r["rec"]["skipped"].startswith("relay skipped: sign-off failed at batch") and not r["rec"]["kept"]
          and r["row"]["unconnected"] == 171 and "error" not in r["row"] and r["row"]["drc_by_type"] == row0()["drc_by_type"],
          "signfail: %r" % r["rec"])
    r = run_case("signfail2", result_of=lambda k: res_row(k, clearance=1 if "R1" in k else 0), signoff_exc=RuntimeError("x"),
                 signoff_exc_at=3)
    check(r["same"] and r["rec"]["skipped"].startswith("relay skipped: sign-off failed at op 0"), "signfail after a keep: all back %r" % r["rec"])
    # 7. KicadRunStop passes on, the files put back first
    import kicad_step
    r = run_case("stop", signoff_exc=kicad_step.KicadRunStop("env_refused", "stop"))
    check(r["exc"] is not None and r["same"], "stop: passes on, files back")
    # 8. the pcbr check screen: the batch brings a new VIOL key (R1's); R1 alone does, V alone does not -> V signed
    r = run_case("screen", viol="R1")
    check(r["calls"]["checks"] == [(), ("R1", "V"), ("R1",), ("V",)] and r["calls"]["signoff"] == [("V",)]
          and r["rec"]["screened"] == 1 and ops_in(r["final"]) == ("V",), "screen: %r %r" % (r["calls"], r["rec"]))
    # 9. the plan cut at its deadline: nothing signed, nothing changed
    r = run_case("cut", plan_res=dict(PLAN, ops=[], wall_bound=True))
    check(r["calls"]["signoff"] == [] and r["same"] and r["rec"]["why"].startswith("plan cut at its deadline"), "cut: %r" % r["rec"])
    # 10. no cure: nothing signed
    r = run_case("nocure", plan_res=dict(PLAN, ops=[]))
    check(r["calls"]["signoff"] == [] and r["calls"]["checks"] == [] and r["same"] and r["rec"]["why"] == "no cure", "nocure")
    # 11. budgets: det short, room short, capped copper types: nothing runs
    r = run_case("det_short", det_budget=40.0, s6_nom=30.0)
    check(r["calls"]["plan"] == 0 and r["rec"]["skipped"].startswith("relay skipped: det budget") and r["same"], "det_short %r" % r["rec"])
    r = run_case("room_short", room=150.0)
    check(r["calls"]["plan"] == 0 and r["rec"]["skipped"].startswith("relay skipped: room") and r["same"], "room_short %r" % r["rec"])
    r = run_case("capped", row=dict(row0(), drc_capped_types=["warning:isolated_copper"]))
    check(r["calls"]["plan"] == 0 and r["rec"]["skipped"].startswith("relay skipped: copper types capped") and r["same"], "capped")
    # 12. det budget for one sign-off only after the batch: the per-op fallback stops ("cut"), nothing else runs
    nom = 30.0
    r = run_case("cut_fb", result_of=lambda k: res_row(k, clearance=1), det_budget=P.RELAY_PLAN_DET_S + 2 * P.RELAY_CHECK_DET_S + nom + 1.0,
                 s6_nom=nom)
    check(len(r["calls"]["signoff"]) == 1 and r["rec"]["cut"] and r["rec"]["cut"].startswith("det budget") and r["same"], "cut_fb %r" % r["rec"])
    # 13. a plan that raises: the step ends, the row stays
    r = run_case("planexc", plan_exc=ValueError("boom"))
    check(r["rec"]["why"] == "plan failed" and r["same"] and r["calls"]["signoff"] == [], "planexc")
    # 14. pcbr rc 3 (routes pcbr cannot load; director 11-26): every check's rc on the record; rc 3 at the base check
    # (the delivered opt.routes) or at the batch check stops the step at once, names the board and the file, signs
    # nothing, keeps nothing, leaves every file as it was, never reads as a pass
    r = run_case("batch_rc", det_budget=1000.0, s6_nom=30.0)
    check([c.get("rc") for c in r["rec"]["checks"]] == [0, 0] and "pcbr_rc3" not in r["rec"], "rc: every check's rc recorded %r" % r["rec"]["checks"])
    for name, at in (("rc3_base", ()), ("rc3_batch", ("R1", "V"))):
        r = run_case(name, rc_of=lambda k, at=at: 3 if k == at else 0)
        p3 = r["rec"].get("pcbr_rc3") or {}
        want = "base" if at == () else "batch"
        check(r["calls"]["signoff"] == [] and not r["rec"]["kept"] and r["same"] and r["final"] == ROUTES
              and r["calls"]["checks"] == ([()] if at == () else [(), ("R1", "V")])
              and p3.get("check") == want and p3.get("board", "").endswith("board.pcbr")
              and p3.get("routes", "").endswith("relay_check.routes")
              and r["rec"]["skipped"].startswith("relay skipped: pcbr rc 3 at the %s check: board " % want)
              and r["rec"]["why"] == r["rec"]["skipped"] and r["rec"]["checks"][-1]["rc"] == 3 and r["exc"] is None
              and r["row"]["unconnected"] == 171 and r["row"]["drc_by_type"] == row0()["drc_by_type"],
              "%s: %r" % (name, r["rec"]))
        check(p3.get("routes_from", "").endswith("opt.routes") if at == () else "opt.routes + the plan's ops (batch)" in p3.get("routes_from", ""),
              "%s: the file named %r" % (name, p3.get("routes_from")))
    # rc 3 at a per-op check (the screen's fallback) stops too
    r = run_case("rc3_op", viol="R1", rc_of=lambda k: 3 if k == ("V",) else 0)
    check(r["calls"]["checks"] == [(), ("R1", "V"), ("R1",), ("V",)] and r["calls"]["signoff"] == [] and r["same"]
          and (r["rec"].get("pcbr_rc3") or {}).get("check") == "op 1" and not r["rec"]["kept"], "rc3_op: %r" % r["rec"])
    # an rc other than 0 / 1 / 3 (a failed check): the step ends as before, the rc on the record
    r = run_case("rc2_base", rc_of=lambda k: 2 if k == () else 0)
    check(r["rec"]["why"] == "pcbr check failed (base)" and r["rec"]["checks"][-1]["rc"] == 2 and "pcbr_rc3" not in r["rec"]
          and r["same"], "rc2_base: %r" % r["rec"])
    # 15. STITCH's wall room in the per-op screen (director 11-26): the room runs out after the third check (base,
    # batch, op 0); the loop stops before op 1's check with a "room" cut; no sign-off past the room; the pre-relay row,
    # every file as it was
    late = lambda c: 1e9 if len(c["checks"]) < 3 else 10.0  # noqa: E731
    r = run_case("room_screen", viol="R1", room=late)
    check(r["calls"]["checks"] == [(), ("R1", "V"), ("R1",)] and r["calls"]["signoff"] == [] and r["same"]
          and r["final"] == ROUTES and not r["rec"]["kept"] and r["rec"]["screened"] == 0
          and (r["rec"]["cut"] or "") == "room 10 s < 70 s at the check of op 1" == r["rec"].get("screen_cut")
          and r["row"]["unconnected"] == 171 and r["row"]["drc_by_type"] == row0()["drc_by_type"],
          "room_screen: %r %r" % (r["calls"], r["rec"]))
    # op 0 screened in, the room gone at op 1: sign() refuses on room too (its own cut), nothing signed, the row as before
    r = run_case("room_screen_sign", viol="V", room=late)
    check(r["calls"]["checks"] == [(), ("R1", "V"), ("R1",)] and r["calls"]["signoff"] == [] and r["same"]
          and r["final"] == ROUTES and not r["rec"]["kept"] and r["rec"]["screened"] == 1
          and r["rec"].get("screen_cut") == "room 10 s < 70 s at the check of op 1"
          and (r["rec"]["cut"] or "").startswith("room 10 s < 70 s at batch") and r["rec"]["why"] == r["rec"]["cut"]
          and r["row"]["unconnected"] == 171 and not r["pre"], "room_screen_sign: %r %r" % (r["calls"], r["rec"]))
    # the det-budget break in the same loop still holds: plan + base + batch spent 20 s of 50, 30 s left < 5 + 30
    r = run_case("det_screen", viol="R1", det_budget=50.0, s6_nom=30.0)
    check(r["calls"]["checks"] == [(), ("R1", "V")] and r["calls"]["signoff"] == [] and r["same"]
          and (r["rec"]["cut"] or "") == "det budget: 30.0 s left at the check of op 0" and "screen_cut" not in r["rec"]
          and not r["rec"]["kept"], "det_screen: %r %r" % (r["calls"], r["rec"]))
    # with room to spare the loop is as before (case 8's screen): no cut
    r = run_case("room_screen_ok", viol="R1", room=lambda c: 1e9)
    check(r["calls"]["checks"] == [(), ("R1", "V"), ("R1",), ("V",)] and r["calls"]["signoff"] == [("V",)]
          and r["rec"]["cut"] is None and "screen_cut" not in r["rec"], "room_screen_ok: %r" % r["rec"])


def switch_and_source():
    for v, on in ((None, False), ("1", True), (" 1 ", True), ("2", False), ("", False), ("true", False)):
        if v is None:
            os.environ.pop("PCBR_POUR_RELAY", None)
        else:
            os.environ["PCBR_POUR_RELAY"] = v
        check(P._pour_relay_on() is on and P._pour_relay_sig() == ("|pr" if on else ""), "switch %r" % v)
    os.environ.pop("PCBR_POUR_RELAY", None)
    with open(os.path.join(HERE, "pipeline.py"), encoding="utf-8") as f:
        src = f.read()
    i_pa = src.find("_pour_anchor_on():   # POUR_ANCHOR: after the snap")
    i_pr = src.find("_pour_relay_on():   # POUR_RELAY: after the anchor")
    i_mark = src.find('mark("S6", sig6', i_pr)
    check(0 < i_pa < i_pr < i_mark, "source: the relay block after the anchor block, before S6's mark")
    check('+ ([os.path.join(HERE, "pour_relay.py")] if _pour_relay_on() else [])' in src
          and "_pour_anchor_sig() + MODE_SIG + _snap_octfix_sig() + _pour_relay_sig()" in src,
          "source: S6's signature (file and token, on only; '|pr' after SNAPTAG's '|snoct')")
    check('- float(row.get("t_snap_det_s") or 0.0) - float(row.get("t_anchor_det_s") or 0.0)' in src
          and "det6r, S6_NOM[tier], kw6)" in src, "source: the anchor's budget less the anchor's spend")
    check('row["t_det_s"] = round(row["t_det_s"] + (row.get("t_relay_det_s") or 0.0), 2)' in src, "source: t_det_s holds the step's spend")
    check(src.count("= _pour_relay(wd,") == 1 and src.count("= _s6_relay_slot(wd,") == 1 and "\nimport pour_relay" not in src
          and src.count("    import pour_relay\n") == 2, "source: one call; imported inside the step only")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_")}
    out = subprocess.run([sys.executable, "-I", "-B", "-c",
                          "import sys; sys.path.insert(0, %r); %s import pipeline as P; "
                          "print(int('pour_relay' in sys.modules), repr(P._pour_relay_sig()))"
                          % (HERE, ("sys.path.insert(0, %r);" % HARN_ARG) if HARN_ARG else "")],
                         capture_output=True, text=True, env=env)   # no timeout: nothing here ever kills a process
    check(out.stdout.strip() == "0 ''", "off: nothing imported, sig empty %r %r" % (out.stdout, out.stderr[-300:]))


# ---------------------------------------------------------------- H40 Q3bA (the pull's work files, read only)
E1 = [(3, (112.575, 101.500), (112.575, 103.625)), (3, (112.575, 103.625), (112.775, 103.825)),
      (5, (112.775, 103.825), (114.950, 103.825)), (5, (114.950, 103.825), (115.400, 104.275)),
      (5, (115.400, 104.275), (115.400, 104.300)), (5, (115.400, 104.300), (115.450, 104.350)),
      (5, (115.450, 104.350), (115.450, 104.400)), (5, (115.450, 104.400), (115.475, 104.425)),
      (5, (115.475, 104.425), (115.475, 104.975)), (5, (115.475, 104.975), (115.450, 105.000))]
E2 = [(7, (112.700, 89.375), (112.600, 89.475)), (7, (112.600, 89.475), (112.600, 92.775)), (7, (112.600, 92.775), (112.700, 92.875))]
E3 = [(114.850, 89.300), (115.000, 89.150), (115.200, 89.150), (115.225, 89.175), (115.325, 89.175), (115.350, 89.200),
      (115.400, 89.200), (115.450, 89.250), (115.475, 89.250), (115.525, 89.300), (115.525, 89.325)]


def _segs(op):
    return [(t["layer"], (t["a"][0] / 1e6, t["a"][1] / 1e6), (t["b"][0] / 1e6, t["b"][1] / 1e6)) for t in op["add_t"]]


def h40(d):
    board = pcbr_io.read_board(os.path.join(d, "board.pcbr"))
    routes = pcbr_io.read_routes(os.path.join(d, "opt.routes"))
    pcb = R.parse_pcb(os.path.join(d, "out.kicad_pcb"))
    with open(os.path.join(d, "drc", "drc.json"), encoding="utf-8") as f:
        drc = json.load(f)
    mc = R.min_connection_nm(os.path.join(d, "out.kicad_pro"))
    pl = R.plan(board, routes, pcb, drc, mc)
    pl2 = R.plan(board, routes, pcb, drc, mc)
    check(json.dumps(pl, sort_keys=True) == json.dumps(pl2, sort_keys=True), "H40: two plans byte-equal")
    by = {op["kind"]: op for op in pl["ops"]}
    check(sorted(by) == ["R1", "R2", "S", "V"] and len(pl["ops"]) == 4 and not pl["wall_bound"], "H40: one op per tool %r" % sorted(by))
    if "R2" in by:
        v = by["R2"]["add_v"]
        check(by["R2"]["del_t"] == [4355, 5376, 5377, 5379] and _segs(by["R2"]) == E1 and len(v) == 1
              and (v[0]["x"], v[0]["y"], v[0]["dia"], v[0]["drill"]) == (112775000, 103825000, 450000, 100000),
              "H40 E1: the SYS_SDA hop re-laid as P1b with the via at (112.775, 103.825)")
    if "R1" in by:
        check(by["R1"]["del_t"] == [5438] and _segs(by["R1"]) == E2, "H40 E2: T5438 slid to x = 112.600")
    if "V" in by:
        check(by["V"]["del_v"] == [843], "H40 E4: V843 dropped")
    if "S" in by:
        s = by["S"]
        pts = [(t["a"][0] / 1e6, t["a"][1] / 1e6) for t in s["add_t"]] + [(s["add_t"][-1]["b"][0] / 1e6, s["add_t"][-1]["b"][1] / 1e6)]
        check(all(t["layer"] == 1 and t["width"] == 150000 and t["pid"] == 2 and t["net"] == 1 for t in s["add_t"])
              and pts[-1] == E3[-1] and R.seg_len([(t["a"], t["b"]) for t in s["add_t"]]) <= R.S_MAX_LEN,
              "H40 E3: a GND strap on In1 at the class width into the patch at (115.525, 89.325) %r" % (pts,))
        print("INFO H40 strap: %s (M1's E3: %s)" % (pts, E3))
    isl = {r["zone"][:8]: r for r in pl["islands"]}
    p1 = isl.get("89542fa8", {})
    r1 = [t for t in p1.get("tools", []) if t.get("tool") == "R1"]
    n_r1 = sum(1 for r in pl["islands"] for t in r.get("tools", []) if t.get("tool") == "R1"
               for s in t.get("shifts", "").split() if s.split(":")[1] not in ("illegal", "cap"))
    check(p1.get("cure") == "R2" and r1 and all(t.get("precheck") != "ok" and "shifts" not in t for t in r1)
          and pl["counts"]["what_ifs"]["R1"] == n_r1 and pl["counts"]["what_ifs"]["R2"] >= 1,
          "H40: piece 1 fails the strip pre-check (no R1 what-if) and reaches R2 with the caps in force %r" % (pl["counts"],))
    check(all(r.get("self_check", {}).get("iou_min", 0) >= R.SELF_IOU for r in pl["islands"]), "H40: the replica matches the saved fill")
    with open(os.path.join(d, "opt.routes"), encoding="ascii") as f:
        text = f.read()
    out = R.apply_ops_routes(text, pl["ops"])
    p = _tmpfile(out)
    r2 = pcbr_io.read_routes(p)
    check(len(r2["tracks"]) == len(routes["tracks"]) - 5 + len(by.get("R2", {}).get("add_t", [])) + 3 + len(by.get("S", {}).get("add_t", []))
          and len(r2["vias"]) == len(routes["vias"]), "H40: the edited routes read back (T %d, V %d)" % (len(r2["tracks"]), len(r2["vias"])))
    print("INFO H40 plan counts %s" % (pl["counts"],))


def main():
    pure()
    precheck()
    vtool()
    stool()
    keep_table()
    pipeline_cases()
    switch_and_source()
    if H40:
        h40(H40)
    print("RESULT test_pour_relay checks=%d fails=%d" % (N_CHECKS[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
