"""Unit tests of S0's pass-1 retry (pipeline._run_pass1, PASS1_TRIES; the HT-35 diagnostic's random rc=-11 in
`ingest.py one` / `ref`; coordinator 11-15: rc 75, KiCad's zone fill raised, too: pass 2's rule, ingest._crash_rc).
Pure Python: subprocess.run is replaced by a fake, so no KiCad, ingest or pcbr process starts; run_board runs for real
up to S3, whose fake pcbr fails (rc 2).

  venv python -I test_pass1_retry.py [py dir]

Not covered here: the real hook process (_SEGV_SELF is faked; the box test's segv runs make it for real) and S6 end to
end (run_board stops at S3 with the fake pcbr; S6's KiCad records are checked in test_signoff_kicad.py).
Crash-retry phase A (ruling 6): every rerun of pass 1 and pass 2 now waits kicad_step.RETRY_WAIT_S = 10 s first, so the
cases with a crash take 10 s each (about 4 minutes in all); their seconds are not checked here. JUDGE_MERGED 2
(pipeline.py:276-290, :330-371): pass1_attempts / fill_attempts are written always, one run included; every log entry
of S0 / S0j's KiCad runs names its step; the board's step records (kicad_steps) are new row and pipeline.json fields.
The comparison with the code before (the former --old, which compared with 0c26e02~1, stopped at S3 and dropped the
new keys at every depth: check finding 丙-1) is now test_signoff_kicad.py's case identity_83cada5: 83cada5's
pipeline.py and signoff.py against this branch's, through S3 and the sign-off, with an exact list of what differs."""
import json
import os
import signal
import subprocess
import sys
import tempfile

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="p1test_")
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
sys.path.insert(0, PY)
import pipeline as P  # noqa: E402
import kicad_step  # noqa: E402
kicad_step.USER_CFG_WIN = False   # the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests: test_kicad_step's case user_config runs it on a fake folder; never the user's own

FAIL = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def step(cmd):
    """the ingest sub-command of a call ([kpy, ingest.py, cmd, ...]), "hook" for the test hook, else the pcbr verb"""
    if len(cmd) > 2 and cmd[1] == "-c" and "SIGSEGV" in cmd[2]:
        return "hook"
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


class Fake:
    """subprocess.run stand-in. script: {step: [rc, rc, ...]} (default 0; an exception instance is raised). A step that
    returns 0 writes the outputs its real process writes; one that crashes writes partial files first."""

    def __init__(self, script=None, model=False, human=False):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.calls = []
        self.model = model
        self.human = human   # PCBR_HUMAN_REF=1: `one` on the human board writes human.routes / human_stats.json too
        self.seen = []   # (step, files present before the call)

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):   # codecopy.info's git queries: not a stage
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        if s == "hook":   # what the hook process does, without running it
            for p in cmd[3:]:
                open(p, "w").write("partial")
            return subprocess.CompletedProcess(cmd, -11, stdout="", stderr="")
        q = self.script.get(s)
        r = q.pop(0) if q else (0 if not s.startswith("pcbr") else 2)
        if isinstance(r, BaseException):
            raise r
        if s in ("one", "ref"):
            d = cmd[4]
            self.seen.append((s, sorted(n for n in os.listdir(d) if n in ("model.json", "s0_stats.json"))
                              if os.path.isdir(d) else []))
        if r != 0:
            if r == 75 and s in ("one", "ref"):   # ingest run_one: the fill raised, an earlier board.pcbr moved aside
                for n in ("board.pcbr", "board_neck.pcbr"):
                    if os.path.exists(os.path.join(cmd[4], n)):
                        os.replace(os.path.join(cmd[4], n), os.path.join(cmd[4], n + ".before_fill"))
            if s == "one":   # a crashed pass 1 can leave partial files behind
                open(os.path.join(cmd[4], "s0_stats.json"), "w").write("partial")
            if s == "ref":
                open(os.path.join(cmd[4], "model.json"), "w").write("partial")
            return subprocess.CompletedProcess(cmd, r, stdout="", stderr="ERR-%s" % r)
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            open(os.path.join(cmd[4], "input.kicad_pcb"), "w").write("(kicad_pcb)")
        elif s in ("one", "ref"):
            d = cmd[4]
            os.makedirs(d, exist_ok=True)
            open(os.path.join(d, "board.pcbr"), "w").write("LAYER 0 F.Cu\nLAYER 1 B.Cu\nPAD 1\nPAD 2\n")
            if s == "one":
                open(os.path.join(d, "bare.kicad_pcb"), "w").write("(kicad_pcb)")
                json.dump({"pads": 2}, open(os.path.join(d, "s0_stats.json"), "w"))
            if s == "ref" or self.human:
                open(os.path.join(d, "human.routes"), "w").write("PCBR-ROUTES 1\n")
                json.dump({"vias": 1}, open(os.path.join(d, "human_stats.json"), "w"))
            if self.model:
                json.dump({"m": 1}, open(os.path.join(d, "model.json"), "w"))
            for n in os.listdir(d):   # a fixed mtime: stage signatures (_sig: size, whole-second mtime) repeat; after
                if os.path.isfile(os.path.join(d, n)):   # every attempt's start (4.1e9 = 2099), so the step records'
                    os.utime(os.path.join(d, n), (4.1e9, 4.1e9))   # `report` reads a fresh report as written by it
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


def run(mod, name, fake, env_extra=None, before=None, human_ref=False):
    """mod.run_board on a fresh board dir <TMP>/<name>/boards/b (judge dir <TMP>/<name>/judge/b) with `fake`.
    before: {"wd" or "jd": {file: text}} written there first (a reused dir). human_ref: as under PCBR_HUMAN_REF=1."""
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    orig = os.path.join(TMP, "orig.kicad_pcb")
    if not os.path.exists(orig):
        open(orig, "w").write("(kicad_pcb)")
    for side, files in (before or {}).items():
        d = wd if side == "wd" else os.path.join(root, "judge", "b")
        os.makedirs(d, exist_ok=True)
        for n, text in files.items():
            open(os.path.join(d, n), "w").write(text)
    real_run, real_lock = subprocess.run, mod.kicad_lock
    real_hr, real_ms = mod.HUMAN_REF, mod.MODE_SIG
    saved_env = dict(os.environ)
    os.environ.update(env_extra or {})
    if human_ref:
        os.environ["PCBR_HUMAN_REF"] = "1"
        mod.HUMAN_REF, mod.MODE_SIG = True, ""
    subprocess.run, mod.kicad_lock = fake, _nolock
    try:
        row = mod.run_board(orig, wd, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=1, ingest=P.INGEST)
    finally:
        subprocess.run, mod.kicad_lock = real_run, real_lock
        mod.HUMAN_REF, mod.MODE_SIG = real_hr, real_ms
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8"))  # noqa: E731
    return {"row": row, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "wd": wd,
            "jd": os.path.join(root, "judge", "b"), "steps": [step(c) for c, _ in fake.calls]}


def alone(fn, args, fake):
    """fn(*args) with subprocess.run = fake"""
    real = subprocess.run
    subprocess.run = fake
    try:
        return fn(*args)
    finally:
        subprocess.run = real


# 1. _run_pass1 alone: no crash = the one _run call of before; its one run in meta's pass1_attempts (written always,
# JUDGE_MERGED 2); no "retry" in the log, the entry names its step
f = Fake()
log, meta, env = [], {}, {"A": "1"}
r = alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(TMP, "alone", "in"), os.path.join(TMP, "alone", "out")],
                         120, env, log, meta, "S0"), f)
check("pass1 alone, no crash: one call, rc 0, pass1_attempts S0 = [try 1 rc 0], one log entry (step pass1) without retry",
      len(f.calls) == 1 and r[0] == 0 and list(meta) == ["pass1_attempts"]
      and [(t["try"], t["rc"]) for t in meta["pass1_attempts"]["S0"]] == [(1, 0)]
      and len(log) == 1 and "retry" not in log[0] and log[0].get("step") == "pass1")
# the env: the one given plus kicad_step's mark for its program, PCBR_KICAD_STEP_CHILD (JUDGE_MERGED 2.1; coordinator
# 11-17 12:5x on J's line 34; J's item 44: before, the same env object)
_ce = dict(f.calls[0][1]["env"])
_mark = _ce.pop("PCBR_KICAD_STEP_CHILD", None)
check("pass1 alone, no crash: the call as _run makes it (the env given plus kicad_step's mark, same keywords)",
      _ce == env and isinstance(_mark, str) and len(_mark) == 32 and f.calls[0][1]["timeout"] == 120
      and f.calls[0][1]["capture_output"] is True)
check("PASS1_TRIES == 3", P.PASS1_TRIES == 3)

# 2. run_board, no crash: strip, one, ref, then the fake pcbr (S0h opt, S3 detail); no pass1_attempts
R1 = run(P, "nocrash", Fake())
check("run_board, no crash: steps strip, one, ref, pcbr opt, pcbr detail",
      R1["steps"] == ["strip", "one", "ref", "pcbr opt", "pcbr detail"])
check("run_board, no crash: S0 and S0j ok, pass1_attempts one run each (rc 0), no retry in the log",
      R1["stages"]["S0"]["ok"] and R1["stages"]["S0j"]["ok"]
      and {k: [t["rc"] for t in v] for k, v in R1["pipe"]["pass1_attempts"].items()} == {"S0": [0], "S0j": [0]}
      and not any("retry" in e for e in R1["pipe"]["log"]))

# 3. `one` crashes once: run again, its partial s0_stats.json removed first; S0 ok; recorded
f = Fake({"one": [-11, 0]})
R2 = run(P, "one_crash", f)
check("one crashes once: steps strip, one, one, ref, ...", R2["steps"][:4] == ["strip", "one", "one", "ref"])
check("one crashes once: the rerun starts without the crashed run's s0_stats.json", f.seen[1] == ("one", []))
check("one crashes once: S0 ok, pass1_attempts S0 = rcs [-11, 0]", R2["stages"]["S0"]["ok"] and
      [t["rc"] for t in R2["pipe"]["pass1_attempts"]["S0"]] == [-11, 0])
lg = [e for e in R2["pipe"]["log"] if "retry" in e]
check("one crashes once: the crashed run's log entry says try 1, signal 11, seconds",
      len(lg) == 1 and lg[0]["rc"] == -11 and "S0 pass 1 (S0) try 1 of at most 3 died by signal 11 (rc=-11) after" in lg[0]["retry"])

# 4. `ref` crashes twice (board with custom rules: model.json): model.json removed before each rerun; S0j ok
f = Fake({"ref": [-11, -11, 0]}, model=True)
R3 = run(P, "ref_crash", f)
check("ref crashes twice: three ref runs, then the judge fill", R3["steps"][:7] == ["strip", "one", "fill", "ref", "ref", "ref", "fill"])
check("ref crashes twice: every ref run starts without model.json (removed before the first, and before each rerun)",
      [x for x in f.seen if x[0] == "ref"] == [("ref", [])] * 3)
check("ref crashes twice: S0j ok, pass1_attempts S0j rcs [-11, -11, 0]",
      R3["stages"]["S0j"]["ok"] and [t["rc"] for t in R3["pipe"]["pass1_attempts"]["S0j"]] == [-11, -11, 0])

# 5. `one` crashes three times: S0 fails as before, with the rc
R4 = run(P, "one_3", Fake({"one": [-11, -11, -11]}))
check("one crashes 3 times: three runs, S0 failed, row error 'ingest failed rc=-11'",
      R4["steps"].count("one") == 3 and not R4["stages"]["S0"]["ok"] and R4["row"]["error"].startswith("ingest failed rc=-11"))

# 6. rc 75 (ingest.FILL_FAILED_RC, KiCad's zone fill raised) runs again as in pass 2 (coordinator 11-15), within the
# same bound; our own timeout ends the retries; pass 1 retries exactly the rcs pass 2 (_run_fill) retries
import ingest as ING  # noqa: E402
check("ingest.FILL_FAILED_RC == 75 and ingest._crash_rc counts it", ING.FILL_FAILED_RC == 75 and ING._crash_rc(75))
f = Fake({"one": [75, 0]})
R6 = run(P, "one_rc75", f)
check("one rc 75 once: steps strip, one, one, ref, pcbr opt, pcbr detail",
      R6["steps"] == ["strip", "one", "one", "ref", "pcbr opt", "pcbr detail"])
check("one rc 75 once: the rerun starts without the failed run's s0_stats.json", f.seen[1] == ("one", []))
check("one rc 75 once: S0 ok, pass1_attempts S0 = tries 1, 2 with rcs 75, 0", R6["stages"]["S0"]["ok"] and
      [(t["try"], t["rc"]) for t in R6["pipe"]["pass1_attempts"]["S0"]] == [(1, 75), (2, 0)])
lg = [e for e in R6["pipe"]["log"] if "retry" in e]
check("one rc 75 once: the failed run's log entry says try 1, the zone fill, rc 75, seconds",
      len(lg) == 1 and lg[0]["rc"] == 75
      and "S0 pass 1 (S0) try 1 of at most 3 failed: KiCad's zone fill raised (rc=75) after" in lg[0]["retry"])
R7 = run(P, "one_rc75_3", Fake({"one": [75, 75, 75]}))
check("one rc 75 three times: three runs, two retry entries, S0 failed, row error 'ingest failed rc=75'",
      R7["steps"].count("one") == 3 and sum("retry" in e for e in R7["pipe"]["log"]) == 2
      and not R7["stages"]["S0"]["ok"] and R7["row"]["error"].startswith("ingest failed rc=75")
      and [t["rc"] for t in R7["pipe"]["pass1_attempts"]["S0"]] == [75, 75, 75])
# M52 (owner 17:46, U_TEXTS 9-a; fixture first 11-16 22:2x): S0's steps and strip take JUDGE_MERGED 2.4's rule,
# every cause is run again, at most 3 starts. Before: rc 1 and our own timeout were not run again (S0's own rule)
R8 = run(P, "one_rc75_rc1", Fake({"one": [75, 1]}))
lg8 = [e["retry"] for e in R8["pipe"]["log"] if "retry" in e]
check("M52: one rc 75 then rc 1 then 0: three runs (rc 1 is run again), S0 ok, rcs [75, 1, 0], two retry entries",
      R8["steps"][:5] == ["strip", "one", "one", "one", "ref"] and R8["stages"]["S0"]["ok"]
      and [t["rc"] for t in R8["pipe"]["pass1_attempts"]["S0"]] == [75, 1, 0] and len(lg8) == 2
      and "S0 pass 1 (S0) try 2 of at most 3 failed with exit status 1 (rc=1) after" in lg8[1])
R8b = run(P, "one_rc1_3", Fake({"one": [1, 1, 1]}))
check("M52: one rc 1 three times: three runs, S0 failed with rc=1, fail names pass1, exit, 3 tries",
      R8b["steps"] == ["strip", "one", "one", "one"] and R8b["row"]["error"].startswith("ingest failed rc=1")
      and R8b["row"]["fail"] == {"process": "kicad-python", "where": "S0", "step": "pass1", "rcs": [1, 1, 1],
                                 "cause": "exit", "tries": 3})
f = Fake({"ref": [75, 0]}, model=True)
R9 = run(P, "ref_rc75", f)
check("ref rc 75 once (custom rules): ref, ref, then the judge fill; S0j ok, pass1_attempts S0j rcs [75, 0]",
      R9["steps"][:6] == ["strip", "one", "fill", "ref", "ref", "fill"] and R9["stages"]["S0j"]["ok"]
      and [t["rc"] for t in R9["pipe"]["pass1_attempts"]["S0j"]] == [75, 0])
check("ref rc 75 once: both ref runs start without model.json", [x for x in f.seen if x[0] == "ref"] == [("ref", [])] * 2)
lg = [e for e in R9["pipe"]["log"] if "retry" in e]
check("ref rc 75 once: log 'S0 pass 1 (S0j) try 1 of at most 3 failed: KiCad's zone fill raised (rc=75) after'",
      len(lg) == 1 and "S0 pass 1 (S0j) try 1 of at most 3 failed: KiCad's zone fill raised (rc=75) after" in lg[0]["retry"])
R10 = run(P, "one_mixed", Fake({"one": [-11, 75, 0]}))
check("one rc -11, 75, 0: one bound for both kinds, three runs, S0 ok, rcs [-11, 75, 0]",
      R10["steps"].count("one") == 3 and R10["stages"]["S0"]["ok"]
      and [t["rc"] for t in R10["pipe"]["pass1_attempts"]["S0"]] == [-11, 75, 0])
R11 = run(P, "one_crash_timeout", Fake({"one": [-11, subprocess.TimeoutExpired("x", 1)]}))
lg11 = [e["retry"] for e in R11["pipe"]["log"] if "retry" in e]
check("M52: one rc -11, then our own timeout, then 0: three runs (a timeout is run again), S0 ok, rcs [-11, -9, 0]",
      R11["steps"][:5] == ["strip", "one", "one", "one", "ref"] and R11["stages"]["S0"]["ok"]
      and [t["rc"] for t in R11["pipe"]["pass1_attempts"]["S0"]] == [-11, -9, 0] and len(lg11) == 2
      and "S0 pass 1 (S0) try 2 of at most 3 was ended by our time limit (rc=-9) after" in lg11[1])
R11b = run(P, "one_timeout_3", Fake({"one": [subprocess.TimeoutExpired("x", 1)] * 3}))
check("M52: one timed out three times: three runs, S0 failed rc=-9, fail cause timeout, 3 tries",
      R11b["steps"] == ["strip", "one", "one", "one"] and R11b["row"]["error"].startswith("ingest failed rc=-9")
      and R11b["row"]["fail"]["cause"] == "timeout" and R11b["row"]["fail"]["tries"] == 3)
R12 = run(P, "one_winfault", Fake({"one": [0xC0000005, 0]}))
lg = [e for e in R12["pipe"]["log"] if "retry" in e]
check("one Windows fault 0xC0000005, then 0: run again (pass 2's rule), S0 ok, the log names the fault",
      R12["steps"].count("one") == 2 and R12["stages"]["S0"]["ok"] and len(lg) == 1
      and "S0 pass 1 (S0) try 1 of at most 3 died by Windows fault 0xC0000005 (rc=3221225477) after" in lg[0]["retry"])
par = []
for rc_ in (-11, -9, -6, 1, 2, 74, 75, 76, 255, 0xC0000005, 0xC0000409):
    d_ = os.path.join(TMP, "parity", str(rc_))
    os.makedirs(d_)
    f1, f2 = Fake({"one": [rc_, 0]}), Fake({"fill": [rc_, 0]})
    alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(d_, "in"), d_], 120, {}, [], {}, "S0"), f1)
    alone(P._run_fill, ("ingest.py", d_, 120, {}, [], {}, "S0"), f2)
    par.append((rc_, len(f1.calls), len(f2.calls), ING._crash_rc(rc_)))
check("M52: pass 1 and pass 2 (_run_fill) run again on every failing rc (rc run again: pass 1 %s, pass 2 %s)"
      % ([x[0] for x in par if x[1] == 2], [x[0] for x in par if x[2] == 2]),
      all(n1 == 2 and n2 == 2 for _, n1, n2, c in par))

# 6b. a reused dir: the earlier board.pcbr that an rc 75 moved aside (board.pcbr.before_fill) is removed once the retry
# ended rc 0, in the wd (S0) and the jd (S0j); one that was there before the stage stays; without a crash nothing
# changes (the stale copy stays as it was)
OLDB = "LAYER 0 F.Cu\nPAD 9\n"
R13 = run(P, "reused_rc75", Fake({"one": [75, 0], "ref": [75, 0]}), before={"wd": {"board.pcbr": OLDB}, "jd": {"board.pcbr": OLDB}})
bf = lambda d: sorted(n for n in os.listdir(d) if n.endswith(".before_fill"))  # noqa: E731
check("reused dir, one and ref rc 75 then 0: S0 / S0j ok, no *.before_fill left in wd or jd, board.pcbr the rerun's",
      R13["stages"]["S0"]["ok"] and R13["stages"]["S0j"]["ok"] and bf(R13["wd"]) == [] and bf(R13["jd"]) == []
      and open(os.path.join(R13["wd"], "board.pcbr")).read() != OLDB and open(os.path.join(R13["jd"], "board.pcbr")).read() != OLDB)
R14 = run(P, "reused_stale_rc75", Fake({"one": [75, 0]}), before={"wd": {"board.pcbr": OLDB, "board.pcbr.before_fill": "STALE"}})
check("reused dir with a board.pcbr.before_fill from before the stage: it stays after a recovered rc 75",
      R14["stages"]["S0"]["ok"] and bf(R14["wd"]) == ["board.pcbr.before_fill"])
R15 = run(P, "reused_stale_ok", Fake(), before={"wd": {"board.pcbr": OLDB, "board.pcbr.before_fill": "STALE"}})
check("reused dir, no crash: the stale board.pcbr.before_fill stays, unchanged",
      R15["stages"]["S0"]["ok"] and open(os.path.join(R15["wd"], "board.pcbr.before_fill")).read() == "STALE")

# 6c. PCBR_HUMAN_REF=1: `one` on the human board, no strip and no S0j; clean=() (that path clears nothing before
# pass 1, so the retry clears nothing either)
try:
    f = Fake({"one": [-11, 0]}, human=True)
    R16 = run(P, "human_ref", f, human_ref=True)
    check("HUMAN_REF, one crashes once: steps one, one, then no strip / ref; S0 ok; pass1_attempts S0 rcs [-11, 0]",
          R16["steps"][:2] == ["one", "one"] and "strip" not in R16["steps"] and "ref" not in R16["steps"]
          and R16["stages"]["S0"]["ok"] and [t["rc"] for t in R16["pipe"]["pass1_attempts"]["S0"]] == [-11, 0])
    check("HUMAN_REF: the rerun finds the crashed run's s0_stats.json (clean=(): nothing removed)",
          f.seen[1] == ("one", ["s0_stats.json"]))
except Exception as ex:  # noqa: BLE001
    check("HUMAN_REF run: raised %r" % (ex,), False)

# 7. M52 (fixture first 11-16 22:2x): strip, rc 1 and our own timeout are run again too (before: not retried);
# SIGKILL (-9 without "timeout") as before
OK_REST = ["ref", "pcbr opt", "pcbr detail"]
for nm, sc, want in (("strip_crash", {"strip": [-11]}, ["strip", "strip", "one"] + OK_REST),
                     ("strip_rc75", {"strip": [75]}, ["strip", "strip", "one"] + OK_REST),
                     ("one_rc1", {"one": [1]}, ["strip", "one", "one"] + OK_REST),
                     ("one_timeout", {"one": [subprocess.TimeoutExpired("x", 1)]}, ["strip", "one", "one"] + OK_REST),
                     ("one_kill9", {"one": [-9, 0]}, ["strip", "one", "one"] + OK_REST)):
    Rx = run(P, nm, Fake(sc))
    check("%s: steps %s" % (nm, want), Rx["steps"] == want)
    if nm == "strip_crash":
        check("M52: strip crashes once: its record strip (S0) rcs [-11, 0], the failed attempt waited 10 s",
              [(x["step"], [t["rc"] for t in x["tries"]]) for x in Rx["row"]["kicad_steps"]][0] == ("strip", [-11, 0])
              and Rx["row"]["kicad_steps"][0]["tries"][0].get("after", {}).get("wait_s") == 10)
R17 = run(P, "strip_3", Fake({"strip": [-11, -11, -11]}))
check("M52: strip crashes three times: three strip runs, S0 failed, fail names strip, signal, 3 tries",
      R17["steps"] == ["strip", "strip", "strip"] and not R17["stages"]["S0"]["ok"]
      and R17["row"]["fail"] == {"process": "kicad-python", "where": "S0", "step": "strip", "rcs": [-11, -11, -11],
                                 "cause": "signal", "tries": 3})

# 8. the test hook: unset = nothing; set = the first pass-1 run of S0 and of S0j each replaced once by the crash
# process, the child env without the hook variable, markers written, the clean files hit and removed
check("hook unset: _test_pass1_segv returns None", P._test_pass1_segv("S0", ()) is None)
os.environ[P.TEST_PASS1_SEGV_ENV] = ""
check("hook empty: returns None", P._test_pass1_segv("S0", ()) is None)
os.environ.pop(P.TEST_PASS1_SEGV_ENV)
pre = os.path.join(TMP, "segv")
f = Fake(model=True)
R5 = run(P, "hook", f, {P.TEST_PASS1_SEGV_ENV: pre})
check("hook set: steps strip, hook, one, fill, hook, ref, fill",
      R5["steps"][:7] == ["strip", "hook", "one", "fill", "hook", "ref", "fill"])
check("hook set: markers <prefix>.S0 and <prefix>.S0j", os.path.exists(pre + ".S0") and os.path.exists(pre + ".S0j"))
check("hook set: the hook process got the clean files (S0: model.json, s0_stats.json; S0j: model.json)",
      [os.path.basename(x) for x in f.calls[1][0][3:]] == ["model.json", "s0_stats.json"]
      and [os.path.basename(x) for x in f.calls[4][0][3:]] == ["model.json"])
check("hook set: the real one / ref ran without the partial files", f.seen[0] == ("one", []) and f.seen[1] == ("ref", []))
check("hook set: no child got the hook variable",
      all(P.TEST_PASS1_SEGV_ENV not in kw["env"] for c, kw in f.calls if step(c) in ("one", "ref", "hook")))
check("hook set: pass1_attempts S0 and S0j = rcs [-11, 0], S0 / S0j ok",
      {k: [t["rc"] for t in v] for k, v in R5["pipe"]["pass1_attempts"].items()} == {"S0": [-11, 0], "S0j": [-11, 0]}
      and R5["stages"]["S0"]["ok"] and R5["stages"]["S0j"]["ok"])
src = open(P.__file__, encoding="utf-8").read()
check("hook: called in _run_pass1 only, on the first try", src.count("_test_pass1_segv(key, clean) if k == 1 else None") == 1
      and src.count("_test_pass1_segv(") == 2)

# 9. (crash-retry phase A, JUDGE_MERGED 2) the apply_* records are gone; the board's KiCad step records (S0's strip and
# pass1, S0j's ref, in start order) are in the row and pipeline.json, also on a failure row; the crashed pass 1's record
# shows both runs. The rows' kicad fields at S6, the failure rows' `fail`, the repair-loop failure row (ruling 5) and
# S0's 10 s wait (ruling 6) are checked in test_signoff_kicad.py.
st_ = lambda R: [(x["step"], x["where"], [t["rc"] for t in x["tries"]]) for x in R["row"]["kicad_steps"]]  # noqa: E731
check("records, no crash: row kicad_steps strip / pass1 (S0), ref (S0j), each one run rc 0; pipeline.json the same",
      st_(R1) == [("strip", "S0", [0]), ("pass1", "S0", [0]), ("ref", "S0j", [0])]
      and R1["pipe"]["kicad_steps"] == R1["row"]["kicad_steps"])
check("records, no crash: every record ok, each attempt's report written by it",
      all(x["ok"] and all(t["report"] for t in x["tries"]) for x in R1["row"]["kicad_steps"]))
check("records, one crashes once: the pass1 record has rcs [-11, 0], kicad_retried true",
      st_(R2)[1] == ("pass1", "S0", [-11, 0]) and R2["row"]["kicad_retried"] is True)
check("records, one crashes 3 times: failure row with kicad_steps (strip, pass1 x3) and fail naming pass1, signal",
      st_(R4) == [("strip", "S0", [0]), ("pass1", "S0", [-11, -11, -11])]
      and R4["row"]["fail"] == {"process": "kicad-python", "where": "S0", "step": "pass1", "rcs": [-11, -11, -11],
                                "cause": "signal", "tries": 3})
check("no apply_* record and no old helper name left in pipeline.py",
      not any(n in src for n in ("_apply_retried", "_note_apply", "_note_kicad", "apply_attempts", "apply_rcs", "apply_tries")))

print("temp files (small, left in place): %s" % TMP)
print("FAILED: %s" % FAIL if FAIL else "all ok")
sys.exit(1 if FAIL else 0)
