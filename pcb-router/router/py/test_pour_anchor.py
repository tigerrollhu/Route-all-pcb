"""PCBR_POUR_ANCHOR: pour_anchor's routes edit, pairs check, counts and spot finding (s6_local's synthetic JScene, no
KiCad), and pipeline._pour_anchor's plan / sign-off / keep / put-back / per-item fallback / budgets on a fake work dir
(no pcbr, no KiCad: the plan step and signoff.signoff are fakes).

  python -I -B test_pour_anchor.py [<harness dir>] [--tmp <dir on D:>]

The harness dir (kicad_env, evaluate) only has to be importable; default: ..\\..\\harness beside the router, or the
argument. Every case writes into a fresh folder under --tmp (default: the system temp). PCBR_TEST_KEEP=1 (py/testkeep.py;
it needs a --tmp on D:): nothing is deleted, the suite's own removals and the production code's in the suite's work dirs
are set aside. Prints one line per failed check and a RESULT line; exit 1 on any failure.
"""
import contextlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testkeep  # noqa: E402  PCBR_TEST_KEEP=1: set aside, never delete; read before PCBR_* is cleared
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
TMPBASE = sys.argv[sys.argv.index("--tmp") + 1] if "--tmp" in sys.argv else None
if TMPBASE in ARGS:
    ARGS.remove(TMPBASE)
HARN_ARG = ARGS[0] if ARGS else None
if HARN_ARG:
    sys.path.insert(0, HARN_ARG)
for k in [k for k in os.environ if k.startswith("PCBR_") and k != testkeep.ENV]:
    os.environ.pop(k)
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_pour_anchor", TMPBASE)
if testkeep.KEEP:   # the production code's own removals in the suite's work dirs are set aside too
    shutil.rmtree, os.remove, os.unlink = testkeep.rmtree, testkeep.remove, testkeep.remove
import kicad_step  # noqa: E402
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import pour_anchor as A  # noqa: E402
import s6_local as L6  # noqa: E402
import signoff  # noqa: E402

FAILS = []
N_CHECKS = [0]


def check(cond, msg):
    N_CHECKS[0] += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL", msg)


HEAD = "PCBR-ROUTES 1\nSOURCE 0000000000000001\nSTAGE opt\n"
T0 = "T 1 0 -1 100000 - 0 0 1000000 0"
T1 = "T 2 1 -1 100000 - 0 500000 1000000 500000"
V0 = "V 1 0 1000000 0 450000 200000 -"
ROUTES = HEAD + "\n".join([T0, V0, T1]) + "\nARC 1 1 500000 600000\nVFLASH 0 0 1\nSTAT x 1\nEND\n"
VIA_A = {"net": 1, "sid": 0, "x": 5000000, "y": 5000000, "dia": 450000, "drill": 200000}
VIA_B = {"net": 1, "sid": 0, "x": 9000000, "y": 5000000, "dia": 450000, "drill": 200000}


# ---------------------------------------------------------------- pure parts
def pure():
    check(A.iso_count({"drc_by_type": {"warning:isolated_copper": 2, "error:isolated_copper": 3, "warning:track_dangling": 9}}) == 5
          and A.iso_count({}) == 0 and A.iso_count({"drc_by_type": None}) == 0, "iso_count")
    d = tempfile.mkdtemp(prefix="pafx_", dir=TMPBASE)
    try:
        fp = os.path.join(d, "drc.json")
        with open(fp, "w", encoding="utf-8") as f:
            json.dump({"violations": [{"type": "isolated_copper", "severity": "warning", "items": [{"uuid": "z1"}]},
                                      {"type": "isolated_copper", "severity": "error", "items": [{"uuid": "z1"}]},
                                      {"type": "isolated_copper", "items": [{"uuid": "z2"}]},
                                      {"type": "isolated_copper", "items": []},
                                      {"type": "clearance", "items": [{"uuid": "z1"}]}]}, f)
        check(A.drc_iso_zones(fp) == {"z1": 2, "z2": 1}, "drc_iso_zones: %r" % A.drc_iso_zones(fp))
        # the routes edit: V records after the last copper record, nothing else moved, STAT before END
        t = A.apply_vias_routes(ROUTES, [VIA_A, VIA_B])
        lines = t.split("\n")
        old = ROUTES.split("\n")
        i_vf = lines.index("VFLASH 0 0 1")
        check(lines[i_vf + 1] == "V 1 0 5000000 5000000 450000 200000 -" and lines[i_vf + 2] == "V 1 0 9000000 5000000 450000 200000 -",
              "apply: the V records after the last copper record: %r" % lines[i_vf:i_vf + 3])
        check([x for x in lines if not x.startswith("V 1 0 5000000") and not x.startswith("V 1 0 9000000")
               and x != "STAT pouranchor_vias 2"] == old, "apply: every other line as it was")
        check(t.endswith("STAT x 1\nSTAT pouranchor_vias 2\nEND\n"), "apply: STAT before END")
        rp = os.path.join(d, "x.routes")
        with open(rp, "w", encoding="ascii", newline="\n") as f:
            f.write(t)
        r = pcbr_io.read_routes(rp)
        check(len(r["vias"]) == 3 and len(r["tracks"]) == 2 and r["stats"].get("pouranchor_vias") == 2, "apply: parses %r" % r["stats"])
        check(A.apply_vias_routes(HEAD + T0 + "\n", [VIA_A]) == HEAD + T0 + "\nV 1 0 5000000 5000000 450000 200000 -\nSTAT pouranchor_vias 1\n",
              "apply: no END")
        check(A.apply_vias_routes(ROUTES, []).count("STAT pouranchor_vias 0") == 1, "apply: no via")
    finally:
        testkeep.rmtree(d, ignore_errors=True)
    # pairs: a centre closer than 500 nm to a routes via, a board round hole or an earlier new via
    board = {"holes": [{"shape": ("C", 7000000, 7000000, 300000)}, {"shape": ("K", 0, 0, 10, 10, 5)}]}
    check(A.pairs_added(board, ROUTES, [VIA_A]) == 0, "pairs: none")
    check(A.pairs_added(board, ROUTES, [dict(VIA_A, x=1000300, y=0)]) == 1, "pairs: on a routes via")
    check(A.pairs_added(board, ROUTES, [dict(VIA_A, x=1000500, y=0)]) == 0, "pairs: 500 nm is apart (strict <)")
    check(A.pairs_added(board, ROUTES, [dict(VIA_A, x=7000000, y=7000400)]) == 1, "pairs: on a board hole")
    check(A.pairs_added(board, ROUTES, [VIA_A, dict(VIA_A, x=5000100)]) == 1, "pairs: two new vias")
    # interior_pick
    import numpy as np
    m = np.zeros((9, 9), dtype=bool)
    check(A.interior_pick(m) is None, "pick: empty")
    m[4, 6] = True
    check(A.interior_pick(m) == (4, 6), "pick: one node")
    m = np.zeros((9, 11), dtype=bool)
    m[1:8, 1:10] = True
    check(A.interior_pick(m) == (4, 5), "pick: a rectangle's centre %r" % (A.interior_pick(m),))
    m = np.zeros((10, 10), dtype=bool)
    m[1:9, 1:3] = True
    m[6:9, 1:9] = True
    pk = A.interior_pick(m)
    check(pk is not None and m[pk] and A.interior_pick(m) == pk, "pick: an L shape, inside and deterministic %r" % (pk,))
    # the keep rule
    best = {"unconnected": 5, "drc_route_errors": 0, "drc_by_type": {"warning:isolated_copper": 3, "error:clearance": 1}}
    ok = {"unconnected": 5, "drc_route_errors": 0, "drc_by_type": {"warning:isolated_copper": 1, "error:clearance": 1}}
    check(P._anchor_keep(ok, best) == (True, None), "keep: iso down, nothing up")
    k, why = P._anchor_keep(dict(ok, unconnected=6), best)
    check(not k and why.startswith("unconnected"), "keep: U up %r" % why)
    k, why = P._anchor_keep(dict(ok, drc_route_errors=1), best)
    check(not k and why.startswith("route errs"), "keep: route errs up %r" % why)
    k, why = P._anchor_keep(dict(ok, drc_by_type={"warning:isolated_copper": 1, "error:clearance": 2}), best)
    check(not k and why.startswith("drc type up: error:clearance"), "keep: a rise elsewhere %r" % why)
    k, why = P._anchor_keep(dict(ok, drc_by_type={"warning:isolated_copper": 3, "error:clearance": 1}), best)
    check(not k and why == "isolated_copper 3 not below 3", "keep: iso not down %r" % why)
    k, why = P._anchor_keep(dict(ok, drc_by_type=None), best)
    check(not k and why == "no drc_by_type", "keep: no drc_by_type %r" % why)


# ---------------------------------------------------------------- spot finding on synthetic scenes
MM = 1000000


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def rules(n_layers=3, vcap=-1):
    names = ["F.Cu"] + ["In%d.Cu" % k for k in range(1, n_layers - 1)] + ["B.Cu"]
    b = {"layers": [{"kicad_id": k, "name": nm, "type": "signal", "role": "S"} for k, nm in enumerate(names)],
         "spans": [{"top": 0, "bot": n_layers - 1, "kind": "through"}],
         "nets": [{"name": "", "cls": 0, "vcap": -1, "kind": "X"}, {"name": "GND", "cls": 0, "vcap": vcap, "kind": "Z"},
                  {"name": "SIG", "cls": 0, "vcap": -1, "kind": "S"}],
         "rules": {"hole_clearance": 200000, "hole_to_hole": 250000, "copper_edge_clearance": 300000, "min_clearance": 100000,
                   "min_through_drill": 200000},
         "trackrules": [], "profiles": [],
         "viarules": [{"cls": 0, "sid": 0, "rid": 0, "dia": 450000, "drill": 200000, "clr": 100000, "hclr": 200000,
                       "h2h": 250000, "eclr": 300000}]}
    return L6.Rules(b)


def island(code, layer, rings, uuid):
    return {"kind": "island", "code": code, "layers": [layer], "rings": {str(layer): rings}, "uuid": uuid,
            "zmin": 250000, "zclr": 100000, "clr": 100000, "x": rings[0][0][0], "y": rings[0][0][1], "isl": 0}


def pad(code, layers, x, y, h=300000, uuid=None):
    return {"kind": "pad", "code": code, "layers": layers, "rings": {str(L): [sq(x - h, y - h, x + h, y + h)] for L in layers},
            "x": x, "y": y, "smd": True, "uuid": uuid or "p%d_%d" % (x, y), "clr": 100000}


def scene_of(items, clusters, extra_names=None):
    d = tempfile.mkdtemp(prefix="pasc_", dir=TMPBASE)
    fp = os.path.join(d, "scene.json")
    with open(fp, "w", encoding="utf-8") as f:
        json.dump({"outline": [sq(0, 0, 20 * MM, 20 * MM)], "items": items, "keepouts": [],
                   "clusters": {str(k): v for k, v in clusters.items()},
                   "names": dict({"1": "GND", "2": "SIG"}, **(extra_names or {}))}, f)
    return d, fp


def plan(items, clusters, drc_zones, n_layers=3, vcap=-1, via_count=None, flag_of=None):
    d, fp = scene_of(items, clusters)
    try:
        R = rules(n_layers, vcap)
        sc = L6.JScene(fp, R)
        return A.plan_on_scene(sc, R, drc_zones, via_count or {}, flag_of=flag_of), sc
    finally:
        testkeep.rmtree(d, ignore_errors=True)


def base_items():
    # 0: a GND pad on B.Cu (the net's live cluster holds it), 1: the live GND plane on B.Cu, 2: a dead GND piece on F.Cu
    return [pad(1, [2], 18 * MM, 18 * MM), island(1, 2, [sq(1 * MM, 1 * MM, 19 * MM, 19 * MM)], "zB"),
            island(1, 0, [sq(5 * MM, 5 * MM, 9 * MM, 9 * MM)], "zF")]


def inside_by(x, y, ring, e):
    E = L6.ring_edges([ring])
    return bool(L6.inside_pts([x], [y], E)[0]) and float(L6.pt_edges_dist([x], [y], E)[0]) >= e


def spots():
    # 1. one dead piece over the live plane: one via, inside both by half the minimum width, at the piece's centre
    res, sc = plan(base_items(), {1: [[0, 1]]}, {"zF": 1})
    check(res["pieces"] == 1 and len(res["vias"]) == 1 and res["zones"][0]["source"] == "geometry", "spot: one via %r" % res)
    v = res["vias"][0]
    check(v["net"] == 1 and v["sid"] == 0 and v["dia"] == 450000 and v["drill"] == 200000 and v["zone"] == "zF"
          and v["layer"] == "F.Cu", "spot: the net's VIARULE padstack, the piece's zone %r" % v)
    check(inside_by(v["x"], v["y"], sq(5 * MM, 5 * MM, 9 * MM, 9 * MM), 125000)
          and inside_by(v["x"], v["y"], sq(1 * MM, 1 * MM, 19 * MM, 19 * MM), 125000), "spot: inside the piece and the plane")
    check(abs(v["x"] - 7 * MM) <= 25000 and abs(v["y"] - 7 * MM) <= 25000, "spot: the most interior node %r" % ((v["x"], v["y"]),))
    check(res["items"][0]["result"] == "anchored" and res["spots_tried"] == res["items"][0]["nodes"] > 0
          and res["items"][0]["legal"] >= res["items"][0]["over_live"] > 0, "spot: the piece's record %r" % res["items"][0])
    # the same with KiCad's flags: the flag path, the live copper the unflagged outlines
    res2, _ = plan(base_items(), {1: [[0, 1]]}, {"zF": 1}, flag_of=lambda i: i == 2)
    check(res2["zones"][0]["source"] == "kicad_flag" and res2["zones"][0]["flagged"] == 1 and len(res2["vias"]) == 1
          and (res2["vias"][0]["x"], res2["vias"][0]["y"]) == (v["x"], v["y"]), "flag: same via %r" % res2["zones"])
    # flags that disagree with DRC: the geometry count decides
    res3, _ = plan(base_items(), {1: [[0, 1]]}, {"zF": 1}, flag_of=lambda i: False)
    check(res3["zones"][0]["source"] == "geometry" and res3["zones"][0]["flagged"] == 0 and len(res3["vias"]) == 1, "flag: 0 != DRC -> geometry")
    # 2. negatives: no spot
    #  a. no live copper of the net under the piece (the plane is not in a pad cluster)
    res, _ = plan(base_items(), {1: [[0]]}, {"zF": 1})
    check(not res["vias"] and res["items"][0]["why"] == "no live copper of the net under the piece", "neg: no live copper %r" % res["items"])
    #  b. other-net copper over the piece on another layer: no legal node
    items = base_items() + [{"kind": "track", "code": 2, "layers": [1], "a": [3 * MM, 7 * MM], "b": [11 * MM, 7 * MM], "w": 6 * MM,
                             "uuid": "t1", "clr": 100000}]
    res, _ = plan(items, {1: [[0, 1]], 2: [[3]]}, {"zF": 1})
    check(not res["vias"] and res["items"][0]["why"] == "no legal via node in the piece", "neg: covered %r" % res["items"])
    #  c. a piece narrower than its minimum width allows a via centre in
    items = base_items()
    items[2] = island(1, 0, [sq(5 * MM, 5 * MM, 9 * MM, 5 * MM + 200000)], "zF")
    res, _ = plan(items, {1: [[0, 1]]}, {"zF": 1})
    check(not res["vias"] and res["items"][0]["why"] == "no node inside the piece by half its minimum width", "neg: thin %r" % res["items"])
    #  d. vcap: the net's cap already used by its routes vias
    res, _ = plan(base_items(), {1: [[0, 1]]}, {"zF": 1}, vcap=2, via_count={1: 2})
    check(not res["vias"] and res["items"][0]["why"] == "vcap", "neg: vcap %r" % res["items"])
    #  e. DRC's count and the geometry's differ: the zone is skipped
    res, _ = plan(base_items(), {1: [[0, 1]]}, {"zF": 2})
    check(res["pieces"] == 0 and res["zones"][0]["why"] == "count mismatch" and res["zones"][0]["geometry"] == 1, "neg: mismatch %r" % res["zones"])
    #  f. a zone DRC does not name is never touched
    res, _ = plan(base_items(), {1: [[0, 1]]}, {})
    check(res["pieces"] == 0 and res["vias"] == [] and res["zones"] == [], "neg: no DRC zone")
    res, _ = plan(base_items(), {1: [[0, 1]]}, {"zX": 1})
    check(res["zones"][0]["why"] == "zone not on the board", "neg: unknown zone")
    #  g. the via near another via: hole-to-hole keeps it apart (the routes via at the centre blocks the centre)
    items = base_items() + [{"kind": "via", "code": 2, "layers": [0, 1, 2], "x": 7 * MM, "y": 7 * MM, "r": 225000,
                             "hole": [7 * MM, 7 * MM, 100000], "uuid": "v1", "clr": 100000}]
    res, _ = plan(items, {1: [[0, 1]], 2: [[3]]}, {"zF": 1})
    vv = res["vias"][0] if res["vias"] else None
    check(vv is not None and math.hypot(vv["x"] - 7 * MM, vv["y"] - 7 * MM) >= max(200000 + 225000, 250000 + 100000) + 225000 - 25000,
          "neg: a foreign via is kept clear of %r" % (vv,))
    # 3. no split: another net's pour with a thin neck through the piece's centre on In1.Cu (SIG pads on both sides)
    neck = [[0.5 * MM, 0.5 * MM], [3 * MM, 0.5 * MM], [3 * MM, 6.85 * MM], [12 * MM, 6.85 * MM], [12 * MM, 0.5 * MM],
            [14 * MM, 0.5 * MM], [14 * MM, 4 * MM], [12.2 * MM, 4 * MM], [12.2 * MM, 7.15 * MM], [2.8 * MM, 7.15 * MM],
            [2.8 * MM, 4 * MM], [0.5 * MM, 4 * MM]]
    items = base_items() + [island(2, 1, [neck], "zS"), pad(2, [1], 1.5 * MM, 1.5 * MM), pad(2, [1], 13 * MM, 1.5 * MM)]
    res, sc = plan(items, {1: [[0, 1]], 2: [[3, 4], [3, 5]]}, {"zF": 1})
    r0 = res["items"][0]
    check(r0.get("cut") == "split" and (r0["result"] == "refused" and r0["why"] == "no-split" or r0.get("tries", 0) >= 1),
          "split: the first pick cut the neck %r" % r0)
    for vv in res["vias"]:
        check(abs(vv["y"] - 7 * MM) >= 150000 + max(225000 + 100000, 100000 + 200000) - 25000, "split: no planned via cuts the neck %r" % vv)
    # 4. two pieces: largest first, the second keeps the first via's hole spacing, the net's vcap counts the plan's own
    items = base_items() + [island(1, 0, [sq(12 * MM, 12 * MM, 13 * MM, 13 * MM)], "zF2")]
    res, _ = plan(items, {1: [[0, 1]]}, {"zF": 1, "zF2": 1})
    check([v["zone"] for v in res["vias"]] == ["zF", "zF2"], "two: largest first %r" % [v["zone"] for v in res["vias"]])
    res, _ = plan(items, {1: [[0, 1]]}, {"zF": 1, "zF2": 1}, vcap=1)
    check([v["zone"] for v in res["vias"]] == ["zF"] and res["refused"] == {"vcap": 1}, "two: the plan's own via counts in vcap %r" % res["refused"])
    # 5. deterministic: the same scene twice, the same plan
    a, _ = plan(base_items(), {1: [[0, 1]]}, {"zF": 1})
    b, _ = plan(base_items(), {1: [[0, 1]]}, {"zF": 1})
    check(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True), "deterministic")


# ---------------------------------------------------------------- pipeline._pour_anchor on a fake work dir
BOARD = {"nets": [{"name": ""}, {"name": "GND"}], "layers": [{"name": "F.Cu"}, {"name": "B.Cu"}], "holes": []}
PV = [dict(VIA_A, zone="z1", layer="F.Cu", area_mm2=4.0), dict(VIA_B, zone="z2", layer="F.Cu", area_mm2=1.0)]
PLAN2 = {"version": 1, "zones": [{"zone": "z1", "drc": 1, "source": "kicad_flag"}, {"zone": "z2", "drc": 1, "source": "kicad_flag"}],
         "pieces": 2, "spots_tried": 40, "vias": PV, "items": [], "refused": {}, "wall_bound": False}


def row0(iso=3):
    return {"unconnected": 5, "drc_route_errors": 0,
            "drc_by_type": {"warning:isolated_copper": iso, "error:clearance": 0},
            "time_s": 1000.0, "t_signoff_s": 20.0, "c1_complete": False, "c2_drc_clean_pipeline": True, "c3_vias_wl": True,
            "s6_snap": {"ran": True}}


def res_row(iso, u=5, clearance=0):
    return {"unconnected": u, "drc_route_errors": 0, "drc_by_type": {"warning:isolated_copper": iso, "error:clearance": clearance},
            "t_signoff_s": 21.0, "c1_complete": False, "c2_drc_clean_pipeline": True, "c3_vias_wl": True}


def setup():
    wd = tempfile.mkdtemp(prefix="pa_", dir=TMPBASE)
    with open(os.path.join(wd, "opt.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write(ROUTES)
    with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii") as f:
        f.write("before\n")
    os.makedirs(os.path.join(wd, "drc"))
    with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii") as f:
        f.write("{\"before\": 1}\n")
    return wd


def vias_in(text, vias):
    have = set(ln for ln in text.split("\n") if ln.startswith("V "))
    return tuple(k for k, v in enumerate(vias) if "V %d %d %d %d %d %d -" % (v["net"], v["sid"], v["x"], v["y"], v["dia"], v["drill"]) in have)


def run_case(name, plan_res, result_of=None, row=None, room=1e9, det_budget=None, s6_nom=None, plan_exc=None,
             signoff_exc=None, signoff_exc_at=None, board=None):
    wd = setup()
    calls = {"plan": 0, "signoff": [], "where": [], "timeout": None, "deadline": None}
    vias = list((plan_res or {}).get("vias") or [])

    def fake_run(step, argv, reports, watch=(), timeout=None, **kw):
        calls["plan"] += 1
        calls["timeout"], calls["deadline"] = timeout, argv[9]
        check(step == "anchor_plan" and argv[1].endswith("pour_anchor.py") and argv[2] == "--kicad-plan"
              and argv[3] == os.path.join(wd, "out.kicad_pcb") and argv[4] == os.path.join(wd, "drc", "drc.json")
              and argv[5] == os.path.join(wd, "board.pcbr") and argv[6] == os.path.join(wd, "opt.routes")
              and list(reports) == [argv[7]] and argv[8] == "--deadline-s" and timeout is not None
              and timeout <= P.ANCHOR_PLAN_KILL_S, "%s: plan step %r" % (name, argv))
        if plan_exc is not None:
            raise plan_exc
        with open(argv[7], "w", encoding="utf-8") as f:
            json.dump(plan_res, f)
        return "", ""

    def fake_signoff(wd_, orig, routes_path, time_s=None, out=None, judge_dir=None, where="S6"):
        with open(routes_path, encoding="ascii") as f:
            text = f.read()
        ap = vias_in(text, vias)
        calls["signoff"].append(ap)
        calls["where"].append(where)
        check(routes_path == os.path.join(wd, "opt_pa.routes"), "%s: sign-off routes" % name)
        with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii") as f:
            f.write("after %r\n" % (ap,))
        testkeep.rmtree(os.path.join(wd, "drc"))
        os.makedirs(os.path.join(wd, "drc"))
        with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii") as f:
            f.write("after %r\n" % (ap,))
        if signoff_exc is not None and (signoff_exc_at is None or len(calls["signoff"]) == signoff_exc_at):
            raise signoff_exc
        r = dict(result_of(ap))
        r["time_s"] = round(time_s + 20.0, 2)
        return r

    def fake_wall(row_, t_start, sign_s):
        return {"room": lambda: room, "w_sign": lambda: 70.0, "sign_s": sign_s, "stopped": None, "end_s": 2940.0}

    old = (kicad_step.run, signoff.signoff, P._stitch_wall, P.kicad_lock, pcbr_io.read_board)
    kicad_step.run, signoff.signoff, P._stitch_wall = fake_run, fake_signoff, fake_wall
    P.kicad_lock = contextlib.nullcontext
    pcbr_io.read_board = lambda path: board or BOARD
    res_exc = None
    try:
        r, rec = P._pour_anchor(wd, "orig.kicad_pcb", os.path.join(wd, "board.pcbr"), row or row0(), [], wd, "S6", 0.0,
                                det_budget=det_budget, s6_nom=s6_nom)
    except BaseException as e:  # noqa: BLE001
        if isinstance(e, Exception):
            raise
        r, rec, res_exc = None, None, e
    finally:
        kicad_step.run, signoff.signoff, P._stitch_wall, P.kicad_lock, pcbr_io.read_board = old
    with open(os.path.join(wd, "opt.routes"), encoding="ascii") as f:
        final = f.read()
    with open(os.path.join(wd, "out.kicad_pcb"), encoding="ascii") as f:
        pcb = f.read()
    with open(os.path.join(wd, "drc", "drc.json"), encoding="ascii") as f:
        drc = f.read()
    res = {"row": r, "rec": rec, "final": final, "pcb": pcb, "drc": drc, "calls": calls, "exc": res_exc,
           "pre": os.path.exists(os.path.join(wd, "opt_pa_pre.routes")), "drc_back": drc == "{\"before\": 1}\n"}
    if res["pre"]:
        with open(os.path.join(wd, "opt_pa_pre.routes"), encoding="ascii") as f:
            res["pre_text"] = f.read()
    testkeep.rmtree(wd, ignore_errors=True)
    return res


def pipeline_cases():
    # 1. no isolated_copper: no plan, nothing touched
    r = run_case("none", PLAN2, row=row0(iso=0))
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and r["rec"]["why"] == "no isolated_copper"
          and r["rec"]["skipped"] is None and r["final"] == ROUTES and r["row"]["s6_anchor"] is r["rec"], "none: %r" % r["rec"])
    # 2. the batch kept: both vias in opt.routes, S6's own as opt_pa_pre.routes, the row the new sign-off's
    r = run_case("batch", PLAN2, result_of=lambda ap: res_row(3 - len(ap)), det_budget=1000.0, s6_nom=30.0)
    check(r["calls"]["signoff"] == [(0, 1)] and r["rec"]["kept"] and r["rec"]["vias_kept"] == 2 and r["rec"]["why"] is None,
          "batch: %r %r" % (r["calls"], r["rec"]))
    check(vias_in(r["final"], PV) == (0, 1) and r["pre"] and r["pre_text"] == ROUTES and r["pcb"] == "after (0, 1)\n"
          and "STAT pouranchor_vias 2" in r["final"], "batch: files")
    check(r["row"]["drc_by_type"]["warning:isolated_copper"] == 1 and r["rec"]["before"]["iso"] == 3 and r["rec"]["after"]["iso"] == 1
          and r["row"]["s6_snap"] == {"ran": True}, "batch: row")
    check(r["rec"]["t_anchor_det_s"] == 60.0 and r["row"]["t_anchor_det_s"] == 60.0 and r["rec"]["pieces"] == 2
          and r["rec"]["spots_tried"] == 40 and r["rec"]["planned"] == 2 and r["calls"]["where"] == ["S6 anchor"],
          "batch: det spend (plan 1 x S6_NOM + one sign-off), counts %r" % r["rec"])
    check(abs(r["row"]["time_s"] - (1000.0 + r["rec"]["s"])) < 0.02, "batch: time_s")
    # 3. a rise elsewhere: the batch dropped; per via, via 0 kept, via 1 raises clearance and is dropped
    r = run_case("fallback", PLAN2, result_of=lambda ap: res_row(3 - len(ap), clearance=1 if 1 in ap else 0))
    check(r["calls"]["signoff"] == [(0, 1), (0,), (0, 1)], "fallback: sign-offs %r" % r["calls"]["signoff"])
    check(r["rec"]["kept"] and r["rec"]["vias_kept"] == 1 and vias_in(r["final"], PV) == (0,) and r["pcb"] == "after (0,)\n"
          and r["drc"] == "after (0,)\n", "fallback: files %r" % (vias_in(r["final"], PV),))
    check([t.get("kept") for t in r["rec"]["tries"]] == [False, True, False]
          and r["rec"]["tries"][0]["why"].startswith("drc type up: error:clearance"), "fallback: tries %r" % r["rec"]["tries"])
    # 4. every attempt worse: nothing kept, S6's files and routes as they were
    r = run_case("worse", PLAN2, result_of=lambda ap: res_row(2, u=6))
    check(not r["rec"]["kept"] and len(r["calls"]["signoff"]) == 3 and r["final"] == ROUTES and not r["pre"]
          and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5, "worse: %r" % r["rec"])
    # 5. isolated_copper not down (equal): not kept
    r = run_case("iso_equal", PLAN2, result_of=lambda ap: res_row(3))
    check(not r["rec"]["kept"] and r["rec"]["tries"][0]["why"] == "isolated_copper 3 not below 3" and r["final"] == ROUTES, "iso_equal")
    # 6. the deterministic budget short of the plan + one sign-off: nothing run, the skip explicit
    r = run_case("det_short", PLAN2, result_of=lambda ap: res_row(1), det_budget=50.0, s6_nom=30.0)
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and not r["rec"]["kept"]
          and r["rec"]["skipped"] == "anchor skipped: det budget: 50.0 s left < 60.0 s (plan + one sign-off)"
          and r["rec"]["why"] == r["rec"]["skipped"] and r["final"] == ROUTES, "det_short: %r" % r["rec"])
    r = run_case("det_none", PLAN2, result_of=lambda ap: res_row(1), det_budget=-5.0, s6_nom=30.0)
    check(r["rec"]["skipped"].startswith("anchor skipped: det budget: -5.0 s left"), "det_negative: %r" % r["rec"]["skipped"])
    # 7. the wall room short of one sign-off: nothing run, the skip explicit
    r = run_case("room", PLAN2, result_of=lambda ap: res_row(1), room=10.0)
    check(r["calls"]["plan"] == 0 and r["rec"]["skipped"] == "anchor skipped: room 10 s < 70 s (one sign-off)", "room: %r" % r["rec"])
    # 8. the budget runs out in the per-item tries: what was kept stays, the cut recorded
    r = run_case("det_cut", PLAN2, result_of=lambda ap: res_row(3 - len(ap), clearance=1 if 1 in ap else 0), det_budget=90.0, s6_nom=30.0)
    check(r["calls"]["signoff"] == [(0, 1), (0,)] and r["rec"]["kept"] and vias_in(r["final"], PV) == (0,)
          and r["rec"]["cut"] == "det budget: 0.0 s left < 30.0 s at via 1" and r["rec"]["skipped"] is None, "det_cut: %r" % r["rec"])
    # 9. the plan fails: nothing touched
    r = run_case("plan_exc", PLAN2, plan_exc=RuntimeError("crashed"))
    check(r["calls"]["signoff"] == [] and r["rec"]["why"] == "plan failed" and "crashed" in r["rec"]["error"] and r["final"] == ROUTES,
          "plan_exc: %r" % r["rec"])
    # 10. no spot in the plan
    r = run_case("no_spot", dict(PLAN2, vias=[]))
    check(r["calls"]["signoff"] == [] and r["rec"]["why"] == "no spot" and r["rec"]["pieces"] == 2, "no_spot: %r" % r["rec"])
    # 11. a sign-off fails: the step stops, S6's own files back, the pre-anchor row with the skip
    r = run_case("sign_exc", PLAN2, result_of=lambda ap: res_row(1), signoff_exc=RuntimeError("kicad died"))
    check(not r["rec"]["kept"] and r["rec"]["skipped"].startswith("anchor skipped: sign-off failed at batch") and r["final"] == ROUTES
          and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5, "sign_exc: %r" % r["rec"])
    r = run_case("sign_exc2", PLAN2, result_of=lambda ap: res_row(3 - len(ap), clearance=1 if 1 in ap else 0),
                 signoff_exc=RuntimeError("kicad died"), signoff_exc_at=3)
    check(not r["rec"]["kept"] and r["rec"]["skipped"].startswith("anchor skipped: sign-off failed at via 1") and r["final"] == ROUTES
          and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["drc_by_type"]["warning:isolated_copper"] == 3, "sign_exc2: %r" % r["rec"])
    # 12. the run's stop passes on with S6's files back
    r = run_case("stop", PLAN2, result_of=lambda ap: res_row(1), signoff_exc=kicad_step.KicadRunStop("env_refused", "kicad_env refused"))
    check(isinstance(r["exc"], kicad_step.KicadRunStop) and r["final"] == ROUTES and r["pcb"] == "before\n" and r["drc_back"], "stop")
    # 13. a planned via co-located with a routes via: refused before any sign-off; the other via kept alone
    pv = [dict(PV[0], x=1000200, y=0), PV[1]]
    r = run_case("pairs", dict(PLAN2, vias=pv), result_of=lambda ap: res_row(3 - len(ap)))
    check(r["calls"]["signoff"] == [(1,)] and r["rec"]["tries"][0]["why"] == "pairs up: 1" and r["rec"]["tries"][1]["why"] == "pairs up: 1"
          and r["rec"]["kept"] and vias_in(r["final"], pv) == (1,), "pairs: %r %r" % (r["calls"]["signoff"], r["rec"]["tries"]))
    # 14. the per-item cap
    many = [dict(PV[0], x=1000000 * (k + 3), y=3000000) for k in range(P.ANCHOR_PER_ITEM_MAX + 2)]
    r = run_case("cap", dict(PLAN2, vias=many), result_of=lambda ap: res_row(20 - len(ap), clearance=1 if len(ap) > 1 else 0),
                 row=row0(iso=20))
    check(len(r["calls"]["signoff"]) == 1 + P.ANCHOR_PER_ITEM_MAX and r["rec"]["tries"][-1]["why"] == "per-item cap", "cap: %r" % len(r["calls"]["signoff"]))
    # 15. the plan's kill and deadline from the room (rung_anchor_1125c, director 11-25 ~18:58Z): the entry needs one
    # sign-off at its worst case (the fake wall's w_sign 70 s) + ANCHOR_PLAN_EXIT_S + ANCHOR_PLAN_MIN_S; the deadline
    # leaves one sign-off in the room; a hung plan (KICAD_TRIES attempts at the kill) never passes the hard cap
    T, W = kicad_step.KICAD_TRIES, kicad_step.RETRY_WAIT_S
    EX, MN, SF, MG = P.ANCHOR_PLAN_EXIT_S, P.ANCHOR_PLAN_MIN_S, P.ANCHOR_CAP_SAFETY_S, P.STITCH_MARGIN_S
    check(P._anchor_plan_bounds(1e9, 70.0) == (P.ANCHOR_PLAN_KILL_S, P.ANCHOR_PLAN_DEADLINE_S), "bounds: full room")
    k, d = P._anchor_plan_bounds(510.0, 171.0)   # Q3bA H02 on box3: room 510 s, one sign-off 171 s (skipped at 7ed4fd8)
    check(abs(k - (510.0 + MG - SF - 171.0 - (T - 1) * W) / T) < 1e-9 and abs(d - (k - EX)) < 1e-9 and abs(k - 286.33) < 0.01
          and abs(d - 256.33) < 0.01, "bounds: Q3bA H02's room 510 s, one sign-off 171 s -> %r %r" % (k, d))
    lo = 70.0 + EX + MN   # 160 s: the smallest room that runs the plan
    check(P._anchor_plan_bounds(lo - 0.5, 70.0) is None and P._anchor_plan_bounds(lo + 0.5, 70.0) is not None, "bounds: the edge")
    k, d = P._anchor_plan_bounds(lo, 70.0)
    check(abs(d - MN) < 1e-9 and k - d >= EX - 1e-9, "bounds: at the edge the deadline is the minimum plan time %r %r" % (k, d))
    bad = []
    for room_ in [lo + x for x in (0.0, 0.5, 1.0, 7.0, 40.0, 100.0, 250.0, 500.0, 1000.0, 2000.0, 2940.0)]:
        for need_ in (40.0, 70.0, 171.0, 300.0):
            b = P._anchor_plan_bounds(room_ + need_ - 70.0, need_)
            if b is None:
                bad.append(("none", room_, need_))
                continue
            k_, d_ = b
            r_ = room_ + need_ - 70.0
            if not (d_ + EX + need_ <= r_ + 1e-6 and T * k_ + (T - 1) * W + need_ <= r_ + MG - SF + 1e-6
                    and k_ - d_ >= EX - 1e-6 and d_ >= MN - 1e-6 and k_ <= P.ANCHOR_PLAN_KILL_S and d_ <= P.ANCHOR_PLAN_DEADLINE_S):
                bad.append((r_, need_, k_, d_))
    check(not bad, "bounds: the normal path in the room, a hang under the cap, kill - deadline >= exit: %r" % bad[:3])
    for room_ in (1e9, 500.0, lo + 1.0):
        r = run_case("bound_%d" % min(room_, 9999), PLAN2, result_of=lambda ap: res_row(3 - len(ap)), room=room_)
        k_, d_ = P._anchor_plan_bounds(room_, 70.0)
        check(r["calls"]["plan"] == 1 and abs(r["calls"]["timeout"] - k_) < 1e-9 and r["calls"]["deadline"] == "%.0f" % d_
              and r["rec"]["plan_kill_s"] == round(k_, 1) and r["rec"]["plan_deadline_s"] == round(d_, 1) and r["rec"]["kept"],
              "bound room %r: timeout %r deadline %r rec %r %r" % (room_, r["calls"]["timeout"], r["calls"]["deadline"],
                                                                 r["rec"].get("plan_kill_s"), r["rec"].get("plan_deadline_s")))
    check(abs(P._anchor_plan_bounds(500.0, 70.0)[0] - (500.0 + MG - SF - 70.0 - (T - 1) * W) / T) < 1e-9
          and abs(P._anchor_plan_bounds(500.0, 70.0)[1] - min(500.0 - 70.0 - EX, P._anchor_plan_bounds(500.0, 70.0)[0] - EX)) < 1e-9,
          "bounds: room 500 s -> kill 316.7 s, deadline 286.7 s")
    # 16. room just below the entry: nothing run, the row unchanged, the skip explicit
    r = run_case("room_plan", PLAN2, result_of=lambda ap: res_row(1), room=lo - 1.0, row=row0())
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and not r["rec"]["kept"] and r["final"] == ROUTES
          and r["pcb"] == "before\n" and r["drc_back"] and not r["pre"]
          and r["rec"]["skipped"] == "anchor skipped: room %.0f s < %.0f s (one sign-off + the minimum plan time)" % (lo - 1.0, lo)
          and r["row"]["unconnected"] == row0()["unconnected"] and r["row"]["drc_by_type"] == row0()["drc_by_type"],
          "room_plan: %r" % r["rec"])
    # 17. negative room (the board already past the room's end): skipped at the first check, nothing run
    r = run_case("room_neg", PLAN2, result_of=lambda ap: res_row(1), room=-32.5, row=row0())
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and not r["rec"]["kept"] and r["final"] == ROUTES
          and r["pcb"] == "before\n" and r["drc_back"] and not r["pre"]
          and r["rec"]["skipped"] == "anchor skipped: room -32 s < 70 s (one sign-off)"
          and r["row"]["unconnected"] == row0()["unconnected"] and r["row"]["drc_by_type"] == row0()["drc_by_type"],
          "room_neg: %r" % r["rec"])
    # 18. a plan cut at its deadline (wall-bound, vias planned so far): nothing signed, the board as it was
    r = run_case("cut", dict(PLAN2, wall_bound=True), result_of=lambda ap: res_row(1), room=lo + 1.0, row=row0())
    k_, d_ = P._anchor_plan_bounds(lo + 1.0, 70.0)
    check(r["calls"]["plan"] == 1 and r["calls"]["signoff"] == [] and not r["rec"]["kept"] and r["final"] == ROUTES
          and r["pcb"] == "before\n" and r["drc_back"] and not r["pre"] and r["rec"]["plan_wall_bound"]
          and r["rec"]["why"] == "plan cut at its deadline (%.0f s): nothing signed" % d_ and r["rec"]["skipped"] is None
          and r["row"]["unconnected"] == row0()["unconnected"] and r["row"]["drc_by_type"] == row0()["drc_by_type"],
          "cut: %r" % r["rec"])


def switch_and_source():
    for v, on in ((None, False), ("1", True), (" 1 ", True), ("2", False), ("", False), ("true", False)):
        if v is None:
            os.environ.pop("PCBR_POUR_ANCHOR", None)
        else:
            os.environ["PCBR_POUR_ANCHOR"] = v
        check(P._pour_anchor_on() is on and P._pour_anchor_sig() == ("|pa" if on else ""), "switch %r" % v)
    os.environ.pop("PCBR_POUR_ANCHOR", None)
    with open(os.path.join(HERE, "pipeline.py"), encoding="utf-8") as f:
        src = f.read()
    i_sn = src.find("_snap_final_on():   # SNAP_FINAL: after the trim")
    i_pa = src.find("_pour_anchor_on():   # POUR_ANCHOR: after the snap")
    i_mark = src.find('mark("S6", sig6', i_pa)
    check(0 < i_sn < i_pa < i_mark, "source: the anchor block after the snap block, before S6's mark")
    check('+ ([os.path.join(HERE, "pour_anchor.py")] if _pour_anchor_on() else [])) + s5t_sig' in src
          and "_snap_final_sig() + _pour_anchor_sig() + MODE_SIG" in src, "source: S6's signature")
    check('det6a = (BOARD_BUDGET[tier] - (t_det + S6_NOM[tier]) - stitch_det - float(row.get("t_repair_det_s") or 0.0)\n'
          '                         - float(row.get("t_snap_det_s") or 0.0))' in src
          and "det_budget=det6a, s6_nom=S6_NOM[tier])" in src, "source: the snap's budget less the snap's spend")
    check('row["t_det_s"] = round(row["t_det_s"] + (row.get("t_anchor_det_s") or 0.0), 2)' in src, "source: t_det_s holds the anchor's spend")
    check(src.count("= _pour_anchor(wd,") == 1 and src.count("    import pour_anchor\n") == 2 and "\nimport pour_anchor" not in src,
          "source: one call; imported inside the step only")
    # switch off: importing the pipeline imports neither pour_anchor nor s6_local, and S6's signature parts are empty
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_")}
    out = subprocess.run([sys.executable, "-I", "-B", "-c",
                          "import sys; sys.path.insert(0, %r); %s import pipeline as P; "
                          "print(int('pour_anchor' in sys.modules), int('s6_local' in sys.modules), repr(P._pour_anchor_sig()))"
                          % (HERE, ("sys.path.insert(0, %r);" % HARN_ARG) if HARN_ARG else "")],
                         capture_output=True, text=True, env=env, timeout=120)
    check(out.stdout.strip() == "0 0 ''", "off: nothing imported, sig empty %r %r" % (out.stdout, out.stderr[-300:]))


def main():
    pure()
    spots()
    pipeline_cases()
    switch_and_source()
    print("RESULT test_pour_anchor checks=%d fails=%d" % (N_CHECKS[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
