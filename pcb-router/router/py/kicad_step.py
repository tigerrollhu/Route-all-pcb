"""One helper for every KiCad process (judge repo design\\CRASH_RETRY_FABLE.md 1.1-1.12, with the director's rulings of
its section 7; the records as pcb-family\\judge_freeze\\JUDGE_MERGED.md section 2 has them, which wins where they
differ). Standard library only (and plat.py), so KiCad's own python can import it too.

  kicad_step.run(step, argv, reports, watch=(), timeout=None, no_rerun=(), ok_rcs=(0,), env=None) -> (stdout, stderr)

runs one step: one KiCad program (argv[0]: KiCad's python or kicad-cli) that must write its `reports`.
- **Every attempt is the same call** (1.3): argv, env (default harness kicad_env(), computed once), no cwd, the
  step's time limit, stdout / stderr captured as text (UTF-8, bad bytes replaced). The first attempt is the call the
  step made before this helper.
- **An attempt passes** (1.4) when it ends inside its time limit with a status in `ok_rcs` (0; ruling 4: the judge
  side may add a status KiCad documents as "violations found") and every report can be read (a .json report parses,
  another one is not empty). Else its cause is the first of: `timeout` (the whole process tree is killed,
  plat.kill_tree), `signal` (status < 0, or 0xC0000000 and up: a Windows fault; ingest._crash_rc's test), `exit`,
  `no_report`.
- **Bound** (1.5, ruling 2): a failed attempt runs again whatever its cause, KICAD_TRIES = 3 attempts in all; no
  further attempt after a status in `no_rerun`, or when a command-line input changed.
- **Around the attempts** (1.6). Before attempt 1: the size and mtime of every existing file named on the command line
  (reports aside), the bytes of the .kicad_pro / .kicad_prl / .kicad_dru next to every .kicad_pcb among them, the
  names in each `watch` folder, and with PCBR_KICAD_JOBDIR the bytes under <JOBDIR>\\config and <JOBDIR>\\cache
  (either folder missing: KicadJobDirError, no attempt starts; kcfg's layout <job>\\board|judge\\config|cache needs
  JOBDIR = the side's own folder). Before every attempt the reports are removed. After a failed one: its stdout / stderr, the reports it left and every
  new name in a watch folder (but KEEP_NAMES and a *.kicad_fail.json, design 1.8) go to <folder of the first report>\\kicad_fail\\<step>_try<k>[_n]\\ (moved, never deleted);
  a changed or missing project file in a watch folder is written back (the attempt's version kept under restored\\),
  outside one it is only recorded; a changed command-line file ends the step (input_changed); config and cache are put
  back to the noted bytes (the attempt's files kept under jobdir_config\\ / jobdir_cache\\); one stderr line; then
  RETRY_WAIT_S = 10 s (ruling 8: held inside the KiCad lock, which the caller holds) before the next attempt.
- **After the last failed attempt** (1.7): KicadStepError (a RuntimeError) with the step's record (.record) and its
  failure record (.fail, fail_record: the cause is the first failed attempt's, ruling 2: fixed at run time, never
  changed).
- **Records** (JUDGE_MERGED 2.2, 2.6). Attempt (attempt_record): {try, rc, timeout, s, report, cause}, + err (the last
  300 characters of stderr) and after ({moved, inputs, config, cache, wait_s}, design 1.6 c) when it failed; rc is
  null when our time limit ended it, a Windows fault stays unsigned. Step: {step, where, call_id, ok, tries, failed_s}. Failure
  (fail_record): {process, where, step, rcs, cause, tries}. Every step record goes to the process list STEPS and to
  each open context of the calling thread (keep(); S0 / S0j's own code keeps theirs the same way). `where` is the
  innermost context's that has one. One entry per attempt in _run's form plus the step ({cmd, rc, s, result, stderr,
  step}) goes to the innermost context's `entries` list (pipeline.json's log), when one is given. Log file: one JSON
  line at each attempt's start ({step, where, call_id, try}) and end (+ rc, cause, s), no paths, to the context's log,
  else next to the first report.
- **call_id** (coordinator 11-17 02:2x; JUDGE_MERGED 2.4 "per step per row", 2.5, 5.9): every run() call has one,
  new_call_id() (32 hex digits, uuid4: not repeated in any process of a row, so two calls that write the same
  (step, where), the bench's strict_drc on our board and on the human's, the hard tier's two (drc, hard), are told
  apart). It is on the step record ({step, where, call_id, ok, tries, failed_s}), on the records file's start and
  end lines and on the log file's lines (Line 32, ruled 11-17 11:10); the attempts of one call share it. An inner=True step hands its call_id to its program in
  PCBR_KICAD_CALL_ID (CALL_ENV) with PCBR_KICAD_RECORDS; a run() in that program (fab_floor's fab_drc) takes it, so
  every inner record carries the outer call's call_id, over all the outer call's attempts (its starts are counted by
  name, as before); the program's own children get neither variable. An inner record without one gets the outer
  call's. S0 / S0j's own runs (pipeline) take one per step and pass it to started / ended and to their record. A cut
  record (cut_record) has its start lines' call_id (null when they carry none: lines of a helper older than this).
- **Time** (1.10 as ruling 1 has it): a step's failed_s is the time from its start to the start of its passing attempt
  (the whole step when none passes): failed attempts, checks and waits. It stays in every time the caller measures, as
  before this helper (C5 counts what the user waits); FAILED["s"] sums it over the process and is written to
  FAILED["path"] (kicad_failed.json) as it grows, as a record only.
- **Start order** (JUDGE_MERGED 2.5; check finding 丙-12): a step's record joins STEPS and the contexts when the step
  starts and is filled in as its attempts run, so the lists are in start order also when a step runs inside another.
- **Records file** (check finding 乙-1): with RECORDS["path"] set (run_board: <wd>\\kicad_records.jsonl), one JSON line
  at each attempt's start ({start, where, call_id, try, t}; started()), one at its end ({end, where, call_id, try, attempt}; ended(),
  check B 乙 N1) and one with each step record when the step ends ({record}), so a row written after the process
  died can carry what it did, the step running at its end included (dead_row, read_steps, read_records).
- **Inner steps** (design 1.8; check findings 乙-3, 乙-4): run(..., inner=True) for a step whose program runs KiCad steps
  itself (fab_floor and its fab_drc). Its records file <first report>.kicad_records.jsonl is made empty before attempt 1
  and named to every attempt in PCBR_KICAD_RECORDS; the program's helper writes its lines there (its own children do
  not get the variable), and starts no attempt of a step that has 3 starts in that file already (JUDGE_MERGED 2.4: at
  most 3 starts per step per row, over every place that retries). Before each outer attempt the helper writes an outer
  line {outer, try, t} there. When the outer step ends, passed or failed, every inner record in the file joins this
  process's records after the outer one's, in the file's order (its `where` the caller's when it has none);
  KicadStepError.inner lists them. An inner step that an outer attempt's timeout or crash cut off gets its record too
  (check B 乙 N2; cut_record: its ended attempts, then the cut one with rc null and the outer attempt's cause and
  timeout). fail_records() is the failure record over several records of one step.
- **S0 / S0j's own reruns** (director 11-16 on check finding 乙-5: JUDGE_MERGED 3.4 applies to them): job_snapshot()
  before a step's first attempt, job_restore() before every rerun: config and cache put back, then each folder's
  listing hash (3.2) checked against the note; a failed check means no rerun.
- **The user's own KiCad config** (JUDGE_MERGED 3.4: our KiCad processes never read or write the user's KiCad
  folders; after each run their files are compared, and a difference stops further KiCad starts until the director
  clears it; the director's 11-16 17:2x PC rule; coordinator 17:58). On every platform (USER_CFG_WIN; Linux from 11-17 01:58) harness
  kicad_env.user_config_state() is taken before every attempt and compared after it, with that state and with the first
  state the process took (USER_CFG_BASE: 3.4's "recorded" state, so a change made between two attempts is seen too).
  A non-empty list: no further attempt; the attempt record keeps its 2.2 cause and lists the files in
  `user_config`; the step record is not ok; KicadRunStop("user_config_changed") with the step record as .step_record
  (a stop, not KicadStepError: no failure row); USER_CFG_STOP is set and every later run() of the process is refused
  before any attempt (cleared only by hand). A harness without the two functions (judge master): no check, one stderr
  note per process. S0 / S0j's own runs (pipeline._s0_try) take the same check through user_cfg_refuse / user_cfg_take
  / user_cfg_check / user_cfg_stop (coordinator 23:49).
- **Why a step stopped** (J2's R2-14, coordinator 11-17 00:1x): the attempt after which a step that did not pass ran
  no further attempt carries `stop_cause`, one of STOP_CAUSES: input_changed (a command-line file changed),
  no_rerun (a status in `no_rerun`), tries_used (KICAD_TRIES attempts run), row_starts_used (3 starts of the step in
  this row, inner steps), user_config_changed (also on an attempt that passed); S0 / S0j's own runs (pipeline) also
  put_back_failed; a step its process's end cut off (cut_record) process_ended. after.inputs still lists every
  changed input, a project file outside the watch folders included, which does not stop a step.
- **Replay record** (AUDIT_MERGED M26 U, K 11-17; final v2 F10 (b); coordinator 11-17 after M47 and on K-L20): before a
  step's first attempt, replay_pre takes the stat of every file it loads (input_files), in memory only, no content read
  (the content is proven by the job's KEEP.json, judge run_set.keep_job); a step that ends without a
  passing attempt (not a stop for the user's own config) writes <dir of its first report>\\kicad_fail\\<step>_replay.json
  (write_replay: the call, its environment by RECORD_PREFIXES, the inputs before its first attempt and after its last,
  the job's config and cache as before its first attempt). S0 / S0j's own retries write it too (pipeline._s0_replay).
  replay_attempt runs one attempt of that call (run_set.py kind8); a step that passes writes nothing.
- **Test hook** (1.12; MERGED.md Q2 2.5.5's forced-crash arm): PCBR_TEST_KICAD_FAIL=<folder> with
  PCBR_TEST_KICAD_PLAN=<step>:<cause>:<n>[,...] (cause signal / exit / no_report): attempt k <= n of a planned step is
  a stand-in python process when the marker <folder>\\<step>.try<k> does not exist yet. The marker is made first and
  holds {step, try, cause, where, pid, t}, so a driver can check the planted pattern against the row's records: with a
  fresh folder and n = 1, exactly one attempt of the run is planted, the first of the first step of that name (S0 /
  S0j's steps included, plan_cmd). Unset (every production run): no effect. Keep the folder outside the watch folders.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

KICAD_TRIES = 3        # v2 3.4: the failed step rerun alone up to 2 times
RETRY_WAIT_S = 10      # ruling 8: before a rerun, inside the KiCad lock
JOBDIR_ENV = "PCBR_KICAD_JOBDIR"   # ruling 7: set by E1's launcher for every job
TEST_FAIL_ENV = "PCBR_TEST_KICAD_FAIL"
TEST_PLAN_ENV = "PCBR_TEST_KICAD_PLAN"
SHARE_ENV = "PCBR_KICAD_RECORDS"   # the records file of the inner=True step that started this process
CALL_ENV = "PCBR_KICAD_CALL_ID"    # the call_id of the inner=True step that started this process (coordinator 11-17 02:2x)
GUARD_CHILD_ENV = "PCBR_KICAD_STEP_CHILD"   # the mark of a program this helper starts (its call_id): KiCad's own
                                            # Python lets a start by the pack run only with it (judge harness/kicad_guard.py,
                                            # JUDGE_MERGED 2.1; coordinator 11-17 12:5x on J's line 34)
RECORDS_SUFFIX = ".kicad_records.jsonl"   # an inner=True step's records file, next to its first report
PROJECT_EXTS = (".kicad_pro", ".kicad_prl", ".kicad_dru")
FAIL_DIR = "kicad_fail"   # the evidence folder next to a step's first report (design 1.6 c1); S0's put-back uses it too
KEEP_NAMES = (FAIL_DIR, "kicad_steps.jsonl", "kicad_failed.json", "kicad_records.jsonl")   # never moved out of a
# watch folder; nor a step's failure record left for its caller (design 1.8: fab_floor's), nor an inner step's records
KEEP_SUFFIX = (".kicad_fail.json", RECORDS_SUFFIX)
WIN_FAULT = 0xC0000000
STOP_CAUSES = ("input_changed", "no_rerun", "tries_used", "row_starts_used", "user_config_changed", "put_back_failed",
               "process_ended")   # an attempt's `stop_cause` (module docstring)
JUDGE_SIDE_STEPS = ("ref", "ref_fill", "ref_stats", "ref_drc")   # S0j's and the reference's: outside time_s (2.7)
# the hard-tier judge's records, by their `where` (tools\judge_hard.py KICAD_STEP_NAMES["where"], RULES_GAPS 11-16 17:10;
# test_kicad_step judge_side_hard checks this copy against the judge's constant): judge side, outside time_s (2.7). Its
# step names (side, ref_side, side_ref, drc, ref_drc) overlap the sign-off's own `drc`, so the name cannot tell them
JUDGE_SIDE_WHERES = ("hard",)


def judge_side(r):
    """a step record of the judge side, whose seconds stay outside time_s (JUDGE_MERGED 2.7): S0j's and the reference's
    steps by name (JUDGE_SIDE_STEPS), the hard-tier judge's by `where` (JUDGE_SIDE_WHERES)"""
    return r.get("step") in JUDGE_SIDE_STEPS or r.get("where") in JUDGE_SIDE_WHERES


FAILED ={"s": 0.0, "path": None}   # failed seconds of this process (record only, ruling 1); path: kicad_failed.json
STEPS = []                          # every step record of this process, in start order
RECORDS = {"path": None}            # this process's records file (乙-1; run_board: <wd>\kicad_records.jsonl)
_LOCAL = threading.local()

_STANDIN = (
    "import os, sys\n"
    "cause, reps = sys.argv[1], sys.argv[2:]\n"
    "if cause in ('signal', 'exit'):\n"
    "    for p in reps:\n"
    "        open(p, 'w').write('partial')\n"
    "if cause == 'signal':\n"
    "    if os.name == 'nt':\n"
    "        import ctypes\n"
    "        ctypes.WinDLL('kernel32').SetErrorMode(0x8003)\n"
    "        ctypes.c_int.from_address(0).value\n"
    "    else:\n"
    "        import signal\n"
    "        try:\n"
    "            import resource\n"
    "            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"
    "        except Exception:\n"
    "            pass\n"
    "        os.kill(os.getpid(), signal.SIGSEGV)\n"
    "    sys.exit(70)\n"
    "sys.exit(1 if cause == 'exit' else 0)\n")


class KicadStepError(RuntimeError):
    """A KiCad step that failed after its last attempt; .record is its step record, .process its program
    (process_name), .fail its failure record (fail_record)."""

    def __init__(self, msg, record, process="kicad-python"):
        RuntimeError.__init__(self, msg)
        self.record = record
        self.process = process
        self.fail = fail_record(record, process)
        self.inner = []   # an inner=True step's inner records (they are kept already)
        # the first failed attempt's cause in time order; run() sets it over an inner=True step's inner runs too
        self.first_cause = self.fail.get("cause")


STOP_RC = 79                        # a board process stopped for its environment (KicadRunStop): no row
STOP_FILE = "kicad_run_stop.json"   # <workdir>\\: the stop's record, written by the board process before it exits STOP_RC


class KicadRunStop(BaseException):
    """The run stops for its environment, not for a process of an arm (JUDGE_MERGED 3.6: a judge step refuses to start;
    3.7, 3.8: a job that does not match JENV.json is not scored; A8 and v2 F9 (M02): the stop counts as a look, rows
    already written stay as they are; the director's 18:3x direction on KicadEnvRefused): harness kicad_env() refused
    the step (cause env_refused: its KicadEnvRefused, or check_jenv's "kicad_env refused" RuntimeError, the language of
    3.6), or PCBR_KICAD_JOBDIR names no config / cache folder (KicadJobDirError, cause jobdir_missing). A
    BaseException, so no stage's `except Exception` writes it as the arm's failure row: the board process writes
    STOP_FILE and exits STOP_RC (pipeline.main); the bench raises it again and makes no row (bench.run_one,
    pipeline.run_one_lockfair); a batch starts no further board (pipeline.batch_main: <run_root>\\RUN_STOP.json).
    Also cause user_config_changed: an attempt changed the user's own KiCad config (JUDGE_MERGED 3.4; run()), with
    the step's record as .step_record. .cause, .text, .step, .where, .step_record (None when no step ran)."""

    step_record = None

    def __init__(self, cause, text, step=None, where=None):
        BaseException.__init__(self, text)
        self.cause, self.text, self.step, self.where = cause, text, step, where

    def record(self):
        return {"stop": self.cause, "step": self.step, "where": self.where, "text": self.text}


def env_or_stop(step=None, where=None):
    """harness kicad_env(); its refusal (a KicadEnvRefused, or an error whose text starts "kicad_env refused", as
    check_jenv's RuntimeError) as KicadRunStop("env_refused"); any other error as it is"""
    from kicad_env import kicad_env
    try:
        return kicad_env()
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "KicadEnvRefused" or str(e).startswith("kicad_env refused"):
            raise KicadRunStop("env_refused", "%s: %s" % (type(e).__name__, e), step, where) from e
        raise


def write_stop(wd, e):
    """<wd>\\STOP_FILE: the stop's record, its time and this process's pid"""
    os.makedirs(wd, exist_ok=True)
    with open(os.path.join(wd, STOP_FILE), "w", encoding="utf-8") as f:
        json.dump(dict(e.record(), t=round(time.time(), 3), pid=os.getpid()), f)


def read_stop(wd, t0):
    """the stop record a board process left in <wd> (STOP_FILE written at or after t0, 1 s slack), else None"""
    p = os.path.join(wd, STOP_FILE)
    try:
        if os.path.getmtime(p) < t0 - 1:
            return None
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


USER_CFG_WIN = True   # the switch of the check of the user's own KiCad config: on, on every platform (JM 3.4 bullet 5
#                      "On every platform"; J's line 23, coordinator 11-17 01:58; before: os.name == "nt", so no check on
#                      the box). The tests set it False; the name is kept for them
USER_CFG_STOP = {}               # set by the attempt that changed it: no further KiCad start in this process until
#                                  cleared by hand (JUDGE_MERGED 3.4: "until the director clears it")
USER_CFG_NOTED = []              # the one stderr note of a harness without the check's two functions
USER_CFG_BASE = {}               # {"state": the first state of the user's KiCad config this process took}


def user_cfg_fns():
    """harness kicad_env's (user_config_state, user_config_changes) for run()'s check of the user's own KiCad config
    (JUDGE_MERGED 3.4; coordinator 17:58); None when the switch USER_CFG_WIN is off (the tests) and for a harness without them (judge
    master; judgefix 6b90f29 has them): then one stderr note per process and no check"""
    if not USER_CFG_WIN:
        return None
    try:
        import kicad_env as ke
        return ke.user_config_state, ke.user_config_changes
    except (ImportError, AttributeError):
        if not USER_CFG_NOTED:
            USER_CFG_NOTED.append(round(time.time(), 3))
            sys.stderr.write("kicad_step: the check of the user's own KiCad config is not available: harness kicad_env "
                             "has no user_config_state / user_config_changes (JUDGE_MERGED 3.4)\n")
            sys.stderr.flush()
        return None


def user_cfg_refuse(step, where):
    """before a KiCad start: KicadRunStop("user_config_changed") when an attempt of this process changed the user's own
    KiCad config (USER_CFG_STOP; JUDGE_MERGED 3.4)"""
    if USER_CFG_STOP:
        raise KicadRunStop("user_config_changed", "no KiCad start: " + user_cfg_text(), step, where)


def user_cfg_take(fns):
    """the state of the user's own KiCad config before an attempt (fns: user_cfg_fns()); the process's first one is
    kept in USER_CFG_BASE; None without the check"""
    if not fns:
        return None
    st = fns[0]()
    USER_CFG_BASE.setdefault("state", st)
    return st


def user_cfg_check(fns, before, att, step, where, k):
    """after attempt k: the files of the user's own KiCad config that differ from `before` or from the process's first
    state (USER_CFG_BASE; JUDGE_MERGED 3.4: "compared with the recorded sha256") ([] without the check); a change goes
    into att["user_config"] (the attempt's 2.2 fields and cause are kept) and USER_CFG_STOP"""
    if not fns:
        return []
    now = fns[0]()
    chg = sorted(set(fns[1](before, now)) | set(fns[1](USER_CFG_BASE.get("state", before), now)))
    if chg:
        att["user_config"] = chg
        USER_CFG_STOP.update({"files": chg, "step": step, "where": where, "try": k, "t": round(time.time(), 3)})
    return chg


def user_cfg_clear():
    """the director's clearing (JUDGE_MERGED 3.4, "until the director clears it"): the stop and the process's first
    state go; the next attempt takes them anew. Called by hand only"""
    USER_CFG_STOP.clear()
    USER_CFG_BASE.clear()


def user_cfg_stop(rec, step, where, inner=()):
    """the stop of a step whose attempt changed the user's own KiCad config: KicadRunStop("user_config_changed"),
    .step_record = the step's record (a stop, not the step's failure: no failure row; JUDGE_MERGED 3.4)"""
    st = KicadRunStop("user_config_changed", user_cfg_text(), step, where)
    st.step_record, st.inner = rec, list(inner)
    return st


def user_cfg_text():
    """USER_CFG_STOP in words"""
    s = USER_CFG_STOP
    return ("the user's own KiCad config changed during %s %s try %s: %s (JUDGE_MERGED 3.4: no further KiCad start "
            "until the director clears it)" % (s.get("where") or "-", s.get("step"), s.get("try"), _list(s.get("files") or [])))


class KicadJobDirError(KicadRunStop):
    """PCBR_KICAD_JOBDIR is set but <JOBDIR>\\config or <JOBDIR>\\cache is not a folder: the check and put-back of
    JUDGE_MERGED 3.4 would read nothing and record "same". Raised before any attempt (coordinator 18:34, director
    18:3x: kcfg keeps a job's copies in <job>\\board|judge\\config|cache). A KicadRunStop (cause jobdir_missing; the
    KicadEnvRefused ruling): the run stops, no row."""

    def __init__(self, text, step=None, where=None):
        KicadRunStop.__init__(self, "jobdir_missing", text, step, where)


def _job_root():
    """PCBR_KICAD_JOBDIR, checked: None when unset; KicadJobDirError when its config or cache folder is missing"""
    jd = os.environ.get(JOBDIR_ENV)
    if not jd:
        return None
    missing = [sub for sub in ("config", "cache") if not os.path.isdir(os.path.join(jd, sub))]
    if missing:
        raise KicadJobDirError(
            "kicad_step refused: %s=%s has no folder %s (JUDGE_MERGED 3.4: the job's KiCad config and cache are "
            "checked and put back after a failed attempt; without the folder that check would read nothing and say "
            "\"same\"). No KiCad attempt started." % (JOBDIR_ENV, jd, ", ".join(missing)))
    return jd


class context:
    """with kicad_step.context(where, log=path, entries=list) as steps: the step records made by this thread inside the
    block are appended to `steps`; `where` labels them (None: an outer context's), `log` is their kicad_steps.jsonl,
    `entries` (a list, e.g. pipeline.json's log) gets one _run-form entry per attempt."""

    def __init__(self, where, log=None, entries=None):
        self.where = where
        self.log = log
        self.entries = entries
        self.steps = []

    def __enter__(self):
        st = getattr(_LOCAL, "stack", None)
        if st is None:
            st = _LOCAL.stack = []
        st.append(self)
        return self.steps

    def __exit__(self, *exc):
        _LOCAL.stack.remove(self)
        return False


def _contexts():
    return list(getattr(_LOCAL, "stack", None) or [])


def current_where():
    """the innermost open context's `where` that is not None, else None"""
    return next((c.where for c in reversed(_contexts()) if c.where is not None), None)


def is_signal(rc):
    return isinstance(rc, int) and (rc < 0 or rc >= WIN_FAULT)


def process_name(argv0):
    """JUDGE_MERGED 2.5's process name of a KiCad program: kicad-cli, else kicad-python (KiCad's python)"""
    return "kicad-cli" if os.path.basename(str(argv0)).lower().startswith("kicad-cli") else "kicad-python"


def _written(reports, since):
    """every report exists, was written at or after `since` (1 s slack for file-time rounding) and can be read (a
    .json report parses, another one is not empty)"""
    for r in reports:
        try:
            if os.path.getmtime(r) < since - 1:
                return False
        except OSError:
            return False
    return _readable(reports)


def attempt_record(k, rc, timed_out, secs, reports, since, err="", ok_rcs=(0,)):
    """JUDGE_MERGED 2.2's attempt record of one run: try k, its exit status rc (null when our time limit ended it),
    timeout, seconds, report (every report written by this attempt, i.e. since `since`, and readable), cause (null on
    a pass: a status in ok_rcs and report true; else the first of timeout, signal, exit, no_report) and, on a failed
    attempt, err (the last 300 characters of its stderr)."""
    rep = _written(reports, since)
    rec = {"try": k, "rc": None if timed_out else rc, "timeout": bool(timed_out), "s": round(secs, 2), "report": rep,
           "cause": _cause(rc, timed_out, rep, ok_rcs)}
    if rec["cause"]:
        rec["err"] = (err or "")[-300:]
    return rec


def fail_record(rec, process="kicad-python"):
    """JUDGE_MERGED 2.5's `fail` of a failed step record: {process, where, step, rcs, cause, tries}; cause = the first
    failed attempt's (ruling 2)"""
    tries = rec.get("tries") or []
    return {"process": process, "where": rec.get("where"), "step": rec.get("step"), "rcs": [t.get("rc") for t in tries],
            "cause": next((t["cause"] for t in tries if t.get("cause")), None), "tries": len(tries)}


def fail_records(recs, process="kicad-python"):
    """the failure record over several step records of one step (check finding 乙-2: an inner step run once per run of
    its outer step): rcs = every attempt's status in order, cause = the first failed attempt's (ruling 2), tries =
    their number; where / step the last record's"""
    tries = [t for r in recs for t in (r.get("tries") or [])]
    last = recs[-1] if recs else {}
    return {"process": process, "where": last.get("where"), "step": last.get("step"), "rcs": [t.get("rc") for t in tries],
            "cause": next((t["cause"] for t in tries if t.get("cause")), None), "tries": len(tries)}


def first_cause(tries, inner=(), outer=()):
    """the cause of the first failed attempt in time order (JUDGE_MERGED 2.4; check B 丙 N4): a step's attempts
    `tries`, and for an inner=True step its inner records `inner` with the outer attempt each ran in (`outer`, from
    _take_inner): the inner attempts of outer attempt k come before that attempt's end"""
    for k, a in enumerate(tries, 1):
        for r, s in zip(inner, outer):
            if s == k:
                c = next((t["cause"] for t in r.get("tries") or [] if t.get("cause")), None)
                if c:
                    return c
        if a.get("cause"):
            return a["cause"]
    return None


def inner_fail(e, rec, process="kicad-cli"):
    """the failure record raised after an inner=True step ended because its inner step failed for the last time
    (patch 01: fab_floor's 76 after fab_drc): fail_records over the inner step's records of the row (e.inner; else
    `rec`, the inner record the program left), its cause the row's first failed attempt's over the outer step and
    its inner runs (e.first_cause; JUDGE_MERGED 2.4, check B 丙 N4). It names the inner step (ruling 5)."""
    f = fail_records([r for r in (getattr(e, "inner", None) or []) if r.get("step") == rec.get("step")] or [rec], process)
    if getattr(e, "first_cause", None):
        f["cause"] = e.first_cause
    return f


def keep(rec):
    """a finished step record (S0 / S0j's own code) to STEPS, to every open context of this thread and to the records
    files"""
    _register(rec, _contexts())
    _emit(rec)


def new_call_id():
    """a fresh call_id (module docstring): 32 hex digits, uuid4"""
    return uuid.uuid4().hex


def started(step, k, where, call_id=None):
    """attempt k of `step` starts: one line {start, where, call_id, try, t: its time} to the records files (S0 / S0j's
    own code calls it too, with its step's call_id)"""
    _append({"start": step, "where": where, "call_id": call_id, "try": k, "t": round(time.time(), 3)})


def ended(step, k, where, att, call_id=None):
    """attempt k of `step` ended: one line {end, where, call_id, try, attempt: its attempt record} to the records files
    once its checks are done, before any wait (check B 乙 N1: a row the process did not write still gets the attempts of
    the step running at its end). S0 / S0j's own code calls it too, before its put-back adds `after`."""
    _append({"end": step, "where": where, "call_id": call_id, "try": k, "attempt": att})


def _files():
    return [p for p in (RECORDS["path"], os.environ.get(SHARE_ENV)) if p]


def _append(line, files=None):
    for p in (_files() if files is None else files):
        try:
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        except OSError:
            pass


def _emit(rec):
    _append({"record": rec})


def _lines(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for x in f:
                try:
                    out.append(json.loads(x))
                except ValueError:   # a line the process did not finish writing
                    pass
    except OSError:
        pass
    return out


def _starts(path, step):
    return sum(1 for d in _lines(path) if d.get("start") == step)


def read_steps(path):
    """a records file -> its items in order, each (kind, x, outer): ("record", step record) for each step that ended,
    and ("cut", c) for a step that was running when its process ended (start lines that no record of its step
    followed), with c = {step, where, call_id: its first start's, try: its last start's, tries: its ended attempts' records (end lines),
    attempt_cut: an attempt started and did not end, t0: its first start's time, t_last: its last start's time,
    outer_t: the time of the outer line before it} (check B 乙 N1). In an inner step's records file (check B 乙 N2)
    an outer line {outer, try, t} starts each attempt of the outer step: a step still running there was cut off by
    the end of the outer attempt before it; `outer` is the outer attempt (try) each item belongs to (None outside)."""
    items, cur, seg, seg_t = [], None, None, None
    for d in _lines(path):
        if "outer" in d:
            if cur:
                items.append(("cut", cur, seg))
                cur = None
            seg, seg_t = d.get("try"), d.get("t")
        elif isinstance(d.get("record"), dict):
            items.append(("record", d["record"], seg))
            if cur and cur["step"] == d["record"].get("step"):
                cur = None
        elif "start" in d:
            if not cur or cur["step"] != d["start"] or d.get("try") == 1:
                cur = {"step": d["start"], "where": d.get("where"), "call_id": d.get("call_id"), "try": None, "tries": [],
                       "attempt_cut": False, "t0": d.get("t"), "t_last": None, "outer_t": seg_t}
            cur.update({"try": d.get("try"), "attempt_cut": True, "t_last": d.get("t")})
        elif "end" in d and cur and cur["step"] == d["end"]:
            cur["tries"].append(d.get("attempt") or {})
            cur["attempt_cut"] = False
    return items + ([("cut", cur, seg)] if cur else [])


def read_records(path):
    """a records file -> (its step records in order, the attempt running at its end {step, where, try} or None: the
    last start line that no record of its step followed)"""
    items = read_steps(path)
    c = next((x for kind, x, _ in items if kind == "cut"), None)
    return [x for kind, x, _ in items if kind == "record"], ({"step": c["step"], "where": c["where"], "try": c["try"]}
                                                             if c else None)


def cut_record(c, cause, timed_out, t_end):
    """the step record of a step its process's end cut off (read_steps' ("cut", c); check B 乙 N1, 乙 N2): its ended
    attempts as recorded, then, when an attempt had started and not ended, that attempt with what is known: rc null
    (no status of it reached us), timeout (the time limit that ended the process), s from its start, report false,
    cause (the cause of the process's end), err ''. ok false, failed_s from the step's first start; ok true only when
    no attempt was cut and the last ended one passed (only the record line is missing; failed_s as run() counts it).
    call_id: its start lines' (null when they carry none)."""
    tries = [dict(t) for t in c["tries"]]
    if c["attempt_cut"]:
        tries.append({"try": c["try"], "rc": None, "timeout": bool(timed_out),
                      "s": round(t_end - c["t_last"], 2) if c.get("t_last") is not None else None,
                      "report": False, "cause": cause, "err": ""})
    ok = bool(tries) and not c["attempt_cut"] and tries[-1].get("cause") is None
    if tries and not ok:   # the step ran no further attempt because its process ended
        tries[-1].setdefault("stop_cause", "process_ended")
    if ok:
        failed_s = 0 if len(tries) == 1 or c.get("t0") is None or c.get("t_last") is None else round(c["t_last"] - c["t0"], 2)
    elif c.get("t0") is not None:
        failed_s = round(t_end - c["t0"], 2)
    else:
        failed_s = round(sum(t.get("s") or 0 for t in tries), 2)
    return {"step": c["step"], "where": c["where"], "call_id": c.get("call_id"), "ok": ok, "tries": tries,
            "failed_s": failed_s}


def row_fields(row, recs):
    """a row's KiCad record fields (JUDGE_MERGED 2.5 / 2.6), on every row: kicad_steps (every step record of the board
    in start order), kicad_retried, t_kicad_failed_s (the failed seconds inside time_s: every step but the judge
    side's, judge_side: S0j's, the reference's and the hard-tier judge's; a record only, ruling 1), t_signoff_failed_s
    (the kept sign-off's; null when none was kept)"""
    recs = list(recs)
    row["kicad_steps"] = recs
    row["kicad_retried"] = any(len(r.get("tries") or []) > 1 for r in recs)
    row["t_kicad_failed_s"] = round(sum(r.get("failed_s") or 0 for r in recs if not judge_side(r)), 2)
    row.setdefault("t_signoff_failed_s", None)


def dead_row(row, wd, t0, rc, timed_out):
    """A row the board's process did not write (bench.run_one, pipeline.run_one_lockfair: it died, or the bench's
    time limit ended it; check finding 乙-1): row_fields() with what the process left in <wd>\\kicad_records.jsonl when
    it was written since t0 (1 s slack; an older file is an earlier run's), and `fail` (JUDGE_MERGED 2.5): process
    pipeline (the board's process; bench since 丙 N3, below); where / step the KiCad attempt running at its end, else where bench and step null;
    rcs [rc] (null when the bench's time limit ended it, as in an attempt record); cause timeout, signal (rc < 0, or a
    Windows fault), exit, or no_report (status 0 but no fresh row); tries 1.
    Since check B 乙 N1: the KiCad step running when the process ended gets its record from its start and end lines
    (cut_record: its ended attempts, the cut attempt with rc null and the row's cause), which joins kicad_steps and
    t_kicad_failed_s; `fail` is then that step's failure record (JUDGE_MERGED 2.4: cause = its first failed attempt's,
    rcs = every attempt's status, tries = their number). kicad_running_at_end says which KiCad step was running when the
    process ended ({step, where, try, attempt_cut: an attempt had started and not ended, bench_timed_out}; null when
    none was; final audit M60: a KiCad step running at the bench's time limit is read as kind 3).
    Since check B 丙 N3: fail.process is the process that ended the run (2.5): `bench` when the bench's time limit
    ended it, `pipeline` when the board's process died. where `bench` with step null means only that no KiCad step was
    running when the process ended: the stage the process was in is not known here."""
    p = os.path.join(wd, "kicad_records.jsonl")
    items = []
    try:
        if os.path.getmtime(p) >= t0 - 1:
            items = read_steps(p)
    except OSError:
        pass
    t_end = time.time()
    cause = "timeout" if timed_out else "signal" if is_signal(rc) else "exit" if rc != 0 else "no_report"
    recs = [x for kind, x, _ in items if kind == "record"]
    c = next((x for kind, x, _ in items if kind == "cut"), None)
    cut = cut_record(c, cause, timed_out, t_end) if c else None
    if cut and cut["ok"]:   # its last attempt passed, only its record line is missing: no step was running
        recs, c, cut = recs + [cut], None, None
    row_fields(row, recs + ([cut] if cut else []))
    ended_by = "bench" if timed_out else "pipeline"
    if cut:
        row["fail"] = fail_record(cut, ended_by)
    else:
        row["fail"] = {"process": ended_by, "where": "bench", "step": None, "rcs": [None if timed_out else rc],
                       "cause": cause, "tries": 1}
    row["kicad_running_at_end"] = {"step": c["step"], "where": c["where"], "try": c["try"],
                                   "attempt_cut": c["attempt_cut"], "bench_timed_out": bool(timed_out)} if c else None


def add_failed(s):
    """Add `s` seconds to FAILED (a record only, ruling 1) and rewrite kicad_failed.json when a path is set."""
    if s <= 0:
        return
    FAILED["s"] += s
    if FAILED["path"]:
        try:
            with open(FAILED["path"], "w", encoding="utf-8") as f:
                json.dump({"kicad_failed_s": round(FAILED["s"], 2), "t": time.time()}, f)
        except OSError:
            pass


def rerun_wait():
    """The wait before a rerun (S0's two retries, ruling 6): RETRY_WAIT_S seconds; returns them (S0's step record
    carries them in its failed_s, which its code adds to FAILED)."""
    t0 = time.time()
    time.sleep(RETRY_WAIT_S)
    return time.time() - t0


def listing_hash(tree):
    """JUDGE_MERGED 3.2's listing hash of a folder note (_snap_tree): sha256 over the sorted lines "relative path,
    sha256" of every file"""
    lines = sorted("%s, %s" % (rel, hashlib.sha256(b).hexdigest()) for rel, b in tree["files"].items())
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def job_snapshot():
    """S0 / S0j's note of <JOBDIR>\\config and \\cache before a step's first attempt (JUDGE_MERGED 3.4; director 11-16
    on check finding 乙-5); None without PCBR_KICAD_JOBDIR (1.6 d: then nothing is read or touched); KicadJobDirError
    when its config or cache folder is missing"""
    jd = _job_root()
    if not jd:
        return None
    snap = {sub: _snap_tree(os.path.join(jd, sub)) for sub in ("config", "cache")}
    snap["root"] = jd
    return snap


def job_restore(snap, fail_dir, name):
    """Before an S0 / S0j rerun: config and cache put back to `snap` (job_snapshot; the attempt's files that differ or
    were added go to <fail_dir>\\<name>[_n]\\jobdir_config / jobdir_cache, made only when something moves), then each
    folder's listing hash checked against the note's. -> ({"config": ..., "cache": ...}, True when the rerun may start):
    "same", "restored: <names>", "not checked" (no PCBR_KICAD_JOBDIR) or "listing hash differs after the restore"."""
    if snap is None:
        return {"config": "not checked", "cache": "not checked"}, True
    ev = _free_name(fail_dir, name)
    out, ok = {}, True
    for sub in ("config", "cache"):
        root = os.path.join(snap["root"], sub)
        why = ""
        try:
            put = _restore_tree(root, snap[sub], os.path.join(ev, "jobdir_" + sub))
        except OSError as e:
            put, why = [], " (%s)" % e
        if listing_hash(_snap_tree(root)) == listing_hash(snap[sub]):
            out[sub] = ("restored: " + _list(put)) if put else "same"
        else:
            ok = False
            out[sub] = "listing hash differs after the restore" + why
    return out, ok


# ------------------------------------------------------------------------------------------------
# notes and checks around the attempts (1.6)

def _key(p):
    return os.path.normcase(os.path.abspath(p))


def _read(p):
    with open(p, "rb") as f:
        return f.read()


def _snap_tree(d):
    """{"files": {rel: bytes}, "dirs": set(rel)} of everything under d ("/" separators)"""
    files, dirs = {}, set()
    if os.path.isdir(d):
        for root, ds, fs in os.walk(d):
            for x in ds:
                dirs.add(os.path.relpath(os.path.join(root, x), d).replace("\\", "/"))
            for x in fs:
                q = os.path.join(root, x)
                try:
                    files[os.path.relpath(q, d).replace("\\", "/")] = _read(q)
                except OSError:
                    pass
    return {"files": files, "dirs": dirs}


def _note(argv, reports, watch):
    rep = {_key(r) for r in reports}
    files, proj = {}, {}
    for a in argv[1:]:
        if not isinstance(a, str) or not os.path.isfile(a) or _key(a) in rep or _key(a) in files:
            continue
        s = os.stat(a)
        files[_key(a)] = (a, s.st_size, s.st_mtime_ns)
    for k, (a, _, _) in list(files.items()):
        if a.lower().endswith(".kicad_pcb"):
            stem = os.path.splitext(a)[0]
            for ext in PROJECT_EXTS:
                q = stem + ext
                if os.path.isfile(q) and _key(q) not in files:
                    proj[_key(q)] = (q, _read(q))
    names = {}
    for w in watch:
        names[_key(w)] = (w, set(os.listdir(w)) if os.path.isdir(w) else set())
    jd = _job_root()   # KicadJobDirError before any attempt when a folder is missing
    job = None
    if jd:
        job = {sub: _snap_tree(os.path.join(jd, sub)) for sub in ("config", "cache")}
        job["root"] = jd
    return {"files": files, "proj": proj, "names": names, "job": job, "reports": rep}


def _free_name(d, name):
    """`name` in folder d, or name_2, name_3, ... when taken"""
    q = os.path.join(d, name)
    n = 2
    while os.path.lexists(q):
        q = os.path.join(d, "%s_%d" % (name, n))
        n += 1
    return q


def _evidence_dir(reports, step, k, anchor=None):
    """<folder of the first report, or of `anchor` (the log) for a step with no report>\\kicad_fail\\<step>_try<k>"""
    base = os.path.join(os.path.dirname(os.path.abspath(reports[0] if reports else anchor)), FAIL_DIR)
    os.makedirs(base, exist_ok=True)
    d = _free_name(base, "%s_try%d" % (step, k))
    os.makedirs(d)
    return d


def _move(src, dst_dir, name=None):
    """move src into dst_dir (a free name); -> the name it got there"""
    os.makedirs(dst_dir, exist_ok=True)
    q = _free_name(dst_dir, name or os.path.basename(src))
    shutil.move(src, q)
    return os.path.basename(q)


def _list(names, limit=40):
    names = sorted(names)
    s = ", ".join(names[:limit])
    return s + (" (+%d more)" % (len(names) - limit) if len(names) > limit else "")


def _restore_tree(root, noted, ev_dir):
    """Put the folder `root` back to `noted` ({"files", "dirs"}); the attempt's files that differ, and the ones it
    added, go to ev_dir. -> the names put back (files; added or missing empty folders end in "/")."""
    now = _snap_tree(root)
    changed = []
    for rel, b in now["files"].items():
        if rel not in noted["files"]:
            os.makedirs(os.path.dirname(os.path.join(ev_dir, rel)) or ev_dir, exist_ok=True)
            shutil.move(os.path.join(root, rel), os.path.join(ev_dir, rel))
            changed.append(rel)
        elif b != noted["files"][rel]:
            os.makedirs(os.path.dirname(os.path.join(ev_dir, rel)) or ev_dir, exist_ok=True)
            shutil.move(os.path.join(root, rel), os.path.join(ev_dir, rel))
            changed.append(rel)
    for rel, b in noted["files"].items():
        q = os.path.join(root, rel)
        if not os.path.isfile(q):
            if rel not in changed:
                changed.append(rel)
            os.makedirs(os.path.dirname(q), exist_ok=True)
            with open(q, "wb") as f:
                f.write(b)
    for rel in sorted(now["dirs"] - noted["dirs"], key=lambda x: -x.count("/")):
        q = os.path.join(root, rel)
        if os.path.isdir(q) and not os.listdir(q):
            os.makedirs(os.path.join(ev_dir, rel), exist_ok=True)   # its name stays in the evidence
            os.rmdir(q)
            if not any(c.startswith(rel + "/") for c in changed):
                changed.append(rel + "/")
    for rel in sorted(noted["dirs"]):
        q = os.path.join(root, rel)
        if not os.path.isdir(q):
            os.makedirs(q)
            if not any(c.startswith(rel + "/") for c in changed):
                changed.append(rel + "/")
    return changed


def _after_failure(notes, reports, step, k, out, err, anchor=None):
    """1.6 c 1-4 after failed attempt k -> (the attempt's "after" record without wait_s, changed command-line files)"""
    ev = _evidence_dir(reports, step, k, anchor)
    for name, text in (("stdout.txt", out), ("stderr.txt", err)):
        with open(_free_name(ev, name), "w", encoding="utf-8", errors="replace") as f:
            f.write(text or "")
    moved = []
    for r in reports:
        if os.path.lexists(r):
            moved.append(_move(r, ev))
    rep_names = {os.path.basename(r) for r in reports}
    for wk, (w, before) in notes["names"].items():
        if not os.path.isdir(w):
            continue
        for n in sorted(set(os.listdir(w)) - before):
            if n in KEEP_NAMES or n.endswith(KEEP_SUFFIX) or (n in rep_names and _key(os.path.join(w, n)) in notes["reports"]):
                continue
            moved.append(_move(os.path.join(w, n), ev))
    # inputs: project files (written back inside a watch folder, recorded outside), command-line files (cannot be
    # put back: the step ends)
    watched = set(notes["names"])
    changed, restored = [], []
    for pk, (q, b) in notes["proj"].items():
        cur = _read(q) if os.path.isfile(q) else None
        if cur == b:
            continue
        name = os.path.basename(q)
        if _key(os.path.dirname(q)) in watched:
            if cur is not None:
                _move(q, os.path.join(ev, "restored"))
            with open(q, "wb") as f:
                f.write(b)
            restored.append(name)
        else:
            changed.append(name)
    stop = []
    for fk, (a, size, mt) in notes["files"].items():
        try:
            s = os.stat(a)
            same = s.st_size == size and s.st_mtime_ns == mt
        except OSError:
            same = False
        if not same:
            stop.append(os.path.basename(a))
    parts = []
    if changed or stop:
        parts.append("changed: " + _list(changed + stop))
    if restored:
        parts.append("restored: " + _list(restored))
    after = {"moved": sorted(moved), "inputs": "; ".join(parts) or "same"}
    job = notes["job"]
    if job is None:
        after["config"] = after["cache"] = "not checked"
    else:
        differs = any(_snap_tree(os.path.join(job["root"], sub)) != job[sub] for sub in ("config", "cache"))
        for sub in ("config", "cache"):
            if not differs:
                after[sub] = "same"
                continue
            put = _restore_tree(os.path.join(job["root"], sub), job[sub], os.path.join(ev, "jobdir_" + sub))
            after[sub] = ("restored: " + _list(put)) if put else "same"
    return after, sorted(stop)


# ------------------------------------------------------------------------------------------------
# the replay record of a failed step and one replay attempt (AUDIT_MERGED M26 U, K 11-17; final v2 F10 (b): "the
# failed step is run again alone on that board, on arm B's same input with the same settings ... at most 2 times";
# coordinator 11-17 after M47: written whenever a step ends without a passing attempt, beside its evidence; the inputs'
# sha256 taken before its first attempt, outside its seconds, kept in memory, and again after its last; every replay is
# one attempt, never run()'s or S0's retry loop; the record is a kept file of the job, JM 5.1 :322)

REPLAY_FORMAT = 2   # 2: inputs by stat (K-L20 as changed, coordinator 11-17); 1 had their sha256
# RUN_RECORDS.md rule 3 with its additions, as the judge's box\jenv.py RUN_RECORD_PREFIXES has them (FX-KIND8 checks
# this copy): the record's environment; never the whole environment (rule 3: it can hold tokens and keys)
RECORD_PREFIXES = ("PCBR_", "S5U_", "KICAD", "JAVA", "PYTHON", "OMP_", "OPENBLAS_", "RAYON_", "MKL_",
                   "CARGO_", "RUSTUP_",
                   "PCB_KICAD", "PCB_JAVA", "XDG_", "LC_", "LANG",
                   "LD_", "DISPLAY", "PLACE_", "_JAVA", "JDK_", "TZ", "TMP", "TEMP", "TMPDIR", "APPDATA", "USERPROFILE")


def record_env(env):
    """the variables of `env` a run record keeps (RECORD_PREFIXES, every *_NUM_THREADS, PATH)"""
    return {k: v for k, v in (env or {}).items() if k.startswith(RECORD_PREFIXES) or k.endswith("_NUM_THREADS") or k == "PATH"}


# our own records and logs in a board's folder, which no KiCad step opens (written while a step runs, by this helper,
# the pipeline or the driver): never inputs (input_files)
OWN_RECORD_NAMES = ("pipeline.json", "RUNARGS.json", "KEEP.json")
OWN_RECORD_SUFFIX = (".log", ".jsonl", "stderr.txt", "stdout.txt", ".tmp")


def _own_record(n):
    return n in KEEP_NAMES or n.endswith(KEEP_SUFFIX) or n in OWN_RECORD_NAMES or n.endswith(OWN_RECORD_SUFFIX)


# our own output folders (coordinator 11-17, the rest of K-L19; question 3): this helper's evidence (kicad_fail, beside
# a step's first report), signoff's <wd>\drc and <judge dir>\ref (ref_stats' cache) with its refdrc, pipeline's
# <wd>\cand and <wd>\s6_best, bench's <judge dir>\fab_floor, \fab_floor_build2 and \judge_x, judge_hard's drc. Left out
# of a board folder's inputs only inside a work folder of ours (_ours); a source project's folders of these names are
# inputs. Not input\ (S0's strip writes it, pass 1 reads it, KiCad opens its project files without argv).
OWN_OUTPUT_DIRS = (FAIL_DIR, "drc", "cand", "ref", "refdrc", "fab_floor", "fab_floor_build2", "s6_best", "judge_x")
# the records our run writes in a board's work folder before or while its steps run (run_one_lockfair's bench.log
# before the board's process, run_set's RUNARGS.json, pipeline's stages.json / pipeline.json, this helper's log)
WORK_MARKS = ("bench.log", "RUNARGS.json", "stages.json", "pipeline.json", "kicad_steps.jsonl")
OURS_UP = 3   # a folder inside a work folder of ours: up to this many levels below it (cand\<g>, judge\<id>\ref)


def _work_folder(d):
    """d holds one of our run's records (WORK_MARKS)"""
    return any(os.path.isfile(os.path.join(d, m)) for m in WORK_MARKS)


def _ours(d):
    """d is a work folder of ours or inside one, up to OURS_UP levels: a folder holding one of WORK_MARKS, or the judge
    folder of one (ingest.judge_dir_for: <root>\\judge\\<id> for <root>\\boards\\<id>, <dir>.judge for <dir>)"""
    a = os.path.abspath(d)
    for _ in range(OURS_UP + 1):
        if _work_folder(a):
            return True
        parent, name = os.path.split(a)
        if os.path.basename(parent).lower() == "judge" and _work_folder(
                os.path.join(os.path.dirname(parent), "boards", name)):
            return True
        if name.lower().endswith(".judge") and _work_folder(a[:-len(".judge")]):
            return True
        if not name or parent == a:
            return False
        a = parent
    return False
LIB_TABLES = ("fp-lib-table", "sym-lib-table")
_LIB_URI = re.compile(r'\(uri\s+("(?:[^"\\]|\\.)*"|[^\s()]+)\s*\)')
_LIB_VAR = re.compile(r"\$\{([^}]*)\}|\$\(([^)]*)\)")


def lib_paths(table, env=None):
    """The libraries a project library table names (its `(uri ...)` entries): ${KIPRJMOD} is the table's folder, any
    other ${VAR} / $(VAR) the step's environment `env`. -> (paths that exist, uris as written that cannot be resolved:
    a variable not set, a URL, a relative path, a path that does not exist)"""
    folder = os.path.dirname(os.path.abspath(table))
    with open(table, encoding="utf-8", errors="replace") as f:
        text = f.read()
    out, bad = [], []
    for m in _LIB_URI.finditer(text):
        uri = m.group(1)
        if uri.startswith('"'):
            uri = re.sub(r"\\(.)", r"\1", uri[1:-1])
        unset = []

        def var(mm):
            name = mm.group(1) if mm.group(1) is not None else mm.group(2)
            if name == "KIPRJMOD":
                return folder.replace("\\", "/")
            v = (env if env is not None else os.environ).get(name)
            if v is None:
                unset.append(name)
                return ""
            return v.replace("\\", "/")
        p = _LIB_VAR.sub(var, uri)
        if unset or "://" in p or not os.path.isabs(p) or not os.path.exists(p):
            bad.append(uri)
            continue
        out.append(os.path.normpath(p))
    return out, bad


def input_scan(argv, reports, env=None):
    """The files a step loads (coordinator item 2; K-L19 as made stricter 11-17 and its rest; JM 5.1 :322 "the project
    and rule-file copies each KiCad step loaded"):
      - every existing file named on its command line after the program (its script included);
      - every regular file directly in a folder named there;
      - every regular file in the folder of each .kicad_pcb among them and, recursively, in its sub-folders, except our
        own output folders (OWN_OUTPUT_DIRS) when that folder is a work folder of ours or inside one (_ours; a source
        project's folder keeps every sub-folder): its .kicad_pro / .kicad_prl / .kicad_dru, fp-lib-table,
        sym-lib-table, a project-local library and whatever else KiCad opens there by convention;
      - every file of every library that folder's fp-lib-table / sym-lib-table names (lib_paths; a folder such as
        x.pretty recursively), wherever it is;
    never a report or one of our own records and logs (_own_record). KiCad's installed files are the environment id's
    (JM 3.2). -> (absolute paths sorted, the library uris that cannot be resolved, sorted)"""
    rep = {_key(r) for r in reports}
    seen, out, bad = set(), [], []

    def add(p):
        k = _key(p)
        if k in rep or k in seen or not os.path.isfile(p):
            return
        seen.add(k)
        out.append(os.path.abspath(p))

    def folder(d):
        for n in sorted(os.listdir(d)):
            if not _own_record(n):
                add(os.path.join(d, n))

    def tree(d, skip=()):
        for dp, dn, fn in os.walk(d):
            dn[:] = sorted(x for x in dn if x not in skip)
            for n in sorted(fn):
                if not _own_record(n):
                    add(os.path.join(dp, n))
    for a in argv[1:]:
        if not isinstance(a, str) or not a:
            continue
        if os.path.isfile(a):
            add(a)
        elif os.path.isdir(a):
            folder(a)
    done = set()
    for p in list(out):
        d = os.path.dirname(p)
        if not p.lower().endswith(".kicad_pcb") or _key(d) in done:
            continue
        done.add(_key(d))
        tree(d, OWN_OUTPUT_DIRS if _ours(d) else ())
        for t in LIB_TABLES:
            tp = os.path.join(d, t)
            if os.path.isfile(tp):
                libs, nb = lib_paths(tp, env)
                bad += nb
                for lp in libs:
                    if os.path.isdir(lp):
                        tree(lp)
                    else:
                        add(lp)
    return sorted(out, key=_key), sorted(set(bad))


def input_files(argv, reports, env=None):
    """input_scan's paths"""
    return input_scan(argv, reports, env)[0]


def inputs_stat(paths):
    """{path: {"size", "mtime_ns", "ctime_ns", "ino", "dev"}} (os.stat; null for a file that cannot be stat'ed). No
    content is read (K-L20 as changed, coordinator 11-17: a hash in the step's path was in every passing run's
    time_s); the content is proven by the sha256 in the job's KEEP.json (judge run_set.keep_job). On Linux any write
    changes ctime, which user space cannot set back, so equal stats before and after mean the step did not write the
    file; on Windows ctime is the creation time (RULES_GAPS: a program that writes and then sets size and mtime back
    is not seen)."""
    out = {}
    for p in paths:
        try:
            s = os.stat(p)
            out[p] = {"size": s.st_size, "mtime_ns": s.st_mtime_ns, "ctime_ns": s.st_ctime_ns, "ino": s.st_ino,
                      "dev": s.st_dev}
        except OSError:
            out[p] = None
    return out


def replay_pre(argv, reports, env=None):
    """Before a step's first attempt (coordinator item 2; K-L20 as changed): the files it loads (input_scan, with the
    step's environment `env` for a library table's variables) and their stat, in memory only (a step that passes
    writes nothing); no content read but a board folder's library tables. -> {"paths", "inputs", "unresolved"}"""
    try:
        paths, bad = input_scan(argv, reports, env)
        return {"paths": paths, "inputs": inputs_stat(paths), "unresolved": bad}
    except Exception as e:  # noqa: BLE001  (the record then says so; the step itself runs as before)
        return {"paths": [], "inputs": None, "unresolved": [], "error": repr(e)}


def _job_record(job):
    if not job:
        return None
    enc = lambda t: {"files": {rel: base64.b64encode(b).decode("ascii") for rel, b in sorted(t["files"].items())},  # noqa: E731
                     "dirs": sorted(t["dirs"])}
    return {"root": job["root"], "config": enc(job["config"]), "cache": enc(job["cache"])}


def write_replay(rec, process, argv, reports, watch, timeout, no_rerun, ok_rcs, inner, env, pre, job=None):
    """A step that ended without a passing attempt (rec: its step record): its replay record
    <dir of its first report>\\kicad_fail\\<step>_replay.json (_2, _3, ... when taken), written once:
    {format, step, where, call_id, process, argv, reports, watch, timeout, no_rerun, ok_rcs, inner, env (record_env),
    inputs_before (replay_pre's stats), inputs_after (the same files' stats now, after the last attempt), inputs_same,
    inputs_unresolved (the library uris a board folder's table names that replay_pre could not resolve), job (with PCBR_KICAD_JOBDIR: the root and the config and cache files, base64, as before the first attempt; else
    null), tries, t}. No content is hashed here either (K-L20 as changed). -> its path, or None."""
    if not reports:
        return None
    pre = pre or {}
    before = pre.get("inputs")
    after = inputs_stat(pre.get("paths") or [])
    base = os.path.join(os.path.dirname(os.path.abspath(reports[0])), FAIL_DIR)
    os.makedirs(base, exist_ok=True)
    p, n = os.path.join(base, "%s_replay.json" % rec.get("step")), 2
    while os.path.lexists(p):
        p = os.path.join(base, "%s_replay_%d.json" % (rec.get("step"), n))
        n += 1
    data = {"format": REPLAY_FORMAT, "step": rec.get("step"), "where": rec.get("where"), "call_id": rec.get("call_id"),
            "process": process, "argv": list(argv), "reports": list(reports), "watch": list(watch or ()),
            "timeout": timeout, "no_rerun": list(no_rerun or ()), "ok_rcs": list(ok_rcs or (0,)), "inner": bool(inner),
            "env": record_env(env), "inputs_before": before, "inputs_after": after,
            "inputs_same": before is not None and before == after,
            "inputs_unresolved": list(pre.get("unresolved") or []), "job": _job_record(job),
            "tries": len(rec.get("tries") or []), "t": round(time.time(), 3)}
    if pre.get("error"):
        data["inputs_error"] = pre["error"]
    with open(p + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(p + ".tmp", p)
    return p


def _remap(s, remap):
    """s with its leading path under a key of remap moved to that key's value (the longest key first)"""
    if not isinstance(s, str) or not remap:
        return s
    for a, b in sorted(remap.items(), key=lambda kv: -len(kv[0])):
        a0 = a.rstrip("\\/")
        ns, na = os.path.normcase(s), os.path.normcase(a0)
        if ns == na:
            return b
        if ns.startswith(na + os.sep) or ns.startswith(na + "/"):
            return b.rstrip("\\/") + s[len(a0):]
    return s


def _put_tree(root, t):
    os.makedirs(root)
    for rel in t.get("dirs") or []:
        os.makedirs(os.path.join(root, *rel.split("/")), exist_ok=True)
    for rel, b64 in (t.get("files") or {}).items():
        q = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "wb") as f:
            f.write(base64.b64decode(b64))


def replay_attempt(rec, k, remap=None, env=None, jobdir=None, evidence=None):
    """Attempt k of a failed step run again from its replay record (write_replay), one run of its call:
    - argv and reports with every path under a key of `remap` moved to its value;
    - the environment `env` (default os.environ) with the record's variables over it, moved the same way;
    - with the record's job: `jobdir` (required, a new folder) gets its config and cache as they were before the step's
      first attempt, and the job's root maps to it (the same settings);
    - an inner step gets a records file of its own (PCBR_KICAD_RECORDS in `evidence`, else beside its first report) and
      the record's call_id;
    - the program gets this helper's mark GUARD_CHILD_ENV = the record's call_id (child_env), whatever the record or
      `env` holds; the start itself is inside launch_scope (_attempt);
    - the record's time limit, ok_rcs and 2.2's pass test (attempt_record); a report left in place is moved to
      `evidence` first (nothing is deleted); stdout / stderr go to `evidence` when given;
    - the user's own KiCad config is checked as run() checks it (a change: KicadRunStop user_config_changed).
    -> the attempt record (JUDGE_MERGED 2.2)."""
    step, where = rec.get("step"), rec.get("where")
    user_cfg_refuse(step, where)
    remap = dict(remap or {})
    job = rec.get("job")
    if job:
        if not jobdir:
            raise ValueError("the replay record has the job's config and cache: give jobdir (a new folder)")
        if os.path.exists(jobdir):
            raise FileExistsError("a replay's job folder is new: %s exists" % jobdir)
        for sub in ("config", "cache"):
            _put_tree(os.path.join(jobdir, sub), job.get(sub) or {})
        remap[job["root"]] = jobdir
    m = lambda s: _remap(s, remap)  # noqa: E731
    cmd = [m(a) for a in rec["argv"]]
    reports = [m(r) for r in rec["reports"]]
    e = dict(os.environ if env is None else env)
    for kk, v in (rec.get("env") or {}).items():
        e[kk] = m(v)
    e.pop(SHARE_ENV, None)
    e.pop(CALL_ENV, None)
    if rec.get("inner"):
        d = evidence or os.path.dirname(os.path.abspath(reports[0]))
        share = os.path.join(d, "replay_try%d%s" % (k, RECORDS_SUFFIX))
        with open(share, "w", encoding="utf-8"):
            pass
        e[SHARE_ENV], e[CALL_ENV] = share, rec.get("call_id") or new_call_id()
    e = child_env(e, rec.get("call_id"))   # this helper's mark, the record's call_id, as run() and S0's _s0_try give it
    # (S0's record holds the env without it); the launch guard in KiCad's Python lets the replay start (JM 2.1)
    for r in reports:
        if os.path.lexists(r):
            _move(r, evidence or os.path.join(os.path.dirname(os.path.abspath(r)), FAIL_DIR, "replay_try%d" % k))
    ucfg = user_cfg_fns()
    u_before = user_cfg_take(ucfg)
    t0 = time.time()
    rc, out, err, timed_out, secs = _attempt(cmd, e, rec.get("timeout"))
    att = attempt_record(k, rc, timed_out, secs, reports, t0, err, tuple(rec.get("ok_rcs") or (0,)))
    uchg = user_cfg_check(ucfg, u_before, att, step, where, k)
    if evidence:
        os.makedirs(evidence, exist_ok=True)
        for name, text in (("stdout.txt", out), ("stderr.txt", err)):
            with open(_free_name(evidence, name), "w", encoding="utf-8", errors="replace") as f:
                f.write(text or "")
    if uchg:
        raise user_cfg_stop({"step": step, "where": where, "call_id": rec.get("call_id"), "ok": False, "tries": [att],
                             "failed_s": 0}, step, where)
    return att


# ------------------------------------------------------------------------------------------------
# one attempt

def plan_cmd(step, k, reports, where=None):
    """the test hook's stand-in command for attempt k of `step`, or None (1.12); its marker holds
    {step, try, cause, where, pid, t}"""
    folder, plan = os.environ.get(TEST_FAIL_ENV), os.environ.get(TEST_PLAN_ENV)
    if not folder or not plan:
        return None
    for item in plan.split(","):
        t = item.strip().split(":")
        if len(t) != 3 or t[0] != step or t[1] not in ("signal", "exit", "no_report"):
            continue
        try:
            n = int(t[2])
        except ValueError:
            continue
        if k > n:
            continue
        marker = os.path.join(folder, "%s.try%d" % (step, k))
        if os.path.exists(marker):
            return None
        os.makedirs(folder, exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            json.dump({"step": step, "try": k, "cause": t[1], "where": where, "pid": os.getpid(), "t": time.time()}, f)
        return [sys.executable, "-c", _STANDIN, t[1]] + list(reports)
    return None


class _NoScope:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def launch_scope():
    """with kicad_step.launch_scope(): a start made by this thread inside the block is this helper's own (JUDGE_MERGED
    2.1: a KiCad launch that does not go through kicad_step.run raises a named error before any process starts;
    coordinator 11-17 12:5x on J's line 34). The launch guard (judge harness/kicad_guard.py; sys.pcb_kicad_guard in a
    process that has it) lets such a start through; without a guard the block does nothing. Used by _attempt and by
    pipeline._s0_try, whose S0 / S0j attempts are this helper's attempts started by pipeline's _run."""
    g = getattr(sys, "pcb_kicad_guard", None)
    return g.allow() if g is not None else _NoScope()


def child_env(env, call_id):
    """env (a copy) with this helper's mark for its program, GUARD_CHILD_ENV = the call's call_id"""
    env = dict(os.environ if env is None else env)
    env[GUARD_CHILD_ENV] = call_id or new_call_id()
    return env


def _attempt(cmd, env, timeout):
    """-> (rc, stdout, stderr, timed_out, seconds)"""
    t0 = time.time()
    with launch_scope():
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                             errors="replace", env=env)
    timed_out = False
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        import plat
        plat.kill_tree(p.pid)
        try:
            out, err = p.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
    return p.returncode, out or "", err or "", timed_out, time.time() - t0


def _readable(reports):
    for r in reports:
        try:
            if r.lower().endswith(".json"):
                with open(r, encoding="utf-8") as f:
                    json.load(f)
            elif os.path.getsize(r) <= 0:
                return False
        except (OSError, ValueError):
            return False
    return True


def _cause(rc, timed_out, report, ok_rcs):
    if timed_out:
        return "timeout"
    if is_signal(rc):
        return "signal"
    if rc not in ok_rcs:
        return "exit"
    if not report:
        return "no_report"
    return None


def _log(path, rec):
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _register(rec, ctxs):
    STEPS.append(rec)
    for c in ctxs:
        c.steps.append(rec)


def _take_inner(share, where, ctxs, outer=(), call_id=None):
    """the inner step records in an inner=True step's records file, labelled with the caller's where when they have
    none (and with the outer call's call_id when they have none), to this process's records after the outer step's
    own -> (the list, the outer attempt of each). An inner
    step that an outer attempt's end cut off (check B 乙 N2: that attempt was timed out or crashed) gets its record
    from its lines: cut_record with the outer attempt's cause and timeout (`outer`: the outer step's attempt records),
    its cut attempt's seconds up to that attempt's end."""
    recs, segs = [], []
    for kind, r, seg in read_steps(share):
        if kind == "cut":
            a = outer[seg - 1] if isinstance(seg, int) and 0 < seg <= len(outer) else {}
            t_end = (r["outer_t"] + a["s"] if r.get("outer_t") is not None and a.get("s") is not None
                     else time.time())
            r = cut_record(r, a.get("cause") or "no_report", a.get("timeout"), t_end)
        if r.get("where") is None:
            r["where"] = where
        if not r.get("call_id"):
            r["call_id"] = call_id
        recs.append(r)
        segs.append(seg)
    for r in recs:
        _register(r, ctxs)
        _emit(r)
    return recs, segs


# ------------------------------------------------------------------------------------------------

def run(step, argv, reports, watch=(), timeout=None, no_rerun=(), ok_rcs=(0,), env=None, inner=False):
    """Run one KiCad step (module docstring). -> the passing attempt's (stdout, stderr); KicadStepError after the
    last failed attempt. inner=True: the program runs KiCad steps itself (module docstring, inner steps)."""
    reports = list(reports)
    pre = replay_pre(argv, reports, env)   # M26 U: stat only (K-L20); written only if the step fails
    t_step = time.time()
    ctxs = _contexts()
    where = current_where()
    user_cfg_refuse(step, where)   # an attempt of this process changed the user's own KiCad config (JUDGE_MERGED 3.4)
    log = next((c.log for c in reversed(ctxs) if c.log), None)
    if not log and not reports:   # a step with no report file (kicad-cli version) logs to its context's log
        raise ValueError("kicad_step.run(%r): no report and no context log" % (step,))
    log = log or os.path.join(os.path.dirname(os.path.abspath(reports[0])), "kicad_steps.jsonl")
    entries = next((c.entries for c in reversed(ctxs) if c.entries is not None), None)
    process = process_name(argv[0])
    if env is None:
        env = env_or_stop(step, where)   # a refusal of kicad_env() stops the run (KicadRunStop), before any attempt
    share_in = os.environ.get(SHARE_ENV)   # this process runs inside an inner=True step: its starts count there
    # the call's call_id (module docstring): inside an inner=True step the outer call's, else a new one
    call_id = (os.environ.get(CALL_ENV) if share_in else None) or new_call_id()
    share = None
    if inner or SHARE_ENV in env or CALL_ENV in env:   # the variables reach only the program of an inner=True step
        env = dict(env)
        env.pop(SHARE_ENV, None)
        env.pop(CALL_ENV, None)
        if inner:
            share = os.path.abspath(reports[0]) + RECORDS_SUFFIX
            with open(share, "w", encoding="utf-8"):
                pass
            env[SHARE_ENV] = share
            env[CALL_ENV] = call_id
    env = child_env(env, call_id)   # the program's mark (GUARD_CHILD_ENV): its KiCad Python may start (JUDGE_MERGED 2.1)
    notes = _note(argv, reports, watch)
    ucfg = user_cfg_fns()   # the user's own KiCad config, before and after each attempt (JUDGE_MERGED 3.4)
    uchg = []
    rec = {"step": step, "where": where, "call_id": call_id, "ok": False, "tries": [], "failed_s": 0.0}
    _register(rec, ctxs)   # start order (JUDGE_MERGED 2.5)
    mark = t_step
    out = err = ""
    passed = False
    full = lambda: share_in and _starts(share_in, step) >= KICAD_TRIES  # noqa: E731  (2.4: 3 starts per step per row)
    if full():
        sys.stderr.write("kicad_step: %s %s not started: %d starts of %s in this row\n" % (where or "-", step, KICAD_TRIES, step))
        sys.stderr.flush()
    else:
        for k in range(1, KICAD_TRIES + 1):
            if k > 1:
                add_failed(time.time() - mark)
                mark = time.time()
            for r in reports:
                if os.path.exists(r):
                    os.remove(r)
            _log(log, {"step": step, "where": where, "call_id": call_id, "try": k})
            started(step, k, where, call_id)
            if share:   # check B 乙 N2: the inner records file marks where each outer attempt starts
                _append({"outer": step, "try": k, "t": round(time.time(), 3)}, [share])
            u_before = user_cfg_take(ucfg)
            t_try = time.time()
            cmd = plan_cmd(step, k, reports, where) or argv
            rc, out, err, timed_out, secs = _attempt(cmd, env, timeout)
            att = attempt_record(k, rc, timed_out, secs, reports, t_try, err, ok_rcs)
            cause = att["cause"]
            uchg = user_cfg_check(ucfg, u_before, att, step, where, k)   # a change: the run stops (JUDGE_MERGED 3.4)
            rec["tries"].append(att)
            _log(log, {"step": step, "where": where, "call_id": call_id, "try": k, "rc": att["rc"], "cause": cause, "s": att["s"]})
            if entries is not None:   # pipeline.json's log, in _run's form (pipeline.py _run) plus the step
                result = ""
                for line in (out or "").splitlines():
                    if line.startswith("RESULT"):
                        result = line
                entries.append({"cmd": [os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)], "rc": att["rc"],
                                "s": round(secs, 3), "result": result, "stderr": (err or "")[-800:], "step": step})
            if cause is None and not uchg:
                rec["ok"] = True
                rec["failed_s"] = 0 if k == 1 else round(t_try - t_step, 2)
                if k > 1:
                    add_failed(t_try - mark)
                passed = True
                ended(step, k, where, att, call_id)
                break
            if cause is None:   # it passed, but changed the user's own KiCad config
                att["stop_cause"] = "user_config_changed"
                ended(step, k, where, att, call_id)
                sys.stderr.write("kicad_step: %s %s try %d passed, but the user's own KiCad config changed (%s); no further "
                                 "attempt, no further KiCad start in this process (JUDGE_MERGED 3.4)\n"
                                 % (where or "-", step, k, _list(uchg)))
                sys.stderr.flush()
                break
            after, stop = _after_failure(notes, reports, step, k, out, err, anchor=log)
            why = None
            if uchg:
                nxt, why = "no further attempt: the user's own KiCad config changed (%s)" % _list(uchg), "user_config_changed"
            elif stop:
                nxt, why = "no further attempt: input changed (%s)" % ", ".join(stop), "input_changed"
            elif rc in no_rerun:
                nxt, why = "no further attempt: rc %s is not rerun" % rc, "no_rerun"
            elif k == KICAD_TRIES:
                nxt, why = "no further attempt: %d attempts run" % KICAD_TRIES, "tries_used"
            elif full():
                nxt, why = "no further attempt: %d starts of %s in this row" % (KICAD_TRIES, step), "row_starts_used"
            else:
                nxt = None
            after["wait_s"] = 0 if nxt else RETRY_WAIT_S
            att["after"] = after
            if why:
                att["stop_cause"] = why
            ended(step, k, where, att, call_id)
            tail =err[-300:].strip().replace("\r", "").replace("\n", " | ")
            sys.stderr.write("kicad_step: %s %s try %d of at most %d failed (%s, rc=%s) after %.2f s; %s. stderr tail: %s\n"
                             % (where or "-", step, k, KICAD_TRIES, cause, att["rc"], secs,
                                nxt or "running it again in %d s" % RETRY_WAIT_S, tail))
            sys.stderr.flush()
            if nxt:
                break
            time.sleep(RETRY_WAIT_S)
    if not passed:
        rec["failed_s"] = round(time.time() - t_step, 2)
        add_failed(time.time() - mark)
    _emit(rec)
    inner_recs, inner_outer = _take_inner(share, where, ctxs, rec["tries"], call_id) if share else ([], [])
    if passed:
        return out, err
    if uchg:   # a stop, not the step's failure (JUDGE_MERGED 3.4): no further KiCad start, no failure row
        raise user_cfg_stop(rec, step, where, inner_recs)
    write_replay(rec, process, argv, reports, watch, timeout, no_rerun, ok_rcs, inner, env, pre, notes.get("job"))   # M26 U
    # .fail's cause is the first failed attempt's (ruling 2), fixed now
    e = KicadStepError("KiCad step %s (%s) failed after %d attempt(s): rcs %s, causes %s: %s %s" % (
        step, where, len(rec["tries"]), [t["rc"] for t in rec["tries"]], [t["cause"] for t in rec["tries"]],
        out[-1500:], err[-1500:]), rec, process)
    e.inner = inner_recs
    e.first_cause = first_cause(rec["tries"], inner_recs, inner_outer)   # check B 丙 N4 (inner_fail)
    raise e
