"""FX-RUNSET, L's item 1 (AUDIT_MERGED M04, M05, M02): called by run_fx.py's main with its case() and work dir;
expected values in expected_l.json (written before the code). Stand-in pipeline and CPU sampler; no pipeline, pcbr or
KiCad process runs. One real 1 s CPU sample of this machine (box/quiet.py) is read for its fields only.

  M04  set.json pool {ledger, workers, job_order, driver}; the driver starts jobs in that order and writes start / end
       events to <root>/POOL_LEDGER.jsonl; a joining arm (R2-15) whose 5.6 settings differ from the run's first arm's
       is refused (final JUDGE_MERGED 5.6 "How the arms run")
  M05  final RUN_RECORDS.md rule 6, lines 2-4: the guards (PC: one foreign process > 1 core, all >= 2 cores, System
       >= 2 cores; box: one process outside our tree > 0.5 core, all >= 2 cores, kernel threads exempt); a job does
       not start while a guard is broken; a monitor started with the job samples every 60 s; foreign_load in the run
       record at run time; FOREIGN.log lines with the window's start time
  M02  final JUDGE_MERGED 5.3 "An interrupted run" (v2 F9): a resume checks code, pack and environment, else VOID; it
       names its cause; jobs in flight run again from fresh, their partial dirs kept aside and listed; close and tables
       refuse an interrupted run
"""
import json
import os
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))


def wjson(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f)


def wjsonl(p, recs):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")


def rjsonl(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def rjson(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def tried(fn):
    """-> (value, "") or (None, why)."""
    try:
        return fn(), ""
    except SystemExit as ex:
        return None, "refused: %s" % ex
    except BaseException as ex:  # noqa: BLE001  (before the code: no such function)
        return None, "raised %r" % (ex,)


def refused(fn):
    try:
        fn()
        return False
    except SystemExit:
        return True
    except BaseException as ex:  # noqa: BLE001
        print("note: %r" % (ex,))
        return False


def sample_of(ok, broken=None):
    """A stand-in sample in box/quiet.py's form."""
    return {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "window_s": 5.0, "platform": "stand-in", "ok": ok,
            "broken": [] if ok else list(broken or ["sum"]), "foreign_sum": 0.1 if ok else 2.5, "max_single": 0.1,
            "system_cores": 1.0, "load1": None, "top": []}


QUIET = lambda window, own_pid: sample_of(True)   # noqa: E731


def with_modules(mods, fn):
    saved = {k: sys.modules.get(k) for k in mods}
    sys.modules.update(mods)
    try:
        return fn()
    finally:
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v
            else:
                sys.modules.pop(k, None)


def run_driver(RS, root, run_one, every=None, timeout=60):
    """Driver(root).run() with a stand-in pipeline (and kicad_step without a stop) in a thread; -> (rc, driver)."""
    pl = types.ModuleType("pipeline")
    pl.run_one_lockfair = run_one
    pl.PW_TIMEOUT, pl.HT_TIMEOUT = 900, 3600
    ks = types.ModuleType("kicad_step")
    out = {}

    def go():
        try:
            d = RS.Driver(root)
            out["d"] = d
            if every is not None:
                d.foreign_every = every
            out["rc"] = d.run()
        except BaseException as ex:  # noqa: BLE001
            out["rc"] = "raised %r" % (ex,)

    def body():
        # Line 53 (coordinator 11-18 06:2x): the driver runs in this (the main) thread, as it runs on the box: there
        # Driver.run installs its SIGHUP / SIGTERM handlers, which Python allows only in the main thread. A watchdog
        # thread stops it after `timeout` ("hung", as before) and ends the fixture 20 s later if it still has not
        # returned. The fixture's own handlers are put back after the run.
        import signal
        sigs = [s for s in (getattr(signal, "SIGHUP", None), signal.SIGTERM) if s is not None]
        before = {s: signal.getsignal(s) for s in sigs}
        hung = []

        def stopper():
            hung.append(1)
            d = out.get("d")
            if d is not None:
                with d.lock:
                    d.stop = True
                    d.todo = []
                    d.cond.notify_all()

        def killer():
            print("FAIL the driver did not return 20 s after the watchdog's stop: the fixture ends here", flush=True)
            os._exit(3)
        t1, t2 = threading.Timer(timeout, stopper), threading.Timer(timeout + 20, killer)
        t1.daemon = t2.daemon = True
        t1.start()
        t2.start()
        try:
            go()
        finally:
            t1.cancel()
            t2.cancel()
            for s, h in before.items():
                signal.signal(s, h)
        if hung:
            out["rc"] = "hung"
    with_modules({"pipeline": pl, "kicad_step": ks}, body)
    return out.get("rc"), out.get("d")


def base_cfg(work, root, q, pcbr, run_id, order=None, plan=None, workers=1):
    c = {"workers": workers, "mem_frac": 0.85, "run_id": run_id, "timeout": 60, "timeout_hard": 60, "threads": 2,
         "pcbr": pcbr, "pcbr_sha256": "x" * 64, "env": {}, "mem_hard_gb": 6.0, "mem_pw_gb": 2.0, "mem_action": "kill", "queue": q, "layers": None,
         "only": None, "only_file": None, "limit": None, "redo": False, "from_stage": None, "limits": None}
    if order is not None:
        c["pool"] = {"ledger": os.path.join(root, "POOL_LEDGER.jsonl"), "workers": workers,
                     "job_order": [[os.path.abspath(root), i] for i in order], "driver": "run_set"}
    if plan:
        c["plan"], c["plan_sha256"] = plan, "p" * 64
    return c


def l_cases(RS, work, case):
    exp = json.load(open(os.path.join(HERE, "expected_l.json"), encoding="utf-8"))
    w = os.path.join(work, "l1")
    os.makedirs(w, exist_ok=True)
    q = os.path.join(w, "queue_l.json")
    sizes = {"b1": 10, "b2": 30, "b3": 20}
    for i, n in sizes.items():
        with open(os.path.join(w, i + ".kicad_pcb"), "w", encoding="utf-8", newline="\n") as f:
            f.write("x" * n)
    boards = [{"id": i, "pcb": os.path.join(w, i + ".kicad_pcb"), "layers": 2} for i in ("b1", "b2", "b3")]
    wjson(q, boards)
    pcbr = os.path.join(w, "bin", "pcbr")
    os.makedirs(os.path.dirname(pcbr), exist_ok=True)
    with open(pcbr, "w", encoding="utf-8") as f:
        f.write("pcbr stand-in\n")
    m04(RS, exp["M04"], w, q, boards, pcbr, case)
    m05(RS, exp["M05"], w, q, pcbr, case)
    m02(RS, exp["M02"], w, q, boards, pcbr, case)
    n3(RS, exp["N3"], w, q, pcbr, case)
    qq(exp["Q"], case)
    kq(RS, exp["KQ"], w, case)
    lk(RS, exp["LK"], w, case)


class FakeProc:
    """A stand-in POSIX /proc for one call: the first os.listdir("/proc") serves snapshot a, later ones snapshot b.
    Snapshots {pid: (ppid, cpu ticks, starttime, name)}; 100 ticks a second; load1 0.5."""

    def __init__(self, a, b):
        import io
        self.io, self.snaps, self.n = io, [a, b], 0

    def snap(self):
        return self.snaps[min(self.n, 2) - 1] if self.n else self.snaps[0]

    def listdir(self, p):
        if str(p).replace("\\", "/") == "/proc":
            self.n += 1
            return [str(k) for k in self.snap()] + ["self", "stat"]
        return os.listdir(p)

    def stat_line(self, pid):
        pp, ticks, start, name = self.snap()[pid]
        return "%d (%s) S %d 0 0 0 -1 0 0 0 0 0 %d 0 0 0 20 0 1 0 %d 0 0\n" % (pid, name, pp, ticks, start)

    def open(self, p, mode="r", *a, **k):
        s = str(p).replace("\\", "/")
        if s.startswith("/proc/") and s.endswith("/stat"):
            pid = int(s.split("/")[2])
            if pid not in self.snap():
                raise FileNotFoundError(s)
            t = self.stat_line(pid)
            return self.io.BytesIO(t.encode("ascii")) if "b" in mode else self.io.StringIO(t)
        return open(p, mode, *a, **k)

    def os(self):
        fake = self

        class O:
            name = "posix"

            def __getattr__(self, k):
                return getattr(os, k)

            @staticmethod
            def listdir(p):
                return fake.listdir(p)

            @staticmethod
            def sysconf(k):
                return 100

            @staticmethod
            def getloadavg():
                return (0.5, 0.5, 0.5)
        return O()


def kq(RS, X, w, case):
    """L19 (coordinator 11-17 after Q2's check): run_set._quiet_default, kind8's quiet check, on the box (its POSIX
    branch; K's code from link1 8223b32): every foreign process above 0.5 core recorded, none left out (it kept
    over[:8]); our own tree guarded by creation time (it took plat.descendants by parent pid). A stand-in /proc and clock;
    plat.IS_WIN off for the call. quiet.sample(posix=True) reads the box's form on any machine; its over_half counts
    the foreign processes above 0.5 core."""
    import builtins
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "box"))
    try:
        import quiet
    except ImportError:
        quiet = None
    me = os.getpid()
    pc = [100.0]

    class Clock:
        def __getattr__(self, k):
            return getattr(time, k)

        @staticmethod
        def sleep(s):
            return None

        @staticmethod
        def perf_counter():
            pc[0] += 5.0
            return pc[0] - 5.0

    def run_kq(a, b, name):
        fp = FakeProc(a, b)
        fo = fp.os()
        mods = [m for m in (RS, RS.plat, quiet) if m is not None]
        saved = [(m, {k: m.__dict__.get(k, KeyError) for k in ("os", "open", "time")}) for m in mods]
        saved_win = RS.plat.IS_WIN
        root = os.path.join(w, "kq_" + name)
        os.makedirs(root, exist_ok=True)
        try:
            for m in mods:
                m.os, m.open, m.time = fo, fp.open, Clock()
            RS.plat.IS_WIN = False
            r = RS._quiet_default(root, "kq")
        finally:
            RS.plat.IS_WIN = saved_win
            for m, d in saved:
                for k, v in d.items():
                    if v is KeyError:
                        m.__dict__.pop(k, None)
                    else:
                        setattr(m, k, v)
        log = os.path.join(root, RS.KIND8_DIR, "FOREIGN.log")
        with builtins.open(log, encoding="utf-8") as f:
            last = [x for x in f.read().splitlines() if x.strip()][-1]
        return r, last

    def snaps(foreign, extra=()):
        a = {me: (1, 100, 1000, "kq-driver")}
        b = {me: (1, 100, 1000, "kq-driver")}
        for pid, cores, pp, start in list(foreign) + list(extra):
            a[pid] = (pp, 1000, start, "f%d" % pid)
            b[pid] = (pp, 1000 + int(round(cores * 500)), start, "f%d" % pid)
        return a, b

    def tried_case(name, fn, want):
        try:
            got = fn()
        except Exception as ex:  # noqa: BLE001  (before the code)
            got = "raised %r" % (ex,)
        case(name, got, want)

    def k1():
        a, b = snaps([(1000 + i, 0.55, 1, 500) for i in range(12)], [(2000 + i, 0.1, 1, 500) for i in range(3)])
        r, last = run_kq(a, b, "twelve")
        pids = sorted(p for _, p in r["over_half_core"])
        return [r["ok"], pids, all(str(p) in last for p in range(1000, 1012))]
    tried_case("L L19: kind8 quiet check on the box: twelve foreign processes above 0.5 core all recorded", k1,
               X["twelve foreign processes of 0.55 core and three of 0.1: not quiet; over_half_core and the FOREIGN.log line name all twelve"])

    def k2():
        a, b = snaps([(3000, 1.5, me, 900)])
        r, last = run_kq(a, b, "reused")
        return [r["ok"], [p for _, p in r["over_half_core"]]]
    tried_case("L L19: kind8 quiet check on the box: a process naming our pid as parent, created before us, is foreign", k2,
               X["3000 names the driver as its parent, created at 900 before the driver's 1000, 1.5 cores: not quiet, listed"])

    def k3():
        a, b = snaps([(3100, 1.5, me, 1100)])
        r, last = run_kq(a, b, "child")
        return [r["ok"], [p for _, p in r["over_half_core"]]]
    tried_case("L L19: kind8 quiet check on the box: our own child is ours", k3,
               X["3100 the driver's child (created at 1100, after the driver), 1.5 cores: quiet, not listed"])

    def k4():
        a = {500: (1.0, 1, "own", False, 1000)}
        b = {500: (1.0, 1, "own", False, 1000)}
        for i in range(10):
            a[1000 + i] = (1.0, 1, "f", False, 900)
            b[1000 + i] = (1.0 + (0.6 if i < 9 else 0.4) * 5.0, 1, "f", False, 900)
        s = q_sample(quiet, a, b)
        return [s.get("over_half"), len(s["top"])]
    tried_case("L L19: a sample counts its foreign processes above 0.5 core (over_half)", k4,
               X["nine foreign processes of 0.6 core and one of 0.4: over_half 9, top 9"])


NOSTART = object()


def lk(RS, X, w, case):
    """L21 (coordinator 11-17, "the most urgent"): the judge's callers of plat.kill_tree and of signals by pid pass the
    creation time recorded when the process was started or found (router plat.kill_tree start=, router l1 540c4ce),
    never a bare pid, since a pid can end and be reused between the record and the signal. Stand-ins only: plat's
    process calls (proc_start, proc_cmdline, kill_tree, signal_verified, descendants, pid_alive, tree_rss_gb, IS_WIN),
    run_set's os (os.listdir("/proc"), os.kill) and time.sleep; the pids are not multiples of 4; no real process is
    read or signalled. A stand-in proc_start serves a pid's creation times in turn (the last one repeats)."""
    import contextlib
    import inspect
    import io
    box =os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "box")
    if box not in sys.path:
        sys.path.insert(0, box)
    P = RS.plat
    calls, lines, st, cmdl, listing, kids, cur = [], [], {}, {}, [], [], {}
    me = os.getpid()

    def reset():
        del calls[:], lines[:], listing[:], kids[:]
        st.clear()
        cmdl.clear()
        cur.clear()

    def proc_start(pid):
        q = st.get(int(pid))
        if not q:
            return None
        return q.pop(0) if len(q) > 1 else q[0]

    def proc_cmdline(pid):
        return list(cmdl.get(int(pid), []))

    def gone(pid):
        st[int(pid)], cmdl[int(pid)] = [], []

    def kill_tree(pid, start=NOSTART, log=None):
        calls.append(["kill_tree", int(pid), "no start" if start is NOSTART else start])
        return {"signalled": [int(pid)], "skipped": []}

    def signal_verified(pid, start, sig=None):
        calls.append(["signal_verified", int(pid), start, getattr(sig, "name", sig)])
        ok = proc_start(pid) == start
        if ok:
            gone(pid)
        return ok

    def rss(pid):   # the monitor's memory read: 9 GB; the board leaves `running` (so the monitor loop ends)
        d = cur.get("d")
        for b, r in list(d.running.items()) if d is not None else []:
            if r.get("pid") == pid:
                d.running.pop(b)
        return 9.0

    class FakeOs:
        def __getattr__(self, k):
            return getattr(os, k)

        @staticmethod
        def listdir(p):
            if str(p).replace("\\", "/") == "/proc":
                return [str(x) for x in listing] + ["self", "stat", str(me)]
            return os.listdir(p)

        @staticmethod
        def kill(pid, sig):
            calls.append(["os.kill", int(pid), getattr(sig, "name", sig)])
            gone(pid)

    class Clock:
        def __getattr__(self, k):
            return getattr(time, k)

        @staticmethod
        def sleep(s):
            time.sleep(min(s, 0.01))

    def patched(fn, win=False):
        names = {"proc_start": proc_start, "proc_cmdline": proc_cmdline, "kill_tree": kill_tree,
                 "signal_verified": signal_verified, "descendants": lambda pid: list(kids),
                 "pid_alive": lambda pid: bool(st.get(int(pid))), "tree_rss_gb": rss, "IS_WIN": win}
        saved = {k: P.__dict__.get(k, KeyError) for k in names}
        saved_rs = {k: RS.__dict__.get(k, KeyError) for k in ("os", "time", "SNAP_S")}
        try:
            for k, v in names.items():
                setattr(P, k, v)
            RS.os, RS.time, RS.SNAP_S = FakeOs(), Clock(), 0.01
            with contextlib.redirect_stdout(io.StringIO()) as out:
                v = fn()
            lines.extend(out.getvalue().splitlines())
            return v
        finally:
            for m, d in ((P, saved), (RS, saved_rs)):
                for k, v in d.items():
                    if v is KeyError:
                        m.__dict__.pop(k, None)
                    else:
                        setattr(m, k, v)

    def tried_case(name, fn, want):
        try:
            got = fn()
        except Exception as ex:  # noqa: BLE001  (before the code)
            got = "raised %r" % (ex,)
        case(name, got, want)

    def driver(root):
        os.makedirs(root, exist_ok=True)
        d = RS.Driver.__new__(RS.Driver)
        d.root, d.lock = root, threading.Lock()
        d.cond = threading.Condition(d.lock)
        d.running, d.stop, d.todo, d.cfg = {}, False, [], {"mem_action": "kill"}
        d.log = lambda *x: lines.append(" ".join(str(v) for v in x))
        d.write_running = lambda: None
        cur["d"] = d
        return d

    def orphans(root):
        reset()
        mark = os.path.join(root, "boards") + os.sep
        listing[:] = [4101, 4102, 4103]
        st.update({4101: [7000], 4102: [7050], 4103: [7100, 7200]})
        cmdl.update({4101: ["python3", "pipeline.py", mark + "b1"], 4102: ["sshd"],
                     4103: ["pcbr", mark + "b2" + os.sep + "x.kicad_pcb"]})

    def l1():
        root = os.path.join(w, "lk_orph1")
        orphans(root)
        patched(lambda: RS.kill_orphans(root))
        return [list(c) for c in calls]
    tried_case("L L21: run_set.kill_orphans kills a board process with the creation time read around its command line", l1,
               X["kill_orphans: 4101 (an argument under boards/, created 7000) killed with its creation time; 4102 (not ours) not; 4103's creation time changed while its command line was read: not killed"])

    def l2():
        root = os.path.join(w, "lk_orph2")
        orphans(root)
        d = driver(root)
        patched(d.kill_orphans)
        return [[list(c) for c in calls], any("4103" in x for x in lines)]
    tried_case("L L21: Driver.kill_orphans the same, and names the pid it left", l2,
               X["Driver.kill_orphans: the same, and a line names 4103"])

    def drv_root(name, rec):
        reset()
        root = os.path.join(w, name)
        wjson(os.path.join(root, "driver.pid"), rec)
        cl = [sys.executable, "/c/box/run_set.py", "run", "--root", root]
        cmdl[rec["pid"]] = cl
        return root

    def l3():
        root = drv_root("lk_alive", {"pid": 4202, "start": 8000})
        st[4202] = [9000]
        return patched(lambda: RS.driver_alive(root))
    tried_case("L L21: driver_alive: a reused driver pid is not our driver", l3,
               X["driver_alive: driver.pid's pid 4202 (recorded created 8000) is now a process created 9000: not alive"])

    def stop(name, rec, starts, win):
        root = drv_root(name, rec)
        st[rec["pid"]] = list(starts)
        rc = patched(lambda: RS.cmd_stop(types.SimpleNamespace(root=root, set=None)), win=win)
        return [rc, [list(c) for c in calls]]
    tried_case("L L21: cmd_stop POSIX: SIGTERM only to the recorded driver", lambda: stop("lk_stop1", {"pid": 4201, "start": 8000}, [8000], False),
               X["cmd_stop POSIX: driver 4201 (recorded created 8000, still it): SIGTERM through signal_verified with 8000, no bare os.kill"])
    tried_case("L L21: cmd_stop POSIX: a reused driver pid gets nothing", lambda: stop("lk_stop2", {"pid": 4202, "start": 8000}, [9000], False),
               X["cmd_stop POSIX: driver.pid's pid 4202 now a process created 9000: nothing sent"])
    tried_case("L L21: cmd_stop POSIX, a driver.pid from before L21: its creation time read around the command-line check", lambda: stop("lk_stop3", {"pid": 4207}, [8400], False),
               X["cmd_stop POSIX, a pre-L21 driver.pid (no creation time), 4207 our driver by its command line, created 8400: SIGTERM through signal_verified with 8400"])
    tried_case("L L21: cmd_stop Windows: the tree with the recorded creation time", lambda: stop("lk_stop4", {"pid": 4203, "start": 8000}, [8000], True),
               X["cmd_stop Windows: driver 4203 (recorded created 8000, still it): kill_tree with 8000"])
    tried_case("L L21: cmd_stop Windows, a driver.pid from before L21: nothing stopped", lambda: stop("lk_stop5", {"pid": 4205}, [8500], True),
               X["cmd_stop Windows, a pre-L21 driver.pid (no creation time): nothing stopped, rc 1"])
    tried_case("L L21: cmd_start records the driver's creation time", lambda: '"start": plat.proc_start(p.pid)' in inspect.getsource(RS.cmd_start),
               X["cmd_start records the driver's creation time in driver.pid (source)"])

    wd1 = os.path.join(w, "lk_drv", "boards", "b1")
    wd2 = os.path.join(w, "lk_drv", "boards", "b2")

    def jobs():
        reset()
        kids[:] = [4401, 4402]
        st.update({4301: [8100], 4401: [8150], 4402: [8200]})
        cmdl.update({4301: ["python3", "/r/py/pipeline.py", "b1.kicad_pcb", wd1], 4401: ["pcbr", "--x"],
                     4402: ["python3", "/r/py/pipeline.py", "b2.kicad_pcb", wd2]})
        return driver(os.path.join(w, "lk_drv"))

    def l4():
        d = jobs()
        return patched(lambda: list(d.find_pid_start(wd2)))
    tried_case("L L21: Driver.find_pid_start finds the job's process with its creation time", l4,
               X["Driver.find_pid_start: the pipeline.py process of the work dir among the driver's descendants, with its creation time"])

    def l5():
        d = jobs()
        d.running = {"b1": {"pid": 4301, "pid_start": 8100, "wd": wd1}, "b2": {"wd": wd2}}
        patched(lambda: d.on_term(15, None))
        return [list(c) for c in calls]
    tried_case("L L21: Driver.on_term kills each job with its creation time", l5,
               X["Driver.on_term: b1 (pid 4301 found created 8100) and b2 (not found yet: 4402, created 8200) killed with their creation times"])

    def monitor(d):
        th = threading.Thread(target=d.monitor, daemon=True)
        th.start()
        th.join(10)
        if th.is_alive():
            with d.lock:
                d.running = {}
            th.join(5)
            lines.append("monitor did not end by itself")

    def l6():
        d = jobs()
        d.running = {"b1": {"pid": 4301, "pid_start": 8100, "wd": wd1, "cap": 1.0}}
        d.stop = True
        patched(lambda: monitor(d))
        return [list(c) for c in calls]
    tried_case("L L21: Driver.monitor's memory kill passes the job's creation time", l6,
               X["Driver.monitor: a memory kill of b1 (pid 4301 found created 8100) passes 8100"])

    def l7():
        d = jobs()
        r = {"wd": wd2, "cap": 1.0}
        d.running = {"b2": r}
        d.stop = True
        patched(lambda: monitor(d))
        return [list(calls[0]) if calls else None, r.get("pid_start")]
    tried_case("L L21: Driver.monitor records the creation time of the process it finds and kills with it", l7,
               X["Driver.monitor: b2's process found by the monitor (4402, created 8200) and killed for memory with 8200"])

    def l8():
        import pool
        reset()
        pl = pool.Pool.__new__(pool.Pool)
        pl.plat = types.SimpleNamespace(kill_tree=kill_tree, proc_start=proc_start, IS_WIN=False)
        pl.running = {0: {"p": types.SimpleNamespace(pid=4501), "pid_start": 8300},
                      1: {"p": types.SimpleNamespace(pid=4503), "pid_start": None}}
        pl.log = lambda *x: lines.append(" ".join(str(v) for v in x))
        patched(pl.kill_running)
        return [[list(c) for c in calls], any("4503" in x for x in lines)]
    tried_case("L L21: pool kill_running kills each job with the creation time from its start", l8,
               X["pool Pool.kill_running: slot 0's job (pid 4501, created 8300 at its start) killed with 8300; slot 1's (4503, no creation time recorded) not killed, a line names it"])

    def l9():
        import pool
        src = inspect.getsource(pool.Pool.start)
        return "proc_start(p.pid)" in src and '"pid_start"' in src
    tried_case("L L21: pool start records the job's creation time", l9,
               X["pool Pool.start records the job's creation time right after Popen (source)"])

    def l10():
        import pool_job
        src = inspect.getsource(pool_job.cmd_work)
        return "drv.kill_job(" in src and "kill_tree(" not in src
    tried_case("L L21: pool_job's SIGTERM handler goes through Driver.kill_job", l10,
               X["pool_job's SIGTERM handler stops the job through Driver.kill_job, no bare kill_tree (source)"])


def q_sample(quiet, a, b, window=5.0, own_pid=500):
    """quiet.sample over the stand-in snapshots a then b, window s apart on a stand-in clock (no sleep, no real
    process read)."""
    snaps, pc = [a, b], [100.0]

    class Clock:
        strftime, gmtime = staticmethod(time.strftime), staticmethod(time.gmtime)

        @staticmethod
        def time():
            return 1.79e9

        @staticmethod
        def perf_counter():
            pc[0] += window
            return pc[0] - window

        @staticmethod
        def sleep(s):
            return None
    saved = quiet.snapshot, quiet.time
    quiet.snapshot, quiet.time = (lambda: snaps.pop(0)), Clock
    try:
        return quiet.sample(window, own_pid)
    finally:
        quiet.snapshot, quiet.time = saved


def qq(X, case):
    """Q2's check of box/quiet.py (coordinator 11-17): (1) RUN_RECORDS rule 6 line 3 records every process outside the
    run's tree above 0.5 core: a sample's top names every foreign process above 0.5 core, none left out (it kept the 8
    busiest); (2) our own tree by parent pid is guarded against a reused pid by creation time: a child is never created
    before its parent (PC and box). Snapshots here are stand-ins {pid: (cpu s, ppid, name, kernel thread[, created])};
    the Q1 ones carry no creation time (the form before Q2), the Q2 ones do."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "box"))
    try:
        import quiet
    except ImportError as ex:
        print("note: box/quiet.py: %r" % (ex,))
        quiet = None

    def sysp(cpu, created=None):
        """the stand-in for the system's own busy pid 4 (Line 53, coordinator 11-18 06:50 on L's diagnosis of the box's
        pid 4): on Windows System (ppid 0, exempt there as pid 4); off Windows a kernel thread (kworker, ppid 2, kernel
        thread True), which quiet exempts on POSIX. Before: Windows' System everywhere, so the box counted it as a
        foreign process. No want changes."""
        t = (cpu, 0, "System", False) if os.name == "nt" else (cpu, 2, "kworker", True)
        return t if created is None else t + (created,)

    def busy(cores, n0, k, extra=None):   # k foreign processes from pid n0, each at the given cores over 5 s
        a = {500: (10.0, 1, "own", False), 4: sysp(100.0)}
        b = {500: (10.0, 1, "own", False), 4: sysp(105.0)}
        for i in range(k):
            a[n0 + i] = (1.0, 1, "f%d" % i, False)
            b[n0 + i] = (1.0 + cores * 5.0, 1, "f%d" % i, False)
        for pid, (c, n) in (extra or {}).items():
            a[pid] = (1.0, 1, n, False)
            b[pid] = (1.0 + c * 5.0, 1, n, False)
        return a, b

    def top_of(a, b):
        s = q_sample(quiet, a, b)
        return [len(s["top"]), sorted(p["pid"] for p in s["top"] if p["cores"] > 0.5)]

    def tried_case(name, fn, want):
        try:
            got = fn() if quiet else None
        except Exception as ex:  # noqa: BLE001  (before the code)
            got = "raised %r" % (ex,)
        case(name, got, want)
    a, b = busy(0.55, 1000, 12, {2000 + i: (0.1, "small%d" % i) for i in range(3)})
    tried_case("L Q1: twelve foreign processes above 0.5 core: all twelve recorded", lambda: top_of(a, b),
               X["twelve foreign processes of 0.55 core and three of 0.1: top lists all twelve, every one above 0.5 core"])
    a2, b2 = busy(0.6, 1000, 3, {1003 + i: (0.2, "f%d" % (3 + i)) for i in range(9)})
    tried_case("L Q1: three above 0.5 core: the busiest 8 in all", lambda: top_of(a2, b2),
               X["three of 0.6 core and nine of 0.2: top lists the 8 busiest, the three above 0.5 core among them"])

    def T(cpu, ppid, created, name="p"):
        return (cpu, ppid, name, False, created)
    own = {500: T(10.0, 1, 1000, "own"), 600: T(1.0, 500, 1100), 601: T(1.0, 600, 1200), 602: T(1.0, 500, 1000),
           700: T(1.0, 500, 900, "foreign, its parent pid reused by ours"), 701: T(1.0, 700, 950)}
    tried_case("L Q2: tree: a process created before our process is not our child (a reused parent pid), nor its child",
               lambda: sorted(quiet.tree(500, own)),
               X["tree: own 500 (created 1000); 600, 602 children (1100, 1000), 601 grandchild; 700 names 500 but was created at 900, 701 its child"])
    ta = {500: T(10.0, 1, 1000), 610: T(1.0, 500, 1050)}
    tb = {500: T(10.0, 1, 1000), 611: T(1.0, 610, 1060)}
    tried_case("L Q2: tree: a child whose parent ended inside the window is ours", lambda: sorted(quiet.tree(500, ta, tb)),
               X["tree across the window: 610 (child of 500) only in the first snapshot, its child 611 only in the second"])
    ra = {500: T(10.0, 1, 1000), 620: T(1.0, 500, 1010)}
    rb = {500: T(10.0, 1, 1000), 620: T(1.0, 1, 1300, "foreign, pid 620 reused"), 621: T(1.0, 620, 1350)}
    tried_case("L Q2: tree: our child's pid reused inside the window: the new process and its child are not ours",
               lambda: sorted(quiet.tree(500, ra, rb)),
               X["tree: 620 ours in the first snapshot (created 1010), a foreign 620 in the second (1300) with a child 621 (1350)"])
    tried_case("L Q2: tree: a process with no creation time is nobody's child",
               lambda: sorted(quiet.tree(500, {500: (10.0, 1, "own", False), 630: (1.0, 500, "p", False)})),
               X["tree: 630 names 500 as its parent and has no creation time"])

    def sample_of_q(a, b):
        s = q_sample(quiet, a, b)
        return [s["broken"], [[p["pid"], p["cores"]] for p in s["top"] if p["cores"] > 0.5]]
    sa = {500: T(10.0, 1, 1000, "own"), 4: sysp(100.0, 0), 700: T(20.0, 500, 900, "foreign")}
    sb = {500: T(10.0, 1, 1000, "own"), 4: sysp(105.0, 0), 700: T(27.5, 500, 900, "foreign")}
    tried_case("L Q2: sample: a foreign process naming our pid as parent, created before us, counts as foreign",
               lambda: sample_of_q(sa, sb),
               X["sample: 700 (parent pid 500, created 900, before our 1000) at 1.5 cores: the single guard, listed"])
    ua = {500: T(10.0, 1, 1000, "own"), 4: sysp(100.0, 0), 710: T(50.0, 1, 800, "old")}
    ub = {500: T(10.0, 1, 1000, "own"), 4: sysp(105.0, 0), 710: T(6.0, 1, 1500, "new")}
    tried_case("L Q2: sample: a pid reused inside the window is a process born in it",
               lambda: sample_of_q(ua, ub),
               X["sample: 710 created 800 in the first snapshot, 1500 in the second, 6 cpu s: born in the window, 1.2 cores"])
    pa = {500: T(10.0, 1, 1000, "own"), 4: sysp(100.0, 0), 720: T(10.0, 650, 900, "reparented")}
    pb = {500: T(10.0, 1, 1000, "own"), 4: sysp(105.0, 0), 720: T(17.5, 1, 900, "reparented")}
    tried_case("L Q2: sample: a process whose parent pid changed in the window (reparented) is the same process",
               lambda: sample_of_q(pa, pb),
               X["sample: 720 created 900 in both snapshots, parent pid 650 then 1, 7.5 cpu s: 1.5 cores"])

    def real():
        snap = quiet.snapshot()
        me = os.getpid()
        five = all(len(v) == 5 and isinstance(v[4], int) for v in snap.values())
        par = snap.get(snap[me][1]) if me in snap else None
        ok = bool(par) and par[4] <= snap[me][4]
        dead = sum(1 for p, v in snap.items() if v[1] not in snap and p not in (0, 4))
        later = sum(1 for p, v in snap.items() if v[1] in snap and v[1] != p and snap[v[1]][4] > v[4])
        print("note: this machine: %d processes; parent pid not running %d; parent pid running but created after the "
              "child (a reused pid) %d" % (len(snap), dead, later))
        return [five, ok]
    tried_case("L Q2: this machine's snapshot carries creation times", real,
               X["a real snapshot: every process has an integer creation time; this process is not created before its parent"])


def n3(RS, X, w, q, pcbr, case):
    """J's scan 39 item 3 (coordinator 11-17, L9 made a rule; final JUDGE_MERGED 5.1 :322 and 5.7: the files the row's
    run wrote are kept): run_set never runs a board that has a finished row in its set again (a --redo refuses, naming
    the boards; a rerun needs a new set dir); a board dir with no finished row (a job that never ended) is moved aside to
    partial/<id>.r<k>/ and listed (JM:329), never overwritten."""
    def run_one_into(started):
        def run_one(b, run_root, tmpl, threads, timeout, run_record=None):
            started.append(b["id"])
            wd = os.path.join(run_root, "boards", b["id"])
            os.makedirs(wd, exist_ok=True)
            with open(os.path.join(wd, "row.json"), "w", encoding="utf-8") as f:
                f.write("new run\n")
            if run_record is not None:
                run_record(cmd="stand-in", argv=["stand-in"], cwd=os.getcwd(), env={}, wd=wd)
            return {"id": b["id"], "unconnected": 0, "kinds": [], "backstop": []}
        return run_one

    def seed(root, bid, text, judge=False):
        for sub in ("boards",) + (("judge",) if judge else ()):
            os.makedirs(os.path.join(root, sub, bid), exist_ok=True)
            with open(os.path.join(root, sub, bid, "row.json" if sub == "boards" else "judge.json"), "w", encoding="utf-8") as f:
                f.write(text)
    saved = getattr(RS, "SAMPLER", None)
    RS.SAMPLER = QUIET
    try:
        # (a) a set with finished rows for b1 and b2, started again with --redo (set.json redo true, a new run id)
        root = os.path.join(w, "n3redo")
        wjson(os.path.join(root, "set.json"), dict(base_cfg(w, root, q, pcbr, "R51", order=["b1", "b2", "b3"]), redo=True))
        rows = [{"id": "b1", "unconnected": 0, "kinds": []}, {"id": "b2", "unconnected": 0, "kinds": []}]
        wjsonl(os.path.join(root, "rows.jsonl"), rows)
        for i in ("b1", "b2"):
            seed(root, i, "first run %s\n" % i)
        started = []
        rc, _ = run_driver(RS, root, run_one_into(started))
        msg = str(rc)
        case("L N3: a --redo over finished rows is refused, naming them",
             msg.startswith("raised SystemExit") and "b1" in msg and "b2" in msg and "new set" in msg,
             X["a driver whose set.json has redo over boards with finished rows (b1, b2): refused, the message names them and a new set dir"])
        kept = all(open(os.path.join(root, "boards", i, "row.json"), encoding="utf-8").read() == "first run %s\n" % i
                   for i in ("b1", "b2"))
        case("L N3: nothing run, the finished rows' files kept", [started, kept, rjsonl(os.path.join(root, "rows.jsonl")) == rows],
             X["no board started; b1's and b2's board dirs and rows.jsonl unchanged"])
        # (b) cmd_start refuses it too, before anything in the root changes (source order)
        import inspect
        ss = inspect.getsource(RS.cmd_start)
        i_r, i_mv, i_sj = ss.find("refuse_finished("), ss.find('".prev"'), ss.find("jdump(sp, cfg)")
        case("L N3: cmd_start refuses a rerun of finished rows first", min(i_r, i_mv, i_sj) >= 0 and i_r < i_mv and i_r < i_sj,
             X["cmd_start calls refuse_finished before any marker moves and before set.json is written"])
        # (c) b1 finished; b2 left a board dir and a judge dir with no row (its job never ended); b3 never started
        root = os.path.join(w, "n3part")
        ar = os.path.abspath(root)
        wjson(os.path.join(root, "set.json"), base_cfg(w, root, q, pcbr, "R53", order=["b1", "b2", "b3"]))
        wjsonl(os.path.join(root, "rows.jsonl"), [{"id": "b1", "unconnected": 0, "kinds": []}])
        seed(root, "b1", "first run b1\n")
        seed(root, "b2", "half run b2\n", judge=True)
        started = []
        rc, _ = run_driver(RS, root, run_one_into(started))
        if rc != 0:
            print("note: n3part driver rc %r" % (rc,))
        case("L N3: the driver runs the unfinished boards", started, X["the driver runs b2 and b3 (b1 has its row)"])
        p = os.path.join(root, "partial", "b2.r1")
        case("L N3: b2's half-run dirs kept aside",
             [open(os.path.join(p, "board", "row.json"), encoding="utf-8").read() if os.path.exists(os.path.join(p, "board", "row.json")) else None,
              os.path.exists(os.path.join(p, "judge", "judge.json")),
              open(os.path.join(root, "boards", "b1", "row.json"), encoding="utf-8").read()],
             X["b2's board dir and judge dir moved to partial/b2.r1/board and /judge before it runs; b1's dir untouched"])
        led = [x for x in rjsonl(os.path.join(root, "box_done_R53.jsonl")) if x.get("event") == "partials"]
        pev = [x for x in rjsonl(os.path.join(root, "POOL_LEDGER.jsonl")) if x.get("event") == "partials"]
        case("L N3: the moved dirs listed",
             [[[x.get("id"), len(x.get("to") or [])] for x in e.get("partials") or []] for e in led]
             + [[[x.get("id"), len(x.get("to") or [])] for x in e.get("partials") or []] for e in pev]
             + [all("id" not in e for e in led), all(os.path.abspath(e.get("root") or "") == ar for e in pev)],
             X["one 'partials' line in the run's box_done ledger (no id) and one in the pool ledger (with root), each listing b2 with its two dirs"])
    finally:
        RS.SAMPLER = saved


def m04(RS, X, w, q, boards, pcbr, case):
    root = os.path.join(w, "m04a")
    ar = os.path.abspath(root)
    pb = getattr(RS, "pool_block", None)
    p, why = tried(lambda: pb(root, 2, boards))
    if why:
        print("note: pool_block: %s" % why)
    want = X["pool_block: ledger, workers, driver"]
    case("L M04: pool_block: ledger, workers, driver",
         {"ledger": (p or {}).get("ledger", "").replace(ar, "<root>").replace("\\", "/"), "workers": (p or {}).get("workers"),
          "driver": (p or {}).get("driver")} if p else None, want)
    case("L M04: pool_block: job order",
         [["<root>" if e[0] == ar else e[0], e[1]] for e in p["job_order"]] if p else None,
         X["pool_block: job order, largest board file first, each entry [set root, id]"])
    p2, why = tried(lambda: pb(root, 1, boards, done={"b3"}))
    case("L M04: pool_block skips finished ids", [e[1] for e in p2["job_order"]] if p2 else None,
         X["pool_block: finished ids are not in the job order"])
    case("L M04: RUN_KEYS has workers", "workers" in RS.RUN_KEYS, X["RUN_KEYS has workers (a resume keeps the worker layout)"])
    # the driver follows set.json's job order
    wjson(os.path.join(root, "set.json"), base_cfg(w, root, q, pcbr, "R41", order=["b1", "b3", "b2"]))
    started = []

    def run_one(b, run_root, tmpl, threads, timeout, run_record=None):
        started.append(b["id"])
        wd = os.path.join(run_root, "boards", b["id"])
        os.makedirs(wd, exist_ok=True)
        if run_record is not None:
            run_record(cmd="stand-in", argv=["stand-in"], cwd=os.getcwd(), env={}, wd=wd)
        return {"id": b["id"], "unconnected": 0, "kinds": [], "backstop": []}
    rc, _ = run_driver(RS, root, run_one)
    if rc != 0:
        print("note: m04 driver rc %r" % (rc,))
    case("L M04: the driver starts jobs in set.json's job order", started,
         X["the driver starts jobs in set.json's job order (b1, b3, b2, not by size)"])
    ev = rjsonl(os.path.join(root, "POOL_LEDGER.jsonl"))
    case("L M04: pool ledger events", [[e.get("event"), e.get("id"), e.get("slot"), e.get("attempt")] for e in ev
                                       if e.get("event") in ("start", "end")] or None,
         X["pool ledger events after the run event"])
    case("L M04: first event", ev[0].get("event") if ev else None, X["the first pool ledger event is the driver's run event"])
    se = [e for e in ev if e.get("event") in ("start", "end")]
    case("L M04: events name root and run_id; ends recorded",
         bool(se) and all(os.path.abspath(e.get("root") or "") == ar and e.get("run_id") == "R41" for e in se)
         and all(e.get("recorded") is True and e.get("error") is None for e in se if e["event"] == "end"),
         X["every start and end event names the set root and run_id; ends are recorded with the row's error"])
    ap = getattr(RS, "arm_problems", None)
    first = base_cfg(w, root, q, pcbr, "RA", order=[])
    got = None
    try:
        got = [ap(dict(first, threads=4), dict(first, threads=2)), ap(dict(first), dict(first))]
        got = [sorted(x) for x in got]
    except Exception as ex:  # noqa: BLE001
        print("note: arm_problems: %r" % (ex,))
    case("L M04: arm_problems", got, X["arm_problems: a joining arm with other threads; the same settings"])
    case("L M04: arm_problems keys", sorted(getattr(RS, "ARM_SAME", ())) or None,
         X["arm_problems: every key of 5.6's list is compared"])
    import inspect
    ss = inspect.getsource(RS.cmd_start)
    i_pl, i_ap, i_mv = ss.find("plan_line("), ss.find("arm_problems("), ss.find('".prev"')
    case("L M04: cmd_start checks a joining arm", min(i_pl, i_ap, i_mv) >= 0 and i_pl < i_ap < i_mv,
         X["cmd_start checks a joining arm against the run's first arm after plan_line, before any marker moves"])


def m05(RS, X, w, q, pcbr, case):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "box"))
    try:
        import quiet
    except ImportError as ex:
        print("note: box/quiet.py: %r" % (ex,))
        quiet = None

    def g(procs, own=(), system=1.0, posix=False):
        return sorted(quiet.guards(procs, set(own), system, posix=posix))

    def P(pid, cores, kernel=False, name="p"):
        return {"pid": pid, "ppid": 1, "name": name, "cores": cores, "kernel": kernel}
    got = None
    if quiet:
        try:
            got = [g([P(100, 1.2)]), g([P(100, 0.9), P(101, 0.9), P(102, 0.3)]), g([], system=2.1), g([P(100, 0.5)], system=1.5),
                   g([P(200, 3.0)], own={200}), g([P(0, 7.5), P(4, 1.0)])]
        except Exception as ex:  # noqa: BLE001
            print("note: guards: %r" % (ex,))
    case("L M05: guards on the PC", got,
         X["guards on the PC: one process 1.2 cores; three 0.9+0.9+0.3; System 2.1; quiet; our own 3 cores; pid 0 and 4"])
    got = None
    if quiet:
        try:
            got = [g([P(100, 0.6)], system=None, posix=True), g([P(100, 0.6, kernel=True)], system=None, posix=True),
                   g([P(100 + k, 0.4) for k in range(5)], system=None, posix=True), g([P(200, 3.0)], own={200}, system=None, posix=True)]
        except Exception as ex:  # noqa: BLE001
            print("note: guards (box): %r" % (ex,))
    case("L M05: guards on the box", got, X["guards on the box: one process 0.6 core; a kernel thread 0.6; five of 0.4; our own 3 cores"])
    ok = False
    if quiet:
        try:
            s = quiet.sample(1.0, os.getpid())
            ok = (set(("t", "window_s", "platform", "ok", "broken", "foreign_sum", "max_single", "system_cores", "load1", "top")) <= set(s)
                  and 0.9 <= s["window_s"] <= 3.0 and time.strptime(s["t"], "%Y-%m-%dT%H:%M:%SZ") is not None
                  and isinstance(s["ok"], bool) and (s["system_cores"] is not None) == (os.name == "nt"))
            print("note: real sample: ok %s broken %s foreign_sum %s max_single %s system %s" % (
                s.get("ok"), s.get("broken"), s.get("foreign_sum"), s.get("max_single"), s.get("system_cores")))
        except Exception as ex:  # noqa: BLE001
            print("note: quiet.sample: %r" % (ex,))
    case("L M05: a real 1 s sample", ok, X["a real 1 s sample of this machine has its fields"])
    # the driver: pre-start gate and the in-job monitor (stand-in sampler: the first two pre-start samples broken; b2 runs
    # while a guard is broken)
    root = os.path.join(w, "m05")
    wjson(os.path.join(root, "set.json"), base_cfg(w, root, q, pcbr, "R51", order=["b1", "b2", "b3"]))
    st = {"job": None, "pre": 0, "calls": 0, "b1_at": None}

    def sampler(window, own_pid):
        st["calls"] += 1
        if st["job"] is None:
            st["pre"] += 1
            return sample_of(st["pre"] > 2)
        return sample_of(st["job"] != "b2", ["single"])

    def run_one(b, run_root, tmpl, threads, timeout, run_record=None):
        if b["id"] == "b1":
            st["b1_at"] = st["calls"]
        wd = os.path.join(run_root, "boards", b["id"])
        os.makedirs(wd, exist_ok=True)
        if run_record is not None:
            run_record(cmd="stand-in", argv=["stand-in"], cwd=os.getcwd(), env={}, wd=wd)
        st["job"] = b["id"]
        time.sleep(1.0)
        st["job"] = None
        return {"id": b["id"], "unconnected": 0, "kinds": [], "backstop": []}
    saved = getattr(RS, "SAMPLER", None)
    RS.SAMPLER = sampler
    try:
        rc, _ = run_driver(RS, root, run_one, every=0.25)
    finally:
        RS.SAMPLER = saved
    if rc != 0:
        print("note: m05 driver rc %r" % (rc,))
    fl = rjsonl(os.path.join(root, "FOREIGN.log"))
    pre = {i: [x.get("ok") for x in fl if x.get("phase") == "pre" and x.get("id") == i] for i in ("b1", "b2", "b3")}
    case("L M05: pre-start samples per job", pre, X["pre-start samples per job (b1 waits through two broken samples)"])
    case("L M05: b1 started after its third sample", st["b1_at"], X["b1 started after its third sample"])
    recs = {i: rjson(os.path.join(root, "boards", i, "RUNARGS.json")) or {} for i in ("b1", "b2", "b3")}
    case("L M05: run records' foreign_load", {i: r.get("foreign_load") for i, r in recs.items()},
         X["run records' foreign_load (b2 ran while a guard was broken)"])
    case("L M05: foreign block keys", sorted((recs["b2"].get("foreign") or {})) or None, X["run record foreign block keys"])
    r2 = [x.get("ok") for x in fl if x.get("phase") == "run" and x.get("id") == "b2"]
    r3 = [x.get("ok") for x in fl if x.get("phase") == "run" and x.get("id") == "b3"]
    case("L M05: in-job samples", len(r2) >= 2 and not any(r2) and len(r3) >= 1 and all(r3),
         X["b2's in-job samples: at least 2, all broken; b3's: at least 1, all quiet"])
    meta = {m.get("id"): m.get("foreign_load") for m in rjsonl(os.path.join(root, "box_meta.jsonl"))}
    case("L M05: box_meta foreign_load", bool(meta) and all(meta.get(i) == recs[i].get("foreign_load") for i in recs)
         and all(isinstance(v, bool) for v in meta.values()), X["box_meta foreign_load equals the run record's"])
    case("L M05: FOREIGN.log line fields", bool(fl) and all(set(("t", "window_s", "phase", "id", "run_id", "ok", "broken")) <= set(x) for x in fl),
         X["every FOREIGN.log line has t (the window's start), window_s, phase, id, run_id, ok, broken"])


def m02(RS, X, w, q, boards, pcbr, case):
    ci = getattr(RS, "code_identity", None)
    cid = None
    try:
        cid = ci({"commit": "c1", "tag": "t1", "pcbr_sha256": "x" * 64, "environment_id": "e1", "pin": {"id": "P1", "manifest_sha256": "m"},
                  "template_sha256": "tp"}, {"code_py_hash": "h", "code_parts": {"router/py": "a"}}, package_sha256="pk")
    except Exception as ex:  # noqa: BLE001
        print("note: code_identity: %r" % (ex,))
    case("L M02: code_identity keys", sorted(cid) if cid else None, X["code_identity keys"])
    idf = getattr(RS, "identity_diff", None)
    got = None
    try:
        got = [idf(cid, dict(cid, pcbr_sha256="y" * 64)), idf(cid, dict(cid))]
    except Exception as ex:  # noqa: BLE001
        print("note: identity_diff: %r" % (ex,))
    case("L M02: identity_diff", got, X["identity_diff: another binary; the same"])
    # a resume with another binary: VOID
    plan = os.path.join(w, "PLAN_L.json")
    wjson(plan, {"table": "L"})
    root = os.path.join(w, "m02v")
    old = dict(base_cfg(w, root, q, pcbr, "R21", order=["b2", "b3", "b1"], plan=plan), code_id=cid)
    wjson(os.path.join(root, "set.json"), old)
    wjsonl(os.path.join(root, "box_done_R21.jsonl"), [{"id": "b2", "error": None}])
    new = dict(old, code_id=dict(cid or {}, pcbr_sha256="y" * 64), pcbr_sha256="y" * 64)
    f9 = getattr(RS, "f9_check", None)
    r = refused(lambda: f9(root, old, new, "the box rebooted (stand-in)"))
    vj = rjson(os.path.join(root, "VOID.json")) or {}
    case("L M02: a resume with another binary is VOID", r and bool(vj), X["a resume with another binary: refused and VOID.json written"])
    case("L M02: VOID.json", {"diff": vj.get("diff"), "counts_as_a_look": vj.get("counts_as_a_look")} if vj else None,
         X["VOID.json names the difference and counts as a look"])
    led = rjsonl(os.path.join(root, "box_done_R21.jsonl"))
    case("L M02: the void line has no id", any(x.get("event") == "void" and "id" not in x for x in led),
         X["the ledger's void line has no id"])
    rv = getattr(RS, "refuse_void", None)
    st_v = None
    try:
        st_v = RS.status_dict(root).get("state")
    except Exception as ex:  # noqa: BLE001
        print("note: status: %r" % (ex,))
    crc, why = tried(lambda: RS.cmd_close(types.SimpleNamespace(root=root, set=None)))
    case("L M02: a VOID set", [refused(lambda: rv(root)) if rv else False, crc, st_v],
         X["a VOID set: start refuses it, close refuses it (rc 1), status says VOID"])
    root2 = os.path.join(w, "m02c")
    old2 = dict(old, run_id="R22")
    wjson(os.path.join(root2, "set.json"), old2)
    r = refused(lambda: f9(root2, old2, dict(old2), None))
    case("L M02: a resume without a cause", r and not os.path.exists(os.path.join(root2, "VOID.json")),
         X["a resume without --resume-cause: refused, no VOID.json"])
    # prepare_resume: b1 finished, b2 in flight, b3 aborted by stop
    root3 = os.path.join(w, "m02r")
    ar = os.path.abspath(root3)
    cfg3 = dict(base_cfg(w, root3, q, pcbr, "R23", order=["b1", "b2", "b3"], plan=plan), code_id=cid)
    wjson(os.path.join(root3, "set.json"), cfg3)
    t = "2026-11-17T10:00:0%dZ"
    ev = [{"event": "run", "run_id": "R23", "root": ar, "t": t % 0, "resume": False, "code_id": cid},
          {"event": "start", "run_id": "R23", "arm": ar, "root": ar, "id": "b1", "attempt": 0, "slot": 0, "t": t % 1},
          {"event": "end", "run_id": "R23", "arm": ar, "root": ar, "id": "b1", "attempt": 0, "slot": 0, "t": t % 2,
           "recorded": True, "error": None},
          {"event": "start", "run_id": "R23", "arm": ar, "root": ar, "id": "b2", "attempt": 0, "slot": 0, "t": t % 3}]
    wjsonl(os.path.join(root3, "POOL_LEDGER.jsonl"), ev)
    wjsonl(os.path.join(root3, "box_done_R23.jsonl"), [{"id": "b1", "error": None}])
    wjsonl(os.path.join(root3, "rows.jsonl"), [{"id": "b1", "unconnected": 0, "kinds": []}])
    for i in ("b1", "b2"):
        os.makedirs(os.path.join(root3, "boards", i), exist_ok=True)
        with open(os.path.join(root3, "boards", i, "x.txt"), "w", encoding="utf-8") as f:
            f.write(i)
    os.makedirs(os.path.join(root3, "judge", "b2"), exist_ok=True)
    wjson(os.path.join(root3, "STOPPED.json"), {"t": "2026-11-17T10:00:05Z", "signal": 15, "killed": ["b2"]})
    # b3 as the stop left it in the old code's way: started, then aborted (no row, no ledger entry)
    with open(os.path.join(root3, "POOL_LEDGER.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "start", "run_id": "R23", "arm": ar, "root": ar, "id": "b3", "attempt": 0, "slot": 0,
                            "t": t % 4}) + "\n")
        f.write(json.dumps({"event": "abort", "run_id": "R23", "arm": ar, "root": ar, "id": "b3", "attempt": 0, "slot": 0,
                            "t": t % 5, "why": "stopped"}) + "\n")
    os.makedirs(os.path.join(root3, "boards", "b3"), exist_ok=True)
    pr = getattr(RS, "prepare_resume", None)
    res, why = tried(lambda: pr(root3, cfg3, "the session ended (stand-in)"))
    if why:
        print("note: prepare_resume: %s" % why)
    case("L M02: prepare_resume: in flight", sorted(p["id"] for p in (res or {}).get("partials", [])) if res else None,
         X["prepare_resume: the jobs in flight (b2 started, no end; b3 aborted by stop)"])
    part = [p for p in (res or {}).get("partials", []) if p.get("id") == "b2"]
    moved = bool(part) and not os.path.exists(os.path.join(root3, "boards", "b2")) and not os.path.exists(os.path.join(root3, "judge", "b2")) \
        and any(os.path.exists(os.path.join(d, "x.txt")) for d in part[0].get("to", [])) \
        and os.path.exists(os.path.join(root3, "boards", "b1", "x.txt"))
    case("L M02: prepare_resume: dirs aside", moved, X["prepare_resume: b2's work dir and judge dir moved aside, b1's kept"])
    led3 = rjsonl(os.path.join(root3, "box_done_R23.jsonl"))
    rl = [x for x in led3 if x.get("event") == "resume"]
    case("L M02: prepare_resume: ledger line",
         {"event": rl[-1].get("event"), "cause": rl[-1].get("cause"), "marker": (rl[-1].get("stop") or {}).get("marker"),
          "partials": sorted(p.get("id") for p in rl[-1].get("partials") or []), "has_id": "id" in rl[-1]} if rl else None,
         X["prepare_resume: the ledger's resume line"])
    pe = [x for x in rjsonl(os.path.join(root3, "POOL_LEDGER.jsonl")) if x.get("event") == "resume"]
    case("L M02: prepare_resume: pool ledger event", bool(pe) and bool(rl) and pe[-1].get("partials") == rl[-1].get("partials"),
         X["prepare_resume: the pool ledger's resume event lists the same partials"])
    if os.path.exists(os.path.join(root3, "STOPPED.json")):   # start moves the markers aside before it launches
        os.replace(os.path.join(root3, "STOPPED.json"), os.path.join(root3, "STOPPED.json.prev"))
    started = []

    def run_one(b, run_root, tmpl, threads, timeout, run_record=None):
        started.append(b["id"])
        wd = os.path.join(run_root, "boards", b["id"])
        os.makedirs(wd, exist_ok=True)
        if run_record is not None:
            run_record(cmd="stand-in", argv=["stand-in"], cwd=os.getcwd(), env={}, wd=wd)
        return {"id": b["id"], "unconnected": 0, "kinds": [], "backstop": []}
    saved = getattr(RS, "SAMPLER", None)
    RS.SAMPLER = QUIET
    try:
        rc, _ = run_driver(RS, root3, run_one)
    finally:
        RS.SAMPLER = saved
    case("L M02: the resumed driver's jobs", started, X["the resumed driver starts only the unfinished jobs, in the job order"])
    ev3 = rjsonl(os.path.join(root3, "POOL_LEDGER.jsonl"))
    case("L M02: b2's attempts", [e.get("attempt") for e in ev3 if e.get("event") == "start" and e.get("id") == "b2"],
         X["b2's start attempts after the resume"])
    runs = [e for e in ev3 if e.get("event") == "run"]
    case("L M02: the resumed run event", len(runs) == 2 and runs[-1].get("resume") is True,
         X["the resumed driver's run event says resume"])
    case("L M02: the run event carries code_id", bool(runs) and all(isinstance(e.get("code_id"), dict) and e["code_id"] for e in runs[1:]),
         X["the run event carries code_id"])
    # close and tables on an interrupted plan set
    root4 = os.path.join(w, "m02k")
    wjson(os.path.join(root4, "set.json"), dict(base_cfg(w, root4, q, pcbr, "R24", order=["b1", "b2", "b3"], plan=plan)))
    wjsonl(os.path.join(root4, "box_done_R24.jsonl"), [{"id": "b1", "error": None}])
    wjsonl(os.path.join(root4, "rows.jsonl"), [{"id": "b1", "unconnected": 0, "kinds": []}])
    root5 = os.path.join(w, "m02u")
    wjson(os.path.join(root5, "set.json"), dict(base_cfg(w, root5, q, pcbr, "R25")))
    wjsonl(os.path.join(root5, "box_done_R25.jsonl"), [{"id": "b1", "error": None}])
    wjsonl(os.path.join(root5, "rows.jsonl"), [{"id": "b1", "unconnected": 0, "kinds": []}])
    c4, _ = tried(lambda: RS.cmd_close(types.SimpleNamespace(root=root4, set=None)))
    c5, _ = tried(lambda: RS.cmd_close(types.SimpleNamespace(root=root5, set=None)))
    case("L M02: close", [c4 == 1 and not os.path.exists(os.path.join(root4, "CLOSED.json")),
                          c5 == 0 and os.path.exists(os.path.join(root5, "CLOSED.json"))],
         X["close: a plan set with an unfinished board is refused (rc 1, no CLOSED.json); an unscored set closes (rc 0)"])
    tr, _ = tried(lambda: RS.cmd_tables(types.SimpleNamespace(root=root4, set=None)))
    case("L M02: tables", tr != 0 and not os.path.exists(os.path.join(root4, "TABLE.md")),
         X["tables: an unclosed plan set is refused, no TABLE.md"])
