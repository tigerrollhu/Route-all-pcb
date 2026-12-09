"""Tests of rung H ARRAYS_ROBUST (PCBR_ARRAYS_ROBUST=1; py\\plan_escape.py find_arrays / _fp_array and the robust rule's
helpers, the `arrays` step; py\\ingest.py escape_detector / pin_arrays / bga_packages; py\\pipeline.py's S0 and S1e
signatures). Light: Python only; the `arrays` step runs as a real child on a small synthetic board; pipeline.run_board
runs with fake processes (test_ownrules' fakes); no KiCad, no exe, no box.

  python -I test_arrays_robust.py --tmp <dir> [--base <2b0dfae's py dir>] [--ht <root of S0 board dirs with board.pcbr>]
                                  [--prefix <27d9ea5's py dir>]

  rule      a synthetic board: JIT (H02 U5's ball columns and rows, +-2 um off the 0.8 mm lattice, 78 balls), JITR (12 x 12
            at 1 mm, each pad -2..+2 um off: found as before), JOFF (10 x 10 at 0.8 mm, each pad -2..+2 um off, one pad
            1.5 pitches below and left), OFFG (H16 U2: 96 balls at 0.8 mm, 16 x 9, four pads off the grid below and
            left of it, the footprint turned 180 deg), EMMC (14 x 14 at 0.5 mm, 148 balls, three pads off the grid,
            H17 U5), LOUT (an L-shaped 10 x 10 field at 0.65 mm, 75 balls, one pad 1.5 pitches below and left), LSHP
            (the L without that pad), KEEP (12 x 12 at 0.8 mm with one pad 0.9 pitch off its corner: found as before,
            13 x 13), CONN (2 x 30 connector at 0.5 mm, +-2 um, two mounting pads), QFN (48 + exposed pad + four corner
            pads), FEW (a 4 x 4 grid among 30 pads off it), QFPJ (a QFP-100 at 0.5 mm, columns and rows +-2 um, a
            corner pad off the grid), PERJ (a 9 x 9 LGA ring at 0.5 mm and one exposed GND pad, +-2 um, a corner pad
            off the grid): off, the rule as before (and 2b0dfae's with --base, arrays and why field for field); on,
            JIT / JOFF / OFFG / EMMC / LOUT found with their balls, steps and grids, JITR / LSHP / KEEP as before field
            for field, CONN (rows), QFN and FEW (40 %) still rejected, QFPJ / PERJ (the rule as before: a grid test)
            reach the fill / perimeter test in the robust attempt and are rejected there; the switch's values; the
            helpers;
  s0        ingest.escape_detector copies the rule's helpers and reads the switch (env on = robust=True, off = the rule
            as before); pin_arrays(judge=True) ignores the switch; robust_only marks only the added arrays and only
            with the switch; bga_packages makes a robust_only array no BGA package;
  step      `plan_escape.py arrays` as a child: off, arrays.json without a robust key (equal to 2b0dfae's byte for byte
            with --base); on, the added arrays listed, "robust": true, the leak guard passes, the switch reaches it
            through s1_escape.child_env;
  judge     `plan_escape.py judge` (judge_board) on the fixture with a human.routes: the rule as before with the switch
            on too (JIT gets no vias_human);
  pipeline  _arrays_sig (|arrays=<_sig of plan_escape.py> on, '' off; it follows plan_escape.py); |arrays in S0's
            signature before |drcfix and in S1e's after |units, before |drcfix; run_board with fake processes: S0's
            signature gains |arrays=.. with the switch only, S0 is not reused across it;
  order     the S1e order fix (s1_escape.robust_config / robust_sig / robust_order; run_escfirst / run_stage robust):
            the step's robust_only marks (on: the five added arrays; off: no key); the units the rule as before finds
            first in their order as before (LSHP JITR KEEP), the robust-only ones after (LOUT JIT OFFG JOFF EMMC), under
            UNITS and under S0's regions (its own marks-only `arrays` child); limit 540 only when a robust-only unit runs
            (300 when the filter leaves none, a given limit wins, the step failing or the switch missing in the children:
            order and limit as before); the records (escfirst.json robust; the stage record robust, stage_backstop_s, per
            array backstop_s); a board with no robust-only array: every stage file byte for byte and escfirst.json (but
            robust and wall times) as without the fix (27d9ea5's s1_escape with --prefix, and this tree's robust off);
            pipeline: |rorder after |arrays in S1e's signature and in S3's (s1e_sig), robust to run_stage, only with the
            switch; with --prefix every signature off equal to 27d9ea5's pipeline, on S1e / S3 = 27d9ea5's + |rorder;
  ht        (--ht, with --base) the stored S0 boards: off, find_arrays / why / S0's copy / pin_arrays equal to
            2b0dfae's on every board; on, the arrays added are exactly H02 U5, H08 U10, H16 U2 U3, H17 U2 U3 U5 with
            78 / 96 / 96 96 / 96 96 153 balls and no other array changes; S1e's units (s1_escape.array_units) under
            off, PCBR_S1E_UNITS=planner, ROBUST and both: H10 changes with UNITS only, H02 H08 H16 H17 with ROBUST only,
            both = the union, every other board the same under all four; the S1e order with the fix: the arrays as before
            first in their order without the switch on every board (both unit modes), a robust-only unit (limit 540) on
            H02 H08 H16 H17 only, H16 / H17 U1 first.
"""
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as T  # noqa: E402

check = T.check
UM = 1000
MM = 1000000
GND = 41
ENV = "PCBR_ARRAYS_ROBUST"
BASE = None    # 2b0dfae's plan_escape (--base), or None


def env_set(v):
    if v is None:
        os.environ.pop(ENV, None)
    else:
        os.environ[ENV] = v


# ------------------------------------------------------------------------------------------------ fixtures

def _jit(k, a, b):
    """a deterministic offset in [-2, 2] um"""
    return ((k * a + b) % 5 - 2) * UM


def fixtures():
    """{ref: (rot_mdeg, [(x, y, net)] in the footprint frame, nm)}"""
    F = {}
    # JIT: H02 U5 (DDR3 x8, 78 balls): columns and rows as the board has them (um)
    xs = [-3202, -2400, -1601, 1600, 2398, 3200]
    ys = [-4800, -4000, -3202, -2400, -1601, -802, 0, 800, 1600, 2398, 3200, 3999, 4799]
    F["JIT"] = (0, [(x * UM, y * UM, 1 + (i * 13 + j) % 20 if (i + j) % 3 else GND)
                    for i, x in enumerate(xs) for j, y in enumerate(ys)])
    # JITR: 12 x 12 at 1 mm, each pad -2..+2 um off in x and y (the rule as before finds it: kept as it is)
    F["JITR"] = (0, [(-5500 * UM + i * MM + _jit(i * 12 + j, 7, 3), -5500 * UM + j * MM + _jit(i * 12 + j, 11, 1),
                      GND if (i + j) % 4 == 0 else 1 + (i + 2 * j) % 20) for i in range(12) for j in range(12)])
    # JOFF: 10 x 10 at 0.8 mm, each pad -2..+2 um off, and one pad 1.5 pitches below and left of the corner
    F["JOFF"] = (0, [(i * 800 * UM + _jit(i * 10 + j, 3, 2), j * 800 * UM + _jit(i * 10 + j, 7, 4),
                      GND if (i * j) % 5 == 2 else 1 + (i + j) % 20) for i in range(10) for j in range(10)]
                 + [(-1200 * UM, -1200 * UM, GND)])
    # OFFG: H16 U2 (DDR3 x16, 96 balls at 0.8 mm: 16 columns, rows 0-2 and 6-8) and four pads off the grid
    pads = [(-6000 * UM + i * 800 * UM, y * UM, GND if (i + j) % 5 == 0 else 1 + (3 * i + j) % 20)
            for i in range(16) for j, y in enumerate([-3200, -2400, -1600, 1600, 2400, 3200])]
    pads += [(-6650 * UM, -5500 * UM, GND), (-6500 * UM, -4500 * UM, GND), (6650 * UM, 5500 * UM, GND),
             (6500 * UM, 4500 * UM, GND)]
    F["OFFG"] = (180000, pads)
    # EMMC: 14 x 14 at 0.5 mm without the inner 8 x 8 but its middle 4 x 4 (148 balls), three pads off the grid (H17 U5)
    pads = []
    for i in range(14):
        for j in range(14):
            inner = 3 <= i <= 10 and 3 <= j <= 10
            mid = 5 <= i <= 8 and 5 <= j <= 8
            if inner and not mid:
                continue
            pads.append((-3250 * UM + i * 500 * UM, -3250 * UM + j * 500 * UM, GND if mid else 1 + (i * 5 + j) % 20))
    pads += [(-6500 * UM, -5750 * UM, 0), (6500 * UM, -5750 * UM, 0), (-6500 * UM, 5750 * UM, 0)]
    F["EMMC"] = (0, pads)
    # LSHP / LOUT: a 10 x 10 field at 0.65 mm without its top-right 5 x 5 (75 balls); LOUT adds a pad 1.5 pitches
    # below and left of the corner (it sets the lowest corner of the rule as before; every ball is then 0.5 off)
    L = [(i * 650 * UM, j * 650 * UM, GND if (i * j) % 7 == 3 else 1 + (i + 3 * j) % 20)
         for i in range(10) for j in range(10) if not (i >= 5 and j >= 5)]
    F["LSHP"] = (0, list(L))
    F["LOUT"] = (0, L + [(-975 * UM, -975 * UM, GND)])
    # KEEP: 12 x 12 at 0.8 mm and one pad 0.9 pitch below and left of the corner (the rule as before finds it, 13 x 13)
    F["KEEP"] = (0, [(i * 800 * UM, j * 800 * UM, GND if (i + j) % 6 == 1 else 1 + (i + j) % 20)
                     for i in range(12) for j in range(12)] + [(-720 * UM, -720 * UM, 3)])
    # CONN: 2 x 30 at 0.5 mm, +-2 um, two mounting pads
    F["CONN"] = (0, [(i * 500 * UM + _jit(i, 3, j), j * 3 * MM + _jit(i, 7, j), 1 + (i + j) % 40)
                     for i in range(30) for j in range(2)] + [(-2 * MM, 1500 * UM, GND), (16500 * UM, 1500 * UM, GND)])
    # QFN: 48 pads (12 a side at 0.5 mm, rows 3.45 mm out), the exposed pad, four corner pads
    q = []
    for k in range(12):
        t = -2750 * UM + k * 500 * UM
        q += [(t, -3450 * UM, 1 + k), (3450 * UM, t, 13 + k), (-t, 3450 * UM, 25 + k % 15), (-3450 * UM, -t, 1 + (k + 5) % 40)]
    q += [(0, 0, GND)] + [(sx * 3600 * UM, sy * 3600 * UM, GND) for sx in (-1, 1) for sy in (-1, 1)]
    F["QFN"] = (0, q)
    # FEW: a 4 x 4 grid at 1 mm (16 pads) among 30 pads off it (a lattice of < 40 % of the pads)
    few = [(i * MM, j * MM, 1 + (i + j) % 9) for i in range(4) for j in range(4)]
    few += [(int((5 + 2.37 * k) * MM) + (k * 131) % 997 * UM, int((0.61 * k * k) % 9 * MM) + (k * 173) % 991 * UM, 10 + k)
            for k in range(30)]
    F["FEW"] = (0, few)
    # QFPJ: a QFP-100 (25 a side at 0.5 mm, rows 7.5 mm out, on the 0.5 mm lattice), its columns and rows -2..+2 um off
    # it in H02 U5's way, and a corner pad 3.5 pitches out (it sets the lowest corner of the rule as before): the
    # robust attempt gets the 0.5 mm lattice and reaches the fill test (100 pads on a 31 x 31 grid)
    q = []
    for k in range(25):
        t = -6000 * UM + k * 500 * UM + JOX[k] * UM
        r = 7500 * UM + JOX[(7 * k) % 25] * UM
        q += [(t, -r, 1 + k % 40), (r, t, 1 + (k + 10) % 40), (-t, r, 1 + (k + 20) % 40), (-r, -t, 1 + (k + 30) % 40)]
    F["QFPJ"] = (0, q + [(-9250 * UM, -9250 * UM, GND)])
    # PERJ: an LGA ring (9 x 9 at 0.5 mm, its 32 outer pads signals) and the exposed pad (one GND pad at the middle),
    # its columns and rows -2..+2 um off the lattice in H02 U5's way, and a corner pad 1.5 pitches out: the robust
    # attempt gets the 9 x 9 grid (fill 0.41) and reaches the perimeter test (one net inside the outer ring)
    q = []
    for i in range(9):
        for j in range(9):
            if i in (0, 8) or j in (0, 8):
                q.append(((i - 4) * 500 * UM + JOX[i] * UM, (j - 4) * 500 * UM + JOX[j + 3] * UM, 1 + (3 * i + 5 * j) % 40))
    F["PERJ"] = (0, q + [(0, 0, GND), (-2750 * UM, -2750 * UM, GND)])
    return F


# QFPJ / PERJ: a column's (row's) offset from the lattice in um, by its index (gaps of 496-504 um)
JOX = (0, 2, -1, 2, -2, 1, 0, -2, 2, -1, 1, -2, 2, 0, -1, 2, -2, 1, -1, 2, 0, -2, 1, 2, -1)
ORDER = ("JIT", "JITR", "JOFF", "OFFG", "EMMC", "LSHP", "LOUT", "KEEP", "CONN", "QFN", "FEW", "QFPJ", "PERJ")


def write_board(path, regions=None):
    """The fixtures as one board.pcbr (each footprint at its own place, pads turned by its rotation). regions: refs that
    get an S0 `REGION <rid> E * array:<ref>` record (rid 1, 2, .. in the given order; a 24 mm square on the footprint)."""
    F = fixtures()
    L = ["# synthetic ARRAYS_ROBUST fixture (test_arrays_robust.py)", "PCBR 1", "BOARD arrays_robust",
         "SOURCE hand-written", "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1",
         "RULE eps 0", "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
         "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through", "CLASS 0 Default", "PROFILE 0 0 100000 100000",
         "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
         "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000", "REGION 0 I * board"]
    for rid, ref in enumerate(regions or [], 1):
        fid = ORDER.index(ref)
        cx, cy = (20 + 30 * (fid % 4)) * MM, (20 + 30 * (fid // 4)) * MM
        x0, y0, x1, y1 = cx - 12 * MM, cy - 12 * MM, cx + 12 * MM, cy + 12 * MM
        L += ["REGION %d E * array:%s" % (rid, ref), "RPOLY %d 1 4 %d %d %d %d %d %d %d %d" % (rid, x0, y0, x1, y0, x1, y1,
                                                                                            x0, y1)]
    L += ["NET 0 % 0 0 X"] + ["NET %d S%d 0 -1 S" % (n, n) for n in range(1, GND)] + ["NET %d GND 0 -1 Z" % GND]
    place = {}
    for fid, ref in enumerate(ORDER):
        cx, cy = (20 + 30 * (fid % 4)) * MM, (20 + 30 * (fid // 4)) * MM
        place[ref] = (fid, cx, cy)
        L.append("FP %d %s %d %d %d F 0" % (fid, ref, cx, cy, F[ref][0]))
    pid = 0
    for ref in ORDER:
        fid, cx, cy = place[ref]
        a = F[ref][0] / 1000.0 * math.pi / 180.0
        ca, sa = math.cos(a), math.sin(a)
        for k, (x, y, net) in enumerate(F[ref][1]):
            X, Y = int(round(cx + x * ca - y * sa)), int(round(cy + x * sa + y * ca))
            L.append("PAD %d %d %d %d %d %d smd 0" % (pid, fid, k + 1, net, X, Y))
            L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, net, X, Y, 120000))
            L.append("MASK %d 0 C %d %d %d" % (pid, X, Y, 170000))
            pid += 1
    W = 140 * MM
    L += ["ZONE 0 %d 2 0 200000 100000 solid 0 0 0" % GND, "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (W, W, W, W),
          "OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (W, W, W, W), "EDGE 0 K 0 0 %d 0 50000" % W, "END"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path


# expected with the switch on: ref -> (n, nx, ny, px, py, off_grid)
FOUND = {"JIT": (78, 9, 13, 800000, 800000, 0), "JOFF": (100, 10, 10, 800000, 800000, 1),
         "OFFG": (96, 16, 9, 800000, 800000, 4), "EMMC": (148, 14, 14, 500000, 500000, 3),
         "LOUT": (75, 10, 10, 650000, 650000, 1)}
AS_BEFORE = ("JITR", "LSHP", "KEEP")   # found by the rule as before: kept field for field
REJECTED = ("CONN", "QFN", "FEW", "QFPJ", "PERJ")   # rejected with the switch on too
# the robust attempt's lattice reaches the fill / perimeter test (the rule as before: a grid test)
REACH = {"QFPJ": "fill", "PERJ": "perimeter"}


def by_ref(arrs):
    return {a["ref"]: a for a in arrs}


# ------------------------------------------------------------------------------------------------ rule

def t_rule(tmp):
    import plan_escape as P
    bp = write_board(os.path.join(tmp, "rule", "board.pcbr"))
    b = pcbr_io.read_board(bp)
    check("rule: fixture parses (%d footprints)" % len(ORDER), len(b["fps"]) == len(ORDER))
    env_set(None)
    w_off = {}
    off = P.find_arrays(b, why=w_off)
    off_refs = sorted(a["ref"] for a in off)
    tests_off = {b["fps"][f]["ref"]: t for f, (t, _) in w_off.items()}
    check("rule: off, the rule as before finds JITR, LSHP and KEEP only; JIT, JOFF, OFFG, EMMC, LOUT rejected by its "
          "grid tests", off_refs == sorted(AS_BEFORE) and all(tests_off.get(r) in ("nn-grid", "nn-pitch")
                                                                for r in FOUND), (off_refs, tests_off))
    for r in FOUND:
        print("   off: %s %s" % (r, tests_off.get(r)))
    if BASE is not None:
        w_b = {}
        ab = BASE.find_arrays(b, why=w_b)
        check("rule: off equals 2b0dfae's find_arrays field for field, and its why", ab == off and w_b == w_off)
    for v in ("", "0", "true", "yes", "on", "2"):
        env_set(v)
        check("rule: %s=%r is off (the rule as before, field for field)" % (ENV, v), P.find_arrays(b) == off)
    env_set("1")
    check("rule: robust=False with the switch set is the rule as before", P.find_arrays(b, robust=False) == off)
    env_set(" 1 ")
    on_env = P.find_arrays(b)
    env_set(None)
    w_on = {}
    on = P.find_arrays(b, why=w_on, robust=True)
    check("rule: %s=' 1 ' (stripped) is on, equal to robust=True" % ENV, on_env == on)
    check("rule: why does not change the result (on)", P.find_arrays(b, robust=True) == on)
    got = by_ref(on)
    for ref, (n, nx, ny, px, py, og) in sorted(FOUND.items()):
        a = got.get(ref)
        val = None if a is None else (a["n"], a["nx"], a["ny"], a["px"], a["py"], a["off_grid"])
        ij = sorted(a["idx"].values()) if a else []
        check("rule: on, %s found: %d balls, %d x %d at %d x %d nm, %d off the grid; indices from 0" % (
            ref, n, nx, ny, px, py, og), val == (n, nx, ny, px, py, og) and min(i for i, _ in ij) == 0
            and min(j for _, j in ij) == 0, val)
    # the balls are the lattice's pads: OFFG's / EMMC's / LOUT's off-grid pads are not in the array
    F = fixtures()
    for ref in ("JOFF", "OFFG", "EMMC", "LOUT"):
        a = got.get(ref)
        nb = FOUND[ref][0]
        ok = a is not None and sorted(a["idx"]) == sorted(a["all_pids"])[:nb] and len(a["all_pids"]) == len(F[ref][1])
        check("rule: on, %s: the pads off the grid stay out of the array (obstacles in all_pids)" % ref, ok)
    oa = by_ref(off)
    check("rule: on, JITR, LSHP and KEEP are the rule as before's arrays field for field (KEEP stays 13 x 13)",
          all(got.get(r) == oa.get(r) for r in AS_BEFORE) and oa["KEEP"]["nx"] == 13, [got.get(r, {}).get("nx")
                                                                                     for r in AS_BEFORE])
    tests_on = {b["fps"][f]["ref"]: t for f, (t, _) in w_on.items()}
    fid_of = {fp["ref"]: f for f, fp in enumerate(b["fps"])}
    check("rule: on, CONN (rows), QFN and FEW (a lattice under 40 %% of the pads: nn-grid) still rejected",
          all(r not in got for r in REJECTED) and tests_on.get("CONN") == "rows" and tests_on.get("FEW") == "nn-grid"
          and "QFN" in tests_on, tests_on)
    for r, t in sorted(REACH.items()):
        check("rule: on, %s: the rule as before rejects it by a grid test (%s), the robust attempt gets the lattice and "
              "the %s test rejects it" % (r, tests_off.get(r), t), r not in got and r not in oa
              and tests_off.get(r) in ("nn-grid", "nn-pitch") and tests_on.get(r) == t, (tests_off.get(r), w_on.get(
                  fid_of[r])))
    qd = w_on.get(fid_of["QFPJ"], ("", ""))[1]
    check("rule: on, QFPJ's fill test sees the 0.5 mm lattice (100 pads on 31 x 31; the corner pad off it)",
          qd.startswith("100 pads on a 31 x 31 grid") and "fill 0.104" in qd, qd)
    check("rule: on, no why entry for an array found by the robust attempt",
          all(r not in tests_on for r in list(FOUND) + list(AS_BEFORE)), tests_on)
    for r in REJECTED:
        print("   on: %s %s" % (r, w_on.get(fid_of[r])))
    check("rule: on, order largest first", [a["n"] for a in on] == sorted((a["n"] for a in on), reverse=True))
    # the helpers
    check("rule: _jitter_tol: 0.5 % of the step, at least 3 um", P._jitter_tol(800000) == 4000.0
          and P._jitter_tol(400000) == 3000.0 and P._jitter_tol(1270000) == 6350.0)
    check("rule: _robust_step on H02 U5's columns: 800 um (the rule as before: none)",
          P._robust_step([x * UM for x in (-3202, -2400, -1601, 1600, 2398, 3200)]) == 800000
          and P._dominant_step([x * UM for x in (-3202, -2400, -1601, 1600, 2398, 3200)]) is None)
    check("rule: _phase_classes joins residues across 0 (799.5 um and 0.5 um mod 800 um)",
          P._phase_classes([799500.0, 500.0, 400000.0], 800000) == [0, 0, 1])
    return b, off, on


# ------------------------------------------------------------------------------------------------ s0

def t_s0(b, off, on):
    import ingest
    det = ingest.escape_detector()
    model = {"pads": b["pads"], "fps": b["fps"]}
    env_set(None)
    check("s0: S0's copy, switch off: the rule as before", det(model) == off and det(model, robust=False) == off)
    env_set("1")
    check("s0: S0's copy reads the switch (os.environ, the copied _arrays_robust): on = plan_escape's robust rule",
          det(model) == on and ingest.escape_robust() is True)
    pj = ingest.pin_arrays(b["pads"], b["fps"], judge=True)
    pr = ingest.pin_arrays(b["pads"], b["fps"])
    env_set(None)
    p0 = ingest.pin_arrays(b["pads"], b["fps"])
    check("s0: pin_arrays off: no robust_only key; judge=True with the switch on: the same list",
          all("robust_only" not in a for a in p0) and pj == p0, [a["ref"] for a in pj])
    ro = {a["ref"]: a["robust_only"] for a in pr}
    check("s0: pin_arrays on: robust_only true for the added arrays only",
          ro == dict({r: True for r in FOUND}, **{r: False for r in AS_BEFORE}), ro)
    check("s0: pin_arrays on: the arrays as before carry the same rings and pads",
          all({k: v for k, v in a.items() if k != "robust_only"} in p0 for a in pr if not a["robust_only"]))
    added = [a for a in pr if a["robust_only"]]
    got = ingest.bga_packages(None, None, None, added, b["pads"], b["fps"], 0, 4)
    check("s0: bga_packages: an array only the robust rule finds is no BGA package (the judge side's list is the "
          "rule as before)", got == [] and all(a["not_bga"].startswith("PCBR_ARRAYS_ROBUST only") for a in added),
          [a.get("not_bga") for a in added])
    src = open(os.path.join(HERE, "ingest.py"), encoding="utf-8").read()
    check("s0: run_one passes judge to pin_arrays and reports arrays_robust on the router side only",
          "all_arrays = pin_arrays(pads_m, fps_m, judge=judge)" in src
          and 'if not judge and escape_robust():\n            rep["arrays_robust"]' in src.replace("\r\n", "\n"))


# ------------------------------------------------------------------------------------------------ step

def t_step(tmp, base_dir):
    d = os.path.join(tmp, "step")
    testkeep.rmtree(d, ignore_errors=True)
    write_board(os.path.join(d, "board.pcbr"))
    res = {}
    for tag, val in (("off", None), ("on", "1")):
        env_set(val)
        env = S.child_env(None)
        env_set(None)
        out = os.path.join(d, "out_" + tag)
        cmd = [sys.executable, "-I", S.PLANNER, "arrays", d, out]
        S.leak_guard(cmd, env)
        rc, _, to = S.run_child(cmd, env, 300, os.path.join(d, "arrays_%s.log" % tag))
        p = os.path.join(out, "arrays.json")
        res[tag] = (rc, to, open(p, "rb").read() if os.path.exists(p) else b"", env.get(ENV))
    j_off = json.loads(res["off"][2] or b"{}")
    j_on = json.loads(res["on"][2] or b"{}")
    n_off = {a["ref"]: a["n"] for a in j_off.get("arrays", [])}
    check("step: off: arrays.json lists JITR, KEEP and LSHP, no robust key", res["off"][0] == 0
          and sorted(n_off) == sorted(AS_BEFORE) and "robust" not in j_off, n_off)
    check("step: on: the switch reaches the child (s1_escape.child_env keeps it), the leak guard passes, arrays.json "
          "adds JIT JOFF OFFG EMMC LOUT with their balls and \"robust\": true", res["on"][0] == 0 and res["on"][3] == "1"
          and j_on.get("robust") is True and {a["ref"]: a["n"] for a in j_on.get("arrays", [])}
          == dict({r: v[0] for r, v in FOUND.items()}, **n_off), [(a["ref"], a["n"]) for a in j_on.get("arrays", [])])
    check("step: off: no array carries robust_only; on: robust_only true for JIT JOFF OFFG EMMC LOUT (the rule as before "
          "does not return them), false for JITR KEEP LSHP",
          all("robust_only" not in a for a in j_off.get("arrays", []))
          and {a["ref"]: a.get("robust_only") for a in j_on.get("arrays", [])}
          == dict({r: True for r in FOUND}, **{r: False for r in AS_BEFORE}),
          [(a["ref"], a.get("robust_only")) for a in j_on.get("arrays", [])])
    rej_on = {r["ref"]: r["test"] for r in j_on.get("rejected", [])}
    check("step: on: CONN, QFN, FEW, QFPJ and PERJ listed as rejected (>= 25 pads) with their tests (QFPJ fill, PERJ "
          "perimeter)", rej_on.get("CONN") == "rows" and set(rej_on) == set(REJECTED)
          and all(rej_on.get(r) == t for r, t in REACH.items()), j_on.get("rejected"))
    if base_dir:
        out = os.path.join(d, "out_base")
        env = S.child_env(None)
        cmd = [sys.executable, "-I", os.path.join(base_dir, "plan_escape.py"), "arrays", d, out]
        rc, _, _ = S.run_child(cmd, env, 300, os.path.join(d, "arrays_base.log"))
        p = os.path.join(out, "arrays.json")
        check("step: off: arrays.json equal byte for byte to 2b0dfae's step", rc == 0 and os.path.exists(p)
              and open(p, "rb").read() == res["off"][2])


# ------------------------------------------------------------------------------------------------ judge

def t_judge(tmp):
    """`plan_escape.py judge` (judge_board, the judge side): the human's vias in each array box by the rule as before
    whatever the switch, so a robust-only array (JIT) gets no vias_human with the switch on either."""
    import plan_escape as P
    d = os.path.join(tmp, "judge")
    bp = write_board(os.path.join(d, "board.pcbr"))
    b = pcbr_io.read_board(bp)
    # one human via at the middle of JIT (only the robust rule finds it) and of JITR (the rule as before finds it)
    vias = ["V 1 0 %d %d 400000 200000 -" % (fp["x"], fp["y"]) for fp in b["fps"] if fp["ref"] in ("JIT", "JITR")]
    with open(os.path.join(d, "human.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write("PCBR-ROUTES 1\nSOURCE %s\nSTAGE human\n%s\nEND\n" % (pcbr_io.fnv1a64_file(bp), "\n".join(vias)))
    res = {}
    for tag, val in (("off", None), ("on", "1")):
        out = os.path.join(d, "out_" + tag)
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "rows.json"), "w", encoding="utf-8") as f:
            json.dump({"rows": [{"ref": r} for r in ("JIT", "JITR", "QFN")], "summary": {}}, f)
        env_set(val)
        try:
            rc = P.judge_board(d, out)
        finally:
            env_set(None)
        j = json.load(open(os.path.join(out, "rows.json"), encoding="utf-8"))
        res[tag] = (rc, {r["ref"]: r["vias_human"] for r in j["rows"]})
    want = (0, {"JIT": None, "JITR": 1, "QFN": None})
    check("judge: judge_board runs the rule as before with %s=1 too (JIT, an array only the robust rule finds: no "
          "vias_human; JITR: its via)" % ENV, len(vias) == 2 and res["off"] == want and res["on"] == want, res)


# ------------------------------------------------------------------------------------------------ pipeline

class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def t_pipeline(tmp):
    import pipeline as P
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read().replace("\r\n", "\n")
    pe = os.path.join(HERE, "plan_escape.py")
    on_sig = "|arrays=" + P._sig([pe])
    for v, want in ((None, ""), ("1", on_sig), (" 1", on_sig), ("0", ""), ("true", ""), ("", "")):
        env_set(v)
        check("pipeline: _arrays_sig with %s=%r is %r" % (ENV, v, want), P._arrays_sig() == want)
    env_set(None)
    # S0 runs plan_escape.py's detector (ingest.escape_detector): with the switch S0's signature follows that file, off
    # it is '' whatever the file (a copy of it in tmp, pipeline.HERE pointed there for the check only)
    d = os.path.join(tmp, "sig_pe")
    os.makedirs(d, exist_ok=True)
    cp = os.path.join(d, "plan_escape.py")
    shutil.copy2(pe, cp)
    here = P.HERE
    try:
        P.HERE = d
        env_set("1")
        s_a = P._arrays_sig()
        st = os.stat(cp)
        os.utime(cp, (st.st_atime, st.st_mtime + 10))
        s_b = P._arrays_sig()
        env_set(None)
        s_off = P._arrays_sig()
    finally:
        P.HERE = here
        env_set(None)
    check("pipeline: on, _arrays_sig is |arrays= and the 16 hex digits of _sig(plan_escape.py); a changed plan_escape.py "
          "changes it (S0 is not reused); off '' whatever the file", len(on_sig) == len("|arrays=") + 16
          and s_a == on_sig and s_b.startswith("|arrays=") and len(s_b) == len(on_sig) and s_b != s_a and s_off == "",
          (on_sig, s_a, s_b, s_off))
    i0 = src.index("    sig0 = (_sig(")
    blk0 = src[i0:src.index("if bad:", i0)]
    check("pipeline: S0's signature: |arrays after |ownrules, before |drcfix and MODE_SIG",
          '"|ownrules" if' in blk0 and blk0.index('"|ownrules"') < blk0.index("_arrays_sig()")
          < blk0.index("_drcfix_sig()") < blk0.index("MODE_SIG"), blk0)
    i1 = src.index("sige = (")
    blk1 = src[i1:src.index('if fresh("S1e", sige', i1)]
    check("pipeline: S1e's signature: |arrays after |units, before |drcfix, s1p_sig and MODE_SIG",
          "s1_escape.dest_sig(s1e_dest) + s1_escape.units_sig(s1e_units)" in blk1
          and blk1.index("units_sig") < blk1.index("_arrays_sig()") < blk1.index("_drcfix_sig()")
          and "s1p_sig + MODE_SIG" in blk1, blk1)
    check("pipeline: the judge side's S0j signature is as before (it never follows the switch)",
          "_arrays_sig" not in src[src.index("sigj = "):src.index("\n", src.index("sigj = "))])
    # run_board with fake processes (test_ownrules' B): S0's signature with and without the switch
    import signoff as SG
    import kicad_step
    kicad_step.USER_CFG_WIN = False
    B = os.path.join(tmp, "pipe")
    testkeep.rmtree(B, ignore_errors=True)
    os.makedirs(os.path.join(B, "synth"))
    board = T.synth_board(os.path.join(B, "synth", "board.pcbr"))
    orig = os.path.join(B, "orig.kicad_pcb")
    with open(orig, "w") as f:
        f.write("(kicad_pcb)")
    fixed = 4.1e9

    def _write(path, text):
        with open(path, "w", encoding="ascii", newline="\n") as f:
            f.write(text)
        os.utime(path, (fixed, fixed))

    def fnv(path):
        return pcbr_io.fnv1a64_file(path).lower()

    def step(cmd):
        if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
            return cmd[2]
        return "pcbr " + str(cmd[1])

    class Fake:
        def __init__(self):
            self.calls = []

        def __call__(self, cmd, **kw):
            if os.path.basename(str(cmd[0])).lower().startswith("git"):
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            s = step(cmd)
            self.calls.append((s, list(cmd), dict(kw)))
            if s == "strip":
                os.makedirs(cmd[4], exist_ok=True)
                _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
            elif s in ("one", "ref"):
                d_ = cmd[4]
                os.makedirs(d_, exist_ok=True)
                shutil.copyfile(board, os.path.join(d_, "board.pcbr"))
                os.utime(os.path.join(d_, "board.pcbr"), (fixed, fixed))
                if s == "one":
                    _write(os.path.join(d_, "bare.kicad_pcb"), "(kicad_pcb)")
                    _write(os.path.join(d_, "s0_stats.json"), json.dumps({"pads": 1}))
                else:
                    _write(os.path.join(d_, "human.routes"), "PCBR-ROUTES 1\n")
                    _write(os.path.join(d_, "human_stats.json"), json.dumps({"vias": 1}))
            elif s == "pcbr detail":
                tl = float(cmd[cmd.index("--time-limit") + 1])
                _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\nOPEN 4 open\nSTAT seconds_work %.3f\n"
                       "STAT open_connections 1\nEND\n" % (fnv(cmd[2]), 0.9 * tl))
            elif s == "pcbr opt":
                tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
                _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nSTAT seconds_work %.3f\nOPEN 4 open\nEND\n"
                       % (fnv(cmd[2]), 0.9 * tl))
            else:
                raise RuntimeError("unexpected subprocess %r" % (cmd,))
            return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")

    def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
        rp = routes_path or os.path.join(wd, "opt.routes")
        return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 1, "c1_complete": False,
                "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
                "drc_route_errors": 0, "wl_exact_mm": 1.0, "vias": 0, "time_s": round((time_s or 0.0) + 1.0, 2),
                "signed": os.path.basename(rp)}

    wd = os.path.join(B, "boards", "b")

    def run(env=None):
        fake = Fake()
        saved = dict(os.environ)
        real = (subprocess.run, P.kicad_lock, SG.signoff, P._env_kicad)
        os.environ.update(env or {})
        subprocess.run, P.kicad_lock, SG.signoff, P._env_kicad = fake, _nolock, fake_signoff, lambda: dict(os.environ)
        err = None
        try:
            P.run_board(orig, wd, board_id="b", pcbr=os.path.join(B, "pcbr_fake"), threads=4, ingest=P.INGEST)
        except Exception:  # noqa: BLE001
            err = traceback.format_exc()
        finally:
            subprocess.run, P.kicad_lock, SG.signoff, P._env_kicad = real
            os.environ.clear()
            os.environ.update(saved)
        st = json.load(open(os.path.join(wd, "stages.json"), encoding="utf-8")) if os.path.exists(
            os.path.join(wd, "stages.json")) else {}
        s0 = [c for c in fake.calls if c[0] in ("strip", "one")]
        return {"err": err, "sig0": (st.get("S0") or {}).get("sig"), "s0": s0}

    r1 = run()
    check("pipeline: run_board off: S0 runs, no |arrays in its signature", r1["err"] is None
          and [c[0] for c in r1["s0"]] == ["strip", "one"] and "|arrays" not in (r1["sig0"] or "|arrays"),
          r1["err"] or r1["sig0"])
    r2 = run({ENV: "1"})
    check("pipeline: run_board on after off: S0 runs again, sig = off sig + |arrays=<plan_escape.py> before MODE_SIG, "
          "`one` gets the switch", r2["err"] is None and [c[0] for c in r2["s0"]] == ["strip", "one"]
          and r2["sig0"] == r1["sig0"][:-len(P.MODE_SIG)] + on_sig + P.MODE_SIG
          and all((c[2].get("env") or {}).get(ENV) == "1" for c in r2["s0"]), (r1["sig0"], r2["sig0"], r2["err"]))
    r3 = run({ENV: "1"})
    check("pipeline: run_board on again: the switch-on S0 is reused", r3["err"] is None and not r3["s0"], r3["s0"])
    r4 = run()
    check("pipeline: run_board off after on: S0 runs again with the off signature", r4["err"] is None
          and [c[0] for c in r4["s0"]] == ["strip", "one"] and r4["sig0"] == r1["sig0"], (r4["sig0"], r4["err"]))


# ------------------------------------------------------------------------------------------------ order (S1e)

# the fixture's S1e units by footprint pads: the arrays as before LSHP 75, JITR 144, KEEP 145; the robust-only ones LOUT 76,
# JIT 78, OFFG 100, JOFF 101, EMMC 151
OLD_ORDER = ["LSHP", "JITR", "KEEP"]
RO_ORDER = ["LOUT", "JIT", "OFFG", "JOFF", "EMMC"]
MIXED = ["LSHP", "LOUT", "JIT", "OFFG", "JOFF", "JITR", "KEEP", "EMMC"]   # the pads order alone (27d9ea5 with the switch)
S0_ROBUST_REGIONS = ["EMMC", "KEEP", "JITR", "JOFF", "OFFG", "JIT", "LSHP", "LOUT"]   # S0's regions with the switch
UNITS = "planner"


def t_order_unit():
    check("order: robust_config: '1' (stripped) on; unset, '', '0', 'true', '2' off",
          S.robust_config({ENV: "1"}) and S.robust_config({ENV: " 1 "})
          and not any(S.robust_config(e) for e in ({}, {ENV: ""}, {ENV: "0"}, {ENV: "true"}, {ENV: "2"})))
    check("order: robust_sig |rorder on, '' off; ROBUST_STAGE_LIMIT_S 540, STAGE_LIMIT_S 300 as before",
          S.robust_sig(True) == "|rorder" and S.robust_sig(False) == "" and S.ROBUST_STAGE_LIMIT_S == 540.0
          and S.STAGE_LIMIT_S == 300.0)
    units = [{"ref": r, "rid": None, "fids": [], "pads": p} for r, p in
             (("R1", 10), ("A", 20), ("R2", 30), ("B", 40), ("C", 50), ("D", 60))]
    lst = {"robust": True, "arrays": [{"ref": "B", "fid": 3, "robust_only": False}, {"ref": "R2", "fid": 2, "robust_only": True},
                                      {"ref": "A", "fid": 1, "robust_only": False}, {"ref": "R1", "fid": 0, "robust_only": True},
                                      {"ref": "D", "fid": 5, "robust_only": True}, {"ref": "D", "fid": 6, "robust_only": False}]}
    got, ro = S.robust_order(units, lst)
    check("order: robust_order: the units as before first in their order (A B; C, not listed by the step, and D, one of "
          "its footprints found as before, among them), the robust-only ones after in theirs (R1 R2)",
          [u["ref"] for u in got] == ["A", "B", "C", "D", "R1", "R2"] and ro == ["R1", "R2"]
          and all(u is v for u, v in zip(sorted(got, key=lambda u: u["pads"]), units)), ([u["ref"] for u in got], ro))
    lst0 = {"robust": True, "arrays": [{"ref": r, "fid": k, "robust_only": False} for k, r in enumerate("ABCD")]}
    got0, ro0 = S.robust_order(units, lst0)
    lst1 = {"robust": True, "arrays": [{"ref": u["ref"], "fid": k, "robust_only": True} for k, u in enumerate(units)]}
    got1, ro1 = S.robust_order(units, lst1)
    check("order: no robust-only unit: the units as they are; every unit robust-only: the same order",
          got0 == units and ro0 == [] and got1 == units and ro1 == [u["ref"] for u in units])


class _OrderRunner:
    """test_s1e_units' UnitsRunner (the `arrays` step a real child, every other child test_s1_escape's fakes) that also
    lists the planner `run` calls' arrays in order."""

    def __init__(self, cfg, fail_arrays=False):
        import test_s1e_units as U
        self.r = U.UnitsRunner(cfg, fail_arrays=fail_arrays)

    def __call__(self, cmd, env, timeout, log_path):
        return self.r(cmd, env, timeout, log_path)

    @property
    def arrays_calls(self):
        return self.r.arrays_calls

    def plan_refs(self):
        return [c[0][c[0].index("--arrays") + 1] for c in self.r.calls
                if any(os.path.basename(str(x)) == "plan_escape.py" for x in c[0])]


def _env(on):
    e = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_")}
    if on:
        e[ENV] = "1"
    return e


def _stage(wd, cfg, robust, env_on, mod=None, fail_arrays=False, **kw):
    """run_escfirst (mod: this tree's s1_escape, or 27d9ea5's) with _OrderRunner; robust passed only when True."""
    mod = mod or S
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    rn = _OrderRunner(cfg, fail_arrays=fail_arrays)
    real = mod.run_child
    mod.run_child = rn
    try:
        res = mod.run_escfirst(wd, exe="C:\\x\\pcbr.exe", env=_env(env_on), **({"robust": True} if robust else {}), **kw)
    finally:
        mod.run_child = real
    return res, rn


def t_order_stage(tmp):
    cfg = {r: {"slots": [], "served": []} for r in ORDER}
    wd = os.path.join(tmp, "order_planner")
    os.makedirs(wd, exist_ok=True)
    write_board(os.path.join(wd, "board.pcbr"))
    # PCBR_S1E_UNITS=planner
    res, rn = _stage(wd, cfg, True, True, units_mode=UNITS)
    rec = res["record"]
    rb = rec.get("robust") or {}
    rows = rec["per_array"]
    check("order: planner units, switch on: the arrays as before first in their order (LSHP JITR KEEP), the robust-only "
          "ones after in theirs (LOUT JIT OFFG JOFF EMMC)", rn.plan_refs() == OLD_ORDER + RO_ORDER
          and [r["ref"] for r in rows] == OLD_ORDER + RO_ORDER and len(rn.arrays_calls) == 1, rn.plan_refs())
    check("order: planner units, switch on: without the order (27d9ea5) the pads order alone interleaves them (the "
          "fixture exercises the fix)", [u["ref"] for u in S.array_units(S.scan_board(os.path.join(wd, "board.pcbr")),
                                                                         planner=rec["units"]["planner"])] == MIXED)
    check("order: planner units, switch on: record robust (step units, ok, robust_only, order, limit 540 with its why); "
          "stage_backstop_s 540; the first array started with more than 300 s of room; no time cut",
          rb.get("step") == "units" and rb.get("ok") is True and rb.get("error") is None and rb.get("robust_only") == RO_ORDER
          and rb.get("order") == OLD_ORDER + RO_ORDER and rb.get("stage_limit_s") == 540.0
          and rb.get("limit_why") == "robust-only arrays: LOUT,JIT,OFFG,JOFF,EMMC" and rec["stage_backstop_s"] == 540.0
          and rows[0]["backstop_s"] > 500 and rec["time_cuts"] == 0 and "seconds" not in rb, rb)
    res_off, rn_off = _stage(wd, cfg, False, False, units_mode=UNITS)
    check("order: planner units, switch off: the arrays as before in their order as before, no robust key, limit 300",
          rn_off.plan_refs() == OLD_ORDER and "robust" not in res_off["record"]
          and res_off["record"]["stage_backstop_s"] == 300.0, rn_off.plan_refs())
    res_27, rn_27 = _stage(wd, cfg, False, True, units_mode=UNITS)
    check("order: switch on, no robust (27d9ea5's path): the pads order alone, limit 300, no robust key",
          rn_27.plan_refs() == MIXED and res_27["record"]["stage_backstop_s"] == 300.0 and "robust" not in res_27["record"],
          rn_27.plan_refs())
    # the units' filter (--arrays): only arrays as before run -> 300; one robust-only array -> 540
    res_f, rn_f = _stage(wd, cfg, True, True, units_mode=UNITS, arrays=["JITR", "LSHP"])
    res_g, rn_g = _stage(wd, cfg, True, True, units_mode=UNITS, arrays=["JIT", "KEEP"])
    rf, rg = res_f["record"]["robust"], res_g["record"]["robust"]
    check("order: no robust-only array runs (units LSHP JITR): limit 300, why none; KEEP JIT: KEEP first, limit 540",
          rn_f.plan_refs() == ["LSHP", "JITR"] and rf["stage_limit_s"] == 300.0 and rf["limit_why"] == "none"
          and rf["robust_only"] == [] and res_f["record"]["stage_backstop_s"] == 300.0
          and rn_g.plan_refs() == ["KEEP", "JIT"] and rg["stage_limit_s"] == 540.0
          and rg["limit_why"] == "robust-only arrays: JIT", (rf, rg))
    res_x, rn_x = _stage(wd, cfg, True, True, units_mode=UNITS, stage_limit_s=120)
    rx = res_x["record"]["robust"]
    check("order: a given stage_limit_s wins (120 s, why 'given'), the order still the fixed one",
          rn_x.plan_refs() == OLD_ORDER + RO_ORDER and rx["stage_limit_s"] == 120.0 and rx["limit_why"].startswith("given")
          and res_x["record"]["stage_backstop_s"] == 120.0, rx)
    res_n, rn_n = _stage(wd, cfg, True, False, units_mode=UNITS)
    rn_ = res_n["record"]["robust"]
    check("order: robust without the switch in the children's env: arrays.json has no robust key -> ok false, the order "
          "and limit as before", rn_n.plan_refs() == OLD_ORDER and rn_["ok"] is False and "robust" in (rn_["error"] or "")
          and rn_["stage_limit_s"] == 300.0 and rn_["limit_why"].startswith("unknown"), rn_)
    # S0's regions (no UNITS): the step runs for the marks only
    wr = os.path.join(tmp, "order_regions")
    os.makedirs(wr, exist_ok=True)
    write_board(os.path.join(wr, "board.pcbr"), regions=S0_ROBUST_REGIONS)
    res_r, rn_r = _stage(wr, cfg, True, True)
    rr = res_r["record"].get("robust") or {}
    check("order: S0's regions, switch on: one `arrays` child (step own, its seconds), the arrays as before first, the "
          "robust-only ones after, limit 540, no units key",
          len(rn_r.arrays_calls) == 1 and rn_r.plan_refs() == OLD_ORDER + RO_ORDER and rr.get("step") == "own"
          and "seconds" in rr and rr.get("robust_only") == RO_ORDER and rr.get("stage_limit_s") == 540.0
          and "units" not in res_r["record"] and [c["step"] for c in res_r["record"]["children"]][:2] == ["arrays", "plan"]
          and os.path.exists(os.path.join(wr, "s1e", "a00_LSHP", "plan", "cache_board.pkl")), (rn_r.plan_refs(), rr))
    res_r27, rn_r27 = _stage(wr, cfg, False, True)
    check("order: S0's regions, switch on, no robust (27d9ea5's path): no `arrays` child, the pads order alone",
          not rn_r27.arrays_calls and rn_r27.plan_refs() == MIXED, rn_r27.plan_refs())
    wo = os.path.join(tmp, "order_regions_off")
    os.makedirs(wo, exist_ok=True)
    write_board(os.path.join(wo, "board.pcbr"), regions=["KEEP", "JITR", "LSHP"])   # S0's regions without the switch
    _, rn_o = _stage(wo, cfg, False, False)
    check("order: S0's regions, switch off: the arrays as before in the order the fixed run starts with",
          rn_o.plan_refs() == OLD_ORDER and not rn_o.arrays_calls, rn_o.plan_refs())
    for mode, w in (("planner units", wr), ("S0's regions", wr)):
        res_e, rn_e = _stage(w, cfg, True, True, fail_arrays=True, **({"units_mode": UNITS} if mode == "planner units" else {}))
        re_ = res_e["record"]["robust"]
        check("order: %s, the `arrays` step failing: the order as before (S0's regions by pads), limit 300, robust ok "
              "false with the error" % mode, rn_e.plan_refs() == MIXED and re_["ok"] is False and "rc 1" in re_["error"]
              and re_["stage_limit_s"] == 300.0 and re_["robust_only"] == [] and res_e["record"]["stage_backstop_s"] == 300.0,
              (rn_e.plan_refs(), re_))
    # run_stage: the stage record copies robust, the limit in force and per array backstop_s only with robust
    S.run_child = _OrderRunner(cfg)
    try:
        st_on = S.run_stage(wd, os.path.join(wd, "board.pcbr"), "C:\\x\\pcbr.exe", _env(True), units_mode=UNITS, robust=True)
        S.run_child = _OrderRunner(cfg)
        st_off = S.run_stage(wd, os.path.join(wd, "board.pcbr"), "C:\\x\\pcbr.exe", _env(False), units_mode=UNITS)
    finally:
        S.run_child = U_REAL_RUN()
    check("order: run_stage on: robust copied, stage_backstop_s 540, per array backstop_s and time_cut; S1e's seconds (s)",
          st_on["ok"] and st_on["robust"]["robust_only"] == RO_ORDER and st_on["stage_backstop_s"] == 540.0
          and [a["ref"] for a in st_on["per_array"]] == OLD_ORDER + RO_ORDER
          and all(a["backstop_s"] > 0 and "time_cut" in a for a in st_on["per_array"]) and st_on["s"] > 0,
          st_on.get("fallback") or st_on.get("robust"))
    check("order: run_stage off: no robust key, stage_backstop_s 300, per array rows without backstop_s",
          st_off["ok"] and "robust" not in st_off and st_off["stage_backstop_s"] == 300.0
          and all("backstop_s" not in a for a in st_off["per_array"]), st_off.get("fallback"))
    js = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))["record"]
    check("order: escfirst.json (off run) has no robust key", "robust" not in js)


def U_REAL_RUN():
    import test_s1e_units as U
    return U.REAL_RUN


def _tree(d, skip_arrays_cache):
    """{relative path: bytes} of a stage dir, without its logs (wall times), escfirst.json (compared normalised) and, with
    skip_arrays_cache, the `arrays` step's dir and the planner caches (the step's cache copied to the first array)."""
    out = {}
    for root, _, files in os.walk(d):
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), d)
            parts = rel.split(os.sep)
            if fn in ("s1e.log", "children.log", "escfirst.json") or (skip_arrays_cache and (
                    parts[0] == S.ARRAYS_DIR or fn == "cache_board.pkl")):
                continue
            out[rel] = open(os.path.join(root, fn), "rb").read()
    return out


def _norm_rec(path, drop_arrays_child):
    j = json.load(open(path, encoding="utf-8"))
    r = j["record"]
    r.pop("robust", None)
    r.pop("seconds", None)
    for a in r["per_array"]:
        for k in ("seconds", "plan_s", "realise_s", "check_s", "backstop_s"):
            a.pop(k, None)
    if "units" in r:
        r["units"].pop("seconds", None)
    kids = [c for c in r["children"] if not (drop_arrays_child and c["step"] == "arrays")]
    for c in kids:
        c["argv"] = ["PLANNER" if os.path.basename(x) == "plan_escape.py" else x for x in c["argv"]]
    r["children"] = kids
    return j


def t_order_same(tmp, prefix_mod):
    """A board where the switch finds nothing new (test_s1e_units' board: U1 with an S0 region, U2 without, both found
    as before): with the switch on, the fixed stage's outputs are byte for byte those of the run without the order fix
    (27d9ea5's s1_escape with --prefix, else this tree's with robust off), in both unit modes."""
    import test_s1e_units as U
    wd = os.path.join(tmp, "order_same")
    os.makedirs(wd, exist_ok=True)
    bp, by_ref, net_of = U.units_board(os.path.join(wd, "board.pcbr"))
    cfg = {"U1": {"slots": [], "served": []}, "U2": U.u2_cfg(by_ref, net_of)}
    refs = [("27d9ea5", prefix_mod)] if prefix_mod is not None else []
    refs.append(("this tree, robust off", S))
    for mode in (UNITS, None):
        kw = {"units_mode": mode} if mode else {}
        res_n, rn_n = _stage(wd, cfg, True, True, **kw)
        rb = res_n["record"]["robust"]
        t_n = _tree(os.path.join(wd, "s1e"), True)
        j_n = _norm_rec(os.path.join(wd, "s1e", "escfirst.json"), mode is None)
        aj_n = os.path.join(wd, "s1e", S.ARRAYS_DIR, "arrays.json")
        a_n = json.load(open(aj_n, encoding="utf-8")) if os.path.exists(aj_n) else None
        check("order same (%s): no robust-only array: limit 300, why none, robust_only [], the order U1 U2 / U1" % (
            mode or "S0's regions"), rb["ok"] and rb["robust_only"] == [] and rb["limit_why"] == "none"
            and rb["stage_limit_s"] == 300.0 and rn_n.plan_refs() == (["U1", "U2"] if mode else ["U1"]), rb)
        for name, mod in refs:
            res_b, rn_b = _stage(wd, cfg, False, True, mod=mod, **kw)
            t_b = _tree(os.path.join(wd, "s1e"), True)
            j_b = _norm_rec(os.path.join(wd, "s1e", "escfirst.json"), False)
            aj_b = os.path.join(wd, "s1e", S.ARRAYS_DIR, "arrays.json")
            a_b = json.load(open(aj_b, encoding="utf-8")) if os.path.exists(aj_b) else None
            diff = sorted(k for k in set(t_n) | set(t_b) if t_n.get(k) != t_b.get(k))
            check("order same (%s) vs %s: the same children in the same order, every stage file byte for byte (%d files: "
                  "copper, S3 board, slots, ONLY, pre / union routes, plans), escfirst.json equal but for robust and the "
                  "wall times%s" % (mode or "S0's regions", name, len(t_n),
                                     "" if mode else " (and the marks-only `arrays` child)"),
                  rn_n.plan_refs() == rn_b.plan_refs() and not diff and j_n == j_b and (res_n["s3_board"] or not mode)
                  and len(t_n) > 6,
                  (diff[:5], rn_b.plan_refs()))
            if mode and mod is not S:   # 27d9ea5's planner writes no robust_only mark
                strip = dict(a_n or {}, arrays=[{k: v for k, v in a.items() if k != "robust_only"}
                                                for a in (a_n or {}).get("arrays", [])])
                check("order same (%s) vs %s: arrays.json equal but each array's robust_only (all false)" % (mode, name),
                      a_b is not None and strip == a_b and all(a["robust_only"] is False for a in a_n["arrays"]))
            elif mode:
                check("order same (%s) vs %s: arrays.json equal" % (mode, name), a_b is not None and a_n == a_b)


def t_order_pipeline(tmp, prefix_dir):
    """pipeline.py: |rorder in S1e's signature after |arrays (and on S3's through s1e_sig), robust to run_stage, only
    with the switch; with test_s1e_dest's fake run_board: off every signature as before (27d9ea5's pipeline with
    --prefix), on S1e and S3 = those + |rorder."""
    import pipeline as PL
    import test_s1e_dest as D
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read().replace("\r\n", "\n")
    i1 = src.index("sige = (")
    blk1 = src[i1:src.index('if fresh("S1e", sige', i1)]
    # H-int v1 (design\H_INT_V1_BUILD.md): the KEEPLAST line's term sits between the robust term and _drcfix_sig() (''
    # when its switch is off); the anchor is read with it taken out
    blk1_nokl = " ".join(blk1.split()).replace(' + ("|keeplast" if s1e_kl else "")', "", 1)
    check("order pipeline: s1e_robust = _arrays_robust_on(); S1e's signature: _arrays_sig() + robust_sig + _drcfix_sig() "
          "(H-int v1: the KEEPLAST term taken out); run_stage and s1e_sig get it only with the switch",
          "s1e_robust = _arrays_robust_on()" in src
          and "_arrays_sig() + s1_escape.robust_sig(s1e_robust) + _drcfix_sig() + s1p_sig + MODE_SIG" in blk1_nokl
          and '**({"robust": True} if s1e_robust else {}))' in src
          and "s1e_sig += s1_escape.robust_sig(s1e_robust)" in src, blk1)
    board = T.synth_board(os.path.join(tmp, "order_pipe_board.pcbr"))
    sig = lambda R, s: (R["stages"].get(s) or {}).get("sig", "")   # noqa: E731
    R0 = D.prun(PL, tmp, "rorder_off", board)
    R1 = D.prun(PL, tmp, "rorder_on", board, {ENV: "1"})
    on_sig = "|arrays=" + PL._sig([os.path.join(HERE, "plan_escape.py")])
    stg = ("S0", "S1e", "S3", "S5", "S6")
    check("order pipeline: off: no |rorder anywhere, run_stage without robust",
          R0["err"] is None and all("|rorder" not in sig(R0, s) for s in stg) and R0["kw"] and "robust" not in R0["kw"][0]
          and sig(R0, "S1e") and sig(R0, "S3"), (R0["err"], [sig(R0, s) for s in stg]))
    check("order pipeline: on: S1e = off + |arrays=<plan_escape.py>|rorder, S3 = off + |rorder (nothing handed over), "
          "run_stage gets robust=True",
          R1["err"] is None and sig(R1, "S1e").replace(on_sig + "|rorder", "", 1) == sig(R0, "S1e")
          and sig(R1, "S3").replace("|rorder", "", 1) == sig(R0, "S3") and "|rorder" in sig(R1, "S3")
          and R1["kw"] == [dict(R0["kw"][0], robust=True)], (R1["err"], sig(R1, "S1e"), sig(R1, "S3"), R1["kw"]))
    if prefix_dir:
        PB = D.load("pipeline_27d9ea5", os.path.join(prefix_dir, "pipeline.py"))
        PB.HERE, PB.INGEST, PB.HARNESS = PL.HERE, PL.INGEST, PL.HARNESS
        B0 = D.prun(PB, tmp, "rorder_base_off", board)
        B1 = D.prun(PB, tmp, "rorder_base_on", board, {ENV: "1"})
        allst = sorted(set(R0["stages"]) | set(B0["stages"]))
        check("order pipeline vs 27d9ea5's pipeline.py: off, every stage's signature equal (%s); the same run_stage "
              "arguments" % ",".join(allst), B0["err"] is None and all(sig(R0, s) == sig(B0, s) for s in allst)
              and R0["kw"] == B0["kw"], [(s, sig(R0, s), sig(B0, s)) for s in allst if sig(R0, s) != sig(B0, s)])
        check("order pipeline vs 27d9ea5's pipeline.py: on, S1e and S3 differ exactly by |rorder, every other stage equal",
              B1["err"] is None and sig(R1, "S1e") == sig(B1, "S1e").replace(on_sig, on_sig + "|rorder", 1)
              and sig(R1, "S1e") != sig(B1, "S1e") and sig(R1, "S3").replace("|rorder", "", 1) == sig(B1, "S3")
              and all(sig(R1, s) == sig(B1, s) for s in set(R1["stages"]) | set(B1["stages"]) if s not in ("S1e", "S3")),
              [(s, sig(R1, s), sig(B1, s)) for s in sorted(set(R1["stages"]) | set(B1["stages"])) if sig(R1, s) != sig(B1, s)])


# ------------------------------------------------------------------------------------------------ ht

HT_ADDED ={"H02": {"U5": 78}, "H08": {"U10": 96}, "H16": {"U2": 96, "U3": 96}, "H17": {"U2": 96, "U3": 96, "U5": 153}}


def t_ht(root):
    import plan_escape as P
    import ingest
    det = ingest.escape_detector()
    n, off_bad, on_bad, added, other = 0, [], [], {}, []
    split, orders = {}, {}
    for name in sorted(os.listdir(root)):
        bp = os.path.join(root, name, "board.pcbr")
        if not os.path.exists(bp):
            continue
        bid = name[:3]
        n += 1
        b = pcbr_io.read_board(bp)
        model = {"pads": b["pads"], "fps": b["fps"]}
        env_set(None)
        w0, w1 = {}, {}
        a0 = BASE.find_arrays(b, why=w0)
        off = [P.find_arrays(b), P.find_arrays(b, why=w1), det(model)]
        p0 = ingest.pin_arrays(b["pads"], b["fps"])
        env_set("1")
        pj = ingest.pin_arrays(b["pads"], b["fps"], judge=True)
        on = P.find_arrays(b)
        on_det = det(model)
        env_set(None)
        if not (all(x == a0 for x in off) and w0 == w1 and pj == p0):
            off_bad.append(bid)
        if on_det != on:
            on_bad.append(bid)
        bb, rb = {a["fid"]: a for a in a0}, {a["fid"]: a for a in on}
        if any(bb[f] != rb.get(f) for f in bb):
            other.append(bid)
        add = {rb[f]["ref"]: rb[f]["n"] for f in rb if f not in bb}
        if add:
            added[bid] = add
        scan = S.scan_board(bp)
        regs0 = scan["arrays"]
        regs1 = [(min(r for r, _ in regs0) + k, a["ref"]) for k, a in enumerate(on)] if regs0 else []

        def units(regions, planner):
            return [(u["ref"], u["rid"]) for u in S.array_units(dict(scan, arrays=regions), planner=planner)]
        u = {"off": units(regs0, None), "units": units(regs0, [a["ref"] for a in a0]), "robust": units(regs1, None),
             "both": units(regs1, [a["ref"] for a in on])}
        split[bid] = {k: sorted(r for r, _ in v) for k, v in u.items()}
        split[bid]["regions_are_find_arrays"] = (not regs0) or [r for _, r in regs0] == [a["ref"] for a in a0]
        # the S1e order with the switch (robust_order on the `arrays` step's marks, as array_list writes them): the units
        # the rule as before finds first, in their order without the switch; the robust-only ones after
        befo = set(a["fid"] for a in a0)
        lst = {"robust": True, "arrays": [{"ref": a["ref"], "fid": a["fid"], "robust_only": a["fid"] not in befo} for a in on]}

        def udicts(regions, planner):
            return S.array_units(dict(scan, arrays=regions), planner=planner)
        for mode, uo, un in (("units", udicts(regs0, [a["ref"] for a in a0]), udicts(regs1, [a["ref"] for a in on])),
                             ("regions", udicts(regs0, None), udicts(regs1, None))):
            fixed, ro = S.robust_order(un, lst)
            fr = [x["ref"] for x in fixed]
            n_old = len(fr) - len(ro)
            orders.setdefault(mode, {})[bid] = {"pre_fix": [x["ref"] for x in un], "fixed": fr, "robust_only": ro,
                                                "off": [x["ref"] for x in uo],
                                                "ok": fr[:n_old] == [x["ref"] for x in uo] and fr[n_old:] == ro
                                                and set(ro) <= set(HT_ADDED.get(bid, {}))}
    check("ht: off, find_arrays / why / S0's copy / pin_arrays (judge=True with the switch on too) equal to 2b0dfae's "
          "on %d stored boards" % n, n and not off_bad, off_bad)
    check("ht: on, S0's copy equals plan_escape's on %d stored boards" % n, n and not on_bad, on_bad)
    check("ht: on, added exactly H02 U5 (78), H08 U10 (96), H16 U2 U3 (96 96), H17 U2 U3 U5 (96 96 153)",
          added == HT_ADDED, added)
    check("ht: on, no array the rule as before finds changes (field for field)", not other, other)
    check("ht: S0's REGION array: records are find_arrays' arrays where S0 writes them (so ROBUST's S0 regions are "
          "the robust list there)", all(s["regions_are_find_arrays"] for s in split.values()))
    units_only = sorted(k for k, s in split.items() if s["units"] != s["off"])
    rob_only = sorted(k for k, s in split.items() if s["robust"] != s["off"])
    both_diff = sorted(k for k, s in split.items() if s["both"] != s["off"])
    union_ok = all(sorted(set(s["units"]) | set(s["robust"])) == s["both"] for s in split.values())
    print("   S1e units: UNITS changes %s, ROBUST changes %s, both change %s" % (units_only, rob_only, both_diff))
    for k in both_diff:
        print("   %s off %s | units %s | robust %s | both %s" % (k, split[k]["off"], split[k]["units"],
                                                                split[k]["robust"], split[k]["both"]))
    check("ht: S1e's units: UNITS changes H10 only, ROBUST H02 H08 H16 H17 only, both = the union of the two, every "
          "other board the same under all four", units_only == ["H10"] and rob_only == ["H02", "H08", "H16", "H17"]
          and both_diff == ["H02", "H08", "H10", "H16", "H17"] and union_ok)
    check("ht: both on: H10 U1 U3 (UNITS) and the seven packages (ROBUST) are S1e units",
          set(split["H10"]["both"]) >= {"U1", "U3"} and all(set(split[k]["both"]) >= set(HT_ADDED[k]) for k in HT_ADDED))
    for mode in ("units", "regions"):
        om = orders.get(mode, {})
        lim540 = sorted(k for k, o in om.items() if o["robust_only"])
        for k in lim540:
            print("   order %s %s: without the fix %s, fixed %s (robust-only %s), off %s" % (
                mode, k, om[k]["pre_fix"], om[k]["fixed"], om[k]["robust_only"], om[k]["off"]))
        check("ht: S1e order (%s units) on %d boards: the arrays as before first in their order without the switch, the "
              "robust-only ones after; a robust-only unit (limit 540) on H02 H08 H16 H17 only" % (mode, len(om)),
              len(om) == n and all(o["ok"] for o in om.values()) and lim540 == ["H02", "H08", "H16", "H17"],
              (lim540, [k for k, o in om.items() if not o["ok"]]))
    h16, h17 = orders["units"]["H16"]["fixed"], orders["units"]["H17"]["fixed"]
    check("ht: H16's U1 and H17's U1 (time-cut on the UROB ladder) run first with the fix; without it they ran last",
          h16[0] == "U1" and h17[0] == "U1" and orders["units"]["H16"]["pre_fix"][-1] == "U1"
          and orders["units"]["H17"]["pre_fix"][-1] == "U1", (h16, h17))


def main(argv):
    global BASE
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_arrays_robust", opts.get("tmp"))
    tmp = opts.get("tmp") or tempfile.mkdtemp(prefix="arrays_robust_")
    os.makedirs(tmp, exist_ok=True)
    os.environ["PCBR_KICAD_LOCK"] = os.path.join(tmp, "kicad.lock")
    saved = dict(os.environ)
    for k in list(os.environ):
        if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK"):
            del os.environ[k]
    import plan_escape  # noqa: F401  (this tree's, before 2b0dfae's puts its own dir first on sys.path)
    import ingest  # noqa: F401
    base_dir = opts.get("base")
    if base_dir:
        path0 = list(sys.path)
        spec = importlib.util.spec_from_file_location("pe_base_2b0dfae", os.path.join(base_dir, "plan_escape.py"))
        BASE = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(BASE)
        sys.path[:] = path0
        assert os.path.dirname(os.path.abspath(plan_escape.__file__)) == HERE
    prefix_dir, prefix_mod = opts.get("prefix"), None
    if prefix_dir:   # 27d9ea5's py dir (the line before the order fix): its s1_escape, run beside this tree's
        path0 = list(sys.path)
        spec = importlib.util.spec_from_file_location("s1e_prefix_27d9ea5", os.path.join(prefix_dir, "s1_escape.py"))
        prefix_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prefix_mod)
        sys.path[:] = path0
        assert prefix_mod.PLANNER == os.path.join(os.path.abspath(prefix_dir), "plan_escape.py")
    try:
        b, off, on = t_rule(tmp)
        t_s0(b, off, on)
        t_step(tmp, base_dir)
        t_judge(tmp)
        t_pipeline(tmp)
        t_order_unit()
        t_order_stage(tmp)
        t_order_same(tmp, prefix_mod)
        t_order_pipeline(tmp, prefix_dir)
        if opts.get("ht"):
            if BASE is None:
                check("ht: needs --base (2b0dfae's py dir)", False)
            else:
                t_ht(opts["ht"])
    finally:
        os.environ.clear()
        os.environ.update(saved)
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
