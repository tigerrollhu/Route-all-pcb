"""PCBR_TRIM_FINAL (pipeline._trim_final): the keep / put-back logic on a fake work dir, no pcbr and no KiCad.

  python -I -B test_trim_final.py [<harness dir>] [--tmp <dir on D:>]

`pcbr trimfinal` and signoff.signoff are replaced by fakes that write / read files in a temp work dir; every case checks
the returned row, the record, opt.routes and the sign-off files afterwards. The harness dir (kicad_env, evaluate) only
has to be importable; default: ..\\..\\harness beside the router, or the argument. Every case writes into a fresh folder
under --tmp (default: the system temp). PCBR_TEST_KEEP=1 (py/testkeep.py; it needs a --tmp on D:): nothing is deleted,
the suite's own removals and the production code's in the suite's work dirs are set aside.
"""
import json
import os
import shutil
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
testkeep.start("test_trim_final", TMPBASE)
if testkeep.KEEP:   # the production code's own removals in the suite's work dirs are set aside too
    shutil.rmtree, os.remove, os.unlink = testkeep.rmtree, testkeep.remove, testkeep.remove
import pipeline as P  # noqa: E402
import signoff  # noqa: E402

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)
        print("FAIL", msg)


ROUTES = "PCBR-ROUTES 1\nSOURCE 0000000000000001\nSTAGE opt\nT 1 0 0 200000 - 0 0 1000 0\nT 1 0 0 200000 - 1000 0 1000 5000\nEND\n"
TRIMMED = "PCBR-ROUTES 1\nSOURCE 0000000000000001\nSTAGE opt\nT 1 0 0 200000 - 0 0 1000 0\n%sEND\n"


def stats(tracks, vias=0, kept_input=0):
    vals = {"tracks": tracks, "vias": vias, "nets": 1 if tracks + vias else 0, "islands": 0, "pinned_outline": 0,
            "reverted_nets": 0, "guard_nets": 0, "dropped": 0, "kept_input": kept_input, "dangling_in": tracks + vias,
            "dangling_left": 0}
    return "".join("STAT trimfinal_%s %d\n" % (k, v) for k, v in vals.items())


def row0():
    return {"unconnected": 5, "drc_route_errors": 0, "drc_by_type": {"warning:track_dangling": 3, "error:clearance": 0},
            "time_s": 1000.0, "t_signoff_s": 20.0, "c1_complete": False, "c2_drc_clean_pipeline": True, "c3_vias_wl": True,
            "s6_repair": [{"loop": 1}], "t_repair_s": 12.0}


def setup():
    wd = tempfile.mkdtemp(prefix="tf_", dir=TMPBASE)
    with open(os.path.join(wd, "opt.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write(ROUTES)
    with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii") as f:
        f.write("before\n")
    os.makedirs(os.path.join(wd, "drc"))
    with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii") as f:
        f.write("{\"before\": 1}\n")
    return wd


def run_case(name, trim_text, rc=0, signoff_row=None, signoff_exc=None, room=1e9):
    wd = setup()
    calls = {"trim": 0, "signoff": 0}

    def fake_router(cmd, timeout, env, log, wd_):
        calls["trim"] += 1
        check(cmd[1] == "trimfinal" and cmd[3] == os.path.join(wd, "opt.routes") and cmd[4] == os.path.join(wd, "opt_tf.routes"),
              "%s: trimfinal command %r" % (name, cmd))
        if trim_text is not None:
            with open(cmd[4], "w", encoding="ascii", newline="\n") as f:
                f.write(trim_text)
        return rc, "", "", 0.5

    def fake_signoff(wd_, orig, routes_path, time_s=None, out=None, judge_dir=None, where="S6"):
        calls["signoff"] += 1
        check(routes_path == os.path.join(wd, "opt_tf.routes") and where == "S6 trim", "%s: sign-off args" % name)
        with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii") as f:
            f.write("after\n")
        testkeep.rmtree(os.path.join(wd, "drc"))
        os.makedirs(os.path.join(wd, "drc"))
        if signoff_exc is not None:
            raise signoff_exc
        r = dict(signoff_row)
        r["time_s"] = round(time_s + 20.0, 2)
        return r

    def fake_wall(row, t_start, sign_s):
        return {"room": lambda: room, "w_sign": lambda: 70.0, "sign_s": sign_s, "stopped": None, "end_s": 2940.0}

    old = (P._run_router, signoff.signoff, P._stitch_wall)
    P._run_router, signoff.signoff, P._stitch_wall = fake_router, fake_signoff, fake_wall
    try:
        row, rec = P._trim_final(wd, "orig.kicad_pcb", os.path.join(wd, "board.pcbr"), "pcbr.exe", row0(), [], wd, "S6", 0.0)
    finally:
        P._run_router, signoff.signoff, P._stitch_wall = old
    with open(os.path.join(wd, "opt.routes"), encoding="ascii") as f:
        final = f.read()
    with open(os.path.join(wd, "out.kicad_pcb"), encoding="ascii") as f:
        pcb = f.read()
    res = {"row": row, "rec": rec, "final": final, "pcb": pcb, "calls": calls, "wd": wd,
           "pre": os.path.exists(os.path.join(wd, "opt_tf_pre.routes")),
           "drc_back": os.path.exists(os.path.join(wd, "drc", "drc.json"))}
    testkeep.rmtree(wd, ignore_errors=True)
    return res


def main():
    # 1. nothing removed: no sign-off, the row and files as they were, its seconds on time_s
    r = run_case("nothing", ROUTES.replace("END\n", stats(0) + "END\n"))
    check(r["calls"]["signoff"] == 0 and not r["rec"]["kept"] and r["rec"]["why"] == "nothing removed", "nothing: %r" % r["rec"])
    check(r["final"] == ROUTES and r["pcb"] == "before\n" and r["row"]["time_s"] >= 1000.0, "nothing: files / time")
    check(r["row"]["s6_repair"] == [{"loop": 1}] and r["row"]["s6_trim"] is r["rec"], "nothing: row keys")
    # 2. removed, the sign-off no worse: kept; opt.routes the trimmed file, S6's own kept as opt_tf_pre.routes
    tt = TRIMMED % stats(1)
    better = {"unconnected": 5, "drc_route_errors": 0, "drc_by_type": {"warning:track_dangling": 2, "error:clearance": 0},
              "t_signoff_s": 21.0, "c1_complete": False, "c2_drc_clean_pipeline": True, "c3_vias_wl": True}
    r = run_case("kept", tt, signoff_row=better)
    check(r["calls"]["signoff"] == 1 and r["rec"]["kept"] and r["rec"]["why"] is None, "kept: %r" % r["rec"])
    check(r["final"] == tt and r["pre"] and r["pcb"] == "after\n", "kept: files")
    check(r["row"]["drc_by_type"]["warning:track_dangling"] == 2 and r["row"]["s6_repair"] == [{"loop": 1}]
          and r["row"]["t_repair_s"] == 12.0 and r["row"]["time_s"] > 1020.0, "kept: row %r" % r["row"])
    check(r["rec"]["tracks"] == 1 and r["rec"]["before"]["unconnected"] == 5 and r["rec"]["after"]["unconnected"] == 5,
          "kept: record")
    # 3. removed, U up: put back (opt.routes, out.kicad_pcb, drc\), the old row with the seconds added
    worse = dict(better, unconnected=6)
    r = run_case("u_up", tt, signoff_row=worse)
    check(r["calls"]["signoff"] == 1 and not r["rec"]["kept"] and r["rec"]["why"].startswith("unconnected"), "u_up: %r" % r["rec"])
    check(r["final"] == ROUTES and not r["pre"] and r["pcb"] == "before\n" and r["drc_back"], "u_up: files put back")
    check(r["row"]["unconnected"] == 5 and r["row"]["time_s"] >= 1000.0, "u_up: row")
    # 4. a drc type up (any key): put back
    up = dict(better, drc_by_type={"warning:track_dangling": 2, "error:clearance": 1})
    r = run_case("type_up", tt, signoff_row=up)
    check(not r["rec"]["kept"] and r["rec"]["why"].startswith("drc type up: error:clearance"), "type_up: %r" % r["rec"])
    check(r["final"] == ROUTES and r["pcb"] == "before\n", "type_up: files")
    # 5. route errors up: put back
    re_up = dict(better, drc_route_errors=1)
    r = run_case("re_up", tt, signoff_row=re_up)
    check(not r["rec"]["kept"] and r["rec"]["why"].startswith("route errs"), "re_up: %r" % r["rec"])
    # 6. the sign-off raises: put back, the old row, the error recorded, no exception out
    r = run_case("raise", tt, signoff_exc=RuntimeError("kicad crashed"))
    check(not r["rec"]["kept"] and r["rec"]["why"] == "sign-off failed" and "kicad crashed" in r["rec"]["error"], "raise: %r" % r["rec"])
    check(r["final"] == ROUTES and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5, "raise: files / row")
    # 7. no room for one more sign-off: no sign-off
    r = run_case("room", tt, signoff_row=better, room=10.0)
    check(r["calls"]["signoff"] == 0 and r["rec"]["why"].startswith("room"), "room: %r" % r["rec"])
    check(r["final"] == ROUTES, "room: files")
    # 8. trimfinal fails / kept its input / missing drc_by_type
    r = run_case("rc", None, rc=3)
    check(r["calls"]["signoff"] == 0 and r["rec"]["why"].startswith("trimfinal rc 3"), "rc: %r" % r["rec"])
    r = run_case("kept_input", ROUTES.replace("END\n", stats(0, kept_input=1) + "END\n"))
    check(r["calls"]["signoff"] == 0 and r["rec"]["why"] == "trim dropped by its guard", "kept_input: %r" % r["rec"])
    nodrc = dict(better)
    nodrc.pop("drc_by_type")
    r = run_case("no_drc", tt, signoff_row=nodrc)
    check(not r["rec"]["kept"] and r["rec"]["why"] == "no drc_by_type", "no_drc: %r" % r["rec"])
    # 9. the switch: off by default, '|tf' only with exactly 1
    for v, on in ((None, False), ("1", True), (" 1 ", True), ("2", False), ("", False)):
        if v is None:
            os.environ.pop("PCBR_TRIM_FINAL", None)
        else:
            os.environ["PCBR_TRIM_FINAL"] = v
        check(P._trim_final_on() is on and P._trim_final_sig() == ("|tf" if on else ""), "switch %r" % v)
    os.environ.pop("PCBR_TRIM_FINAL", None)
    print("RESULT test_trim_final cases=9 fails=%d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
