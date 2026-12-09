"""test_q2read.py (judge repo tools/signoff_retry/q2; R151, Q): the per-board reading's own means (q2drive.ReadPool,
q2drive.py reread, the k rule, the order of what the reading writes) against the checker's findings on R150
(chk_r150/CHECK.md, 027e117..38776e3: 甲1-甲6, 乙1, 乙4, 乙6) and the coordinator's 11-19 05:5x, 06:0x, 06:2x and 06:4x
(the hand-out order slowest first; a read job's own error never a verdict); R152: the checker's delta on a5052df
(甲D1 reread_plan_p, 乙D1 reread_planerror, 丙D1 reread_fixture_keys), each failing on a5052df; R153 (the
coordinator 11-19 09:2x, 09:5x, 10:0x; the director 09:5x, 10:0x: the memory gates count the cgroup's inactive file
pages as available, active_file not; both ways): mem_side, reread_cache, each failing on 1648abd; R154 (the
director 11-19 10:2x, 10:3x; the coordinator 10:4x: BUSY.json q2-busy/2, busy-collect, the mean basis): busy (failing
on aa567ee), busy_same (the max basis as before; with --base-q2, byte-equal to R153's); mem_stop (the R153 checker's
乙E1, 丙E1: failing on aa567ee); R155 (the R154 checker's 甲1, 甲2; the coordinator 11-19 12:1x): busy_top (failing on
d502a65).
Written before the code (fixtures first): each case fails on 14fd112's q2drive.py / q2cmp.py / q2plan.py.

  python -I test_q2read.py --work <new dir> [--q2 <q2 dir of the code under test>] [--case <name> ...]
                           [--base-q2 <q2 dir of the base, for busy_same>] [--git <git> --judge <judge files' folder>]

It builds the comparator fixtures it reads (fixtures/make_fixtures.py --only ...) into <work>/fx and runs each case's
part in a child process of its own (this file, --child; the code under test imported from --q2, default this folder),
so no patch outlives its case. Exit 0 when every case holds. Light: Python only; a case with k > 0 starts its read
workers (spawn), 2 at most; the fake-executor cases start none. The fixtures and the runs are only read; every output
goes under <work>.
"""
import argparse
import collections
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FX = os.path.join(HERE, "fixtures")

PASS3 = "running_at_end"         # 3 boards (B0, B1, B2), one segment, every board PASS, no planted change
PLANTED = "base_pass"            # 1 board, PASS; selftest_kinds' 5 planted changes are read on its runs
VOID1 = "allowance_vanish"       # 1 board, one segment, VOID
# the readings whose dicts had keys in hash-seed order on R150 (the checker's cmp_readings_sorted.out, repro_hashorder)
HASH_CASES = ["allowance", "bd111_vs_shift_parent", "by_design_calls_outcome", "earlier_unit_excused", "failure_row",
              "hms_line_start", "missing_clock_key", "shift_parent", "start_load_unreadable", "u2_real_h37_layers_dup",
              "u2_real_h37_layers_swapped"]


# ======================================================================================================================
# the child: one scenario, the code under test from --q2; prints "RESULT <json>" last

def _child(name, q2, params):
    sys.path.insert(0, q2)
    import q2cmp
    import q2drive
    import q2plan
    return CHILD[name](q2drive, q2cmp, q2plan, params)


class _Fake:
    """fake executors for ReadPool (its _new patched): submit resolves each job by the script, per board and attempt:
    "die" (the worker ends without a result), "idle" (submit raises BrokenProcessPool: the worker died between jobs),
    ["slow", s] (the result after s seconds), else the result at once. Every submit is logged with the jobs in flight"""

    def __init__(self, script):
        self.script = {tuple(k.split("#")): v for k, v in script.items()}
        self.att = collections.Counter()
        self.inflight = {}           # future -> "B#n"
        self.log = []
        self.t0 = time.time()
        self.mem_low = False
        self.submit_while_low = []

    def ex(self):
        fake = self

        class Ex:
            def submit(self, fn, job):
                import concurrent.futures as cf
                from concurrent.futures.process import BrokenProcessPool
                args = job[0]
                bid = args[2]
                fake.att[bid] += 1
                a = fake.att[bid]
                act = fake.script.get((bid, str(a)))
                busy = sorted(lbl for f, lbl in fake.inflight.items() if not f.done())
                fake.log.append({"board": bid, "attempt": a, "t": round(time.time() - fake.t0, 2), "busy": busy,
                                 "act": act})
                if fake.mem_low:
                    fake.submit_while_low.append("%s#%d" % (bid, a))
                if act == "idle":
                    raise BrokenProcessPool("fake: the worker died while idle")
                f = cf.Future()
                fake.inflight[f] = "%s#%d" % (bid, a)
                if act == "die":
                    f.set_exception(BrokenProcessPool("fake: the worker process ended"))
                    if fake.script.get((bid, "low_after_death_%d" % a)):
                        fake.mem_low = True
                        import threading
                        threading.Timer(1.0, lambda: setattr(fake, "mem_low", False)).start()
                elif isinstance(act, list) and act[0] == "slow":
                    import threading
                    threading.Timer(act[1], lambda: f.set_result(("ok", {"board": bid}, {"pid": 0}))).start()
                else:
                    f.set_result(("ok", {"board": bid}, {"pid": 0}))
                return f

            def shutdown(self, wait=True):
                pass
        return Ex()


def ch_pool_sim(q2drive, q2cmp, q2plan, p):
    """a ReadPool with fake executors: map over p["boards"] (read_board jobs), k p["k"]; -> results, deaths, submits"""
    fake = _Fake(p["script"])
    q2drive.ReadPool._new = lambda self: fake.ex()
    if p.get("P"):
        q2drive.machine_now = lambda T: {"cores": 64, "mem_available_bytes": 0 if fake.mem_low else 10 ** 12,
                                         "how": "test_q2read"}
    T = type("T", (), {})()
    T.plan = {"boards": [{"id": b} for b in p["boards"]]}
    T.out = "."
    deaths = []
    kw = {"order": p["order"]} if p.get("order") else {}
    pool = q2drive.ReadPool(T, p["k"], P=p.get("P"), on_death=deaths.append, **kw)
    try:
        res = pool.map([(b, ("read_board", "RUNS", b)) for b in p["boards"]])
        err = None
    except BaseException as e:  # noqa: BLE001
        res, err = None, "%s: %s" % (type(e).__name__, e)
    return {"results": res, "error": err, "deaths": [dict(d) for d in deaths], "submits": fake.log,
            "submit_while_low": fake.submit_while_low}


def ch_reread(q2drive, q2cmp, q2plan, p):
    """q2drive.py reread in this process, with the scenario's patches; -> exit, files, reading summary, REREAD.json"""
    import time as _time
    out = p["out"]
    argv = ["q2drive.py", "reread", "--plan", p["plan"], "--runs", p["runs"], "--out", out,
            "--read-workers", str(p["k"])] + [str(x) for x in p.get("extra") or []]
    os.environ.update(p.get("env") or {})       # the spawned read workers take it too
    if p.get("plan_load_raw"):
        # the plan read as it is (q2plan's own checks skipped: a comparator case made into a plan that is not a fixture
        # fails q2plan's 1.11 rules first; the check under test is reread's own)
        def load_raw(path):
            b = open(path, "rb").read()
            return json.loads(b.decode("utf-8")), hashlib.sha256(b).hexdigest()
        q2plan.load = load_raw
    if p.get("reverse_order"):
        orig_ho = q2drive.hand_out_order
        q2drive.hand_out_order = lambda plan, frozen_roots=(): list(reversed(orig_ho(plan, frozen_roots)))
    if p.get("machine"):
        m = dict(p["machine"])
        calls = {"n": 0}

        def mnow(T):
            calls["n"] += 1
            mem = m["mem"] if calls["n"] <= m.get("high_calls", 10 ** 9) else m["low"]
            return {"cores": m["cores"], "mem_available_bytes": mem, "how": "test_q2read"}
        q2drive.machine_now = mnow
    if p.get("fake_time"):
        class FakeTime:
            off = 0.0

            def __getattr__(self, n):
                return getattr(_time, n)

            def time(self):
                return _time.time() + FakeTime.off

            def sleep(self, s):
                FakeTime.off += s
        q2drive.time = FakeTime()
    if p.get("memgate_in_selftest"):
        st_flag = {"on": False}
        orig_st = q2cmp.selftest

        def st_wrap(*a, **kw):
            st_flag["on"] = True
            try:
                return orig_st(*a, **kw)
            finally:
                st_flag["on"] = False
        q2cmp.selftest = st_wrap
        q2drive.ReadPool._mem_ok = lambda self: not st_flag["on"]
    if p.get("memerror_probe"):
        n_raise = p["memerror_probe"]
        cnt = {"n": 0}
        orig_probe = q2cmp.selftest_probe

        def probe(*a, **kw):
            cnt["n"] += 1
            if cnt["n"] <= n_raise:
                raise MemoryError("test_q2read: a MemoryError in the self-test's probe")
            return orig_probe(*a, **kw)
        q2cmp.selftest_probe = probe
    if p.get("die_second_pass"):
        orig_map = q2drive.ReadPool.map

        def map_wrap(self, calls):
            if any(a[0] == "read_board" and len(a) > 5 and a[5] and (os.sep + "second" + os.sep) in a[5]
                   for _, a in calls):
                raise q2drive.ReadWorkerDied("test_q2read: (simulated) a read worker died on 3 attempts in the second "
                                             "pass")
            return orig_map(self, calls)
        q2drive.ReadPool.map = map_wrap
    rc = q2drive.main(argv)
    have = {n: os.path.exists(os.path.join(out, n)) for n in ("READING.json", "DECISION.json", "VERDICT.md",
                                                              "FIRST_READING.json", "STOP.json")}
    R = json.load(open(os.path.join(out, "READING.json"), encoding="utf-8")) if have["READING.json"] else None
    RR = json.load(open(os.path.join(out, "REREAD.json"), encoding="utf-8")) \
        if os.path.exists(os.path.join(out, "REREAD.json")) else None
    stop = json.load(open(os.path.join(out, "STOP.json"), encoding="utf-8")).get("stop") if have["STOP.json"] else None
    return {"exit": rc, "files": have, "stop": stop, "rereread": RR,
            "test": {x: (R or {}).get("test", {}).get(x) for x in ("verdict", "fixture_verdict")} if R else None,
            "selftest": {x: ((R or {}).get("test", {}).get("selftest") or {}).get(x) for x in ("ok", "why")} if R else None}


def ch_idle_real(q2drive, q2cmp, q2plan, p):
    """a real ReadPool (k 1): one selftest_probe, its worker ended while idle (by its own pid), then the next map"""
    import signal
    plan = json.load(open(p["plan"], encoding="utf-8"))
    os.makedirs(p["out"])
    T = q2drive.RereadT(plan, p["out"])
    deaths = []
    pool = q2drive.ReadPool(T, 1, on_death=deaths.append, code_dir=os.path.join(p["out"], "code"))
    bid = plan["boards"][0]["id"]
    try:
        pool.map([(bid, ("selftest_probe", p["runs"], bid, False))])
        pid = pool.stats[("selftest_probe", bid)][0]["pid"]
        os.kill(pid, signal.SIGTERM)          # our own worker, by its pid (Windows: TerminateProcess)
        time.sleep(3)
        try:
            r = pool.map([(bid, ("selftest_probe", p["runs"], bid, False))])
            err = None
        except BaseException as e:  # noqa: BLE001
            r, err = None, "%s: %s" % (type(e).__name__, e)
    finally:
        try:
            pool.close()
        except Exception:  # noqa: BLE001
            pass
    return {"killed": pid, "result_ok": bool(r and r[0] and r[0].get("board") == bid), "error": err,
            "deaths": [dict(d) for d in deaths]}


def ch_cache(q2drive, q2cmp, q2plan, p):
    """a ReadPool at k p["k"] reading every board of the case (read_board jobs, one pass) from a copy of its runs, each
    run kept first (q2drive.keep_run into <out>/store, as the driver keeps its runs: UNITS_CACHE holds a kept run's
    units only, q2cmp.units_key): -> each job's record"""
    import threading
    plan, psha = q2plan.load(p["plan"])
    os.makedirs(p["out"])
    runs = os.path.join(p["out"], "runs")
    shutil.copytree(p["runs"], runs)
    KT = type("KT", (), {})()
    KT.out, KT.store_lock = p["out"], threading.Lock()
    kept = 0
    for root, dirs, fs in os.walk(runs):
        dirs.sort()
        if "RUN.json" in fs:
            q2drive.keep_run(KT, root, "test_q2read", remove=True)
            kept += 1
            dirs[:] = []
    T = q2drive.RereadT(plan, p["out"])
    pool = q2drive.ReadPool(T, p["k"], code_dir=os.path.join(p["out"], "code"))
    rd = os.path.join(p["out"], "read")
    os.makedirs(rd)
    try:
        calls = [(b["id"], ("read_board", runs, b["id"], None, None, os.path.join(rd, b["id"] + ".json"), False))
                 for b in plan["boards"]]
        pool.map(calls)
    finally:
        pool.close()
    return {"stats": {"%s %s" % k: v for k, v in pool.stats.items()}, "own_pid": os.getpid(), "kept": kept}


def ch_hash(q2drive, q2cmp, q2plan, p):
    """each case read with q2cmp.read (board_reader: a ReadPool of k p["k"], or none), p["rounds"] times: -> per case
    the sha256 of READING as jdump writes it (json, indent 1, ensure_ascii off) and of DECISION.json's bytes"""
    out = {}
    st = {"ok": True, "why": "test_q2read: the comparator's cases"}
    for c in p["cases"]:
        cdir = os.path.join(p["fx"], c)
        plan, psha = q2plan.load(os.path.join(cdir, "plan.json"))
        hs = []
        for i in range(p["rounds"]):
            rd = os.path.join(p["out"], "%s_r%d" % (c, i))
            pool = q2drive.ReadPool(q2drive.RereadT(plan, p["out"]), p["k"]) if p["k"] else None
            try:
                R = q2cmp.read(plan, os.path.join(cdir, "runs"), selftest=st, plan_sha=psha,
                               board_reader=pool.read_boards if pool else None, read_dir=rd)
            finally:
                if pool:
                    pool.close()
            rb = (json.dumps(R, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
            db = q2cmp.decision_bytes(q2cmp.decision(R, plan))
            hs.append([hashlib.sha256(rb).hexdigest()[:16], hashlib.sha256(db).hexdigest()[:16]])
        out[c] = hs
    return {"hashes": out}


def ch_plan(q2drive, q2cmp, q2plan, p):
    """q2plan.validate on a plan with p["driver"] as its driver keys: -> refused or not, and why"""
    plan = json.load(open(p["plan"], encoding="utf-8"))
    if p.get("drop_driver"):
        plan.pop("driver", None)
    if "driver" in p:
        plan["driver"] = dict(plan.get("driver") or {}, **p["driver"])
    try:
        q2plan.validate(plan)
        return {"refused": None}
    except q2plan.PlanError as e:
        return {"refused": str(e)}


def ch_read_start(q2drive, q2cmp, q2plan, p):
    """R151's read_start, the k rule as a reading starts: the machine reads low for the first p["low_s"] seconds of
    a faked clock; -> the record's items, or the stop"""
    import time as _time

    class FakeTime:
        off = 0.0

        def __getattr__(self, n):
            return getattr(_time, n)

        def time(self):
            return _time.time() + FakeTime.off

        def sleep(self, s):
            FakeTime.off += s
    q2drive.time = FakeTime()
    t0 = q2drive.time.time()
    q2drive.machine_now = lambda T: {"cores": 64, "mem_available_bytes": (
        10 ** 9 if q2drive.time.time() - t0 < p["low_s"] else 10 ** 12), "how": "test_q2read"}
    T = type("T", (), {})()
    T.plan = {"boards": []}
    rec = {"reading_starts": []}
    writes = []
    if not hasattr(q2drive, "read_start"):
        return {"error": "q2drive has no read_start (R151)"}
    try:
        q2drive.read_start(T, 2, 1000, rec, "second", write=lambda: writes.append(len(rec["reading_starts"])))
        err = None
    except BaseException as e:  # noqa: BLE001
        err = "%s: %s" % (type(e).__name__, e)
    return {"items": rec["reading_starts"], "writes": writes, "error": err,
            "is_read_stop": bool(err and err.startswith("ReadStop"))}


def ch_hand_out(q2drive, q2cmp, q2plan, p):
    """q2drive.hand_out_order on a plan made here: boards U, W, Z, V, X, Y (that order); segment S1 (KiCad, arms new and
    new2), S2 (no KiCad, arm new), S3 skipped; each board's .kicad_pcb input a file of a chosen size (W's at its path
    missing, its frozen copy under the frozen root; U's nowhere); Z struck from S1 (line a only, not a target)"""
    d = p["out"]
    os.makedirs(os.path.join(d, "frozen", "S1", "W"))
    sizes = {"Z": 400, "V": 100, "X": 100, "Y": 300}
    for b, n in sizes.items():
        with open(os.path.join(d, b + ".kicad_pcb"), "wb") as f:
            f.write(b"x" * n)
        with open(os.path.join(d, b + ".kicad_pro"), "wb") as f:
            f.write(b"x" * 9999)                # not a .kicad_pcb: not counted
    with open(os.path.join(d, "frozen", "S1", "W", "pcb"), "wb") as f:
        f.write(b"x" * 50)
    ids = ["U", "W", "Z", "V", "X", "Y"]

    def inputs():
        return [{"board": b, "name": "pcb", "path": os.path.join(d, b + ".kicad_pcb"), "sha256": "0" * 64,
                 "to": "in/%s.kicad_pcb" % b} for b in ids] + [
            {"board": b, "name": "pro", "path": os.path.join(d, b + ".kicad_pro"), "sha256": "0" * 64,
             "to": "in/%s.kicad_pro" % b} for b in ids]
    plan = {"boards": [{"id": b, "lines": ["a"] if b == "Z" else ["a", "b"], "target": False} for b in ids],
            "segments": [{"name": "S1", "kicad": True, "inputs": inputs()},
                         {"name": "S2", "kicad": False, "inputs": inputs()},
                         {"name": "S3", "kicad": True, "skip": {"why": "test"}, "inputs": inputs()}],
            "arms": [{"name": "old"}, {"name": "new"}, {"name": "new2", "segments": ["S1"]}],
            "struck": [{"board": "Z", "segment": "S1", "by": "test"}]}
    return {"order": q2drive.hand_out_order(plan, [os.path.join(d, "frozen")])}


# R153: the box's memory files as R5's readings had them (diag_1117_A's GATE.json: cgroup memory.max 1034310123520,
# memory.current 187571097600; MemAvailable 1032878000 kB at the a5052df idle check). Inactive-heavy: 150e9 of that
# memory.current is inactive file pages (R5's snapshots: 164-165e9 of 180-181e9); anon-heavy: the same memory.current
# made of anon, 0.6e9 inactive
_MEMINFO = "MemTotal:       1100000000 kB\nMemFree:         900000000 kB\nMemAvailable:   1032878000 kB\n"
MEM_TEXTS = {"meminfo": _MEMINFO, "memory.max": "1034310123520\n", "memory.current": "187571097600\n",
             "memory.stat": "anon 9000000000\nfile 178000000000\nkernel 600000000\nactive_file 28000000000\n"
                            "inactive_file 150000000000\nslab 400000000\n"}
MEM_TEXTS_ANON = dict(MEM_TEXTS, **{"memory.stat": "anon 159000000000\nfile 28571097600\nkernel 600000000\n"
                                                   "active_file 27971097600\ninactive_file 600000000\nslab 400000000\n"})
MEM_R100 = 846739025920         # min(MemAvailable 1057667072000, 1034310123520 - 187571097600): R100's measure
MEM_NEW = 996739025920          # R153: min(MemAvailable, 1034310123520 - (187571097600 - 150000000000))
MEM_ANON = 847339025920         # R153 on the anon-heavy texts: 1034310123520 - (187571097600 - 600000000)
# the run phase on the PC's scale (parallel_gate's 26 GB cap): memory.max 40e9, memory.current 30e9; inactive-heavy
# 25e9 of it inactive (figure 35e9), anon-heavy 0.5e9 (figure 10.5e9)
PAR_TEXTS = {"meminfo": "MemAvailable:   97656250 kB\n", "memory.max": "40000000000\n", "memory.current": "30000000000\n",
             "memory.stat": "anon 4000000000\nfile 26000000000\nactive_file 1000000000\ninactive_file 25000000000\n"}
PAR_TEXTS_ANON = dict(PAR_TEXTS, **{"memory.stat": "anon 29000000000\nfile 1000000000\nactive_file 500000000\n"
                                                   "inactive_file 500000000\n"})


def ch_mem_side(q2drive, q2cmp, q2plan, p):
    """R153: mem_parts_from on the box's texts and its edges; machine_now's POSIX path on stand-in files (q2drive's
    open patched, IS_WIN off), both ways; on fixture machines {cores, memory_files}, inactive-heavy and anon-heavy:
    read_gate (the k rule as a test starts), read_start (as the driver's reading starts: its item, written before any
    stop), ReadPool's hand-out check and parallel_gate (the run phase, N 2); the fixture keys' checks"""
    import io
    import time as _time
    out = {}
    have = hasattr(q2drive, "mem_parts_from") and hasattr(q2drive, "read_mem_now")
    if not have:
        out["missing"] = "q2drive has no mem_parts_from / read_mem_now (R153)"
    else:
        f = q2drive.mem_parts_from
        out["box"] = f(MEM_TEXTS)
        out["anon"] = f(MEM_TEXTS_ANON)
        out["no_limit"] = f(dict(MEM_TEXTS, **{"memory.max": "max\n"}))
        out["no_inactive"] = f(dict(MEM_TEXTS, **{"memory.stat": "anon 1\nactive_file 2\n"}))
        out["no_meminfo"] = f(dict(MEM_TEXTS, meminfo=None))
    win = q2drive.IS_WIN
    for nm, TX in (("posix", MEM_TEXTS), ("posix_anon", MEM_TEXTS_ANON)):
        files = {"/proc/meminfo": TX["meminfo"], "/sys/fs/cgroup/memory.max": TX["memory.max"],
                 "/sys/fs/cgroup/memory.current": TX["memory.current"], "/sys/fs/cgroup/memory.stat": TX["memory.stat"],
                 "/sys/fs/cgroup/cpu.max": "9216000 100000\n"}

        def fopen(path, *a, files=files, **kw):
            if path in files:
                return io.StringIO(files[path])
            raise FileNotFoundError(path)
        q2drive.open, q2drive.IS_WIN = fopen, False
        T = type("T", (), {})()
        T.plan = {"boards": []}
        try:
            m = q2drive.machine_now(T)
            out[nm] = {"mem_available_bytes": m["mem_available_bytes"], "how": m["how"],
                       "figure": (m.get("mem_parts") or {}).get("figure")}
        finally:
            del q2drive.open
            q2drive.IS_WIN = win
    if not have:
        return out
    P8 = 72762229760

    def tplan(texts, **drv):
        t = type("T", (), {})()
        t.plan = {"fixture": True, "boards": [], "segments": [], "arms": [],
                  "driver": dict({"fixture_machine": {"cores": 92, "memory_files": texts}}, **drv)}
        t.out = "."
        return t
    TI, TA = tplan(MEM_TEXTS), tplan(MEM_TEXTS_ANON)
    for nm, t in (("gate_inactive", TI), ("gate_anon", TA)):
        try:
            rec = q2drive.read_gate(t, 8, P8)
            out[nm] = {"ok": True, "k": rec["k"], "mem": rec["mem_available_bytes"], "parts": rec.get("mem_parts"),
                       "keys": list(rec)}
        except q2drive.Stop as e:
            out[nm] = {"ok": False, "stop": str(e)}

    class FakeTime:
        off = 0.0

        def __getattr__(self, n):
            return getattr(_time, n)

        def time(self):
            return _time.time() + FakeTime.off

        def sleep(self, s):
            FakeTime.off += s
    q2drive.time = FakeTime()
    for nm, t in (("start_inactive", TI), ("start_anon", TA)):
        rec, writes = {"reading_starts": []}, []
        try:
            q2drive.read_start(t, 8, P8, rec, "first", write=lambda rec=rec: writes.append(
                json.loads(json.dumps(rec["reading_starts"]))))
            err = None
        except BaseException as e:  # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
        out[nm] = {"items": rec["reading_starts"], "written": writes, "error": err}
    q2drive.ReadPool._new = lambda self: None
    out["handout_inactive"] = q2drive.ReadPool(TI, 2, P=570 * 10 ** 9)._mem_ok()
    out["handout_anon"] = q2drive.ReadPool(TA, 2, P=570 * 10 ** 9)._mem_ok()
    # the run phase: parallel_gate, N 2 x 6e9 peak per run (12e9) against 0.7 x the figure; one busy core per run (a
    # measured BUSY.json stood in); on the PC's terms (PLATFORM pc, a fixture plan)
    q2drive.PLATFORM = "pc"
    q2drive.busy_measured = lambda pa, **kw: {"busy_cores_per_run": 1, "path": "stand-in"}
    par = {"n": 2, "peak_run_bytes": 6 * 10 ** 9, "peak_from": "test_q2read"}
    for nm, texts in (("par_inactive", PAR_TEXTS), ("par_anon", PAR_TEXTS_ANON)):
        t = tplan(texts, parallel=par)
        t.workers = {"n": 0, "read_k": 0}
        try:
            rec = q2drive.parallel_gate(t)
            out[nm] = {"ok": True, "n_most": rec["n_most"], "mem": rec["mem_available_bytes"],
                       "parts": rec.get("mem_parts")}
        except q2drive.Stop as e:
            out[nm] = {"ok": False, "stop": str(e)}
    FM = {"cores": 92, "memory_files": MEM_TEXTS}
    bad = {"cores": 92, "memory_files": {k_: v_ for k_, v_ in MEM_TEXTS.items() if k_ != "memory.stat"}}
    both = {"cores": 92, "mem_available_bytes": MEM_R100, "memory_files": MEM_TEXTS}
    rfe = q2drive.reread_fixture_errors
    out["fx_errors"] = {n_: rfe({"fixture": True, "driver": {"fixture_machine": v}})
                        for n_, v in (("good", FM), ("bad", bad), ("both", both))}

    def vd(fm):
        try:
            q2drive.validate_driver({"fixture": True, "platform": "pc", "boards": [], "segments": [], "arms": [],
                                     "driver": {"fixture_machine": fm}})
            return ""
        except q2drive.Stop as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            return "EXCEPTION %r" % (e,)
    vg, vb = vd(FM), vd(bad)
    out["validate_driver"] = {"good": "fixture_machine" in vg or "EXCEPTION" in vg,
                              "bad": q2drive.FIXTURE_MEMORY_FILES_ERR in vb}
    out["validate_driver_text"] = {"good": vg[:600], "bad": vb[:600]}
    return out


# R154: per-window busy records of a few runs (5 s windows, the last one short), as BusyMeter.stop writes them
def _busy(lst, walls):
    pk = round(max(lst), 3)
    return {"window_s": 5, "peak_cores": pk, "peak_ceil": max(1, int(-(-pk // 1))), "windows": len(lst), "list": lst,
            "walls_s": walls, "how": "test_q2read", "errors": []}


BUSY_RUNS = collections.OrderedDict([   # (segment, board, sub, name): busy record; a traced run is made beside them
    (("routing", "B1", "runs", "new_1"), _busy([1.0, 1.6, 1.0, 18.4, 1.0], [5.01, 5.01, 5.01, 5.02, 4.0])),
    (("routing", "B1", "runs", "old_1"), _busy([1.0, 1.0, 1.4, 31.8, 2.0], [5.01, 5.01, 5.01, 5.02, 2.5])),
    (("routing", "B1", "spacers", "spacer_1"), _busy([1.0, 0.9, 1.1], [5.01, 5.01, 1.2])),
    (("routing", "B2", "runs", "old_1"), _busy([2.0, 2.2, 1.9, 9.3, 1.0], [5.01, 5.01, 5.01, 5.01, 5.0]))])
BUSY_SW = {"n_across_boards": "RULES_GAPS 11-18 09:23", "busy_per_segment": "RULES_GAPS 11-18 09:23",
           "post_off_inline": "RULES_GAPS 11-18 09:23"}
LOAD_CELL = {"name": "n4mix", "n": 4, "source": "test_q2read"}


def _busy_gate(q2drive, entry, n_rt):
    """parallel_gate on a fixture plan (the PC's terms, the three switches ON, 92 cores, 1e12 bytes, W 2, k 0): routing
    (time_limited) at N n_rt with the busy_by_segment entry, prime at N 1 -> {ok, rec} or {ok False, stop}"""
    t = type("T", (), {})()
    t.plan = {"fixture": True, "platform": "pc", "boards": [], "arms": [],
              "segments": [{"name": "routing", "time_limited": True}, {"name": "prime", "time_limited": False}],
              "driver": {"fixture_machine": {"cores": 92, "mem_available_bytes": 10 ** 12}, "switches": dict(BUSY_SW),
                         "parallel": {"n": 1, "peak_run_bytes": 6 * 10 ** 9, "peak_from": "test_q2read",
                                      "n_by_segment": {"routing": n_rt}, "busy_by_segment": {"routing": entry}}}}
    t.workers, t.out = {"n": 2, "read_k": 0}, "."
    try:
        return {"ok": True, "rec": json.loads(json.dumps(q2drive.parallel_gate(t)))}
    except q2drive.Stop as x:
        return {"ok": False, "stop": str(x)}


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def ch_busy(q2drive, q2cmp, q2plan, p):
    """R154: a driver output's runs folder made here (RUN.json in place, or kept through KEEP.json into the store as the
    driver keeps its runs (keep_run), a spacer, a traced run beside them): the driver's writer (busy_add after each run,
    busy_doc at the end) against busy-collect over the folder; the entries q2-busy/1 had; busy_measured and
    parallel_gate on the collected file and on a q2-busy/1 file, basis max and mean; the plan check of the mean basis
    (busy_basis_errors, validate_driver)"""
    import threading
    out = {}
    if not hasattr(q2drive, "busy_doc") or not hasattr(q2drive, "cmd_busy_collect"):
        return {"missing": "q2drive has no busy_doc / busy-collect (R154)"}
    q2drive.PLATFORM = "pc"
    o = p["out"]
    os.makedirs(o)
    KT = type("KT", (), {})()
    KT.out, KT.store_lock = o, threading.Lock()
    psha = "ab" * 32
    driver_runs, kept = {}, []
    for i, ((seg, bid, sub, name), busy) in enumerate(BUSY_RUNS.items()):
        d = os.path.join(o, "runs", seg, bid, sub, name)
        os.makedirs(os.path.join(d, "wd"))
        with open(os.path.join(d, "wd", "out.txt"), "w") as f:
            f.write("run %s\n" % name)
        q2drive.jdump(os.path.join(d, "RUN.json"), {"board": bid, "segment": seg, "platform": "pc", "plan_sha256": psha,
                                                     "busy": busy})
        if i % 2:                       # kept as the driver keeps a run: its files only in the store, read via KEEP.json
            q2drive.keep_run(KT, d, "test_q2read", remove=True)
            if not os.path.exists(os.path.join(d, "RUN.json")) and os.path.exists(os.path.join(d, "KEEP.json")):
                kept.append("%s/%s/%s" % (seg, bid, name))
        q2drive.busy_add(driver_runs, seg, bid, name, busy)        # what run_one does after each run
    out["kept"] = kept
    td = os.path.join(o, "runs", "routing", "B1", "traced", "hunk_0")
    os.makedirs(td)
    q2drive.jdump(os.path.join(td, "RUN.json"), {"board": "B1", "segment": "routing", "platform": "pc",
                                                  "plan_sha256": psha, "busy": _busy([40.0], [5.0])})
    drv = os.path.join(o, "BUSY_driver.json")
    q2drive.jdump(drv, q2drive.busy_doc(driver_runs, "pc", psha, "T"))     # what the driver writes at its end
    col = os.path.join(o, "BUSY_collected.json")
    out["collect_rc"] = q2drive.main(["q2drive.py", "busy-collect", "--runs", os.path.join(o, "runs"), "--out", col])
    A = json.load(open(drv, encoding="utf-8"))
    B = json.load(open(col, encoding="utf-8")) if out["collect_rc"] == 0 else None
    out["equal_but_t"] = bool(B) and {k: v for k, v in A.items() if k != "t"} == {k: v for k, v in B.items() if k != "t"}
    v1runs = {k: {kk: r[kk] for kk in ("peak_cores", "peak_ceil", "windows")} for k, r in sorted(driver_runs.items())}
    if B:
        B2 = collections.OrderedDict((k, "T" if k == "t" else v) for k, v in B.items())
        out["bytes_equal_t_set"] = (json.dumps(B2, indent=1, ensure_ascii=False) + "\n").encode("utf-8") == \
            open(drv, "rb").read()
        out["format"], out["runs"], out["max_ceil"] = B["format"], sorted(B["runs"]), B["max_ceil"]
        out["v1_entries_equal"] = {k: {kk: r[kk] for kk in ("peak_cores", "peak_ceil", "windows")}
                                   for k, r in B["runs"].items()} == v1runs
    out["max_ceil_v1"] = max(v["peak_ceil"] for v in v1runs.values())
    out["collect_again_rc"] = q2drive.main(["q2drive.py", "busy-collect", "--runs", os.path.join(o, "runs"), "--out", col])
    out["collect_none_rc"] = q2drive.main(["q2drive.py", "busy-collect", "--runs", os.path.join(o, "no_runs"),
                                           "--out", os.path.join(o, "BUSY_none.json")])
    f1 = os.path.join(o, "BUSY_v1.json")         # the same runs as the driver wrote them before R154
    q2drive.jdump(f1, {"format": "q2-busy/1", "platform": "pc", "window_s": 5, "runs": v1runs,
                       "max_ceil": out["max_ceil_v1"], "plan_sha256": psha, "t": "T", "how": "q2-busy/1"})
    if not B:
        return out

    def ent(path, bc, **kw):
        return dict({"busy_cores_per_run": bc, "busy_from": {"path": path, "sha256": _sha(path)}}, **kw)

    import inspect      # R155: a busy_by_segment entry is read with entry=True (parallel_gate's per-segment call)
    ekw = {"entry": True} if "entry" in inspect.signature(q2drive.busy_measured).parameters else {}

    def bm(e):
        try:
            r = q2drive.busy_measured(e, **ekw)
            return {"ok": True, "rec": {k: v for k, v in r.items() if k != "path"}}
        except q2drive.Stop as x:
            return {"ok": False, "stop": str(x)}
    mean, top, per, pooled = q2drive.busy_mean(B["runs"])
    out["mean"], out["mean_run"], out["per"], out["pooled"] = round(mean, 4), top, per, pooled
    need = max(1, int(-(-mean // 1)))
    out["need"] = need
    out["mean_below"] = bm(ent(col, need - 1, basis="mean", load_cell=LOAD_CELL))
    out["mean_at"] = bm(ent(col, need, basis="mean", load_cell=LOAD_CELL))
    out["mean_v1"] = bm(ent(f1, need, basis="mean", load_cell=LOAD_CELL))
    out["max_v1"] = bm(ent(f1, out["max_ceil_v1"]))
    out["max_v1_below"] = bm(ent(f1, out["max_ceil_v1"] - 1))
    out["max_v2"] = bm(ent(col, out["max_ceil_v1"]))
    out["max_v2_below"] = bm(ent(col, need))
    out["gate_mean"] = _busy_gate(q2drive, ent(col, need, basis="mean", load_cell=LOAD_CELL), 4)
    out["gate_mean_below"] = _busy_gate(q2drive, ent(col, need - 1, basis="mean", load_cell=LOAD_CELL), 4)
    out["gate_max_n4"] = _busy_gate(q2drive, ent(col, out["max_ceil_v1"]), 4)
    # the plan check of the mean basis
    zero = {"path": col, "sha256": "0" * 64}

    def pl(seg_tl=True, n_rt=4, entry=None, segname="routing"):
        e = entry if entry is not None else {"busy_cores_per_run": 2, "busy_from": zero, "basis": "mean",
                                             "load_cell": LOAD_CELL}
        return {"fixture": True, "platform": "pc", "boards": [], "arms": [],
                "segments": [{"name": "routing", "time_limited": seg_tl}, {"name": "prime", "time_limited": False}],
                "driver": {"switches": dict(BUSY_SW),
                           "parallel": {"n": 1, "peak_run_bytes": 6 * 10 ** 9, "peak_from": "test_q2read",
                                        "n_by_segment": {"routing": n_rt}, "busy_by_segment": {segname: e}}}}
    out["plan"], out["validate_driver"] = {}, {}
    for nm, plan in (("ok", pl()), ("not_time_limited", pl(seg_tl=False)), ("n_above_cell", pl(n_rt=8)),
                     ("no_cell", pl(entry={"busy_cores_per_run": 2, "busy_from": zero, "basis": "mean"})),
                     ("bad_basis", pl(entry={"busy_cores_per_run": 2, "busy_from": zero, "basis": "median",
                                             "load_cell": LOAD_CELL})),
                     ("cell_with_max", pl(entry={"busy_cores_per_run": 32, "busy_from": zero, "load_cell": LOAD_CELL})),
                     ("max_plain", pl(entry={"busy_cores_per_run": 32, "busy_from": zero})),
                     ("mean_on_prime", pl(segname="prime"))):
        pa = plan["driver"]["parallel"]
        out["plan"][nm] = q2drive.busy_basis_errors(plan, pa, pa["busy_by_segment"])
        try:
            q2drive.validate_driver(plan)
            out["validate_driver"][nm] = ""
        except q2drive.Stop as x:
            out["validate_driver"][nm] = str(x)
        except Exception as x:  # noqa: BLE001
            out["validate_driver"][nm] = "EXCEPTION %r" % (x,)
    return out


def ch_busy_same(q2drive, q2cmp, q2plan, p):
    """R154, the max basis unchanged: on a q2-busy/1 BUSY.json, busy_measured at and below its max_ceil, parallel_gate's
    record (GATE.json parallel) with a max-basis busy_by_segment entry (routing N 2 x 32 + W 2 within 90) and below
    it, and validate_driver's text for the same plan; the paths written <f1>, to compare the code under test with a
    base (R153) byte for byte"""
    q2drive.PLATFORM = "pc"
    o = p["out"]
    os.makedirs(o)
    f1 = os.path.join(o, "BUSY_v1.json")
    q2drive.jdump(f1, {"format": "q2-busy/1", "platform": "pc", "window_s": 5,
                       "runs": {"routing/B1/old_1": {"peak_cores": 31.8, "peak_ceil": 32, "windows": 5},
                                "routing/B2/old_1": {"peak_cores": 9.3, "peak_ceil": 10, "windows": 5}},
                       "max_ceil": 32, "plan_sha256": "ab" * 32, "t": "T", "how": "q2-busy/1"})
    sha = _sha(f1)
    esc = json.dumps(f1)[1:-1]

    def strip(x):
        return json.loads(json.dumps(x).replace(esc, "<f1>"))
    res = collections.OrderedDict()
    for nm, bc in (("at", 32), ("below", 31)):
        try:
            res[nm] = strip(q2drive.busy_measured({"busy_cores_per_run": bc, "busy_from": {"path": f1, "sha256": sha}}))
        except q2drive.Stop as x:
            res[nm] = strip("STOP " + str(x))
    for nm, bc in (("gate", 32), ("gate_below", 31)):
        res[nm] = strip(_busy_gate(q2drive, {"busy_cores_per_run": bc, "busy_from": {"path": f1, "sha256": sha}}, 2))
    plan = {"fixture": True, "platform": "pc", "boards": [], "arms": [],
            "segments": [{"name": "routing", "time_limited": True}, {"name": "prime", "time_limited": False}],
            "driver": {"switches": dict(BUSY_SW),
                       "parallel": {"n": 1, "peak_run_bytes": 6 * 10 ** 9, "peak_from": "test_q2read",
                                    "n_by_segment": {"routing": 2},
                                    "busy_by_segment": {"routing": {"busy_cores_per_run": 32,
                                                                    "busy_from": {"path": f1, "sha256": sha}}}}}}
    try:
        q2drive.validate_driver(plan)
        res["validate_driver"] = ""
    except q2drive.Stop as x:
        res["validate_driver"] = strip(str(x))
    except Exception as x:  # noqa: BLE001
        res["validate_driver"] = strip("EXCEPTION %r" % (x,))
    return res


def ch_mem_stop(q2drive, q2cmp, q2plan, p):
    """R154 (the R153 checker's 乙E1, 丙E1; the coordinator 11-19 10:5x): mem_parts_from with inactive_file above
    memory.current (clamped to it) and below 0 (clamped to 0); machine_now's POSIX reads in order (memory.stat before
    memory.current); the start-of-test memory stops' record (the Stop's memory, what STOP.json keeps): read_gate's k
    rule at k 8 on the anon-heavy texts, parallel_gate's 0.7 x the available memory at N 2 x 6e9 on the PC's scale
    (anon-heavy refused with it; inactive-heavy passes), and a CPU-only refusal with none"""
    import io
    out = {}
    if not hasattr(q2drive, "mem_stop_record"):
        return {"missing": "q2drive has no mem_stop_record (R154)"}
    f = q2drive.mem_parts_from
    out["over"] = f(dict(MEM_TEXTS, **{"memory.stat": "anon 1\ninactive_file 200000000000\n"}))
    out["neg"] = f(dict(MEM_TEXTS, **{"memory.stat": "anon 1\ninactive_file -5\n"}))
    order = []
    files = {"/proc/meminfo": MEM_TEXTS["meminfo"], "/sys/fs/cgroup/memory.max": MEM_TEXTS["memory.max"],
             "/sys/fs/cgroup/memory.current": MEM_TEXTS["memory.current"],
             "/sys/fs/cgroup/memory.stat": MEM_TEXTS["memory.stat"], "/sys/fs/cgroup/cpu.max": "max 100000\n"}

    def fopen(path, *a, **kw):
        order.append(path)
        if path in files:
            return io.StringIO(files[path])
        raise FileNotFoundError(path)
    win = q2drive.IS_WIN
    q2drive.open, q2drive.IS_WIN = fopen, False
    T = type("T", (), {})()
    T.plan = {"boards": []}
    try:
        out["posix_figure"] = q2drive.machine_now(T)["mem_available_bytes"]
    finally:
        del q2drive.open
        q2drive.IS_WIN = win
    out["order"] = [x.rsplit("/", 1)[-1] for x in order]

    def tplan(texts, cores=92, **drv):
        t = type("T", (), {})()
        t.plan = {"fixture": True, "boards": [], "segments": [], "arms": [],
                  "driver": dict({"fixture_machine": {"cores": cores, "memory_files": texts}}, **drv)}
        t.out, t.workers = ".", {"n": 0, "read_k": 0}
        return t
    for nm, call in (("read_gate_anon", lambda: q2drive.read_gate(tplan(MEM_TEXTS_ANON), 8, 72762229760)),
                     ("read_gate_inactive", lambda: q2drive.read_gate(tplan(MEM_TEXTS), 8, 72762229760))):
        try:
            call()
            out[nm] = {"stop": None}
        except q2drive.Stop as e:
            out[nm] = {"stop": str(e), "memory": getattr(e, "memory", None)}
    q2drive.PLATFORM = "pc"
    q2drive.busy_measured = lambda pa, **kw: {"busy_cores_per_run": 2, "path": "stand-in"}
    par = {"n": 2, "peak_run_bytes": 6 * 10 ** 9, "peak_from": "test_q2read"}
    for nm, t in (("par_anon", tplan(PAR_TEXTS_ANON, parallel=par)), ("par_inactive", tplan(PAR_TEXTS, parallel=par)),
                  ("par_cpu", tplan(PAR_TEXTS, cores=4, parallel=par))):
        try:
            q2drive.parallel_gate(t)
            out[nm] = {"stop": None}
        except q2drive.Stop as e:
            out[nm] = {"stop": str(e), "memory": getattr(e, "memory", None)}
    return out


def ch_busy_top(q2drive, q2cmp, q2plan, p):
    """R155 (the R154 checker's 甲1, 甲2; its repro_busy.py A / B and repro_busy_plan.py): basis and load_cell on the top
    level of driver.parallel, refused by the plan check (validate_driver: a one-segment fixture plan as repro A, and a
    plan with the switches ON, a valid mean-basis routing entry and a top-level mean basis as repro_busy_plan) and by
    busy_measured / parallel_gate (repro A: prime not time_limited, N 4, busy 3, a q2-busy/2 file whose largest peak is
    32 and run mean 1.88); the max basis at the top level as before. The ceiling on the unrounded mean (repro B: one
    run, list [2.0, 2.0006], walls_s [5.0, 0.25], mean 2.0000286: busy 2 refused, 3 accepted)"""
    if not hasattr(q2drive, "TOP_BASIS_ERR"):
        return {"missing": "q2drive has no TOP_BASIS_ERR (R155)"}
    q2drive.PLATFORM = "pc"
    o = p["out"]
    os.makedirs(o)

    def wb(path, runs):
        br = {}
        for (seg, bid, name), r in runs.items():
            q2drive.busy_add(br, seg, bid, name, r)
        q2drive.jdump(path, q2drive.busy_doc(br, "pc", "ab" * 32, "T"))
        return {"path": path, "sha256": _sha(path)}

    def gate(pa):
        t = type("T", (), {})()
        t.plan = {"fixture": True, "platform": "pc", "boards": [], "arms": [],
                  "segments": [{"name": "prime", "time_limited": False}],
                  "driver": {"fixture_machine": {"cores": 16, "mem_available_bytes": 10 ** 12}, "parallel": pa}}
        t.workers, t.out = {"n": 0, "read_k": 0}, "."
        try:
            r = q2drive.parallel_gate(t)
            return {"ok": True, "n_most": r["n_most"], "busy_from": r.get("busy_from")}
        except q2drive.Stop as e:
            return {"ok": False, "stop": str(e)}

    def vd(plan):
        try:
            q2drive.validate_driver(plan)
            return ""
        except q2drive.Stop as e:
            return str(e)
        except Exception as e:  # noqa: BLE001
            return "EXCEPTION %r" % (e,)

    def bm(e, **kw):
        try:
            r = q2drive.busy_measured(e, **kw)
            return {"ok": True, "rec": {k: v for k, v in r.items() if k not in ("path", "mean_how")}}
        except q2drive.Stop as x:
            return {"ok": False, "stop": str(x)}
    out = {"err": q2drive.TOP_BASIS_ERR}
    bf = wb(os.path.join(o, "BUSY_A.json"), {("prime", "B1", "new_1"): _busy([1.5] * 79 + [31.8], [5.0] * 80)})
    base = {"n": 4, "peak_run_bytes": 10 ** 9, "peak_from": "test_q2read", "busy_from": bf, "busy_cores_per_run": 3}
    one = lambda pa: {"fixture": True, "platform": "pc", "boards": [], "arms": [],       # noqa: E731
                      "segments": [{"name": "prime", "time_limited": False}], "driver": {"parallel": pa}}
    for nm, pa in (("mean", dict(base, basis="mean")), ("cell", dict(base, load_cell=LOAD_CELL)),
                   ("max", dict(base))):
        out["gate_" + nm] = gate(pa)
        out["vd_" + nm] = vd(one(pa))
        out["bm_" + nm] = bm(pa)
    # repro_busy_plan's shape: the switches ON, routing (time_limited) at N 8 with a valid mean-basis entry, and a
    # top-level busy_from / busy_cores_per_run / basis mean (no load_cell) beside it
    ent = {"busy_cores_per_run": 2, "busy_from": bf, "basis": "mean", "load_cell": dict(LOAD_CELL, name="n8mix", n=8)}
    full = {"fixture": True, "platform": "pc", "boards": [], "arms": [],
            "segments": [{"name": "routing", "time_limited": True}, {"name": "prime", "time_limited": False}],
            "driver": {"switches": dict(BUSY_SW),
                       "parallel": {"n": 1, "peak_run_bytes": 6 * 10 ** 9, "peak_from": "test_q2read",
                                    "n_by_segment": {"routing": 8}, "busy_by_segment": {"routing": ent}}}}
    out["vd_full_ok"] = vd(full)
    full2 = json.loads(json.dumps(full))
    full2["driver"]["parallel"].update(busy_from=bf, busy_cores_per_run=2, basis="mean")
    out["vd_full_top"] = vd(full2)
    out["bbe_full_top"] = q2drive.busy_basis_errors(full2, full2["driver"]["parallel"],
                                                    full2["driver"]["parallel"]["busy_by_segment"])
    # 甲2: the ceiling on the unrounded mean
    bfb = wb(os.path.join(o, "BUSY_B.json"), {("routing", "B1", "new_1"): _busy([2.0, 2.0006], [5.0, 0.25])})
    eb = {"busy_from": bfb, "basis": "mean", "load_cell": LOAD_CELL}
    out["B2"] = bm(dict(eb, busy_cores_per_run=2), entry=True)
    out["B3"] = bm(dict(eb, busy_cores_per_run=3), entry=True)
    out["B_mean"] = q2drive.busy_mean(json.load(open(bfb["path"], encoding="utf-8"))["runs"])[0]
    return out


CHILD = {"pool_sim": ch_pool_sim, "reread": ch_reread, "idle_real": ch_idle_real, "cache": ch_cache, "hash": ch_hash,
         "plan": ch_plan, "read_start": ch_read_start, "hand_out": ch_hand_out, "mem_side": ch_mem_side,
         "busy": ch_busy, "busy_same": ch_busy_same, "mem_stop": ch_mem_stop, "busy_top": ch_busy_top}


# ======================================================================================================================
# the parent

class Ctx:
    def __init__(self, work, q2, base=None):
        self.work, self.q2, self.fx = work, q2, os.path.join(work, "fx")
        self.base = base             # --base-q2: the base code (R154's busy_same: R153's) for a byte compare
        self.n = 0

    def child(self, name, params, timeout=1800, q2=None):
        self.n += 1
        pf = os.path.join(self.work, "params", "%03d_%s.json" % (self.n, name))
        os.makedirs(os.path.dirname(pf), exist_ok=True)
        with open(pf, "w", encoding="utf-8") as f:
            json.dump(params, f, indent=1)
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
        p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--child", name, "--q2", q2 or self.q2,
                            "--params", pf], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=env)
        with open(pf[:-5] + ".log", "w", encoding="utf-8") as f:
            f.write(p.stdout + "\n---- stderr\n" + p.stderr)
        last = [ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")]
        if not last:
            raise RuntimeError("child %s gave no RESULT (rc %s): %s" % (name, p.returncode, (p.stderr or p.stdout)[-1500:]))
        return json.loads(last[-1][7:])

    def case_copy(self, case, name):
        """a copy of a fixture case (plan.json, runs/) to change beside the runs: <work>/cases/<name>"""
        dst = os.path.join(self.work, "cases", name)
        shutil.copytree(os.path.join(self.fx, case), dst)
        return dst

    def out(self, name):
        return os.path.join(self.work, "outs", name)


def _two_alone_ok(r, msgs, boards):
    if r["error"]:
        msgs.append("map raised %s" % r["error"])
    if r["results"] is None or any(x is None for x in r["results"]) or \
            [x.get("board") for x in r["results"] or []] != boards:
        msgs.append("map's results %s: want one for every board, in order %s" % (r["results"], boards))
    for s in r["submits"]:
        if s["attempt"] == 3 and s["busy"]:
            msgs.append("%s's attempt 3 was handed out with %s in flight (not alone)" % (s["board"], s["busy"]))
    a3 = [s for s in r["submits"] if s["attempt"] == 3]
    for s in r["submits"]:
        lbl = [x for x in s["busy"] if x.endswith("#3")]
        if lbl:
            msgs.append("%s#%d was handed out while %s (alone) was in flight" % (s["board"], s["attempt"], lbl))
    return a3


def c_pool_two_alone(C):
    """甲2: k 2, boards A and B each die on attempts 1 and 2 (both in flight together): both are read on a third,
    alone, attempt and map returns a result for each (R150: `alone` held one job, B3 overwrote A3, A came back None)"""
    r = C.child("pool_sim", {"k": 2, "boards": ["A", "B"],
                             "script": {"A#1": "die", "A#2": "die", "B#1": "die", "B#2": "die"}})
    msgs = []
    a3 = _two_alone_ok(r, msgs, ["A", "B"])
    if sorted(s["board"] for s in a3) != ["A", "B"]:
        msgs.append("third attempts handed out: %s; want A and B" % [(s["board"], s["attempt"]) for s in a3])
    want = [("A", 1, "re-read"), ("B", 1, "re-read"), ("A", 2, "re-read alone"), ("B", 2, "re-read alone")]
    have = sorted((d["board"], d["attempt"], d["next"]) for d in r["deaths"])
    if have != sorted(want):
        msgs.append("deaths %s, want %s" % (have, want))
    return msgs


def c_pool_alone_alone(C):
    """甲3: k 2, boards A-D; A dies twice, its third attempt takes 6 s (more than map's 5 s wait): nothing else is
    handed out while it is in flight (R150: D started beside it after 5 s)"""
    r = C.child("pool_sim", {"k": 2, "boards": ["A", "B", "C", "D"],
                             "script": {"A#1": "die", "A#2": "die", "A#3": ["slow", 6.0], "B#1": ["slow", 0.5]}})
    msgs = []
    _two_alone_ok(r, msgs, ["A", "B", "C", "D"])
    return msgs


def c_pool_alone_mem(C):
    """甲3: the third attempt passes the memory gate as any job: k 2, P 1, A dies twice; for 1 s after A's second
    death the machine reads 0 bytes available; A3 is not handed out in that time (R150: handed out with no gate)"""
    r = C.child("pool_sim", {"k": 2, "boards": ["A", "B"], "P": 1,
                             "script": {"A#1": "die", "A#2": "die", "A#low_after_death_2": True}})
    msgs = []
    _two_alone_ok(r, msgs, ["A", "B"])
    if r["submit_while_low"]:
        msgs.append("handed out while the memory gate was shut: %s" % r["submit_while_low"])
    return msgs


def c_pool_idle_death(C):
    """乙4: k 1, boards A and B; the worker is found dead when B's job is handed to it (it died between jobs): a death
    of B's attempt, recorded, the worker replaced and B read again (R150: BrokenProcessPool out of map, no record)"""
    r = C.child("pool_sim", {"k": 1, "boards": ["A", "B"], "script": {"B#1": "idle"}})
    msgs = []
    _two_alone_ok(r, msgs, ["A", "B"])
    d = [(x["board"], x["attempt"], x["next"]) for x in r["deaths"]]
    if d != [("B", 1, "re-read")] or "idle" not in (r["deaths"][0]["why"] if r["deaths"] else ""):
        msgs.append("deaths %s (why %s): want one, B attempt 1, re-read, naming the idle death" % (
            d, [x["why"] for x in r["deaths"]]))
    return msgs


def c_pool_first_free(C):
    """the coordinator 06:2x: a job goes to the first free worker: k 2, boards A (slow, 3 s), B, C: C is handed out
    while A is still in flight (R150: board i on worker i mod k, so C waited for A on worker 0)"""
    r = C.child("pool_sim", {"k": 2, "boards": ["A", "B", "C"], "script": {"A#1": ["slow", 3.0]}})
    msgs = []
    _two_alone_ok(r, msgs, ["A", "B", "C"])
    c = [s for s in r["submits"] if s["board"] == "C"]
    if not c or "A#1" not in c[0]["busy"]:
        msgs.append("C handed out at %s with %s in flight: want before A ended" % (
            c[0]["t"] if c else None, c[0]["busy"] if c else None))
    return msgs


def c_pool_slowest_first(C):
    """the coordinator 06:4x: with k > 0 the jobs are handed out in the order given (slowest first), the results in
    the calls' order: k 1, calls A, B, C, order C, A (B not named: after the named ones): handed out C, A, B; results
    A, B, C. At k 0 (the driver's own process) the calls' order"""
    msgs = []
    r = C.child("pool_sim", {"k": 1, "boards": ["A", "B", "C"], "order": ["C", "A"], "script": {}})
    _two_alone_ok(r, msgs, ["A", "B", "C"])
    if [s["board"] for s in r["submits"]] != ["C", "A", "B"]:
        msgs.append("k 1: handed out %s, want C, A, B" % [s["board"] for s in r["submits"]])
    return msgs


def c_hand_out_order(C):
    """the coordinator 06:4x: q2drive.hand_out_order, the board's source .kicad_pcb bytes x its planned runs (2.1.1's
    first set per segment it runs in), descending, ties in the plan's order (ch_hand_out's plan): Y 300 x 21, V and X
    100 x 21 (V first in the plan), Z 400 x 5 (struck from S1), W 50 x 21 (its frozen copy), U null (no file): 0"""
    r = C.child("hand_out", {"out": C.out("hand_out")})
    have = [(x["board"], x["pcb_bytes"], x["planned_runs"], x["key"]) for x in r.get("order") or []]
    want = [("Y", 300, 21, 6300), ("V", 100, 21, 2100), ("X", 100, 21, 2100), ("Z", 400, 5, 2000), ("W", 50, 21, 1050),
            ("U", None, 21, 0)]
    return [] if have == want else ["order %s, want %s" % (have, want)]


def c_reread_hand_out(C):
    """the coordinator 06:2x / 06:4x: GATE's record of the hand-out order (REREAD.json read_gate.hand_out at reread),
    and a hand-out order other than the plan's (k 2 < 3 boards; the order reversed) gives READING.json, DECISION.json
    and VERDICT.md byte-equal to k 0's"""
    msgs = []
    cdir = os.path.join(C.fx, PASS3)
    a = _reread(C, "ho_k0", cdir, 0)
    b = _reread(C, "ho_k2_rev", cdir, 2, extra=["--read-board-peak-bytes", "1000"], machine=BIG, reverse_order=True)
    ho = ((b.get("rereread") or {}).get("read_gate") or {}).get("hand_out") or {}
    if [x.get("board") for x in ho.get("boards") or []] != ["B2", "B1", "B0"] or not ho.get("how"):
        msgs.append("k 2: read_gate.hand_out %s, want how and boards B2, B1, B0" % json.dumps(ho)[:300])
    if a["exit"] != b["exit"] or not a["files"]["READING.json"]:
        msgs.append("exits %s / %s, files %s: want equal, with READING.json" % (a["exit"], b["exit"], a["files"]))
    for n in ("READING.json", "DECISION.json", "VERDICT.md"):
        pa, pb = os.path.join(C.out("ho_k0"), n), os.path.join(C.out("ho_k2_rev"), n)
        if not (os.path.exists(pa) and os.path.exists(pb)) or open(pa, "rb").read() != open(pb, "rb").read():
            msgs.append("%s differs between k 0 and k 2 handed out B2, B1, B0" % n)
    return msgs


def c_job_error(C):
    """the coordinator 06:4x: a read job's own error (the test hook Q2DRIVE_TEST_READ_ERROR) is never a verdict, at k 0
    and k 2: in the self-test (R150: 'the self-test did not run', VOID, exit 11) and in the reading: the test ends
    (exit 3, STOP.json naming the hook) with none of READING.json, DECISION.json, VERDICT.md, FIRST_READING.json"""
    msgs = []
    for job in ("selftest_probe", "read_board"):
        for k in (0, 2):
            kw = {"extra": ["--read-board-peak-bytes", "1000"], "machine": BIG} if k else {}
            r = _reread(C, "err_%s_k%d" % (job, k), _planted(C), k, env={"Q2DRIVE_TEST_READ_ERROR": job + ":B1"}, **kw)
            if r["exit"] != 3 or any(r["files"][n] for n in ("READING.json", "DECISION.json", "VERDICT.md",
                                                              "FIRST_READING.json")) \
                    or "Q2DRIVE_TEST_READ_ERROR" not in (r["stop"] or ""):
                msgs.append("%s error at k %d: exit %s, files %s, stop %r: want exit 3, none of the four, the hook "
                            "named" % (job, k, r["exit"], r["files"], (r["stop"] or "")[:200]))
    return msgs


def _case_from(C, src, name, plan_patch=None):
    """a copy of a case folder (plan.json, runs/) under <work>/cases/<name>, its plan changed by plan_patch(plan)"""
    d = os.path.join(C.work, "cases", name)
    shutil.copytree(src, d)
    if plan_patch:
        pp = os.path.join(d, "plan.json")
        os.chmod(pp, 0o666)
        pl = json.load(open(pp, encoding="utf-8"))
        plan_patch(pl)
        with open(pp, "w", encoding="utf-8") as f:
            json.dump(pl, f, indent=1)
    return d


def _driver(**kv):
    def patch(pl):
        pl["driver"] = dict(pl.get("driver") or {}, **kv)
    return patch


NO_VERDICT = ("READING.json", "DECISION.json", "VERDICT.md", "FIRST_READING.json")


def c_reread_plan_p(C):
    """R152 (the checker's 甲D1 on a5052df; its repro_reread_noP.py on a comparator case): reread takes P from the
    plan when --read-board-peak-bytes is absent: the plan's P 1e15 with k 1 and no flag stops by the k rule (exit 2,
    no reading; a5052df read on with no k rule); a flag below the plan's P is refused (exit 2); the plan's P 1000 with
    no flag is the record's board_peak_bytes, a flag of 2000 takes over; k 1 with no P from either source: exit 2"""
    msgs = []
    big = _case_from(C, _planted(C), "plan_p_1e15", _driver(read_board_peak_bytes=10 ** 15, read_workers=1))
    r = _reread(C, "plan_p_noflag", big, 1, machine=BIG)
    if r["exit"] != 2 or any(r["files"][n] for n in NO_VERDICT) or "k rule" not in (r["stop"] or ""):
        msgs.append("plan P 1e15, k 1, no flag: exit %s, files %s, stop %r: want exit 2 by the k rule, no reading" % (
            r["exit"], r["files"], (r["stop"] or "")[:200]))
    r = _reread(C, "plan_p_lowflag", big, 1, machine=BIG, extra=["--read-board-peak-bytes", "1000"])
    if r["exit"] != 2 or "below the plan" not in (r["stop"] or ""):
        msgs.append("plan P 1e15, flag 1000: exit %s, stop %r: want exit 2, the flag below the plan's P" % (
            r["exit"], (r["stop"] or "")[:200]))
    small = _case_from(C, _planted(C), "plan_p_1000", _driver(read_board_peak_bytes=1000, read_workers=1))
    for nm, extra, want in (("plan_p_1000", [], 1000), ("plan_p_flag2000", ["--read-board-peak-bytes", "2000"], 2000)):
        r = _reread(C, nm, small, 1, machine=BIG, extra=extra)
        got = ((r.get("rereread") or {}).get("read_gate") or {}).get("board_peak_bytes")
        if r["exit"] != 10 or got != want:
            msgs.append("%s: exit %s, read_gate board_peak_bytes %r, stop %r: want exit 10 and %d" % (
                nm, r["exit"], got, (r["stop"] or "")[:200], want))
    r = _reread(C, "plan_p_none", _planted(C), 1, machine=BIG)
    if r["exit"] != 2 or "no P" not in (r["stop"] or ""):
        msgs.append("k 1, no P in the plan and no flag: exit %s, stop %r: want exit 2, no P" % (
            r["exit"], (r["stop"] or "")[:200]))
    return msgs


def c_reread_planerror(C):
    """R152 (the checker's 乙D1 on a5052df; its repro_planerror.py on a comparator case): a read job's PlanError (one
    stored run recorded on another platform: bind_runs) ends the reread with exit 2 at k 0 and at k 1 (a5052df: exit 3
    at k > 0), with none of READING, DECISION, VERDICT, FIRST_READING"""
    d = os.path.join(C.work, "cases", "planerror")
    if not os.path.isdir(d):
        d = _case_from(C, _planted(C), "planerror")
        pl = json.load(open(os.path.join(d, "plan.json"), encoding="utf-8"))
        seg, bid = pl["segments"][0]["name"], pl["boards"][0]["id"]
        rd = os.path.join(d, "runs", seg, bid, "runs")
        rp = os.path.join(rd, sorted(n for n in os.listdir(rd) if os.path.isfile(os.path.join(rd, n, "RUN.json")))[0],
                          "RUN.json")
        os.chmod(rp, 0o666)
        info = json.load(open(rp, encoding="utf-8"))
        info["platform"] = "box" if pl.get("platform") != "box" else "pc"
        with open(rp, "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1)
    msgs = []
    for k in (0, 1):
        kw = {"extra": ["--read-board-peak-bytes", "1000"], "machine": BIG} if k else {}
        r = _reread(C, "planerror_k%d" % k, d, k, **kw)
        if r["exit"] != 2 or any(r["files"][n] for n in NO_VERDICT) or "platform" not in (r["stop"] or ""):
            msgs.append("a run on another platform, k %d: exit %s, files %s, stop %r: want exit 2 naming the platform, "
                        "no reading" % (k, r["exit"], r["files"], (r["stop"] or "")[:240]))
    return msgs


def c_reread_fixture_keys(C):
    """R152 (the checker's 丙D1 on a5052df): reread refuses driver.fixture_machine and driver.fixture_max_starts in a
    plan that is not a fixture (validate_driver's rule; a5052df honoured fixture_machine in the k rule and
    fixture_max_starts in the A1 check), exit 2 naming the key. The plan is read as it is (q2plan's own checks of a plan
    that is not a fixture refuse the comparator case first)"""
    msgs = []
    for key, val in (("fixture_machine", {"cores": 64, "mem_available_bytes": 10 ** 12}), ("fixture_max_starts", 4)):
        def patch(pl, key=key, val=val):
            pl.pop("fixture", None)
            pl["driver"] = dict(pl.get("driver") or {}, **{key: val})
        d = _case_from(C, os.path.join(C.fx, PASS3), "nofx_" + key, patch)
        r = _reread(C, "nofx_" + key, d, 0, plan_load_raw=True)
        if r["exit"] != 2 or key not in (r["stop"] or "") or any(r["files"][n] for n in NO_VERDICT):
            msgs.append("driver.%s in a plan that is not a fixture: exit %s, stop %r: want exit 2 naming it" % (
                key, r["exit"], (r["stop"] or "")[:240]))
    # the same key in the fixture plan: read as before (exit 11: no planted change, the self-test reads None)
    d = _case_from(C, os.path.join(C.fx, PASS3), "fx_fixture_machine",
                   _driver(fixture_machine={"cores": 64, "mem_available_bytes": 10 ** 12}))
    r = _reread(C, "fx_fixture_machine", d, 0)
    if r["exit"] != 11:
        msgs.append("driver.fixture_machine in the fixture plan: exit %s, stop %r: want 11" % (
            r["exit"], (r["stop"] or "")[:240]))
    return msgs


def c_mem_side(C):
    """R153 (the coordinator 11-19 09:2x, 09:5x, 10:0x; the director 09:5x, 10:0x): every memory gate takes R153's
    measure, the least of MemAvailable and memory.max less (memory.current less memory.stat's inactive_file); active_file
    is not counted. The parser on the box's texts (996.7e9; R100's measure 846.7e9) and the same memory.current made of
    anon (847.3e9), and its edges ("max", no inactive_file, no meminfo); machine_now's POSIX path on stand-in files both
    ways, its how naming the parts. Both ways on fixture machines {cores, memory_files}: read_gate at k 8, P 72762229760
    (need 941.9e9): inactive-heavy reads on with k 8 and mem_parts, anon-heavy stops by the k rule; read_start, as the
    driver's reading starts: inactive-heavy at once, its item with mem_parts written; anon-heavy waits its 600 s (a
    faked clock) and stops (ReadStop) with its item and mem_parts written first; the hand-out check at 1.5 x 570e9:
    passes / holds; parallel_gate (the run phase) at N 2 x 6e9 against 0.7 x the figure, on the PC's scale: inactive-heavy
    (35e9) the runs start at N 2 with mem_parts in the record, anon-heavy (10.5e9) refused before any run. The fixture
    keys: {cores, memory_files} accepted, a file missing or both forms at once refused"""
    r = C.child("mem_side", {})
    msgs = []
    if r.get("missing"):
        return [r["missing"]]
    want = {"MemAvailable": 1032878000 * 1024, "memory.max": 1034310123520, "memory.current": 187571097600,
            "inactive_file": 150000000000, "figure": MEM_NEW, "figure_r100": MEM_R100}
    if r["box"] != want:
        msgs.append("inactive-heavy texts: %s, want %s" % (r["box"], want))
    if (r["anon"]["figure"], r["anon"]["figure_r100"]) != (MEM_ANON, MEM_R100):
        msgs.append("anon-heavy texts: %s, want figure %d" % (r["anon"], MEM_ANON))
    if (r["no_limit"]["figure"], r["no_limit"]["figure_r100"]) != (1032878000 * 1024,) * 2:
        msgs.append("memory.max 'max': %s, want both MemAvailable" % r["no_limit"])
    if r["no_inactive"]["figure"] != MEM_R100 or r["no_inactive"]["inactive_file"] is not None:
        msgs.append("no inactive_file: %s, want R100's %d" % (r["no_inactive"], MEM_R100))
    if (r["no_meminfo"]["figure"], r["no_meminfo"]["figure_r100"]) != (MEM_NEW, MEM_R100):
        msgs.append("no meminfo: %s, want the cgroup terms %d / %d" % (r["no_meminfo"], MEM_NEW, MEM_R100))
    for nm, fig, inact in (("posix", MEM_NEW, 150000000000), ("posix_anon", MEM_ANON, 600000000)):
        px = r[nm]
        if px["mem_available_bytes"] != fig or px["figure"] != fig or not px["how"].endswith(
                "cgroup cpu.max 9216000/100000; MemAvailable; cgroup memory.max 1034310123520 less (memory.current "
                "187571097600 less memory.stat inactive_file %d) (R153)" % inact):
            msgs.append("machine_now POSIX (%s): %s, want %d and the parts in its how" % (nm, px, fig))
    gi, ga = r["gate_inactive"], r["gate_anon"]
    if not gi["ok"] or gi["k"] != 8 or gi["mem"] != MEM_NEW or (gi.get("parts") or {}).get("figure") != MEM_NEW \
            or gi["keys"][-1] != "mem_parts":
        msgs.append("read_gate inactive-heavy: %s, want k 8 reading on at %d with mem_parts" % (json.dumps(gi)[:400],
                                                                                                MEM_NEW))
    if ga["ok"] or "k rule" not in ga.get("stop", "") or str(MEM_ANON) not in ga.get("stop", ""):
        msgs.append("read_gate anon-heavy: %s, want the k rule's stop at %d" % (json.dumps(ga)[:300], MEM_ANON))
    for nm, fig, err in (("start_inactive", MEM_NEW, False), ("start_anon", MEM_ANON, True)):
        s = r[nm]
        it = s["items"]
        ok = len(it) == 1 and it[0]["mem_available_bytes"] == fig and \
            (it[0].get("mem_parts") or {}).get("figure") == fig and \
            (it[0].get("mem_parts") or {}).get("memory.current") == 187571097600 and \
            "inactive_file" in (it[0].get("mem_parts") or {}) and "MemAvailable" in (it[0].get("mem_parts") or {}) \
            and "memory.max" in (it[0].get("mem_parts") or {}) and len(s["written"]) == 1 and \
            s["written"][0] == it and (bool(s["error"]) == err) and \
            (not err or (s["error"].startswith("ReadStop") and it[0]["waited_s"] >= 600)) and \
            (err or it[0]["waited_s"] <= 1)
        if not ok:
            msgs.append("read_start %s: %s, want one item at %d with mem_parts, written%s" % (
                nm, json.dumps(s)[:500], fig, ", then ReadStop after 600 s" if err else ", no wait"))
    if (r["handout_inactive"], r["handout_anon"]) != (True, False):
        msgs.append("hand-out check at 1.5 P 855e9: %s inactive-heavy, %s anon-heavy: want True, False" % (
            r["handout_inactive"], r["handout_anon"]))
    pi, pn = r["par_inactive"], r["par_anon"]
    if not pi["ok"] or pi["n_most"] != 2 or pi["mem"] != 35 * 10 ** 9 or \
            (pi.get("parts") or {}).get("inactive_file") != 25 * 10 ** 9:
        msgs.append("parallel_gate inactive-heavy: %s, want N 2 at 35e9 with mem_parts" % json.dumps(pi)[:400])
    if pn["ok"] or "0.7 x the available memory" not in pn.get("stop", ""):
        msgs.append("parallel_gate anon-heavy: %s, want refused by 0.7 x the available memory (10.5e9)" % (
            json.dumps(pn)[:400]))
    fe = r["fx_errors"]
    if fe["good"] or len(fe["bad"]) != 1 or "memory_files" not in fe["bad"][0] or len(fe["both"]) != 1:
        msgs.append("reread_fixture_errors: %s, want none for {cores, memory_files}, one each for a file missing and "
                    "for both forms" % fe)
    if r["validate_driver"] != {"good": False, "bad": True}:
        msgs.append("validate_driver on memory_files: %s, want accepted / refused" % r["validate_driver"])
    return msgs


def c_reread_cache(C):
    """R153 end to end at reread, both ways (comparator case running_at_end; k 1, P 570e9: need 64 GiB + 855e9 =
    923.7e9, the hand-out check 855e9). Fixture machine {cores 64, memory_files}: inactive-heavy (996.7e9; R100's
    measure 846.7e9 would stop): the reading goes on (exit 11), REREAD.json's read_gate and every reading_starts item keep
    mem_parts, and READING.json, DECISION.json, VERDICT.md and FIRST_READING.json (here none) are byte-equal to k 0's on
    the same plan and runs; anon-heavy (847.3e9, the same memory.current made of anon): exit 2 by the k rule, none of
    READING, DECISION, VERDICT, FIRST_READING"""
    msgs = []
    P = ["--read-board-peak-bytes", str(570 * 10 ** 9)]
    d = _case_from(C, os.path.join(C.fx, PASS3), "cache_inactive",
                   _driver(fixture_machine={"cores": 64, "memory_files": MEM_TEXTS}))
    a = _reread(C, "cache_inactive_k1", d, 1, extra=P)
    rg = (a.get("rereread") or {}).get("read_gate") or {}
    st = rg.get("reading_starts") or []
    if a["exit"] != 11 or rg.get("k") != 1 or rg.get("mem_available_bytes") != MEM_NEW or \
            (rg.get("mem_parts") or {}).get("inactive_file") != 150000000000 or not st or \
            not all((x.get("mem_parts") or {}).get("figure") == MEM_NEW for x in st):
        msgs.append("inactive-heavy, k 1: exit %s, read_gate k %s mem %s, parts %s, starts %s, stop %r: want exit 11, "
                    "k 1 at %d with the parts" % (a["exit"], rg.get("k"), rg.get("mem_available_bytes"),
                                                  rg.get("mem_parts"), json.dumps(st)[:300], (a["stop"] or "")[:200],
                                                  MEM_NEW))
    b = _reread(C, "cache_inactive_k0", d, 0)
    for n in ("READING.json", "DECISION.json", "VERDICT.md", "FIRST_READING.json"):
        pa, pb = os.path.join(C.out("cache_inactive_k1"), n), os.path.join(C.out("cache_inactive_k0"), n)
        ea, eb = os.path.exists(pa), os.path.exists(pb)
        if ea != eb or (ea and open(pa, "rb").read() != open(pb, "rb").read()) or \
                (not ea and n != "FIRST_READING.json"):
            msgs.append("%s differs between k 1 (inactive-heavy) and k 0 (present %s / %s)" % (n, ea, eb))
    d0 = _case_from(C, os.path.join(C.fx, PASS3), "cache_anon",
                    _driver(fixture_machine={"cores": 64, "memory_files": MEM_TEXTS_ANON}))
    c = _reread(C, "cache_anon_k1", d0, 1, extra=P)
    if c["exit"] != 2 or "k rule" not in (c["stop"] or "") or str(MEM_ANON) not in (c["stop"] or "") or \
            any(c["files"][n] for n in NO_VERDICT):
        msgs.append("anon-heavy (%d), k 1: exit %s, files %s, stop %r: want exit 2 by the k rule, no reading" % (
            MEM_ANON, c["exit"], c["files"], (c["stop"] or "")[:200]))
    return msgs


def c_idle_real(C):
    """乙4 with a real worker: k 1, one selftest_probe, the worker ended while idle (our own pid), the next map reads
    the board again in a fresh worker, one death recorded (R150: BrokenProcessPool, deaths 0; the checker's repro)"""
    cdir = os.path.join(C.fx, PASS3)
    r = C.child("idle_real", {"plan": os.path.join(cdir, "plan.json"), "runs": os.path.join(cdir, "runs"),
                              "out": C.out("idle_real")})
    msgs = []
    if r["error"] or not r["result_ok"]:
        msgs.append("map after the idle death: %s" % (r["error"] or "no result for the board"))
    if len(r["deaths"]) != 1 or "idle" not in r["deaths"][0]["why"]:
        msgs.append("deaths %s: want one naming the idle death" % r["deaths"])
    return msgs


def _reread(C, name, case_dir, k, **kw):
    p = {"plan": os.path.join(case_dir, "plan.json"), "runs": os.path.join(case_dir, "runs"), "out": C.out(name), "k": k}
    p.update(kw)
    return C.child("reread", p)


BIG = {"cores": 64, "mem": 10 ** 12, "low": 10 ** 12}


def _planted(C):
    """PLANTED's runs with selftest_kinds' 5 planted changes in the plan (the self-test ok: a reread exits 10 on the
    fixture PASS; a plan that plants nothing reads the self-test None, so VOID, exit 11): <work>/cases/planted"""
    d = os.path.join(C.work, "cases", "planted")
    if not os.path.isdir(d):
        exp = json.load(open(os.path.join(FX, "EXPECTED.json"), encoding="utf-8"))["selftest_kinds"]
        d = C.case_copy(PLANTED, "planted")
        pl = json.load(open(os.path.join(d, "plan.json"), encoding="utf-8"))
        pl["planted"] = exp["selftest"]["planted"]
        with open(os.path.join(d, "plan.json"), "w", encoding="utf-8") as f:
            json.dump(pl, f, indent=1)
    return d


def c_selftest_memgate(C):
    """甲1: reread k 2, P 1: ReadPool's memory gate shut for 600 s during the self-test (a faked clock): the stop
    stays a stop, exit 2, STOP.json, no reading (R150: 'the self-test did not run' -> the fixture verdict VOID)"""
    r = _reread(C, "memgate", _planted(C), 2, extra=["--read-board-peak-bytes", "1"], machine=BIG,
                fake_time=True, memgate_in_selftest=True)
    msgs = []
    if r["exit"] != 2 or not r["files"]["STOP.json"] or r["files"]["READING.json"]:
        msgs.append("exit %s, files %s, selftest %s: want exit 2, STOP.json, no READING.json" % (
            r["exit"], r["files"], r["selftest"]))
    elif "memory" not in (r["stop"] or ""):
        msgs.append("STOP.json %r: want the memory gate named" % r["stop"])
    return msgs


def c_selftest_memoryerror_k0(C):
    """甲1: at k 0 a MemoryError in a self-test job is a death as at k > 0: once, the job is read again (one death
    recorded, the self-test ok, exit as the plain reread); on every attempt, exit 2 with no reading (R150: caught as
    'the self-test did not run' -> VOID)"""
    msgs = []
    plain = _reread(C, "me_plain", _planted(C), 0)
    once = _reread(C, "me_once", _planted(C), 0, memerror_probe=1)
    if plain["exit"] != 10:
        msgs.append("plain reread k 0: exit %s, want 10 (the fixture PASS)" % plain["exit"])
    rr = (once.get("rereread") or {}).get("rereads") or []
    if once["exit"] != plain["exit"] or (once["selftest"] or {}).get("ok") is not True \
            or len(rr) != 1 or "MemoryError" not in rr[0].get("why", ""):
        msgs.append("one MemoryError: exit %s, selftest %s, rereads %s: want exit %s, the self-test ok, one death "
                    "naming the MemoryError" % (once["exit"], once["selftest"], rr, plain["exit"]))
    always = _reread(C, "me_always", _planted(C), 0, memerror_probe=99)
    if always["exit"] != 2 or always["files"]["READING.json"] or "3 attempts" not in (always["stop"] or ""):
        msgs.append("a MemoryError every time: exit %s, files %s, stop %r: want exit 2, no READING.json, 'died on 3 "
                    "attempts'" % (always["exit"], always["files"], always["stop"]))
    return msgs


def c_reread_a1_signs(C):
    """甲4: the A1 signs are read with or without an extension record: STOP.json, FIRST_READING.json, a READING.json of
    a stopped extension beside the runs, or VOID boards with no record (the plan without driver.fixture_max_starts):
    exit 2 naming A1; with fixture_max_starts the VOID board reads (exit 11). R150: read as a full reading"""
    msgs = []
    for nm, fname, body in (("a1_stop", "STOP.json", {"stop": "test_q2read: the driver stopped", "t": "-"}),
                            ("a1_first", "FIRST_READING.json", {"test": {"verdict": None}}),
                            ("a1_reading", "READING.json", {"test": {"verdict": "FAIL"},
                                                            "extension": {"stopped": "test_q2read: stopped"}})):
        d = C.case_copy(PASS3, nm)
        with open(os.path.join(d, fname), "w", encoding="utf-8") as f:
            json.dump(body, f)
        r = _reread(C, nm, d, 0)
        if r["exit"] != 2 or r["files"]["READING.json"] or "A1" not in (r["stop"] or ""):
            msgs.append("%s beside the runs: exit %s, stop %r: want exit 2 naming A1, no reading" % (
                fname, r["exit"], r["stop"]))
    r = _reread(C, "a1_void", os.path.join(C.fx, VOID1), 0)
    if r["exit"] != 2 or r["files"]["READING.json"] or "A1" not in (r["stop"] or ""):
        msgs.append("VOID board, no extension record: exit %s, stop %r: want exit 2 naming A1" % (r["exit"], r["stop"]))
    d = C.case_copy(VOID1, "a1_void_capped")
    pl = json.load(open(os.path.join(d, "plan.json"), encoding="utf-8"))
    pl["driver"] = dict(pl.get("driver") or {}, fixture_max_starts=4)
    with open(os.path.join(d, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(pl, f, indent=1)
    r = _reread(C, "a1_void_capped", d, 0)
    if r["exit"] != 11:
        msgs.append("VOID board under driver.fixture_max_starts: exit %s (stop %r), want 11" % (r["exit"], r["stop"]))
    return msgs


def _ext_output(C, name):
    """VOID1's runs with a 2.4.2 extension record on its one board (after the last start, nothing queued): a stored
    2.4.2 output both passes read the same runs of"""
    d = C.case_copy(VOID1, name)
    pl = json.load(open(os.path.join(d, "plan.json"), encoding="utf-8"))
    seg = pl["segments"][0]
    bid = pl["boards"][0]["id"]
    bdir = os.path.join(d, "runs", seg["name"], bid)
    starts = []
    for n in os.listdir(os.path.join(bdir, "runs")):
        try:
            starts.append(int(json.load(open(os.path.join(bdir, "runs", n, "RUN.json"), encoding="utf-8"))["start"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    sp = os.path.join(bdir, "STATE.json")
    st = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    inc = 10 if seg.get("kicad") else 2
    need = {"old": inc + (10 if seg.get("kicad") else 2)}
    for a in pl["arms"]:
        if a["name"] != "old":
            need[a["name"]] = 6
    st.update(need=need, extension={"after_start": max(starts) if starts else 0, "need": need, "queued": []})
    if os.path.exists(sp):
        os.chmod(sp, 0o600)
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    return d


def c_reread_first_reading(C):
    """甲5: a stored 2.4.2 output read in two passes: plain, FIRST_READING.json with the reading; a third death in the
    second pass: exit 2 and neither FIRST_READING.json nor READING.json (R150: FIRST_READING.json written before the
    second pass)"""
    msgs = []
    d = _ext_output(C, "ext_out")
    kw = {"extra": ["--read-board-peak-bytes", "1000"], "machine": BIG}       # R152: k > 0 names P
    r = _reread(C, "ext_plain", d, 2, **kw)
    if r["exit"] != 11 or not r["files"]["FIRST_READING.json"] or not r["files"]["READING.json"]:
        msgs.append("plain two-pass reread: exit %s, files %s, stop %r: want exit 11 with FIRST_READING.json" % (
            r["exit"], r["files"], r["stop"]))
    r = _reread(C, "ext_die2nd", d, 2, die_second_pass=True, **kw)
    if r["exit"] != 2 or any(r["files"][n] for n in ("FIRST_READING.json", "READING.json", "DECISION.json",
                                                      "VERDICT.md")):
        msgs.append("a stop in the second pass: exit %s, files %s: want exit 2, none of FIRST_READING / READING / "
                    "DECISION / VERDICT" % (r["exit"], r["files"]))
    return msgs


def c_reread_reading_starts(C):
    """甲6 (2): with k > 0 and P the k rule is checked as each reading pass starts: REREAD.json's read_gate holds
    reading_starts [first] on a one-pass output, [first, second] on a 2.4.2 output; a machine that reads low as the
    first pass starts (after the start-of-test check) stops with no reading (R150: checked at the start only)"""
    msgs = []
    r = _reread(C, "rs_one", _planted(C), 2, extra=["--read-board-peak-bytes", "1000"], machine=BIG)
    rs = [x.get("pass") for x in (((r.get("rereread") or {}).get("read_gate") or {}).get("reading_starts") or [])]
    if r["exit"] != 10 or rs != ["first"]:
        msgs.append("one pass, k 2, P 1000: exit %s, reading_starts %s: want 10, [first]" % (r["exit"], rs))
    d = _ext_output(C, "rs_ext")
    r = _reread(C, "rs_two", d, 2, extra=["--read-board-peak-bytes", "1000"], machine=BIG)
    rs = [x.get("pass") for x in (((r.get("rereread") or {}).get("read_gate") or {}).get("reading_starts") or [])]
    if r["exit"] != 11 or rs != ["first", "second"]:
        msgs.append("2.4.2 output, k 2, P 1000: exit %s, reading_starts %s: want 11, [first, second]" % (r["exit"], rs))
    # high for the cores bound and read_gate (2 calls), then low: the first reading's start finds too little memory
    r = _reread(C, "rs_low", _planted(C), 2, extra=["--read-board-peak-bytes", "1000"],
                machine={"cores": 64, "mem": 10 ** 12, "low": 10 ** 9, "high_calls": 2}, fake_time=True)
    if r["exit"] != 2 or r["files"]["READING.json"] or "starts" not in (r["stop"] or ""):
        msgs.append("low memory as the first pass starts: exit %s, files %s, stop %r: want exit 2, no reading, the "
                    "reading's start named" % (r["exit"], r["files"], r["stop"]))
    return msgs


def c_read_start(C):
    """甲6 (2): read_start waits for memory up to 600 s: low for 30 s -> one item, waited about 30 s, no stop; low for
    700 s -> an item written, then ReadStop"""
    msgs = []
    r = C.child("read_start", {"low_s": 30})
    it = r.get("items") or []
    if r.get("error") or len(it) != 1 or it[0].get("pass") != "second" or not 25 <= (it[0].get("waited_s") or 0) <= 40:
        msgs.append("low 30 s: %s" % r)
    elif sorted(it[0]) != sorted(["pass", "mem_available_bytes", "need_bytes", "waited_s", "t"]):
        msgs.append("item keys %s" % sorted(it[0]))
    r = C.child("read_start", {"low_s": 700})
    if not r.get("is_read_stop") or len(r.get("items") or []) != 1 or r.get("writes") != [1]:
        msgs.append("low 700 s: %s: want a ReadStop after the item was written" % r)
    return msgs


def c_reread_cores_p(C):
    """甲6 (3), 丙3: reread's k within the cores less 2 (a machine of 3 cores, k 2: exit 2), and
    --read-board-peak-bytes 0 refused (exit 2). R150: no cores bound in reread; P 0 accepted"""
    msgs = []
    r = _reread(C, "cores", os.path.join(C.fx, PASS3), 2, machine={"cores": 3, "mem": 10 ** 12, "low": 10 ** 12})
    if r["exit"] != 2 or "cores" not in (r["stop"] or ""):
        msgs.append("k 2 on 3 cores: exit %s, stop %r: want exit 2 naming the cores" % (r["exit"], r["stop"]))
    r = _reread(C, "p_zero", os.path.join(C.fx, PASS3), 0, extra=["--read-board-peak-bytes", "0"])
    if r["exit"] != 2 or "peak" not in (r["stop"] or ""):
        msgs.append("--read-board-peak-bytes 0: exit %s, stop %r: want exit 2" % (r["exit"], r["stop"]))
    return msgs


def c_plan_p(C):
    """甲6 (1): q2plan requires P with driver.read_workers > 0 (and for the 1.11 plan: test_q2cmp plan_111_no_p) and
    refuses P < 1"""
    msgs = []
    pl = os.path.join(C.fx, PASS3, "plan.json")
    for drv, want in (({"read_workers": 2}, "P is required"), ({"read_workers": 2, "read_board_peak_bytes": 1000}, None),
                      ({"read_board_peak_bytes": 0}, "a whole number"), ({"read_workers": 0}, None)):
        r = C.child("plan", {"plan": pl, "driver": drv})
        if (want is None) != (r["refused"] is None) or (want and want not in r["refused"]):
            msgs.append("driver %s: refused %r, want %s" % (drv, r["refused"], want or "accepted"))
    return msgs


def c_cache_release(C):
    """甲6 (4), the director's form chosen at 06:0x: a worker reading several boards lets each board's units go
    before the next: k 1 (one worker) reading the 3 boards of a case, its runs kept (the units of kept runs are cached):
    one pid, every job starting with an empty cache and letting its entries go (cache_entries_released > 0) with
    rss_after_release_kb recorded; the same at k 0 in this process"""
    msgs = []
    cdir = os.path.join(C.fx, PASS3)
    for k in (1, 0):
        r = C.child("cache", {"plan": os.path.join(cdir, "plan.json"), "runs": os.path.join(cdir, "runs"),
                              "out": C.out("cache_k%d" % k), "k": k})
        if not r.get("kept"):
            msgs.append("k %d: no run kept" % k)
        jobs = [x for v in r["stats"].values() for x in v]
        pids = set(x.get("pid") for x in jobs)
        if len(jobs) != 3 or len(pids) != 1 or (k == 0 and pids != {r["own_pid"]}):
            msgs.append("k %d: %d jobs, pids %s: want 3 jobs in one process%s" % (
                k, len(jobs), pids, " (this one)" if k == 0 else ""))
        for x in jobs:
            if x.get("cache_entries_at_start") != 0 or not (x.get("cache_entries_released") or 0) > 0 \
                    or not isinstance(x.get("rss_after_release_kb"), int):
                msgs.append("k %d job %s: want cache_entries_at_start 0, cache_entries_released > 0, "
                            "rss_after_release_kb" % (k, x))
    return msgs


def c_selftest_paths(C):
    """乙1: rereads of a planted plan at k 0 and k 2, each into its own out folder: READING.json and DECISION.json
    byte-equal (R150: the self-test rows named the reread's out folder)"""
    d = _planted(C)
    a = _reread(C, "planted_k0", d, 0)
    b = _reread(C, "planted_k2", d, 2, extra=["--read-board-peak-bytes", "1000"], machine=BIG)    # R152: k > 0, P
    msgs = []
    if a["exit"] != 10 or b["exit"] != 10 or (a["selftest"] or {}).get("ok") is not True:
        msgs.append("exits %s / %s, selftest %s: want 10 / 10, ok" % (a["exit"], b["exit"], a["selftest"]))
    for n in ("READING.json", "DECISION.json", "VERDICT.md"):
        pa, pb = os.path.join(C.out("planted_k0"), n), os.path.join(C.out("planted_k2"), n)
        if not (os.path.exists(pa) and os.path.exists(pb)) or open(pa, "rb").read() != open(pb, "rb").read():
            msgs.append("%s differs between the k 0 and k 2 rereads" % n)
    return msgs


def c_hash_order(C):
    """乙6: the readings of the cases whose keys followed the hash seed (R150), read at k 0 in two processes and at
    k 2 three times (each worker its own seed): one READING hash and one DECISION hash per case (the checker's
    repro_hashorder.py, on every case it found)"""
    p = {"fx": C.fx, "cases": HASH_CASES, "out": C.out("hash_a"), "k": 0, "rounds": 1}
    a = C.child("hash", p)
    b = C.child("hash", dict(p, out=C.out("hash_b")))
    c = C.child("hash", dict(p, out=C.out("hash_c"), k=2, rounds=3))
    msgs = []
    for case in HASH_CASES:
        hs = a["hashes"][case] + b["hashes"][case] + c["hashes"][case]
        if len(set(h[0] for h in hs)) != 1 or len(set(h[1] for h in hs)) != 1:
            msgs.append("%s: READING / DECISION hashes %s" % (case, hs))
    return msgs


def c_busy(C):
    """R154 (the director 11-19 10:2x, 10:3x; the coordinator 10:4x): BUSY.json q2-busy/2 keeps each run's windows
    (list, walls_s); busy-collect, the driver's own writer (busy_add, busy_doc) over a stored runs folder, gives the
    driver's BUSY.json byte for byte but its time t: runs in place and kept through KEEP.json, a spacer, a traced run
    left out; the entries and max_ceil q2-busy/1 had; an output that exists, or no runs, exit 2. The mean basis: the
    largest of the runs' time-weighted means (routing/B1/old_1, 181.67 / 22.55 = 8.0563: ceil 9) computed by the driver
    from the named, sha256-checked file: busy 8 stops (busy_measured and the gate), 9 passes at N 4 with the max, the
    mean and how in the record; a q2-busy/1 file stops a mean basis; the max basis on either file as before (32: N 4 x
    32 + 2 > 90 refused). The plan check: mean only on a time_limited segment, with load_cell {name, n, source}, the
    segment's N at most the cell's (N 8 > 4 refused), basis max or mean, load_cell with mean only"""
    r = C.child("busy", {"out": C.out("busy")})
    if r.get("missing"):
        return [r["missing"]]
    msgs = []
    keys = ["routing/B1/new_1", "routing/B1/old_1", "routing/B1/spacer_1", "routing/B2/old_1"]
    if r["kept"] != ["routing/B1/old_1", "routing/B2/old_1"]:
        msgs.append("kept runs (RUN.json only through KEEP.json): %s" % r["kept"])
    if (r["collect_rc"], r.get("equal_but_t"), r.get("bytes_equal_t_set"), r.get("format"), r.get("runs")) != \
            (0, True, True, "q2-busy/2", keys):
        msgs.append("busy-collect: rc %s, equal but t %s, bytes equal with t set %s, format %s, runs %s: want 0, True, "
                    "True, q2-busy/2, %s" % (r["collect_rc"], r.get("equal_but_t"), r.get("bytes_equal_t_set"),
                                             r.get("format"), r.get("runs"), keys))
    if (r.get("max_ceil"), r["max_ceil_v1"], r.get("v1_entries_equal")) != (32, 32, True):
        msgs.append("max_ceil %s (q2-busy/1's %s), q2-busy/1 entries equal %s: want 32, 32, True" % (
            r.get("max_ceil"), r["max_ceil_v1"], r.get("v1_entries_equal")))
    if (r["collect_again_rc"], r["collect_none_rc"]) != (2, 2):
        msgs.append("busy-collect onto an existing output / with no runs: rc %s / %s, want 2 / 2" % (
            r["collect_again_rc"], r["collect_none_rc"]))
    if "mean" not in r:
        return msgs
    want = {}
    for (seg, bid, sub, name), b in BUSY_RUNS.items():
        want["%s/%s/%s" % (seg, bid, name)] = round(sum(c * w for c, w in zip(b["list"], b["walls_s"])) / sum(b["walls_s"]),
                                                    4)
    if (r["mean"], r["mean_run"], r["need"], {k: v["mean"] for k, v in r["per"].items()}) != \
            (want["routing/B1/old_1"], "routing/B1/old_1", 9, want):
        msgs.append("busy_mean: %s at %s, need %s, per run %s: want %s at routing/B1/old_1, 9, %s" % (
            r["mean"], r["mean_run"], r["need"], r["per"], want["routing/B1/old_1"], want))
    mb, ma = r["mean_below"], r["mean_at"]
    if mb["ok"] or "below ceil(" not in mb.get("stop", ""):
        msgs.append("basis mean, busy 8: %s, want the stop below ceil(mean) 9" % json.dumps(mb)[:300])
    rec = ma.get("rec") or {}
    if not ma["ok"] or (rec.get("basis"), rec.get("mean"), rec.get("mean_ceil"), rec.get("max_ceil"),
                        rec.get("load_cell"), len(((rec.get("mean_how") or {}).get("runs") or {}))) != \
            ("mean", want["routing/B1/old_1"], 9, 32, LOAD_CELL, 4):
        msgs.append("basis mean, busy 9: %s, want accepted with basis, mean, mean_ceil 9, max_ceil 32, load_cell, "
                    "mean_how over 4 runs" % json.dumps(ma)[:500])
    if r["mean_v1"]["ok"] or "q2-busy/1" not in r["mean_v1"].get("stop", ""):
        msgs.append("basis mean on a q2-busy/1 file: %s, want a stop (no windows)" % json.dumps(r["mean_v1"])[:300])
    base_keys = ["busy_cores_per_run", "sha256", "max_ceil", "runs", "platform"]
    for nm in ("max_v1", "max_v2"):
        if not r[nm]["ok"] or list(r[nm]["rec"]) != base_keys or r[nm]["rec"]["max_ceil"] != 32:
            msgs.append("basis max, busy 32 (%s): %s, want accepted with the record's keys as before %s" % (
                nm, json.dumps(r[nm])[:300], base_keys))
    for nm in ("max_v1_below", "max_v2_below"):
        if r[nm]["ok"] or "below the largest peak 32" not in r[nm].get("stop", ""):
            msgs.append("basis max below 32 (%s): %s, want the stop below the largest peak" % (nm, json.dumps(r[nm])[:300]))
    g, gb, g4 = r["gate_mean"], r["gate_mean_below"], r["gate_max_n4"]
    gr = ((g.get("rec") or {}).get("busy_by_segment") or {}).get("routing") or {}
    if not g["ok"] or (g["rec"].get("by_segment") or {}).get("routing") != 4 or \
            (gr.get("basis"), gr.get("mean_ceil"), gr.get("max_ceil"), gr.get("busy_cores_per_run")) != ("mean", 9, 32, 9):
        msgs.append("parallel_gate, routing N 4, basis mean, busy 9: %s, want passed with the mean record" % (
            json.dumps(g)[:500]))
    if gb["ok"] or "busy_by_segment.routing" not in gb.get("stop", "") or "below ceil(" not in gb.get("stop", ""):
        msgs.append("parallel_gate, basis mean, busy 8: %s, want stopped below ceil(mean)" % json.dumps(gb)[:300])
    if g4["ok"] or "above the cores less 2" not in g4.get("stop", ""):
        msgs.append("parallel_gate, routing N 4, basis max 32: %s, want refused (4 x 32 + 2 > 90)" % json.dumps(g4)[:300])
    pw = {"ok": None, "not_time_limited": "only on a segment marked time_limited", "n_above_cell": "above N 4 of its load",
          "no_cell": "names load_cell", "bad_basis": "basis: \"max\"", "cell_with_max": "with basis mean only",
          "max_plain": None, "mean_on_prime": "only on a segment marked time_limited"}
    for nm, w in pw.items():
        e, vd = r["plan"][nm], r["validate_driver"][nm]
        if (w is None and (e or "R154" in vd)) or (w is not None and (len(e) != 1 or w not in e[0] or e[0] not in vd)):
            msgs.append("plan check %s: %s; validate_driver %r: want %s" % (nm, e, vd[:300], "no error" if w is None
                                                                           else "one error with %r, in validate_driver" % w))
    return msgs


def c_busy_same(C):
    """R154: the max basis and q2-busy/1 files as before: busy_measured at and below max_ceil 32, parallel_gate's
    record (routing N 2) and its stop below, validate_driver's text for the plan; with --base-q2 (R153's code) the
    child's output byte-equal to the base's"""
    r = C.child("busy_same", {"out": C.out("busy_same")})
    msgs = []
    at = r["at"]
    if not isinstance(at, dict) or list(at) != ["busy_cores_per_run", "path", "sha256", "max_ceil", "runs", "platform"] \
            or at["path"] != "<f1>" or at["max_ceil"] != 32:
        msgs.append("busy_measured, busy 32: %s, want R118's record" % at)
    if not isinstance(r["below"], str) or "below the largest peak 32" not in r["below"]:
        msgs.append("busy_measured, busy 31: %s, want the stop" % r["below"])
    g = r["gate"]
    if not g["ok"] or (g["rec"].get("busy_by_segment") or {}).get("routing") != at:
        msgs.append("parallel_gate, busy 32: %s, want passed with busy_measured's record" % json.dumps(g)[:400])
    if r["gate_below"]["ok"] or "below the largest peak 32" not in r["gate_below"].get("stop", ""):
        msgs.append("parallel_gate, busy 31: %s, want the stop" % json.dumps(r["gate_below"])[:300])
    if "R154" in r["validate_driver"]:
        msgs.append("validate_driver on a max-basis plan names R154: %s" % r["validate_driver"][:300])
    if C.base:
        rb = C.child("busy_same", {"out": C.out("busy_same_base")}, q2=C.base)
        if json.dumps(r) != json.dumps(rb):
            for k in sorted(set(r) | set(rb)):
                if json.dumps(r.get(k)) != json.dumps(rb.get(k)):
                    msgs.append("differs from the base (%s) at %s: %s / base %s" % (C.base, k, json.dumps(r.get(k))[:400],
                                                                                    json.dumps(rb.get(k))[:400]))
    return msgs


def c_mem_stop(C):
    """R154 (the R153 checker's 乙E1 and 丙E1; the coordinator 11-19 10:5x). 丙E1: inactive_file is clamped to [0,
    memory.current] (200e9 read against 187.6e9: the cgroup term memory.max itself; -5: R100's term), the value read
    kept as inactive_file_read; machine_now reads memory.stat before memory.current. 乙E1: the memory stops at a test's
    start leave their figures in STOP.json memory {gate, need_bytes, mem_available_bytes, mem_parts, ...}: in process,
    read_gate's k rule (anon-heavy, k 8, P 72762229760: need 941866233856) and parallel_gate's 0.7 x the available
    memory (N 2 x 6e9 on 10.5e9: need 17142857143), none for a CPU-only refusal; end to end, reread at k 1 on the
    anon-heavy comparator case (exit 2, STOP.json memory with the parts) and, with --git and --judge, the driver's own
    run (test_q2drive's fixture helpers from the code under test's folder): the k rule stop and parallel_gate's memory
    refusal, each before any run, STOP.json memory with the parts"""
    r = C.child("mem_stop", {})
    if r.get("missing"):
        return [r["missing"]]
    msgs = []
    ov, ng = r["over"], r["neg"]
    if (ov["inactive_file"], ov.get("inactive_file_read"), ov["figure"]) != (187571097600, 200000000000, 1034310123520):
        msgs.append("inactive_file 200e9 above memory.current: %s, want clamped to 187571097600, figure 1034310123520" % ov)
    if (ng["inactive_file"], ng.get("inactive_file_read"), ng["figure"]) != (0, -5, MEM_R100):
        msgs.append("inactive_file -5: %s, want clamped to 0, figure R100's %d" % (ng, MEM_R100))
    o = r["order"]
    if r["posix_figure"] != MEM_NEW or "memory.stat" not in o or "memory.current" not in o or \
            o.index("memory.stat") > o.index("memory.current"):
        msgs.append("machine_now POSIX: figure %s, reads %s: want %d, memory.stat before memory.current" % (
            r["posix_figure"], o, MEM_NEW))

    def mem_ok(m, gate, need, fig):
        return isinstance(m, dict) and m.get("gate") == gate and m.get("need_bytes") == need and \
            m.get("mem_available_bytes") == fig and (m.get("mem_parts") or {}).get("figure") == fig and \
            all(k in (m.get("mem_parts") or {}) for k in ("MemAvailable", "memory.max", "memory.current",
                                                           "inactive_file"))
    need_rg, need_par = 64 * 2 ** 30 + int(8 * 1.5 * 72762229760), int(-(-12 * 10 ** 9 // 0.7))
    if not r["read_gate_anon"]["stop"] or not mem_ok(r["read_gate_anon"].get("memory"), "read_gate", need_rg, MEM_ANON):
        msgs.append("read_gate's k rule stop (anon-heavy): %s, want its memory record (need %d, %d, the parts)" % (
            json.dumps(r["read_gate_anon"])[:500], need_rg, MEM_ANON))
    if r["read_gate_inactive"]["stop"] is not None:
        msgs.append("read_gate inactive-heavy: %s, want no stop" % r["read_gate_inactive"])
    if not r["par_anon"]["stop"] or not mem_ok(r["par_anon"].get("memory"), "parallel_gate", need_par, 10500000000):
        msgs.append("parallel_gate's memory refusal (anon-heavy): %s, want its memory record (need %d, 10.5e9, the "
                    "parts)" % (json.dumps(r["par_anon"])[:500], need_par))
    if r["par_inactive"]["stop"] is not None:
        msgs.append("parallel_gate inactive-heavy: %s, want no stop" % json.dumps(r["par_inactive"])[:300])
    if not r["par_cpu"]["stop"] or r["par_cpu"].get("memory") is not None:
        msgs.append("parallel_gate CPU-only refusal: %s, want a stop with no memory record" % json.dumps(r["par_cpu"])[:300])
    # end to end: reread (cmd_reread's STOP.json)
    d0 = _case_from(C, os.path.join(C.fx, PASS3), "stop_anon",
                    _driver(fixture_machine={"cores": 64, "memory_files": MEM_TEXTS_ANON}))
    a = _reread(C, "stop_anon_k1", d0, 1, extra=["--read-board-peak-bytes", str(570 * 10 ** 9)])
    sj = os.path.join(C.out("stop_anon_k1"), "STOP.json")
    st = json.load(open(sj, encoding="utf-8")) if os.path.isfile(sj) else {}
    need1 = 64 * 2 ** 30 + int(1.5 * 570 * 10 ** 9)
    if a["exit"] != 2 or not mem_ok(st.get("memory"), "read_gate", need1, MEM_ANON):
        msgs.append("reread k 1, anon-heavy: exit %s, STOP.json %s: want exit 2 with memory (need %d, %d, the parts)" % (
            a["exit"], json.dumps(st)[:500], need1, MEM_ANON))
    # end to end: the driver's own run (cmd_run's STOP.json), through test_q2drive's fixture helpers
    if not (C.git and C.judge):
        msgs.append("the driver's run end to end needs --git and --judge (test_q2drive's fixture helpers)")
        return msgs
    import importlib.util
    spec = importlib.util.spec_from_file_location("test_q2drive_helpers", os.path.join(C.q2, "test_q2drive.py"))
    TD = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(TD)
    TD.JUDGE = C.judge
    work = os.path.join(C.work, "drive")
    os.makedirs(work)
    for nm, gate, need, fig in (("read_gate", "read_gate", need1, MEM_ANON),
                                ("parallel_gate", "parallel_gate", need_par, 10500000000)):
        c = TD.Case(work, "stop_" + nm, {"suffix": ""}, {"suffix": "", "note": "new"})
        ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
        p = TD.plan_for(c, [TD.segment("sg", True, ins)], ["B1", "B2"])
        if nm == "read_gate":
            p["driver"].update(read_workers=1, read_board_peak_bytes=570 * 10 ** 9,
                               fixture_machine={"cores": 64, "memory_files": MEM_TEXTS_ANON})
        else:
            p["driver"]["parallel"].update(TD.with_busy(c, {"n": 2, "peak_run_bytes": 6 * 10 ** 9, "busy_max": 1}))
            p["driver"]["fixture_machine"] = {"cores": 64, "memory_files": PAR_TEXTS_ANON}
        rc, _ = TD.run_driver(c, TD.commit_plan(c, p, C.git), git=C.git)
        sj = os.path.join(c.out, "STOP.json")
        st = json.load(open(sj, encoding="utf-8")) if os.path.isfile(sj) else {}
        ran = os.path.isdir(os.path.join(c.out, "runs"))
        if rc != 2 or ran or not mem_ok(st.get("memory"), gate, need, fig):
            msgs.append("driver run, %s stop: exit %s, runs made %s, STOP.json %s: want exit 2 before any run, memory "
                        "(need %d, %d, the parts)" % (nm, rc, ran, json.dumps(st)[:600], need, fig))
    return msgs


def c_busy_top(C):
    """R155 (the R154 checker's 甲1, 甲2 on d502a65; the coordinator 11-19 12:1x): basis / load_cell on the top level of
    driver.parallel refused by the plan check (validate_driver: repro A's one-segment plan and repro_busy_plan's shape,
    a top-level mean basis beside a valid mean-basis routing entry; busy_basis_errors itself reads the entries only) and
    by busy_measured and parallel_gate (repro A: N 4, busy 3 on a mean of 1.88 with a peak of 32); the top-level max
    basis as before (3 below 32 stops). The ceiling on the unrounded mean (repro B, 2.0000286): busy 2 refused, 3
    accepted with mean 2.0 (rounded for the record) and mean_ceil 3"""
    r = C.child("busy_top", {"out": C.out("busy_top")})
    if r.get("missing"):
        return [r["missing"]]
    msgs, err = [], r["err"]
    for nm in ("mean", "cell"):
        g, v, b = r["gate_" + nm], r["vd_" + nm], r["bm_" + nm]
        if g["ok"] or err not in g.get("stop", "") or err not in v or b["ok"] or err not in b.get("stop", ""):
            msgs.append("top-level %s: gate %s, validate_driver %r, busy_measured %s: want each refused with the top-level "
                        "error" % (nm, json.dumps(g)[:300], v[:200], json.dumps(b)[:200]))
    g, v, b = r["gate_max"], r["vd_max"], r["bm_max"]
    if g["ok"] or "below the largest peak 32" not in g.get("stop", "") or err in v or b["ok"] or \
            "below the largest peak 32" not in b.get("stop", ""):
        msgs.append("top-level max basis: gate %s, validate_driver %r, busy_measured %s: want the stop below 32 as before, "
                    "no top-level error" % (json.dumps(g)[:300], v[:200], json.dumps(b)[:200]))
    if err in r["vd_full_ok"] or "(R154)" in r["vd_full_ok"]:
        msgs.append("validate_driver on the valid mean-basis routing entry: %r, want no basis error" % r["vd_full_ok"][:300])
    if err not in r["vd_full_top"] or r["bbe_full_top"]:
        msgs.append("validate_driver with a top-level mean basis beside the routing entry: %r (busy_basis_errors %s): want "
                    "the top-level error (busy_basis_errors over the entries: none)" % (r["vd_full_top"][:300],
                                                                                     r["bbe_full_top"]))
    want = (2.0 * 5.0 + 2.0006 * 0.25) / 5.25
    b2, b3 = r["B2"], r["B3"]
    if abs(r["B_mean"] - want) > 1e-12 or b2["ok"] or "below ceil(2.0000286) = 3" not in b2.get("stop", "") or \
            not b3["ok"] or (b3["rec"].get("mean"), b3["rec"].get("mean_ceil")) != (2.0, 3):
        msgs.append("the unrounded mean %s (want %s): busy 2 %s, busy 3 %s: want 2 refused below ceil 3, 3 accepted with "
                    "mean 2.0 and mean_ceil 3" % (r["B_mean"], want, json.dumps(b2)[:300], json.dumps(b3)[:300]))
    return msgs


CASES = collections.OrderedDict([
    ("pool_two_alone", c_pool_two_alone), ("pool_alone_alone", c_pool_alone_alone), ("pool_alone_mem", c_pool_alone_mem),
    ("pool_idle_death", c_pool_idle_death), ("pool_first_free", c_pool_first_free),
    ("pool_slowest_first", c_pool_slowest_first), ("hand_out_order", c_hand_out_order),
    ("reread_hand_out", c_reread_hand_out), ("job_error", c_job_error),
    ("reread_plan_p", c_reread_plan_p), ("reread_planerror", c_reread_planerror),
    ("reread_fixture_keys", c_reread_fixture_keys), ("idle_real", c_idle_real),
    ("selftest_memgate", c_selftest_memgate), ("selftest_memoryerror_k0", c_selftest_memoryerror_k0),
    ("reread_a1_signs", c_reread_a1_signs), ("reread_first_reading", c_reread_first_reading),
    ("reread_reading_starts", c_reread_reading_starts), ("read_start", c_read_start),
    ("reread_cores_p", c_reread_cores_p), ("plan_p", c_plan_p), ("cache_release", c_cache_release),
    ("selftest_paths", c_selftest_paths), ("hash_order", c_hash_order), ("mem_side", c_mem_side),
    ("reread_cache", c_reread_cache), ("busy", c_busy), ("busy_same", c_busy_same), ("mem_stop", c_mem_stop),
    ("busy_top", c_busy_top)])
FX_CASES = sorted(set([PASS3, PLANTED, VOID1] + HASH_CASES))


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work")
    ap.add_argument("--q2", default=HERE)
    ap.add_argument("--case", action="append")
    ap.add_argument("--base-q2", help="R154 busy_same: the base code (R153's q2 folder) its output is compared with")
    ap.add_argument("--git", help="R154 mem_stop: git, for the driver's own run (test_q2drive's fixture helpers)")
    ap.add_argument("--judge", help="R154 mem_stop: the judge files' folder, as test_q2drive's --judge")
    ap.add_argument("--child")
    ap.add_argument("--params")
    a = ap.parse_args(argv[1:])
    if a.child:
        params = json.load(open(a.params, encoding="utf-8"))
        res = _child(a.child, os.path.abspath(a.q2), params)
        print("RESULT " + json.dumps(res, default=str))
        return 0
    work = os.path.abspath(a.work)
    if os.path.exists(work):
        raise SystemExit("exists: %s" % work)
    os.makedirs(work)
    C = Ctx(work, os.path.abspath(a.q2), os.path.abspath(a.base_q2) if a.base_q2 else None)
    C.git, C.judge = a.git, os.path.abspath(a.judge) if a.judge else None
    p = subprocess.run([sys.executable, "-I", os.path.join(FX, "make_fixtures.py"), C.fx, "--manifest",
                        os.path.join(work, "MANIFEST.json"), "--only", ",".join(FX_CASES)], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("fixture builder failed: %s" % (p.stdout + p.stderr))
    print("code under test: %s%s" % (C.q2, "; base %s" % C.base if C.base else ""), flush=True)
    res, nfail = collections.OrderedDict(), 0
    for name, fn in CASES.items():
        if a.case and name not in a.case:
            continue
        t0 = time.time()
        try:
            msgs = fn(C)
        except Exception as e:  # noqa: BLE001  (a fault is a failed case, with its traceback)
            import traceback
            msgs = ["exception: %r" % e, traceback.format_exc()[-2000:]]
        res[name] = {"ok": not msgs, "msgs": msgs, "s": round(time.time() - t0, 1)}
        print("%s %s (%.1f s)" % ("PASS" if not msgs else "FAIL", name, time.time() - t0), flush=True)
        for m in msgs:
            print("   " + m, flush=True)
        nfail += bool(msgs)
    with open(os.path.join(work, "RESULTS.json"), "w", encoding="utf-8") as f:
        json.dump({"q2": C.q2, "base": C.base, "cases": res}, f, indent=1)
    print("cases %d, failed %d" % (len(res), nfail))
    return 0 if nfail == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
