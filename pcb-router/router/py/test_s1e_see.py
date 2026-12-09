"""Tests of rung H switch 1, PCBR_S1E_SEE=1 (py\\s1_escape.py _one_array / run_escfirst / run_stage see, py\\plan_escape.py
--pre: pre_near, StaticSites, ViaPlacer, build_layer, write_plan PREVIA, run_board; pipeline.py's S1e block). Light:
Python only, one process; the stage with fake children (test_s1_escape.FakeRunner), the planner's own functions on a
synthetic 5 x 5 board, its run_board with a fake `pcbr`; no exe, no box. The realiser's PREVIA step is tested in
rs\\src\\escape.rs (previa_reuses_a_standing_via).

  python -I test_s1e_see.py --tmp <dir> [--base <py dir of the switch-off base, e.g. 60f1eb3>]

  pre       the planner call gets `--pre <array dir>\\pre.routes` only with the switch; the file lies inside the stage
            directory (a --pre outside it: LeakError); off: the argv and the steps are as at 60f1eb3;
  single    with the switch the stage runs no `pcbr escape` of its own: the planner's kept round (its escape.routes and
            escape_report.txt) is the realisation (σ, slots, served from it, realised_by "planner"); with a PAIRFIRST
            planner board the stage realises on the real board as before (realised_by "stage"); a planner realisation
            of another board file is an error;
  union     the union check still runs on the stage side with the switch: a new violation -> not kept (reason check);
            clean and σ 0 -> kept; PREVIA counts (plan_previa) in the row and the record, and through run_stage;
  previa    the planner on the 5 x 5 board: a standing GND via at a dogbone site of two GND balls is reused (one PREVIA,
            two PLANE records on it, no VIA there); a standing via of another net: no planned via within the
            collision radius; a track of another net through a gate: the gate's capacity falls to 0; a site on that
            track is refused; without --pre none of it (and, with --base, the plan text equals the base planner's);
  rounds    run_board with --pre: every realisation gets --pre, the check's baseline is the pre file;
  sige      pipeline.py: |see in the S1e signature and see=True to run_stage only with PCBR_S1E_SEE=1.
"""
import importlib.util
import json
import math
import os
import shutil
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402
import plan_escape as P  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as T  # noqa: E402

MM = T.MM
check = T.check


# ------------------------------------------------------------------------------------------------ stage (fake children)

class SeeRunner(T.FakeRunner):
    """FakeRunner whose planner, when it gets --pre, also writes its kept round's realisation as `pcbr escape --pre`
    would: escape.routes = the --pre copper + one track per slot + the SLOT / SERVED lines, escape_report.txt with the
    ESC lines (cfg sigma_real fails) and, with cfg previa = (vid, net, x, y, [balls]), a PREVIA site in the plan with
    its PLANE records and a `VIA 0 <vid> ok` line. cfg bad_source: the routes carry another board's hash."""

    def __call__(self, cmd, env, timeout, log_path):
        rv = super().__call__(cmd, env, timeout, log_path)
        names = [os.path.basename(str(c)).lower() for c in cmd]
        if "plan_escape.py" in names and "--pre" in cmd and rv[0] == 0:
            i = names.index("plan_escape.py")
            bdir, pd = cmd[i + 2], cmd[i + 3]
            c = self.cfg.get(cmd[cmd.index("--arrays") + 1], {})
            pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1])
            new_t = [{"net": s["net"], "layer": s["layer"], "pid": 0, "width": 100000, "flags": "F",
                      "a": (int(11.5 * MM), s["y"]), "b": (s["x"], s["y"])} for s in c["slots"]]
            outp = os.path.join(pd, "escape.routes")
            h = "0123456789abcdef" if c.get("bad_source") else pcbr_io.fnv1a64_file(os.path.join(bdir, "board.pcbr"))
            pcbr_io.write_routes(outp, {"stage": "escape", "tracks": pre["tracks"] + new_t, "vias": pre["vias"],
                                        "open": [], "stats": {}}, h)
            ho = "".join("SLOT %d %d %d %d %d 0 E %d\n" % (s["ball"], s["net"], s["layer"], s["x"], s["y"], k)
                         for k, s in enumerate(c["slots"])) + "".join("SERVED %d\n" % p for p in c["served"])
            body = open(outp, encoding="ascii").read()
            with open(outp, "w", encoding="ascii", newline="\n") as f:
                f.write(body.replace("END\n", ho + "END\n"))
            sig = c.get("sigma_real", 0)
            pv = c.get("previa")
            with open(os.path.join(pd, "escape_report.txt"), "w") as f:
                f.write("ESCRES 1\n" + "".join("ESC 0 %d %s 0 1\n" % (k, "fail" if k < sig else "ok")
                                               for k in range(len(c["slots"])))
                        + ("VIA 0 %d ok\n" % pv[0] if pv else "")
                        + "ARRAY 0 wall_stop=0\nRESULT x\nEND\n")
            if pv:
                with open(os.path.join(pd, "escape_plan.txt"), "w") as f:
                    f.write("PCBR-ESCPLAN 1\nPREVIA 0 %d %d %d %d\n" % pv[:4]
                            + "".join("PLANE 0 %d %d\n" % (pv[0], q) for q in pv[4]) + "END\n")
        return rv


def stage_run(wd, cfg, see, pre=None, planner_board=None, cls=SeeRunner):
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = cls({"U1": cfg})
    real = S.run_child
    S.run_child = fake
    try:
        kw = {"see": True} if see else {}
        res = S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60, pre=pre, planner_board=planner_board, **kw)
    finally:
        S.run_child = real
    steps = []
    for c_ in fake.calls:
        a = c_[0]
        if any(os.path.basename(str(x)).lower() == "plan_escape.py" for x in a):
            steps.append("plan")
        else:
            steps.append(a[1] + ":" + os.path.basename(str(a[3])))
    return res, steps, fake.calls


def pre_file(path):
    """The copper so far of the stage tests: one GND via and one GND track outside the array box."""
    r = {"stage": "pre", "open": [], "stats": {},
         "vias": [{"net": 9, "sid": 0, "x": 20 * MM, "y": 19 * MM, "dia": 400000, "drill": 200000, "flags": "F"}],
         "tracks": [{"net": 9, "layer": 0, "pid": 0, "width": 100000, "flags": "F", "a": (20 * MM, 19 * MM),
                     "b": (20 * MM, 20 * MM)}]}
    pcbr_io.write_routes(path, r, "0")
    return path


def t_stage(tmp):
    wd = os.path.join(tmp, "see_wd")
    testkeep.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    bp = T.synth_board(os.path.join(wd, "board.pcbr"))
    pp = pre_file(os.path.join(tmp, "planes.routes"))
    k = T.synth_handover()[0]
    base = {"slots": k["slots"], "served": k["served"]}

    # ---- off: as at 60f1eb3 (no --pre on the planner, the stage realises, no SEE keys)
    res, steps, calls = stage_run(wd, dict(base), see=False, pre=pp)
    plan_argv = [c_[0] for c_ in calls if "plan" == steps[calls.index(c_)]][0]
    rec = res["record"]
    check("off: the planner argv has no --pre; steps plan, escape, check-base, check (as at 60f1eb3)",
          "--pre" not in plan_argv and steps == ["plan", "escape:escape_plan.txt", "check:pre.routes", "check:union.routes"]
          and rec["kept"] == 1, (plan_argv, steps))
    check("off: no SEE keys in the record or the rows",
          not any(k_ in rec for k_ in ("see", "realised_by_planner", "pre_vias")) and
          not any(k_ in rec["per_array"][0] for k_ in ("realised_by", "pre_vias", "pre_served")), rec["per_array"][0])

    # ---- on: --pre to the planner, inside the stage directory, the copper so far
    res, steps, calls = stage_run(wd, dict(base), see=True, pre=pp)
    rec = res["record"]
    a0 = rec["per_array"][0]
    plan_argv = calls[0][0]
    prep = plan_argv[plan_argv.index("--pre") + 1] if "--pre" in plan_argv else None
    sd = os.path.join(wd, "s1e")
    check("on: the planner gets --pre <array dir>\\pre.routes, inside the stage directory",
          prep is not None and os.path.basename(prep) == "pre.routes"
          and os.path.commonpath([os.path.abspath(prep), sd]) == sd
          and os.path.dirname(prep) == os.path.dirname(plan_argv[plan_argv.index(S.PLANNER) + 3]), plan_argv)
    pr = pcbr_io.read_routes(prep) if prep else {"tracks": [], "vias": []}
    check("on: that file is the copper so far (the stage's pre: 1 via, 1 track)",
          len(pr["vias"]) == 1 and len(pr["tracks"]) == 1 and pr["source"] == pcbr_io.fnv1a64_file(bp), pr)
    check("on: one realisation per array: no `pcbr escape` child; steps plan, check-base, check",
          steps == ["plan", "check:pre.routes", "check:union.routes"], steps)
    check("on: the planner's kept round is the realisation (realised_by planner, σ 0, 8 slots, 6 served) and it is kept",
          a0.get("realised_by") == "planner" and a0["sigma"] == 0 and a0["slots"] == 8 and a0["served"] == 6
          and a0["kept"] and rec["kept"] == 1 and rec.get("see") is True and rec.get("realised_by_planner") == 1, a0)
    kr = pcbr_io.read_routes(res["kept_routes"])
    check("on: the kept copper is the planner's new items only (8 tracks, the copper so far taken out)",
          len(kr["tracks"]) == 8 and not kr["vias"], (len(kr["tracks"]), len(kr["vias"])))
    check("on: the stage's array dir has no escape.routes of its own",
          not os.path.exists(os.path.join(sd, "a00_U1", "escape.routes")), os.listdir(os.path.join(sd, "a00_U1")))

    # ---- on, σ > 0 from the planner's realisation
    res, steps, _ = stage_run(wd, dict(base, sigma_real=3), see=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    check("on: σ is read from the planner's kept round (3) -> fallback sigma, nothing kept",
          a0["sigma"] == 3 and "sigma" in a0["reasons"] and res["record"]["kept"] == 0 and res["kept_routes"] is None, a0)

    # ---- union check on the stage side
    res, steps, calls = stage_run(wd, dict(base, viol=2), see=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    uc = [c_[0] for c_ in calls if len(c_[0]) > 3 and os.path.basename(str(c_[0][3])) == "union.routes"]
    check("union: the check of (copper so far + new) runs with the switch; a new violation -> not kept (check)",
          len(uc) == 1 and a0["new_viol"] == 2 and "check" in a0["reasons"] and not a0["kept"], (steps, a0))
    up = pcbr_io.read_routes(uc[0][3]) if uc else {"tracks": [], "vias": []}
    check("union: the union file = copper so far + the planner's new items (9 tracks, 1 via)",
          len(up["tracks"]) == 9 and len(up["vias"]) == 1, (len(up["tracks"]), len(up["vias"])))

    # ---- PREVIA counts
    pv = (0, 9, int(9.5 * MM) + 500000, int(9.5 * MM) + 500000, [5, 6])
    res, _, _ = stage_run(wd, dict(base, previa=pv), see=True, pre=pp)
    a0, rec = res["record"]["per_array"][0], res["record"]
    check("previa: the row and the record count the reused site (1 PREVIA, ok, 2 balls on it, both served)",
          (a0.get("pre_vias"), a0.get("pre_vias_ok"), a0.get("pre_balls"), a0.get("pre_served")) == (1, 1, 2, 2)
          and (rec.get("pre_vias"), rec.get("pre_served")) == (1, 2), a0)

    # ---- PAIRFIRST planner board: the stage realises on the real board as before
    pb = os.path.join(tmp, "planner_copy.pcbr")
    shutil.copyfile(bp, pb)
    res, steps, calls = stage_run(wd, dict(base), see=True, pre=pp, planner_board=pb)
    a0 = res["record"]["per_array"][0]
    check("pairfirst: with a planner board copy the planner still gets --pre, and the stage realises (realised_by stage)",
          "--pre" in calls[0][0] and steps[:2] == ["plan", "escape:escape_plan.txt"] and a0.get("realised_by") == "stage"
          and a0["kept"], (steps, a0))

    # ---- a planner realisation of another board file is an error
    res, _, _ = stage_run(wd, dict(base, bad_source=True), see=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    check("on: the planner's routes name another board -> error, not kept",
          not a0["kept"] and "error" in a0["reasons"] and a0.get("source_mismatch") == "0123456789abcdef", a0)

    # ---- leak rule of the new argument
    check("leak: a --pre outside the stage directory is refused",
          T.raises(lambda: S._inside(pp, sd), S.LeakError) and S._inside(os.path.join(sd, "a", "pre.routes"), sd))

    # ---- run_stage: see passed through, record keys copied; off: none
    fake = SeeRunner({"U1": dict(base, previa=pv)})
    real = S.run_child
    S.run_child = fake
    try:
        st = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, see=True)
        st0 = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp)
    finally:
        S.run_child = real
    check("stage: run_stage(see=True) -> ok, kept, see / realised_by_planner / PREVIA sums copied, per array realised_by",
          st["ok"] and st["kept"] == 1 and st.get("see") is True and st.get("realised_by_planner") == 1
          and st.get("pre_vias") == 1 and st["per_array"][0].get("realised_by") == "planner"
          and st["per_array"][0].get("pre_served") == 2, st)
    check("stage, off: no SEE keys (as at 60f1eb3)",
          st0["ok"] and "see" not in st0 and "realised_by" not in st0["per_array"][0], st0)


# ------------------------------------------------------------------------------------------------ planner (own code)
GND, EXTRA = 1, 24
GND_BALLS = {(1, 1), (2, 2), (3, 3)}


def board5(path):
    """5 x 5 BGA U1 at 1 mm (balls at 8..12 mm), GND (net 1, zone on In2) at (1,1), (2,2), (3,3); 22 signal balls,
    each with a pad on J1 (x = 30 mm); GND also on J1 and R1; net 24 EXTRA has no pad (the copper so far's own)."""
    L = ["# synthetic SEE fixture: 4 layers, a 5x5 1 mm BGA U1, connector J1, R1",
         "PCBR 1", "BOARD see5", "SOURCE hand-written",
         "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
         "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through",
         "CLASS 0 Default", "PROFILE 0 0 100000 100000",
         "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
         "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000",
         "REGION 0 I * board", "REGION 1 E * array:U1",
         "RPOLY 1 1 4 %d %d %d %d %d %d %d %d" % (7 * MM, 7 * MM, 13 * MM, 7 * MM, 13 * MM, 13 * MM, 7 * MM, 13 * MM),
         "NET 0 % 0 0 X", "NET 1 GND 0 -1 Z"]
    for n in range(2, 24):
        L.append("NET %d S%d 0 -1 S" % (n, n))
    L.append("NET 24 EXTRA 0 -1 S")
    L += ["FP 0 U1 %d %d 0 F 0" % (10 * MM, 10 * MM), "FP 1 J1 %d %d 0 F 0" % (30 * MM, 14 * MM),
          "FP 2 R1 %d %d 0 F 0" % (20 * MM, 25 * MM)]
    pads, net = [], 2
    ball_net = {}
    for r in range(5):
        for c in range(5):
            n = GND if (c, r) in GND_BALLS else net
            if n != GND:
                net += 1
            ball_net[(c, r)] = n
            pads.append((0, "%s%d" % ("ABCDE"[r], c + 1), n, 8 * MM + c * MM, 8 * MM + r * MM, 250000))
    for k, n in enumerate(range(2, 24)):
        pads.append((1, str(k + 1), n, 30 * MM, 2 * MM + k * MM, 300000))
    pads.append((1, "23", GND, 30 * MM, 26 * MM, 300000))
    pads.append((2, "1", GND, 20 * MM, 25 * MM, 300000))
    for pid, (fid, num, n, x, y, r) in enumerate(pads):
        L.append("PAD %d %d %s %d %d %d smd 0" % (pid, fid, num, n, x, y))
        L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, n, x, y, r))
    L += ["ZONE 0 1 2 0 200000 100000 solid 0 0 0",
          "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "EDGE 0 K 0 0 %d 0 50000" % (40 * MM), "END"]
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path, ball_net


def ball_pid(c, r):
    return r * 5 + c


def pre_routes(vias=(), tracks=()):
    return {"source": "0", "stage": "pre", "open": [], "stats": {},
            "vias": [{"net": n, "sid": 0, "x": x, "y": y, "dia": 400000, "drill": 200000, "flags": "F"} for n, x, y in vias],
            "tracks": [{"net": n, "layer": l, "pid": 0, "width": 100000, "flags": "F", "a": a, "b": b}
                       for n, l, a, b in tracks]}


def plan_of(mod, bdir, cache, pre):
    """mod's plan_array + write_plan for the board's one array; pre = a routes dict or None."""
    B = mod.BoardData(bdir, cache)
    if pre is not None:
        B.pre = pre
    arrs = mod.find_arrays(B.b)
    plan = mod.plan_array(B, arrs[0], "strict", {}, {}, lambda s: None)
    pp = os.path.join(cache, "escape_plan.txt")
    mod.write_plan(pp, B, [(0, plan)])
    return B, plan, open(pp, encoding="ascii").read()


def records(text, kw):
    return [ln.split() for ln in text.splitlines() if ln.split()[:1] == [kw]]


def t_planner(tmp, base_py=None):
    d = os.path.join(tmp, "see5")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "board"))
    bp, ball_net = board5(os.path.join(d, "board", "board.pcbr"))
    bdir = os.path.dirname(bp)
    B0, P0, text0 = plan_of(P, bdir, os.path.join(d, "c0"), None)
    check("previa: the fixture is one 5 x 5 array, 22 signal and 3 plane balls",
          P0["ctx"].arr["n"] == 25 and len(P0["cls"]["signal"]) == 22 and len(P0["cls"]["plane"]) == 3,
          {k: len(v) for k, v in P0["cls"].items()})
    check("previa: without --pre no PREVIA record and no pre entries (switch off)",
          not records(text0, "PREVIA") and not any(v.get("pre") for v in P0["res"]["vias_list"]) and "pre" not in P0)
    if base_py:
        spec = importlib.util.spec_from_file_location("plan_escape_base", os.path.join(base_py, "plan_escape.py"))
        Pb = importlib.util.module_from_spec(spec)
        sys.path.insert(0, base_py)
        try:
            spec.loader.exec_module(Pb)
        finally:
            sys.path.remove(base_py)
        _, _, textb = plan_of(Pb, bdir, os.path.join(d, "cb"), None)
        check("previa: without --pre the plan text equals the base planner's (%s)" % base_py, textb == text0)
    # a standing GND via at the dogbone site between GND balls (1,1) and (2,2): (9.5, 9.5) mm
    site = (int(9.5 * MM), int(9.5 * MM))
    _, P1, text1 = plan_of(P, bdir, os.path.join(d, "c1"), pre_routes(vias=[(GND, site[0], site[1])]))
    pv = records(text1, "PREVIA")
    on_pv = [int(t[3]) for t in records(text1, "PLANE") if pv and t[2] == pv[0][2]]
    stubs = [t for t in records(text1, "STUB") if pv and t[2] == pv[0][2]]
    check("previa: the standing GND via is reused: one PREVIA at its exact centre, net GND",
          len(pv) == 1 and (int(pv[0][3]), int(pv[0][4]), int(pv[0][5])) == (GND, site[0], site[1]), pv)
    check("previa: both GND balls beside it are PLANE pins on it, each with a stub that ends at the via",
          sorted(on_pv) == sorted([ball_pid(1, 1), ball_pid(2, 2)]) and len(stubs) == 2
          and all((int(t[8]), int(t[9])) == site for t in stubs), (on_pv, stubs))
    check("previa: no VIA record at or near the standing via (nothing doubled)",
          all(math.hypot(int(t[4]) - site[0], int(t[5]) - site[1]) >= 500000 for t in records(text1, "VIA")))
    check("previa: the plan records the reuse (2 balls, 1 via used)",
          P1.get("pre", {}).get("vias_used") == 1 and P1["pre"]["balls"] == 2, P1.get("pre"))
    # a standing via of another net exactly at the site the bare plan gives GND ball (3,3)
    v33 = [t for t in records(text0, "VIA") if any(
        p[2] == t[2] and int(p[3]) == ball_pid(3, 3) for p in records(text0, "PLANE"))]
    foreign = (int(v33[0][4]), int(v33[0][5])) if v33 else (int(10.5 * MM), int(10.5 * MM))
    _, P2, text2 = plan_of(P, bdir, os.path.join(d, "c2"), pre_routes(vias=[(EXTRA, foreign[0], foreign[1])]))
    near = [t for t in records(text2, "VIA") if math.hypot(int(t[4]) - foreign[0], int(t[5]) - foreign[1]) < 500000]
    near0 = [t for t in records(text0, "VIA") if math.hypot(int(t[4]) - foreign[0], int(t[5]) - foreign[1]) < 500000]
    moved = [t for t in records(text2, "PLANE") if int(t[3]) == ball_pid(3, 3)]
    check("previa: a standing via of another net on the bare plan's site of GND (3,3): no planned via within its "
          "collision radius (bare plan had %d there); the ball gets another site" % len(near0),
          v33 and len(near0) == 1 and not near and not records(text2, "PREVIA") and len(moved) == 1, (near0, near, moved))
    # a track of another net on L0 across the gap between balls (0,1) and (0,2) (x 7.5 .. 8.5 mm, y = 9.5 mm)
    tr = (EXTRA, 0, (int(7.5 * MM), int(9.5 * MM)), (int(8.5 * MM), int(9.5 * MM)))
    B3 = P.BoardData(bdir, os.path.join(d, "c3"))
    B3.pre = pre_routes(tracks=[tr])
    arr = P.find_arrays(B3.b)[0]

    def gate_room(B_, with_pre):
        ctx = P.Ctx(B_, arr)
        ctx.classify()
        rules = P.Rules(ctx)
        if with_pre:
            ctx.pre = P.pre_near(ctx, rules)
        lg, _, _ = P.build_layer(ctx, rules, ctx.side_layer, [])
        mid = (8 * MM, int(9.5 * MM))
        tot = 0
        for (_, _, c_, (i, j)) in lg.arcs:
            pi, pj = lg.obs[i]["pos"], lg.obs[j]["pos"]
            if lg.obs[i]["kind"] == "dummy" or lg.obs[j]["kind"] == "dummy":
                continue
            m = ((pi[0] + pj[0]) / 2.0, (pi[1] + pj[1]) / 2.0)
            if math.hypot(m[0] - mid[0], m[1] - mid[1]) < 300000:
                tot += c_
        return tot, ctx, rules
    g0, _, _ = gate_room(B3, False)
    g1, ctx3, rules3 = gate_room(B3, True)
    check("previa: a track of another net through the gate (0,1)-(0,2): the gate's capacity falls (%d -> %d)" % (g0, g1),
          g0 > 0 and g1 == 0, (g0, g1))
    pl = P.ViaPlacer(ctx3, rules3, False)
    vs = {"dia": 400000, "drill": 200000, "clr": 100000, "hclr": 150000, "h2h": 150000}
    ok_on = pl.site_ok([], int(8.0 * MM), int(9.5 * MM), vs, ball_net[(0, 1)], 0, [0, 1, 2, 3])
    check("previa: a via site on that track is refused (via-track clearance)", not ok_on
          and pl.why.get("via-track clearance (pre)", 0) >= 1, dict(pl.why))


# ------------------------------------------------------------------------------------------------ run_board rounds

def t_rounds(tmp):
    d = os.path.join(tmp, "see_rounds")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "board"))
    bp, _ = board5(os.path.join(d, "board", "board.pcbr"))
    prep = os.path.join(d, "pre.routes")
    pcbr_io.write_routes(prep, pre_routes(vias=[(GND, int(9.5 * MM), int(9.5 * MM))]), pcbr_io.fnv1a64_file(bp))
    calls = []

    def fake(cmd, log, mem_limit_gb=6.0, timeout=900):
        calls.append(list(cmd))
        if cmd[1] == "escape":
            out, rp = cmd[4], cmd[cmd.index("--report") + 1]
            pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1]) if "--pre" in cmd else pre_routes()
            pcbr_io.write_routes(out, dict(pre, stage="escape"), pcbr_io.fnv1a64_file(cmd[2]))
            fails = 1 if len([c for c in calls if c[1] == "escape"]) == 1 else 0   # round 1 fails one escape
            with open(rp, "w") as f:
                f.write("ESCRES 1\n" + ("ESC 0 0 fail route 0\n" if fails else "ESC 0 0 ok 0 1\n")
                        + "ARRAY 0 work=0 seconds=0\nRESULT x\nEND\n")
            return (1 if fails else 0), "", 0
        if cmd[1] == "check":
            with open(cmd[cmd.index("--report") + 1], "w") as f:
                f.write("VIOL clearance V0 PAD3 0\nRESULT x\n")
            return 1, "", 0
        raise AssertionError(cmd)
    real = P.run_child
    P.run_child = fake
    try:
        summ, rows = P.run_board(os.path.dirname(bp), os.path.join(d, "out"), exe="C:\\x\\pcbr.exe", time_limit=90.0,
                                 max_rounds=3, pre=prep)
        calls_on = list(calls)
        del calls[:]
        P.run_board(os.path.dirname(bp), os.path.join(d, "out0"), exe="C:\\x\\pcbr.exe", time_limit=90.0, max_rounds=3)
        calls_off = list(calls)
    finally:
        P.run_child = real
    esc_on = [c for c in calls_on if c[1] == "escape"]
    chk_on = [c for c in calls_on if c[1] == "check"]
    check("rounds: with --pre every realisation of the rounds gets --pre <file> (%d rounds)" % len(esc_on),
          len(esc_on) == 2 and all(c[c.index("--pre") + 1] == prep for c in esc_on if "--pre" in c)
          and all("--pre" in c for c in esc_on), esc_on)
    check("rounds: the check's baseline is the pre file itself (the realised file holds it first)",
          len(chk_on) == 2 and chk_on[1][3] == prep and summ.get("pre", {}).get("vias") == 1, chk_on)
    check("rounds: rows count only the vias the escape added; the reuse is in the row",
          rows[0]["vias_ours"] == 0 and rows[0].get("pre", {}).get("vias_used") == 1, rows[0])
    check("rounds: without --pre no realisation gets --pre and the baseline is the empty file (as before)",
          not any("--pre" in c for c in calls_off)
          and [os.path.basename(c[3]) for c in calls_off if c[1] == "check"][1:] == ["empty.routes"], calls_off)


# ------------------------------------------------------------------------------------------------ pipeline

def t_pipeline():
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read()
    check("sige: PCBR_S1E_SEE=1 read in the S1e block; |see only with it; see=True to run_stage only with it",
          'os.environ.get("PCBR_S1E_SEE", "").strip() == "1"' in src
          and '("|see" if s1e_see else "")' in src
          and '**({"see": True} if s1e_see else {})' in src)
    i0 = src.index("sige = (")
    blk = src[i0:src.index("if fresh(\"S1e\", sige", i0)]
    check("sige: the off signature is G's string (|s1e, |served, s1p_sig, MODE_SIG; |see adds nothing when off)",
          '+ "|s1e"' in blk and '("|served" if s1e_served else "")' in blk and "s1p_sig + MODE_SIG" in blk, blk)


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1e_see", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e_see")
    os.makedirs(tmp, exist_ok=True)
    t_stage(tmp)
    t_planner(tmp, opts.get("base"))
    t_rounds(tmp)
    t_pipeline()
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
