"""t2r_job.py (G, 11-16): one T2R job (one board of one arm) in its own process, started by t2r_pool.py.

  python t2r_job.py work   --code TAG --root ARM_SET --id ID --slot K --board-kc DIR --lock FILE --rows-lock FILE
                           --result FILE --status FILE
  python t2r_job.py finish --code TAG --root ARM_SET --result FILE

work: the board goes through the tag's own run_set.Driver.work (TAG/box/run_set.py, imported, not edited), so the
row, box_meta.jsonl and box_done_<run>.jsonl lines are the ones a run_set worker writes. What differs from a run_set
worker, and only this:
  - the board process's KiCad lock and config dir: --lock (the pool slot's lock) and --board-kc DIR (DIR/config/kicad
    is a fresh copy of the one template, made by the pool for this job) in place of <root>/locks/wK.lock and
    <root>/kcfg/wK. Driver.template(slot) is the tag's, with those two paths swapped in its output string (checked:
    each swapped string occurs exactly once);
  - this process plays the run_set driver for its one board: it applies the set's env (os.environ.update, as
    Driver.run does), and its own environment (set by the pool) holds the judge step's PCBR_KICAD_LOCK,
    XDG_CONFIG_HOME and XDG_CACHE_HOME (a second fresh template copy), as start_lock.sh gives a run_set driver;
  - Driver.lock is an inter-process lock (a threading.RLock plus flock on --rows-lock), because several job processes
    append to one set's rows.jsonl; Driver.cond is a stub (no other worker threads here);
  - Driver.monitor (the tag's memory monitor: tree PSS every 2 s, kill above the cap) runs for the one board;
    write_running writes --status instead of <root>/running.json.
The result file gets: recorded (a row was written), the row's error / crash flag as the set's ledger holds it, the
peak GB, the job's pid, and the sha256 of the run_set.py that ran.
finish: the tail of Driver.run for a set the pool has finished: bench.write_tables, run_set.add_backstop_column and
DONE.json, under the set's env, exactly as run_set writes them.
"""
import argparse
import fcntl
import hashlib
import json
import os
import signal
import sys
import threading
import time


def jdump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class XLock:
    """Re-entrant lock across threads (RLock) and processes (flock on one file)."""

    def __init__(self, path):
        self.t = threading.RLock()
        self.n = 0
        self.f = open(path, "a+")

    def acquire(self, blocking=True, timeout=-1):
        self.t.acquire()
        if self.n == 0:
            fcntl.flock(self.f.fileno(), fcntl.LOCK_EX)
        self.n += 1
        return True

    def release(self):
        self.n -= 1
        if self.n == 0:
            fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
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


def import_run_set(code):
    sys.path.insert(0, os.path.join(code, "box"))
    import run_set  # noqa: E402  (the tag's, unedited)
    want = os.path.realpath(os.path.join(code, "box", "run_set.py"))
    if os.path.realpath(run_set.__file__) != want:
        raise SystemExit("run_set imported from %s, not %s" % (run_set.__file__, want))
    return run_set


def last_ledger(path, bid):
    out = None
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("id") == bid:
                    out = r
    except OSError:
        pass
    return out


def cmd_work(a):
    run_set = import_run_set(a.code)
    plat = run_set.plat
    root = os.path.abspath(a.root)
    os.chdir(root)   # as run_set's cmd_run

    def lit(s):
        return s.replace("{", "{{").replace("}", "}}")

    class PoolDriver(run_set.Driver):
        def template(self, slot):
            t = super().template(slot)
            kc = os.path.join(self.root, "kcfg", "w%d" % slot)
            swaps = (('"PCBR_KICAD_LOCK=%s"' % lit(os.path.join(self.root, "locks", "w%d.lock" % slot)),
                      '"PCBR_KICAD_LOCK=%s"' % lit(a.lock)),
                     ('"XDG_CONFIG_HOME=%s"' % lit(os.path.join(kc, "config")),
                      '"XDG_CONFIG_HOME=%s"' % lit(os.path.join(a.board_kc, "config"))),
                     ('"XDG_CACHE_HOME=%s"' % lit(os.path.join(kc, "cache")),
                      '"XDG_CACHE_HOME=%s"' % lit(os.path.join(a.board_kc, "cache"))))
            for old, new in swaps:
                if t.count(old) != 1:
                    raise SystemExit("template: %r occurs %d times in %r" % (old, t.count(old), t))
                t = t.replace(old, new)
            return t

        def write_running(self):
            with self.lock:
                run = [{"id": bid, "slot": r["slot"], "elapsed": round(time.time() - r["t0"], 1), "gb": r.get("gb"),
                        "peak_gb": round(r.get("peak", 0.0), 2), "cap_gb": r["cap"], "pid": r.get("pid")}
                       for bid, r in self.running.items()]
            jdump(a.status, {"t": plat.now_utc(), "running": run, "free_gb": plat.free_mem_gb()})

    drv = PoolDriver(root)
    drv.lock = XLock(a.rows_lock)
    drv.cond = NoCond()
    os.environ.update(drv.cfg.get("env") or {})   # as Driver.run: the judge step (bench.augment) runs in this process
    boards = [b for b in run_set.load_queue(drv.cfg) if b["id"] == a.id]
    if len(boards) != 1:
        raise SystemExit("id %s: %d boards in the queue" % (a.id, len(boards)))
    b = boards[0]
    wd = os.path.join(root, "boards", a.id)
    rec = {"slot": a.slot, "t0": time.time(), "cap": drv.cap(b), "wd": wd}
    drv.total, drv.skipped, drv.todo, drv.n_done = 1, 0, [], 0
    drv.running[a.id] = rec
    drv.reserved = rec["cap"]

    def on_term(signum, frame):
        drv.stop = True
        pid = rec.get("pid") or drv.find_pid(wd)
        if pid:
            plat.kill_tree(pid)

    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, on_term)
    mon = threading.Thread(target=drv.monitor, daemon=True)
    mon.start()
    t0 = time.time()
    drv.work(b, a.slot)
    drv.stop = True
    mon.join(timeout=10)
    led = last_ledger(drv.ledger, a.id)
    recorded = bool(led) and led.get("t", "") >= time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 - 1))
    res = {"id": a.id, "root": root, "slot": a.slot, "pid": os.getpid(), "recorded": recorded,
           "error": (led or {}).get("error") if recorded else None, "mem_killed": (led or {}).get("mem_killed"),
           "timed_out": (led or {}).get("timed_out"), "peak_gb": round(rec.get("peak", 0.0), 2),
           "killed": bool(rec.get("killed")), "wall_s": round(time.time() - t0, 1), "t_end": plat.now_utc(),
           "run_set_sha256": sha256(run_set.__file__), "stopped": bool(drv.stop and not recorded)}
    jdump(a.result, res)
    print("T2R_JOB " + json.dumps(res), flush=True)
    return 0 if recorded else 3


def cmd_finish(a):
    """Driver.run's tail (run_set.py, after the boards): tables, the backstop column, DONE.json."""
    run_set = import_run_set(a.code)
    plat = run_set.plat
    root = os.path.abspath(a.root)
    os.chdir(root)
    drv = run_set.Driver(root)
    cfg = drv.cfg
    os.environ.update(cfg.get("env") or {})
    import bench
    boards = run_set.load_queue(cfg)
    drv.total, drv.skipped = len(boards), 0
    bench.write_tables(root, cfg["queue"], cfg.get("layers"), cfg.get("fr") or bench.DEFAULT_FR,
                       cfg.get("results"), cfg.get("title"))
    counted = run_set.add_backstop_column(root)
    s = run_set.status_dict(root)
    jdump(os.path.join(root, "DONE.json"), {
        "run_id": cfg["run_id"], "rc": 0, "t": plat.now_utc(), "total": drv.total, "skipped": drv.skipped,
        "done": s["done"], "errors": s["errors"], "mem_killed": s["mem_killed"], "timeouts": s["timeouts"],
        "pcbr_sha256": cfg["pcbr_sha256"], "commit": cfg.get("commit"), "tag": cfg.get("tag"),
        "code_py_hash": drv.code.get("code_py_hash"), "counted": counted,
        "tables": ["TABLE.md", "CENSUS.md"]})
    jdump(a.result, {"root": root, "done": s["done"], "errors": s["errors"], "counted": counted, "t": plat.now_utc()})
    print("T2R_FINISH " + json.dumps({"root": root, "done": s["done"], "errors": s["errors"]}), flush=True)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="t2r_job.py")
    ap.add_argument("mode", choices=("work", "finish"))
    ap.add_argument("--code", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--id")
    ap.add_argument("--slot", type=int)
    ap.add_argument("--board-kc")
    ap.add_argument("--lock")
    ap.add_argument("--rows-lock")
    ap.add_argument("--status")
    a = ap.parse_args(argv)
    if a.mode == "work":
        for k in ("id", "slot", "board_kc", "lock", "rows_lock", "status"):
            if getattr(a, k) is None:
                ap.error("work needs --" + k.replace("_", "-"))
        return cmd_work(a)
    return cmd_finish(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
