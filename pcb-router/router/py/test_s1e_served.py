"""Tests of rung G switch 3, PCBR_S1E_SERVED=1 (py\\s1_escape.py _served_try, run_escfirst / run_stage keep_served,
pipeline.py's S1e block). Light: Python only, one process, fake children (test_s1_escape.FakeRunner); no exe, no box.

  python -I test_s1e_served.py --tmp <dir>

  off       keep_served False: an array with σ > 0 hands nothing over and the record has no served keys (as e40588c);
  on        σ > 0: the zone-net items of the realisation are handed over alone (kept 0, served_only 1, 6 balls),
            no slots, no S3 board copy, the ONLY list edited, one "check-served" child;
  on, dirty the served check finds a new violation: nothing handed over;
  on, kept  σ 0 and clean: kept as before, no check-served child;
  on, cut   the planner killed at the backstop: no served attempt;
  on, slot  a zone net that also has a SLOT in the array is left out (nothing to hand over here);
  stage     run_stage writes pre_s3.routes for a served-only board and copies served_only / served_only_balls;
  pipeline  pipeline.py passes keep_served only with the switch and takes s3_args on kept or served_only.
"""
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


class ServedRunner(T.FakeRunner):
    """FakeRunner whose realisation also lays the plane service of every SERVED ball (a via 0.5 mm off the ball and a
    stub to it, net of the ball), and whose served check reports cfg["served_viol"] violations."""

    def __call__(self, cmd, env, timeout, log_path):
        if len(cmd) > 1 and cmd[1] == "check" and os.path.basename(cmd[3]) == "union_served.routes":
            S.leak_guard(cmd, env)
            self.calls.append((list(cmd), dict(env)))
            rp = cmd[cmd.index("--report") + 1]
            ref = [r for r in self.cfg if os.path.dirname(rp).endswith("_" + r)][0]
            n = self.cfg[ref].get("served_viol", 0)
            with open(rp, "w") as f:
                f.write("".join("VIOL clearance V%d PAD3 0\n" % k for k in range(n)) + "RESULT x\n")
            return (1 if n else 0), 0.01, False
        rv = super().__call__(cmd, env, timeout, log_path)
        if len(cmd) > 1 and cmd[1] == "escape":
            outp = cmd[4]
            ad = os.path.dirname(os.path.dirname(cmd[3]))
            ref = [r for r in self.cfg if ad.endswith("_" + r)][0]
            c = self.cfg[ref]
            with open(outp, encoding="ascii") as f:
                body = f.read()
            r = pcbr_io.read_routes(outp)
            for b in c["served"]:
                row, col = divmod(b, 4)
                x, y = int(8.5 * MM) + col * MM, int(8.5 * MM) + row * MM
                net = T.BALL_NETS[b]
                r["vias"].append({"net": net, "sid": 0, "x": x + MM // 2, "y": y + MM // 2, "dia": 400000, "drill": 200000,
                                  "flags": "F"})
                r["tracks"].append({"net": net, "layer": 0, "pid": 0, "width": 100000, "flags": "F", "a": (x, y),
                                    "b": (x + MM // 2, y + MM // 2)})
            pcbr_io.write_routes(outp, r, pcbr_io.fnv1a64_file(cmd[2]))
            ho = "".join(ln + "\n" for ln in body.splitlines() if ln.split()[:1] and ln.split()[0] in ("SLOT", "SERVED"))
            with open(outp, encoding="ascii") as f:
                body2 = f.read()
            with open(outp, "w", encoding="ascii", newline="\n") as f:
                f.write(body2.replace("END\n", ho + "END\n"))
        return rv


def run(wd, bp, cfg, keep_served):
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = ServedRunner({"U1": cfg})
    real = S.run_child
    S.run_child = fake
    try:
        kw = {"keep_served": True} if keep_served else {}
        res = S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60, **kw)
    finally:
        S.run_child = real
    steps = [c[0][1] if c[0][1] in ("escape", "check") else "plan" for c in fake.calls]
    served_checks = [c for c in fake.calls if len(c[0]) > 3 and os.path.basename(str(c[0][3])) == "union_served.routes"]
    return res, steps, served_checks


def t_served(tmp):
    wd = os.path.join(tmp, "served_wd")
    testkeep.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    bp = T.synth_board(os.path.join(wd, "board.pcbr"))
    k = T.synth_handover()[0]
    base = {"slots": k["slots"], "served": k["served"]}
    gnd = [b for b, n in enumerate(T.BALL_NETS) if n == 9]

    res, _, sc = run(wd, bp, dict(base, sigma_real=2), keep_served=False)
    rec = res["record"]
    check("off: σ 2 -> nothing handed over, no served keys, no served check",
          rec["kept"] == 0 and res["kept_routes"] is None and res["only_file"] is None and not sc
          and "served_only" not in rec and not any(k_.startswith("served_") for k_ in rec["per_array"][0]), rec)

    res, _, sc = run(wd, bp, dict(base, sigma_real=2), keep_served=True)
    rec = res["record"]
    a0 = rec["per_array"][0]
    kr = pcbr_io.read_routes(res["kept_routes"]) if res["kept_routes"] else {"tracks": [], "vias": []}
    check("on: σ 2 -> served only: kept 0, served_only 1, 6 balls, one served check",
          rec["kept"] == 0 and rec.get("served_only") == 1 and rec.get("served_only_balls") == len(gnd) and len(sc) == 1
          and a0["kept"] is False and a0.get("served_only") is True and a0.get("served_kept") == len(gnd)
          and a0.get("served_new_viol") == 0 and "sigma" in a0["reasons"], rec)
    check("on: σ 2 -> the kept copper is the zone net's items alone (6 tracks, 6 vias of GND), no signal escape",
          len(kr["tracks"]) == len(gnd) and len(kr["vias"]) == len(gnd)
          and all(t["net"] == 9 for t in kr["tracks"]) and all(v["net"] == 9 for v in kr["vias"]), kr)
    check("on: σ 2 -> no slots, no S3 board copy; the ONLY list is edited (served GND balls dropped)",
          res["s3_board"] is None and res["only_file"] and res["only_edits"]["drop"] and not res["only_edits"]["replace"],
          res["only_edits"])

    res, _, sc = run(wd, bp, dict(base, sigma_real=2, served_viol=1), keep_served=True)
    rec = res["record"]
    a0 = rec["per_array"][0]
    check("on, dirty: a new violation in the served check -> nothing handed over",
          rec["kept"] == 0 and rec.get("served_only") == 0 and res["kept_routes"] is None and len(sc) == 1
          and a0.get("served_only") is False and a0.get("served_new_viol") == 1, rec)

    res, _, sc = run(wd, bp, dict(base), keep_served=True)
    rec = res["record"]
    check("on, kept: σ 0 and clean -> kept as before (8 signal + 12 GND items), no served check",
          rec["kept"] == 1 and rec.get("served_only") == 0 and not sc and res["s3_board"]
          and "served_only" not in rec["per_array"][0], rec)

    res, _, sc = run(wd, bp, dict(base, timeout=True), keep_served=True)
    rec = res["record"]
    check("on, cut: planner killed at the backstop -> no served attempt",
          rec["kept"] == 0 and rec.get("served_only") == 0 and not sc and "time-cut" in rec["per_array"][0]["reasons"], rec)

    slot9 = dict(k["slots"][0], ball=gnd[0], net=9)
    res, _, sc = run(wd, bp, dict(base, sigma_real=2, slots=k["slots"] + [slot9]), keep_served=True)
    rec = res["record"]
    check("on, slot: the zone net also has a SLOT in the array -> left out, nothing to hand over, no served check",
          rec.get("served_only") == 0 and not sc and rec["per_array"][0].get("served_items") == [0, 0], rec)

    # run_stage: pre_s3 for a served-only board, the record keys copied
    fake = ServedRunner({"U1": dict(base, sigma_real=2)})
    real = S.run_child
    S.run_child = fake
    try:
        st = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), keep_served=True)
        st0 = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ))
    finally:
        S.run_child = real
    check("stage: served-only board -> ok, pre_s3.routes written, served_only / served_only_balls copied, s3_args = --pre",
          st["ok"] and st["kept"] == 0 and st.get("served_only") == 1 and st.get("served_only_balls") == len(gnd)
          and st["files"]["pre_s3"] and st["per_array"][0].get("served_only") is True, st)
    check("stage, off: the same board -> no pre_s3, no served keys (as e40588c)",
          st0["ok"] and st0["kept"] == 0 and not st0["files"]["pre_s3"] and "served_only" not in st0
          and not any(k_.startswith("served_") for k_ in st0["per_array"][0]), st0)


def t_pipeline():
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read()
    check("pipeline: keep_served passed only with PCBR_S1E_SERVED=1; sige gets |served; s3_args on kept or served_only",
          'os.environ.get("PCBR_S1E_SERVED", "").strip() == "1"' in src
          and '**({"keep_served": True} if s1e_served else {})' in src
          and '("|served" if s1e_served else "")' in src
          and 'stages["S1e"].get("kept") or stages["S1e"].get("served_only")' in src)


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1e_served", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e_served")
    os.makedirs(tmp, exist_ok=True)
    t_served(tmp)
    t_pipeline()
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
