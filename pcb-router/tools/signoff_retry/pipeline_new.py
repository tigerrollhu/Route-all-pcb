"""Per-board orchestrator S0 -> S6 (ARCH §1.1, §5.1). Owner: D.

  venv python pipeline.py <orig.kicad_pcb> <workdir> [--id ID] [--pcbr EXE] [--threads N]
                          [--from-stage S0|S3|S5|S6] [--ref-cache DIR] [--ref-from DIR] [--force]

Stages (M1): S0 ingest (A: py\\ingest.py under KiCad python; writes board.pcbr, human.routes,
human_stats.json, bare.kicad_pcb), S0h human trim (`pcbr opt` on human.routes: the like-for-like WL
of criterion 3), S3 detail (C: `pcbr detail`), S5 opt (D: `pcbr opt`), S6 sign-off (D: signoff.py).
S1, S2, S4 are not part of M1.

Leak-free by default (coordinator 11-14, HUMAN_REF below): no routing decision of S5 or of this file reads
the human board's numbers; PCBR_HUMAN_REF=1 restores the old behaviour, for measurement only. S0 is A's
guarded S0 (ingest.py 9940c9c): `strip` the human board into <wd>\\input, `one` on the stripped input (+
`fill`); the judge side S0j (`ref`: human.routes, human_stats.json, the judge's board.pcbr) and S0h write to
ingest.judge_dir_for(wd) (<root>\\judge\\<id> for <root>\\boards\\<id>), which signoff reads; every router
process (S3, S5, the repair loop) passes ingest.check_router_call first, with judge-side variables dropped
from its environment. h_retry (reads the human's numbers) runs only under PCBR_HUMAN_REF=1.

Vias forbidden where the human has none (ARCH §4.3; PCBR_HUMAN_REF=1 only, A's S0): S0 writes vcap 0 on
such boards; when S3 leaves nets open, those nets get vcap -1 in board_v.pcbr and S3 is re-run once
(criterion 1 ranks above criterion 3).

Resume: every stage records a signature (pcbr.exe and input files: size + mtime) in stages.json and
is skipped when the signature is unchanged and its outputs exist; --from-stage forces that stage and
all later ones; --force re-runs everything. row.json is the S6 result (harness\\evaluate.py fields +
criterion extras); pipeline.json holds stage times, exit codes and the RESULT lines.

Importable: run_board(orig, workdir, **opts) -> row dict (for py\\bench.py).

M2 additions:
- stage limits by board size: multilayer boards and two-layer boards above LARGE_2L_PADS pads get
  LIMITS_M (<= 10 min per board in total, PW-M); on two-layer boards S5 gets what S3 left of the
  60 s (15..30 s), on the others, when S3 left nets open, what is left of the 600 s after S6's
  reserve; --limits S3=300,S5=90 overrides single stages;
- S1 subset (py\\plan_nets.py, PCBR_HUMAN_REF=1 only): classes and their rules, budgets, and the via
  price adapted to the S3 result (ARCH §4.3), passed to S5 as PCBR_LAMBDA_NM; plan.json in the work dir
  (leak-free: PCBR_LAMBDA_NM = LAMBDA_FREE_MM);
- S6 repair loop (ARCH §1.1, at most 3 loops): when sign-off finds open nets or DRC errors of our copper
  (HUMAN_REF: excess DRC errors over the human board), the nets named by KiCad (unconnected items, items
  of those errors) are handed back to
  `pcbr opt` (copper of DRC nets removed, open nets keep theirs) and signed off again; the best
  result is kept; the loop time counts in the board time;
- every KiCad step (S0 ingest, S6) holds a cross-process lock (PCBR_KICAD_LOCK, default
  runs\\.kicad_lock_D) so parallel boards never run two KiCad processes at once;
- `pipeline.py batch <boards.json> <run_root> --jobs J --threads T [...]`: J boards at a time
  (J x T <= 16 threads), rows.jsonl / TABLE.md / CENSUS.md through py\\bench.py's functions;
  with --redo --from-stage S5 it re-runs S5/S6 on existing work dirs and keeps their S0-S3.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(ROUTER), "harness")
sys.path.insert(0, HERE)
sys.path.insert(0, HARNESS)
import plat  # noqa: E402  (Windows / Linux layer, G)

PCBR_DEFAULT = os.path.join(ROUTER, "rs", "target", "release", "pcbr" + plat.EXE)
INGEST = os.path.join(HERE, "ingest.py")
FR_RUNS = plat.data("runs", "fr_pcbworld")
STAGES = ["S0", "S0j", "S0h", "S3", "S5", "S6"]   # S0j: judge side of the leak-free S0 (ingest.py ref)

# wall-clock limits per stage (s); M1 target is <= 60 s per board end to end
LIMITS = {"S0": 120, "S0h": 30, "S3": 40, "S5": 15, "S6": 180}
# multilayer boards (PW-M: 106-1656 pads, 4-8 layers) and two-layer boards above LARGE_2L_PADS pads,
# M2 target <= 10 min per board end to end: S0 well below its limit; S3 detail gets 0.75 x 330 s;
# S5 96 s, or what is left of the 600 s minus S6_RESERVE when S3 left nets open; S6 one sign-off
# plus up to three repair loops inside what is left of the 600 s
LARGE_2L_PADS = 600
LIMITS_M = {"S0": 300, "S0h": 60, "S3": 330, "S5": 120, "S6": 300}
# S6 repair loops run while the board's time is below this (s); on two-layer boards completion
# (criterion 1) is worth passing the soft 60 s M1 target, so their loop may run to 120 s
BOARD_BUDGET = {"small": 120.0, "medium": 600.0}
S6_RESERVE = 90.0
# S5 runs on a work clock (opt/topo.rs), and its limits come from deterministic quantities only, so a
# board gets the same S5 budget, hence the same routes, on any machine and load. The board's
# deterministic clock (t_det) counts S0 and S6 at these nominal seconds, S3 and S5 at their work-clock
# seconds (STAT seconds_work) / WORK_PER_REF_S. The wall time (t_board, criterion 5) is still what the
# row reports.
S0_NOM = {"small": 1.5, "medium": 3.0}
S6_NOM = {"small": 3.0, "medium": 30.0}
S5_BACKSTOP = 4.0   # opt/topo.rs WALL_BACKSTOP: S5's wall backstop as a multiple of its --time-limit
# S3's wall backstop as a failure detector (design\REVIEW_BACKSTOP.md step 2, director-approved 11-15): detail.rs's
# WALL_BACKSTOP is 4.0 (C; PCBR_BACKSTOP=x overrides it there and here), and pipeline's kill of a `pcbr detail` run
# is `2 * S3_BACKSTOP * tl + 60` with tl its --time-limit (lim["S3"] * 0.75): medium 2040 s, small 300 s. The factor
# 2 is the tail after the deadline (H02: work at 1.76 x the limit). A run that hit a backstop (STAT backstop 1, S2's
# included) is flagged in the row (s3_backstop / s5_backstop), and G's tables count such a row as failed.
S3_BACKSTOP = float(os.environ.get("PCBR_BACKSTOP", "4.0"))
HT_TIMEOUT = 3600   # REVIEW_BACKSTOP step 2: batch timeout of a set with hard-tier boards (criterion 5's hour)
PW_TIMEOUT = 900    # PW sets keep theirs


def _s3_kill(tl):
    """pipeline's wall kill of a `pcbr detail` run with --time-limit `tl` (REVIEW_BACKSTOP.md step 2)."""
    return 2 * S3_BACKSTOP * tl + 60


def _backstop(routes_path):
    """1 when the run that wrote `routes_path` ended on its wall backstop (STAT backstop 1), else 0."""
    return 1 if (_stat_f(routes_path, "backstop", 0) or 0) >= 1 else 0
# Work-clock seconds per reference second, by tier and stage. The budgets of this file (LIMITS, the small
# tier's S5 formula, BOARD_BUDGET, S6_RESERVE) are seconds of the machine the counted tables run on (the
# box). S3's clock (C 7034e77) and S5's are calibrated on the PC: on the box a two-layer board's S5 does
# 1.85 work-s per wall second (PW-679 at 19d8e4c, p50; p95 2.51) and its S3 1.80 (max 2.16). Budgets
# passed straight as work-s gave the box's S5 about half its wall-clock time, and 6 boards lost all four
# against 7034e77 (results\M2\s5_workclock\NOTES.md). So S5 and the repair loop get REF x their budget as
# work-s, and t_det counts a stage's work-s / REF. Medium boards: the work clock runs at 0.6-1.7 per box
# second there (PW-M), no board lost against 7034e77, and a scale above 1 would push the slow ones past
# the batch timeout: 1.0.
WORK_PER_REF_S = {"small": {"S3": float(os.environ.get("PCBR_K3_SMALL", "2.2")), "S5": float(os.environ.get("PCBR_K5_SMALL", "2.6"))},
                  "medium": {"S3": 1.0, "S5": 1.0}}
# the S6 repair loop runs only when KiCad's unconnected count is at most this (a loop finishes a handful of
# nets; hundreds of open connections are S3's to solve); PCBR_REPAIR_MAX_UNC for measurements
REPAIR_MAX_UNC = int(os.environ.get("PCBR_REPAIR_MAX_UNC", "40"))
# Adaptive S3 (PCBR_S3_ADAPT=1; off by default): when S3 stops on its work clock with nets open
# (OPEN <net> time), it runs again from scratch at S3_STEPS x the base --time-limit while the open connections
# still fall and its result still has time-limited opens, up to S3_CAP_REF reference seconds of S3 in all; a
# rerun is kept only with fewer open connections. Boards whose S3 ends without a time-limited open never
# rerun. Small tier only: 30 -> 120 -> 240 work-s, 177 ref-s in all with the base run (box about 3 min, PC
# about 6.5 min of S3); the medium tier's S3 and S5 already fill its 10 minutes. C (11-14): on 18 two-layer
# boards at 19d8e4c with KEEP, 30 -> 120 work-s took open nets 330 -> 48, complete boards 1 -> 8. Box (G,
# pw679_2327794pd_adapt24, against run 1 = 2327794 + f3ddf87): the 24 boards with a kept rerun go 8 -> 15 all
# four (+0483 0587 0623 0639 0642 0648 0651, none lost); PC times of the slowest: 0582 380 s, 0642 346 s, 0630
# 322 s, 0576 307 s.
S3_ADAPT = os.environ.get("PCBR_S3_ADAPT", "0") != "0"   # default off (coordinator 11-14: per-board keep-the-better is Fable's call)
S3_STEPS = (4.0, 8.0)
S3_CAP_REF = {"small": 200.0, "medium": 0.0}
# Leak-free by default (coordinator 11-14): no stopping, keep or limit rule of S5 or of this file's glue reads the human
# board's numbers (human_stats.json, human_trim.routes, the judge's ref_stats, excess over the human, all4 / C2 / C3).
# - S5 gets no PCBR_TARGETS: its end-game keeps a move only if our own WL + lambda_v * V drops (opt/endgame.rs
#   `Targets::own`), and stops on its work budget or when no move improves.
# - S5's via price is LAMBDA_FREE_MM on every board (passed as PCBR_LAMBDA_NM unless the caller set it), not
#   plan_nets' lambda (its lambda_0 and its adaptation are the human's WL_h / V_h and targets).
# - The small tier's S5 cap is S5_CAP_SMALL on every board (the 45 s branch read the human's via count).
# - The S6 repair loop picks nets by our own violations (KiCad errors holding a track / arc / via of ours, absolute
#   counts) and our open connections, and keeps a loop's result only if it is better in (our open connections, our
#   routing DRC errors, WL + lambda_v * vias); the judge's verdict is never read.
# PCBR_HUMAN_REF=1 restores the old behaviour, for measurement only; the same switch is read by S0 (A), S3 (C), pairs
# (B) and opt (opt/mod.rs human_ref). Stage signatures carry MODE_SIG, so a work dir of one mode is never resumed in
# the other.
HUMAN_REF = os.environ.get("PCBR_HUMAN_REF", "").strip() == "1"
MODE_SIG = "" if HUMAN_REF else "|L0"
# ---- interim, leak-free baseline (coordinator 11-14): fixed, board-independent values; the real replacements come
# from the merged Fable direction. opt/mod.rs LAMBDA_FREE_NM is the same 50 mm for `pcbr opt` run on its own; C's S3
# uses 50 mm too.
LAMBDA_FREE_MM = 50.0   # S5 via price and the repair loop's WL + lambda_v * vias, mm per via
S5_CAP_SMALL = 30.0     # small-tier S5 cap, reference seconds (S5 limit = min(cap, max(15, 52 - t_det)) as before)
KICAD_LOCK = os.environ.get("PCBR_KICAD_LOCK", plat.data("runs", ".kicad_lock_D"))


# time this process spent waiting for the KiCad lock (s); not part of a board's time (criterion 5) nor of
# its batch timeout: run_board writes it to <wd>\lock_wait.json for the batch runner as it grows
LOCK_WAIT = {"s": 0.0, "path": None}


class kicad_lock:
    """Cross-process mutex (plat.lock_nb: msvcrt byte lock on Windows, flock on Linux): one KiCad
    process at a time from this agent, whatever number of boards run in parallel. The wait is
    added to LOCK_WAIT."""

    def __init__(self, path=KICAD_LOCK):
        self.path = path
        self.f = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a+b")
        t0 = time.time()
        last = t0
        while True:
            try:
                plat.lock_nb(self.f)
                self.waited = time.time() - t0
                LOCK_WAIT["s"] += self.waited
                if LOCK_WAIT["path"]:
                    try:
                        with open(LOCK_WAIT["path"], "w", encoding="utf-8") as f:
                            json.dump({"lock_wait_s": round(LOCK_WAIT["s"], 2), "t": time.time()}, f)
                    except OSError:
                        pass
                return self
            except OSError:
                time.sleep(0.2)
                if LOCK_WAIT["path"] and time.time() - last > 2:
                    last = time.time()
                    # keep the batch runner informed while waiting (it extends the board's timeout by it)
                    try:
                        with open(LOCK_WAIT["path"], "w", encoding="utf-8") as f:
                            json.dump({"lock_wait_s": round(LOCK_WAIT["s"] + time.time() - t0, 2), "t": time.time()}, f)
                    except OSError:
                        pass

    def __exit__(self, *exc):
        try:
            plat.unlock(self.f)
        finally:
            self.f.close()
        return False


def _count_pads(board_file):
    """(pads, copper layers) of a board.pcbr."""
    n, nl = 0, 0
    try:
        with open(board_file, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("PAD "):
                    n += 1
                elif line.startswith("LAYER "):
                    nl += 1
    except OSError:
        pass
    return n, nl


def _env_kicad():
    from kicad_env import kicad_env
    return kicad_env()


def _env_rust():
    env = dict(os.environ)
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    return _drop_judge_env(env)


def _drop_judge_env(env):
    """Leak-free: no judge-side variable reaches a router process (ingest.JUDGE_ENV / JUDGE_ENV_WORDS, the names A's
    check_router_call and `ingest.py one` reject), e.g. PCBR_TARGETS or bench's PCBR_JUDGE_EXTRAS."""
    if not HUMAN_REF:
        import ingest
        for k in list(env):
            ku = k.upper()
            if ku in ingest.JUDGE_ENV or (any(w in ku for w in ingest.JUDGE_ENV_WORDS) and ku not in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN")):
                del env[k]
    return env


def _guard(cmd, env, wd):
    """A's structural leak guard (ingest.check_router_call, 063864e) on a router subprocess: LeakError when its argv
    or env names a .kicad_pcb other than the stripped input, a judge file or directory, or a judge variable.
    Skipped under PCBR_HUMAN_REF=1."""
    if HUMAN_REF:
        return
    import ingest
    ingest.check_router_call(cmd[1:], env, own=[os.path.join(wd, ingest.STRIP_STEM, ingest.STRIP_STEM + ".kicad_pcb")])


def _run_router(cmd, timeout, env, log, wd):
    """_run for a router process (S3, S5, the S6 repair loop), behind the leak guard."""
    _guard(cmd, env, wd)
    return _run(cmd, timeout, env, log)


def _sig(paths):
    h = hashlib.sha1()
    for p in paths:
        try:
            s = os.stat(p)
            h.update(("%s|%d|%d;" % (os.path.basename(p), s.st_size, int(s.st_mtime))).encode())
        except OSError:
            h.update(("%s|missing;" % os.path.basename(p)).encode())
    return h.hexdigest()[:16]


def _run_fill(ingest, d, timeout, env, log, meta, key):
    """`ingest.py fill d` with A's bounded retry (ingest._fill_pass, c223795): a crashed KiCad fill (ingest._crash_rc:
    a signal or a Windows fault; G: rc=-11 on 2 of 95 box runs) runs again, at most ingest.FILL_TRIES runs in all,
    each in `log`, the attempts in meta["fill_attempts"][key]. An ordinary error exit and our own timeout are not
    retried. The fill reads model.json / bare.kicad_pcb, which it does not change, so a rerun in the same dir is safe."""
    import ingest as ingest_mod
    dt, tries = 0.0, []
    for k in range(ingest_mod.FILL_TRIES):
        rc, out, err, dt_ = _run([_kicad_py(), ingest, "fill", d], timeout, env, log)
        dt += dt_
        tries.append({"rc": rc, "s": round(dt_, 3)})
        if rc == 0 or err == "timeout" or not ingest_mod._crash_rc(rc):
            break
    if len(tries) > 1:
        meta.setdefault("fill_attempts", {})[key] = tries
    return rc, out, err, dt


PASS1_TRIES = 3  # director 11-15 (judge cb5d7f9): KiCad 9.0.8 also dies by a signal (rc=-11) at random in S0's pass 1
# (`ingest.py one` / `ref`, the zone fill of a board without custom rules; HT-35 diagnostic: H14 `one`, H11 / H15 / H27
# `ref`), which ran once. Coordinator 11-15: the same rule as S0's fill pass 2 (_run_fill above, ingest.FILL_TRIES): a
# run is retried when ingest._crash_rc(rc) holds (killed by a signal, rc < 0; KiCad's zone fill raised,
# ingest.FILL_FAILED_RC 75; a Windows fault, 0xC0000000 and up), at most PASS1_TRIES runs in all. Not retried: our own
# timeout (_run's rc -9 with err "timeout"; a timeout is not a crash), `strip` (S0's step before pass 1, a plain _run),
# and ingest.py's own pass 1 inside `full` / `batch` (ingest_router / ingest_side; not on the pipeline's path). The
# sign-off apply (signoff.APPLY_TRIES, signoff._kpy_apply) keeps its own rule: rc < 0 only.
TEST_PASS1_SEGV_ENV = "PCBR_TEST_PASS1_SEGV"
_SEGV_SELF = ("import os, signal, sys\n"
              "try:\n"
              "    import resource\n"
              "    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"
              "except Exception:\n"
              "    pass\n"
              "for p in sys.argv[1:]:\n"
              "    open(p, 'w').write('partial')\n"
              "os.kill(os.getpid(), signal.SIGSEGV)\n")


def _test_pass1_segv(key, clean):
    """Test hook of the pass-1 retry (judge repo tools/signoff_retry; nothing else sets it). With
    PCBR_TEST_PASS1_SEGV=<marker prefix> set and no file <prefix>.<key>, the first pass-1 run of stage `key` writes that
    marker and is replaced by a python process that writes "partial" into the `clean` files and kills itself with
    SIGSEGV, as a KiCad crash ends the run; the retry then runs the real command. Unset or empty (every production
    run): returns None at once and does nothing else."""
    pre = os.environ.get(TEST_PASS1_SEGV_ENV)
    if not pre:
        return None
    marker = "%s.%s" % (pre, key)
    if os.path.exists(marker):
        return None
    with open(marker, "w", encoding="utf-8") as f:
        f.write("pid %d\n" % os.getpid())
    return [sys.executable, "-c", _SEGV_SELF] + list(clean)


def _run_pass1(cmd, timeout, env, log, meta, key, clean=(), aside=()):
    """S0's pass 1 (`ingest.py one`; `ref` for S0j) with pass 2's retry rule (_run_fill): a crashed run
    (ingest._crash_rc: killed by a signal, rc < 0; KiCad's zone fill raised, ingest.FILL_FAILED_RC 75; a Windows
    fault) runs again, at most PASS1_TRIES runs in all; the `clean` files (the ones the stage removed before its first
    run) are removed first. Not retried: any other rc (an ordinary error exit, rc 1) and our own timeout (_run's rc -9
    with err "timeout"). Every run is one `log` entry as _run writes it; a crashed run's entry gets "retry" (stage,
    try, the cause, rc, seconds), and the runs go to meta["pass1_attempts"][key] when there was more than one. The
    seconds returned are every run's, so a crashed run counts in S0's seconds and the board's time_s, as in pass 2.
    `aside`: the out dir's board.pcbr.before_fill / board_neck.pcbr.before_fill. A pass 1 whose fill raised (rc 75)
    moves an earlier run's board.pcbr there (ingest.py run_one); after a retry that ends rc 0, a copy made in this
    stage is removed, as pass 2 removes its own after a good fill, and one that was there before stays. A first run
    that ends rc 0 is the stage's one _run call of before, with the same arguments, and nothing else is written."""
    if TEST_PASS1_SEGV_ENV in env:   # the test hook stays in this process
        env = dict(env)
        env.pop(TEST_PASS1_SEGV_ENV)
    had = [f for f in aside if os.path.exists(f)]
    dt, tries = 0.0, []
    for k in range(1, PASS1_TRIES + 1):
        hook = _test_pass1_segv(key, clean) if k == 1 else None
        rc, out, err, dt_ = _run(hook or cmd, timeout, env, log)
        dt += dt_
        tries.append({"try": k, "rc": rc, "s": round(dt_, 3)})
        if rc == 0 or err == "timeout" or k == PASS1_TRIES:
            break
        import ingest as ingest_mod   # only after a failed run
        if not ingest_mod._crash_rc(rc):
            break
        why = ("died by signal %d" % -rc if rc < 0 else
               "failed: KiCad's zone fill raised" if rc == ingest_mod.FILL_FAILED_RC else
               "died by Windows fault 0x%08X" % rc)
        log[-1]["retry"] = "S0 pass 1 (%s) try %d of at most %d %s (rc=%d) after %.2f s; running it again" % (
            key, k, PASS1_TRIES, why, rc, dt_)
        for f in clean:
            if os.path.exists(f):
                os.remove(f)
    if len(tries) > 1:
        meta.setdefault("pass1_attempts", {})[key] = tries
        if rc == 0:
            for f in aside:
                if f not in had and os.path.exists(f):
                    os.remove(f)
    return rc, out, err, dt


def _run(cmd, timeout, env, log, cwd=None):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=env, cwd=cwd)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        rc, out, err = -9, (e.stdout or "") if isinstance(e.stdout, str) else "", "timeout"
    dt = time.time() - t0
    result = ""
    for line in (out or "").splitlines():
        if line.startswith("RESULT"):
            result = line
    log.append({"cmd": [os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)], "rc": rc,
                "s": round(dt, 3), "result": result, "stderr": (err or "")[-800:]})
    return rc, out, err, dt


def _stat_f(routes_path, key, default):
    """A routes file's numeric STAT (the last one), else `default`."""
    v = default
    if os.path.exists(routes_path):
        with open(routes_path, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("STAT " + key + " "):
                    try:
                        v = float(line.split()[2])
                    except (IndexError, ValueError):
                        pass
    return v


def _work_s(routes_path, default):
    """Work-clock seconds of the stage that wrote `routes_path` (STAT seconds_work; before the work
    clocks: STAT seconds, else `default`)."""
    return _stat_f(routes_path, "seconds_work", _stat_f(routes_path, "seconds", default))


def _ref_s(routes_path, default, k):
    """Seconds on the reference clock of the stage that wrote `routes_path`: STAT seconds_work / k; before
    the work clocks STAT seconds (wall); else `default`."""
    w = _stat_f(routes_path, "seconds_work", None)
    if w is not None:
        return w / k
    return _stat_f(routes_path, "seconds", default)


def opt_time_limit(ref_s, tier):
    """`pcbr opt --time-limit` (work seconds) for a budget of `ref_s` reference seconds (WORK_PER_REF_S)."""
    return ref_s * WORK_PER_REF_S[tier]["S5"]


def _open_time(routes_path):
    """Number of OPEN records left by S3's time limit (`OPEN <net> time`)."""
    n = 0
    if os.path.exists(routes_path):
        with open(routes_path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if len(t) >= 3 and t[0] == "OPEN" and t[2] == "time":
                    n += 1
    return n


def _read_open(routes_path):
    nets = []
    if os.path.exists(routes_path):
        with open(routes_path, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("OPEN "):
                    nets.append(int(line.split()[1]))
    return nets


_NET_RE = re.compile(r"\[([^\[\]]+)\]\s*$")


def _env_pos(name):
    """A positive float from the environment, else None."""
    try:
        x = float(os.environ.get(name, "").strip())
    except ValueError:
        return None
    return x if x > 0 else None


def _lambda_mm():
    """lambda_v (mm per via) of S5 and the repair loop's score when leak-free. PCBR_LAMBDA_FREE_MM (MERGED P3's price
    arm; C's S3 reads the same variable, detail.rs lambda_free_mm, ee58228) when set, so S3, S5 and the repair loop
    run at one price; else PCBR_LAMBDA_NM (an S5-only price, P8); else LAMBDA_FREE_MM. Neither set: inert."""
    x = _env_pos("PCBR_LAMBDA_FREE_MM")
    if x is not None:
        return x
    x = _env_pos("PCBR_LAMBDA_NM")
    return x * 1e-6 if x is not None else LAMBDA_FREE_MM


# MERGED P3 switches, inert by default: PCBR_SEED0 (the seed of S3's attempt 0) and PCBR_LAMBDA_FREE_MM (the via price
# of S3, S5 and the repair loop). They reach S3 through _env_rust (os.environ); S5 gets the price as PCBR_LAMBDA_NM.
ARM_ENV = ("PCBR_SEED0", "PCBR_LAMBDA_FREE_MM")


def _arm_sig():
    """Stage-signature part of the P3 switches that are set ('' when neither is: the default signatures as before),
    so a work dir of one arm is never resumed as another."""
    return "".join("|%s=%s" % (k, os.environ[k].strip()) for k in ARM_ENV if os.environ.get(k, "").strip())


def _route_errs(row):
    """Our routing-attributable DRC errors: KiCad error items holding a track / arc / via of ours."""
    v = row.get("drc_route_errors")
    if v is None:
        v = sum((row.get("drc_route_by_type") or {}).values())
    return int(v or 0)


def _clean(row):
    """The repair loop's goal. Leak-free: complete and no routing-attributable DRC error. HUMAN_REF: C1 and C2
    (DRC excess over the human board)."""
    if HUMAN_REF:
        return bool(row.get("c1_complete") and row.get("c2_drc_clean"))
    return bool(row.get("c1_complete")) and _route_errs(row) == 0


def _score(row):
    """Order of sign-off results (higher is better). Leak-free: fewer open connections, then fewer routing DRC
    errors of ours, then lower WL + lambda_v * vias (our sign-off numbers only). HUMAN_REF: all four, C1, C2, fewer
    unconnected, fewer excess errors, C3 (the judge's verdict)."""
    if not HUMAN_REF:
        wl = row.get("wl_exact_mm")
        if wl is None:
            wl = row.get("wl_mm") or 0.0
        return (-(row.get("unconnected") or 0), -_route_errs(row), -(float(wl) + _lambda_mm() * (row.get("vias") or 0)))
    return (bool(row.get("all4")), bool(row.get("c1_complete")), bool(row.get("c2_drc_clean")),
            -(row.get("unconnected") or 0), -(row.get("excess_drc") or 0), bool(row.get("c3_vias_wl")))


def _drc_nets(wd, row):
    """Net names KiCad blames: (unconnected items, nets to rip). Leak-free: every net named in a DRC error that
    holds a track / arc / via of ours (out.kicad_pcb's copper; absolute, nothing compared with the human).
    HUMAN_REF: every net named in an error of a type where we exceed the human board."""
    unc, bad = set(), set()
    try:
        with open(os.path.join(wd, "drc", "drc.json"), encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return unc, bad
    for u in d.get("unconnected_items", []):
        for it in u.get("items", []):
            m = _NET_RE.search(it.get("description", ""))
            if m:
                unc.add(m.group(1))
    if not HUMAN_REF:
        import evaluate
        ours = evaluate.route_uuids(os.path.join(wd, "out.kicad_pcb"))
        for v in d.get("violations", []):
            items = v.get("items", [])
            if v.get("severity") == "error" and any(it.get("uuid") in ours for it in items):
                for it in items:
                    m = _NET_RE.search(it.get("description", ""))
                    if m:
                        bad.add(m.group(1))
        return unc, bad
    types = {k.split(":", 1)[-1] for k in (row.get("excess_by_type") or {})}
    for v in d.get("violations", []):
        if v.get("type") in types:
            for it in v.get("items", []):
                m = _NET_RE.search(it.get("description", ""))
                if m:
                    bad.add(m.group(1))
    return unc, bad


def _net_ids(board_file):
    import plan_nets
    return {x["name"]: n for n, x in plan_nets.read_board(board_file)["nets"].items()}


def _strip_nets(src, dst, drop, open_nets):
    """Copy a routes file without the copper of `drop`; OPEN records for `open_nets` added."""
    with open(src, encoding="ascii", errors="replace") as f:
        lines = f.read().split("\n")
    have_open = {int(line.split()[1]) for line in lines if line.startswith("OPEN ")}
    out, added = [], False
    for line in lines:
        t = line.split()
        if t and t[0] in ("T", "V") and len(t) > 1 and int(t[1]) in drop:
            continue
        if t and t[0] in ("STAT", "END") and not added:
            for n in sorted(set(open_nets) - have_open):
                out.append("OPEN %d s6-repair" % n)
            added = True
        out.append(line)
    with open(dst, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out))


def _apply_retried(tries):
    """The row fields of a sign-off apply that ran more than once (signoff._kpy_apply's runs; a failed sign-off's
    error carries them as .tries), as signoff() writes them into a row; {} when it ran once or there are none."""
    if not isinstance(tries, list) or len(tries) < 2:
        return {}
    return {"apply_tries": len(tries), "apply_rcs": [t["rc"] for t in tries], "apply_attempts": tries}


def _note_apply(meta, where, tries):
    """pipeline.json's apply_attempts[where] (S6, "S6 repair <k>") for a sign-off whose apply ran more than once, kept
    or not, failed or not: the row keeps only the kept sign-off's fields. Nothing when it ran once."""
    if _apply_retried(tries):
        meta.setdefault("apply_attempts", {})[where] = tries


def repair_loop(wd, orig, board_file, pcbr, row, lim, budget, ref_cache, ref_from, log, meta, loops=3, s6_nom=None,
                k5=1.0, judge_dir=None):
    """S6 repair (ARCH §1.1): nets KiCad reports unconnected keep their copper and are completed by
    `pcbr opt`; nets in excess DRC errors lose their copper and are routed again; each loop is signed
    off and the best result kept (its files restored when a later loop is worse). With `s6_nom` the
    budget is counted on the deterministic clock (opt work seconds / k5 + s6_nom per sign-off), else on
    the wall; opt gets k5 x its budget as work seconds (WORK_PER_REF_S)."""
    import signoff
    p = lambda name: os.path.join(wd, name)  # noqa: E731
    t0 = time.time()
    w_rep = LOCK_WAIT["s"]
    best, best_routes = row, p("opt.routes")
    hist = []
    names = None
    src = p("opt.routes")
    det_spent = 0.0
    for k in range(1, loops + 1):
        if s6_nom is not None:
            left = budget - det_spent
        else:
            left = budget - (time.time() - t0 - (LOCK_WAIT["s"] - w_rep))
        if left < 30:
            hist.append({"loop": k, "skipped": "budget %.0f s left" % left})
            break
        unc, bad = _drc_nets(wd, best)
        if names is None:
            names = _net_ids(board_file)
        open_ids = {names[n] for n in unc if n in names} | set(_read_open(src))
        drop = {names[n] for n in bad if n in names} - open_ids
        if not open_ids and not drop:
            hist.append({"loop": k, "skipped": "no net named"})
            break
        rin, rout = p("rep%d_in.routes" % k), p("rep%d.routes" % k)
        _strip_nets(best_routes, rin, drop, open_ids)
        tl = max(10.0, min(lim["S5"] * 0.8 * (1 + k), left * 0.5))
        tlw = tl * k5
        env = _opt_env(wd, rin, meta)
        rc, out, err, dt = _run_router([pcbr, "opt", board_file, rin, rout, "--time-limit", "%.0f" % tlw], tlw * S5_BACKSTOP + 60, env, log, wd)
        # a `pcbr opt` run on its wall backstop (or our kill): the row's s5_backstop (REVIEW_BACKSTOP.md step 2)
        bsk = {"backstop": 1} if (err == "timeout" or (os.path.exists(rout) and _backstop(rout))) else {}
        if rc not in (0, 1) or not os.path.exists(rout):
            hist.append(dict({"loop": k, "opt_rc": rc}, **bsk))
            break
        det_spent += _ref_s(rout, dt, k5) + (s6_nom or 0.0)
        # keep the files of the best result: sign-off overwrites out.kicad_pcb, drc\, out_stats.json
        bk = p("s6_best")
        if os.path.isdir(bk):
            shutil.rmtree(bk, ignore_errors=True)
        os.makedirs(bk)
        for name in ("out.kicad_pcb", "out_stats.json", "apply.json"):
            if os.path.exists(p(name)):
                shutil.copy2(p(name), os.path.join(bk, name))
        if os.path.isdir(p("drc")):
            shutil.copytree(p("drc"), os.path.join(bk, "drc"))
        with kicad_lock():
            r2 = signoff.signoff(wd, orig, rout, ref_cache=ref_cache, ref_from=ref_from,
                                 time_s=(best.get("time_s") or 0) + (time.time() - t0) - (LOCK_WAIT["s"] - w_rep), out=None,
                                 judge_dir=judge_dir)
        _note_apply(meta, "S6 repair %d" % k, r2.get("apply_attempts"))
        hist.append(dict({"loop": k, "open": sorted(open_ids), "drop": sorted(drop), "opt_s": round(dt, 1),
                          "unconnected": r2.get("unconnected"), "route_errs": _route_errs(r2), "excess": r2.get("excess_drc"),
                          "all4": r2.get("all4")}, **bsk))
        if _apply_retried(r2.get("apply_attempts")):   # a retried apply stays in the history, kept or not
            hist[-1]["apply_rcs"] = r2["apply_rcs"]
        if _score(r2) > _score(best):
            best, best_routes = r2, rout
            src = rout
            if _clean(best):
                break
        else:
            # put the better sign-off files back
            for name in ("out.kicad_pcb", "out_stats.json", "apply.json"):
                if os.path.exists(os.path.join(bk, name)):
                    shutil.copy2(os.path.join(bk, name), p(name))
            if os.path.isdir(os.path.join(bk, "drc")):
                shutil.rmtree(p("drc"), ignore_errors=True)
                shutil.copytree(os.path.join(bk, "drc"), p("drc"))
            break  # the next loop would start from the same routes
    spent = time.time() - t0 - (LOCK_WAIT["s"] - w_rep)
    best = dict(best)
    if best_routes != p("opt.routes"):
        shutil.copyfile(p("opt.routes"), p("opt_s5.routes"))
        shutil.copyfile(best_routes, p("opt.routes"))
    best["time_s"] = round((row.get("time_s") or 0) + spent, 2)
    best["c5_time"] = best["time_s"] <= 3600
    best["c5_m1"] = best["time_s"] <= 60
    best["all4"] = bool(best["c1_complete"] and best["c2_drc_clean"] and best["c3_vias_wl"] and best["c5_time"])
    best["s6_repair"] = hist
    best["t_repair_s"] = round(spent, 2)
    if s6_nom is not None:
        best["t_repair_det_s"] = round(det_spent, 2)
    return best, hist


def _vias_over(wd):
    """S3's via count above the human board's (both known before S5)."""
    import signoff
    try:
        with open(os.path.join(wd, "human_stats.json"), encoding="utf-8") as f:
            v_h = int(json.load(f)["vias"])
        return int(signoff.routes_stats(os.path.join(wd, "detail.routes")).get("vias", 0)) > v_h
    except Exception:  # noqa: BLE001
        return False


def _opt_env(wd, stage_routes, meta):
    """Environment of a `pcbr opt` run. Leak-free (default): no caps, the via price LAMBDA_FREE_MM (unless the caller
    set PCBR_LAMBDA_NM). HUMAN_REF: criterion-3 caps for the end-game (opt/endgame.rs: human vias, like-for-like
    human WL) and the via price adapted to `stage_routes` (plan_nets.py)."""
    import signoff
    env = _env_rust()
    if not HUMAN_REF:
        env.pop("PCBR_TARGETS", None)
        env["PCBR_LAMBDA_NM"] = "%.0f" % (_lambda_mm() * 1e6)   # = S3's price under PCBR_LAMBDA_FREE_MM (P3)
        meta["targets"] = None
        meta["lambda_nm"] = float(env["PCBR_LAMBDA_NM"])
        return env
    tg = []
    try:
        with open(os.path.join(wd, "human_stats.json"), encoding="utf-8") as f:
            tg.append("vias=%d" % int(json.load(f)["vias"]))
    except Exception:
        pass
    hst = signoff.routes_stats(os.path.join(wd, "human_trim.routes"))
    if "wl_nm" in hst:
        tg.append("wl_nm=%s" % hst["wl_nm"])
    env["PCBR_TARGETS"] = ",".join(tg)
    meta["targets"] = env["PCBR_TARGETS"]
    try:
        import plan_nets
        pl = plan_nets.plan(wd, stage_routes)
        env["PCBR_LAMBDA_NM"] = str(pl["lambda_nm"])
        meta["lambda_nm"] = pl["lambda_nm"]
        meta["lambda0_nm"] = pl["lambda0_nm"]
    except Exception as e:  # noqa: BLE001  (S1 is advisory: opt falls back to lambda_0)
        meta["plan_error"] = repr(e)
    return env


def _rewrite_vcap(src, dst, nets):
    """Copy board.pcbr with vcap -1 on `nets` (NET <nid> <name> <cid> <vcap> <kind>)."""
    want = set(nets)
    n = 0
    with open(src, "rb") as f:
        lines = f.read().decode("ascii").split("\n")
    for i, line in enumerate(lines):
        if line.startswith("NET "):
            t = line.split()
            if len(t) >= 6 and int(t[1]) in want and t[4] == "0":
                t[4] = "-1"
                lines[i] = " ".join(t)
                n += 1
    with open(dst, "wb") as f:
        f.write("\n".join(lines).encode("ascii"))
    return n


# ---- whole-board candidates and the ledger (MERGED.md 2.2, 2.9, P4; P5 appends the generators) ----------------------
# GENERATORS is ordered and only appended to (2.2's gate condition 2). An entry: {"name", "trigger", "plan"};
# trigger(row, ctx) -> (fires, why), read from our own baseline result only; plan(row, ctx) -> {"limits": {stage: s},
# "board": a board file for the candidate (default the baseline's board.pcbr), "env": {name: value}}. Its candidate is a
# whole board (S3, S5, sign-off, repair) routed by run_board itself in <wd>\cand\<name> after the baseline candidate is
# signed off, on a fresh deterministic clock (S0's files copied, S0 / S0j / S0h at 0 s), with its own limits; its time is
# added to the board's (condition 3). score.py's F keeps one candidate (condition 1); the baseline candidate's files and
# row are written before any generator runs and never changed (condition 4); stage limits are work seconds (condition 5).
# A generator on the baseline's stored copper has {"name", "trigger", "run", "bound"} instead: trigger(baseline row,
# ctx); run(baseline row, ctx, cdir) -> its row (the candidate after S5 and one sign-off); bound(row, ctx) -> its
# deterministic seconds at most, for the board cap (see STORED_S5_WORK_S below).
# PCBR_GENERATORS=<name>,... turns generators on, in list order; default none: the baseline candidate alone.
GENERATORS = []   # filled below the trigger functions (P5: G1a, G1b, G2, G_S5R, G_VIA, G_OPEN)
LEDGER_KEYS =("cands", "kept", "kept_gen", "anchor", "f", "gens", "gen_list", "time_s_base", "time_s_cands", "kept_dir",
              "gen_tier", "lb_pth")
SIGNOFF_FILES = ("out.kicad_pcb", "out.kicad_pro", "out.kicad_dru", "out_stats.json", "apply.json", "drc")


# ---- MERGED 2.8 constants of the generators (design\unified\CONSTANTS.md)
S3_FAST_WORK_S = 3.0          # 2.9 trigger 3: S3 under 3 work-seconds (prior)
G1_MULTS = (4.0, 8.0)          # P5 G1: S3 at 4 x and 8 x its limit
BOARD_CAP_DET = {"small": 600.0}   # 2.8 board cap, small tier, 10 min (on the deterministic clock)
MED_FIRE_DET, MED_TOTAL, MED_MARGIN, MED_S3_MAX, MED_S5, MED_MIN = 300.0, 600.0, 30.0, 247.0, 96.0, 60.0   # 2.10


# The per-net lower bound of 2.9 / P5 (MERGED.md P5: "The per-net lower bound from the pins (0 when one copper layer
# reaches every pad of the net; through-hole pads count for every layer) is computed from board.pcbr"). That rule is
# the default (_net_lb_p5, the code G2's trigger 2 has used since P5 landed). PCBR_LB_PTH=1 (coordinator 11-15: an
# unapproved widening, behind its own switch, off in P5) takes _net_lb_pth instead: a net's PTH pads join the layers
# they are on, edge-connector pads stay on their own layer, pads without copper are skipped. Both G2's trigger 2 and
# G_VIA's trigger read _net_lb; their reason strings say when the other rule would decide differently, so a run counts
# the boards the switch would add or drop.
def _lb_pth():
    return os.environ.get("PCBR_LB_PTH", "").strip() == "1"


def _net_lb(board_file, pth=None):
    """The per-net lower bound in force: PCBR_LB_PTH=1 -> _net_lb_pth, else _net_lb_p5 (`pth` overrides the switch)."""
    return (_net_lb_pth if (_lb_pth() if pth is None else pth) else _net_lb_p5)(board_file)


def _net_lb_p5(board_file):
    """P5 as written: 0 when one copper layer reaches every pad of the net, a through-hole pad counting for every layer
    (any pad that is not smd), else 1. -> {net: 0 | 1} for every net with a pad (npth pads and net 0 skipped). The
    rule of G2's trigger 2 as it landed (1c85885 _lb0_nets), unchanged."""
    import pcbr_io
    b = pcbr_io.read_board(board_file)
    every = frozenset(range(len(b["layers"])))
    common = {}
    for pd in b["pads"]:
        if pd["net"] <= 0 or pd["attr"] == "npth":
            continue
        lay = frozenset(pd["layers"]) if pd["attr"] == "smd" else every
        common[pd["net"]] = common[pd["net"]] & lay if pd["net"] in common else lay
    return {n: 0 if lay else 1 for n, lay in common.items()}


def _net_lb_pth(board_file):
    """PCBR_LB_PTH=1 (off by default): 0 when the net's pads can be joined on copper layers alone, with its own plated
    through-hole pads as the only layer changes: a PTH pad joins the layers it is flashed on (all layers when the record
    names none), an SMD or edge-connector (conn) pad is on its own layers; 0 when one layer group reaches every pad.
    Else 1. 0413's Net-(C1-Pad2) has SMD pads on F.Cu and B.Cu and a PTH pad: P5's rule gives 1, this one 0 (P6's move
    routes it with no via). -> {net: 0 | 1} for every net with a pad."""
    import pcbr_io
    b = pcbr_io.read_board(board_file)
    nl = len(b["layers"])
    pads = {}
    for pd in b["pads"]:
        if pd["net"] <= 0 or pd["attr"] == "npth":
            continue
        lay = frozenset(pd["layers"]) if pd["attr"] in ("smd", "conn") else frozenset(pd["layers"] or range(nl))
        if lay:   # a pad with no copper layer constrains nothing
            pads.setdefault(pd["net"], []).append((pd["attr"], lay))
    out = {}
    for n, ps in pads.items():
        root = list(range(nl))

        def find(x):
            while root[x] != x:
                root[x] = root[root[x]]
                x = root[x]
            return x
        for attr, lay in ps:
            if attr not in ("smd", "conn"):
                ls = sorted(lay)
                for x in ls[1:]:
                    root[find(x)] = find(ls[0])
        common = frozenset.intersection(*[frozenset(find(x) for x in lay) for _, lay in ps])
        out[n] = 0 if common else 1
    return out


def _lb0_nets(board_file, pth=None):
    """P5 / 2.9 trigger 2: the nets whose own pins need no via (per-net lower bound 0)."""
    return {n for n, lb in _net_lb(board_file, pth).items() if lb == 0}


def _via_excess(board_file, routes_file, pth=None):
    """Our vias over the per-net lower bound from the pins: (excess = sum over nets of max(0, vias - bound), nets with
    an excess, our vias, the board's bound = sum of the per-net bounds). Our own result and board.pcbr only."""
    import pcbr_io
    lb = _net_lb(board_file, pth)
    cnt = {}
    for v in pcbr_io.read_routes(routes_file)["vias"]:
        cnt[v["net"]] = cnt.get(v["net"], 0) + 1
    ex = {n: c - lb.get(n, 0) for n, c in cnt.items() if c > lb.get(n, 0)}
    return sum(ex.values()), len(ex), sum(cnt.values()), sum(lb.values())


def _t2(kd, pth=None):
    """2.9 trigger 2 on the result in `kd`: a via on a net whose own pins need none (the lower bound in force, or the
    rule `pth` names)."""
    import pcbr_io
    lb0 = _lb0_nets(os.path.join(kd, "board.pcbr"), pth)
    return any(v["net"] in lb0 for v in pcbr_io.read_routes(os.path.join(kd, "opt.routes"))["vias"])


def _lb_note(fires, fires_other):
    """The reason string's note when the other lower-bound rule (PCBR_LB_PTH flipped) would change the decision."""
    if fires == fires_other:
        return ""
    return "; with PCBR_LB_PTH=%d: %s" % (0 if _lb_pth() else 1, "fires" if fires_other else "no fire")


def _triggers(row, ctx, other=False):
    """MERGED 2.9's triggers on the kept candidate so far (our own result only): 1 = S3 ended with nets open or in
    conflict, or the sign-off needed a repair; 2 = a via on a net whose own pins need none; 3 = S3 took under 3
    work-seconds. -> the list of those that hold (`other`: trigger 2 under the other lower-bound rule)."""
    kd = ctx["kept_dir"]
    det = os.path.join(kd, "detail.routes")
    t = []
    if _read_open(det) or row.get("s6_repair") is not None:
        t.append("t1")
    if _t2(kd, (not _lb_pth()) if other else None):
        t.append("t2")
    w = _stat_f(det, "seconds_work", None)
    if w is not None and w < S3_FAST_WORK_S:
        t.append("t3")
    return t


G1_MEDIUM_EXCLUDED = ("medium: excluded by Addendum 1 (MERGED.md: G1 fires on the small tier only; 2.10's S3 limit "
                      "min(247, R - 96) is not above the baseline's 247.5 work-s)")


def _g1_trigger(prev):
    """G1: S3 stopped on its clock with opens (OPEN <net> time), on the baseline (G1a) or on G1a's candidate (G1b).
    Small tier only (MERGED.md Addendum 1): on the medium tier G1 never fires, so 2.10's one extra run goes to the first
    other generator in list order whose trigger fires (today G2); 2.10's limits and both compute caps are unchanged."""
    def trig(row, ctx):
        if ctx.get("tier") == "medium":
            return False, G1_MEDIUM_EXCLUDED
        d = ctx["dirs"].get(prev)
        if d is None:
            return False, "%s did not run" % prev
        n = _open_time(os.path.join(d, "detail.routes"))
        return n > 0, ("%s: S3 stopped on its clock with %d open" % (prev, n)) if n else "%s: S3 not stopped on its clock" % prev
    return trig


def _g1_plan(mult):
    def plan(row, ctx):
        return {"limits": {"S3": round(ctx["lim"]["S3"] * mult, 3)}}
    return plan


def _g2_trigger(row, ctx):
    """G2, the neck variant (2.15: S0's board_neck.pcbr, its necks at or above the fab floor and none on impedance /
    pair nets): fires when S0 wrote the variant and one of 2.9's triggers holds."""
    if not os.path.exists(os.path.join(ctx["wd"], "board_neck.pcbr")):
        return False, "no board_neck.pcbr"
    t = _triggers(row, ctx)
    return bool(t), ("+".join(t) or "no 2.9 trigger") + _lb_note(bool(t), bool(_triggers(row, ctx, other=True)))


GENERATORS.extend([
    {"name": "G1a", "trigger": _g1_trigger("base"), "plan": _g1_plan(G1_MULTS[0])},
    {"name": "G1b", "trigger": _g1_trigger("G1a"), "plan": _g1_plan(G1_MULTS[1])},
    {"name": "G2", "trigger": _g2_trigger, "plan": lambda row, ctx: {"board": os.path.join(ctx["wd"], "board_neck.pcbr")}},
])


# ---- P5 with P6's moves (coordinator 11-15, the director's ruling): generators on the baseline's stored copper.
#   G_S5R  = S5 again on the baseline's routes (the control of both moves);
#   G_VIA  = H's py\via_lns.py as written (lns, its constants; its budget VIA_BUDGET_WORK_S on the work clock), then S5;
#   G_OPEN = H's py\p6_open.py move_board as written (its board_free.pcbr, moves per OPEN net, its closing S5).
# Each is a whole-board candidate on F like the others (2.2, 2.9, 2.13): it starts from the baseline candidate's final
# routes (wd\opt.routes, after the repair loop); the router board is p6_open.free_board's copy of board.pcbr (via cap
# -1 on every net, no RULE human_*); S5 runs STORED_S5_WORK_S work-s at the run's own price (_lambda_mm(), 50 mm by
# default) in the leak-free S5 environment; one sign-off, no repair loop. Every router call passes A's guard (_guard:
# ingest.check_router_call), as tools/p6_via.py does. Their triggers read only our own result: G_VIA our vias over the
# per-net lower bound from the pins, G_OPEN KiCad's unconnected count on our output, G_S5R either. F keeps a move only
# over the baseline and G_S5R (list order), so a G_S5R win is an S5 effect (P8's price rungs), not the move's.
# They are not 2.10's full re-runs: on the medium tier they neither take nor wait for its one extra run. On both tiers
# one runs only when the board's candidates so far (deterministic clock) plus its bound stay within STORED_CAP_DET
# (10 minutes). via_lns's budget runs on the work clock (coordinator 11-15, 2.2 condition 5): during G_VIA's lns call
# its `time` is _WorkClock, whose time() is the work-s of lns's own `pcbr detail` runs so far (STAT seconds_work), so
# its `time.time() - t0 < budget_s` checks stop on VIA_BUDGET_WORK_S work-s, the same on any machine and load. As
# written the budget was 60 wall seconds; on the PC smoke that was 4 - 5 nets and 113 - 124 work-s on 0503 (wall 62 -
# 66 s) and all 8 via nets, 86 work-s, on 0612. 120 work-s keeps that effort.
STORED_S5_WORK_S = 60.0                     # tools/p6_via.py --s5 60 (= p6_open.TL_S5)
VIA_BUDGET_WORK_S = 120.0                   # via_lns.lns budget_s on _WorkClock (work-s of its `pcbr detail` runs)


class _WorkClock:
    """Stands in for via_lns's `time` module during one lns call: time() = the work-s of the `pcbr detail` runs
    recorded in `calls` so far; every other name is the time module's."""

    def __init__(self, calls):
        self.calls = calls

    def time(self):
        return sum(c.get("work_s") or 0.0 for c in self.calls if c["sub"] == "detail")

    def __getattr__(self, k):
        return getattr(time, k)
STORED_CAP_DET = {"small": BOARD_CAP_DET["small"], "medium": MED_TOTAL}


def _via_fire(ctx, pth=None):
    """(fires, detail) of G_VIA's trigger under the lower bound in force (or the rule `pth` names)."""
    ex, nn, v, lb = _via_excess(os.path.join(ctx["wd"], "board.pcbr"), os.path.join(ctx["wd"], "opt.routes"), pth)
    if ex > 0:
        return True, "vias %d, lower bound %d: %d over it on %d nets" % (v, lb, ex, nn)
    return False, "vias %d at the per-net lower bound (%d)" % (v, lb)


def _via_trigger(row, ctx):
    """G_VIA: our via count on the baseline's final routes is over the per-net lower bound from the pins."""
    f, w = _via_fire(ctx)
    note = _lb_note(f, _via_fire(ctx, not _lb_pth())[0])
    return f, ("via; " + w if f else w) + note


def _open_trigger(row, ctx):
    """G_OPEN: the baseline candidate has open connections by our own count (KiCad's unconnected count on our output,
    F's step 1)."""
    u = int(row.get("unconnected") or 0)
    return u >= 1, ("open; KiCad unconnected %d" % u) if u >= 1 else "no open connection"


def _s5r_trigger(row, ctx):
    """G_S5R, the control: fires on every board where G_VIA or G_OPEN fires."""
    (fv, wv), (fo, wo) = _via_fire(ctx), _open_trigger(row, ctx)
    names = [n for n, f in (("via", fv), ("open", fo)) if f]
    tail = lambda f, w: w.split("; ", 1)[1] if f else w  # noqa: E731  (without the trigger name of a fired one)
    note = _lb_note(fv or fo, _via_fire(ctx, not _lb_pth())[0] or fo)
    return bool(names), "; ".join(["+".join(names) or "none", wv, tail(fo, wo)]) + note


def _bound_s5r(row, ctx):
    t = ctx["tier"]
    return STORED_S5_WORK_S / WORK_PER_REF_S[t]["S5"] + S6_NOM[t]


def _bound_via(row, ctx):
    """via_lns's work budget plus one more net started at its end (alone + every neighbourhood twice), then S5."""
    import via_lns
    one = via_lns.TL_ALONE + 2 * (1 + len(via_lns.MARGINS)) * via_lns.TL_NB
    return (VIA_BUDGET_WORK_S + one) / WORK_PER_REF_S[ctx["tier"]]["S3"] + _bound_s5r(row, ctx)


def _bound_open(row, ctx):
    """move_board at its most: PASSES passes over the open nets (one fewer per pass), alone + re-route each, its 1 s S5
    probe and its closing S5, then the sign-off."""
    import p6_open
    t = ctx["tier"]
    n = max(1, len(set(_read_open(os.path.join(ctx["wd"], "opt.routes")))))
    tries = sum(max(n - k, 0) for k in range(p6_open.PASSES))
    return (tries * (p6_open.TL_ALONE + p6_open.TL_NB) / WORK_PER_REF_S[t]["S3"]
            + (1.0 + p6_open.TL_S5) / WORK_PER_REF_S[t]["S5"] + S6_NOM[t])


def _run_stored(row, ctx, cdir, move):
    """One stored-copper candidate in `cdir` (seeded by _seed_candidate): move = "s5r" | "via" | "open" -> its row
    (sign-off fields, t_det_s, s3_backstop / s5_backstop over every router run, `stored`: what ran)."""
    import p6_open
    import signoff
    import via_lns
    wd, tier, pcbr, threads = ctx["wd"], ctx["tier"], ctx["pcbr"], ctx["threads"]
    k3, k5 = WORK_PER_REF_S[tier]["S3"], WORK_PER_REF_S[tier]["S5"]
    p = lambda name: os.path.join(cdir, name)  # noqa: E731
    shutil.copyfile(os.path.join(wd, "opt.routes"), p("in.routes"))
    env = _env_rust()
    env.pop("PCBR_TARGETS", None)
    env5 = dict(env, PCBR_LAMBDA_NM="%.0f" % (_lambda_mm() * 1e6))   # S5's price (opt reads it; detail does not)
    calls = []
    run0, run1 = via_lns._run, p6_open._run

    def guarded(cmd, e, timeout):
        e = e if e is not None else env
        _guard(cmd, e, cdir)
        sub = cmd[1] if len(cmd) > 1 else ""
        outp = cmd[3] if sub == "detail" and len(cmd) > 3 else cmd[4] if sub == "opt" and len(cmd) > 4 else None
        m0 = os.path.getmtime(outp) if outp and os.path.exists(outp) else None
        tw = time.time()   # wall, on this module's clock (via_lns's `time` may be _WorkClock)
        rc, out, _ = run0(cmd, e, timeout)
        dt = time.time() - tw
        rec = {"sub": sub, "rc": rc, "s": round(dt, 3)}
        if outp and os.path.exists(outp) and os.path.getmtime(outp) != m0:
            rec["work_s"] = _stat_f(outp, "seconds_work", 0.0) or 0.0
            rec["backstop"] = _backstop(outp)
        if rc == -9:   # via_lns._run's timeout
            rec["backstop"] = 1
        calls.append(rec)
        return rc, out, dt

    info = {"move": move}
    t0 = time.time()
    w0 = LOCK_WAIT["s"]
    via_lns._run = p6_open._run = guarded
    try:
        if move == "open":
            mi = p6_open.move_board(cdir, os.path.join(wd, "board.pcbr"), p("in.routes"), pcbr, threads, env5)
            info["p6_open"] = {k: mi.get(k) for k in ("free", "open_in", "open_in_s5", "viol_in", "kept", "open_moved", "vias_moved",
                                                    "open_final", "viol_final", "vias_final", "complete", "s5", "work_s", "seconds")}
            shutil.copyfile(p("final.routes"), p("opt.routes"))
        else:
            info["free"] = p6_open.free_board(os.path.join(wd, "board.pcbr"), p("board_free.pcbr"))
            src = p("in.routes")
            if move == "via":
                tm0, tl0 = via_lns.time, time.time()
                via_lns.time = _WorkClock(calls)
                try:
                    li = via_lns.lns(cdir, p("board_free.pcbr"), p("in.routes"), p("lns.routes"), pcbr, threads, env,
                                     budget_s=VIA_BUDGET_WORK_S)
                finally:
                    via_lns.time = tm0
                # lns.json's "seconds" is _WorkClock's (work-s); the wall time is wall_s
                info["via_lns"] = {k: li.get(k) for k in ("vias_in", "vias_out", "viol_in", "viol_out", "open_in", "kept", "work_s")}
                info["via_lns"].update(tried=len(li.get("tried") or []), budget_work_s=VIA_BUDGET_WORK_S,
                                       clock_work_s=li.get("seconds"), wall_s=round(time.time() - tl0, 1))
                src = p("lns.routes")
            rc, out, dt = guarded([pcbr, "opt", p("board_free.pcbr"), src, p("opt.routes"), "--time-limit", "%.1f" % STORED_S5_WORK_S],
                                  env5, STORED_S5_WORK_S * S5_BACKSTOP + 60)
            if rc not in (0, 1) or not os.path.exists(p("opt.routes")):
                shutil.copyfile(src, p("opt.routes"))
                info["s5"] = "rc=%s: the move's routes are signed off" % rc
    finally:
        via_lns._run, p6_open._run = run0, run1
    t_route = time.time() - t0 - (LOCK_WAIT["s"] - w0)
    with kicad_lock():
        rg = signoff.signoff(cdir, ctx["orig"], p("opt.routes"), ref_cache=ctx["ref_cache"], ref_from=ctx["ref_from"],
                             time_s=t_route, out=None, judge_dir=ctx["jd"])
    det = sum((c.get("work_s") or 0.0) / (k3 if c["sub"] == "detail" else k5) for c in calls if c["sub"] in ("detail", "opt"))
    rg["id"] = ctx["board_id"]
    rg["orig"] = ctx["orig"]
    rg["human_ref"] = HUMAN_REF
    rg["t_det_s"] = round(det + S6_NOM[tier], 2)
    rg["s3_backstop"] = 1 if any(c.get("backstop") for c in calls if c["sub"] == "detail") else 0
    rg["s5_backstop"] = 1 if any(c.get("backstop") for c in calls if c["sub"] == "opt") else 0
    n_sub = {}
    for c in calls:
        n_sub[c["sub"]] = n_sub.get(c["sub"], 0) + 1
    info.update(router_s=round(t_route, 2), calls=n_sub, work_s={s: round(sum(c.get("work_s") or 0.0 for c in calls if c["sub"] == s), 3)
                                                              for s in ("detail", "opt")})
    rg["stored"] = info
    rg["opt_stats"] = {k: v for k, v in signoff.routes_stats(p("opt.routes")).items() if not k.startswith("log")}
    with open(p("row.json"), "w", encoding="utf-8") as f:
        json.dump(rg, f, indent=1)
    return rg


def _stored(move):
    return lambda row, ctx, cdir: _run_stored(row, ctx, cdir, move)


GENERATORS.extend([
    {"name": "G_S5R", "trigger": _s5r_trigger, "run": _stored("s5r"), "bound": _bound_s5r},
    {"name": "G_VIA", "trigger": _via_trigger, "run": _stored("via"), "bound": _bound_via},
    {"name": "G_OPEN", "trigger": _open_trigger, "run": _stored("open"), "bound": _bound_open},
])


# ---- P5 with P8's price rungs (coordinator 11-15; judge 301585e results\P8\P8_READOUT.md: by 2.9, each rung alone
# against r50, r25 was counted on 34 boards and r100 on 32, so both stay; rrel does not). G_R25 / G_R100: S5 at
# PCBR_LAMBDA_NM = 25 / 100 mm from the baseline candidate's own S3 routes, then the S6 sign-off and repair loop exactly
# as run_board runs them after S5 (the repair's opt runs and its keep rule at the rung's price, _lambda_mm()). The
# candidate inherits the baseline's S3 stage (detail.routes, board_v.pcbr, stages.json's S3 entry at 0 s), so its S5
# limit and repair budget are the baseline's (P8's S5 budget) and its time is its own S5 + S6. Like the stored-copper
# generators they are not 2.10's full re-runs and are held to the board cap with a bound. They fire on every board
# with a baseline candidate, as P8 ran them; the reason string names the 2.9 triggers that hold, for the read-out.
# With PCBR_LAMBDA_FREE_MM set (a P3 arm) _lambda_mm() reads that first, so the rungs need it unset.
RUNG_MM = {"G_R25": 25.0, "G_R100": 100.0}
REPAIR_OVERSHOOT_DET = 15.0   # the repair loop's last loop may end past its budget by at most this (left >= 30 s rule)


def _s3_det(wd, stages, tier):
    """The baseline's S3 on the deterministic clock, as run_board counts it."""
    k3 = WORK_PER_REF_S[tier]["S3"]
    s3 = stages.get("S3") or {}
    if "t_det_s" in s3:
        return float(s3["t_det_s"])
    t = _ref_s(os.path.join(wd, "detail.routes"), s3.get("s", 0.0), k3)
    if s3.get("vcap_opened"):
        t += _ref_s(os.path.join(wd, "detail_strict.routes"), 0.0, k3)
    return t


def _inherit_s3(ctx, cdir):
    """The baseline's S3 stage into a seeded candidate dir: its routes, its S5 board (board_v.pcbr after the vcap rerun)
    and stages.json's S3 entry at 0 s, so run_board skips S3 and starts at S5 with the baseline's budgets."""
    wd = ctx["wd"]
    for n in ("detail.routes", "detail_strict.routes", "board_v.pcbr"):
        if os.path.exists(os.path.join(wd, n)):
            shutil.copy2(os.path.join(wd, n), os.path.join(cdir, n))
    st_path = os.path.join(cdir, "stages.json")
    with open(st_path, encoding="utf-8") as f:
        st = json.load(f)
    s3 = dict(ctx["stages"]["S3"], s=0.0, inherited="base")
    if s3.get("board_file"):
        s3["board_file"] = os.path.join(cdir, os.path.basename(s3["board_file"]))
    if "t_det_s" not in s3:
        s3["t_det_s"] = round(_s3_det(wd, ctx["stages"], ctx["tier"]), 3)
    st["S3"] = s3
    with open(st_path, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    return s3["t_det_s"]


def _rung_trigger(row, ctx):
    c = dict(ctx, kept_dir=ctx["wd"])
    t, to = _triggers(row, c), _triggers(row, c, other=True)
    note = "" if t == to else "; with PCBR_LB_PTH=%d the 2.9 triggers are %s" % (0 if _lb_pth() else 1, "+".join(to) or "none")
    return True, ("+".join(t) or "no 2.9 trigger") + "; fires on every board (P8's setting)" + note


def _rung_plan(name):
    return lambda row, ctx: {"env": {"PCBR_LAMBDA_NM": "%.0f" % (RUNG_MM[name] * 1e6)}}


def _bound_rung(row, ctx):
    """S0 nominal + S5 at the baseline's limit + the sign-off, or the repair loop's budget from the end of S3 (the larger),
    plus the last loop's overshoot."""
    t = ctx["tier"]
    after_s3 = S0_NOM[t] + _s3_det(ctx["wd"], ctx["stages"], t)
    s5 = float(ctx["lim"].get("S5", LIMITS_M["S5"] if t == "medium" else LIMITS["S5"])) * 0.8
    return S0_NOM[t] + max(s5 + S6_NOM[t], BOARD_BUDGET[t] - after_s3) + REPAIR_OVERSHOOT_DET


GENERATORS.extend([
    {"name": n, "trigger": _rung_trigger, "plan": _rung_plan(n), "bound": _bound_rung, "from_s3": True} for n in ("G_R25", "G_R100")
])


def _gens_on():
    """The generators PCBR_GENERATORS turns on, in GENERATORS order."""
    want = [x.strip() for x in os.environ.get("PCBR_GENERATORS", "").split(",") if x.strip()]
    names = [g["name"] for g in GENERATORS]
    if len(set(names)) != len(names):
        raise SystemExit("GENERATORS: duplicate names %s" % names)
    unknown = [x for x in want if x not in names]
    if unknown:
        raise SystemExit("PCBR_GENERATORS: unknown generator(s) %s; the list is %s" % (unknown, names))
    return [g for g in GENERATORS if g["name"] in want]


class _env_set:
    """os.environ with `env` set for the duration (a candidate's switches, e.g. a seed); restored after."""

    def __init__(self, env):
        self.env, self.old = dict(env or {}), {}

    def __enter__(self):
        for k, v in self.env.items():
            self.old[k] = os.environ.get(k)
            os.environ[k] = str(v)

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _seed_candidate(ctx, cdir, board=None):
    """A fresh candidate work dir: S0's router files (the generator's board file as board.pcbr) and stages.json with
    S0 / S0j / S0h as the baseline ran them, at 0 s (the candidate's clock starts at S3)."""
    wd = ctx["wd"]
    if os.path.isdir(cdir):
        shutil.rmtree(cdir)
    os.makedirs(cdir)
    shutil.copy2(board or os.path.join(wd, "board.pcbr"), os.path.join(cdir, "board.pcbr"))
    names = ["bare.kicad_pcb", "s0_stats.json", "bare_stats.json"]
    if HUMAN_REF:   # measurement mode: S0 left the judge files in the work dir
        names += ["human.routes", "human_stats.json", "human_trim.routes"]
    for n in names:
        if os.path.exists(os.path.join(wd, n)):
            shutil.copy2(os.path.join(wd, n), os.path.join(cdir, n))
    st = {k: dict(v, s=0.0) for k, v in ctx["stages"].items() if k in ("S0", "S0j", "S0h")}
    with open(os.path.join(cdir, "stages.json"), "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def _restore_base(wd):
    """Undo an earlier install (a resumed run): the baseline candidate's sign-off files back into wd."""
    base = os.path.join(wd, "cand", "base")
    if not os.path.isdir(base):
        return
    for n in SIGNOFF_FILES:
        q = os.path.join(wd, n)
        if os.path.isdir(q):
            shutil.rmtree(q)
        elif os.path.exists(q):
            os.remove(q)
        if os.path.exists(os.path.join(base, n)):
            shutil.move(os.path.join(base, n), q)
    for n in ("kept.routes", "kept_board.pcbr"):
        if os.path.exists(os.path.join(wd, n)):
            os.remove(os.path.join(wd, n))
    shutil.rmtree(base)


def _install_kept(wd, cdir):
    """The kept generator candidate's sign-off files into wd (where bench judges out.kicad_pcb); the baseline's go to
    <wd>\\cand\\base. wd's stage files (detail.routes, opt.routes, ...) stay the baseline's; the kept routes are
    kept.routes (and kept_board.pcbr when the candidate's board differs)."""
    base = os.path.join(wd, "cand", "base")
    os.makedirs(base)
    for n in SIGNOFF_FILES:
        if os.path.exists(os.path.join(wd, n)):
            shutil.move(os.path.join(wd, n), os.path.join(base, n))
        s = os.path.join(cdir, n)
        if os.path.isdir(s):
            shutil.copytree(s, os.path.join(wd, n))
        elif os.path.exists(s):
            shutil.copy2(s, os.path.join(wd, n))
    shutil.copy2(os.path.join(cdir, "opt.routes"), os.path.join(wd, "kept.routes"))
    with open(os.path.join(cdir, "board.pcbr"), "rb") as f1, open(os.path.join(wd, "board.pcbr"), "rb") as f2:
        if f1.read() != f2.read():
            shutil.copy2(os.path.join(cdir, "board.pcbr"), os.path.join(wd, "kept_board.pcbr"))


def _drop_kicad(cdir):
    """A candidate that is not kept: its KiCad copies go (row.json, stages, routes and logs stay for the ledger)."""
    for n in os.listdir(cdir):
        q = os.path.join(cdir, n)
        if n.endswith((".kicad_pcb", ".kicad_pro", ".kicad_prl", ".kicad_dru")) or n in ("drc", "s6_best"):
            shutil.rmtree(q, ignore_errors=True) if os.path.isdir(q) else os.remove(q)


def ledger(row, ctx, log):
    """The board's candidates in generator order (the baseline candidate first) and the kept one by score.py's F.
    Returns the kept candidate's row with the ledger fields: cands (each candidate's own numbers, key, anchor), kept
    (index), kept_gen, anchor (the baseline candidate's record), f (F's constants), gens (each generator on: fired and
    why), gen_list (GENERATORS' names). With generators that ran, time_s is the board's total (baseline + candidates)
    and C5 / all4 follow it, as in repair_loop."""
    import score
    wd = ctx["wd"]
    _restore_base(wd)
    L = score.Ledger()
    base_ok = not ctx["bad"] and row.get("unconnected") is not None and not row.get("error")
    L.add("base", score.own(row) if base_ok else None, dir=".", time_s=row.get("time_s"), t_det_s=row.get("t_det_s"))
    gens, t_cands = [], 0.0
    rows = {"base": row}
    ctx["dirs"] = {"base": wd}
    medium = ctx.get("tier") == "medium"
    med_lims = None
    if medium and base_ok:
        # MERGED 2.10: one extra full run, the first generator in list order whose trigger fires, when the baseline's
        # deterministic clock is <= 300 s; R = 600 - t_det - 30; S3 min(247, R - 96) work-s; S5 96 s; one sign-off
        t = row.get("t_det_s") or 0.0
        R = MED_TOTAL - t - MED_MARGIN
        if t > MED_FIRE_DET:
            med_lims = "medium: t_det %.0f s > %.0f s" % (t, MED_FIRE_DET)
        elif R - MED_S5 < MED_MIN:
            med_lims = "medium: R - 96 = %.0f s < %.0f s" % (R - MED_S5, MED_MIN)
        else:
            med_lims = {"S3": min(MED_S3_MAX, R - MED_S5) / 0.75, "S5": MED_S5 / 0.8}   # S3 runs at 0.75 x, S5 at 0.8 x
    for g in (_gens_on() if base_ok else []):
        ctx["kept_dir"] = os.path.join(wd, L.cands[L.kept]["dir"])
        rec = {"gen": g["name"], "fired": False}
        gens.append(rec)
        stored = g.get("run") is not None   # a generator on the baseline's stored copper (G_S5R, G_VIA, G_OPEN)
        inherit = bool(g.get("from_s3"))    # S5 + S6 from the baseline's S3 routes (G_R25, G_R100)
        if medium and not (stored or inherit) and not isinstance(med_lims, dict):
            rec["why"] = med_lims or "medium: the extra run is taken"
            continue
        fires, why = g["trigger"](row if (stored or inherit) else rows[L.cands[L.kept]["gen"]], ctx)
        rec["why"] = why
        if not fires:
            continue
        cdir = os.path.join(wd, "cand", g["name"])
        spent = sum(c.get("t_det_s") or 0.0 for c in L.cands)
        if stored:
            # the board's candidates so far as they ran plus this one at its bound, on the deterministic clock
            nxt, cap = g["bound"](row, ctx), STORED_CAP_DET[ctx["tier"]]
            if spent + nxt > cap:
                rec["why"] = why + "; skipped: board cap (%.0f + %.0f > %.0f det-s)" % (spent, nxt, cap)
                continue
            rec["fired"] = True
            _seed_candidate(ctx, cdir)
            t0 = time.time()
            try:
                rg = g["run"](row, ctx, cdir)
            except Exception as e:  # noqa: BLE001  (the candidate is recorded as invalid, the board keeps its result)
                rg = {"error": "candidate %s crashed: %r" % (g["name"], e)}
            rec.update(bound_det_s=round(nxt, 1))
        else:
            plan = g["plan"](row, ctx)
            lims = dict(ctx["limits"] or {})
            lims.update(plan.get("limits") or {})
            if inherit:
                nxt, cap = g["bound"](row, ctx), STORED_CAP_DET[ctx["tier"]]
                if spent + nxt > cap:
                    rec["why"] = why + "; skipped: board cap (%.0f + %.0f > %.0f det-s)" % (spent, nxt, cap)
                    continue
                rec.update(bound_det_s=round(nxt, 1))
            elif medium:
                lims.update(med_lims)
            else:
                # MERGED 2.8: board cap, small tier, on the deterministic clock: the candidates so far as they ran,
                # the next one at its bound (S3 twice at its limit, the zero-via rerun, plus the board budget for S5 / S6)
                k3 = WORK_PER_REF_S["small"]["S3"]
                nxt = 2 * (lims.get("S3", LIMITS["S3"]) * 0.75) / k3 + BOARD_BUDGET["small"]
                if spent + nxt > BOARD_CAP_DET["small"]:
                    rec["why"] = why + "; skipped: board cap (%.0f + %.0f > %.0f det-s)" % (spent, nxt, BOARD_CAP_DET["small"])
                    continue
            rec["fired"] = True
            _seed_candidate(ctx, cdir, plan.get("board"))
            t3 = _inherit_s3(ctx, cdir) if inherit else None
            t0 = time.time()
            with _env_set(plan.get("env")):
                try:
                    rg = run_board(ctx["orig"], cdir, ctx["board_id"], ctx["pcbr"], ctx["threads"], None, False,
                                   ctx["ref_cache"], ctx["ref_from"], lims, ctx["ingest"], judge_dir=ctx["jd"],
                                   candidate=g["name"], repair=inherit or not medium)
                except Exception as e:  # noqa: BLE001  (the candidate is recorded as invalid, the board keeps its result)
                    rg = {"error": "candidate %s crashed: %r" % (g["name"], e)}
            if t3 is not None and rg.get("t_det_s") is not None:
                # its own clock: the inherited S3 stays the baseline's (it set the S5 limit and the repair budget)
                rg["t_det_inherited_s3"] = t3
                rg["t_det_s"] = round(rg["t_det_s"] - t3, 2)
            rec.update(limits=lims, env=plan.get("env"), board=plan.get("board") and os.path.basename(plan["board"]))
        ok = rg.get("unconnected") is not None and not rg.get("error")
        tg = float(rg.get("time_s") or (time.time() - t0))
        t_cands += tg
        rows[g["name"]] = rg
        ctx["dirs"][g["name"]] = cdir
        rec.update(time_s=round(tg, 2), t_det_s=rg.get("t_det_s"))
        L.add(g["name"], score.own(rg) if ok else None, dir=os.path.join("cand", g["name"]), time_s=round(tg, 2),
              t_det_s=rg.get("t_det_s"), error=rg.get("error"),
              backstop=[s for s in ("S3", "S5") if rg.get(s.lower() + "_backstop")])
        if medium and not (stored or inherit):
            med_lims = None   # one extra run per medium board
    k = L.kept
    out = row
    if k not in (None, 0):
        cdir = os.path.join(wd, L.cands[k]["dir"])
        out = dict(rows[L.cands[k]["gen"]])   # the candidate's row as its run_board wrote it to <cdir>\row.json
        _install_kept(wd, cdir)
        out["board"] = os.path.join(wd, "out.kicad_pcb")
        out["kept_dir"] = L.cands[k]["dir"]
        for key in ("id", "orig", "human_ref", "arm", "arm_lambda_mm"):   # the run's, not the generator's switches
            if key in row:
                out[key] = row[key]
            else:
                out.pop(key, None)
    for i, c in enumerate(L.cands):
        if i != k and c.get("dir") not in (None, "."):
            _drop_kicad(os.path.join(wd, c["dir"]))
    out.update(L.record())
    # REVIEW_BACKSTOP.md step 2: a wall backstop in any candidate's run flags the board (its kept result may depend on
    # the machine through the comparison)
    for key in ("s3_backstop", "s5_backstop"):
        out[key] = 1 if any((r or {}).get(key) for r in rows.values()) else 0
    out["gens"] = gens
    out["gen_list"] = [g["name"] for g in GENERATORS]
    if gens:   # generators on: the board's size tier (gen_readout's coverage per tier) and the lower-bound rule
        out["gen_tier"] = ctx.get("tier")
        out["lb_pth"] = _lb_pth()
    if any(r["fired"] for r in gens):
        out["time_s_base"] = row.get("time_s")
        out["time_s_cands"] = round(t_cands, 2)
        out["time_s"] = round((row.get("time_s") or 0.0) + t_cands, 2)
        if out.get("c1_complete") is not None:
            out["c5_time"] = out["time_s"] <= 3600
            out["c5_m1"] = out["time_s"] <= 60
            out["all4"] = bool(out["c1_complete"] and out.get("c2_drc_clean") and out.get("c3_vias_wl") and out["c5_time"])
    log.append({"ledger": {"cands": len(L.cands), "kept": k, "gens": gens}})
    return out


def run_board(orig, wd, board_id=None, pcbr=None, threads=4, from_stage=None, force=False,
              ref_cache=None, ref_from=None, limits=None, ingest=None, judge_dir=None, candidate=None, repair=True):
    """One board: S0 .. S6 (the baseline candidate), then the generators of GENERATORS that are on and fire, each a
    whole-board candidate, and score.py's F keeps one (MERGED.md 2.2, P4). `candidate` (internal): the name of the
    generator whose candidate this call routes in its own work dir (no ledger of its own; `judge_dir` = the board's);
    `repair` False: one sign-off, no S6 repair loop (the medium tier's extra run, MERGED 2.10)."""
    import signoff
    orig = os.path.abspath(orig)
    wd = os.path.abspath(wd)
    os.makedirs(wd, exist_ok=True)
    pcbr = os.path.abspath(pcbr or PCBR_DEFAULT)
    lim = dict(LIMITS)
    lim["S0"] = max(LIMITS["S0"], LIMITS_M["S0"])
    lim.update(limits or {})
    if ref_from is None and board_id:
        # judge-side cache: the Freerouting baseline already holds stats + DRC of the same human board
        cand = os.path.join(FR_RUNS, board_id)
        if os.path.exists(os.path.join(cand, "ref_stats.json")):
            ref_from = cand
    ref_cache_arg = ref_cache
    st_path = os.path.join(wd, "stages.json")
    stages = {}
    if os.path.exists(st_path) and not force:
        try:
            with open(st_path, encoding="utf-8") as f:
                stages = json.load(f)
        except Exception:
            stages = {}
    forced = set(STAGES) if force else set()
    # --from-stage X: X and later stages re-run; earlier ones are kept as they are when their outputs
    # exist (no signature check: a changed ingest.py must not re-run S0/S3 under a later-stage rerun)
    kept = set()
    if from_stage:
        forced |= set(STAGES[STAGES.index(from_stage):])
        kept = set(STAGES[:STAGES.index(from_stage)])
    log = []
    meta = {"id": board_id, "orig": orig, "pcbr": pcbr, "stages": {}, "human_ref": HUMAN_REF}
    try:
        import codecopy
        meta["code"] = codecopy.info(HERE)
    except Exception as e:  # noqa: BLE001  (bookkeeping only)
        meta["code"] = {"error": str(e)[:200]}
    t_board = 0.0
    if candidate is None:   # a candidate's KiCad waits stay on the board's lock_wait.json (bench's timeout)
        LOCK_WAIT["s"] = 0.0
        LOCK_WAIT["path"] = os.path.join(wd, "lock_wait.json")
        with open(LOCK_WAIT["path"], "w", encoding="utf-8") as f:
            json.dump({"lock_wait_s": 0.0, "t": time.time()}, f)
    else:
        meta["candidate"] = candidate
    p = lambda name: os.path.join(wd, name)  # noqa: E731
    bad = None

    def fresh(stage, sig, outs):
        if stage in forced:
            return False
        e = stages.get(stage)
        if stage in kept:
            # kept without the signature check, but never across modes (S0 and S3 read the human's numbers only
            # with PCBR_HUMAN_REF=1; S0j and S0h are judge side)
            same_mode = stage in ("S0j", "S0h") or bool(e and str(e.get("sig") or "").endswith("|L0") != HUMAN_REF)
            return bool(e and e.get("ok") and same_mode and all(os.path.exists(o) for o in outs))
        return bool(e and e.get("sig") == sig and e.get("ok") and all(os.path.exists(o) for o in outs))

    def mark(stage, sig, ok, secs, **kw):
        stages[stage] = dict(sig=sig, ok=ok, s=round(secs, 3), **kw)
        meta["stages"][stage] = stages[stage]
        with open(st_path, "w", encoding="utf-8") as f:
            json.dump(stages, f, indent=1)

    # ---- S0 ingest. Leak-free (default, A's guard ingest.py 063864e): the router side is `strip` (the human board ->
    # <wd>\input\input.kicad_pcb: no tracks, vias or fills), `one` on that input, `fill` when it leaves model.json;
    # the judge side (stage S0j below) goes to JD = ingest.judge_dir_for(wd), outside the work dir.
    # PCBR_HUMAN_REF=1: the pre-guard `one` on the human board, judge files in the work dir (JD = wd).
    ingest = os.path.abspath(ingest or INGEST)
    real_ingest = os.path.basename(ingest) == "ingest.py"
    bid = board_id or os.path.basename(wd)
    if HUMAN_REF or not real_ingest:
        jd = wd
    else:
        import ingest as ingest_mod
        jd = ingest_mod.judge_dir_for(wd)
    if judge_dir:   # a candidate: the board's judge dir
        jd = judge_dir
    pj = lambda name: os.path.join(jd, name)  # noqa: E731
    meta["judge_dir"] = jd
    ref_cache = ref_cache_arg or os.path.join(jd, "ref")   # judge side (signoff's ref_stats cache)
    leakfree_s0 = real_ingest and not HUMAN_REF
    outs0 = [p("board.pcbr"), p("bare.kicad_pcb"), p("s0_stats.json") if leakfree_s0 else p("human.routes")]
    sig0 = _sig([orig, ingest, os.path.join(HERE, "oracle.py"), os.path.join(HERE, "pcbr_io.py")]) + MODE_SIG
    if fresh("S0", sig0, outs0):
        t_board += stages["S0"]["s"]
    else:
        if not real_ingest:  # test stand-in: <script> <orig> <workdir>
            cmds = [[_kicad_py(), ingest, orig, wd]]
        elif HUMAN_REF:
            cmds = [[_kicad_py(), ingest, "one", orig, wd, "--id", bid]]
        else:
            for name in ("model.json", "s0_stats.json"):
                if os.path.exists(p(name)):
                    os.remove(p(name))
            inp = p(os.path.join("input", "input.kicad_pcb"))
            cmds = [[_kicad_py(), ingest, "strip", orig, p("input")], [_kicad_py(), ingest, "one", inp, wd, "--id", bid]]
        tw = time.time()
        dt, rc, out, err = 0.0, 0, "", ""
        with kicad_lock():
            waited = time.time() - tw
            for cmd in cmds:
                if real_ingest and cmd[2] == "one":   # pass 1: a crashed run (signal, rc 75) runs again (_run_pass1)
                    rc, out, err, dt_ = _run_pass1(cmd, lim["S0"], _drop_judge_env(_env_kicad()), log, meta, "S0",
                                                   clean=() if HUMAN_REF else (p("model.json"), p("s0_stats.json")),
                                                   aside=(p("board.pcbr.before_fill"), p("board_neck.pcbr.before_fill")))
                else:
                    rc, out, err, dt_ = _run(cmd, lim["S0"], _drop_judge_env(_env_kicad()), log)
                dt += dt_
                if rc != 0:
                    break
            if rc == 0 and leakfree_s0 and os.path.exists(p("model.json")):
                rc, out, err, dt_ = _run_fill(ingest, wd, lim["S0"], _drop_judge_env(_env_kicad()), log, meta, "S0")
                dt += dt_
        ok = rc == 0 and all(os.path.exists(o) for o in outs0)
        mark("S0", sig0, ok, dt, rc=rc, lock_wait_s=round(waited, 2))
        t_board += dt
        if not ok:
            bad = "ingest failed rc=%s: %s" % (rc, (err or out or "")[-600:])
    # ---- S0j judge side (leak-free only; not counted in the board time): `ref` on the human board into JD (human.routes,
    # human_stats.json, the judge's board.pcbr for S0h), `fill` when it leaves model.json
    if not bad and leakfree_s0:
        outsj = [pj("board.pcbr"), pj("human.routes"), pj("human_stats.json")]
        sigj = _sig([orig, ingest, os.path.join(HERE, "oracle.py"), os.path.join(HERE, "pcbr_io.py")])
        if not fresh("S0j", sigj, outsj):
            os.makedirs(jd, exist_ok=True)
            if os.path.exists(pj("model.json")):
                os.remove(pj("model.json"))
            dtj = 0.0
            with kicad_lock():
                # pass 1 on the judge side: a crashed run (signal, rc 75) runs again (_run_pass1)
                rc, out, err, dt_ = _run_pass1([_kicad_py(), ingest, "ref", orig, jd, "--id", bid], lim["S0"], _env_kicad(),
                                               log, meta, "S0j", clean=(pj("model.json"),),
                                               aside=(pj("board.pcbr.before_fill"), pj("board_neck.pcbr.before_fill")))
                dtj += dt_
                if rc == 0 and os.path.exists(pj("model.json")):
                    rc, out, err, dt_ = _run_fill(ingest, jd, lim["S0"], _env_kicad(), log, meta, "S0j")
                    dtj += dt_
            okj = rc == 0 and all(os.path.exists(o) for o in outsj)
            mark("S0j", sigj, okj, dtj, rc=rc, judge_dir=jd)
            if not okj:
                bad = "judge side (S0j, ingest ref) failed rc=%s: %s" % (rc, (err or out or "")[-600:])
    board_file = p("board.pcbr")
    # stage limits by board size: multilayer boards (PW-M) and very large two-layer boards get the
    # 10-minute limits, two-layer boards the 60-second ones (M1)
    n_pads, n_layers = _count_pads(board_file) if not bad else (0, 0)
    tier = "medium" if (n_layers > 2 or n_pads > LARGE_2L_PADS) else "small"
    if tier == "medium":
        lim = dict(LIMITS_M)
        lim.update(limits or {})
    meta["tier"] = tier
    meta["pads"] = n_pads
    meta["limits"] = lim
    t_det = S0_NOM[tier]   # deterministic board clock (S5 / repair budgets), see S0_NOM

    # ---- S0h human trim (judge side: like-for-like WL; not counted in the board time), on the judge's board.pcbr
    if not bad:
        sigh = _sig([pcbr, pj("board.pcbr"), pj("human.routes")])
        if not fresh("S0h", sigh, [pj("human_trim.routes")]):
            if os.path.getsize(pj("human.routes")) > 0:
                # the judge's own call (MERGED.md P1): in the judge dir, exempt from check_router_call
                rc, out, err, dt = _run([pcbr, "opt", pj("board.pcbr"), pj("human.routes"), pj("human_trim.routes")],
                                        lim["S0h"], dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"), log,
                                        cwd=jd)
                mark("S0h", sigh, os.path.exists(pj("human_trim.routes")), dt, rc=rc)

    # ---- S3 detail (+ one re-run with vias allowed on nets left open on a zero-via board)
    if not bad:
        sig3 = _sig([pcbr, board_file]) + ("|adapt" if S3_ADAPT and S3_CAP_REF.get(tier) else "") + _arm_sig() + MODE_SIG
        outs3 = [p("detail.routes")]
        if fresh("S3", sig3, outs3):
            t_board += stages["S3"]["s"]
            if stages["S3"].get("board_file"):
                board_file = stages["S3"]["board_file"]
        else:
            cmd = [pcbr, "detail", board_file, p("detail.routes"), "--threads", str(threads),
                   "--time-limit", str(lim["S3"] * 0.75)]
            rc, out, err, dt = _run_router(cmd, _s3_kill(lim["S3"] * 0.75), _env_rust(), log, wd)
            total = dt
            extra = {}
            # OR over every S3 run of the board (the vcap rerun replaces the file); our own wall kill counts too
            bs3 = _backstop(p("detail.routes")) | (1 if err == "timeout" else 0)
            open_nets = _read_open(p("detail.routes"))
            if rc in (0, 1) and open_nets:
                bv = p("board_v.pcbr")
                n = _rewrite_vcap(board_file, bv, open_nets)
                if n:
                    os.replace(p("detail.routes"), p("detail_strict.routes"))
                    cmd = [pcbr, "detail", bv, p("detail.routes"), "--threads", str(threads),
                           "--time-limit", str(lim["S3"] * 0.75)]
                    rc, out, err, dt = _run_router(cmd, _s3_kill(lim["S3"] * 0.75), _env_rust(), log, wd)
                    bs3 |= _backstop(p("detail.routes")) | (1 if err == "timeout" else 0)
                    total += dt
                    extra = {"vcap_opened": n, "open_strict": len(open_nets)}
                    if rc in (0, 1) and os.path.exists(p("detail.routes")):
                        board_file = bv
                    else:
                        os.replace(p("detail_strict.routes"), p("detail.routes"))
            ok = rc in (0, 1) and os.path.exists(p("detail.routes"))
            if ok and S3_ADAPT and S3_CAP_REF.get(tier) and _open_time(p("detail.routes")):
                k3_ = WORK_PER_REF_S[tier]["S3"]
                # the base run(s) stay on t_det; the extra runs are reported (t_det_extra_s3), not charged to S5
                # and the repair loop, so a board's S5 / S6 budgets do not shrink because S3 got more time
                base_ref = _ref_s(p("detail.routes"), dt, k3_) + (_ref_s(p("detail_strict.routes"), 0.0, k3_) if extra.get("vcap_opened") else 0.0)
                best_oc = _stat_f(p("detail.routes"), "open_connections", 0.0)
                spent, steps = base_ref, []
                for mult in S3_STEPS:
                    tlx = lim["S3"] * 0.75 * mult
                    if spent + tlx / k3_ > S3_CAP_REF[tier]:
                        steps.append({"mult": mult, "skipped": "cap %.0f ref-s" % S3_CAP_REF[tier]})
                        break
                    outx = p("detail_x%g.routes" % mult)
                    rcx, _, errx, dtx = _run_router([pcbr, "detail", board_file, outx, "--threads", str(threads), "--time-limit", str(tlx)],
                                                    _s3_kill(tlx), _env_rust(), log, wd)
                    bs3 |= _backstop(outx) | (1 if errx == "timeout" else 0)
                    total += dtx
                    if rcx not in (0, 1) or not os.path.exists(outx):
                        steps.append({"mult": mult, "rc": rcx})
                        break
                    wx = _ref_s(outx, dtx, k3_)
                    spent += wx
                    oc = _stat_f(outx, "open_connections", None)
                    # not `kept`: that name is run_board's --from-stage set, which fresh() reads (G, box run 3:
                    # every board with a kept rerun crashed in fresh("S5") when the name held a bool)
                    better = oc is not None and oc < best_oc
                    steps.append({"mult": mult, "open_connections": oc, "ref_s": round(wx, 2), "kept": better})
                    if not better:
                        break
                    if not os.path.exists(p("detail_base.routes")):
                        shutil.copyfile(p("detail.routes"), p("detail_base.routes"))
                    shutil.copyfile(outx, p("detail.routes"))
                    best_oc = oc
                    if not _open_time(outx):
                        break
                extra["s3_adapt"] = steps
                extra["t_det_s"] = round(base_ref, 3)
                extra["t_det_extra_s3"] = round(spent - base_ref, 3)
            if bs3:
                extra["backstop"] = 1
            mark("S3", sig3, ok, total, rc=rc, board_file=board_file if board_file != p("board.pcbr") else None,
                 open=len(_read_open(p("detail.routes"))), **extra)
            t_board += total
            if not ok:
                bad = "detail failed rc=%s: %s" % (rc, (err or "")[-600:])
    k3, k5 = WORK_PER_REF_S[tier]["S3"], WORK_PER_REF_S[tier]["S5"]
    meta["work_per_ref_s"] = {"S3": k3, "S5": k5}
    if not bad:
        # S3 on the deterministic board clock: its work-clock seconds (C 7034e77) in reference seconds
        if "t_det_s" in stages.get("S3", {}):
            t_det += stages["S3"]["t_det_s"]
            meta["t_det_extra_s3"] = stages["S3"].get("t_det_extra_s3")
        else:
            t_det += _ref_s(p("detail.routes"), stages.get("S3", {}).get("s", 0.0), k3)
            if stages.get("S3", {}).get("vcap_opened"):
                t_det += _ref_s(p("detail_strict.routes"), 0.0, k3)

    # ---- S5 opt (limits from the deterministic board clock t_det, not the wall)
    if not bad:
        if tier == "small" and "S5" not in (limits or {}):
            # what S3 left of the 60 s (S6 takes about 5 s on these boards), 15..30 s; up to 45 s
            # when S3's via count is over the human's (criterion 3: PW-T2 0088 reaches 1 via of 1
            # at a 36 s opt limit, 2 at 24 s on a loaded machine)
            # (HUMAN_REF only; leak-free: S5_CAP_SMALL on every board)
            cap = (45.0 if _vias_over(wd) else 30.0) if HUMAN_REF else S5_CAP_SMALL
            lim["S5"] = min(cap, max(15.0, 52.0 - t_det))
        elif tier == "medium" and "S5" not in (limits or {}) and stages.get("S3", {}).get("open"):
            # nets left open by S3: S5 completes them from the detail copper and needs time for
            # it (PW-M 0673: 0 of 15 nets in 96 s, 13 of 15 in 250 s); it gets what is left of
            # the board budget after S6's reserve
            lim["S5"] = min(400.0, max(LIMITS_M["S5"], BOARD_BUDGET[tier] - t_det - S6_RESERVE))
        tl5 = opt_time_limit(lim["S5"] * 0.8, tier)
        # the human files are S5 inputs only under HUMAN_REF (_opt_env, _vias_over); leak-free the glue never names them
        sig5 = _sig([pcbr, board_file, p("detail.routes")] + ([p("human_trim.routes"), p("human_stats.json")] if HUMAN_REF else [])
                    + [os.path.join(HERE, "plan_nets.py")]) + "|S5=%d|K5=%.2f" % (round(lim["S5"]), k5) + _arm_sig() + MODE_SIG
        if fresh("S5", sig5, [p("opt.routes")]):
            t_board += stages["S5"]["s"]
            if stages["S5"].get("board_file"):
                board_file = stages["S5"]["board_file"]
            t_det += stages["S5"]["t_det_s"] if "t_det_s" in stages["S5"] else _ref_s(p("opt.routes"), stages["S5"]["s"], k5)
        else:
            cmd = [pcbr, "opt", board_file, p("detail.routes"), p("opt.routes"), "--time-limit", "%.1f" % tl5]
            env = _opt_env(wd, p("detail.routes"), meta)
            # the --time-limit is work seconds; S5's wall backstop is S5_BACKSTOP x it, so the kill comes later
            rc, out, err, dt = _run_router(cmd, tl5 * S5_BACKSTOP + 60, env, log, wd)
            ok = rc in (0, 1) and os.path.exists(p("opt.routes"))
            # read before a fallback copies detail.routes over it; our own wall kill is a backstop too
            bs5 = _backstop(p("opt.routes")) if ok else (1 if err == "timeout" else 0)
            if not ok:
                # opt is an improvement stage: sign off the detail routes rather than lose the board
                shutil.copyfile(p("detail.routes"), p("opt.routes"))
                meta["opt_fallback"] = "rc=%s %s" % (rc, (err or "")[-300:])
            t5 = _ref_s(p("opt.routes"), dt, k5)
            extra5 = {}
            if ok and os.environ.get("PCBR_H_RETRY") == "1" and not HUMAN_REF:
                # h_retry's trigger and ranking read the human's vias / WL (H c2d8e0b: measurement only)
                meta["h_retry"] = "skipped: reads the human's numbers, runs only with PCBR_HUMAN_REF=1"
            elif ok and os.environ.get("PCBR_H_RETRY") == "1":
                # criterion-3 retry (H, py/h_retry.py; API.md 2026-11-14 H -> D), off by default: None when S5's
                # result passes C3, else S3 + S5 variants and the best complete one replaces detail.routes /
                # opt.routes in wd (the old ones kept as *_base.routes)
                import h_retry
                rr = h_retry.retry(wd, board_file, pcbr, threads)
                if rr is not None:
                    meta["h_retry"] = rr
                    dt += rr.get("seconds") or 0.0
                    t5 += rr["ref_s"] if "ref_s" in rr else (rr.get("work_s") or 0.0) / k5
                    if rr.get("board_file"):
                        board_file = rr["board_file"]
                        extra5["board_file"] = board_file
            if bs5:
                extra5["backstop"] = 1
            mark("S5", sig5, True, dt, rc=rc, t_det_s=round(t5, 3), **extra5)
            t_board += dt
            t_det += t5

    meta["t_det_before_s6"] = round(t_det, 2)

    # ---- S6 sign-off
    row = None
    apply_fail = {}   # the failure row's apply fields when the sign-off failed after its apply ran more than once
    if not bad:
        sig6 = _sig([board_file, p("opt.routes"), os.path.join(HERE, "signoff.py"), os.path.join(HARNESS, "evaluate.py"),
                     pj("human_trim.routes")]) + _arm_sig() + MODE_SIG
        if fresh("S6", sig6, [p("row.json")]):
            # the baseline candidate's own row (row.json may hold a generator's kept result)
            with open(p("row_base.json") if os.path.exists(p("row_base.json")) else p("row.json"), encoding="utf-8") as f:
                row = json.load(f)
            for k in LEDGER_KEYS:
                row.pop(k, None)
        else:
            t0 = time.time()
            w0 = LOCK_WAIT["s"]
            try:
                with kicad_lock():
                    row = signoff.signoff(wd, orig, p("opt.routes"), ref_cache=ref_cache, ref_from=ref_from,
                                          time_s=t_board, out=None, judge_dir=jd)
                ok = True
                s6_tries = row.get("apply_attempts")
            except Exception as e:  # keep the board in the table with its cause
                bad = "signoff failed: %r" % (e,)
                ok = False
                s6_tries = getattr(e, "tries", None)
                apply_fail = _apply_retried(s6_tries)
            _note_apply(meta, "S6", s6_tries)
            dt = time.time() - t0
            rep = None
            # a loop finishes a handful of nets; hundreds of open connections are S2/S3's to solve
            if ok and repair and not _clean(row) and (row.get("unconnected") or 0) <= REPAIR_MAX_UNC:
                # deterministic: the budget left on t_det (the first sign-off at its nominal seconds)
                budget = BOARD_BUDGET[tier] - (t_det + S6_NOM[tier])
                row, rep = repair_loop(wd, orig, board_file, pcbr, row, lim, budget, ref_cache, ref_from, log, meta,
                                       s6_nom=S6_NOM[tier], k5=k5, judge_dir=jd)
            dt = time.time() - t0 - (LOCK_WAIT["s"] - w0)
            mark("S6", sig6, ok, dt - ((row or {}).get("t_ref_judge_s") or 0), repair=rep, lock_wait_s=round(LOCK_WAIT["s"] - w0, 2))
    if row is None:
        row = {"board": p("out.kicad_pcb"), "error": bad or "no result", "time_s": round(t_board, 2)}
        row.update(apply_fail)
    row["id"] = board_id
    row["orig"] = orig
    row["human_ref"] = HUMAN_REF   # True: a measurement run that read the human's numbers (PCBR_HUMAN_REF=1)
    arm = {k: os.environ[k].strip() for k in ARM_ENV if os.environ.get(k, "").strip()}
    if arm:   # a P3 arm (seed / price); absent on the default run
        row["arm"] = arm
        row["arm_lambda_mm"] = _lambda_mm()
    row["lock_wait_s"] = round(LOCK_WAIT["s"], 2)
    if not bad and row.get("unconnected") is not None:
        # the deterministic board clock at the end (S0 nominal + S3 + S5 + the first sign-off nominal + the repair
        # loop's deterministic spend); generators' caps and the medium tier's extra run read it (MERGED 2.9 / 2.10)
        row["t_det_s"] = round(t_det + S6_NOM[tier] + (row.get("t_repair_det_s") or 0.0), 2)
    # REVIEW_BACKSTOP.md step 2: the wall-backstop flags of every run of the board, OR-ed: S3 = every `pcbr detail`
    # run (strict, vcap rerun, adaptive steps; S2's cut is S3's STAT backstop, C), S5 = every `pcbr opt` run (S5 and
    # the S6 repair loop). A flagged row is a failed row in G's tables and byte comparisons. With generators, the
    # ledger ORs them over every candidate of the board as well.
    row["s3_backstop"] = 1 if (stages.get("S3") or {}).get("backstop") else 0
    row["s5_backstop"] = 1 if ((stages.get("S5") or {}).get("backstop")
                               or any(h.get("backstop") for h in ((stages.get("S6") or {}).get("repair") or []))) else 0
    row["stage_s"] = {k: v.get("s") for k, v in stages.items()}
    row["pipeline"] = {k: {kk: vv for kk, vv in v.items() if kk not in ("sig",)} for k, v in stages.items()}
    # detail / opt summaries from their routes STATs
    for name, key in (("detail.routes", "detail_stats"), ("opt.routes", "opt_stats")):
        if os.path.exists(p(name)) and key not in row:
            row[key] = {k: v for k, v in signoff.routes_stats(p(name)).items() if not k.startswith("log")}
    if candidate is None:
        # ---- whole-board candidates and the ledger (MERGED.md 2.2, P4): the baseline candidate is signed off above
        # and never changed below; each generator runs after it on its own clock and budget
        with open(p("row_base.json"), "w", encoding="utf-8") as f:
            json.dump(row, f, indent=1)
        row = ledger(row, dict(orig=orig, wd=wd, jd=jd, board_id=board_id, pcbr=pcbr, threads=threads, ref_cache=ref_cache,
                               ref_from=ref_from, limits=limits, ingest=ingest, tier=meta.get("tier"), lim=lim,
                               stages=stages, meta=meta, bad=bad), log)
    with open(p("row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    meta["log"] = log
    with open(p("pipeline.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    return row


def _kicad_py():
    from kicad_env import KICAD_PY
    return KICAD_PY


def _parse_limits(s):
    out = {}
    for kv in (s or "").split(","):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k.strip()] = float(v)
    return out


def run_one_lockfair(board, run_root, cmd_tmpl, threads, timeout):
    """bench.run_one with the board's KiCad-lock wait (<wd>\\lock_wait.json, written by run_board) added
    to its timeout: a board waiting for another board's KiCad step is not killed for it."""
    import bench
    bid = board["id"]
    wd = os.path.join(run_root, "boards", bid)
    os.makedirs(wd, exist_ok=True)
    cmd = cmd_tmpl.format(py=sys.executable, router=bench.ROUTER, pcb=board["pcb"], dir=wd, id=bid, threads=threads)
    lw_path = os.path.join(wd, "lock_wait.json")
    if os.path.exists(lw_path):
        os.remove(lw_path)
    t0 = time.time()
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    timed_out = False

    def waited():
        try:
            with open(lw_path, encoding="utf-8") as f:
                return float(json.load(f).get("lock_wait_s", 0.0))
        except (OSError, ValueError):
            return 0.0

    with open(os.path.join(wd, "bench.log"), "w", encoding="utf-8", errors="replace") as log:
        log.write("cmd: %s\n" % cmd)
        log.flush()
        p = subprocess.Popen(plat.argv(cmd), stdout=log, stderr=subprocess.STDOUT, env=env, shell=False)
        rc = None
        while rc is None:
            try:
                rc = p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                if time.time() - t0 - waited() > timeout:
                    timed_out = True
                    plat.kill_tree(p.pid)
                    try:
                        rc = p.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        rc = -9
    wall = time.time() - t0
    rowp = os.path.join(wd, "row.json")
    row = None
    if os.path.exists(rowp) and os.path.getmtime(rowp) >= t0 - 1:
        row = bench.read_json(rowp)
    if row is None:
        tail = ""
        try:
            with open(os.path.join(wd, "bench.log"), encoding="utf-8", errors="replace") as f:
                tail = f.read()[-1500:]
        except OSError:
            pass
        row = {"error": "timeout" if timed_out else "crash rc=%s (no fresh row.json)" % rc, "tail": tail, "crash": True}
    row["id"] = bid
    row["bench_rc"] = rc
    row["bench_wall_s"] = round(wall, 2)
    row["bench_timed_out"] = timed_out
    row.setdefault("lock_wait_s", round(waited(), 2))
    if row.get("time_s") is None:
        row["time_s"] = round(wall - row["lock_wait_s"], 2)
    for k, v in board.items():
        if k not in row and k != "pcb":
            row[k] = v
    bench.augment(row, wd)
    return row


def batch_main(argv):
    """J boards at a time; each board is a `pipeline.py` process with T threads (J x T <= 16);
    KiCad steps are serialised by kicad_lock. Rows, TABLE.md and CENSUS.md through bench.py."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import codecopy
    if not codecopy.is_frozen(HERE):
        # a batch never imports the live working tree: the code is copied next to the exe at start and the
        # whole batch (this process and every board) runs from that copy (py\codecopy.py)
        ap0 = argparse.ArgumentParser(add_help=False)
        ap0.add_argument("--pcbr")
        ap0.add_argument("--fr")
        k, _ = ap0.parse_known_args(argv)
        exe = os.path.abspath(k.pcbr or PCBR_DEFAULT)
        extra = [] if k.pcbr else ["--pcbr", exe]
        if not k.fr:
            extra += ["--fr", os.path.join(os.path.dirname(ROUTER), "baseline", "fr_pcbworld_rows.jsonl")]
        return codecopy.relaunch("pipeline.py", ["batch"] + list(argv) + extra, exe)
    code = codecopy.info(HERE)
    import bench
    ap = argparse.ArgumentParser(prog="pipeline.py batch")
    ap.add_argument("boards")
    ap.add_argument("run_root")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--threads", type=int, default=5)
    ap.add_argument("--layers", type=int)
    ap.add_argument("--only")
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--pcbr")
    ap.add_argument("--limits")
    ap.add_argument("--from-stage", choices=STAGES)
    ap.add_argument("--timeout", type=int, default=None,
                    help="per-board timeout, s (default: %d for a set with hard-tier boards, else %d)" % (HT_TIMEOUT, PW_TIMEOUT))
    ap.add_argument("--fr", default=None)
    ap.add_argument("--results")
    ap.add_argument("--title")
    a = ap.parse_args(argv)
    if a.jobs * a.threads > 16:
        print("jobs x threads must be <= 16")
        return 2
    boards = bench.load_boards(a.boards, a.layers, a.only.split(",") if a.only else None)
    if a.timeout is None:
        # REVIEW_BACKSTOP.md step 2: a set with hard-tier boards (the checker-path boards; bench's "hardtier" rule)
        # gets criterion 5's hour, above the new S3 kill; PW sets keep theirs
        a.timeout = HT_TIMEOUT if any("hardtier" in str(b.get("pcb", "")).lower() for b in boards) else PW_TIMEOUT
    os.makedirs(a.run_root, exist_ok=True)
    rows_path = os.path.join(a.run_root, "rows.jsonl")
    done, _ = bench.load_rows(rows_path)
    todo = [b for b in boards if a.redo or b["id"] not in done]
    todo.sort(key=lambda b: -(os.path.getsize(b["pcb"]) if os.path.exists(b["pcb"]) else 0))  # largest first
    pcbr = os.path.abspath(a.pcbr or PCBR_DEFAULT)
    tmpl = '"{py}" "%s" "{pcb}" "{dir}" --id "{id}" --threads {threads} --pcbr "%s"' % (os.path.abspath(__file__), pcbr)
    if a.limits:
        tmpl += " --limits " + a.limits
    if a.from_stage:
        tmpl += " --from-stage " + a.from_stage
    lock = threading.Lock()

    def work(b):
        row = run_one_lockfair(b, a.run_root, tmpl, a.threads, a.timeout)
        row["code_git"], row["code_dirty"] = code.get("git"), code.get("dirty")
        row["code_hash"], row["code_dir"] = (code.get("hash") or "")[:12], code.get("py_dir")
        with lock:
            with open(rows_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps({"id": b["id"], "all4": row.get("all4"), "c1": row.get("c1_complete"), "unc": row.get("unconnected"),
                              "excess": row.get("excess_drc"), "vias": row.get("vias"), "vias_ref": row.get("vias_ref"),
                              "wl": row.get("wl_mm"), "wl_ref_ll": row.get("wl_ref_trim_mm"), "time_s": row.get("time_s"),
                              "error": row.get("error")}), flush=True)

    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        list(ex.map(work, todo))
    bench.write_tables(a.run_root, a.boards, a.layers, a.fr or bench.DEFAULT_FR, a.results, a.title)
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "batch":
        sys.exit(batch_main(sys.argv[2:]))
    ap = argparse.ArgumentParser()
    ap.add_argument("orig")
    ap.add_argument("workdir")
    ap.add_argument("--id")
    ap.add_argument("--pcbr")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--from-stage", choices=STAGES)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--ref-cache")
    ap.add_argument("--ref-from")
    ap.add_argument("--ingest", help="S0 script (default py\\ingest.py)")
    ap.add_argument("--limits", help="stage limits in s, e.g. S3=300,S5=90")
    a = ap.parse_args()
    row = run_board(a.orig, a.workdir, a.id, a.pcbr, a.threads, a.from_stage, a.force, a.ref_cache, a.ref_from,
                    limits=_parse_limits(a.limits), ingest=a.ingest)
    keys = ("completion", "unconnected", "excess_drc", "vias", "vias_ref", "wl_mm", "wl_ref_mm", "wl_ref_trim_mm",
            "c1_complete", "c2_drc_clean", "c3_vias_wl", "all4", "time_s", "error")
    print(json.dumps({k: row.get(k) for k in keys}))


if __name__ == "__main__":
    main()
