"""fakeseg.py (Q2 driver fixtures): the fake code tree's segment program. No router, no KiCad.

  python -I fakeseg.py --seg S --board B --wd W --jd J [--input P ...] [--nokicad]

It reaches KiCad only through the tree's harness/kicad_env.py (a byte copy of the judge repo's), as the router does:
the apply step runs kicad_env.KICAD_PY with a script, the DRC step runs kicad_env.KICAD_CLI pcb drc; each started as
router kicad_step starts its programs: with the child mark PCBR_KICAD_STEP_CHILD, inside the launch guard's allow()
when the process has the guard (the coordinator 11-18 16:3x: kit D4, the guard on).
Behaviour comes from two places:
  - the tree's own router/py/behave.json (the file that differs between the old and the new tree):
      suffix   appended to every value; retries: how many times a failed KiCad attempt is tried again (the code's
      own retry); steps {apply|drc: action}: merged over the schedule's action on the boards in "boards" (all if absent)
  - the fixture's schedule, env FAKEQ2_STATE/schedule.json: {"default": action, "<seg>/<board>": {"<n>": action}},
    n = this board's start number in this segment (counted in FAKEQ2_STATE/count_<seg>_<board>.txt), or the run's own
    name, "<arm>_<k>" from the run's RUNARGS.json ("spacer" for a spacer run; Part 7: by board and run, never by the
    order in which the runs of several boards started); a name key's action is laid over the number key's.
    action keys: value (default "A"), apply / drc (fakekicad.py actions), touch_input (append a byte to every input),
    drop_env (call KiCad without the recorder's log variable), exit_rc n (P2 check P22: exit n at once, as a helper
    that cannot set up the run), detach {"sleep": s} (P2 check P7: start a process of
    the run that outlives the main process, detached; after s seconds it appends the name of the run that started it,
    <arm>_<k> from RUNARGS.json, to <the run dir it started in>/late.txt; its pid goes to FAKEQ2_STATE/detached.txt),
    foreign {"sleep": s} (Part 6 F-08: FAKEQ2_STATE/foreign_now exists for s seconds of this run, so the stand-in
    sampler fakesampler.py reports a foreign process above a core while it runs), board_tail (Part 7, N5: text put
    before the board's closing parenthesis, more top-level records), extra_file (Part 7, d28: a file name written in
    the run dir, outside wd and jd, by this run only), burn {"procs": n, "s": s} (Part 8 item 4: n child processes
    of the run that each spin for s seconds, waited for). A step action may hold own_timeout (seconds): the
    code's own time limit on that step's first attempt (as the crash retry's per-attempt timeout): when it runs out
    the code kills the attempt (the recorder, and with it the KiCad process), records a timed-out try and tries again
    without the action's sleep.
A test hook as the crash retry's: env PCBR_TEST_APPLY_SEGV makes the first apply attempt end with 11 (the PC's exit).
Files: W/board.kicad_pcb (by the apply), W/drc.json (by the DRC), W/kstep.json (the code's own attempt records, as
kicad_step.py's: {"steps": [{"step", "tries": [{"try", "timeout", "rc"}]}]}, written only when an attempt timed out),
W/out.json, J/row.json; on a failure W/fail.json and exit 1. With env PCBR_HUMAN_REF set, W/out.json also holds its
value as human_ref (Part 6 F-04: the segment's env reaches the program of both arms).
"""
import time
import argparse
import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(CODE, "harness"))
import kicad_env  # noqa: E402

BOARD = ('(kicad_pcb (version 20241229) (generator "fakeq2")\n  (net 0 "")\n'
         '  (gr_text "%s" (at 0 0) (layer "F.SilkS") (uuid "t-fixed"))\n'
         '  (segment (start 0 0) (end 1 1) (width 0.2) (layer "F.Cu") (net 0) (uuid "%s"))\n)\n')


def failed(prog, rc, report):
    if prog == "python":
        return rc != 0
    return rc not in (0, 5) or not os.path.exists(report)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--seg", "--board", "--wd", "--jd"):
        ap.add_argument(k, required=True)
    ap.add_argument("--input", action="append", default=[])
    ap.add_argument("--nokicad", action="store_true")
    a = ap.parse_args()
    st = os.environ["FAKEQ2_STATE"]
    cf = os.path.join(st, "count_%s_%s.txt" % (a.seg, a.board))
    n = 1 + (int(open(cf).read()) if os.path.exists(cf) else 0)
    with open(cf, "w") as f:
        f.write(str(n))
    with open(os.path.join(st, "schedule.json"), encoding="utf-8") as f:
        sched = json.load(f)
    act = dict(sched.get("default") or {})
    act.update((sched.get("%s/%s" % (a.seg, a.board)) or {}).get(str(n)) or {})
    # Part 7 item 6: an action may also be keyed by the run's own name, <arm>_<k> from the run's RUNARGS.json ("spacer"
    # for a spacer run), so that what a run does follows its board and its place in its arm, never the order in which
    # the runs of several boards started (the parallel driver)
    try:
        with open(os.path.join(os.getcwd(), "RUNARGS.json"), encoding="utf-8") as f:
            ra_ = json.load(f)
        rn = "spacer" if ra_.get("spacer") else "%s_%s" % (ra_.get("arm"), ra_.get("k"))
        act.update((sched.get("%s/%s" % (a.seg, a.board)) or {}).get(rn) or {})
    except (OSError, ValueError):
        pass
    if act.get("exit_rc") is not None:
        return int(act["exit_rc"])
    with open(os.path.join(HERE, "behave.json"), encoding="utf-8") as f:
        beh = json.load(f)
    mine = "boards" not in beh or a.board in beh["boards"]
    os.makedirs(a.wd, exist_ok=True)
    os.makedirs(a.jd, exist_ok=True)
    if act.get("detach"):
        with open(os.path.join(os.getcwd(), "RUNARGS.json"), encoding="utf-8") as f:
            ra = json.load(f)
        code = ("import os, sys, time\ntime.sleep(float(sys.argv[1]))\n"
                "os.makedirs(os.path.dirname(sys.argv[2]), exist_ok=True)\n"
                "with open(sys.argv[2], 'a') as f:\n    f.write(sys.argv[3] + '\\n')\n")
        kw = {"creationflags": 0x00000008 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
        ch = subprocess.Popen([sys.executable, "-I", "-c", code, str(act["detach"]["sleep"]),
                               os.path.join(os.getcwd(), "late.txt"), "%s_%s" % (ra["arm"], ra["k"])], cwd=st,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        with open(os.path.join(st, "detached.txt"), "a") as f:
            f.write("%d\n" % ch.pid)
    if act.get("foreign"):
        fn = os.path.join(st, "foreign_now")
        with open(fn, "w") as f:
            f.write("fixture foreign load\n")
        time.sleep(float(act["foreign"].get("sleep", 1)))
        os.remove(fn)
    if act.get("burn"):
        # Part 8 item 4 (the driver's busy-core meter): procs child processes of the run that each spin for s seconds;
        # the run waits for them
        code = "import time\nt = time.time() + float(__import__('sys').argv[1])\nwhile time.time() < t:\n    pass\n"
        burners = [subprocess.Popen([sys.executable, "-I", "-c", code, str(act["burn"]["s"])],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                   for _ in range(int(act["burn"].get("procs", 1)))]
        for b_ in burners:
            b_.wait()
    value = act.get("value", "A") + beh.get("suffix", "")
    ins = {}
    for p in a.input:
        with open(p, "rb") as f:
            ins[os.path.basename(p)] = hashlib.sha256(f.read()).hexdigest()
        if act.get("touch_input"):
            with open(p, "ab") as f:
                f.write(b"x")
    fail = None
    nviol = None
    if not a.nokicad:
        board = os.path.join(a.wd, "board.kicad_pcb")
        drc = os.path.join(a.wd, "drc.json")
        calls = [("apply", "python", [kicad_env.KICAD_PY, os.path.join(HERE, "kapply.py"), board, value]),
                 ("drc", "kicad-cli", [kicad_env.KICAD_CLI, "pcb", "drc", "--severity-all", "--format", "json",
                                       "-o", drc, board])]
        ksteps = []
        for step, prog, argv in calls:
            spec = dict(act.get(step) or {})
            if mine:
                spec.update((beh.get("steps") or {}).get(step) or {})
            if step == "apply":
                bt = BOARD % (value, "seg-%d-%d" % (os.getpid(), n))
                if act.get("board_tail"):
                    bt = bt[:-2] + act["board_tail"] + ")\n"      # Part 7 (P6 check N5): more top-level records
                spec.setdefault("write", {board: bt})
            own_to = spec.pop("own_timeout", None)
            tries = 1 + int(beh.get("retries", 0)) + (1 if own_to else 0)
            rec = {"step": step, "tries": []}
            ksteps.append(rec)
            for t in range(1, tries + 1):
                s2 = dict(spec)
                if step == "apply" and t == 1 and os.environ.get("PCBR_TEST_APPLY_SEGV"):
                    s2["rc"] = 11
                if own_to and t > 1:
                    s2.pop("sleep", None)            # the attempt after the code's own time limit
                env = kicad_env.kicad_env()
                env["FAKEQ2_ACT"] = json.dumps(s2)
                if act.get("drop_env"):
                    env.pop("PCBR_Q2_CALLS", None)
                # the start router kicad_step makes (1b94070 kicad_step.py:1253-1275: launch_scope, child_env): the
                # program's env carries the child mark (the call's id; here one per step and try, the same in every
                # run, so no run differs by it) and the Popen is made inside the launch guard's allow() when this
                # process has the guard (sys.pcb_kicad_guard: the box venv's .pth, judge harness/kicad_guard.py); the
                # coordinator 11-18 16:3x (kit D4 with the guard on)
                env["PCBR_KICAD_STEP_CHILD"] = "fakeseg-%s-try%d" % (step, t)
                g_ = getattr(sys, "pcb_kicad_guard", None)
                with (g_.allow() if g_ is not None else contextlib.nullcontext()):
                    p = subprocess.Popen(argv, env=env, **({} if os.name == "nt" else {"start_new_session": True}))
                try:
                    rc = p.wait(timeout=own_to if (own_to and t == 1) else None)
                    rec["tries"].append({"try": t, "timeout": False, "rc": rc})
                except subprocess.TimeoutExpired:
                    # the code's own time limit: the attempt is killed (on Windows the recorder's launcher, whose job
                    # takes the KiCad process with it; on POSIX the attempt's process group)
                    if os.name == "nt":
                        p.kill()
                    else:
                        os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                    rc = None
                    rec["tries"].append({"try": t, "timeout": True, "rc": None})
                    continue
                if not failed(prog, rc, drc):
                    break
            if any(t_["timeout"] for s_ in ksteps for t_ in s_["tries"]):
                # written only when the code's own time limit ended an attempt (so a run without one, a forced
                # run's planted attempt included, writes no such file)
                with open(os.path.join(a.wd, "kstep.json"), "w", encoding="utf-8", newline="\n") as f:
                    json.dump({"steps": ksteps}, f, indent=1)
            if rc is None or failed(prog, rc, drc):
                fail = {"step": step, "kind": "timeout" if rc is None else "kicad", "rc": rc,
                        "error": "%s ended %s" % (step, rc)}
                break
        if fail is None:
            with open(drc, encoding="utf-8") as f:
                try:
                    nviol = len(json.load(f).get("violations") or [])
                except ValueError:
                    nviol = None
    if act.get("extra_file"):
        # Part 7 (P6 check d28 / N19): a file this run writes and the board's other runs do not, in the run dir outside
        # wd and jd (kept, not compared)
        with open(os.path.join(os.getcwd(), act["extra_file"]), "w", encoding="utf-8", newline="\n") as f:
            f.write("written by this run only\n")
    od = {"board": a.board, "seg": a.seg, "value": value, "inputs": ins}
    if os.environ.get("PCBR_HUMAN_REF"):
        od["human_ref"] = os.environ["PCBR_HUMAN_REF"]
    with open(os.path.join(a.wd, "out.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(od, f, indent=1)
    if fail:
        with open(os.path.join(a.wd, "fail.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(fail, f, indent=1)
        return 1
    with open(os.path.join(a.jd, "row.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"value": value, "viol": nviol, "ok": True}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
