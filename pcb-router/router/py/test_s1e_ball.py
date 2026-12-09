"""Tests of rung H switch 2, PCBR_S1E_BALL=1 (py\\s1_escape.py _one_array / _ball_try / run_escfirst / run_stage ball;
pipeline.py's S1e block). Light: Python only, one process; the stage with fake children on test_s1_escape's synthetic
4 x 4 board (signal balls 0-4, 7, 8, 11 on nets 1-8; GND balls 5, 6, 9, 10, 12, 13 on zone net 9); no exe, no box.

  python -I test_s1e_ball.py --tmp <dir>

  off       without the switch a σ array hands nothing over, the children and the record are as at d5eef2f (no ball
            keys, the steps plan / escape / check-base / check);
  ball      σ 3 with a clean union check: the 5 realised signal escapes are handed over (slots, ONLY edits, kept copper
            = their nets' items only); the failed balls stay S3 pins with no copper (a failed ball's dangling stub and
            via are left out: no via pins); GND (a zone net) is not handed over without SERVED; the items get their own
            check (check-ball); `kept` keeps its meaning (false, reason sigma), ball_kept true; record sums;
  served    with PCBR_S1E_SERVED too: G's _served_try runs as in G and its GND items and balls go along with the
            escapes (served_only false, served_in_ball); a GND SLOT in the array: G's rule leaves GND out, and BALL does
            not hand the zone-net slot over either;
  gates     a dirty union check, a slot on a role-P layer, σ with no signal slot: no BALL hand-over; the ball check with
            a new violation: withdrawn (nothing; with SERVED, G's served-only result stands); every new item on a
            handed-over net: the union check is the ball check (no extra child);
  stage     run_stage(ball=True): pre_s3.routes written for a BALL-only board, record keys copied; an invariant
            fallback withdraws the BALL arrays too (ball_kept false, reason invariant, ball_arrays_withdrawn);
  later     a later array is realised and checked against the copper so far that includes the BALL copper;
  sige      pipeline.py: |ball in the S1e signature, ball=True to run_stage and the ball_arrays trigger only with the
            switch.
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


def ball_xy(pid):
    r, c = divmod(pid, 4)
    return int(8.5 * MM) + c * MM, int(8.5 * MM) + r * MM


def tr(net, layer, a, b):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": "F", "a": a, "b": b}


def via(net, x, y):
    return {"net": net, "sid": 0, "x": x, "y": y, "dia": 400000, "drill": 200000, "flags": "F"}


def esc_cfg(ok=(0, 1, 2, 3, 4), failed=(7, 8, 11), dangling=(7,), gnd=(5, 6), zslot=False, layer_p=False, **kw):
    """One array's realisation: SLOTs for the `ok` balls (+ GND ball 9 with zslot), NOESC for `failed`, a stub and a via
    for each `dangling` failed ball (a failed escape whose via stands), a stub + via + SERVED for each `gnd` ball."""
    slots = []
    for k, b in enumerate(list(ok) + ([9] if zslot else [])):
        x, y = ball_xy(b)
        slots.append({"ball": b, "net": T.BALL_NETS[b], "layer": 2 if (layer_p and k == 0) else k % 2,
                      "x": int(12.1 * MM), "y": y, "fid": 0, "side": "E", "order": k})
    c = {"slots": slots, "served": list(gnd), "failed": list(failed), "dangling": list(dangling), "gnd": list(gnd)}
    c.update(kw)
    return c


class BallRunner(T.FakeRunner):
    """FakeRunner with a realisation of escapes, failed balls (NOESC route, a failed ball's stub + via left standing),
    served GND balls (stub + via each) and checks per file: union.routes `viol`, union_served.routes `served_viol`,
    union_ball.routes `ball_viol`."""

    def __call__(self, cmd, env, timeout, log_path):
        if len(cmd) > 1 and cmd[1] == "escape":
            S.leak_guard(cmd, env)
            self.calls.append((list(cmd), dict(env)))
            board, plan, outp = cmd[2], cmd[3], cmd[4]
            pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1])
            rep = cmd[cmd.index("--report") + 1]
            ad = os.path.dirname(os.path.dirname(plan))
            c = self.cfg[[r for r in self.cfg if ad.endswith("_" + r)][0]]
            nt, nv = [], []
            for s in c["slots"]:
                nt.append(tr(s["net"], s["layer"], (int(11.5 * MM), s["y"]), (s["x"], s["y"])))
            for b in c["dangling"] + c["gnd"]:
                x, y = ball_xy(b)
                nt.append(tr(T.BALL_NETS[b], 0, (x, y), (x + 500000, y + 500000)))
                nv.append(via(T.BALL_NETS[b], x + 500000, y + 500000))
            if c.get("extra_net"):   # an item of a signal net that has a slot (a second piece of ball 0's escape)
                nt.append(tr(1, 0, (int(8.5 * MM), int(8.5 * MM)), (int(8.5 * MM), int(8.0 * MM))))
            r = {"stage": "escape", "tracks": pre["tracks"] + nt, "vias": pre["vias"] + nv, "open": [], "stats": {}}
            pcbr_io.write_routes(outp, r, pcbr_io.fnv1a64_file(board))
            body = open(outp, encoding="ascii").read()
            ho = "".join("SLOT %d %d %d %d %d 0 E %d\n" % (s["ball"], s["net"], s["layer"], s["x"], s["y"], k)
                         for k, s in enumerate(c["slots"])) + "".join("SERVED %d\n" % p for p in c["served"]) \
                + "".join("NOESC %d route\n" % p for p in c["failed"])
            with open(outp, "w", encoding="ascii", newline="\n") as f:
                f.write(body.replace("END\n", ho + "END\n"))
            n = len(c["slots"]) + len(c["failed"])
            with open(rep, "w") as f:
                f.write("ESCRES 1\n" + "".join("ESC 0 %d %s 0 1\n" % (k, "fail" if k >= len(c["slots"]) else "ok")
                                               for k in range(n)) + "ARRAY 0 wall_stop=0\nRESULT x\nEND\n")
            return (1 if c["failed"] else 0), 0.01, False
        if len(cmd) > 1 and cmd[1] == "check":
            S.leak_guard(cmd, env)
            self.calls.append((list(cmd), dict(env)))
            rp = cmd[cmd.index("--report") + 1]
            ad = os.path.dirname(rp)
            c = self.cfg[[r for r in self.cfg if ad.endswith("_" + r)][0]]
            n = {"union.routes": c.get("viol", 0), "union_served.routes": c.get("served_viol", 0),
                 "union_ball.routes": c.get("ball_viol", 0)}.get(os.path.basename(cmd[3]), 0)
            with open(rp, "w") as f:
                f.write("".join("VIOL clearance T%d PAD3 0\n" % k for k in range(n)) + "RESULT x\n")
            return (1 if n else 0), 0.01, False
        return super().__call__(cmd, env, timeout, log_path)


def steps_of(calls):
    out = []
    for c_ in calls:
        a = c_[0]
        if any(os.path.basename(str(x)).lower() == "plan_escape.py" for x in a):
            out.append("plan")
        else:
            out.append(a[1] + ":" + os.path.basename(str(a[3])))
    return out


def stage_run(wd, cfgs, ball=True, served=False, pre=None, only=None):
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = BallRunner(cfgs)
    real = S.run_child
    S.run_child = fake
    try:
        kw = dict(({"ball": True} if ball else {}), **({"keep_served": True} if served else {}))
        res = S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60, pre=pre, only=only, **kw)
    finally:
        S.run_child = real
    return res, steps_of(fake.calls), fake.calls


def setup(tmp, name="ball_wd", j1=False):
    wd = os.path.join(tmp, name)
    testkeep.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    bp = T.synth_board(os.path.join(wd, "board.pcbr"), j1_array=j1)
    pp = os.path.join(tmp, "planes_%s.routes" % name)
    pcbr_io.write_routes(pp, {"stage": "pre", "open": [], "stats": {}, "tracks": [tr(9, 0, (20 * MM, 19 * MM),
                                                                                    (20 * MM, 20 * MM))],
                              "vias": [via(9, 20 * MM, 19 * MM)]}, "0")
    return wd, bp, pp


def t_off_and_ball(tmp):
    wd, bp, pp = setup(tmp)
    # ---- off: as at d5eef2f
    res, steps, _ = stage_run(wd, {"U1": esc_cfg()}, ball=False, pre=pp)
    rec, a0 = res["record"], res["record"]["per_array"][0]
    check("off: σ 3 -> nothing handed over; steps plan, escape, check-base, check; no ball keys",
          rec["kept"] == 0 and res["kept_routes"] is None and res["slots"] is None
          and steps == ["plan", "escape:escape_plan.txt", "check:pre.routes", "check:union.routes"]
          and not any(k.startswith("ball") for k in rec) and not any(k.startswith("ball") for k in a0), (steps, rec, a0))

    # ---- on: the realised signal escapes are handed over, failed balls stay pins, GND not (no SERVED)
    res, steps, calls = stage_run(wd, {"U1": esc_cfg()}, ball=True, pre=pp)
    rec, a0 = res["record"], res["record"]["per_array"][0]
    check("ball: `kept` keeps its meaning (false, reason sigma); ball_kept true, 5 slots, 3 failed balls, 0 served",
          not a0["kept"] and a0["reasons"] == ["sigma"] and a0["sigma"] == 3 and a0.get("ball_kept") is True
          and a0["ball_slots"] == 5 and a0["ball_failed"] == 3 and a0["ball_served"] == 0, a0)
    check("ball: the record (kept 0, ball_arrays 1, ball_slots 5, ball_failed 3, nothing withdrawn)",
          rec["kept"] == 0 and rec.get("ball") is True and rec["ball_arrays"] == 1 and rec["ball_slots"] == 5
          and rec["ball_failed"] == 3 and rec["ball_served"] == 0 and rec["ball_withdrawn"] == [], rec)
    check("ball: items were left out (the failed ball's stub + via, GND's), so the handed-over items had their own "
          "check: steps plan, escape, check-base, check, check-ball",
          steps == ["plan", "escape:escape_plan.txt", "check:pre.routes", "check:union.routes",
                    "check:union_ball.routes"] and a0["ball_check"] == "check-ball" and a0["ball_new_viol"] == 0, steps)
    ub = pcbr_io.read_routes(calls[-1][0][3])
    check("ball: the ball check's file = copper so far (1 track, 1 via) + the 5 escape tracks",
          len(ub["tracks"]) == 6 and len(ub["vias"]) == 1, (len(ub["tracks"]), len(ub["vias"])))
    kr = pcbr_io.read_routes(res["kept_routes"])
    check("ball: the kept copper is the 5 escapes' items only: no item of failed net 6 (no via pin), none of GND",
          len(kr["tracks"]) == 5 and not kr["vias"] and {t["net"] for t in kr["tracks"]} == {1, 2, 3, 4, 5}, kr)
    check("ball: the left-out counts (1 signal net with no slot, 2 items; 0 zone-net slots; 0 mixed nets)",
          (a0["ball_left_nets"], a0["ball_left_items"], a0["ball_zone_slots"], a0["ball_mixed_nets"]) == (1, 2, 0, 0), a0)
    ss = json.load(open(res["slots"], encoding="utf-8"))
    check("ball: slots.json has the 5 realised escapes (balls 0-4) and no served ball",
          sorted(int(b) for b in ss["slot_of"]) == [0, 1, 2, 3, 4] and ss["served"] == [], ss["slot_of"])
    o = S.read_only(res["only_file"])
    check("ball: S3's list: balls 0-4 replaced by their slots; failed balls 7, 8, 11 still pins; GND's balls all listed",
          all(b not in o[T.BALL_NETS[b]] for b in (0, 1, 2, 3, 4)) and all(b in o[T.BALL_NETS[b]] for b in (7, 8, 11))
          and all(b in o[9] for b in (5, 6, 9, 10, 12, 13)), o)

    # ---- with SERVED: G's served balls go along
    res, steps, calls = stage_run(wd, {"U1": esc_cfg()}, ball=True, served=True, pre=pp)
    rec, a0 = res["record"], res["record"]["per_array"][0]
    check("served: G's check-served runs as in G, then check-ball; GND's 2 served balls go along with the escapes",
          steps[-2:] == ["check:union_served.routes", "check:union_ball.routes"] and a0.get("ball_kept")
          and a0["ball_served"] == 2 and a0.get("served_in_ball") and a0.get("served_only") is False
          and rec["served_only"] == 0 and rec["ball_served"] == 2, (steps, a0))
    kr = pcbr_io.read_routes(res["kept_routes"])
    check("served: the kept copper = 5 escape tracks + GND's 2 stubs and 2 vias (net 6's dangling items still out)",
          len(kr["tracks"]) == 7 and len(kr["vias"]) == 2 and 6 not in {x["net"] for x in kr["tracks"] + kr["vias"]},
          (len(kr["tracks"]), len(kr["vias"])))
    ub = pcbr_io.read_routes(calls[-1][0][3])
    check("served: the ball check covers the escapes and GND's items together (copper so far + 7 tracks, 2 vias)",
          len(ub["tracks"]) == 8 and len(ub["vias"]) == 3, (len(ub["tracks"]), len(ub["vias"])))
    o = S.read_only(res["only_file"])
    ss = json.load(open(res["slots"], encoding="utf-8"))
    check("served: GND balls 5, 6 leave S3's list (served), the other GND balls stay",
          5 not in o[9] and 6 not in o[9] and all(b in o[9] for b in (9, 10, 12, 13)) and len(ss["served"]) == 2, o)

    # ---- a GND SLOT in the array: G's rule leaves GND out of the served hand-over; BALL does not hand the slot over
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(zslot=True)}, ball=True, served=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    kr = pcbr_io.read_routes(res["kept_routes"])
    ss = json.load(open(res["slots"], encoding="utf-8"))
    check("served: with a GND slot, no GND item, no GND slot, no served ball is handed over (G's rule); the 5 escapes are",
          a0.get("ball_kept") and a0["ball_zone_slots"] == 1 and a0["ball_served"] == 0
          and 9 not in {x["net"] for x in kr["tracks"] + kr["vias"]} and "9" not in ss["slot_of"]
          and sorted(int(b) for b in ss["slot_of"]) == [0, 1, 2, 3, 4] and ss["served"] == [], (a0, ss["slot_of"]))


def t_gates(tmp):
    wd, bp, pp = setup(tmp, "ball_gates")
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(viol=2)}, ball=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    check("gates: a dirty union check -> no BALL hand-over (reasons sigma, check), no check-ball",
          not a0["ball_kept"] and set(a0["reasons"]) == {"sigma", "check"} and res["kept_routes"] is None
          and "check:union_ball.routes" not in steps, (a0, steps))
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(layer_p=True)}, ball=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    check("gates: a slot on a role-P layer -> no BALL hand-over (reasons sigma, slot-layer)",
          not a0["ball_kept"] and "slot-layer" in a0["reasons"] and res["kept_routes"] is None, a0)
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(ok=(), failed=(0, 1, 2, 3, 4, 7, 8, 11))}, ball=True, pre=pp)
    a0, rec = res["record"]["per_array"][0], res["record"]
    check("gates: σ with no signal slot -> nothing to hand over, no check-ball, not withdrawn",
          not a0["ball_kept"] and res["kept_routes"] is None and "check:union_ball.routes" not in steps
          and rec["ball_withdrawn"] == [] and rec["ball_arrays"] == 0, (a0, steps))
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(ball_viol=1)}, ball=True, pre=pp)
    a0, rec = res["record"]["per_array"][0], res["record"]
    check("gates: the ball check finds a new violation -> withdrawn, nothing handed over",
          not a0["ball_kept"] and a0["ball_new_viol"] == 1 and res["kept_routes"] is None
          and rec["ball_withdrawn"] == ["U1"] and rec["ball_arrays"] == 0, (a0, rec))
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(ball_viol=1)}, ball=True, served=True, pre=pp)
    a0, rec = res["record"]["per_array"][0], res["record"]
    kr = pcbr_io.read_routes(res["kept_routes"]) if res["kept_routes"] else None
    ss = json.load(open(res["slots"], encoding="utf-8")) if res["slots"] else {}
    check("gates: with SERVED, a withdrawn BALL leaves G's served-only result (GND items, no slots)",
          not a0["ball_kept"] and a0.get("served_only") is True and rec["served_only"] == 1 and kr is not None
          and {x["net"] for x in kr["tracks"] + kr["vias"]} == {9} and ss.get("slot_of") == {}, (a0, rec))
    res, steps, _ = stage_run(wd, {"U1": esc_cfg(failed=(), dangling=(), gnd=(), extra_net=True)}, ball=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    check("gates: σ 0 is kept as before (BALL not tried)",
          a0["kept"] and a0["ball_kept"] is False and "ball_check" not in a0 and res["record"]["ball_arrays"] == 0, a0)
    # every new item on a handed-over net: the union check is the ball check
    c = esc_cfg(dangling=(), gnd=(), extra_net=True)
    res, steps, _ = stage_run(wd, {"U1": c}, ball=True, pre=pp)
    a0 = res["record"]["per_array"][0]
    kr = pcbr_io.read_routes(res["kept_routes"])
    check("gates: every new item on a handed-over net -> ball_check union, no check-ball child; 6 tracks kept",
          a0["ball_kept"] and a0["ball_check"] == "union" and "check:union_ball.routes" not in steps
          and len(kr["tracks"]) == 6, (a0, steps))


def t_later(tmp):
    wd, bp, pp = setup(tmp, "ball_later", j1=True)
    j1 = {"slots": [], "served": [], "failed": [], "dangling": [], "gnd": []}
    res, steps, calls = stage_run(wd, {"J1": j1, "U1": esc_cfg()}, ball=True, pre=pp)
    rows = {r["ref"]: r for r in res["record"]["per_array"]}
    check("later: the stage order is J1, then U1", [r["ref"] for r in res["record"]["per_array"]] == ["J1", "U1"],
          list(rows))
    up = [c_[0] for c_ in calls if len(c_[0]) > 3 and c_[0][1] == "check" and "a01_U1" in c_[0][3]
          and os.path.basename(c_[0][3]) == "union_ball.routes"]
    check("later: after a kept J1, U1 (second) is still handed over by BALL, with its own ball check",
          len(up) == 1 and rows["J1"]["kept"] and rows["U1"]["ball_kept"], (steps, rows["U1"]))
    # the copper so far grows by the BALL copper: an array after U1 sees it (U1 first, then J1)
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = BallRunner({"U1": esc_cfg(), "J1": dict(esc_cfg(ok=(), failed=(), dangling=(), gnd=()))})
    real = S.run_child
    S.run_child = fake
    try:
        units = S.array_units
        S.array_units = lambda scan: list(reversed(units(scan)))     # U1 first, then J1
        res2 = S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60, pre=pp, ball=True)
    finally:
        S.run_child = real
        S.array_units = units
    pj = [c_[0] for c_ in fake.calls if len(c_[0]) > 3 and c_[0][1] == "escape" and "a01_J1" in c_[0][3]]
    pre_j = pcbr_io.read_routes(pj[0][pj[0].index("--pre") + 1]) if pj else {"tracks": [], "vias": []}
    check("later: the next array's copper so far = S1p's copper + U1's BALL copper (1 + 5 tracks, 1 via)",
          len(pre_j["tracks"]) == 6 and len(pre_j["vias"]) == 1, (len(pre_j["tracks"]), len(pre_j["vias"])))


def t_stage(tmp):
    wd, bp, pp = setup(tmp, "ball_stage")
    fake = BallRunner({"U1": esc_cfg()})
    real = S.run_child
    S.run_child = fake
    try:
        st = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, ball=True)
        s3a = S.s3_args(wd, ["--pre", pp], {})
        st0 = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp)
    finally:
        S.run_child = real
    check("stage: run_stage(ball=True) on a board whose one array is BALL-only: ok, kept 0, ball_arrays 1, "
          "pre_s3 written, per array ball_kept",
          st["ok"] and st["kept"] == 0 and st.get("ball_arrays") == 1 and st["files"]["pre_s3"]
          and st["per_array"][0].get("ball_kept") is True and st["per_array"][0].get("ball_slots") == 5, st)
    check("stage, off: nothing handed over, no pre_s3, no ball keys (as at d5eef2f)",
          st0["ok"] and st0["kept"] == 0 and not st0["files"]["pre_s3"] and "ball_arrays" not in st0
          and "ball_kept" not in st0["per_array"][0], st0)
    check("stage: s3_args after a BALL-only stage: --pre pre_s3, PCBR_ONLY = the stage's list, a copy",
          s3a[0][0] == "--pre" and os.path.basename(s3a[0][1]) == "pre_s3.routes" and s3a[2] is True
          and os.path.basename(s3a[1].get("PCBR_ONLY") or "") == "s3.only.txt", s3a)
    # an invariant fallback withdraws the BALL arrays too
    only_p = os.path.join(tmp, "ball_only.txt")
    S.write_only(only_p, S.only_full(S.scan_board(bp)))
    fake = BallRunner({"U1": esc_cfg()})
    inv0 = S.invariant_restore
    S.run_child = fake
    S.invariant_restore = lambda *a, **k: ({"checked": True, "zone_nets": 1, "violations": [{"net": 9, "name": "GND",
                                                                                              "listed": 2, "case": "anchor"}],
                                            "restored": [], "final_violations": [{"net": 9, "name": "GND", "listed": 2,
                                                                                  "case": "anchor"}],
                                            "action": "fallback", "fallback_case": "violated after the restore"}, None, None)
    try:
        sf = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, only=only_p, ball=True)
    finally:
        S.run_child = real
        S.invariant_restore = inv0
    a0 = sf["per_array"][0]
    check("stage: an invariant fallback withdraws the BALL array (ball_kept false, ball_by_rule, reason invariant; "
          "ball_arrays 0, ball_arrays_withdrawn 1; no pre_s3, no slots)",
          sf["ok"] and sf.get("fallback_reason") == "invariant" and sf["ball_arrays"] == 0
          and sf.get("ball_arrays_withdrawn") == 1 and a0.get("ball_kept") is False and a0.get("ball_by_rule")
          and "invariant" in a0["reasons"] and not sf["files"]["pre_s3"] and not sf["files"]["slots"], sf)


def t_pipeline():
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read()
    check("sige: PCBR_S1E_BALL=1 read in the S1e block; |ball only with it; ball=True to run_stage only with it",
          'os.environ.get("PCBR_S1E_BALL", "").strip() == "1"' in src and '("|ball" if s1e_ball else "")' in src
          and '**({"ball": True} if s1e_ball else {})' in src)
    i0 = src.index("sige = (")
    blk = src[i0:src.index("if fresh(\"S1e\", sige", i0)]
    check("sige: the off signature is d5eef2f's string (|s1e, |served, |see, s1p_sig, MODE_SIG)",
          '+ "|s1e"' in blk and '("|served" if s1e_served else "")' in blk and '("|see" if s1e_see else "")' in blk
          and "s1p_sig + MODE_SIG" in blk, blk)
    check("sige: S3 gets the stage's files after kept, served_only or ball_arrays (a key only BALL writes)",
          'stages["S1e"].get("ball_arrays")' in src)


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1e_ball", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e_ball")
    os.makedirs(tmp, exist_ok=True)
    t_off_and_ball(tmp)
    t_gates(tmp)
    t_later(tmp)
    t_stage(tmp)
    t_pipeline()
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
