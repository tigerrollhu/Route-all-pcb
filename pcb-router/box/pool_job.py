"""pool_job.py: one job of box/pool.py (one board of one arm) in its own process: JUDGE_MERGED 3.4's one implementation of
the shared pool (AUDIT_CODE_PLAN 3.3), from box/t2r/t2r_job.py, which stays byte for byte as T2R ran it.

  python pool_job.py work   --root SET --id ID --slot K --lock FILE --rows-lock FILE --result FILE --status FILE
                            --pre FILE --pool-pid PID [--partner-root DIR]
  python pool_job.py finish --root SET --result FILE

--partner-root (v2 F9 resume, B; coordinator 11-17 13:1x): the partner rerun of an arm whose job had finished before
the stop: the Driver's root is DIR (<set>/resume/<id>.r<k>: boards, judge, kcfg), its row / box_meta / ledger lines go
to the set's rows_resume.jsonl, box_meta_resume.jsonl and resume_done.jsonl, never rows.jsonl or box_done_*.

work: the board goes through this code tree's run_set.Driver.work (box/run_set.py, imported), so the row, the
box_meta.jsonl line, the box_done_<run>.jsonl line and the run record are the ones a run_set driver writes for a
scored job:
  - Driver.start_job makes the job's two fresh copies of the set's pinned template (box/kcfg.py, 3.4: the board copy in
    the board command, the judge copy in this process's environment for bench.augment's judge steps) and seeds
    <set>/judge/<id> from the pin before the board runs (1.7 / 1.8, box/pinseed.py; a failed check stops the job,
    recorded as pin_check);
  - this process plays the set's driver for its one board: the set's env (as Driver.run), the env_pcbr check (5.6),
    PCB_JENV (3.6) and the router's run-record check (M15); its own environment (set by the pool) holds the judge
    step's PCBR_KICAD_LOCK, the pool slot's;
  - the board command's KiCad lock is the pool slot's (--lock) in place of <set>/locks/wK.lock (the swapped string
    occurs exactly once), so a board's two jobs, on one slot, name one lock (5.6);
  - Driver.lock is an inter-process lock (an RLock plus a file lock on --rows-lock, router py/plat.py lock_nb): several
    job processes append to one set's rows.jsonl, box_meta.jsonl, box_done and FOREIGN.log; Driver.cond is a stub;
    Driver.write_running writes --status;
  - rule 6 (RUN_RECORDS, M05): the pool took the pre-start sample (--pre, already in the arm's FOREIGN.log); the job's
    monitor samples every 60 s with the pool's process tree as ours (Driver.own_pid = --pool-pid) and marks the run
    record's foreign_load;
  - the job's events (start, end, abort) are the pool's to write, in the pool ledger: Driver.event writes nothing here.
The result file: recorded (a box_done line for the id was written by this job), the row's error and kinds, the job dir
and its copies (3.4: they go in the pool ledger), the environment id, the pin check, the peak GB, the pid, own_pid,
run_set.py's sha256, the router's environment stop when one ended the job (run_stop), and why no row was written.
finish: the tail of Driver.run for a set the pool has finished: the close step (5.3: kind-7 rows), bench.write_tables,
run_set.add_backstop_column and DONE.json, under the set's env.
"""
import argparse
import hashlib
import json
import os
import signal
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PARTNER_ROWS = "rows_resume.jsonl"        # a resumed pair's partner rerun (v2 F9, B; never a row of rows.jsonl)
PARTNER_META = "box_meta_resume.jsonl"
PARTNER_LEDGER = "resume_done.jsonl"      # not box_done_*: no reader counts it as the set's ledger


def jdump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class XLock:
    """Re-entrant lock across threads (RLock) and processes (an exclusive lock on one file, plat.lock_nb, retried)."""

    def __init__(self, path, plat):
        self.t = threading.RLock()
        self.n = 0
        self.plat = plat
        self.f = open(path, "a+")

    def acquire(self, blocking=True, timeout=-1):
        self.t.acquire()
        if self.n == 0:
            while True:
                try:
                    self.plat.lock_nb(self.f)
                    break
                except OSError:
                    time.sleep(0.05)
        self.n += 1
        return True

    def release(self):
        self.n -= 1
        if self.n == 0:
            self.plat.unlock(self.f)
        self.t.release()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


class NoCond:
    def notify_all(self):
        pass

    def wait(self, timeout=None):
        time.sleep(timeout or 0)


def import_run_set():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import run_set  # noqa: E402  (this tree's)
    if os.path.realpath(run_set.__file__) != os.path.realpath(os.path.join(HERE, "run_set.py")):
        raise SystemExit("run_set imported from %s, not %s" % (run_set.__file__, os.path.join(HERE, "run_set.py")))
    return run_set


def ledger_lines(path, bid):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("id") == bid:
                    out.append(r)
    except OSError:
        pass
    return out


def cmd_work(a):
    run_set = import_run_set()
    plat = run_set.plat
    root = os.path.abspath(a.root)
    os.chdir(root)   # as run_set's cmd_run

    def lit(s):
        return s.replace("{", "{{").replace("}", "}}")

    class PoolDriver(run_set.Driver):
        job_meta = None

        def template(self, slot, job_env=None):
            t = super().template(slot, job_env)
            old = '"PCBR_KICAD_LOCK=%s"' % lit(os.path.join(self.root, "locks", "w%d.lock" % slot))
            new = '"PCBR_KICAD_LOCK=%s"' % lit(a.lock)
            if t.count(old) != 1:
                raise SystemExit("template: %r occurs %d times in %r" % (old, t.count(old), t))
            return t.replace(old, new)

        def start_job(self, bid):
            benv, meta, pc = super().start_job(bid)
            self.job_meta = meta
            return benv, meta, pc

        def event(self, kind, bid=None, slot=None, **kw):
            return {"event": kind, "id": bid, "slot": slot}   # the pool writes the job's events (its ledger)

        def write_running(self):
            with self.lock:
                run = [{"id": bid, "slot": r["slot"], "elapsed": round(time.time() - r["t0"], 1), "gb": r.get("gb"),
                        "peak_gb": round(r.get("peak", 0.0), 2), "cap_gb": r["cap"], "pid": r.get("pid")}
                       for bid, r in self.running.items()]
            jdump(a.status, {"t": plat.now_utc(), "running": run, "free_gb": plat.free_mem_gb()})

    drv = PoolDriver(root)
    if not drv.scored:
        raise SystemExit("%s: set.json names no JENV.json; pool jobs are scored jobs (JUDGE_MERGED 3.8)" % root)
    if a.partner_root:
        # v2 F9 resume, B (coordinator 11-17 13:1x): the partner rerun of an arm whose job had finished. Its dirs
        # (boards, judge, kcfg) under <set>/resume/<id>.r<k>, its row, box_meta line and ledger line in
        # rows_resume.jsonl, box_meta_resume.jsonl and resume_done.jsonl: never rows.jsonl or box_done_* (JM:332's
        # precedent), so the arm's first row, its files and its own failure stand
        pr = os.path.abspath(a.partner_root)
        if os.path.exists(pr):
            raise SystemExit("partner dir exists: %s (a rerun is a new job)" % pr)
        os.makedirs(pr)
        drv.root = pr
        drv.rows_path = os.path.join(root, PARTNER_ROWS)
        drv.meta_path = os.path.join(root, PARTNER_META)
        drv.ledger = os.path.join(root, PARTNER_LEDGER)
    drv.lock = XLock(a.rows_lock, plat)
    drv.cond = NoCond()
    drv.elock = drv.lock          # FOREIGN.log: the pool appends its pre-start samples under the same file lock
    drv.own_pid = a.pool_pid      # rule 6: the pool's process tree (every job of the run) is ours
    os.environ.update(drv.cfg.get("env") or {})   # as Driver.run: the judge step (bench.augment) runs in this process
    if drv.cfg.get("env_pcbr") is not None and run_set.pcbr_env(os.environ) != drv.cfg["env_pcbr"]:
        raise SystemExit("this job's PCBR_ environment %s is not set.json's env_pcbr %s (5.6)" % (
            run_set.pcbr_env(os.environ), drv.cfg["env_pcbr"]))
    os.environ["PCB_JENV"] = drv.cfg["jenv"]   # harness/kicad_env refuses a judge step in another language (3.6)
    import pipeline   # after the env above, as Driver.run
    run_set.require_run_record(pipeline)   # M15: the job's run record goes through the router's callback
    boards = [b for b in run_set.load_queue(drv.cfg) if b["id"] == a.id]
    if len(boards) != 1:
        raise SystemExit("id %s: %d boards in the queue" % (a.id, len(boards)))
    b = boards[0]
    with open(a.pre, encoding="utf-8") as f:
        pre = json.load(f)
    wd = os.path.join(drv.root, "boards", a.id)
    rec = {"slot": a.slot, "t0": time.time(), "cap": drv.cap(b), "wd": wd, "pre": pre}
    drv.total, drv.skipped, drv.todo, drv.n_done = 1, 0, [], 0
    drv.running[a.id] = rec
    drv.reserved = rec["cap"]

    def on_term(signum, frame):   # L21: the job's tree only while its pid is still the process found (its creation time)
        drv.stop = True
        drv.kill_job(a.id, rec, "STOP")

    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, on_term)
    n0 = len(ledger_lines(drv.ledger, a.id))
    mon = threading.Thread(target=drv.monitor, daemon=True)
    mon.start()
    t0 = time.time()
    out = {}
    orig = drv._work

    def work_capture(b_, slot_, out_, mon_):
        try:
            return orig(b_, slot_, out_, mon_)
        finally:
            out.update(out_)
    drv._work = work_capture
    drv.work(b, a.slot)
    drv.stop = True
    mon.join(timeout=10)
    led = ledger_lines(drv.ledger, a.id)
    recorded = len(led) > n0
    last = led[-1] if recorded else {}
    meta = drv.job_meta or {}
    res = {"id": a.id, "root": root, "partner_root": drv.root if a.partner_root else None, "slot": a.slot,
           "pid": os.getpid(), "own_pid": drv.own_pid, "recorded": recorded,
           "error": last.get("error"), "kinds": last.get("kinds"), "mem_killed": last.get("mem_killed"),
           "timed_out": last.get("timed_out"), "job_dir": meta.get("job_dir"), "kcfg": meta.get("kcfg"),
           "environment_id": meta.get("environment_id"), "pin_check": meta.get("pin_check"),
           "peak_gb": round(rec.get("peak", 0.0), 2), "killed": bool(rec.get("killed")),
           "wall_s": round(time.time() - t0, 1), "t_end": plat.now_utc(), "run_set_sha256": sha256(run_set.__file__),
           "run_stop": drv.stopped, "why": None if recorded else (out.get("why") or "no row written")}
    jdump(a.result, res)
    print("POOL_JOB " + json.dumps(res), flush=True)
    if drv.stopped is not None:
        return run_set.RUN_STOP_RC
    return 0 if recorded else 3


def cmd_finish(a):
    """Driver.run's tail (run_set.py, after the boards): the close step, tables, the backstop column, DONE.json."""
    run_set = import_run_set()
    plat = run_set.plat
    root = os.path.abspath(a.root)
    os.chdir(root)
    drv = run_set.Driver(root)
    cfg = drv.cfg
    os.environ.update(cfg.get("env") or {})
    import bench
    boards = run_set.load_queue(cfg)
    closed = run_set.close_set(root)   # 5.3: a queue board the ledgers never finished gets its kind-7 row
    bench.write_tables(root, cfg["queue"], cfg.get("layers"), cfg.get("fr") or bench.DEFAULT_FR,
                       cfg.get("results"), cfg.get("title"))
    counted = run_set.add_backstop_column(root)
    s = run_set.status_dict(root)
    jdump(os.path.join(root, "DONE.json"), {
        "run_id": cfg["run_id"], "rc": 0, "t": plat.now_utc(), "total": len(boards), "skipped": 0,
        "done": s["done"], "errors": s["errors"], "mem_killed": s["mem_killed"], "timeouts": s["timeouts"],
        "pcbr_sha256": cfg["pcbr_sha256"], "commit": cfg.get("commit"), "tag": cfg.get("tag"),
        "code_py_hash": drv.code.get("code_py_hash"), "counted": counted, "closed_missing_board": closed,
        "kinds": s.get("kinds"), "environment_id": cfg.get("environment_id"), "pin": cfg.get("pin"),
        "pool": cfg.get("pool"), "tables": ["TABLE.md", "CENSUS.md"]})
    jdump(a.result, {"root": root, "done": s["done"], "errors": s["errors"], "counted": counted,
                     "closed_missing_board": closed, "t": plat.now_utc()})
    print("POOL_FINISH " + json.dumps({"root": root, "done": s["done"], "errors": s["errors"], "closed": closed}), flush=True)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="pool_job.py")
    ap.add_argument("mode", choices=("work", "finish"))
    ap.add_argument("--root", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--id")
    ap.add_argument("--slot", type=int)
    ap.add_argument("--lock")
    ap.add_argument("--rows-lock")
    ap.add_argument("--status")
    ap.add_argument("--pre")
    ap.add_argument("--pool-pid", type=int)
    ap.add_argument("--partner-root")
    a = ap.parse_args(argv)
    if a.mode == "work":
        for k in ("id", "slot", "lock", "rows_lock", "status", "pre", "pool_pid"):
            if getattr(a, k) is None:
                ap.error("work needs --" + k.replace("_", "-"))
        return cmd_work(a)
    return cmd_finish(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
