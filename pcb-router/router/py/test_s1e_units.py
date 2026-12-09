"""Tests of rung H, PCBR_S1E_UNITS=planner (py\\s1_escape.py units_config / array_units / planner_arrays / triggers /
run_escfirst / run_stage; py\\plan_escape.py find_arrays(why=) and the `arrays` step; pipeline.py's S1e block). Light:
Python only; the `arrays` step runs as a real child (the venv's python on a small synthetic board), every other child
is test_s1_escape's fake runner; no exe, no box.

  python -I test_s1e_units.py --tmp <dir> [--ht <root of S0 board dirs, each with board.pcbr>]

  detect    a synthetic board: U1 (5 x 5, 1 mm, S0 REGION array:U1), U2 (6 x 6, 0.8 mm, no region), J1 (2 x 15
            connector), Q1 (QFN-like ring of 28 + exposed pad), R1: find_arrays returns U2, U1; with `why` the same
            arrays, J1 rejected by `rows`, Q1 by `perimeter`; ingest's copy of the detector (S0) returns the same;
            the `arrays` step writes arrays.json (both arrays; J1 and Q1 with their test; R1 not listed: < 25 pads);
  units     units_config / units_sig; array_units(scan, planner=...): order pads, then rid, no-region arrays last in
            the planner's order; a planner list equal to S0's regions gives S0's units; leak_guard allows `arrays`,
            still refuses `plan` and `judge`; triggers: off as before (no region: no run), on every hard-tier board;
  stage     run_escfirst off: S0's units only (U1), no `arrays` child, no units key; on: one `arrays` child, U1 then
            U2, U2 (rid None) planned, realised, kept and handed over (its slots in the copy), the record's units;
            the step failing: S0's regions (units ok false); run_stage copies units and per-array rid only when on;
  pipeline  pipeline.py: PCBR_S1E_UNITS read in the S1e block, |units after DEST's part and before |drcfix, s1p_sig and
            MODE_SIG; triggers and run_stage get units_mode only when it is set;
  ht        (--ht) on stored S0 boards: find_arrays(why=) equals find_arrays, ingest's detector equals plan_escape's,
            every S0 region is a planner array; prints the planner arrays with no region.
"""
import json
import os
import shutil
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as T  # noqa: E402

MM = T.MM
check = T.check
GND = 41


def units_board(path, u1_region=True):
    """The synthetic board (see the module doc). Returns (path, {ref: [pid]}, {pid: net})."""
    L = ["# synthetic UNITS fixture: 4 layers; BGAs U1 (region) and U2 (no region), connector J1, QFN Q1, R1",
         "PCBR 1", "BOARD units", "SOURCE hand-written",
         "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
         "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through",
         "CLASS 0 Default", "PROFILE 0 0 100000 100000",
         "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
         "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000",
         "REGION 0 I * board"]
    if u1_region:
        L += ["REGION 1 E * array:U1",
              "RPOLY 1 1 4 %d %d %d %d %d %d %d %d" % (int(7.5 * MM), int(7.5 * MM), int(12.5 * MM), int(7.5 * MM),
                                                     int(12.5 * MM), int(12.5 * MM), int(7.5 * MM), int(12.5 * MM))]
    L += ["NET 0 % 0 0 X"] + ["NET %d S%d 0 -1 S" % (n, n) for n in range(1, GND)] + ["NET %d GND 0 -1 Z" % GND]
    L += ["FP 0 U1 %d %d 0 F 0" % (10 * MM, 10 * MM), "FP 1 U2 %d %d 0 F 0" % (30 * MM, 10 * MM),
          "FP 2 J1 %d %d 0 F 0" % (17 * MM, 31 * MM), "FP 3 Q1 %d %d 0 F 0" % (30 * MM, 30 * MM),
          "FP 4 R1 %d %d 0 F 0" % (20 * MM, 20 * MM)]
    pads = []
    for i in range(25):           # U1: 5 x 5 at 1 mm; GND at five inner balls, so two nets inside the outer ring
        r, c = divmod(i, 5)
        pads.append((0, "%s%d" % ("ABCDE"[r], c + 1), GND if i in (6, 8, 12, 16, 18) else 1 + i % 20,
                     8 * MM + c * MM, 8 * MM + r * MM, 250000))
    for i in range(36):           # U2: 6 x 6 at 0.8 mm
        r, c = divmod(i, 6)
        inner = 0 < r < 5 and 0 < c < 5
        pads.append((1, "%s%d" % ("ABCDEF"[r], c + 1), GND if inner and (r + c) % 2 == 0 else 21 + i % 20,
                     28 * MM + c * 800000, 8 * MM + r * 800000, 200000))
    for i in range(30):           # J1: 2 rows of 15 at 1 mm, rows 2.54 mm apart
        r, c = divmod(i, 15)
        pads.append((2, str(i + 1), 1 + i % 40, 10 * MM + c * MM, 30 * MM + r * 2540000, 300000))
    ring = [(k, 0) for k in range(8)] + [(7, k) for k in range(1, 8)] + [(k, 7) for k in range(6, -1, -1)] \
        + [(0, k) for k in range(6, 0, -1)]
    for i, (c, r) in enumerate(ring):   # Q1: a ring of 28 at 0.5 mm and an exposed pad (GND) in the middle
        pads.append((3, str(i + 1), 1 + (i * 3) % 40, 28250000 + c * 500000, 28250000 + r * 500000, 120000))
    pads.append((3, "29", GND, 30 * MM, 30 * MM, 600000))
    pads.append((4, "1", 1, 20 * MM, 20 * MM, 300000))
    pads.append((4, "2", GND, 21 * MM, 20 * MM, 300000))
    by_ref, net_of = {}, {}
    refs = ("U1", "U2", "J1", "Q1", "R1")
    for pid, (fid, num, net, x, y, rr) in enumerate(pads):
        L.append("PAD %d %d %s %d %d %d smd 0" % (pid, fid, num, net, x, y))
        L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, net, x, y, rr))
        L.append("MASK %d 0 C %d %d %d" % (pid, x, y, rr + 50000))
        by_ref.setdefault(refs[fid], []).append(pid)
        net_of[pid] = net
    L += ["ZONE 0 %d 2 0 200000 100000 solid 0 0 0" % GND,
          "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 40 * MM, 40 * MM),
          "OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 40 * MM, 40 * MM),
          "EDGE 0 K 0 0 %d 0 50000" % (40 * MM), "END"]
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path, by_ref, net_of


def u2_cfg(by_ref, net_of):
    """U2's fake realisation: a SLOT 1 mm above each top-row signal ball, its GND balls served."""
    slots = []
    for k, pid in enumerate(by_ref["U2"][:6]):
        x = 28 * MM + k * 800000
        slots.append({"ball": pid, "net": net_of[pid], "layer": k % 2, "x": x, "y": 7 * MM, "fid": 1, "side": "N",
                      "order": k})
    served = [p for p in by_ref["U2"] if net_of[p] == GND]
    return {"slots": slots, "served": served}


class UnitsRunner:
    """test_s1_escape's FakeRunner for every child but the planner's `arrays` step, which runs for real (or fails,
    fail_arrays)."""

    def __init__(self, cfg, fail_arrays=False):
        self.fake = T.FakeRunner(cfg)
        self.fail = fail_arrays
        self.arrays_calls = []

    @property
    def calls(self):
        return self.fake.calls

    def __call__(self, cmd, env, timeout, log_path):
        names = [os.path.basename(str(c)).lower() for c in cmd]
        if "plan_escape.py" in names and cmd[names.index("plan_escape.py") + 1] == "arrays":
            S.leak_guard(cmd, env)
            self.arrays_calls.append((list(cmd), dict(env)))
            if self.fail:
                return 1, 0.01, False
            return REAL_RUN(cmd, env, timeout, log_path)
        return self.fake(cmd, env, timeout, log_path)


REAL_RUN = S.run_child


# ------------------------------------------------------------------------------------------------ detect

def t_detect(tmp):
    import plan_escape as P
    import ingest
    d = os.path.join(tmp, "detect")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    bp, by_ref, _ = units_board(os.path.join(d, "board.pcbr"))
    b = pcbr_io.read_board(bp)
    check("detect: fixture parses (5 footprints, 122 pads)", len(b["fps"]) == 5 and len(b["pads"]) == 122)
    fa = P.find_arrays(b)
    check("detect: find_arrays returns U2 and U1 (largest first)", [a["ref"] for a in fa] == ["U2", "U1"],
          [a["ref"] for a in fa])
    why = {}
    fa2 = P.find_arrays(b, why=why)
    same = len(fa) == len(fa2) and all(x == y for x, y in zip(fa, fa2))
    check("detect: find_arrays with `why` returns the same arrays, field for field", same)
    tests = {b["fps"][f]["ref"]: t for f, (t, _) in why.items()}
    check("detect: why names J1's test (rows: 15 x 2) and Q1's (perimeter), nothing for the arrays",
          tests.get("J1") == "rows" and tests.get("Q1") == "perimeter" and "U1" not in tests and "U2" not in tests,
          why)
    det = ingest.escape_detector()
    check("detect: S0's copy of the detector (ingest.escape_detector) returns the same arrays",
          [a["ref"] for a in det({"pads": b["pads"], "fps": b["fps"]})] == ["U2", "U1"])
    out = os.path.join(d, "out")
    env = S.child_env(None)
    cmd = [sys.executable, "-I", S.PLANNER, "arrays", d, out]
    rc, _, to = REAL_RUN(cmd, env, 300, os.path.join(d, "arrays.log"))
    j = json.load(open(os.path.join(out, "arrays.json"), encoding="utf-8")) if os.path.exists(
        os.path.join(out, "arrays.json")) else {}
    rej = {r["ref"]: r for r in j.get("rejected", [])}
    check("detect: `plan_escape.py arrays` (a child, the leak guard passes) lists U2, U1 with their grids",
          rc == 0 and not to and [a["ref"] for a in j.get("arrays", [])] == ["U2", "U1"]
          and j["arrays"][0]["nx"] == 6 and j["arrays"][1]["n"] == 25 and j["hash"] == pcbr_io.fnv1a64_file(bp),
          (rc, j))
    check("detect: the step lists J1 (rows) and Q1 (perimeter, 29 pads) and nothing under 25 pads",
          set(rej) == {"J1", "Q1"} and rej["J1"]["test"] == "rows" and rej["Q1"]["test"] == "perimeter"
          and rej["Q1"]["pads"] == 29 and rej["J1"]["copper_pads"] == 30, rej)
    check("detect: the step leaves its board cache in its out dir, the board dir holds board.pcbr only",
          os.path.exists(os.path.join(out, "cache_board.pkl")) and sorted(os.listdir(d)) == ["arrays.log", "board.pcbr",
                                                                                          "out"])


# ------------------------------------------------------------------------------------------------ units

def t_units(tmp):
    check("units: units_config off for unset, empty, 0; planner on", S.units_config({}) is None
          and S.units_config({"PCBR_S1E_UNITS": ""}) is None and S.units_config({"PCBR_S1E_UNITS": " 0 "}) is None
          and S.units_config({"PCBR_S1E_UNITS": "planner"}) == "planner")
    check("units: any other value raises", T.raises(lambda: S.units_config({"PCBR_S1E_UNITS": "1"}), ValueError)
          and T.raises(lambda: S.units_config({"PCBR_S1E_UNITS": "regions"}), ValueError))
    check("units: units_sig |units on, '' off", S.units_sig("planner") == "|units" and S.units_sig(None) == "")
    d = os.path.join(tmp, "units")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    bp, _, _ = units_board(os.path.join(d, "board.pcbr"))
    sc = S.scan_board(bp)
    off = S.array_units(sc)
    check("units: off, S0's units only: U1 (rid 1, 25 pads)", [(u["ref"], u["rid"], u["pads"]) for u in off]
          == [("U1", 1, 25)], off)
    on = S.array_units(sc, planner=["U2", "U1"])
    check("units: planner list: U1 (25 pads, rid 1), then U2 (36 pads, no region: rid None)",
          [(u["ref"], u["rid"], u["pads"], u["fids"]) for u in on] == [("U1", 1, 25, [0]), ("U2", None, 36, [1])], on)
    check("units: a planner list equal to S0's regions gives S0's units", S.array_units(sc, planner=["U1"]) == off)
    tie = {"arrays": [(4, "B"), (2, "D")], "fps": {0: {"ref": "A"}, 1: {"ref": "B"}, 2: {"ref": "C"}, 3: {"ref": "D"}},
           "pads": {i: {"fid": i // 16} for i in range(64)}}
    check("units: equal pads: arrays with a region by rid first, then the others in the planner's order",
          [u["ref"] for u in S.array_units(tie, planner=["C", "B", "A", "D", "C"])] == ["D", "B", "C", "A"]
          and [u["ref"] for u in S.array_units(tie)] == ["D", "B"])
    env = S.child_env(None)
    py = sys.executable
    check("units: leak_guard allows the planner's `arrays` step", not T.raises(
        lambda: S.leak_guard([py, "-I", S.PLANNER, "arrays", "a", "b"], env), S.LeakError))
    check("units: leak_guard still refuses `plan` and `judge`",
          T.raises(lambda: S.leak_guard([py, "-I", S.PLANNER, "plan", "a", "b"], env), S.LeakError)
          and T.raises(lambda: S.leak_guard([py, "-I", S.PLANNER, "judge", "a", "b"], env), S.LeakError))
    nb, _, _ = units_board(os.path.join(d, "noreg.pcbr"), u1_region=False)
    check("units: triggers off as before (a region: run; none: no run; medium: no run)",
          S.triggers(bp, "hard") == (True, {"hard": True, "array_regions": 1, "run": True})
          and S.triggers(nb, "hard") == (False, {"hard": True, "array_regions": 0, "run": False})
          and S.triggers(nb, "medium") == (False, {"hard": False, "array_regions": None, "run": False}))
    check("units: triggers on: every hard-tier board runs, the record names the mode",
          S.triggers(nb, "hard", units_mode="planner") == (True, {"hard": True, "array_regions": 0, "run": True,
                                                                 "units": "planner"})
          and S.triggers(nb, "medium", units_mode="planner")[0] is False)


# ------------------------------------------------------------------------------------------------ stage

def _run(wd, runner, **kw):
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    S.run_child = runner
    try:
        return S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=120, **kw)
    finally:
        S.run_child = REAL_RUN


def t_stage(tmp):
    wd = os.path.join(tmp, "stage_wd")
    testkeep.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    bp, by_ref, net_of = units_board(os.path.join(wd, "board.pcbr"))
    cfg = {"U1": {"slots": [], "served": []}, "U2": u2_cfg(by_ref, net_of)}

    def plan_refs(rn):
        return [c[0][c[0].index("--arrays") + 1] for c in rn.calls
                if any(os.path.basename(str(x)) == "plan_escape.py" for x in c[0])]
    rn = UnitsRunner(cfg)
    res = _run(wd, rn)
    rec = res["record"]
    check("stage off: S0's units only (U1), no `arrays` child, no units key, no rid beyond the row's",
          plan_refs(rn) == ["U1"] and not rn.arrays_calls and "units" not in rec
          and [r["ref"] for r in rec["per_array"]] == ["U1"] and not any(ch["step"] == "arrays" for ch in rec["children"])
          and not os.path.exists(os.path.join(wd, "s1e", S.ARRAYS_DIR)), (plan_refs(rn), rec.get("units")))
    off_ss = json.load(open(res["slots"], encoding="utf-8")) if res.get("slots") else {"slot_of": {}}
    check("stage off: U2's balls are not handed over", not any(str(p) in off_ss["slot_of"] for p in by_ref["U2"]))
    rn = UnitsRunner(cfg)
    res = _run(wd, rn, units_mode="planner")
    rec = res["record"]
    rows = {r["ref"]: r for r in rec["per_array"]}
    u = rec.get("units") or {}
    check("stage on: one `arrays` child, then the planner for U1 and U2 (smallest first)",
          len(rn.arrays_calls) == 1 and plan_refs(rn) == ["U1", "U2"]
          and [ch["step"] for ch in rec["children"]][:2] == ["arrays", "plan"], (plan_refs(rn), rn.arrays_calls))
    check("stage on: U2 (no S0 region, rid None) realised and kept, U1 as before",
          rows.get("U2", {}).get("kept") is True and rows["U2"]["rid"] is None and rows["U2"]["slots"] == 6
          and rows["U1"]["kept"] is True and rows["U1"]["rid"] == 1, rows)
    ss = json.load(open(res["slots"], encoding="utf-8")) if res.get("slots") else {"slot_of": {}, "served": []}
    check("stage on: U2's slots become S3 pins in the copy, its GND balls served",
          all(str(s["ball"]) in ss["slot_of"] for s in cfg["U2"]["slots"])
          and set(b for _, b in ss["served"]) >= set(cfg["U2"]["served"]) and res.get("s3_board"), ss.get("slot_of"))
    check("stage on: the record's units: ok, planner U2 U1, S0 U1, added U2, J1 / Q1 rejected with their test",
          u.get("ok") is True and u.get("mode") == "planner" and u.get("planner") == ["U2", "U1"]
          and u.get("regions") == ["U1"] and u.get("added") == ["U2"] and u.get("region_only") == []
          and {r["ref"]: r["test"] for r in u.get("rejected", [])} == {"J1": "rows", "Q1": "perimeter"}, u)
    ad = os.path.join(wd, "s1e", S.ARRAYS_DIR)
    check("stage on: the step's board cache becomes the first array's planner cache; the planner's board dir holds "
          "board.pcbr only", os.path.exists(os.path.join(ad, "arrays.json"))
          and os.path.exists(os.path.join(wd, "s1e", "a00_U1", "plan", "cache_board.pkl"))
          and sorted(os.listdir(os.path.join(wd, "s1e", "in", "stage_wd"))) == ["board.pcbr"])
    bad = [k for c in rn.arrays_calls for k in c[1] if any(w in k.upper() for w in ("HUMAN", "JUDGE", "TARGETS", "ESC_A17"))]
    check("stage on: the `arrays` child gets the stage's child env (no human / judge key)", not bad, bad)
    rn = UnitsRunner(cfg, fail_arrays=True)
    res = _run(wd, rn, units_mode="planner")
    rec = res["record"]
    check("stage on, the step failing: S0's regions (U1 only), units ok false with the error",
          plan_refs(rn) == ["U1"] and rec["units"]["ok"] is False and "rc 1" in (rec["units"]["error"] or "")
          and [r["ref"] for r in rec["per_array"]] == ["U1"], rec.get("units"))
    nb_wd = os.path.join(tmp, "stage_noreg")
    testkeep.rmtree(nb_wd, ignore_errors=True)
    os.makedirs(nb_wd)
    units_board(os.path.join(nb_wd, "board.pcbr"), u1_region=False)
    rn = UnitsRunner(cfg)
    res = _run(nb_wd, rn, units_mode="planner")
    check("stage on, a board with no S0 region at all: both planner arrays run",
          plan_refs(rn) == ["U1", "U2"] and res["record"]["units"]["added"] == ["U1", "U2"])
    # run_stage: the record copies units and per-array rid only with the switch
    S.run_child = UnitsRunner(cfg)
    try:
        st_off = S.run_stage(wd, os.path.join(wd, "board.pcbr"), "C:\\x\\pcbr.exe", dict(os.environ))
        S.run_child = UnitsRunner(cfg)
        st_on = S.run_stage(wd, os.path.join(wd, "board.pcbr"), "C:\\x\\pcbr.exe", dict(os.environ),
                            units_mode="planner")
    finally:
        S.run_child = REAL_RUN
    check("stage: run_stage off: no units key, per-array rows without rid", st_off["ok"] and "units" not in st_off
          and all("rid" not in a for a in st_off["per_array"]) and st_off["arrays"] == 1, st_off.get("fallback"))
    check("stage: run_stage on: units copied, per-array rid, U2 kept", st_on["ok"] and st_on["units"]["added"] == ["U2"]
          and [(a["ref"], a["rid"], a["kept"]) for a in st_on["per_array"]] == [("U1", 1, True), ("U2", None, True)],
          st_on.get("fallback") or st_on.get("per_array"))


# ------------------------------------------------------------------------------------------------ pipeline

def t_pipeline():
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read()
    i0 = src.index("sige = (")
    blk = src[i0:src.index("if fresh(\"S1e\", sige", i0)]
    check("sige: PCBR_S1E_UNITS read in the S1e block (units_config); |units after DEST's part, before |drcfix, "
          "s1p_sig and MODE_SIG", "s1e_units = s1_escape.units_config(os.environ)" in src
          and "s1_escape.dest_sig(s1e_dest) + s1_escape.units_sig(s1e_units)" in blk
          and blk.index("units_sig") < blk.index("_drcfix_sig()") and "s1p_sig + MODE_SIG" in blk, blk)
    check("sige: triggers and run_stage get units_mode only with the switch",
          's1_escape.triggers(board_file, tier, **({"units_mode": s1e_units} if s1e_units else {}))' in src
          and '**({"units_mode": s1e_units} if s1e_units else {}))' in src)


# ------------------------------------------------------------------------------------------------ ht (stored boards)

def t_ht(root):
    import plan_escape as P
    import ingest
    det = ingest.escape_detector()
    n, same, det_ok, sub_ok, extra = 0, 0, 0, 0, []
    for name in sorted(os.listdir(root)):
        bp = os.path.join(root, name, "board.pcbr")
        if not os.path.exists(bp):
            continue
        b = pcbr_io.read_board(bp)
        fa = P.find_arrays(b)
        fa2 = P.find_arrays(b, why={})
        n += 1
        same += 1 if (len(fa) == len(fa2) and all(x == y for x, y in zip(fa, fa2))) else 0
        refs = [a["ref"] for a in fa]
        det_ok += 1 if [a["ref"] for a in det({"pads": b["pads"], "fps": b["fps"]})] == refs else 0
        regs = [r for _, r in S.scan_board(bp)["arrays"]]
        sub_ok += 1 if set(regs) <= set(refs) else 0
        add = [r for r in refs if r not in regs]
        if add:
            extra.append("%s: %s" % (name[:3], ",".join(add)))
    print("   planner arrays with no S0 region: %s" % ("; ".join(extra) or "none"))
    check("ht: find_arrays(why=) equals find_arrays on %d stored boards" % n, n and same == n, (same, n))
    check("ht: S0's detector copy equals plan_escape's on %d stored boards" % n, n and det_ok == n, (det_ok, n))
    check("ht: every S0 region is a planner array on %d stored boards" % n, n and sub_ok == n, (sub_ok, n))


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1e_units", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e_units")
    os.makedirs(tmp, exist_ok=True)
    saved = dict(os.environ)
    for k in list(os.environ):
        if k.startswith("PCBR_"):
            del os.environ[k]
    try:
        t_detect(tmp)
        t_units(tmp)
        t_stage(tmp)
        t_pipeline()
        if opts.get("ht"):
            t_ht(opts["ht"])
    finally:
        os.environ.clear()
        os.environ.update(saved)
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
