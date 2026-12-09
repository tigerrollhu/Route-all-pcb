"""Tests of rung H, PCBR_S1E_DEST=1 (design\\H_DEST_DESIGN_20261121.md Part B with Part C; review
H_DEST_REVIEW_FABLE.md): py\\plan_escape.py DEST_* / dest_zone / dest_side / write_plan / run_board, py\\s1_escape.py
dest_config / dest_sig / child_env / dest_env / read_dest_report / dest_corridor_audit / _one_array / run_escfirst /
run_stage, pipeline.py's S1e block. Light: Python only, one process; the planner's own functions on synthetic boards,
the stage with fake children (test_s1e_ball.BallRunner), the pipeline with test_s3_planetgt's fakes; no exe, no box. The
realiser's part (DZONE / DSIDE, pass Z, SIDE, DEND) is tested in rs\\src\\escape.rs (dest_*).

  python -I test_s1e_dest.py --tmp <dir> [--base <py dir of the switch-off parent, e.g. d43456c>]

  keys      PCBR_ESC_DEST parsed at import (zone / side / zone,side; anything else: SystemExit); unset: no tuning key read;
            dest_config / dest_sig (mask, default both, tuning keys, bad values raise);
  plan      write_plan off = the parent's byte for byte (with --base) on three synthetic arrays and with a hand-set
            PCBR_ESC_DEST* env absent from the module; zone: DZONE box = array box grown by DEST_LAND floored to g, a1 a2
            cside; two arrays 2 mm apart: the facing sides get depth g, for both, the others the full depth, a2 or more
            left between the outer rings; 4 mm apart: no facing rule; node cap: depths scaled together, nodes <= 2x;
            mask side: box = today's lattice box, a1 = a2 = 0; DSIDE: nearest outside pad, none for a kind-Z net, none
            under the mask zone; run_board: off rows / plan / calls = the parent's (with --base); on: rows dest and
            summary dest;
  stage     child_env strips PCBR_ESC_DEST* (D13); off: run_escfirst / run_stage = the parent's (with --base) even with a
            hand-set PCBR_ESC_DEST in the base env, no dest key anywhere; on: every child has PCBR_ESC_DEST and the
            tuning keys; row dest (sums, ends, plan), record dest (sums, handed by class, constants), run_stage copies;
            the corridor audit (a later array's track of another net on the slot's layer: cut; other layer / own net: not);
  pipeline  |dest (|dest:zone, |dest:side, tuning values) in S1e's signature right after |s3pt, dest to run_stage only
            with PCBR_S1E_DEST=1; off = the parent's pipeline (with --base); a bad mask fails the board.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _k in [k for k in os.environ if k.upper().startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(_k)
import pcbr_io  # noqa: E402
import plan_escape as P  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as T  # noqa: E402
import test_s1e_ball as BL  # noqa: E402
import test_s1e_see as SEE  # noqa: E402

MM = T.MM
check = T.check
DEST_ON = ("DEST_PARTS", "DEST_LAND", "DEST_AHEAD", "DEST_SIDEPEN")


def load(name, path, extra_path=None):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    if extra_path:
        sys.path.insert(0, extra_path)
    try:
        spec.loader.exec_module(m)
    finally:
        if extra_path:
            sys.path.remove(extra_path)
    return m


class dest_on:
    """Switch plan_escape's DEST on in-process (as the import would with PCBR_ESC_DEST=<parts> and the tuning keys)."""

    def __init__(self, parts=("zone", "side"), land=600000, ahead=1000000, sidepen=4.0):
        self.v = (frozenset(parts), land, ahead, sidepen)

    def __enter__(self):
        self.saved = tuple(getattr(P, k) for k in DEST_ON)
        for k, v in zip(DEST_ON, self.v):
            setattr(P, k, v)
        return self

    def __exit__(self, *a):
        for k, v in zip(DEST_ON, self.saved):
            setattr(P, k, v)
        return False


def records(text, kw):
    return [ln.split() for ln in text.splitlines() if ln.split()[:1] == [kw]]


# ------------------------------------------------------------------------------------------------ boards
HEAD = ["PCBR 1", "SOURCE hand-written",
        "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
        "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
        "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through",
        "CLASS 0 Default", "PROFILE 0 0 100000 100000",
        "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
        "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000"]


def board_two(path, gap_mm, kind_z=(), two=True):
    """Two 4 x 4 1 mm BGAs, U1 (balls 8.5..11.5 mm, box 8..12) and U2 east of it with `gap_mm` between the ball boxes,
    every ball on its own signal net with a pad on connector J1 (x = 36 mm); nets in kind_z are written kind Z (no
    zone: still signal balls). two=False: U1 only. Returns the path."""
    L = ["# synthetic DEST fixture: two 4x4 1 mm BGAs and a connector", "PCBR 1", "BOARD dest2"] + HEAD[1:] \
        + ["REGION 0 I * board"]
    x2 = 12 + gap_mm + 0.5         # U2's first ball column
    L += ["NET 0 % 0 0 X"] + ["NET %d S%d 0 -1 %s" % (n, n, "Z" if n in kind_z else "S") for n in range(1, 33)]
    L += ["FP 0 U1 %d %d 0 F 0" % (10 * MM, 10 * MM), "FP 1 U2 %d %d 0 F 0" % (int((x2 + 1.5) * MM), 10 * MM),
          "FP 2 J1 %d %d 0 F 0" % (36 * MM, 18 * MM)]
    pads = []
    for f, x0 in ((0, 8.5), (1, x2))[:2 if two else 1]:
        for i in range(16):
            r, c = divmod(i, 4)
            pads.append((f, "%s%d" % ("ABCD"[r], c + 1), 1 + f * 16 + i, int((x0 + c) * MM), int((8.5 + r) * MM), 250000))
    for n in range(1, 33):
        pads.append((2, str(n), n, 36 * MM, 2 * MM + n * MM, 300000))
    for pid, (fid, num, net, x, y, r) in enumerate(pads):
        L.append("PAD %d %d %s %d %d %d smd 0" % (pid, fid, num, net, x, y))
        L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, net, x, y, r))
    L += ["OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 40 * MM, 40 * MM),
          "EDGE 0 K 0 0 %d 0 50000" % (40 * MM), "END"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path


def board5_plus(path):
    """test_s1e_see's 5 x 5 board, plus: net 3 has a second pad near the array (R1 at (14, 8) mm), net 5 is kind Z."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    SEE.board5(path)
    txt = open(path, encoding="ascii").read()
    txt = txt.replace("NET 5 S5 0 -1 S", "NET 5 S5 0 -1 Z")
    n_pads = len(re.findall(r"^PAD ", txt, re.M))
    extra = "PAD %d 2 2 3 %d %d smd 0\nCU P %d 0 3 100000 150000 C %d %d 300000\n" % (
        n_pads, 14 * MM, 8 * MM, n_pads, 14 * MM, 8 * MM)
    txt = txt.replace("ZONE 0", extra + "ZONE 0", 1)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(txt)
    return path


def plans_of(mod, bdir, cache, refs=None, arrays_kw=True):
    """mod's plan_array for every array of the board (or `refs`), then write_plan; returns (B, plans, text)."""
    B = mod.BoardData(bdir, cache)
    arrs = mod.find_arrays(B.b)
    sel = [a for a in arrs if refs is None or a["ref"] in refs]
    plans = [(aid, mod.plan_array(B, a, "strict", {}, {}, lambda s: None)) for aid, a in enumerate(sel)]
    pp = os.path.join(cache, "escape_plan.txt")
    if arrays_kw and getattr(mod, "DEST_PARTS", None):
        mod.write_plan(pp, B, plans, arrays=arrs)
    else:
        mod.write_plan(pp, B, plans)
    return B, plans, open(pp, encoding="ascii").read()


def array_rec(text, aid):
    t = [x for x in records(text, "ARRAY") if int(x[1]) == aid][0]
    return tuple(int(v) for v in t[3:10])     # x0 y0 x1 y1 ox oy g


def dzone_rec(text, aid):
    z = [x for x in records(text, "DZONE") if int(x[1]) == aid]
    return tuple(int(v) for v in z[0][2:]) if z else None


def depths(text, aid):
    x0, y0, x1, y1, _, _, g = array_rec(text, aid)
    z = dzone_rec(text, aid)
    return [x0 - z[0], y0 - z[1], z[2] - x1, z[3] - y1], g


# ------------------------------------------------------------------------------------------------ keys
def t_keys(tmp):
    check("keys: unset -> DEST_PARTS empty and no tuning key read (LAND / AHEAD / SIDEPEN None)",
          P.DEST_PARTS == frozenset() and P.DEST_LAND is None and P.DEST_AHEAD is None and P.DEST_SIDEPEN is None)
    saved = dict(os.environ)
    try:
        os.environ.update({"PCBR_ESC_DEST": "side,zone", "PCBR_ESC_DEST_LAND": "400", "PCBR_ESC_DEST_SIDEPEN": "2"})
        M = load("plan_escape_dest_on", os.path.join(HERE, "plan_escape.py"))
        check("keys: PCBR_ESC_DEST=side,zone + LAND 400 um + SIDEPEN 2 -> parts {zone, side}, 400000 nm, ahead 1000000, 2.0",
              M.DEST_PARTS == frozenset(("zone", "side")) and M.DEST_LAND == 400000 and M.DEST_AHEAD == 1000000
              and M.DEST_SIDEPEN == 2.0, (M.DEST_PARTS, M.DEST_LAND, M.DEST_AHEAD, M.DEST_SIDEPEN))
        os.environ["PCBR_ESC_DEST"] = "zone,wide"
        bad = False
        try:
            load("plan_escape_dest_bad", os.path.join(HERE, "plan_escape.py"))
        except SystemExit:
            bad = True
        check("keys: PCBR_ESC_DEST=zone,wide -> SystemExit at import", bad)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    dc = S.dest_config
    check("keys: dest_config off for unset / 0 / '' / true",
          all(dc(e) is None for e in ({}, {"PCBR_S1E_DEST": "0"}, {"PCBR_S1E_DEST": ""}, {"PCBR_S1E_DEST": "true"})))
    d1 = dc({"PCBR_S1E_DEST": "1"})
    dz = dc({"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": "zone"})
    ds = dc({"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": " side "})
    db = dc({"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": "side,zone", "PCBR_ESC_DEST_LAND": "400",
             "PCBR_ESC_DEST_SIDEPEN": "2", "PCBR_ESC_DEST_OTHER": "9"})
    check("keys: dest_config: default both; mask zone / side; side,zone = both; the tuning keys set (an unknown "
          "PCBR_ESC_DEST_* key is not one)",
          d1 == {"parts": "zone,side", "tune": {}} and dz == {"parts": "zone", "tune": {}}
          and ds == {"parts": "side", "tune": {}}
          and db == {"parts": "zone,side", "tune": {"PCBR_ESC_DEST_LAND": "400", "PCBR_ESC_DEST_SIDEPEN": "2"}},
          (d1, dz, ds, db))
    check("keys: a bad mask or a tuning value that is no number raises ValueError",
          T.raises(lambda: dc({"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": "zone,x"}), ValueError)
          and T.raises(lambda: dc({"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": ","}), ValueError)
          and T.raises(lambda: dc({"PCBR_S1E_DEST": "1", "PCBR_ESC_DEST_AHEAD": "1mm"}), ValueError))
    check("keys: dest_sig: '' off, |dest, |dest:zone, |dest:side, tuning values sorted by key",
          S.dest_sig(None) == "" and S.dest_sig(d1) == "|dest" and S.dest_sig(dz) == "|dest:zone"
          and S.dest_sig(ds) == "|dest:side" and S.dest_sig(db) == "|dest|land=400|sidepen=2",
          (S.dest_sig(d1), S.dest_sig(dz), S.dest_sig(ds), S.dest_sig(db)))


# ------------------------------------------------------------------------------------------------ planner
def t_plan(tmp, base_py=None):
    d = os.path.join(tmp, "dest_plan")
    testkeep.rmtree(d, ignore_errors=True)
    b5 = board5_plus(os.path.join(d, "b5", "board.pcbr"))
    b4 = board_two(os.path.join(d, "b4", "board.pcbr"), 2, two=False)
    b2 = board_two(os.path.join(d, "b2", "board.pcbr"), 2)
    b2f = board_two(os.path.join(d, "b2f", "board.pcbr"), 4)
    dirs = [os.path.dirname(p) for p in (b5, b4, b2)]
    off = [plans_of(P, bd, os.path.join(d, "c_off_%d" % k))[2] for k, bd in enumerate(dirs)]
    check("plan: off: no DZONE / DSIDE record (3 boards, 4 arrays: 5x5, 4x4, two 4x4)",
          not any(records(t, "DZONE") or records(t, "DSIDE") for t in off)
          and [len(records(t, "ARRAY")) for t in off] == [1, 1, 2], [len(records(t, "ARRAY")) for t in off])
    if base_py:
        Pb = load("plan_escape_parent", os.path.join(base_py, "plan_escape.py"), base_py)
        same = [plans_of(Pb, bd, os.path.join(d, "c_base_%d" % k))[2] == off[k] for k, bd in enumerate(dirs)]
        check("plan: off: write_plan's text = the parent's (%s) byte for byte on the 5x5, the 4x4 and the two 4x4 arrays"
              % base_py, all(same), same)
    # ---- zone + side, plain sides
    with dest_on():
        B5, pl5, t5 = plans_of(P, dirs[0], os.path.join(d, "c_on5"))
    x0, y0, x1, y1, ox, oy, g = array_rec(t5, 0)
    dz = dzone_rec(t5, 0)
    dd = max(1, 600000 // g) * g
    px = pl5[0][1]["ctx"].arr["px"]
    check("plan: zone: DZONE = the array box grown by DEST_LAND floored to g (%d nm, g %d) on all four sides; a1 1 mm, "
          "a2 0.3 mm; cside = 4 ball pitches" % (dd, g),
          dz == (x0 - dd, y0 - dd, x1 + dd, y1 + dd, 1000000, 300000, 4 * px), (dz, (x0, y0, x1, y1, g)))
    check("plan: zone: the rest of the plan is the off plan's (only DZONE / DSIDE added)",
          [ln for ln in t5.splitlines() if ln.split()[0] not in ("DZONE", "DSIDE")] == off[0].splitlines())
    ds = {int(t[2]): (int(t[3]), int(t[4])) for t in records(t5, "DSIDE")}
    P5 = pl5[0][1]
    eid_of = P5["ball_eid"]
    sig = P5["cls"]["signal"]
    netq = {B5.b["pads"][q]["net"]: q for q in sig}
    q3 = netq.get(3)
    check("plan: DSIDE: one record per signal ball but the kind-Z net 5's; net 3's target is its nearest outside pad "
          "(14, 8) mm, the others J1's (x 30 mm)",
          5 not in {B5.b["pads"][q]["net"] for q in sig if eid_of[q] in ds} and 5 in netq
          and len(ds) == len(sig) - 1 and ds.get(eid_of[q3]) == (14 * MM, 8 * MM)
          and all(v[0] == 30 * MM for e, v in ds.items() if e != eid_of[q3]) and P5["dest"]["dside"] == len(ds),
          (len(ds), len(sig), ds.get(eid_of.get(q3, -1))))
    check("plan: P['dest'] info: depths, no facing side, not capped, nodes",
          P5["dest"]["depth"] == [dd] * 4 and P5["dest"]["facing"] == [False] * 4 and not P5["dest"]["capped"]
          and P5["dest"]["nodes"][1] > P5["dest"]["nodes"][0], P5["dest"])
    # ---- masks
    with dest_on(parts=("zone",)):
        _, _, tz = plans_of(P, dirs[0], os.path.join(d, "c_z5"))
    with dest_on(parts=("side",)):
        _, _, ts = plans_of(P, dirs[0], os.path.join(d, "c_s5"))
    check("plan: mask zone: DZONE as with both but cside 0, no DSIDE",
          dzone_rec(tz, 0) == dz[:6] + (0,) and not records(tz, "DSIDE"), dzone_rec(tz, 0))
    check("plan: mask side: DZONE = today's lattice box (array box + g), a1 = a2 = 0, cside 4 pitches; the same DSIDE",
          dzone_rec(ts, 0) == (x0 - g, y0 - g, x1 + g, y1 + g, 0, 0, 4 * px) and records(ts, "DSIDE") == records(t5, "DSIDE"),
          dzone_rec(ts, 0))
    # ---- facing arrays
    with dest_on():
        _, pl2, t2 = plans_of(P, dirs[2], os.path.join(d, "c_on2"))
        _, _, t2f = plans_of(P, os.path.dirname(b2f), os.path.join(d, "c_on2f"))
        _, _, t2a = plans_of(P, dirs[2], os.path.join(d, "c_on2a"), refs={"U2"})
        _, _, t2b = plans_of(P, dirs[2], os.path.join(d, "c_on2b"), refs={"U1"})
    (dU1, g1), (dU2, g2) = depths(t2, 0), depths(t2, 1)
    f1 = max(1, 600000 // g1) * g1
    f2 = max(1, 600000 // g2) * g2
    gap = array_rec(t2, 1)[0] - array_rec(t2, 0)[2]
    check("plan: facing (ball boxes 2 mm apart): U1's east side and U2's west side get depth g, the other sides the "
          "full depth", dU1 == [f1, f1, g1, f1] and dU2 == [g2, f2, f2, f2], (dU1, dU2, g1, g2))
    check("plan: facing: at least a2 (0.3 mm) between the two outer rings (%d nm)" % (gap - g1 - g2),
          gap - g1 - g2 >= 300000, gap)
    check("plan: facing: the same depths when each array is planned alone (the stage's --arrays <ref>): the rule "
          "reads every array of the board", depths(t2a, 0)[0] == dU2 and depths(t2b, 0)[0] == dU1,
          (depths(t2a, 0), depths(t2b, 0)))
    check("plan: 4 mm apart (> 2 x 0.6 + 2 x 1.0 mm): no facing rule",
          depths(t2f, 0)[0] == [f1] * 4 and depths(t2f, 1)[0] == [f2] * 4, (depths(t2f, 0), depths(t2f, 1)))
    # ---- node cap: a deep zone around the small 4 x 4 array
    with dest_on(land=2000000):
        _, pl4, t4 = plans_of(P, dirs[1], os.path.join(d, "c_cap4"))
    i4 = pl4[0][1]["dest"]
    dep4, g4 = depths(t4, 0)
    check("plan: node cap (LAND 2 mm around a 4 mm array): capped, grown nodes <= 2 x today's, the four depths scaled "
          "together (equal), each a multiple of g and >= g",
          i4["capped"] and i4["nodes"][1] <= 2.0 * i4["nodes"][0] and len(set(dep4)) == 1
          and dep4[0] % g4 == 0 and g4 <= dep4[0] < 2000000, (i4, dep4, g4))
    # ---- run_board: off = the parent's (rows, plan, calls); on: rows / summary dest
    calls = []

    def fake(cmd, log, mem_limit_gb=6.0, timeout=900):
        calls.append(list(cmd))
        if cmd[1] == "escape":
            out, rp = cmd[4], cmd[cmd.index("--report") + 1]
            pcbr_io.write_routes(out, {"stage": "escape", "tracks": [], "vias": [], "open": [], "stats": {}},
                                 pcbr_io.fnv1a64_file(cmd[2]))
            plan = open(cmd[3], encoding="ascii").read()
            tok = (" zone_depth=1,2,3,4 zone_nodes=900 legacy_nodes=400 zone_a1=1000000 zone_a2=300000 zone_p3=50000 "
                   "zone_cside=4000000 zone_ends=3 zone2_ends=1 legacy_ends=2 zone_split=0E:3/1/2 side_on=4 side_off=2 "
                   "side_none=0 audit_cut=1 zone_peeled=0 zone_thermal=0 zone_sides_closed=1 ring_why=closed:2 "
                   "zone_work=5 zone_cap=9 zone_stop=0 zone_searches=6 zone_iters=1 pops=77") if "DZONE" in plan else ""
            with open(rp, "w") as f:
                f.write("ESCRES 1\nESC 0 0 ok 0 1\nARRAY 0 work=0 seconds=0%s\nRESULT x\nEND\n" % tok)
            return 0, "", 0
        if cmd[1] == "check":
            with open(cmd[cmd.index("--report") + 1], "w") as f:
                f.write("RESULT x\n")
            return 0, "", 0
        raise AssertionError(cmd)

    def board_run(mod, out, **kw):
        real = mod.run_child
        mod.run_child = fake
        del calls[:]
        try:
            mod.run_board(dirs[0], out, exe="C:\\x\\pcbr.exe", time_limit=90.0, max_rounds=3, **kw)
        finally:
            mod.run_child = real
        j = json.load(open(os.path.join(out, "rows.json"), encoding="utf-8"))
        for r in j["rows"]:
            r.pop("plan_s", None)
            r.pop("realise_s", None)
        for r in j["summary"]["rounds"]:
            for k in ("plan_s", "rust_s"):
                r.pop(k, None)
        j["summary"].pop("wall_s", None)
        return j, open(os.path.join(out, "escape_plan.txt"), encoding="ascii").read(), [
            [x.replace(out, "OUT").replace(mod.PCBR_EXE, "PCBR_EXE") for x in c] for c in calls]
    j_off, p_off, c_off = board_run(P, os.path.join(d, "rb_off"))
    check("run_board: off: no dest key in rows or summary, no DZONE", "dest" not in j_off["summary"]
          and not any("dest" in r for r in j_off["rows"]) and "DZONE" not in p_off, j_off["summary"])
    if base_py:
        j_b, p_b, c_b = board_run(Pb, os.path.join(d, "rb_base"))
        check("run_board: off = the parent's: rows.json (times out), the plan, every child call (out dir as OUT)",
              (j_b, p_b, c_b) == (j_off, p_off, c_off), (j_b == j_off, p_b == p_off, c_b == c_off))
    with dest_on():
        j_on, p_on, _ = board_run(P, os.path.join(d, "rb_on"))
    r0 = j_on["rows"][0]
    check("run_board: on: the plan has DZONE; the row's dest = the plan's zone + the report's tokens; summary dest",
          "DZONE" in p_on and r0["dest"]["depth"] == [dd] * 4 and r0["dest"]["report"]["zone_ends"] == "3"
          and r0["dest"]["report"]["ring_why"] == "closed:2" and "work" not in r0["dest"]["report"]
          and j_on["summary"]["dest"] == {"parts": ["side", "zone"], "land": 600000, "ahead": 1000000, "a2": 300000,
                                          "sidepen": 4.0, "node_cap": 2.0}, (r0.get("dest"), j_on["summary"].get("dest")))


# ------------------------------------------------------------------------------------------------ stage
def dest_tokens(c):
    z = sum(1 for s in c["slots"] if s.get("cls", "zone1") == "zone1")
    lg = len(c["slots"]) - z
    return (" zone_depth=600000,600000,600000,600000 zone_nodes=900 legacy_nodes=400 zone_a1=1000000 zone_a2=300000 "
            "zone_p3=50000 zone_cside=4000000 zone_ends=%d zone2_ends=0 legacy_ends=%d zone_split=0E:%d/0/%d side_on=%d "
            "side_off=0 side_none=0 audit_cut=0 zone_peeled=0 zone_thermal=0 zone_sides_closed=0 ring_why=%s "
            "zone_work=1234 zone_cap=99999 zone_stop=0 zone_searches=5 zone_iters=1 pops=77"
            % (z, lg, z, lg, len(c["slots"]), ("notarget:%d" % lg) if lg else "-"))


class DestRunner(BL.BallRunner):
    """BallRunner whose children act on PCBR_ESC_DEST as the planner and the realiser would: the planner's rows.json
    gets summary.dest and rows[].dest, the realisation report the DEST tokens on its ARRAY line and one DEND line per
    slot (class from the slot's `cls`, default zone1; corridor x y -> `corr` or (x + 1 mm, y), band 150 um)."""

    def __call__(self, cmd, env, timeout, log_path):
        rv = super().__call__(cmd, env, timeout, log_path)
        names = [os.path.basename(str(c)).lower() for c in cmd]
        if "PCBR_ESC_DEST" not in env:
            return rv
        if "plan_escape.py" in names:
            pd = cmd[names.index("plan_escape.py") + 3]
            p = os.path.join(pd, "rows.json")
            j = json.load(open(p))
            j["summary"]["dest"] = {"parts": sorted(env["PCBR_ESC_DEST"].split(",")), "land": 600000}
            for r in j["rows"]:
                r["dest"] = {"depth": [600000] * 4, "facing": [False] * 4, "capped": False, "nodes": [400, 900],
                             "dside": 3, "report": {"zone_ends": "9"}}
            json.dump(j, open(p, "w"))
        elif len(cmd) > 1 and cmd[1] == "escape":
            rep = cmd[cmd.index("--report") + 1]
            ad = os.path.dirname(os.path.dirname(cmd[3]))
            c = self.cfg[[r for r in self.cfg if ad.endswith("_" + r)][0]]
            body = open(rep).read()
            dend = "".join("DEND 0 %d %d %s E on ok - %d %d %d %d 150000\n" % (
                k, s["ball"], s.get("cls", "zone1"), s["x"], s["y"],
                (s.get("corr") or (s["x"] + MM, s["y"]))[0], (s.get("corr") or (s["x"] + MM, s["y"]))[1])
                for k, s in enumerate(c["slots"]))
            body = body.replace("ARRAY 0 wall_stop=0", dend + "ARRAY 0 wall_stop=0" + dest_tokens(c))
            open(rep, "w").write(body)
        return rv


def stage_run(M, wd, cfgs, env=None, **kw):
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = DestRunner(cfgs)
    real = M.run_child
    M.run_child = fake
    try:
        res = M.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60, env=env, **kw)
    finally:
        M.run_child = real
    return res, fake.calls


TIMEKEYS = ("seconds", "plan_s", "realise_s", "check_s", "backstop_s", "s")


def norm(x, subs=()):
    """x without its time keys; strings with each (a, b) of subs replaced (the parent module's own paths)."""
    if isinstance(x, dict):
        return {k: norm(v, subs) for k, v in x.items() if k not in TIMEKEYS}
    if isinstance(x, (list, tuple)):
        return [norm(v, subs) for v in x]
    if isinstance(x, str):
        for a, b in subs:
            x = x.replace(a, b)
    return x


def first_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s: only in %s" % (path, k, "b" if k not in a else "a")
            dd = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if dd:
                return dd
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            dd = first_diff(x, y, "%s[%d]" % (path, i))
            if dd:
                return dd
        return None if len(a) == len(b) else "%s: lengths %d / %d" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, str(a)[:200], str(b)[:200])


def t_stage(tmp, base_py=None):
    saved = dict(os.environ)
    try:
        os.environ.update({"PCBR_ESC_DEST": "zone", "PCBR_ESC_DEST_LAND": "400", "pcbr_esc_dest_x": "1"})
        env = S.child_env("C:\\x\\pcbr.exe")
    finally:
        os.environ.clear()
        os.environ.update(saved)
    check("stage: child_env strips every PCBR_ESC_DEST* key, any case (D13)",
          not any(k.upper().startswith("PCBR_ESC_DEST") for k in env), sorted(k for k in env if "DEST" in k.upper()))
    wd, bp, pp = BL.setup(tmp, "dest_wd")
    hand = dict(os.environ, PCBR_ESC_DEST="zone,side", PCBR_ESC_DEST_AHEAD="300")   # set by hand: must not reach a child
    cfg = lambda: {"U1": BL.esc_cfg()}   # noqa: E731
    res0, calls0 = stage_run(S, wd, cfg(), env=hand, pre=pp, ball=True)
    rec0 = res0["record"]
    check("stage: off: no child gets a PCBR_ESC_DEST* key although the base env has two; no dest key in the record or "
          "a row; the hand-set keys are listed as removed",
          not any(k.upper().startswith("PCBR_ESC_DEST") for _, e in calls0 for k in e) and "dest" not in rec0
          and not any("dest" in r for r in rec0["per_array"])
          and {"PCBR_ESC_DEST", "PCBR_ESC_DEST_AHEAD"} <= set(rec0["env_removed"]), rec0["env_removed"])
    if base_py:
        OS = load("s1_escape_parent", os.path.join(base_py, "s1_escape.py"), base_py)
        subs = ((os.path.dirname(OS.PLANNER), os.path.dirname(S.PLANNER)),)
        resb, callsb = stage_run(OS, wd, cfg(), env=dict(os.environ), pre=pp, ball=True)
        res0b, calls0b = stage_run(S, wd, cfg(), env=dict(os.environ), pre=pp, ball=True)
        vb = norm([resb, [c for c, _ in callsb], [sorted(e) for _, e in callsb]], subs)
        v0 = norm([res0b, [c for c, _ in calls0b], [sorted(e) for _, e in calls0b]])
        check("stage: off = the parent's s1_escape (%s): run_escfirst's result and record, every child's argv and env "
              "keys (the planner's path as ours)" % base_py, vb == v0, first_diff(vb, v0))
        fb = BL.BallRunner({"U1": BL.esc_cfg()})
        OS.run_child, real = fb, OS.run_child
        try:
            stb = OS.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, ball=True)
        finally:
            OS.run_child = real
        fn = BL.BallRunner({"U1": BL.esc_cfg()})
        S.run_child, real = fn, S.run_child
        try:
            stn = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, ball=True)
        finally:
            S.run_child = real
        check("stage: off = the parent's run_stage record (times out)", norm(stb, subs) == norm(stn),
              first_diff(norm(stb, subs), norm(stn)))
    # ---- on
    dest = {"parts": "zone,side", "tune": {"PCBR_ESC_DEST_LAND": "400"}}
    c1 = BL.esc_cfg()
    c1["slots"][3]["cls"] = "legacy"
    c1["slots"][4]["cls"] = "legacy"
    res1, calls1 = stage_run(S, wd, {"U1": c1}, env=hand, pre=pp, ball=True, dest=dest)
    rec1, a1 = res1["record"], res1["record"]["per_array"][0]
    envs = [e for _, e in calls1]
    check("stage: on: every child gets PCBR_ESC_DEST=zone,side and the tuning key from dest (LAND 400), not the "
          "hand-set AHEAD", envs and all(e.get("PCBR_ESC_DEST") == "zone,side" and e.get("PCBR_ESC_DEST_LAND") == "400"
                                         and "PCBR_ESC_DEST_AHEAD" not in e for e in envs), envs[:1])
    d1 = a1.get("dest") or {}
    check("stage: on: row dest = the report's sums (zone 3, ring 2, side on 5, zone_work 1234), ring_why, split, "
          "5 ends, the plan's zone, the planner's constants",
          d1.get("zone_ends") == 3 and d1.get("legacy_ends") == 2 and d1.get("side_on") == 5
          and d1.get("zone_work") == 1234 and d1.get("ring_why") == {"notarget": 2} and d1.get("split") == {"0E": [3, 0, 2]}
          and len(d1.get("ends") or []) == 5 and d1["ends"][3][1] == "legacy" and d1["plan"][0]["dside"] == 3
          and "report" not in d1["plan"][0] and d1["constants"] == {"parts": ["side", "zone"], "land": 600000}, d1)
    rd = rec1.get("dest") or {}
    check("stage: on: record dest: parts, tune, constants, sums, handed by class (zone1 3, legacy 2), corridors checked 5, "
          "cut later 0", rd.get("parts") == "zone,side" and rd.get("tune") == {"PCBR_ESC_DEST_LAND": "400"}
          and rd.get("constants") == {"parts": ["side", "zone"], "land": 600000} and rd.get("zone_ends") == 3
          and rd.get("handed") == {"legacy": 2, "zone1": 3} and rd.get("corridor_checked") == 5
          and rd.get("corridor_cut_later") == 0 and rd.get("arrays_realised") == 1, rd)
    fake = DestRunner({"U1": c1})
    S.run_child, real = fake, S.run_child
    try:
        st = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", hand, pre=pp, ball=True, dest=dest)
    finally:
        S.run_child = real
    pa = st["per_array"][0]
    ej = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))
    check("stage: run_stage(dest=...) copies the record's dest; per array dest without ends and plan; escfirst.json "
          "(hashed into S3's signature) carries it", st["ok"] and st.get("dest") == rd and pa.get("dest")
          and "ends" not in pa["dest"] and "plan" not in pa["dest"] and pa["dest"]["zone_ends"] == 3
          and ej["record"]["dest"]["zone_ends"] == 3
          and os.path.join(wd, "s1e", "escfirst.json") in S.outputs(wd), (st.get("dest"), pa.get("dest")))
    # ---- the corridor audit: J1 first, then U1 whose copper crosses J1's slot corridor
    wd2, bp2, pp2 = BL.setup(tmp, "dest_later", j1=True)

    def j1cfg():
        return {"slots": [{"ball": 16, "net": 1, "layer": 0, "x": 28 * MM, "y": 6 * MM, "fid": 1, "side": "W",
                           "order": 0, "corr": (27 * MM, 6 * MM)}],
                "served": [], "failed": [], "dangling": [], "gnd": []}

    def u1cfg(layer=0, idx=1):
        # slot idx of U1 (ball 1, net 2; or ball 0, net 1 = the J1 slot's own net) ends at (27.5, 6) mm: its track
        # runs along y = 6 mm through J1's corridor
        c = BL.esc_cfg(failed=(), dangling=(), gnd=())
        c["slots"][idx].update(x=int(27.5 * MM), y=6 * MM, layer=layer)
        return c
    out = {}
    for nm, u in (("cross", u1cfg()), ("layer", u1cfg(layer=1)), ("own", u1cfg(idx=0))):
        r_, _ = stage_run(S, wd2, {"J1": j1cfg(), "U1": u}, env=dict(os.environ), pre=pp2, ball=True, dest=dest)
        rows = {r["ref"]: r for r in r_["record"]["per_array"]}
        out[nm] = (r_["record"]["dest"]["corridor_cut_later"], r_["record"]["dest"]["corridor_checked"],
                   rows["J1"]["dest"].get("cut_later"), rows["U1"]["dest"].get("cut_later"), rows["J1"]["kept"],
                   rows["U1"]["kept"])
    check("stage: corridor audit: U1 (after J1) hands over a track of another net on layer 0 through J1's slot corridor "
          "-> cut later 1 (J1's row), 6 corridors checked", out["cross"] == (1, 6, 1, 0, True, True), out["cross"])
    check("stage: corridor audit: the same track on layer 1, or on the slot's own net: not a cut",
          out["layer"][0] == 0 and out["own"][0] == 0, (out["layer"], out["own"]))
    # unit: read_dest_report / _seg_seg / dest_corridor_audit on its own
    rp = os.path.join(tmp, "dest_rep.txt")
    with open(rp, "w") as f:
        f.write("ESCRES 1\nDEND 0 0 7 zone2 N off cut - 1 2 3 4 5\nARRAY 0 wall_stop=0" + dest_tokens(
            {"slots": [{"cls": "zone2"}]}) + "\nARRAY 1 wall_stop=0" + dest_tokens({"slots": [{}, {"cls": "legacy"}]})
                + "\nRESULT x\nEND\n")
    rr = S.read_dest_report(rp)
    check("unit: read_dest_report sums two arrays, merges ring_why / split, one DEND row, per-array constants; None for a "
          "report without DEST tokens",
          rr["zone_ends"] == 1 and rr["legacy_ends"] == 2 and rr["ring_why"] == {"notarget": 2}
          and rr["split"] == {"0E": [1, 0, 2]} and rr["ends"] == [[7, "zone2", "N", "off", "cut", "-", 1, 2, 3, 4, 5]]
          and [a["aid"] for a in rr["arrays"]] == [0, 1] and rr["arrays"][0]["p3"] == 50000
          and S.read_dest_report(os.path.join(tmp, "nope.txt")) is None, rr)
    check("unit: _seg_seg: crossing 0, parallel 1 mm apart 1e6, end to end touching 0",
          S._seg_seg((0, 0), (10, 0), (5, -5), (5, 5)) == 0.0
          and abs(S._seg_seg((0, 0), (10, 0), (0, MM), (10, MM)) - MM) < 1e-6
          and S._seg_seg((0, 0), (10, 0), (10, 0), (20, 0)) == 0.0)


# ------------------------------------------------------------------------------------------------ pipeline (fakes)
import pipeline as PL  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False
FIXED_MT = 4.1e9


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    os.utime(path, (FIXED_MT, FIXED_MT))


def _step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PFake:
    """subprocess.run stand-in (test_s3_planetgt's Fake)."""

    def __init__(self, sample):
        self.sample, self.calls = sample, []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = _step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        fnv = lambda p: pcbr_io.fnv1a64_file(p).lower()   # noqa: E731
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d_ = cmd[4]
            os.makedirs(d_, exist_ok=True)
            shutil.copyfile(self.sample, os.path.join(d_, "board.pcbr"))
            os.utime(os.path.join(d_, "board.pcbr"), (FIXED_MT, FIXED_MT))
            if s == "one":
                _write(os.path.join(d_, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d_, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d_, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d_, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\n%sOPEN 9 time\nSTAT seconds_work %.3f\n"
                   "STAT open_connections 3\nSTAT open_conn_top GND:3\nEND\n"
                   % (fnv(cmd[2]), "".join("T %d 0 0 100000 - %d %d %d %d\n" % (n, n * MM, 2 * MM, n * MM + MM // 2, 2 * MM)
                                           for n in range(1, 10)), 0.9 * tl))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nSTAT seconds_work %.3f\nOPEN 9 time\nEND\n" % (fnv(cmd[2]), 0.9 * tl))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


class StageFake:
    def __init__(self):
        self.kw = []

    def __call__(self, wd, board_file, pcbr, env, **kw):
        self.kw.append({k: v for k, v in kw.items() if k not in ("pre", "only", "planner_board")})
        return {"ok": True, "s": 0.01, "fallback": None, "kept": 0, "arrays": 1, "tried": 1, "fell_back": 1}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    rp = routes_path or os.path.join(wd, "opt.routes")
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 499, "c1_complete": False,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
            "drc_route_errors": 0, "wl_exact_mm": 100.0, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


def prun(mod, tmp, name, board, env=None):
    root = os.path.join(tmp, "pipe", name)
    testkeep.rmtree(root, ignore_errors=True)
    wd = os.path.join(root, "boards", "b")
    orig = os.path.join(tmp, "pipe", "orig.kicad_pcb")
    os.makedirs(os.path.dirname(orig), exist_ok=True)
    _write(orig, "(kicad_pcb)")
    fake, stage = PFake(board), StageFake()
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, S.run_stage, S.triggers)
    os.environ.update(dict({"PCBR_TIER_HARD": "1", "PCBR_S1E": "1",
                            "PCBR_KICAD_LOCK": os.path.join(tmp, "pipe", "kicad.lock")}, **(env or {})))
    S.run_stage, S.triggers = stage, (lambda board_file, tier: (True, {"hard": True, "array_regions": 1, "run": True}))
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, False
    err, tb = None, None
    try:
        mod.run_board(orig, wd, board_id="b", pcbr=os.path.join(tmp, "pipe", "pcbr_fake"), threads=4, ingest=PL.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, S.run_stage, S.triggers = real
        os.environ.clear()
        os.environ.update(saved_env)
    st = json.load(open(os.path.join(wd, "stages.json"), encoding="utf-8")) if os.path.exists(
        os.path.join(wd, "stages.json")) else {}
    calls = [[[str(x).replace(root, "ROOT") for x in c], {k: v for k, v in kw.items() if k != "env"},
              sorted(k for k in (kw.get("env") or {}) if k != "PCBR_KICAD_STEP_CHILD")] for c, kw in fake.calls]
    return {"err": err, "tb": tb, "stages": st, "kw": stage.kw, "calls": calls}


def t_pipeline(tmp, base_py=None):
    board = T.synth_board(os.path.join(tmp, "pipe_board.pcbr"))
    sig = lambda R, s: (R["stages"].get(s) or {}).get("sig", "")   # noqa: E731
    R0 = prun(PL, tmp, "off", board)
    Rh = prun(PL, tmp, "off_hand", board, {"PCBR_ESC_DEST": "zone,side", "PCBR_S1E_DEST_PARTS": "zone"})
    R1 = prun(PL, tmp, "on", board, {"PCBR_S1E_DEST": "1"})
    Rz = prun(PL, tmp, "on_z", board, {"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": "zone"})
    Rt = prun(PL, tmp, "on_t", board, {"PCBR_S1E_DEST": "1", "PCBR_ESC_DEST_LAND": "400"})
    Rp = prun(PL, tmp, "on_pt", board, {"PCBR_S1E_DEST": "1", "PCBR_S1E_BALL": "1", "PCBR_S3_PLANETGT": "1"})
    Rbad = prun(PL, tmp, "bad", board, {"PCBR_S1E_DEST": "1", "PCBR_S1E_DEST_PARTS": "zones"})
    s0 = sig(R0, "S1e")
    check("pipeline: off (and with PCBR_ESC_DEST / the mask set by hand but no switch): no '|dest', run_stage without "
          "dest", R0["err"] is None and "|dest" not in s0 and R0["kw"] and "dest" not in R0["kw"][0]
          and sig(Rh, "S1e") == s0 and "dest" not in Rh["kw"][0], (R0["err"], s0, R0["kw"]))
    check("pipeline: on: S1e's signature = off + '|dest' before s1p_sig; run_stage gets dest = dest_config's",
          R1["err"] is None and sig(R1, "S1e").count("|dest") == 1 and sig(R1, "S1e").replace("|dest", "", 1) == s0
          and R1["kw"] == [dict(R0["kw"][0], dest={"parts": "zone,side", "tune": {}})], (sig(R1, "S1e"), R1["kw"]))
    check("pipeline: mask zone -> '|dest:zone'; LAND 400 -> '|dest|land=400' and the tune in dest",
          sig(Rz, "S1e").replace("|dest:zone", "", 1) == s0 and sig(Rt, "S1e").replace("|dest|land=400", "", 1) == s0
          and Rt["kw"][0]["dest"] == {"parts": "zone,side", "tune": {"PCBR_ESC_DEST_LAND": "400"}},
          (sig(Rz, "S1e"), sig(Rt, "S1e")))
    check("pipeline: with BALL and PLANETGT: '|ball|s3pt|dest' in S1e's signature", "|ball|s3pt|dest" in sig(Rp, "S1e"),
          sig(Rp, "S1e"))
    check("pipeline: a bad mask fails the board (ValueError naming PCBR_S1E_DEST_PARTS)",
          Rbad["err"] is not None and "PCBR_S1E_DEST_PARTS" in Rbad["err"], Rbad["err"])
    check("pipeline: S3's signature without a hand-over is the off one (nothing reaches S3)",
          sig(R1, "S3") == sig(R0, "S3") and sig(R0, "S3"), (sig(R1, "S3"), sig(R0, "S3")))
    if base_py:
        PB = load("pipeline_parent", os.path.join(base_py, "pipeline.py"))
        PB.HERE, PB.INGEST, PB.HARNESS = PL.HERE, PL.INGEST, PL.HARNESS
        Rb = prun(PB, tmp, "off", board)
        dd = [k for k in ("err", "kw", "calls") if Rb[k] != R0[k]]
        st_b = {k: {kk: vv for kk, vv in v.items() if kk not in ("s", "t") and not kk.endswith("_s")}
                for k, v in Rb["stages"].items()}
        st_0 = {k: {kk: vv for kk, vv in v.items() if kk not in ("s", "t") and not kk.endswith("_s")}
                for k, v in R0["stages"].items()}
        check("pipeline: off = the parent's pipeline.py (%s): every call (argv, kwargs, env keys), run_stage's keywords, "
              "stages.json without times" % base_py, not dd and st_b == st_0, (dd, Rb["err"]))


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1e_dest", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e_dest")
    os.makedirs(tmp, exist_ok=True)
    base = opts.get("base")
    t_keys(tmp)
    t_plan(tmp, base)
    t_stage(tmp, base)
    t_pipeline(tmp, base)
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
