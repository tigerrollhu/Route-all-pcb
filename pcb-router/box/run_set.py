"""Detached fan-out benchmark runner for the Linux box (owner: G). Runs on Windows too (tests).

  python run_set.py start  <queue.json> --set NAME --pcbr BIN --workers N [--threads T] [options]
  python run_set.py run    --root DIR       the driver itself (what `start` launches detached)
  python run_set.py status --set NAME | --root DIR [--json]
  python run_set.py stop   --set NAME | --root DIR
  python run_set.py tables --set NAME | --root DIR

Per board it calls pipeline.run_one_lockfair, the per-board step of `pipeline.py batch`
(D), so rows.jsonl has batch's schema and every board runs the same pipeline.py command:
  "{py}" "<code>/router/py/pipeline.py" "{pcb}" "{dir}" --id "{id}" --threads T --pcbr "<BIN>"
  [--limits ..] [--from-stage ..]
On POSIX the command is prefixed with `env PCBR_KICAD_LOCK=<root>/locks/wK.lock
XDG_CONFIG_HOME=<root>/kcfg/wK/config XDG_CACHE_HOME=<root>/kcfg/wK/cache`. So each worker K has
its own KiCad lock (no cross-worker wait: the box has no shared KiCad) and its own copy of the
KiCad config (no two KiCad processes write one kicad_common.json). `env` execs python, so the
board's process tree keeps one root pid. On Windows there is no prefix (D's shared lock, as in batch).
TABLE.md / CENSUS.md come from bench.write_tables, as in batch.

Root: --root, else $PCBR_DATA/runs/box/<set>. Files there:
  set.json        the run's arguments, pcbr sha256, code commit, host facts (written by start)
  rows.jsonl      batch rows (one per finished board, appended)
  boards/<id>/    pipeline work dirs (as batch)
  box_done_<run>.jsonl  the resume ledger: ids finished in this run (rows may hold older ids)
  box_meta.jsonl  per board: worker, wall, peak memory (GB, PSS of the process tree), cap, kills
  boards/<id>/RUNARGS.json  the job's run record (RUN_RECORDS.md rules 1-3, AUDIT_MERGED M15): box/jenv.py run_record
                  of the board's process (argv, cmd, cwd, exe / script / pcbr sha256, env by RR rule 3) plus id, slot,
                  timeout_s, job_dir, kcfg (the copies' paths and hashes, JM 3.4) and environment_id; written by the
                  callback pipeline.run_one_lockfair calls before the process starts (a router without it is refused)
  driver.RUNARGS.jsonl  the driver's own run record, one line per start (written by start before the launch)
  running.json   live: running boards, done / total (every 5 s)
  driver.pid / driver.log
  DONE.json       completion marker: written last, after TABLE.md / CENSUS.md (chain on this)
  FAILED.json / STOPPED.json   the driver died on an exception / was stopped (no DONE.json)
  RUN_STOP.json   the run stopped for its environment (router kicad_step.KicadRunStop: a judge step refused by
                  kicad_env, a job dir without its copies, a change of the user's KiCad config; JUDGE_MERGED 3.4,
                  3.6-3.8, A8; v2 F9 / M02; coordinator 11-16 23:49): {run_id, rc 79, t, stop (the stop's record and
                  board), more_stops, rows_not_written}. No row for that board; no further board starts; the ledger gets
                  one line {run_id, run_stop, t} without an id, so a resume runs the board again; no close step,
                  tables or DONE.json; the driver exits 79. `close` refuses such a set (it is resumed, F9); `start`
                  moves the file aside (.prev) when it resumes or restarts.
  CLOSED.json    the close step ran (JUDGE_MERGED 5.3): every queue board the ledgers never finished got a row of kind
                  "missing board"; the driver runs it before DONE.json, and `close` runs it after a driver died. A
                  closed set is never resumed (start refuses it).
  JENV.json       a scored run's pinned environment (JUDGE_MERGED 3.1, 3.5), a byte copy of --jenv, written by start
  PLAN_RUNS.jsonl the plan register (AUDIT_MERGED M14, JUDGE_MERGED 5.1 "A table run has a plan"): `start --plan FILE`
                  (required with --jenv) appends one line {kind "start", t, host, plan, plan_sha256, plan_commit, run_id,
                  root, resume, pack {commit, tag}, pcbr_sha256, queue_sha256, ids_sha256, environment_id, pin,
                  rerun_of, run_roots, plan_run, arm_of} here and to the machine's <data root>/runs/PLAN_RUNS.jsonl,
                  before the driver starts; set.json records plan, plan_sha256 and run_roots (run keys). One run of a
                  plan may have several set dirs, its arms (JUDGE_MERGED 5.6; R2-15): its first start declares them
                  all (--run-root, repeated; default the set root alone) and is the run's (plan_run = its run_id,
                  arm_of null); another arm's start with the same list joins that run while it is the plan's latest
                  and the arm has not started (arm_of {run_id, root, t} of the first start; the run's plan_run and
                  rerun_of). Any other non-resume start of a plan whose board list (ids_sha256) already ran is refused
                  ("unplanned, not judged") unless --rerun-of names the earlier run's valid.json with verdict FAIL and
                  --rerun-cause names the cause (rerun_of {run_id, root, plan_run, run_roots, valid_json, valid_sha256,
                  cause} of the latest run). A resume continues its root's last start. plan_run_lines writes all arms'
                  starts of one run in one call (the shared pool, R2-16).
  POOL_LEDGER.jsonl the job ledger in the shared pool's form (AUDIT_MERGED M04, JUDGE_MERGED 5.6 "How the arms run":
                  set.json records the worker count and the job order, and valid.py compares the ledger with them):
                  {event "run", run_id, root, t, resume, code_id, workers, pid} at each driver start; {event "start",
                  run_id, arm (= root), root, id, attempt, slot, t} before a job; {event "end", ..., recorded true, error,
                  kinds} after its row; {event "abort", ..., why} for a job that wrote no row (the run's stop, `stop`);
                  {event "resume" | "void", ...} (M02). set.json "pool" {ledger, workers, job_order [[root, id], ...],
                  driver "run_set"}: the order is fixed at the run's first start (largest board file first, the ids the
                  run will start) and kept by a resume; the driver starts jobs in that order only. One run_set driver is
                  one pool for one set dir: two arms run by two drivers are two pools and fail 5.6 (box/pool.py runs the
                  arms of a look in one pool). A start that joins a run (R2-15) is refused when its threads, workers,
                  stage limits, timeouts, from_stage, redo or memory caps differ from the run's first arm's set.json.
  FOREIGN.log     RUN_RECORDS.md rule 6 (lines 2-4, AUDIT_MERGED M05; box/quiet.py): one JSON line per CPU sample (the
                  mean over a 5 s window per process, from CPU-time deltas) {t = the window's start, window_s, phase
                  "pre" | "run", id, slot, run_id, ok, broken, foreign_sum, max_single, system_cores, load1, top}. Every
                  job is timed (it runs under a bench timeout): it does not start while a guard is broken (the driver
                  samples again until none is); a monitor started with the job samples every 60 s while it runs. At the
                  job's end, at run time, its run record (boards/<id>/RUNARGS.json) and its box_meta line get
                  foreign_load (a guard was broken in a sample during the job) and foreign {log, every_s, window_s, pre
                  {t, ok}, samples, broken}; nobody adds or removes a mark later.
  VOID.json       v2 F9 / JUDGE_MERGED 5.3 "An interrupted run" (AUDIT_MERGED M02): a resume of a planned set (set.json
                  "plan") whose code (commit, tag, python hashes, pcbr binary), judge pack (PACKAGE.json), environment
                  (JENV.json, template, a re-measure of 3.2, language) or pin differs from the run before the stop makes
                  the run VOID; it counts as a look. Start, close and tables refuse a VOID set.
  partial/<id>.r<k>/  a planned set's resume (`start` again, same arguments, --resume-cause TEXT naming the stop's
                  cause outside both arms) moves each job that was in flight (a start event, no ledger entry) aside:
                  boards/<id> -> board, judge/<id> -> judge; they run again from fresh. The resume line {event
                  "resume", run_id, t, cause, stop {marker, record}, partials} goes to the ledger (no id) and the pool
                  ledger. `close` refuses a planned set while a queue board is unfinished (it is resumed), and `tables`
                  refuses a planned set that is not closed (no read-out before the last row).

Scored runs (JUDGE_MERGED 1.8, 3.1-3.8; start --jenv J --pin REF_PIN_<id>.json [--pin-root DIR] [--template DIR]):
start copies JENV.json next to set.json and records its sha256 (environment_id), checks the template's listing hash
and the language against it, measures every 3.2 item again (box/jenv.py remeasure; any difference: the set does not
start; M15, JM:234), and checks every queue board against the pin (pinseed.preflight; any problem: the set
does not start). Per job (box/kcfg.py): a fresh board copy and judge copy of the template, hash-checked, the board's
in its command (XDG_* or KICAD_CONFIG_HOME / KICAD_CACHE_HOME, PCBR_KICAD_JOBDIR, PCB_JENV), the judge's in this
driver's environment for bench.augment, so a scored run takes --workers 1 (parallel scored runs: box/pool.py); the
board's pinned files are copied into <root>/judge/<id> and checked first (pinseed.seed; a failure stops the job and is
recorded as pin_check). box_meta.jsonl records the job's environment id, copies, pin check and kicad_cli {path,
sha256, version} (M15). Every row gets kinds (X14), kicad_language (RULES_GAPS 18:18) and run_env_pcbr; set.json
records env_pcbr (every PCBR_ key in force, per-job keys aside; 5.6). The bench
timeouts default to pipeline.py's PW_TIMEOUT / HT_TIMEOUT (X14.3).

Memory (POSIX): each running board reserves its cap: --mem-hard (6 GB) for hard-tier boards
(id Hnn_... or a hardtier path), --mem-pw (2 GB) for PCBWorld boards. A board starts only when
the reserved total plus its cap stays within --mem-frac (0.85) of the cgroup / physical limit and
the free memory covers its cap. A monitor samples every board's process tree every 2 s. A tree
above its cap is killed (--mem-action kill), and its row says "memory cap" (crash) with the peak;
with --mem-action log it is only recorded. Windows: no monitor (tests only).

Resume: `start` again with the same arguments resumes (ledger ids are skipped; without --redo,
ids already in rows.jsonl are skipped too, as in batch). Different arguments need --restart
(new run id, new ledger; rows.jsonl is kept and appended to); to run boards that already have
rows again, add --redo (pipeline.py itself still reuses stages whose signatures are unchanged,
as batch --redo does; --from-stage S0 forces everything). A board killed by `stop` gets no row
and no ledger entry, so the resumed run does it again; board processes left over by a killed
driver are found by their work dir on the command line and killed before the resume.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
RPY = os.path.join(CODE, "router", "py")
sys.path.insert(0, RPY)
import plat  # noqa: E402

PIPELINE = os.path.join(RPY, "pipeline.py")
HARD_RE = re.compile(r"^H\d+_")
SNAP_S = 2.0
RUN_STOP_FILE = "RUN_STOP.json"   # the router's environment stop (Driver.run_stop)
RUN_STOP_RC = 79                  # = router kicad_step.STOP_RC
PLAN_RUNS = "PLAN_RUNS.jsonl"     # the plan register (M14): <data root>/runs/ and each set's own copy in its root
# list F kinds a row carries (JUDGE_MERGED X14.1), in this order; kind 8 is the read-out's
KINDS = ("crash", "error", "timeout", "backstop", "integrity reject", "missing measure", "missing board")
PER_JOB_PCBR = ("PCBR_KICAD_LOCK", "PCBR_KICAD_JOBDIR")   # per-job paths: in the job ledger, not compared (3.2, 5.6)
POOL_LEDGER = "POOL_LEDGER.jsonl"   # M04: the job ledger in the shared pool's event form
FOREIGN_LOG = "FOREIGN.log"         # M05: RUN_RECORDS rule 6's samples
VOID_FILE = "VOID.json"             # M02: v2 F9's VOID
# M04 (final JM 5.6 "How the arms run"): what the arms' set.json agree in (valid.py RUN_SAME, the same list)
ARM_SAME = ("threads", "workers", "limits", "timeout", "timeout_hard", "from_stage", "redo", "mem_hard_gb", "mem_pw_gb",
            "mem_frac", "mem_action")
FOREIGN_EVERY_S = 60.0   # M05 (rule 6 line 4): the monitor's sample every 60 s
QUIET_WINDOW_S = 5.0     # M05 (rule 6 line 2): one window of 5 s
SAMPLER = None           # the CPU sampler (window_s, own_pid) -> sample; None: box/quiet.py's (fixtures set a stand-in)


def jdump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def set_root(a):
    if getattr(a, "root", None):
        return os.path.abspath(a.root)
    if not getattr(a, "set", None):
        raise SystemExit("give --set NAME or --root DIR")
    return plat.data("runs", "box", a.set)


def is_hard(b):
    return bool(HARD_RE.match(b["id"])) or "hardtier" in b.get("pcb", "").lower()


def load_queue(cfg):
    import bench
    only = None
    if cfg.get("only"):
        only = cfg["only"].split(",")
    if cfg.get("only_file"):
        with open(cfg["only_file"], encoding="utf-8") as f:
            only = (only or []) + [x.strip() for x in f if x.strip() and not x.startswith("#")]
    boards = bench.load_boards(cfg["queue"], cfg.get("layers"), only, cfg.get("limit"))
    out = []
    for b in boards:
        b = dict(b)
        b["pcb"] = plat.map_path(b["pcb"])
        out.append(b)
    return out


CODE_PARTS = (("router", "py"), ("harness",), ("tools",), ("constraints",))  # as router/py/codecopy.py (D)


def code_parts(code):
    """codecopy-compatible content hash per CODE_PARTS dir of the tree `code` (files directly in it, no .pyc)"""
    parts = {}
    for part in CODE_PARTS:
        d = os.path.join(code, *part)
        h = hashlib.sha256()
        if os.path.isdir(d):
            for n in sorted(os.listdir(d)):
                p = os.path.join(d, n)
                if os.path.isfile(p) and not n.endswith(".pyc"):
                    h.update(n.encode("utf-8") + b"\0")
                    with open(p, "rb") as f:
                        h.update(f.read())
                    h.update(b"\0")
        parts["/".join(part)] = h.hexdigest()
    return parts


def code_py_hash(code, parts=None):
    """the rows' and DONE.json's code_py_hash (12 hex) of the tree `code`"""
    parts = parts if parts is not None else code_parts(code)
    return hashlib.sha256("".join("%s:%s\n" % kv for kv in sorted(parts.items())).encode()).hexdigest()[:12]


def code_info():
    """The code this driver runs: the package's commit, dirty = False (git archive of the commit), and
    codecopy-compatible content hashes per part (files directly in each dir, no .pyc), so a box row's
    python can be compared with a PC row's CODE.json `parts`."""
    commit, tag = code_commit()
    parts = code_parts(CODE)
    pkg = jload(os.path.join(CODE, "PACKAGE.json"), {}) or {}
    return {"code_git": commit, "code_tag": tag, "code_dirty": False if pkg.get("commit") else None,
            "code_py_hash": code_py_hash(CODE, parts), "code_parts": parts, "code_dir": RPY,
            "judge_git": pkg.get("judge_git"), "judge_dirty": (len(pkg["judge_dirty_files"]) > 0)
            if isinstance(pkg.get("judge_dirty_files"), list) else None}


BACKSTOP_STAGE = {"detail": "S3", "opt": "S5"}


def backstops(wd):
    """Stages whose wall backstop ended them: every <stage>.routes in the work dir (human*.routes
    excepted) with `STAT backstop <n>`, n != 0. detail -> S3, opt -> S5, others by file stem (rep1 ...)."""
    out = []
    try:
        names = sorted(os.listdir(wd))
    except OSError:
        return out
    for n in names:
        if not n.endswith(".routes") or n.startswith("human"):
            continue
        try:
            with open(os.path.join(wd, n), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("STAT backstop "):
                        v = line.split()
                        if len(v) > 2 and v[2] not in ("0", "0.0"):
                            out.append(BACKSTOP_STAGE.get(n[:-7], n[:-7]))
                        break
        except OSError:
            pass
    return out


def row_backstop(row, wd):
    """backstops(wd) plus the pipeline's row flags s3_backstop / s5_backstop (any S3 / S5 run of the board, S2's cut
    included; REVIEW_BACKSTOP step 2, pipeline 79ac67e+): the first run's flag is lost when detail.routes is replaced."""
    out = set(backstops(wd))
    if row.get("s3_backstop"):
        out.add("S3")
    if row.get("s5_backstop"):
        out.add("S5")
    return sorted(out)


def add_backstop_column(root, evaluate=None):
    """TABLE.md (bench.write_tables) gets a `backstop` column in its per-board table and one counted line (JUDGE_MERGED
    X5.1, X5.c): a backstop row is a result, scored like any other; the line prints all four and, as their own number,
    the backstop rows, their ids and how many of them are inside all four. `evaluate(bid, row)` -> all four (default:
    the judge's bench.evaluate_row)."""
    import bench
    tp = os.path.join(root, "TABLE.md")
    rows, _ = bench.load_rows(os.path.join(root, "rows.jsonl"))
    if not os.path.exists(tp) or not rows:
        return None
    flag = {}
    for bid, r in rows.items():
        bs = r.get("backstop")
        if bs is None:  # rows from before this field: read the work dir
            bs = backstops(os.path.join(root, "boards", bid))
        bs = sorted(set(bs) | ({"S3"} if r.get("s3_backstop") else set()) | ({"S5"} if r.get("s5_backstop") else set()))
        flag[bid] = bs
    with open(tp, encoding="utf-8") as f:
        lines = f.read().split("\n")
    out, in_board_table = [], False
    for ln in lines:
        if ln.startswith("| board |"):
            in_board_table = True
            out.append(ln + " backstop |")
            continue
        if in_board_table and ln.startswith("|---"):
            out.append(ln + "---|")
            continue
        if in_board_table and ln.startswith("| "):
            cell = ln[2:].split(" |", 1)[0].strip()
            stem = cell[:-1].rstrip() if cell.endswith("~") else cell   # bench cuts long ids to "<prefix> ~"
            hits = [b for b in flag if b == cell or (stem != cell and b.startswith(stem))]
            bid = hits[0] if len(hits) == 1 else None
            bs = flag.get(bid)
            out.append(ln + " %s |" % ("+".join(bs) if bs else "-"))
            continue
        in_board_table = in_board_table and ln.startswith("|")
        out.append(ln)
    n = len(rows)
    # all four by the judge's bench.evaluate_row (criterion 2 with the fab-floor types), as TABLE.md's own counts;
    # a row's own all4 field predates the fab types (coordinator 11-15)
    if evaluate is None:
        def evaluate(b, r):
            return bool(bench.evaluate_row(r, human=bench.human_stats(os.path.join(root, "boards", b)) or {})["all4"])
    ev4 = {b: bool(evaluate(b, r)) for b, r in rows.items()}
    all4 = sum(1 for b in rows if ev4[b])
    bsr = sorted(b for b, bs in flag.items() if bs)
    inside = sum(1 for b in bsr if ev4[b])
    note = ("Counted (JUDGE_MERGED X5.1: a backstop row is a result, scored like any other): all four %d of %d rows; "
            "backstop rows %d (%s), %d of them inside all four." % (all4, n, len(bsr), ", ".join(bsr) or "none", inside))
    for i, ln in enumerate(out):
        if ln.startswith("| board |"):
            out[i:i] = [note, ""]
            break
    with open(tp + ".tmp", "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    os.replace(tp + ".tmp", tp)
    return {"rows": n, "all4": all4, "backstop_rows": len(bsr), "backstop_ids": bsr, "backstop_in_all4": inside}


# ----------------------------------------------------------------------------------------------
# kinds (JUDGE_MERGED X14), the close step (5.3), env record (5.6), scored-run setup (1.8, 3.x)

def driver_error_row(bid, e, tb):
    """The set driver's own exception (X14.c): an error, not a crash."""
    return {"id": bid, "error": "run_set: %r" % (e,), "tail": tb[-1500:], "crash": False, "kinds": ["error"]}


def finish_kinds(row, mem_killed=False, cap=None, peak=None):
    """The row's `kinds` (X14.1) as this driver closes it: the memory kill is a crash with its cause in `error`;
    backstop (a result and bs stages) and integrity reject are added; a row from a pipeline that writes no kinds gets
    timeout / crash / error by X14.1's table; `crash` is true only when kinds holds crash (X14.2)."""
    k = list(row.get("kinds") or [])
    if "kinds" not in row:   # a pipeline before the crash retry's rows (no kinds): X14.1 from what the row records
        row["kinds_by"] = "run_set (the pipeline row had no kinds)"
        if row.get("bench_timed_out"):
            k.append("timeout")
        elif row.get("crash"):
            k.append("crash")
        elif row.get("error"):
            k.append("error")
    if mem_killed:
        row["error"] = "memory cap %.1f GB exceeded (peak %.2f GB); %s" % (cap or 0.0, peak or 0.0, row.get("error", ""))
        row["crash_cause"] = "memory cap"
        k = [x for x in k if x not in ("error", "timeout")] + ["crash"]
    res = row.get("unconnected") is not None and not ({"crash", "error", "timeout", "missing board"} & set(k))
    if res and (row.get("backstop") or row.get("s3_backstop") or row.get("s5_backstop")):
        k.append("backstop")
    if row.get("integrity_ok") is False:
        k.append("integrity reject")
    row["kinds"] = [x for x in KINDS if x in set(k)]
    row["crash"] = "crash" in row["kinds"]
    return row


def ledger_entry(row, meta):
    return {"id": row["id"], "t": plat.now_utc(), "error": row.get("error"), "kinds": row.get("kinds"),
            "mem_killed": meta.get("mem_killed"), "timed_out": meta.get("timed_out")}


def ledger_ids(root):
    ids = set()
    for p in sorted(os.listdir(root)):
        if p.startswith("box_done_") and p.endswith(".jsonl"):
            with open(os.path.join(root, p), encoding="utf-8") as f:
                for ln in f:
                    try:
                        ids.add(json.loads(ln)["id"])
                    except Exception:  # noqa: BLE001
                        pass
    return ids


def close_set(root):
    """5.3's close step: every queue board that no ledger of this set finished, and whose last row is not already a
    kind-7 row, gets a row of kind "missing board". -> the ids written. Writes CLOSED.json."""
    import bench
    cfg = jload(os.path.join(root, "set.json"), {}) or {}
    ids = [b["id"] for b in load_queue(cfg)]
    led = ledger_ids(root)
    rows, _ = bench.load_rows(os.path.join(root, "rows.jsonl"))
    todo = [i for i in ids if i not in led and "missing board" not in ((rows.get(i) or {}).get("kinds") or [])]
    with open(os.path.join(root, "rows.jsonl"), "a", encoding="utf-8") as f:
        for i in todo:
            f.write(json.dumps({"id": i, "error": "missing board: the set's ledger never finished it (close step, "
                                "JUDGE_MERGED 5.3)", "crash": False, "kinds": ["missing board"],
                                "kicad_steps": [], "kicad_steps_bench": []}) + "\n")
    prev = (jload(os.path.join(root, "CLOSED.json"), {}) or {}).get("closes", [])
    jdump(os.path.join(root, "CLOSED.json"), {"closes": prev + [{"t": plat.now_utc(), "written": todo,
                                                                  "run_id": cfg.get("run_id")}]})
    return todo


def refuse_closed(root):
    if os.path.exists(os.path.join(root, "CLOSED.json")):
        raise SystemExit("set %s is closed (CLOSED.json: its kind-7 rows are final); start a new set" % root)


def default_timeouts():
    """X14.3: the bench timeouts live in one place, pipeline.py's PW_TIMEOUT / HT_TIMEOUT."""
    import pipeline
    return pipeline.PW_TIMEOUT, pipeline.HT_TIMEOUT


def pcbr_env(environ, extra=None):
    """Every PCBR_ key in force (5.6; per-job paths aside), with --env's on top."""
    out = {k: v for k, v in environ.items() if k.startswith("PCBR_") and k not in PER_JOB_PCBR}
    out.update({k: v for k, v in (extra or {}).items() if k.startswith("PCBR_") and k not in PER_JOB_PCBR})
    return dict(sorted(out.items()))


S0_FILL1 = "PCBR_S0_FILL1"   # router ingest.kicad_one_thread's switch (JUDGE_MERGED A2)
_VALUE_END = r"(?![A-Za-z0-9_]|[.,:/+@-][A-Za-z0-9_])"   # the end of a value as --env takes it (a full stop may follow)


def s0_fill1(env_pcbr, plan, plan_sha256, scored):
    """JUDGE_MERGED A2 (a): "A scored run leaves it unset, unless it is the look's declared switch, recorded in set.json"
    (K, coordinator 11-17). value: PCBR_S0_FILL1 as the run has it in force (env_pcbr: the driver's environment with
    --env on top), else None. declared: the run's plan file (the table plan or the gate text, committed, M14), whose
    sha256 is plan_sha256, names PCBR_S0_FILL1=<value> as a whole token. A scored run with it in force and not declared
    is refused. -> ({"value", "declared"}, problem or None); start writes the block to set.json as s0_fill1."""
    v = (env_pcbr or {}).get(S0_FILL1)
    declared = False
    if v is not None and plan and plan_sha256 and os.path.isfile(plan):
        with open(plan, "rb") as f:
            b = f.read()
        if hashlib.sha256(b).hexdigest() == plan_sha256:
            tok = re.compile(r"(?<![A-Za-z0-9_])%s=%s%s" % (S0_FILL1, re.escape(v), _VALUE_END))
            declared = tok.search(b.decode("utf-8", "replace")) is not None
    prob = None
    if scored and v is not None and not declared:
        prob = ("%s=%s is in force in a scored run and its plan %s (sha256 %s) does not declare %s=%s: a scored run leaves "
                "it unset unless it is the look's declared switch (JUDGE_MERGED A2 (a))" % (
                    S0_FILL1, v, plan, plan_sha256, S0_FILL1, v))
    return {"value": v, "declared": declared}, prob


def pin_fill1_problems(manifest_path, man):
    """JUDGE_MERGED A2 (a): "The pin and confirmation jobs run with it unset." The pin a scored run reads: its manifest's
    built.switches and every confirmation file of the pin beside it (REF_PIN_<pin id>.confirm*.json: a confirmation
    record's switches, the register's entries' switches) hold no PCBR_S0_FILL1. -> [problems]"""
    out = []
    man = man if isinstance(man, dict) else {}
    sw = (man.get("built") or {}).get("switches")
    if isinstance(sw, dict) and S0_FILL1 in sw:
        out.append("pin %s was built with %s=%s (A2 (a): the pin job runs with it unset)" % (
            man.get("pin_id"), S0_FILL1, sw[S0_FILL1]))
    d = os.path.dirname(os.path.abspath(manifest_path))
    pre = "REF_PIN_%s.confirm" % man.get("pin_id")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not (n.startswith(pre) and n.endswith(".json")) or n[len(pre)] not in ".":
            continue
        rec = jload(os.path.join(d, n), {})
        recs = [rec] + list(rec.get("entries") or []) if isinstance(rec, dict) else []
        for e in recs:
            esw = e.get("switches") if isinstance(e, dict) else None
            if isinstance(esw, dict) and S0_FILL1 in esw:
                out.append("%s: a confirmation job of pin %s ran with %s=%s (A2 (a): it runs with it unset)" % (
                    n, man.get("pin_id"), S0_FILL1, esw[S0_FILL1]))
                break
    return out


def scored_problems(workers, jenv, pin):
    out = []
    if jenv and not pin:
        out.append("a scored run reads the pin (JUDGE_MERGED 1.8): give --pin")
    if pin and not jenv:
        out.append("a scored run needs its JENV.json (JUDGE_MERGED 3.8): give --jenv")
    if (jenv or pin) and workers != 1:
        out.append("--workers %d under a pinned environment: bench.augment's judge steps run in this driver's process, "
                   "so its jobs would share one judge config copy (3.4); give --workers 1, or run box/pool.py" % workers)
    return out


def plan_problems(jenv, plan, rerun_of, rerun_cause, run_roots=None):
    """M14 (final JM 5.1 "A table run has a plan"): start's argument problems about the plan; [] when none."""
    out = []
    if run_roots and not plan:
        out.append("--run-root without --plan (the run's set dirs are declared in the plan register)")
    if jenv and not plan:
        out.append("a scored run has a plan, committed before its first row (JUDGE_MERGED 5.1 'A table run has a plan', "
                   "AUDIT_MERGED M14): give --plan <the table plan or the gate text>")
    if plan and not os.path.isfile(plan):
        out.append("no plan file %s" % plan)
    if rerun_of and not plan:
        out.append("--rerun-of without --plan")
    if bool(rerun_of) != bool((rerun_cause or "").strip()):
        out.append("--rerun-of and --rerun-cause go together (a kept second run names its cause, JUDGE_MERGED 5.1)")
    return out


def ids_sha256(ids):
    """The id list's sha256 as tools/valid.py computes it: the ids in queue order, each followed by a newline."""
    return hashlib.sha256("".join(i + "\n" for i in ids).encode("utf-8")).hexdigest()


def plan_register_path():
    """The machine's plan register (M14): <data root>/runs/PLAN_RUNS.jsonl."""
    return plat.data("runs", PLAN_RUNS)


def plan_commit(path):
    """The commit that holds the plan file's bytes as they stand (JM 5.1 "committed before its first row"): the last
    commit that changed it, when HEAD's blob of it equals the file (git hash-object, with the repository's filters);
    None when it is in no repository, untracked, changed since, or there is no git ($PCBR_GIT, else git)."""
    git = os.environ.get("PCBR_GIT", "git")
    d, name = os.path.split(os.path.abspath(path))

    def g(*args):
        r = subprocess.run([git, "-c", "core.quotepath=off", "-C", d] + list(args), capture_output=True,
                           encoding="utf-8", errors="replace", timeout=30)
        return r.stdout.strip() if r.returncode == 0 else None
    try:
        rel = g("ls-files", "--full-name", "--error-unmatch", "--", name)
        if not rel:
            return None
        head = g("rev-parse", "HEAD:" + rel)
        if not head or head != g("hash-object", "--", name):
            return None
        return g("log", "-1", "--format=%H", "--", name) or None
    except Exception:  # noqa: BLE001
        return None


def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for x in f:
                try:
                    out.append(json.loads(x))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def run_roots_of(roots, root):
    """The run's set dirs as a line records them: absolute, one each, sorted (R2-15); none given: the set root alone."""
    out = {}
    for r in (roots or [root]):
        out.setdefault(os.path.normcase(os.path.abspath(r)), os.path.abspath(r))
    if roots and len(out) != len(roots):
        raise SystemExit("--run-root names a set dir twice: %s" % roots)
    return [out[k] for k in sorted(out)]


def _roots_key(x):
    """A register line's run roots, compared case-blind on Windows; a line without run_roots (before R2-15): its root."""
    rr = x.get("run_roots") if isinstance(x.get("run_roots"), list) and x.get("run_roots") else [x.get("root") or ""]
    return sorted(os.path.normcase(os.path.abspath(r)) for r in rr)


def _plan_run(x):
    """A line's run of the plan: plan_run (R2-15); a line without it (before R2-15) is a run of its own."""
    return x.get("plan_run") or x.get("run_id")


def plan_line(plan, cfg, root, boards, resume, rerun_of=None, rerun_cause=None, registers=(), commit_of=None,
              run_roots=None):
    """M14 (final JM 5.1: "One plan gives one run ... A second run of the same plan is 'unplanned, not judged' ...
    unless the first failed validity, and then both are kept and the cause is named"; 5.6: "Both arms of every look are
    run in one run"): this start's line of the plan register. The plan's starts on this board list are the non-resume
    lines with the same plan_sha256 and ids_sha256 in any of `registers` (the machine's and the set's own); they group
    into runs by plan_run. A run is declared at its first start with every set dir it has (run_roots; R2-15).
    - A non-resume start joins the latest run when it declares the same run_roots and its root has not started in
      that run: arm_of names the run's first start, plan_run and rerun_of are the run's (rerun_of given: SystemExit).
    - Any other non-resume start is a new run (plan_run = its run_id, arm_of null). When the plan already ran on this
      board list: SystemExit, unless rerun_of is a valid.json with verdict FAIL (rerun_cause names the cause); the line's
      rerun_of then names the latest run (its first start's run_id and root, its plan_run and run_roots).
    - A resume continues its root's last start under the plan (same run_roots; its plan_run and arm_of); no such
      start, other run_roots, or rerun_of on a resume: SystemExit."""
    plan = os.path.abspath(plan)
    psha = sha256_file(plan)
    isha = ids_sha256([b["id"] for b in boards])
    roots = run_roots_of(run_roots, root)
    mine = os.path.normcase(os.path.abspath(root))
    want = [os.path.normcase(r) for r in roots]
    if mine not in want:
        raise SystemExit("the set root %s is not one of its run's set dirs %s (--run-root)" % (root, roots))
    seen, starts = set(), []
    for p in registers:
        for x in read_jsonl(p):
            k = json.dumps(x, sort_keys=True)
            if k in seen:
                continue
            seen.add(k)
            if isinstance(x, dict) and x.get("plan_sha256") == psha and x.get("ids_sha256") == isha and not x.get("resume"):
                starts.append(x)
    starts.sort(key=lambda x: x.get("t") or "")
    runs = {}
    for x in starts:
        runs.setdefault(_plan_run(x), []).append(x)
    order = sorted(runs, key=lambda r: runs[r][0].get("t") or "")
    rerun, arm_of, prun = None, None, cfg.get("run_id")

    def started_in(xs):
        return any(os.path.normcase(os.path.abspath(x.get("root") or "")) == mine for x in xs)
    if resume:
        if rerun_of:
            raise SystemExit("--rerun-of on a resume: a resume continues its run (one run, v2 F9); a second run of the "
                             "plan is a new run (--restart or a new set)")
        own = [x for x in starts if started_in([x])]
        if not own:
            raise SystemExit("a resume continues a start under the plan, and %s has none for plan %s on this board list "
                             "in %s" % (root, plan, list(registers)))
        s = own[-1]
        if _roots_key(s) != want:
            raise SystemExit("a resume keeps its run's set dirs: %s started with %s, this start declares %s" % (
                root, s.get("run_roots") or [s.get("root")], roots))
        prun, arm_of = _plan_run(s), s.get("arm_of")
    else:
        last = order[-1] if order else None
        if last is not None and _roots_key(runs[last][0]) == want and not started_in(runs[last]):
            f = runs[last][0]
            if rerun_of:
                raise SystemExit("this start is an arm of run %s (first start %s in %s), which declared these set dirs; "
                                 "--rerun-of belongs to a run's first start" % (last, f.get("run_id"), f.get("root")))
            prun, rerun = last, f.get("rerun_of")
            arm_of = {"run_id": f.get("run_id"), "root": f.get("root"), "t": f.get("t")}
        elif rerun_of:
            v = jload(rerun_of)
            verdict = v.get("verdict") if isinstance(v, dict) else None
            if verdict != "FAIL":
                raise SystemExit("--rerun-of %s: verdict %r. A second run of a plan is kept only when the first failed "
                                 "validity (JUDGE_MERGED 5.1); otherwise it is 'unplanned, not judged'" % (rerun_of, verdict))
            f = runs[last][0] if last is not None else {}
            rerun = {"run_id": f.get("run_id"), "root": f.get("root"), "plan_run": last,
                     "run_roots": f.get("run_roots") or ([f.get("root")] if f else None),
                     "valid_json": os.path.abspath(rerun_of), "valid_sha256": sha256_file(rerun_of),
                     "cause": rerun_cause.strip()}
        elif last is not None:
            f = runs[last][0]
            raise SystemExit("plan %s already ran on this board list: run %s (first start %s in %s, %s, host %s; set dirs "
                             "%s). One plan gives one run; a second run is 'unplanned, not judged' (JUDGE_MERGED 5.1, v2 "
                             "4.5) unless the first failed validity: then give --rerun-of <its valid.json> --rerun-cause "
                             "<the cause>. Another arm of that run declares the same --run-root list; a run that stopped "
                             "or died is resumed (same arguments, no --restart), not started again" % (
                                 plan, last, f.get("run_id"), f.get("root"), f.get("t"), f.get("host"),
                                 f.get("run_roots") or [f.get("root")]))
    return {"kind": "start", "t": plat.now_utc(), "host": socket.gethostname(), "plan": plan, "plan_sha256": psha,
            "plan_commit": (commit_of or plan_commit)(plan), "run_id": cfg.get("run_id"), "root": os.path.abspath(root),
            "resume": bool(resume), "pack": {"commit": cfg.get("commit"), "tag": cfg.get("tag")},
            "pcbr_sha256": cfg.get("pcbr_sha256"), "queue_sha256": cfg.get("queue_sha256"), "ids_sha256": isha,
            "environment_id": cfg.get("environment_id"), "pin": (cfg.get("pin") or {}).get("id"), "rerun_of": rerun,
            "run_roots": roots, "plan_run": prun, "arm_of": arm_of}


def plan_run_lines(plan, arms, boards, register, rerun_of=None, rerun_cause=None, commit_of=None):
    """R2-16: every arm's start of one run in one call (the shared pool's way, JUDGE_FIX_BUILD_LOG 3.3), before any job
    starts. arms = [(cfg, set root), ...] in start order; run_roots = their roots. The first arm's line is the run's
    first start (rerun_of goes there); each other arm's is an arm of it. Each line goes to the machine register and the
    arm's own <root>/PLAN_RUNS.jsonl as it is made. -> the lines."""
    roots = [r for _, r in arms]
    out = []
    for i, (cfg, root) in enumerate(arms):
        ln = plan_line(plan, cfg, root, boards, False, rerun_of if i == 0 else None, rerun_cause if i == 0 else None,
                       registers=(register, os.path.join(root, PLAN_RUNS)), commit_of=commit_of, run_roots=roots)
        plan_write(ln, root, register)
        out.append(ln)
    return out


def plan_write(line, root, register):
    """Append the line to the machine's register and to the set's own <root>/PLAN_RUNS.jsonl, flushed to disk."""
    for p in (register, os.path.join(root, PLAN_RUNS)):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
            f.flush()
            os.fsync(f.fileno())


# ----------------------------------------------------------------------------------------------
# M04 (the pool block and the arms' settings), M02 (v2 F9: identity, VOID, resume)

def pool_block(root, workers, boards, done=()):
    """M04 (final JM 5.6): set.json's "pool" for this driver's own run: its job ledger, worker count and job order, the
    ids it will start (not `done`), largest board file first as `pipeline.py batch` (ties in queue order); each entry
    [set root, id] (the shared pool's entries name an arm; one run_set driver runs one set dir)."""
    r = os.path.abspath(root)
    todo = [b for b in boards if b["id"] not in set(done)]
    todo.sort(key=lambda b: -(os.path.getsize(b["pcb"]) if os.path.exists(b["pcb"]) else 0))
    return {"ledger": os.path.join(r, POOL_LEDGER), "workers": workers, "job_order": [[r, b["id"]] for b in todo],
            "driver": "run_set"}


def arm_problems(first, cfg):
    """M04 (final JM 5.6: "The two arms' set.json agree in threads, workers, stage limits, both timeouts, from_stage,
    redo and the memory caps"): the ARM_SAME keys in which a joining arm's cfg differs from the run's first arm's."""
    return sorted(k for k in ARM_SAME if (first or {}).get(k) != (cfg or {}).get(k))


def package_sha256():
    """The judge pack's PACKAGE.json sha256 (None outside a pack)."""
    p = os.path.join(CODE, "PACKAGE.json")
    return sha256_file(p) if os.path.isfile(p) else None


def code_identity(cfg, code, package_sha256=None):
    """M02 (final JM 5.3 "An interrupted run": "If the code of either arm (its tag, commit or binary), the judge pack or
    the environment differs in any way between the run before the stop and the resume, the run is VOID"): what must not
    change across a resume. code: code_info()'s."""
    pin = cfg.get("pin") or None
    return {"commit": cfg.get("commit"), "tag": cfg.get("tag"), "code_py_hash": (code or {}).get("code_py_hash"),
            "code_parts": (code or {}).get("code_parts"), "package_sha256": package_sha256,
            "pcbr_sha256": cfg.get("pcbr_sha256"), "environment_id": cfg.get("environment_id"),
            "pin": {"id": pin.get("id"), "manifest_sha256": pin.get("manifest_sha256")} if isinstance(pin, dict) else None,
            "template_sha256": cfg.get("template_sha256")}


def identity_diff(a, b):
    """The keys of two code identities that differ (a missing identity differs in every key)."""
    a, b = a or {}, b or {}
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def refuse_void(root):
    if os.path.exists(os.path.join(root, VOID_FILE)):
        raise SystemExit("set %s is VOID (%s: v2 F9, it counts as a look); it is never resumed or closed" % (
            root, os.path.join(root, VOID_FILE)))


def append_jsonl(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj) + "\n")
        f.flush()
        os.fsync(f.fileno())


class EnvNotRestored(SystemExit):
    """A scored start's environment or pin is not the set's (JENV.json, template, language, a 3.2 re-measure, the
    pin's files): the set does not start; on a resume the run is VOID (v2 F9)."""


def void_run(root, old, diff, why):
    """v2 F9: the resume cannot run under the same code, pack, pin and environment: VOID.json, a void line in the ledger
    (no id) and the pool ledger, then SystemExit. The run counts as a look (v2 3.5); its rows are kept."""
    rid = (old or {}).get("run_id")
    d = {"t": plat.now_utc(), "run_id": rid, "rule": "v2 F9 / JUDGE_MERGED 5.3 'An interrupted run' (AUDIT_MERGED M02)",
         "diff": sorted(diff), "why": why, "counts_as_a_look": True}
    jdump(os.path.join(root, VOID_FILE), d)
    append_jsonl(os.path.join(root, "box_done_%s.jsonl" % rid), {"run_id": rid, "event": "void", "t": d["t"], "diff": d["diff"]})
    append_jsonl(os.path.join(root, POOL_LEDGER), {"event": "void", "run_id": rid, "root": os.path.abspath(root),
                                                   "t": d["t"], "diff": d["diff"], "why": why})
    raise SystemExit("the resume of %s cannot run under the run's code, pack, pin and environment (%s: %s): the run is "
                     "VOID and counts as a look (v2 F9); %s written" % (root, ", ".join(d["diff"]), why,
                                                                       os.path.join(root, VOID_FILE)))


def f9_check(root, old, cfg, cause):
    """A planned set's resume (v2 F9): the code identity (code_identity) must equal the run's before the stop, else VOID;
    the resume names its cause outside both arms (--resume-cause), else it is refused. A set without a plan: nothing."""
    if not (old or {}).get("plan"):
        return
    d = identity_diff(old.get("code_id"), cfg.get("code_id"))
    if d:
        void_run(root, old, d, "the code identity changed between the run before the stop and the resume")
    if not (cause or "").strip():
        raise SystemExit("a resume of a planned run names the stop's cause outside both arms (machine, link, session, "
                         "disk, the slot rule; v2 F9): give --resume-cause TEXT")


def ledger_events(root):
    return read_jsonl(os.path.join(root, POOL_LEDGER))


def in_flight(root, run_id):
    """The jobs of this run that were started (a start event in the pool ledger) and that no ledger finished."""
    led = ledger_ids(root)
    me = os.path.normcase(os.path.abspath(root))
    out = []
    for e in ledger_events(root):
        if e.get("event") == "start" and e.get("run_id") == run_id \
                and os.path.normcase(os.path.abspath(e.get("root") or "")) == me \
                and e.get("id") not in led and e.get("id") not in out:
            out.append(e.get("id"))
    return out


def kill_orphans(root, log=None):
    """POSIX: board processes left by an earlier driver of this root that was killed (pipeline.py, pcbr, KiCad python:
    an argument under <root>/boards/): kill their trees before the boards are run again or moved aside.
    L21 (coordinator 11-17): a pid counts only as the process whose command line was read: its creation time is read
    before and after the command line (changed: not killed, a line), and its tree goes through plat.kill_tree with
    that time, which checks every member again just before its signal."""
    say = log or (lambda m: print(m, flush=True))
    if plat.IS_WIN:
        return
    mark = os.path.join(root, "boards") + os.sep
    me = os.getpid()
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == me:
            continue
        pid = int(name)
        st = plat.proc_start(pid)
        cl = plat.proc_cmdline(pid)
        if st is None or not any(x.startswith(mark) for x in cl):
            continue
        if plat.proc_start(pid) != st:
            say("orphan board process %d: its pid named another process while its command line was read (created %s "
                "before, %s after): not killed" % (pid, st, plat.proc_start(pid)))
            continue
        say("orphan board process %d (created %s): %s -> kill tree" % (pid, st, " ".join(cl)[:300]))
        plat.kill_tree(pid, start=st, log=say)


def set_aside(root, bid):
    """JM:329: a board's work dir and judge dir (boards/<id>, judge/<id>) moved to partial/<id>.r<k>/board and /judge,
    kept and never overwritten. -> {"id", "from": [...], "to": [...]} (empty lists when there was nothing)."""
    k = 1
    while os.path.exists(os.path.join(root, "partial", "%s.r%d" % (bid, k))):
        k += 1
    base = os.path.join(root, "partial", "%s.r%d" % (bid, k))
    moved = {"id": bid, "from": [], "to": []}
    for src, name in ((os.path.join(root, "boards", bid), "board"), (os.path.join(root, "judge", bid), "judge")):
        if os.path.exists(src):
            os.makedirs(base, exist_ok=True)
            os.replace(src, os.path.join(base, name))
            moved["from"].append(src)
            moved["to"].append(os.path.join(base, name))
    return moved


def finished_rows(root, ids):
    """The ids among ids that already have a finished row in the set's rows.jsonl."""
    import bench
    have = bench.load_rows(os.path.join(root, "rows.jsonl"))[0]
    return [i for i in ids if i in have]


def refuse_finished(root, ids):
    """J's scan 39 item 3 (coordinator 11-17; L9 made a rule): run_set never runs a board that has a finished row in
    its set again. A rerun would overwrite boards/<id>/, the files that row was made from (JUDGE_MERGED 5.1 :322, 5.7);
    it needs a new set dir. Raises SystemExit naming the boards."""
    fin = finished_rows(root, ids)
    if fin:
        raise SystemExit("set %s: %d boards already have a finished row and would run again, overwriting the files their "
                         "row was made from (boards/<id>/; JUDGE_MERGED 5.1, 5.7): %s; a rerun needs a new set dir" % (
                             root, len(fin), ", ".join(fin)))


def prepare_resume(root, cfg, cause):
    """v2 F9's resume of a planned set, before its driver starts: the stop's marker (STOPPED, FAILED, RUN_STOP, else
    DIED) and record; every job in flight (in_flight) moved aside from fresh: boards/<id> and judge/<id> to
    partial/<id>.r<k>/board and /judge, listed; one resume line {run_id, event "resume", t, cause, stop, partials} in the
    ledger (no id) and the pool ledger. -> {"stop", "partials"}."""
    rid = cfg.get("run_id")
    stop = None
    for k in ("RUN_STOP", "FAILED", "STOPPED"):
        p = os.path.join(root, k + ".json")
        if os.path.exists(p):
            stop = {"marker": k, "record": jload(p)}
            break
    stop = stop or {"marker": "DIED", "record": None}
    kill_orphans(root)
    parts = [set_aside(root, bid) for bid in in_flight(root, rid)]
    line = {"run_id": rid, "event": "resume", "t": plat.now_utc(), "cause": cause.strip(), "stop": stop, "partials": parts}
    append_jsonl(os.path.join(root, "box_done_%s.jsonl" % rid), line)
    append_jsonl(os.path.join(root, POOL_LEDGER), dict(line, root=os.path.abspath(root)))
    return {"stop": stop, "partials": parts}


def unfinished(root, cfg):
    """Queue boards that no ledger of this set finished and that have no kind-7 row."""
    import bench
    led = ledger_ids(root)
    rows, _ = bench.load_rows(os.path.join(root, "rows.jsonl"))
    return [b["id"] for b in load_queue(cfg) if b["id"] not in led
            and "missing board" not in ((rows.get(b["id"]) or {}).get("kinds") or [])]


def require_run_record(pipeline_mod):
    """M15 (RUN_RECORDS.md rule 1): the router's run_one_lockfair must take run_record, else no job could have its
    run record; SystemExit before any board."""
    import inspect
    if "run_record" not in inspect.signature(pipeline_mod.run_one_lockfair).parameters:
        raise SystemExit("this router's pipeline.run_one_lockfair takes no run_record: no job would have its run record "
                         "(RUN_RECORDS.md rule 1, AUDIT_MERGED M15); use a router with it")


def command_template(cfg, root, slot, job_env=None, is_win=None):
    """The board's pipeline.py command. With job_env (a scored job): the job's own config copy and PCB_JENV in the
    prefix, no per-worker config. Without: the per-worker config of the run_set before JUDGE_MERGED (not scored)."""
    is_win = plat.IS_WIN if is_win is None else is_win

    def lit(s):
        return s.replace("{", "{{").replace("}", "}}")
    t = '"{py}" "%s" "{pcb}" "{dir}" --id "{id}" --threads {threads} --pcbr "%s"' % (lit(PIPELINE), lit(cfg["pcbr"]))
    if cfg.get("limits"):
        t += " --limits " + cfg["limits"]
    if cfg.get("from_stage"):
        t += " --from-stage " + cfg["from_stage"]
    extra = "".join('"%s=%s" ' % (lit(k), lit(v)) for k, v in sorted((cfg.get("env") or {}).items()))
    lockp = os.path.join(root, "locks", "w%d.lock" % slot)
    if job_env:
        pre = 'env "PCBR_KICAD_LOCK=%s" %s%s' % (lit(lockp), "".join('"%s=%s" ' % (lit(k), lit(v)) for k, v in sorted(job_env.items())), extra)
        return pre + t   # on Windows: Git's env.exe on PATH (as the branch below)
    if is_win:
        return ("env " + extra + t) if extra else t   # tests only (Git's env.exe on PATH)
    kc = os.path.join(root, "kcfg", "w%d" % slot)
    pre = 'env "PCBR_KICAD_LOCK=%s" "XDG_CONFIG_HOME=%s" "XDG_CACHE_HOME=%s" %s' % (
        lit(lockp), lit(os.path.join(kc, "config")), lit(os.path.join(kc, "cache")), extra)
    return pre + t


def code_commit():
    pkg = jload(os.path.join(CODE, "PACKAGE.json"), {}) or {}
    if pkg.get("commit"):
        return pkg["commit"], pkg.get("tag")
    try:
        git = os.environ.get("PCBR_GIT", "git")
        c = subprocess.run([git, "-C", os.path.join(CODE, "router"), "rev-parse", "HEAD"], capture_output=True,
                           text=True, timeout=20).stdout.strip()
        return (c or None), None
    except Exception:  # noqa: BLE001
        return None, None


# ----------------------------------------------------------------------------------------------
# start / status / stop

RUN_KEYS = ("queue", "queue_sha256", "pcbr_sha256", "threads", "layers", "only", "only_file", "limit", "redo",
            "from_stage", "limits", "timeout", "timeout_hard", "code", "env", "env_pcbr", "environment_id", "pin",
            "plan_sha256", "run_roots", "workers")   # workers: M04 / v2 F9, a resume keeps the worker layout


def driver_alive(root):
    """The pid of this root's driver while it runs, else None. L21 (coordinator 11-17): driver.pid records the
    driver's creation time ("start"); the pid counts only while it is still that process (a reused pid is another
    process). A driver.pid without one (a driver started before L21) is read as before."""
    d = jload(os.path.join(root, "driver.pid"), {}) or {}
    pid = d.get("pid")
    if not pid:
        return None
    if d.get("start") is not None and plat.proc_start(pid) != d["start"]:
        return None
    if plat.IS_WIN:
        return pid if d.get("start") is not None or plat.pid_alive(pid) else None
    cl = plat.proc_cmdline(pid)
    # exact script: our run_set.py with "run" and this root on its command line
    if cl and any(x.endswith("run_set.py") for x in cl) and "run" in cl and root in cl:
        return pid
    return None


def row_language(meta):
    """A row's `kicad_language` (RULES_GAPS 11-16 18:18; the pin manifest's name): the language of the scored job's
    judge copy (box/kcfg.py records it on Windows), else None (an unscored row, or off the PC)."""
    return (((meta or {}).get("kcfg") or {}).get("judge") or {}).get("kicad_language")


def pin_register(manifest, pin_id):
    """The confirmation register's state at the look's start (AUDIT_MERGED M45 / M48 / M59; PIN_SCHEMA_AUDIT.md 4.,
    the 18:24 rule): {path, sha256, confirm_seq}. The register is REF_PIN_<pin id>.confirm.json beside the manifest;
    confirm_seq is its last entry's seq, 0 when there is none. Every row of the run carries it as pin_confirm_seq, and the
    run reads the register's value sets in that state only (pinseed.seed)."""
    import pinseed
    p = pinseed.register_path(manifest, pin_id)
    if not os.path.exists(p):
        return {"path": p, "sha256": None, "confirm_seq": 0}
    with open(p, "rb") as f:
        b = f.read()
    entries = json.loads(b.decode("utf-8")).get("entries") or []
    seq = max([e.get("seq") for e in entries if isinstance(e, dict) and isinstance(e.get("seq"), int)] or [0])
    return {"path": p, "sha256": hashlib.sha256(b).hexdigest(), "confirm_seq": seq}


def pin_supersedes_problems(manifest_path, man):
    """JM 1.9 / AUDIT_MERGED M47 (K, coordinator 13:2x): the pin a scored run reads, against the pins it may replace.
    - Its record REF_PIN_<pin id>.supersedes.json, when present, names the manifest (sha256) and the previous pin's
      manifest beside it (sha256), and pinseed.supersede_check passes (every moved board covered by a cause of 1.9's
      closed list; a default flip with no second pin stamped). The stamp is its own file
      REF_PIN_<pin id>.supersedes.stamp.json and names the record's sha256: a record changed after its stamp, or a
      stamp for other bytes, is refused (coordinator after M47); a stamp without its record is refused.
    - Without a record: a manifest of the same set in the same folder, with no switch set (built.switches empty) and an
      earlier built.time_utc, makes this switch-free pin a later pin of that set, which lists its moved boards with the
      cause in a record (JM 1.9): refused. The first pin of a set, and a gate's pin built with a switch (1.10), need none.
    -> [problems]"""
    import pinseed
    d = os.path.dirname(os.path.abspath(manifest_path))
    pid = man.get("pin_id")
    rp = pinseed.supersedes_path(manifest_path, pid)
    spth = pinseed.stamp_path(manifest_path, pid)   # the record's stamp, its own file (coordinator after M47)
    if os.path.exists(spth) and not os.path.exists(rp):
        return ["%s is there and the record %s it stamps is not" % (spth, rp)]
    if os.path.exists(rp):
        try:
            rec, rsha = pinseed.load(rp)
            stamp = pinseed.load(spth)[0] if os.path.exists(spth) else None
        except (OSError, ValueError) as e:
            return ["%s or %s unreadable: %r" % (rp, spth, e)]
        probs = []
        with open(manifest_path, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != rec.get("manifest_sha256"):
                probs.append("%s: manifest_sha256 %r is not the manifest's" % (rp, rec.get("manifest_sha256")))
        pp = os.path.join(d, os.path.basename(str((rec.get("prev") or {}).get("manifest") or "")))
        if not os.path.isfile(pp):
            return probs + ["%s: the previous pin's manifest %s is not beside it" % (rp, pp)]
        prev, psha = pinseed.load(pp)
        if psha != (rec.get("prev") or {}).get("manifest_sha256"):
            probs.append("%s: the previous manifest's sha256 %s is not the record's %r" % (
                rp, psha, (rec.get("prev") or {}).get("manifest_sha256")))
        return probs + pinseed.supersede_check(prev, man, rec, stamp=stamp, rec_sha256=rsha)["problems"]
    built = man.get("built") or {}
    if built.get("switches"):
        return []
    earlier = []
    for n in sorted(os.listdir(d)):
        if not (n.startswith("REF_PIN_") and n.endswith(".json")) or ".confirm." in n or \
                n.endswith(".supersedes.json") or n.endswith(".supersedes.stamp.json") or \
                os.path.normcase(os.path.join(d, n)) == os.path.normcase(os.path.abspath(manifest_path)):
            continue
        try:
            o, _ = pinseed.load(os.path.join(d, n))
        except (OSError, ValueError):
            continue
        ob = o.get("built") if isinstance(o, dict) else None
        if not isinstance(ob, dict) or "boards" not in o:
            continue   # not a manifest
        if o.get("set") == man.get("set") and not ob.get("switches") and str(ob.get("time_utc") or "") < \
                str(built.get("time_utc") or ""):
            earlier.append(o.get("pin_id"))
    if earlier:
        return ["pin %s comes after pin(s) %s of set %r and has no %s: a new pin lists its moved boards with the cause "
                "(JM 1.9; pins\\newpin.py record)" % (pid, earlier, man.get("set"), os.path.basename(rp))]
    return []


# ---- arm B's kind 8 run again alone (AUDIT_MERGED M26 U; final v2 F10 (b), (c); coordinator 11-17 after M47) -----------
KIND8_FILE = "kind8_reruns.jsonl"   # readout.random_kind8 reads it (J2; READOUT_BUILD_LOG M26 U)
KIND8_DIR = "kind8"
KIND8_TRIES = 2                     # F10 (b): "at most 2 times"
QUIET_WAIT_S = 60                   # a busy box is sampled again after this (RR rule 6: every 60 s)


def first_rows(root):
    """{id: the first row of the id in rows.jsonl} (JM 0.1 Row :33, 5.3 :330: a later row is never the result), with a
    hard-tier row's judge record joined as readout.load_arm joins it (judge.json's kicad_steps; fail_hard)."""
    sys.path.insert(0, os.path.join(CODE, "tools"))
    import valid as V
    out = {}
    for r in read_jsonl(os.path.join(root, "rows.jsonl")):
        if isinstance(r, dict) and r.get("id") is not None and r["id"] not in out:
            out[r["id"]] = r
    for bid, r in out.items():
        if V.hard_tier(r) and V.has_result(r):
            j, _ = V.read_judge_json(root, bid)
            if isinstance(j, dict):
                r["kicad_steps"] = list(r.get("kicad_steps") or []) + [s for s in (j.get("kicad_steps") or [])
                                                                       if isinstance(s, dict)]
                if isinstance(j.get("fail_hard"), dict):
                    r["fail_hard"] = j["fail_hard"]
    return out


def find_replay(root, bid, step, where, call_id):
    """The replay record the router wrote for that failed step (router kicad_step: <dir of its first report>\\kicad_fail\\
    <step>_replay[_n].json) under the job's folders boards\\<id> and judge\\<id>, matched by its call_id (and step,
    where). -> (path, record, sha256) or (None, None, None)."""
    if not call_id:
        return None, None, None
    for top in (os.path.join(root, "boards", bid), os.path.join(root, "judge", bid)):
        for dp, dn, fn in os.walk(top):
            dn.sort()
            if os.path.basename(dp) != "kicad_fail":
                continue
            for n in sorted(fn):
                if not (n.startswith("%s_replay" % step) and n.endswith(".json")):
                    continue
                p = os.path.join(dp, n)
                try:
                    with open(p, "rb") as f:
                        b = f.read()
                    rec = json.loads(b.decode("utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(rec, dict) and rec.get("call_id") == call_id and rec.get("step") == step and \
                        (where is None or rec.get("where") == where):
                    return p, rec, hashlib.sha256(b).hexdigest()
    return None, None, None


def keep_listed(root, bid, path, sha):
    """JM 5.1 :322 (coordinator item 6): the replay record is a kept file of the job: boards\\<id>\\KEEP.json lists it
    (its path from boards\\<id>, "/") with this sha256, and the store holds that blob. -> None, or the problem."""
    bd = os.path.join(root, "boards", bid)
    try:
        with open(os.path.join(bd, "KEEP.json"), encoding="utf-8") as f:
            k = json.load(f)
    except (OSError, ValueError) as e:
        return "the job's keep manifest boards\\%s\\KEEP.json is missing or unreadable (%r)" % (bid, e)
    rel = os.path.relpath(path, bd).replace("\\", "/")
    ent = [e for e in (k.get("files") or []) if isinstance(e, dict) and str(e.get("path")).replace("\\", "/") == rel]
    if not ent:
        return "the replay record %s is not in the job's keep manifest" % rel
    if ent[0].get("sha256") != sha:
        return "the replay record %s has sha256 %s, its keep manifest entry %s: it changed after the run" % (
            rel, sha, ent[0].get("sha256"))
    blob = os.path.join(root, "store", str(sha))
    if not os.path.isfile(blob) or sha256_file(blob) != sha:
        return "the keep manifest's blob store\\%s of the replay record is missing or differs" % sha
    return None


def pack_problems(cfg, root=None, code=None):
    """v2 3.6 extended (coordinator 11-17 on M26 U): the code tree the reruns run is the run's package. A script's own
    sha256 does not cover the modules it imports, so the whole tree is checked: set.json's code is this driver's tree
    (`code`, default CODE); its PACKAGE.json names set.json's commit and tag; every file PACKAGE.json lists has its
    sha256 there; no .py in the tree (outside __pycache__) that PACKAGE.json does not list; the tree's code_py_hash
    (code_info) is DONE.json's and every row's that carries one, and a row's code_git is the package's commit.
    -> problems ([] = the run's package)"""
    code = os.path.abspath(code or CODE)
    want = cfg.get("code")
    if not want:
        return ["set.json names no code tree"]
    want = os.path.abspath(want)
    probs = []
    if os.path.normcase(want) != os.path.normcase(code):
        probs.append("this driver's code %s is not the run's code tree %s" % (code, want))
    pkg = jload(os.path.join(want, "PACKAGE.json"))
    if not isinstance(pkg, dict):
        return probs + ["no readable PACKAGE.json in the run's code tree %s" % want]
    for k in ("commit", "tag"):
        if pkg.get(k) != cfg.get(k):
            probs.append("PACKAGE.json %s %r, set.json %s %r" % (k, pkg.get(k), k, cfg.get(k)))
    files = pkg.get("files")
    if not isinstance(files, dict) or not files:
        probs.append("PACKAGE.json lists no files")
        files = {}
    differ = []
    for rel, h in sorted(files.items()):
        try:
            hh = sha256_file(os.path.join(want, *str(rel).split("/")))
        except OSError:
            hh = None
        if hh != h:
            differ.append(rel)
    if differ:
        probs.append("%d files differ from PACKAGE.json (or are missing): %s" % (len(differ), differ[:8]))
    extra = []
    for dp, dn, fn in os.walk(want):
        dn[:] = sorted(d for d in dn if d != "__pycache__")
        for n in sorted(fn):
            if n.endswith(".py"):
                rel = os.path.relpath(os.path.join(dp, n), want).replace("\\", "/")
                if rel not in files:
                    extra.append(rel)
    if extra:
        probs.append("%d .py files in the tree that PACKAGE.json does not list: %s" % (len(extra), extra[:8]))
    ph = code_py_hash(want)
    if root:
        done = jload(os.path.join(root, "DONE.json"))
        if isinstance(done, dict) and done.get("code_py_hash") and done["code_py_hash"] != ph:
            probs.append("DONE.json code_py_hash %s, the tree's %s" % (done["code_py_hash"], ph))
        for bid, r in sorted(first_rows(root).items()):
            if r.get("code_py_hash") and r["code_py_hash"] != ph:
                probs.append("row %s: code_py_hash %s, the tree's %s" % (bid, r["code_py_hash"], ph))
            if r.get("code_git") and r["code_git"] != pkg.get("commit"):
                probs.append("row %s: code_git %s, PACKAGE.json commit %s" % (bid, r["code_git"], pkg.get("commit")))
    return probs


KEEP_FILE = "KEEP.json"
KEEP_NAME_RE = re.compile(r"^KEEP(_\d+)?\.json$")   # a job's keep manifests in boards/<id>: never listed themselves
REPLAY_NAME_RE = re.compile(r"_replay(_\d+)?\.json$")   # router kicad_step: kicad_fail\<step>_replay[_n].json
STORE_DIR = "store"


class KeepError(Exception):
    """the keep manifest cannot be written (a store blob that is not its sha256, a file that changed while kept)"""


def keep_rel(bd, p):
    """A kept file's path in its job's manifest: from boards/<id>, "/" separated (a file on another drive: its absolute
    path, "/" separated)."""
    try:
        return os.path.relpath(os.path.abspath(p), bd).replace("\\", "/")
    except ValueError:
        return os.path.abspath(p).replace("\\", "/")


def file_stat(p):
    """{size, mtime_ns, ctime_ns, ino, dev} of p (os.stat, links followed)"""
    s = os.stat(p)
    return {"size": s.st_size, "mtime_ns": s.st_mtime_ns, "ctime_ns": s.st_ctime_ns, "ino": s.st_ino, "dev": s.st_dev}


def _store_put(store, p, link=False):
    """p's bytes into <store>/<sha256> -> (sha256, size, how, stored bytes). An existing blob is checked and never
    written over (how "have", 0 bytes). A new one goes through a part file of its own name and os.replace, its bytes
    checked again: with `link` a hard link to p (how "link", 0 bytes: the blob is p's own file; coordinator 11-17
    question 2), else, or when the link cannot be made (os.link raises OSError: another file system, NTFS's 1023 links
    per file, a file system without hard links, a file the user may not link), a copy (how "copy", its size). A linked
    blob changes with its file: a later write to the file is found by the sha256 valid 5.7c and kind8 compute again."""
    sha = sha256_file(p)
    blob = os.path.join(store, sha)
    if os.path.exists(blob):
        if sha256_file(blob) != sha:
            raise KeepError("store blob %s is not its sha256 (kept file %s); not written over" % (blob, p))
        return sha, os.path.getsize(blob), "have", 0
    os.makedirs(store, exist_ok=True)
    part = os.path.join(store, ".part.%d.%d.%s" % (os.getpid(), threading.get_ident(), os.urandom(6).hex()))
    how = "copy"
    if link:
        try:
            os.link(p, part)
            how = "link"
        except OSError:
            how = "copy"
    if how == "copy":
        shutil.copyfile(p, part)
    if sha256_file(part) != sha:
        raise KeepError("kept file %s changed while it was %s into the store" % (p, "linked" if how == "link" else "copied"))
    os.replace(part, blob)
    size = os.path.getsize(blob)
    return sha, size, how, size if how == "copy" else 0


def keep_job(root, bid, job_dir=None):
    """AUDIT_MERGED M36 (JM 5.1 :322: per job, every KiCad report, the project and rule-file copies each KiCad step
    loaded, the routes and board files the sign-off read, pipeline.json, the logs and the run record; one blob per
    sha256, one manifest per job; form J 18:37, valid.py 5.7c). Writes boards/<id>/KEEP.json once (a later job of the
    same id: KEEP_2.json, KEEP_3.json, ...; an existing manifest is never written over):
      {format, job, id, job_dir, t, files: [{path, sha256, size, stat}], missing: [...]}
    listing every regular file under boards/<id>, judge/<id> and the job's config dir `job_dir` (the KiCad config
    copies its steps loaded), never a keep manifest, and every input a replay record of the job names (kicad_fail\\
    <step>_replay*.json: the keys of its inputs_before and inputs_after, wherever they are, the step's program too;
    coordinator 11-17 after M26 U and after K-L20); `path` from boards/<id> with "/" (keep_rel); `stat` the file's
    {size, mtime_ns, ctime_ns, ino, dev} as the job left it, at its end, before its blob is made; `missing` the replay
    inputs that no longer exist. Each file's bytes go to <root>/store/<sha256> (_store_put): a file in the job's own
    folders (boards/<id>, judge/<id>, job_dir) as a hard link, a replay input outside them as a copy (a link changes the
    file's ctime on Linux, and such a file may be another job's input, compared by stat; coordinator 11-17 question
    2); each entry's `store` says link, copy or have (the blob was there), the manifest's `stored_bytes` the bytes
    copied. A KeepError (or OSError) leaves no manifest. Runs after the job's process and its clocks (Driver._work).
    -> {path, files, new_blobs, bytes, missing, linked, copied, stored_bytes}"""
    root = os.path.abspath(root)
    bd = os.path.join(root, "boards", bid)
    os.makedirs(bd, exist_ok=True)
    tops = [bd, os.path.join(root, "judge", bid)] + ([os.path.abspath(job_dir)] if job_dir else [])
    paths, seen, own = [], set(), set()

    def add(p, mine=False):
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            paths.append(os.path.abspath(p))
            if mine:
                own.add(k)
    replays = []
    for top in tops:
        if not os.path.isdir(top):
            continue
        for dp, dn, fn in os.walk(top):
            dn.sort()
            for n in sorted(fn):
                p = os.path.join(dp, n)
                if dp == bd and KEEP_NAME_RE.match(n):
                    continue
                if not os.path.isfile(p):
                    continue
                add(p, mine=True)
                if os.path.basename(dp) == "kicad_fail" and REPLAY_NAME_RE.search(n):
                    replays.append(p)
    missing = []
    for rp in replays:
        rec = jload(rp, {}) or {}
        for key in ("inputs_before", "inputs_after"):
            ins = rec.get(key)
            for p in sorted(ins) if isinstance(ins, dict) else []:
                if os.path.isfile(p):
                    add(p)
                elif p not in missing:
                    missing.append(p)
    store = os.path.join(root, STORE_DIR)
    files, total, stored, hows = [], 0, 0, {"link": 0, "copy": 0, "have": 0}
    for p in paths:
        st = file_stat(p)
        sha, size, how, nb = _store_put(store, p, link=os.path.normcase(p) in own)
        now = file_stat(p)
        if how == "link":   # the link itself changes the file's ctime on Linux (its link count); size, mtime, ino, dev
            now["ctime_ns"] = st["ctime_ns"]   # still show a write, and the blob's bytes were checked after the link
        if now != st:
            raise KeepError("kept file %s changed while it was kept" % p)
        files.append({"path": keep_rel(bd, p), "sha256": sha, "size": size, "stat": st, "store": how})
        hows[how] += 1
        total += size
        stored += nb
    files.sort(key=lambda e: e["path"])
    man = {"format": 1, "job": os.path.basename(os.path.abspath(job_dir)) if job_dir else bid, "id": bid,
           "job_dir": os.path.abspath(job_dir) if job_dir else None, "t": plat.now_utc(), "files": files,
           "missing": missing, "stored_bytes": stored, "store_how": hows}
    k = 1
    while True:
        mp = os.path.join(bd, KEEP_FILE if k == 1 else "KEEP_%d.json" % k)
        try:
            with open(mp, "x", encoding="utf-8") as f:
                json.dump(man, f, indent=1)
            break
        except FileExistsError:
            k += 1
    return {"path": mp, "files": len(files), "new_blobs": hows["link"] + hows["copy"], "bytes": total, "missing": missing,
            "linked": hows["link"], "copied": hows["copy"], "stored_bytes": stored}


REPLAY_FORMAT_READ = 2   # router kicad_step REPLAY_FORMAT: inputs by stat (K-L20 as changed, coordinator 11-17)


def keep_entries(root, bid, name=KEEP_FILE):
    """{normcase(path from boards/<id>): entry} of the job's keep manifest, or None when it is missing or not
    {files: [...]}"""
    k = jload(os.path.join(root, "boards", bid, name))
    if not isinstance(k, dict) or not isinstance(k.get("files"), list):
        return None
    return {os.path.normcase(str(e.get("path")).replace("/", os.sep)): e for e in k["files"] if isinstance(e, dict)}


def _outside_code(argv, code):
    """the .py files on the step's command line that are not in the tree `code` (none: [])"""
    base = os.path.normcase(os.path.abspath(code)) + os.sep
    out = []
    for x in argv or []:
        if isinstance(x, str) and x.lower().endswith(".py"):
            if not os.path.normcase(os.path.abspath(x)).startswith(base):
                out.append(x)
    return out


def _quiet_default(root, label):
    """RR rule 6 by CPU, before each attempt: on the PC tools\\item3\\quiet_check.ps1 (its gates; FOREIGN.log in
    <root>\\kind8); on the box the 1-minute load and every process outside this driver's tree above 0.5 core over a
    5 s window, all foreign together under 2 cores. -> {"ok", "t", ...}
    L19 (coordinator 11-17, Q2's rules): the box's sample is box/quiet.py's (the Driver's sampler): every foreign process
    above 0.5 core is recorded, none left out, and our own tree is quiet.tree's, guarded by creation time (a child is
    never created before its parent)."""
    log = os.path.join(root, KIND8_DIR, "FOREIGN.log")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    t = plat.now_utc()
    if plat.IS_WIN:
        ps = os.path.join(CODE, "tools", "item3", "quiet_check.ps1")
        p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps, "-Log", log, "-Label",
                            label, "-Exclude", str(os.getpid())], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, errors="replace")
        return {"ok": p.returncode == 0, "t": t, "check": "quiet_check.ps1", "rc": p.returncode,
                "line": (p.stdout or "").splitlines()[:1]}
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import quiet as quiet_mod
    s = quiet_mod.sample(5.0, os.getpid())   # kernel threads exempt; guards single (> 0.5 core) and sum (>= 2 cores)
    over = [(round(p["cores"], 2), p["pid"]) for p in s["top"][:s["over_half"]]]   # every one, none left out
    total = round(s["foreign_sum"], 2)
    load1 = s["load1"]
    ok = bool(s["ok"])
    with open(log, "a", encoding="utf-8") as f:
        f.write("[%s] %s load1=%.2f foreign_sum_cores=%.2f over_half=%s own=%d -> %s\n" % (
            t, label, load1 if load1 is not None else -1.0, total, over, s["own"], "PASS" if ok else "FAIL"))
    return {"ok": ok, "t": t, "load1": load1, "foreign_sum_cores": total, "over_half_core": over, "broken": s["broken"]}


def _remeasure_default(cfg):
    import jenv as jenv_mod
    with open(cfg["jenv"], encoding="utf-8") as f:
        j = json.load(f)
    return jenv_mod.remeasure(j, template=cfg.get("template"))


def kind8_reruns(root, arm="B", quiet=None, remeasure=None, host=None, sleep=None, pack=None):
    """`run_set.py kind8`: final v2 F10 (b) on arm B's set, after it ended (DONE.json or CLOSED.json; else SystemExit).
    Every board whose first row (first_rows) reads kind 8 of arm B's own step (readout.arm_state tool3: a shared step's
    failure is a drop, not a kind 8), in queue order, whatever it could change (RR rule 6 line 4), not yet in
    kind8_reruns.jsonl: its failed step (the fail record's step instance, readout.kicad_failure) is run again alone from
    its replay record through the router's kicad_step.replay_attempt, one attempt at a time, at most KIND8_TRIES, the
    first pass ends it (each attempt is one run of the call: never run()'s or S0's retry loop; the same time limit and
    pass test). It runs in a copy of the job's folders, <root>\\kind8\\<id>\\boards and \\judge (paths moved), with the
    job's config and cache as they were before the step's first attempt in a new folder per attempt
    (<root>\\kind8\\<id>\\job_try<k>). Before each attempt the quiet check (RR rule 6); a busy box is sampled again
    after QUIET_WAIT_S and is not an attempt; the board is never skipped. One line per board, appended at once:
    {id, arm, step, where, call_id, ok, cause, tries [attempt records], replay {path from root, sha256}, host,
    environment_id, quiet [samples], copy, t_start, t_end}. ok false, with its cause and no attempt, when:
      - not the look's machine (3.6: 'A quiet box' means the look's own machine): this host is not set.json's host, or
        JENV.json is not set.json's environment_id, or the remeasure of its items (jenv.remeasure) finds a difference;
      - not the run's code tree (3.6 extended, coordinator 11-17): pack(cfg) finds a problem (default pack_problems:
        this driver's tree, PACKAGE.json's files, commit and tag, no unlisted .py, DONE.json's and the rows'
        code_py_hash);
      - no replay record (an old run, or one the router did not write);
      - the record is not the one the job's keep manifest lists (KEEP.json, its store blob; JM 5.1 :322);
      - a .py on the step's command line is not in the run's code tree (set.json code);
      - the record is not format REPLAY_FORMAT_READ (inputs by stat; K-L20 as changed, coordinator 11-17);
      - the record lists a library a board folder's table names that could not be resolved (inputs_unresolved, or
        no such list);
      - the step changed its own input during the run (the record's stat before the first attempt and after the last
        differ);
      - an input is not in the job's KEEP.json (its content is proven only there), or KEEP.json's stat of it is not
        the record's after the step (written between the step's end and the job's end);
      - an input's sha256 now, in the job or in the copy, is not KEEP.json's.
    These runs change no row, no count and no kind (F10 (c)): rows.jsonl and the job's folders are only read.
    -> {"lines": the lines written now, "had": ids that had a line already}"""
    if arm != "B":
        raise SystemExit("kind8: v2 F10 (b) reruns arm B's kind 8 only (arm %r)" % arm)
    root = os.path.abspath(root)
    if not any(os.path.exists(os.path.join(root, n)) for n in ("DONE.json", "CLOSED.json")):
        raise SystemExit("kind8: %s has not ended (no DONE.json, no CLOSED.json); F10 (b) runs after the look" % root)
    cfg = jload(os.path.join(root, "set.json"), {}) or {}
    if not cfg.get("environment_id") or not cfg.get("jenv"):
        raise SystemExit("kind8: %s is not a scored set (set.json has no environment id): F10 (b) reads a look" % root)
    sys.path.insert(0, os.path.join(CODE, "tools"))
    import readout as RO
    import kicad_step
    quiet = quiet or (lambda: _quiet_default(root, "kind8"))
    remeasure = remeasure or _remeasure_default
    sleep = sleep or time.sleep
    host = host if host is not None else socket.gethostname()
    rows = first_rows(root)
    try:
        order = [b["id"] for b in load_queue(cfg)]
    except Exception:  # noqa: BLE001  (the queue is the board order; rows' ids not in it follow, sorted)
        order = []
    order += sorted(i for i in rows if i not in order)
    cand = []
    for bid in order:
        r = rows.get(bid)
        if r is None or RO.arm_state(r)["state"] != "tool3":
            continue
        kf = RO.kicad_failure(r)
        s = kf[0] if kf else {}
        cand.append((bid, s.get("step"), s.get("where"), s.get("call_id")))
    lp = os.path.join(root, KIND8_FILE)
    had = {x.get("id") for x in read_jsonl(lp) if isinstance(x, dict)}
    same = []
    if host != cfg.get("host"):
        same.append("not the look's machine: host %r, the run's %r (v2 3.6, RR rule 6)" % (host, cfg.get("host")))
    else:
        jp = os.path.join(root, "JENV.json")
        jsha = sha256_file(jp) if os.path.exists(jp) else None
        if jsha != cfg.get("environment_id"):
            same.append("not the run's environment: JENV.json sha256 %s, the run's environment id %s" % (
                jsha, cfg.get("environment_id")))
        else:
            diff = remeasure(cfg)
            if diff:
                same.append("not the run's environment: this machine measures %d items differently (%s)" % (
                    len(diff), diff[:8]))
    if not same and cand:
        pp = (pack or (lambda c: pack_problems(c, root)))(cfg)
        if pp:
            same.append("not the run's code tree (v2 3.6 extended, coordinator 11-17): %s" % "; ".join(pp[:8]))
    written = []

    def put(line):
        with open(lp, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")
        written.append(line)
    for bid, step, where, call_id in cand:
        if bid in had:
            continue
        line = {"id": bid, "arm": "B", "step": step, "where": where, "call_id": call_id, "ok": False, "cause": None,
                "tries": [], "replay": None, "host": host, "environment_id": cfg.get("environment_id"), "quiet": [],
                "copy": None, "t_start": plat.now_utc()}

        def stop(cause):
            line.update(cause=cause, t_end=plat.now_utc())
            put(line)
        if same:
            stop(same[0])
            continue
        rp, rec, rsha = find_replay(root, bid, step, where, call_id)
        if rec is None:
            stop("no replay record for %s at %s (call_id %s): not shown random (an old run, or the router wrote none)"
                 % (step, where, call_id))
            continue
        line["replay"] = {"path": os.path.relpath(rp, root).replace("\\", "/"), "sha256": rsha}
        kp = keep_listed(root, bid, rp, rsha)
        if kp:
            stop(kp)
            continue
        out = _outside_code(rec.get("argv"), cfg.get("code") or "")
        if out or not cfg.get("code"):
            stop("the step's program %s is not in the run's code tree %s (v2 3.6 extended): the modules it imports are "
                 "not the package's" % (out, cfg.get("code")))
            continue
        if rec.get("format") != REPLAY_FORMAT_READ:
            stop("replay record format %r: kind8 reads format %d (inputs by stat, their content by KEEP.json; K-L20 as "
                 "changed)" % (rec.get("format"), REPLAY_FORMAT_READ))
            continue
        if rec.get("inputs_unresolved") or not isinstance(rec.get("inputs_unresolved"), list):
            stop("a library a table in the board's folder names could not be resolved, so its files are not known "
                 "(K-L19's rest, coordinator 11-17): %s" % (rec.get("inputs_unresolved"),))
            continue
        before, after = rec.get("inputs_before"), rec.get("inputs_after")
        if not rec.get("inputs_same") or not isinstance(before, dict) or not isinstance(after, dict) or before != after \
                or any(not v for v in before.values()):
            diff = sorted(os.path.basename(p) for p in set(before or {}) | set(after or {})
                          if not (before or {}).get(p) or (before or {}).get(p) != (after or {}).get(p))
            stop("the step changed its own input during the run (its stat before the first attempt and after the last "
                 "differ, or was not taken: %s)" % diff)
            continue
        bd = os.path.join(root, "boards", bid)
        keep = keep_entries(root, bid) or {}

        def kk(p):
            return os.path.normcase(keep_rel(bd, p).replace("/", os.sep))
        nl = sorted(os.path.basename(p) for p in before if kk(p) not in keep)
        if nl:
            stop("a replay input is not in the job's keep manifest (K-L20 as changed: its content is KEEP.json's "
                 "sha256): %s" % nl)
            continue
        mv = sorted(os.path.basename(p) for p in before if keep[kk(p)].get("stat") != after[p])
        if mv:
            stop("a replay input was written between the step's last attempt and the job's end (KEEP.json's stat is "
                 "not the record's after the step): %s" % mv)
            continue

        def changed(paths_now):
            bad = []
            for p in before:
                try:
                    h = sha256_file(paths_now(p))
                except OSError:
                    h = None
                if h != keep[kk(p)].get("sha256"):
                    bad.append(os.path.basename(p))
            return sorted(bad)
        bad = changed(lambda p: p)
        if bad:
            stop("an input changed after the run (its sha256 is not the job's KEEP.json's): %s" % bad)
            continue
        kd = os.path.join(root, KIND8_DIR, bid)
        if os.path.exists(kd):
            stop("%s exists without a line in %s: an earlier series of this board did not finish" % (kd, KIND8_FILE))
            continue
        remap = {}
        for part in ("boards", "judge"):
            src = os.path.join(root, part, bid)
            if os.path.isdir(src):
                dst = os.path.join(kd, part)
                shutil.copytree(src, dst, symlinks=True)
                remap[src] = dst
        line["copy"] = os.path.relpath(kd, root).replace("\\", "/")

        def moved(p):
            for a_, b_ in sorted(remap.items(), key=lambda kv: -len(kv[0])):
                if os.path.normcase(p).startswith(os.path.normcase(a_) + os.sep):
                    return b_ + p[len(a_):]
            return p
        bad = changed(moved)
        if bad:
            stop("an input in the copy is not the job's KEEP.json's (sha256): %s" % bad)
            continue
        for k in range(1, KIND8_TRIES + 1):
            while True:
                q = quiet()
                line["quiet"].append(dict(q, attempt=k))
                if q.get("ok"):
                    break
                sleep(QUIET_WAIT_S)   # not an attempt; the board is not skipped
            ev = os.path.join(kd, "try%d" % k)
            os.makedirs(ev)
            jd = os.path.join(kd, "job_try%d" % k) if rec.get("job") else None
            att = kicad_step.replay_attempt(rec, k, remap=remap, env=dict(os.environ), jobdir=jd, evidence=ev)
            line["tries"].append(att)
            if att.get("cause") is None:
                line["ok"] = True
                break
        if not line["ok"]:
            line["cause"] = "the step failed on every attempt run again (%d): arm B's output makes KiCad fail" % len(
                line["tries"])
        line["t_end"] = plat.now_utc()
        put(line)
    return {"lines": written, "had": sorted(i for i, *_ in cand if i in had)}


def cmd_kind8(a):
    res = kind8_reruns(set_root(a), arm=a.arm)
    print(json.dumps({"root": set_root(a), "written": [{k: x.get(k) for k in ("id", "ok", "cause")} for x in res["lines"]],
                      "had": res["had"]}, indent=1))
    return 0


def scored_setup(a, root, boards):
    """start's pre-flight of a scored run (JUDGE_MERGED 1.8, 3.5-3.7): -> set.json fields. Any problem: SystemExit,
    before any row exists."""
    import kcfg
    import pinseed
    sys.path.insert(0, os.path.join(CODE, "harness"))
    import kicad_env
    jp = os.path.join(root, "JENV.json")
    with open(a.jenv, "rb") as f:
        jb = f.read()
    if os.path.exists(jp):
        with open(jp, "rb") as f:
            if f.read() != jb:
                raise EnvNotRestored("%s exists and differs from --jenv %s (a set has one environment)" % (jp, a.jenv))
    jenv = json.loads(jb.decode("utf-8"))
    tpl = os.path.abspath(a.template or (jenv.get("kicad_config_template") or {}).get("path") or "")
    want = (jenv.get("kicad_config_template") or {}).get("listing_sha256")
    try:
        kcfg.check(tpl, want)
    except ValueError as e:
        raise EnvNotRestored("config template: %s" % e)
    lang_env = dict(os.environ, **kcfg.env_for(tpl, os.path.join(root, "kcfg", "_probe_cache"), root, plat.IS_WIN))
    if kicad_env.language_now(lang_env) != jenv.get("language"):
        raise EnvNotRestored("language in force %r is not JENV.json's %r (JUDGE_MERGED 3.6)" % (kicad_env.language_now(lang_env), jenv.get("language")))
    import jenv as jenv_mod
    diff = jenv_mod.remeasure(jenv, template=tpl)   # M15 (JM:234, J-A-31): every 3.2 item again, before any row
    if diff:
        raise EnvNotRestored("JENV.json %s: this machine measures %d of its items differently, the set does not start "
                             "(JUDGE_MERGED 3.2, M15): %s" % (a.jenv, len(diff), diff[:12]))
    man, msha = pinseed.load(os.path.abspath(a.pin))
    proot = os.path.abspath(a.pin_root) if a.pin_root else pinseed.default_root(man, plat.data())
    probs = pinseed.preflight(man, proot, boards)
    if probs:
        raise EnvNotRestored("pin %s: %d problems before the first row, the set does not start (1.8): %s" % (
            man.get("pin_id"), len(probs), probs[:5]))
    probs = pin_supersedes_problems(os.path.abspath(a.pin), man)   # JM 1.9 / M47: a new pin and its cause
    if probs:
        raise SystemExit("pin %s: %d problems with the pin it replaces, the set does not start (JM 1.9): %s" % (
            man.get("pin_id"), len(probs), probs[:5]))
    probs = pin_fill1_problems(os.path.abspath(a.pin), man)   # A2 (a): pin and confirmation jobs without PCBR_S0_FILL1
    if probs:
        raise SystemExit("pin %s: the set does not start (JUDGE_MERGED A2 (a)): %s" % (man.get("pin_id"), probs[:5]))
    if not os.path.exists(jp):
        with open(jp + ".tmp", "wb") as f:
            f.write(jb)
        os.replace(jp + ".tmp", jp)
    return {"environment_id": hashlib.sha256(jb).hexdigest(), "jenv": jp, "template": tpl, "template_sha256": want,
            "kicad_cli": (jenv.get("kicad") or {}).get("kicad_cli"),
            "pin": {"id": man.get("pin_id"), "manifest": os.path.abspath(a.pin), "manifest_sha256": msha, "root": proot,
                    "register": pin_register(os.path.abspath(a.pin), man.get("pin_id"))}}


def cmd_start(a):
    root = set_root(a)
    os.makedirs(root, exist_ok=True)
    refuse_closed(root)
    refuse_void(root)
    if driver_alive(root):
        print("driver already running (pid %s); `status` shows it" % driver_alive(root))
        return 1
    queue = os.path.abspath(a.queue)
    pcbr = os.path.abspath(a.pcbr)
    if not os.path.exists(queue):
        raise SystemExit("no queue " + queue)
    if not os.path.exists(pcbr):
        raise SystemExit("no pcbr binary " + pcbr)
    plan = getattr(a, "plan", None)
    probs = scored_problems(a.workers, a.jenv, a.pin) + plan_problems(a.jenv, plan, getattr(a, "rerun_of", None),
                                                                      getattr(a, "rerun_cause", None),
                                                                      getattr(a, "run_root", None))
    if probs:
        raise SystemExit("; ".join(probs))
    if a.timeout is None or a.timeout_hard is None:
        pw, ht = default_timeouts()
        a.timeout = pw if a.timeout is None else a.timeout
        a.timeout_hard = ht if a.timeout_hard is None else a.timeout_hard
    commit, tag = code_commit()
    env = {}
    for kv in a.env:
        k, sep, v = kv.partition("=")
        if not sep or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k) or not re.match(r"^[A-Za-z0-9_.,:/+@-]*$", v):
            raise SystemExit("--env wants KEY=VALUE with a plain value: %r" % kv)
        env[k] = v
    cfg = {"env": env or None, "env_pcbr": pcbr_env(os.environ, env), "environment_id": None, "pin": None,
           "queue": queue, "queue_sha256": sha256_file(queue), "pcbr": pcbr, "pcbr_sha256": sha256_file(pcbr),
           "workers": a.workers, "threads": a.threads, "layers": a.layers, "only": a.only,
           "only_file": os.path.abspath(a.only_file) if a.only_file else None, "limit": a.limit, "redo": a.redo,
           "from_stage": a.from_stage, "limits": a.limits, "timeout": a.timeout, "timeout_hard": a.timeout_hard,
           "fr": a.fr, "results": a.results, "title": a.title or os.path.basename(root),
           "mem_hard_gb": a.mem_hard, "mem_pw_gb": a.mem_pw, "mem_frac": a.mem_frac, "mem_action": a.mem_action,
           "code": CODE, "commit": commit, "tag": tag, "python": sys.executable,
           "plan": os.path.abspath(plan) if plan else None, "plan_sha256": sha256_file(plan) if plan else None,
           "run_roots": run_roots_of(getattr(a, "run_root", None), root) if plan else None}   # R2-15: the run's set dirs
    # JUDGE_MERGED A2 (a): PCBR_S0_FILL1 in set.json; a scored run has it only as its plan's declared switch (refused
    # here, before set.json, JENV.json or any job)
    cfg["s0_fill1"], fprob = s0_fill1(cfg["env_pcbr"], cfg["plan"], cfg["plan_sha256"], bool(a.jenv))
    if fprob:
        raise SystemExit(fprob)
    boards = load_queue(cfg)
    missing = [b["id"] for b in boards if not os.path.exists(b["pcb"])]
    if missing:
        raise SystemExit("%d boards missing on this machine, e.g. %s" % (len(missing), missing[:3]))
    sp = os.path.join(root, "set.json")
    old = jload(sp)
    # v2 F9 (M02): starting a planned set again that has no DONE.json, without --restart, is its resume
    f9 = bool(old and old.get("plan") and not a.restart and not os.path.exists(os.path.join(root, "DONE.json")))
    if a.jenv:
        try:
            cfg.update(scored_setup(a, root, boards))   # before any comparison: environment and pin are run keys
        except EnvNotRestored as e:
            if f9:
                void_run(root, old, ["environment"], str(e))   # "the same environment id cannot be restored": VOID
            raise
    cfg["code_id"] = code_identity(cfg, code_info(), package_sha256())   # M02: what a resume must not change
    resume = False
    if old:
        same = all(old.get(k) == cfg.get(k) for k in RUN_KEYS)
        if os.path.exists(os.path.join(root, "DONE.json")) and same and not a.restart:
            print("set already DONE (%s); --restart to run it again" % os.path.join(root, "DONE.json"))
            return 0
        if f9:   # VOID when the code, pack, pin or environment changed; a resume names its cause
            f9_check(root, old, cfg, getattr(a, "resume_cause", None))
        if not same and not a.restart:
            diff = [k for k in RUN_KEYS if old.get(k) != cfg.get(k)]
            raise SystemExit("set.json differs in %s; use --restart for a new run (rows.jsonl is kept)" % diff)
        resume = same and not a.restart
        cfg["run_id"] = old["run_id"] if resume else time.strftime("%Y%m%d-%H%M%S")
        cfg["created"] = old.get("created") if resume else plat.now_utc()
    else:
        cfg["run_id"] = time.strftime("%Y%m%d-%H%M%S")
        cfg["created"] = plat.now_utc()
    # M04: the worker count and the job order, fixed at the run's first start and kept by its resume
    if resume and isinstance(old.get("pool"), dict) and old["pool"].get("job_order") is not None:
        cfg["pool"] = old["pool"]
    else:
        done = set()
        if not a.redo:
            import bench
            done = set(bench.load_rows(os.path.join(root, "rows.jsonl"))[0])
        cfg["pool"] = pool_block(root, a.workers, boards, done)
    if a.redo:   # J's scan 39 item 3: a board with a finished row never runs again in this set (before anything moves)
        led_done, lp = set(), os.path.join(root, "box_done_%s.jsonl" % cfg["run_id"])
        if resume and os.path.exists(lp):   # this run's own finished jobs are skipped by its driver
            with open(lp, encoding="utf-8") as f:
                led_done = {x.get("id") for x in (json.loads(ln) for ln in f if ln.strip()) if x.get("id")}
        refuse_finished(root, [b["id"] for b in boards if b["id"] not in led_done])
    cpus = plat.cpu_count()
    pm, pc = plat.pids_max(), plat.pids_current()
    need = a.workers * (a.threads + 60)
    cfg.update({"host": socket.gethostname(), "cpus": cpus, "mem_limit_gb": plat.mem_limit_gb(),
                "pids_max": pm, "pids_current": pc, "total": len(boards)})
    if pm and pc is not None and pc + need > 0.6 * pm and not a.force:
        raise SystemExit("pids: %d used + %d needed > 60%% of pids.max %d (use fewer workers or --force)" % (pc, need, pm))
    if a.workers * a.threads > 2 * cpus and not a.force:
        raise SystemExit("workers x threads = %d > 2 x %d cpus (--force to allow)" % (a.workers * a.threads, cpus))
    pline = None
    if plan:   # M14: refused here (a second run of the plan) before anything in the root changes
        pline = plan_line(plan, cfg, root, boards, resume, getattr(a, "rerun_of", None), getattr(a, "rerun_cause", None),
                          registers=(plan_register_path(), os.path.join(root, PLAN_RUNS)), run_roots=cfg["run_roots"])
        if pline.get("arm_of"):   # M04: a joining arm (R2-15) agrees with the run's first arm in 5.6's settings
            fr = (pline["arm_of"] or {}).get("root")
            first = jload(os.path.join(fr, "set.json")) if fr else None
            if not first:
                raise SystemExit("this start joins run %s, whose first arm's set.json %s cannot be read: the arms' "
                                 "settings cannot be compared (JUDGE_MERGED 5.6)" % (pline.get("plan_run"), fr))
            ap = arm_problems(first, cfg)
            if ap:
                raise SystemExit("this arm's %s differ from the run's first arm %s (JUDGE_MERGED 5.6 'How the arms "
                                 "run'): %s" % (ap, fr, {k: [first.get(k), cfg.get(k)] for k in ap}))
    if f9 and resume:   # v2 F9: the stop's cause and marker, the jobs in flight aside, before the markers move
        pr = prepare_resume(root, cfg, getattr(a, "resume_cause", None) or "")
        print(json.dumps({"resume": cfg["run_id"], "stop": pr["stop"]["marker"],
                          "partials": [x["id"] for x in pr["partials"]]}))
    for k in ("DONE.json", "FAILED.json", "STOPPED.json", RUN_STOP_FILE):
        p = os.path.join(root, k)
        if os.path.exists(p):
            os.replace(p, p + ".prev")
    jdump(sp, cfg)
    log = open(os.path.join(root, "driver.log"), "ab")
    cmd = [sys.executable, os.path.abspath(__file__), "run", "--root", root]
    import jenv as jenv_mod   # RUN_RECORDS.md rule 1: the driver's own run record, one line per start, before it starts
    with open(os.path.join(root, "driver.RUNARGS.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(jenv_mod.run_record(cmd, cwd=os.getcwd(), env=dict(os.environ),
                                               extra={"run_id": cfg["run_id"], "t": plat.now_utc()})) + "\n")
    if pline:
        plan_write(pline, root, plan_register_path())   # M14: the plan register, before the driver starts
    if plat.IS_WIN:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, close_fds=True,
                             creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, close_fds=True,
                             start_new_session=True)  # setsid: no controlling tty, no SIGHUP on ssh drop
    # L21: the driver's creation time, read while p is un-waited (its pid cannot be reused yet); stop checks it
    jdump(os.path.join(root, "driver.pid"), {"pid": p.pid, "start": plat.proc_start(p.pid), "started": plat.now_utc(),
                                             "cmd": cmd})
    time.sleep(3)
    alive = driver_alive(root)
    print(json.dumps({"set": os.path.basename(root), "root": root, "run_id": cfg["run_id"], "pid": p.pid,
                      "alive": bool(alive), "boards": len(boards), "workers": a.workers, "threads": a.threads,
                      "cpus": cpus, "mem_limit_gb": cfg["mem_limit_gb"], "pids": [pc, pm]}))
    if not alive:
        print("driver NOT running after 3 s; tail of driver.log:")
        with open(os.path.join(root, "driver.log"), encoding="utf-8", errors="replace") as f:
            print(f.read()[-2000:])
        return 1
    print("verify: pgrep -af '[r]un_set.py run'   marker: %s" % os.path.join(root, "DONE.json"))
    return 0


def status_dict(root):
    cfg = jload(os.path.join(root, "set.json"), {}) or {}
    run_id = cfg.get("run_id")
    ledger = os.path.join(root, "box_done_%s.jsonl" % run_id)
    done = {}
    if os.path.exists(ledger):
        with open(ledger, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    done[r["id"]] = r
                except Exception:  # noqa: BLE001
                    pass
    run = jload(os.path.join(root, "running.json"), {}) or {}
    # boards of the queue that count as done: this run's ledger, plus (without --redo) ids that
    # already had a row when the run started
    total, n_done = cfg.get("total"), len(done)
    if cfg:
        try:
            import bench
            ids = [b["id"] for b in load_queue(cfg)]
            have = set(done)
            if not cfg.get("redo"):
                prev, _ = bench.load_rows(os.path.join(root, "rows.jsonl"))
                have |= set(prev)
            total, n_done = len(ids), sum(1 for i in ids if i in have)
        except Exception:  # noqa: BLE001
            pass
    marker = None
    for k in ("DONE.json", "FAILED.json", "STOPPED.json", RUN_STOP_FILE, "CLOSED.json", VOID_FILE):
        if os.path.exists(os.path.join(root, k)) and not (k == "CLOSED.json" and marker == "DONE"):
            marker = k[:-5]
    pid = driver_alive(root)
    if marker:
        state = marker
    elif pid:
        state = "RUNNING"
    elif cfg:
        state = "DIED (no marker, no driver)"
    else:
        state = "NO SET"
    kinds = {}   # X14.c: per-set counts read the ledger entries' kinds
    for r in done.values():
        for k in r.get("kinds") or []:
            kinds[k] = kinds.get(k, 0) + 1
    return {"set": os.path.basename(root), "root": root, "run_id": run_id, "state": state, "driver_pid": pid,
            "total": total, "done": n_done, "done_this_run": len(done),
            "errors": sum(1 for r in done.values() if r.get("error")),
            "mem_killed": sum(1 for r in done.values() if r.get("mem_killed")),
            "timeouts": sum(1 for r in done.values() if "timeout" in (r.get("kinds") or [])
                            or ("kinds" not in r and r.get("timed_out"))),
            "kinds": dict(sorted(kinds.items())),
            "running": run.get("running", []), "t": run.get("t")}


def cmd_status(a):
    s = status_dict(set_root(a))
    if a.json:
        print(json.dumps(s))
        return 0
    print("%s %s: done %s/%s (this run %d: errors %d, mem-killed %d, timeouts %d; kinds %s), running %d, driver %s, run %s" % (
        s["set"], s["state"], s["done"], s["total"], s["done_this_run"], s["errors"], s["mem_killed"], s["timeouts"],
        s["kinds"] or "none", len(s["running"]) if s["state"] == "RUNNING" else 0, s["driver_pid"] or "-", s["run_id"]))
    for r in (s["running"] if s["state"] == "RUNNING" else []):
        print("  w%-3s %-60s %6.0f s  %5s GB (peak %s, cap %s)" % (r.get("slot"), r.get("id"), r.get("elapsed", 0),
                                                               r.get("gb"), r.get("peak_gb"), r.get("cap_gb")))
    return 0


def cmd_stop(a):
    """Stop this root's driver. L21 (coordinator 11-17): every signal goes to the driver only while its pid is still
    the process driver.pid recorded (its creation time, "start"): POSIX SIGTERM through plat.signal_verified, the
    tree (Windows at once, POSIX after 60 s) through plat.kill_tree with that time. A driver.pid without one (a driver
    started before L21): POSIX takes the creation time of the live pid whose command line is this root's driver, read
    before and after that check; Windows stops nothing (nothing shows the pid is still ours) and says so (rc 1)."""
    root = set_root(a)
    start = (jload(os.path.join(root, "driver.pid"), {}) or {}).get("start")
    pid = driver_alive(root)
    if not pid:
        print("no driver running for", root)
        return 0
    if start is None:
        if plat.IS_WIN:
            print("driver.pid records no creation time (a driver started before L21): pid %d not stopped, nothing shows "
                  "it is still this root's driver; check it and stop it by hand" % pid)
            return 1
        st = plat.proc_start(pid)
        if st is None or driver_alive(root) != pid or plat.proc_start(pid) != st:
            print("no driver running for", root)
            return 0
        start = st
    say = lambda m: print(m, flush=True)   # noqa: E731
    print("stopping driver pid %d created %s (%s)" % (pid, start, " ".join(plat.proc_cmdline(pid)) if not plat.IS_WIN
                                                      else "windows"))
    if plat.IS_WIN:
        r = plat.kill_tree(pid, start=start, log=say)
        jdump(os.path.join(root, "STOPPED.json"), {"t": plat.now_utc(), "how": "terminate tree (creation times checked)",
                                                   "signalled": r.get("signalled"), "skipped": r.get("skipped")})
        return 0
    if not plat.signal_verified(pid, start, signal.SIGTERM):
        print("driver pid %d is no longer the process recorded (created %s): no signal sent" % (pid, start))
        return 0
    for _ in range(60):
        if not driver_alive(root):
            print("driver stopped")
            return 0
        time.sleep(1)
    print("driver did not stop in 60 s: SIGKILL its tree")
    plat.kill_tree(pid, start=start, log=say)
    if not os.path.exists(os.path.join(root, "STOPPED.json")):
        jdump(os.path.join(root, "STOPPED.json"), {"t": plat.now_utc(), "how": "SIGKILL tree"})
    return 0


def cmd_tables(a):
    import bench
    root = set_root(a)
    cfg = jload(os.path.join(root, "set.json"), {}) or {}
    if cfg.get("plan") and not os.path.exists(os.path.join(root, "CLOSED.json")):   # v2 F9 (M02)
        print("set %s has a plan and is not closed: no read-out before the last row (v2 F9; JUDGE_MERGED 5.3)" % root)
        return 1
    bench.write_tables(root, cfg.get("queue"), cfg.get("layers"), cfg.get("fr") or bench.DEFAULT_FR,
                       cfg.get("results"), cfg.get("title"))
    print(json.dumps(add_backstop_column(root)))
    return 0


# ----------------------------------------------------------------------------------------------
# driver

class Driver:
    def __init__(self, root):
        self.root = root
        self.cfg = jload(os.path.join(root, "set.json"))
        if not self.cfg:
            raise SystemExit("no set.json in " + root)
        # re-entrant: the SIGTERM handler runs in the main thread, which may hold the lock
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.running = {}   # id -> {slot, t0, cap, pid, peak, gb, killed}
        self.free_slots = list(range(self.cfg["workers"]))
        self.stop = False
        self.stopped, self.stopped_more, self.held = None, [], []   # the router's environment stop (run_stop)
        self.reserved = 0.0
        lim = plat.mem_limit_gb()
        self.budget = (lim * self.cfg["mem_frac"]) if lim else None
        self.rows_path = os.path.join(root, "rows.jsonl")
        self.ledger = os.path.join(root, "box_done_%s.jsonl" % self.cfg["run_id"])
        self.meta_path = os.path.join(root, "box_meta.jsonl")
        self.n_done = 0
        self.code = code_info()
        self.pool_ledger = os.path.join(root, POOL_LEDGER)       # M04
        self.foreign_log = os.path.join(root, FOREIGN_LOG)       # M05
        self.foreign_every, self.window = FOREIGN_EVERY_S, QUIET_WINDOW_S
        if SAMPLER is not None:
            self.sampler = SAMPLER
        else:
            import quiet
            self.sampler = quiet.sample
        self.elock = threading.Lock()   # the pool ledger's and FOREIGN.log's appends
        self.own_pid = os.getpid()      # M05: the root of "our tree" in rule 6's samples (box/pool_job.py: the pool's pid)
        self.attempts = {}
        self.scored = bool(self.cfg.get("jenv"))
        if self.scored:   # A2 (a) again where the jobs start: run_set run and the pool's jobs (pool_job's PoolDriver)
            _, fprob = s0_fill1(self.cfg.get("env_pcbr"), self.cfg.get("plan"), self.cfg.get("plan_sha256"), True)
            if fprob:
                raise SystemExit(fprob)
        self.pin = None
        if self.cfg.get("pin"):
            import pinseed
            self.pin = pinseed.load(self.cfg["pin"]["manifest"])
            if self.pin[1] != self.cfg["pin"]["manifest_sha256"]:
                raise SystemExit("pin manifest %s changed since start (sha256 %s, set.json %s)" % (
                    self.cfg["pin"]["manifest"], self.pin[1], self.cfg["pin"]["manifest_sha256"]))

    def log(self, *x):
        print(time.strftime("%m-%d %H:%M:%S"), *x, flush=True)

    # ---- per-worker (or, scored, per-job) command template
    def template(self, slot, job_env=None):
        return command_template(self.cfg, self.root, slot, job_env)

    def job_dir(self, bid):
        """A fresh job dir per run of a board (a rerun is a new job; JUDGE_MERGED 3.4)."""
        base = os.path.join(self.root, "kcfg", bid)
        d, n = base, 0
        while os.path.exists(d):
            n += 1
            d = "%s.r%d" % (base, n)
        return d

    def start_job(self, bid):
        """Scored: the job's config copies and its pinned judge files. -> (board env, meta fields, pin_check)."""
        import kcfg
        import pinseed
        job = kcfg.job_env(self.job_dir(bid), self.cfg["template"], self.cfg["template_sha256"])
        man, msha = self.pin
        jd = os.path.join(self.root, "judge", bid)
        # M48 / M45: the register's value sets in its state at the run's start (set.json pin.register.confirm_seq)
        preg = self.cfg["pin"].get("register") or {}
        seq = preg.get("confirm_seq", 0)
        reg = None
        if seq and preg.get("path"):
            with open(preg["path"], encoding="utf-8") as f:
                reg = json.load(f)
        pc = pinseed.seed(man, msha, self.cfg["pin"]["root"], bid, jd, register=reg, seq=seq)
        import jenv as jenv_mod
        benv = dict(job["env"], PCB_JENV=self.cfg["jenv"])
        os.environ.update(job["judge_env"])   # bench.augment's judge steps in this process (--workers 1)
        meta = {"environment_id": self.cfg["environment_id"], "job_dir": job["job_dir"], "kcfg": job["kcfg"],
                "pin_check": pc,   # M15 (JM:234): the job ledger's kicad-cli, its version run on the job's judge copy
                "kicad_cli": jenv_mod.kicad_cli_record(self.cfg.get("kicad_cli"), env=dict(os.environ))}
        return benv, meta, pc

    @staticmethod
    def run_record_writer(extra):
        """RUN_RECORDS.md rules 1-2 (AUDIT_MERGED M15, JM 5.6; JM 3.4: the job's copies): the callback that
        pipeline.run_one_lockfair calls before the board's process starts; it writes boards/<id>/RUNARGS.json, next to
        the board's bench.log (jenv.run_record + extra). Every job, scored or not."""
        import jenv as jenv_mod

        def write(cmd=None, argv=None, cwd=None, env=None, wd=None):
            jenv_mod.write_run_record(os.path.join(wd, "RUNARGS.json"),
                                      jenv_mod.run_record(argv, cwd=cwd, env=env, cmd=cmd, extra=extra))
        return write

    def seed_kicad_config(self):
        """Per-worker KiCad config dirs, seeded from the warmed config (install.sh ran KiCad once). Not scored runs only:
        a scored run's jobs get their own copies (start_job)."""
        if plat.IS_WIN or self.scored:
            return
        src = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad")
        os.makedirs(os.path.join(self.root, "locks"), exist_ok=True)
        for k in range(self.cfg["workers"]):
            dst = os.path.join(self.root, "kcfg", "w%d" % k, "config", "kicad")
            os.makedirs(os.path.join(self.root, "kcfg", "w%d" % k, "cache"), exist_ok=True)
            if os.path.isdir(src) and not os.path.isdir(dst):
                shutil.copytree(src, dst)
            else:
                os.makedirs(dst, exist_ok=True)

    def cap(self, b):
        return float(self.cfg["mem_hard_gb"] if is_hard(b) else self.cfg["mem_pw_gb"])

    def fits(self, cap):
        if plat.IS_WIN or self.budget is None:
            return True
        if not self.running:
            return True  # a board larger than the machine budget still runs, alone
        if self.reserved + cap > self.budget:
            return False
        free = plat.free_mem_gb()
        return free is None or free >= cap

    # ---- memory monitor
    def find_pid(self, wd):
        return self.find_pid_start(wd)[0]

    def find_pid_start(self, wd):
        """(pid, creation time) of this driver's pipeline.py process for work dir `wd`, else (None, None). L21: the
        creation time is read before and after the command line, so the pair names the process whose command line
        matched; a kill later passes it (kill_job)."""
        me = os.getpid()
        for c in plat.descendants(me):
            st = plat.proc_start(c)
            cl = plat.proc_cmdline(c)
            if st is not None and wd in cl and any(x.endswith("pipeline.py") for x in cl) and plat.proc_start(c) == st:
                return c, st
        return None, None

    def kill_job(self, bid, r, why):
        """L21 (coordinator 11-17): the job's tree, only while r["pid"] is still the process found (r["pid_start"]):
        plat.kill_tree with that creation time checks every member again just before its signal. A job not found yet
        is looked for now. -> plat.kill_tree's {"signalled", "skipped"}, or None (no process found)."""
        if r.get("pid") is None:
            r["pid"], r["pid_start"] = self.find_pid_start(r["wd"])
        if r.get("pid") is None or r.get("pid_start") is None:
            return None
        return plat.kill_tree(r["pid"], start=r["pid_start"], log=lambda m: self.log(why, bid, m))

    def monitor(self):
        last_status = 0.0
        while True:
            with self.lock:
                items = list(self.running.items())
                stop = self.stop
            for bid, r in items:
                if plat.IS_WIN:
                    continue
                if r.get("pid") is None:
                    r["pid"], r["pid_start"] = self.find_pid_start(r["wd"])
                if r.get("pid") is None or r.get("killed"):
                    continue
                gb = plat.tree_rss_gb(r["pid"])
                r["gb"] = round(gb, 2)
                r["peak"] = max(r.get("peak", 0.0), gb)
                if gb > r["cap"]:
                    if self.cfg["mem_action"] == "kill":
                        r["killed"] = True
                        self.log("MEMORY", bid, "%.2f GB > cap %.1f GB: kill tree %d (created %s)" % (
                            gb, r["cap"], r["pid"], r.get("pid_start")))
                        self.kill_job(bid, r, "MEMORY")
                    elif not r.get("over"):
                        r["over"] = True
                        self.log("MEMORY", bid, "%.2f GB > cap %.1f GB (logged only)" % (gb, r["cap"]))
            if time.time() - last_status > 5:
                last_status = time.time()
                self.write_running()
            if stop and not items:
                return
            time.sleep(SNAP_S)

    def write_running(self):
        with self.lock:
            run = [{"id": bid, "slot": r["slot"], "elapsed": round(time.time() - r["t0"], 1), "gb": r.get("gb"),
                    "peak_gb": round(r.get("peak", 0.0), 2), "cap_gb": r["cap"], "pid": r.get("pid")}
                   for bid, r in self.running.items()]
            d = {"t": plat.now_utc(), "total": self.total, "skipped": self.skipped, "done": self.n_done,
                 "todo": len(self.todo), "running": run, "reserved_gb": round(self.reserved, 1),
                 "budget_gb": round(self.budget, 1) if self.budget else None, "free_gb": plat.free_mem_gb()}
        jdump(os.path.join(self.root, "running.json"), d)

    # ---- the router's environment stop (coordinator 11-16 23:49; router kicad_step.KicadRunStop, STOP_RC)
    def run_stop(self, bid, slot, e):
        """A board's process stopped for its environment (pipeline.run_one_lockfair raised kicad_step.KicadRunStop:
        JUDGE_MERGED 3.6-3.8, A8; v2 F9 / M02): no row and no finished ledger entry for that board (a resume runs it
        again), no further board starts, RUN_STOP.json in the set root and one ledger line {run_id, run_stop, t}
        without an id; the driver then exits RUN_STOP_RC with no close step, tables or DONE.json."""
        rec = e.record() if hasattr(e, "record") else {"stop": getattr(e, "cause", None), "text": str(e)}
        rec = dict(rec, board=bid, t=plat.now_utc())
        sr = getattr(e, "step_record", None)
        if sr is not None:
            rec["step_record"] = sr
        with self.lock:
            first = self.stopped is None
            if first:
                self.stopped = rec
            else:
                self.stopped_more.append(rec)
            self.stop = True
            self.todo = []
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(json.dumps({"run_id": self.cfg["run_id"], "run_stop": rec, "t": rec["t"]}) + "\n")
            r = self.running.pop(bid, {})
            self.reserved -= r.get("cap", 0.0)
            self.free_slots.append(slot)
            self.cond.notify_all()
        self.log("RUN STOP", bid, json.dumps({k: rec.get(k) for k in ("stop", "step", "where", "text")})[:600])

    def write_run_stop(self):
        with self.lock:
            d = {"run_id": self.cfg["run_id"], "rc": RUN_STOP_RC, "t": plat.now_utc(), "stop": self.stopped,
                 "more_stops": self.stopped_more, "rows_not_written": sorted(self.held)}
        jdump(os.path.join(self.root, RUN_STOP_FILE), d)

    # ---- M04: the pool ledger; M05: the CPU samples (RUN_RECORDS rule 6)
    def event(self, kind, bid=None, slot=None, **kw):
        e = {"event": kind, "run_id": self.cfg.get("run_id"), "arm": os.path.abspath(self.root),
             "root": os.path.abspath(self.root), "id": bid, "attempt": self.attempts.get(bid) if bid else None,
             "slot": slot, "t": plat.now_utc()}
        if bid is None:
            for k in ("arm", "id", "attempt", "slot"):
                e.pop(k)
        e.update(kw)
        with self.elock:
            append_jsonl(self.pool_ledger, e)
        return e

    def foreign_line(self, s, phase, bid, slot):
        ln = dict(s, phase=phase, id=bid, slot=slot, run_id=self.cfg.get("run_id"))
        with self.elock:
            append_jsonl(self.foreign_log, ln)
        return ln

    def quiet_gate(self, b, slot):
        """Rule 6 (lines 1-3): a timed job does not start while a guard is broken. Samples until one is quiet (each
        sample goes to FOREIGN.log, phase "pre"); -> that sample, or None when the run is stopping."""
        while True:
            with self.lock:
                if self.stop:
                    return None
            s = self.sampler(self.window, self.own_pid)
            self.foreign_line(s, "pre", b["id"], slot)
            if s.get("ok"):
                return s
            time.sleep(1.0)

    def job_monitor(self, bid, slot):
        """Rule 6 line 4: the monitor started with the job: a sample every foreign_every seconds while the job runs.
        -> (stop event, thread, the samples list)."""
        stop_ev, got = threading.Event(), []

        def loop():
            while not stop_ev.wait(self.foreign_every):
                s = self.sampler(self.window, self.own_pid)
                self.foreign_line(s, "run", bid, slot)
                got.append(s)
        th = threading.Thread(target=loop, daemon=True)
        th.start()
        return stop_ev, th, got

    def foreign_block(self, pre, got):
        return {"log": FOREIGN_LOG, "every_s": self.foreign_every, "window_s": self.window,
                "pre": {"t": pre.get("t"), "ok": pre.get("ok")} if isinstance(pre, dict) else None,
                "samples": len(got), "broken": sum(1 for s in got if not s.get("ok"))}

    def mark_run_record(self, bid, fb):
        """Rule 6 line 4: foreign_load in the job's run record, at run time (the job's end, before its row)."""
        rp = os.path.join(self.root, "boards", bid, "RUNARGS.json")
        rec = jload(rp)
        if not isinstance(rec, dict):
            return
        rec["foreign_load"] = fb["broken"] > 0
        rec["foreign"] = fb
        import jenv as jenv_mod
        jenv_mod.write_run_record(rp, rec)

    # ---- one board
    def work(self, b, slot):
        bid = b["id"]
        with self.lock:
            pre = (self.running.get(bid) or {}).get("pre")
        self.attempts[bid] = self.attempts.get(bid, -1) + 1
        self.event("start", bid, slot)
        stop_ev, mon, got = self.job_monitor(bid, slot)
        out = {}
        try:
            self._work(b, slot, out, (stop_ev, mon, got, pre))
        finally:
            stop_ev.set()
            mon.join()
        if not out.get("end"):   # the end event of a written row is written with the row, before its slot is free
            self.event("abort", bid, slot, why=out.get("why") or "no row written")

    def _work(self, b, slot, out, mon):
        import pipeline
        try:
            import kicad_step
            stop_exc = getattr(kicad_step, "KicadRunStop", None) or _NoStop
        except ImportError:   # a router before the crash retry has no kicad_step and no environment stop
            stop_exc = _NoStop
        bid = b["id"]
        t0 = time.time()
        timeout = self.cfg["timeout_hard"] if is_hard(b) else self.cfg["timeout"]
        jmeta, benv = {}, None
        try:
            if self.scored:
                benv, jmeta, pc = self.start_job(bid)
                if not pc["ok"]:   # 1.8: the job stops; the set fails validity (5.5), not a tool failure
                    row = {"id": bid, "error": "pin check failed: %s" % "; ".join(pc["problems"])[:600], "crash": False,
                           "kinds": [], "pin_check": pc, "kicad_steps": [], "kicad_steps_bench": []}
                    raise _PinFail()
            rec = self.run_record_writer({"id": bid, "slot": slot, "timeout_s": timeout, "job_dir": jmeta.get("job_dir"),
                                          "kcfg": jmeta.get("kcfg"), "environment_id": jmeta.get("environment_id")})
            row = pipeline.run_one_lockfair(b, self.root, self.template(slot, benv), self.cfg["threads"], timeout,
                                            run_record=rec)
            if self.scored:
                row["pin_check"] = jmeta["pin_check"]
        except _PinFail:
            pass
        except stop_exc as e:   # the board's process stopped for its environment: the run stops, no row
            out["why"] = "the run's environment stop"
            self.run_stop(bid, slot, e)
            return
        except Exception as e:  # noqa: BLE001  (keep the board in the table: the driver's own exception is an error)
            row = driver_error_row(bid, e, traceback.format_exc())
        stop_ev, th, got, pre = mon   # M05: the job has ended; its monitor stops before its row is written
        stop_ev.set()
        th.join()
        fb = self.foreign_block(pre, got)
        with self.lock:
            r = self.running.get(bid, {})
            stopping = self.stop
            if self.stopped is not None:   # ended after the run's stop: its row stays in its work dir (batch_main's rule)
                self.held.append(bid)
                self.running.pop(bid, None)
                self.reserved -= r.get("cap", 0.0)
                self.free_slots.append(slot)
                self.cond.notify_all()
        if bid in self.held:
            out["why"] = "ended after the run's environment stop (row not written)"
            self.log("after the run stop", bid, "(row not written)")
            return
        if stopping and row.get("crash"):
            # killed by `stop`: no row, no ledger entry, so a resumed run does this board again
            with self.lock:
                self.running.pop(bid, None)
                self.reserved -= r.get("cap", 0.0)
                self.free_slots.append(slot)
                self.cond.notify_all()
            out["why"] = "stopped"
            self.log("stopped", bid, "(not recorded)")
            return
        self.mark_run_record(bid, fb)   # M05: foreign_load in the run record at run time
        row["backstop"] = row_backstop(row, os.path.join(self.root, "boards", bid))
        row["reproducible"] = not any(s in ("S3", "S5") for s in row["backstop"])
        finish_kinds(row, mem_killed=bool(r.get("killed")), cap=r.get("cap"), peak=r.get("peak", 0.0))
        row.update(self.code)
        row["pcbr_sha256"] = self.cfg.get("pcbr_sha256")
        row["kicad_language"] = row_language(jmeta)   # RULES_GAPS 18:18: the run records the language
        row["run_env"] = self.cfg.get("env")
        row["run_env_pcbr"] = pcbr_env(os.environ)
        meta = {"id": bid, "slot": slot, "t_start": t0, "wall_s": round(time.time() - t0, 1),
                "peak_gb": round(r.get("peak", 0.0), 2), "cap_gb": r.get("cap"), "mem_killed": bool(r.get("killed")),
                "mem_over": bool(r.get("over")), "timed_out": "timeout" in row["kinds"], "kinds": row["kinds"],
                "host": socket.gethostname(), "foreign_load": fb["broken"] > 0, "foreign": fb}
        meta.update(jmeta)
        if self.scored:   # M36 (JM 5.1 :322): the job's keep manifest and its store blobs, before its row
            try:
                meta["keep"] = keep_job(self.root, bid, jmeta.get("job_dir"))
            except Exception as e:  # noqa: BLE001  (no manifest: valid 5.7c fails the set; the row is written as it is)
                meta["keep"] = {"error": "%s: %s" % (type(e).__name__, e)}
                self.log("keep manifest of %s not written: %s" % (bid, meta["keep"]["error"]))
        with self.lock:
            with open(self.rows_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            with open(self.meta_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(meta) + "\n")
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(json.dumps(ledger_entry(row, meta)) + "\n")
            out["end"] = row
            self.event("end", bid, slot, recorded=True, error=row.get("error"), kinds=row.get("kinds"))   # M04
            self.n_done += 1
            self.running.pop(bid, None)
            self.reserved -= r.get("cap", 0.0)
            self.free_slots.append(slot)
            self.cond.notify_all()
        self.log(json.dumps({"id": bid, "all4": row.get("all4"), "c1": row.get("c1_complete"),
                             "unc": row.get("unconnected"), "excess": row.get("excess_drc"), "vias": row.get("vias"),
                             "vias_ref": row.get("vias_ref"), "wl": row.get("wl_mm"),
                             "wl_ref_ll": row.get("wl_ref_trim_mm"), "time_s": row.get("time_s"),
                             "peak_gb": meta["peak_gb"], "error": row.get("error")}))

    def kill_orphans(self):
        """POSIX: board processes left by an earlier driver of this root that was killed (pipeline.py,
        pcbr, KiCad python: an argument under <root>/boards/): kill their trees before the boards
        are run again, so no two processes share a work dir. L21: as the module's kill_orphans (each pid checked
        by its creation time)."""
        kill_orphans(self.root, log=self.log)

    def on_term(self, signum, frame):
        self.log("signal %d: stopping, killing running boards" % signum)
        with self.lock:
            self.stop = True
            self.todo = []
            items = list(self.running.items())
            self.cond.notify_all()
        for bid, r in items:
            self.kill_job(bid, r, "STOP")
        jdump(os.path.join(self.root, "STOPPED.json"), {"t": plat.now_utc(), "signal": signum,
                                                         "killed": [bid for bid, _ in items]})

    def run(self):
        import bench
        cfg = self.cfg
        # --env also reaches this driver process: pipeline.run_one_lockfair runs bench.augment (the PW judge
        # extras, PCBR_JUDGE_EXTRAS) here, not in the per-board command
        os.environ.update(cfg.get("env") or {})
        if cfg.get("env_pcbr") is not None and pcbr_env(os.environ) != cfg["env_pcbr"]:
            raise SystemExit("this driver's PCBR_ environment %s is not set.json's env_pcbr %s (5.6)" % (
                pcbr_env(os.environ), cfg["env_pcbr"]))
        if self.scored:
            if cfg.get("workers") != 1:
                raise SystemExit("a scored run takes --workers 1 (box/pool.py runs scored jobs in parallel)")
            os.environ["PCB_JENV"] = cfg["jenv"]   # harness/kicad_env refuses a judge step in another language (3.6)
        import pipeline   # after the env above: pipeline reads some PCBR_ keys when it is imported, as in work()
        require_run_record(pipeline)   # M15: every job's run record goes through the router's callback
        if not plat.IS_WIN:
            signal.signal(signal.SIGHUP, signal.SIG_IGN)   # nohup
            signal.signal(signal.SIGTERM, self.on_term)
        boards = load_queue(cfg)
        done = set()
        if os.path.exists(self.ledger):
            with open(self.ledger, encoding="utf-8") as f:
                for line in f:
                    try:
                        x = json.loads(line)
                    except Exception:  # noqa: BLE001
                        continue
                    if "id" in x:   # a run_stop line has none: the stopped board runs again on resume
                        done.add(x["id"])
        if not cfg.get("redo"):
            prev, _ = bench.load_rows(self.rows_path)
            done |= set(prev)
        self.total = len(boards)
        order = ((cfg.get("pool") or {}).get("job_order")) if isinstance(cfg.get("pool"), dict) else None
        if order is not None:   # M04: set.json's job order, fixed at the run's first start, is the order of starts
            by = {b["id"]: b for b in boards}
            self.todo = [by[e[1]] for e in order if e[1] in by and e[1] not in done]
        else:                   # a set.json from before M04: largest first, as `pipeline.py batch`
            self.todo = [b for b in boards if b["id"] not in done]
            self.todo.sort(key=lambda b: -(os.path.getsize(b["pcb"]) if os.path.exists(b["pcb"]) else 0))
        self.skipped = self.total - len(self.todo)
        # J's scan 39 item 3 (L9 made a rule): a board with a finished row never runs again in this set (a redo)
        refuse_finished(self.root, [b["id"] for b in self.todo])
        me = os.path.normcase(os.path.abspath(self.root))
        prev_ev = ledger_events(self.root)
        for e in prev_ev:   # the attempt number of a job started again (v2 F9)
            if e.get("event") == "start" and os.path.normcase(os.path.abspath(e.get("root") or "")) == me:
                self.attempts[e.get("id")] = self.attempts.get(e.get("id"), -1) + 1
        self.event("run", resume=any(e.get("event") == "run" and e.get("run_id") == cfg["run_id"] for e in prev_ev),
                   code_id=cfg.get("code_id") or code_identity(cfg, self.code, package_sha256()),
                   workers=cfg["workers"], pid=os.getpid())
        self.kill_orphans()
        # JM:329 (J's scan 39 item 3): a board about to run whose dirs are left from a job that never ended is moved aside
        # to partial/<id>.r<k>/ and listed, never overwritten
        moved = [m for m in (set_aside(self.root, b["id"]) for b in self.todo) if m["from"]]
        if moved:
            why = "board dirs with no finished row at the driver's start, kept aside (JM:329)"
            append_jsonl(self.ledger, {"run_id": cfg["run_id"], "event": "partials", "t": plat.now_utc(), "cause": why,
                                       "partials": moved})
            self.event("partials", cause=why, partials=moved)
            self.log("kept aside (JM:329): %s" % ", ".join(m["id"] for m in moved))
        self.seed_kicad_config()
        self.log("run %s: %d boards, %d to do, workers %d x threads %d, budget %s GB, pcbr %s" % (
            cfg["run_id"], self.total, len(self.todo), cfg["workers"], cfg["threads"],
            round(self.budget, 1) if self.budget else None, cfg["pcbr"]))
        mon = threading.Thread(target=self.monitor, daemon=True)
        mon.start()
        threads = []
        while True:   # M04: jobs start in the job order only (the next one waits for a slot and memory)
            with self.lock:
                if self.stop or (not self.todo and not self.running):
                    break
                b = self.todo[0] if (self.free_slots and self.todo and self.fits(self.cap(self.todo[0]))) else None
                if b is None:
                    self.cond.wait(timeout=5)
                    continue
                slot = self.free_slots[0]
            pre = self.quiet_gate(b, slot)   # M05: not while a guard is broken (outside the lock: it samples)
            if pre is None:
                continue
            with self.lock:
                if self.stop or not self.todo or self.todo[0] is not b or not self.free_slots:
                    continue
                self.todo.pop(0)
                slot = self.free_slots.pop(0)
                c = self.cap(b)
                wd = os.path.join(self.root, "boards", b["id"])
                self.running[b["id"]] = {"slot": slot, "t0": time.time(), "cap": c, "wd": wd, "pre": pre}
                self.reserved += c
                t = threading.Thread(target=self.work, args=(b, slot), daemon=True)
                t.start()
                threads.append(t)
        for t in threads:
            t.join()
        with self.lock:
            self.stop = True
        mon.join(timeout=10)
        self.write_running()
        if self.stopped is not None:   # the router's environment stop: no close step, no tables, no DONE.json
            self.write_run_stop()
            self.log("run stopped for its environment (%s); %s; exit %d" % (
                self.stopped.get("stop"), RUN_STOP_FILE, RUN_STOP_RC))
            return RUN_STOP_RC
        if os.path.exists(os.path.join(self.root, "STOPPED.json")):
            self.log("stopped; no DONE marker")
            return 3
        closed = close_set(self.root)   # 5.3: a queue board the ledger never finished gets its kind-7 row
        if closed:
            self.log("close step: kind-7 rows for %d boards: %s" % (len(closed), closed[:10]))
        bench.write_tables(self.root, cfg["queue"], cfg.get("layers"), cfg.get("fr") or bench.DEFAULT_FR,
                           cfg.get("results"), cfg.get("title"))
        counted = add_backstop_column(self.root)
        s = status_dict(self.root)
        jdump(os.path.join(self.root, "DONE.json"), {
            "run_id": cfg["run_id"], "rc": 0, "t": plat.now_utc(), "total": self.total, "skipped": self.skipped,
            "done": s["done"], "errors": s["errors"], "mem_killed": s["mem_killed"], "timeouts": s["timeouts"],
            "pcbr_sha256": cfg["pcbr_sha256"], "commit": cfg.get("commit"), "tag": cfg.get("tag"),
            "code_py_hash": self.code.get("code_py_hash"), "counted": counted, "closed_missing_board": closed,
            "kinds": s.get("kinds"), "environment_id": cfg.get("environment_id"), "pin": cfg.get("pin"),
            "tables": ["TABLE.md", "CENSUS.md"]})
        self.log("SET DONE", self.root)
        return 0


class _PinFail(Exception):
    pass


class _NoStop(BaseException):
    """Stands for kicad_step.KicadRunStop with a router that has none: never raised."""


def cmd_close(a):
    """5.3's close step after a driver died (it also runs at the end of every driver run). A set the router's
    environment stop ended (RUN_STOP.json) is not closed: v2 F9, it is resumed, and the close step writes kind-7 rows
    only when the resume has nothing left to start."""
    root = set_root(a)
    if driver_alive(root):
        print("driver still running (pid %s); not closed" % driver_alive(root))
        return 1
    if os.path.exists(os.path.join(root, RUN_STOP_FILE)):
        print("set %s stopped for its environment (%s): not closed; resume it with `start` (v2 F9)" % (
            root, os.path.join(root, RUN_STOP_FILE)))
        return 1
    if os.path.exists(os.path.join(root, VOID_FILE)):
        print("set %s is VOID (%s): not closed (v2 F9)" % (root, os.path.join(root, VOID_FILE)))
        return 1
    cfg = jload(os.path.join(root, "set.json"), {}) or {}
    if cfg.get("plan"):   # v2 F9 (M02): the close step writes kind-7 rows only when the resume has nothing left to start
        left = unfinished(root, cfg)
        if left:
            print("set %s has a plan and %d unfinished boards (%s): an interrupted run is resumed with `start` and "
                  "--resume-cause, not closed (v2 F9; JUDGE_MERGED 5.3)" % (root, len(left), left[:10]))
            return 1
    ids = close_set(root)
    print(json.dumps({"set": os.path.basename(root), "closed_missing_board": ids}))
    return 0


def cmd_run(a):
    root = set_root(a)
    os.chdir(root)
    try:
        return Driver(root).run()
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        jdump(os.path.join(root, "FAILED.json"), {"t": plat.now_utc(), "error": repr(e),
                                                   "traceback": traceback.format_exc()})
        raise


def main(argv):
    ap = argparse.ArgumentParser(prog="run_set.py")
    sub = ap.add_subparsers(dest="mode")
    s = sub.add_parser("start")
    s.add_argument("queue")
    s.add_argument("--set")
    s.add_argument("--root")
    s.add_argument("--pcbr", required=True)
    s.add_argument("--workers", type=int, required=True)
    s.add_argument("--threads", type=int, default=4)
    s.add_argument("--layers", type=int)
    s.add_argument("--only")
    s.add_argument("--only-file")
    s.add_argument("--limit", type=int)
    s.add_argument("--redo", action="store_true")
    s.add_argument("--from-stage", choices=["S0", "S0h", "S3", "S5", "S6"])
    s.add_argument("--limits")
    s.add_argument("--timeout", type=int, default=None, help="default: pipeline.py's PW_TIMEOUT (X14.3)")
    s.add_argument("--timeout-hard", type=int, default=None, help="default: pipeline.py's HT_TIMEOUT (X14.3)")
    s.add_argument("--jenv", help="a scored run: the pinned environment's JENV.json (box/jenv.py write)")
    s.add_argument("--pin", help="a scored run: the reference pin's manifest REF_PIN_<id>.json")
    s.add_argument("--pin-root", help="the pin's files (default <data root>/judge_pins/<pin id>)")
    s.add_argument("--template", help="the KiCad config template (default: JENV.json's)")
    s.add_argument("--plan", help="the run's plan: a table plan or the gate text (JUDGE_MERGED 5.1, M14); a scored "
                                  "run needs it; the start is entered in PLAN_RUNS.jsonl")
    s.add_argument("--rerun-of", help="a second run of the plan: the first run's valid.json, verdict FAIL (5.1)")
    s.add_argument("--rerun-cause", help="with --rerun-of: the named cause")
    s.add_argument("--run-root", action="append", default=None,
                   help="with --plan, repeated: every set dir of this run, this one included (the arms of one run; "
                        "R2-15, JUDGE_MERGED 5.6). Each arm's start gives the same list; the first start declares the "
                        "run, each other arm joins it. Default: this set root alone")
    s.add_argument("--resume-cause", help="a planned set's resume (v2 F9): the stop's cause outside both arms (machine, "
                                          "link, session, disk, the slot rule); required on a resume")
    s.add_argument("--fr")
    s.add_argument("--results")
    s.add_argument("--title")
    s.add_argument("--mem-hard", type=float, default=6.0)
    s.add_argument("--mem-pw", type=float, default=2.0)
    s.add_argument("--mem-frac", type=float, default=0.85)
    s.add_argument("--mem-action", choices=["kill", "log"], default="kill")
    s.add_argument("--restart", action="store_true")
    s.add_argument("--force", action="store_true")
    s.add_argument("--env", action="append", default=[],
                   help="KEY=VALUE for every board's pipeline (and the pcbr it runs), e.g. PCBR_KEEP=0; repeatable")
    for name in ("run", "status", "stop", "tables", "close"):
        p = sub.add_parser(name)
        p.add_argument("--set")
        p.add_argument("--root")
        if name == "status":
            p.add_argument("--json", action="store_true")
    k8 = sub.add_parser("kind8", help="v2 F10 (b): arm B's kind-8 boards run again alone, after the look (M26 U)")
    k8.add_argument("--set")
    k8.add_argument("--root")
    k8.add_argument("--arm", required=True, help="B (F10 (b) reruns arm B's kind 8 only)")
    a = ap.parse_args(argv)
    if a.mode == "kind8":
        return cmd_kind8(a)
    if a.mode == "start":
        return cmd_start(a)
    if a.mode == "run":
        return cmd_run(a)
    if a.mode == "status":
        return cmd_status(a)
    if a.mode == "stop":
        return cmd_stop(a)
    if a.mode == "tables":
        return cmd_tables(a)
    if a.mode == "close":
        return cmd_close(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
