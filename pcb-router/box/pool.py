"""pool.py: the shared pool for scored runs, the one implementation of JUDGE_MERGED 3.4 (AUDIT_CODE_PLAN 3.3: box/t2r/
t2r_pool.py and t2r_job.py "become the one implementation, moved out of box\\t2r\\"; the two T2R files stay byte for
byte as T2R ran them). One pool of workers (slots) for both arms of every queue, one environment (3.1), one pin (1.8),
one plan (5.1):
  - final JM 5.6 "How the arms run": both arms of every look in one run, one pool of workers, a board's two runs on the
    same worker back to back, the first arm alternating by board (board k, largest first as run_set: off then on for
    even k, on then off for odd k). Jobs start strictly in that job order (coordinator 11-17 13:1x): a board's second
    job starts on its first job's worker as soon as the first has ended, and the next board's first job does not start
    before it; a first job takes the free worker that has waited longest, when its memory cap fits (run_set's rule).
    No arm has its own workers, locks or start time. Each arm's set.json records the worker count and the job order
    (pool.workers, pool.job_order [[set dir, id], ...] of its queue), and valid.py compares the ledger with them;
  - RUN_RECORDS rule 6 (M05): before every job the pool samples (box/quiet.py, its own process tree as ours) until a
    sample is quiet, each sample a "pre" line in the arm's FOREIGN.log; the job's process samples every 60 s;
  - every job is its own process (box/pool_job.py) running this tree's run_set.Driver.work for its board: a fresh board
    copy and judge copy of the pinned template per job (3.4, box/kcfg.py through Driver.start_job), <set>/judge/<id>
    seeded from the pin before the job (1.7, box/pinseed.py), PCB_JENV = the set's JENV.json (3.6); the judge step's
    KiCad lock is the worker's <out>/locks/j<K>.lock, the board command's <out>/locks/w<K>.lock (one lock for a board's
    two jobs);
  - each arm's set dir has a run_set set's layout and keys: set.json (run_set's keys, environment_id, pin id and
    manifest sha256, plan, plan_sha256, run_roots, code_id, workers = the slots, pool {driver pool, out, ledger,
    workers, job_order, driver / job sha256}), JENV.json (a byte copy of --jenv, 3.5), rows.jsonl, box_meta.jsonl,
    box_done_<run>.jsonl, kcfg/<id>, judge/<id>, boards/<id>, FOREIGN.log, PLAN_RUNS.jsonl, driver.RUNARGS.jsonl;
  - R2-16 (final JM 5.1): before any job the pool writes every arm's start line of the plan register in one call
    (run_set.plan_run_lines); a plan that already ran on the board list is refused before anything is made;
  - a board's failure is its row (X14: kinds; a driver exception is an error row); nothing is rerun and no board is
    left out of either arm. A job that leaves no row gets its kind-7 row from the close step (5.3);
  - LEDGER.jsonl (the pool ledger): a run event (roots, code_id, workers, pid), then per job a start (run_id, q, arm,
    id, attempt, slot, root, pid, locks, pre-start sample time, load) and an end (a row was written: recorded, the
    row's error and kinds, the job dir and its copies' listing hashes (3.4), environment id, pin check, peak GB, wall)
    or an abort (no row: rc, why). The router's environment stop in a job (run_set.Driver.run_stop) stops the run: a
    run_stop event, the other jobs killed, RUN_STOP.json in <out> and every set, no close step (v2 F9: resumed);
  - each set ends as run_set's does (pool_job.py finish: the close step, bench.write_tables, the backstop column,
    DONE.json); then POOL_DONE.json and POOL.md (per set: rows, error rows, kind-7 rows; the jobs that ended with an
    error or no row).

  python pool.py run --out DIR --pcbr BIN --slots N --threads T --queue NAME QUEUE.json OFF_SET ON_SET [--queue ...]
                     --jenv JENV.json --pin REF_PIN_<id>.json --plan PLAN [--pin-root DIR] [--template DIR]
                     [--rerun-of VALID.json --rerun-cause TEXT]
                     [--env K=V ...] [--on-env K=V ...] [--timeout S] [--timeout-hard S]
                     [--mem-hard 6] [--mem-pw 2] [--mem-frac 0.85] [--mem-action kill|log]
  python pool.py resume --out DIR --resume-cause TEXT   (v2 F9 / JM 5.3 "An interrupted run", JM:329; coordinator
                                       11-17 13:1x, B: Pool.resume; VOID when code, pack, pin or environment changed)
  python pool.py close --out DIR      (5.3's close step on every set of POOL.json; refused while a planned set has a
                                       board left to start: v2 F9, an interrupted run is resumed, not closed)
  python pool.py steps --out DIR --tsv kicad_steps.tsv [--dst KICAD_STEPS.tsv]   (KiCad step log joined with the ledger)

A run without --jenv, --pin and --plan is refused before anything is written (3.8, 1.8, 5.1); a pin problem on any
queue board stops the run before any set exists (1.8). Each arm's set.json has run_set's s0_fill1 block; PCBR_S0_FILL1
in force on an arm (--env or --on-env) that the plan does not name as PCBR_S0_FILL1=<value> stops the run before
anything is written (JUDGE_MERGED A2 (a)). POOL.json records the run-record variables in force
(RUN_RECORDS.md rule 3's prefixes and RULES_FROZEN 4's A4 line: PCB_KICAD, PCB_JAVA, XDG_, LC_, LANG).
"""
import argparse
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = os.path.join(HERE, "pool_job.py")
LEDGER = "LEDGER.jsonl"
POOL_FILE = "POOL.json"
ENV_RE_K = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ENV_RE_V = re.compile(r"^[A-Za-z0-9_.,:/+@-]*$")   # run_set start's rule for --env values
RUN_PREFIXES = ("PCBR_", "S5U_", "KICAD", "JAVA", "PYTHON", "OMP_", "OPENBLAS_", "RAYON_", "MKL_",   # RUN_RECORDS 3
                "PCB_KICAD", "PCB_JAVA", "XDG_", "LC_", "LANG")                                     # A4


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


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


def loadavg():
    try:
        return open("/proc/loadavg").read().split()[:3]
    except OSError:
        return None


def cgroup_gb():
    try:
        return round(int(open("/sys/fs/cgroup/memory.current").read()) / 2 ** 30, 2)
    except (OSError, ValueError):
        return None


def run_env(environ):
    """RUN_RECORDS.md rule 3 with A4's prefixes: the run-record variables in force."""
    return dict(sorted((k, v) for k, v in environ.items()
                       if k.startswith(RUN_PREFIXES) or k.endswith("_NUM_THREADS") or k == "PATH"))


def parse_env(kvs, what):
    env = {}
    for kv in kvs:
        k, sep, v = kv.partition("=")
        if not sep or not ENV_RE_K.match(k) or not ENV_RE_V.match(v):
            raise SystemExit("%s wants KEY=VALUE with a plain value: %r" % (what, kv))
        if k in env:
            raise SystemExit("%s: %s given twice" % (what, k))
        env[k] = v
    return env


def import_run_set():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import run_set  # noqa: E402  (this tree's)
    return run_set


def norm(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def rows_lock_path(out, root):
    """The set's inter-process lock (rows.jsonl, box_meta, box_done, FOREIGN.log), one per set dir."""
    return os.path.join(out, "locks", "rows_%s.lock" % hashlib.sha256(norm(root).encode("utf-8")).hexdigest()[:16])


def job_order(boards):
    """final JM 5.6: boards largest first (as run_set, ties in queue order); board k's two jobs, off then on for even
    k, on then off for odd k. -> [(k, board, arm)]."""
    bs = sorted(boards, key=lambda b: -(os.path.getsize(b["pcb"]) if os.path.exists(b["pcb"]) else 0))
    out = []
    for k, b in enumerate(bs):
        for arm in (("off", "on") if k % 2 == 0 else ("on", "off")):
            out.append((k, b, arm))
    return out


class Pool:
    def __init__(self, a):
        self.a = a
        self.out = os.path.abspath(a.out)
        self.rs = import_run_set()
        self.plat = self.rs.plat
        self.stop = False
        self.stopped = None          # the router's environment stop (a job's run_stop)
        self.running = {}            # slot -> job
        self.free = []               # free slots, the one that has waited longest first
        self.pair_slot = {}          # (q, id) -> the slot of the board's first job
        self.reserved = 0.0
        lim = self.plat.mem_limit_gb()
        self.budget = lim * a.mem_frac if lim else None
        self.ledger = os.path.join(self.out, LEDGER)
        self.queues = []             # {name, queue, sets: {off, on}, boards, cfg: {off, on}}
        self.attempts = {}           # (root, id) -> starts so far
        self.run_id = None
        self.locks = {}

    def log(self, *x):
        print(utc(), *x, flush=True)

    def led(self, rec):
        rec = dict(rec, t=utc())
        with open(self.ledger, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return rec

    def xlock(self, root):
        if root not in self.locks:
            import pool_job
            self.locks[root] = pool_job.XLock(rows_lock_path(self.out, root), self.plat)
        return self.locks[root]

    # ---- setup
    def base_cfg(self, root, queue, env):
        rs, a = self.rs, self.a
        commit, tag = rs.code_commit()
        return {"env": env or None, "env_pcbr": rs.pcbr_env(os.environ, env), "environment_id": None, "pin": None,
                "queue": queue, "queue_sha256": rs.sha256_file(queue), "pcbr": a.pcbr,
                "pcbr_sha256": rs.sha256_file(a.pcbr), "workers": a.slots, "threads": a.threads, "layers": None,
                "only": None, "only_file": None, "limit": None, "redo": False, "from_stage": None, "limits": None,
                "timeout": a.timeout, "timeout_hard": a.timeout_hard, "fr": None, "results": None,
                "title": os.path.basename(root), "mem_hard_gb": a.mem_hard, "mem_pw_gb": a.mem_pw,
                "mem_frac": a.mem_frac, "mem_action": a.mem_action, "code": rs.CODE, "commit": commit, "tag": tag,
                "python": sys.executable, "plan": os.path.abspath(a.plan), "plan_sha256": rs.sha256_file(a.plan)}

    def make_set(self, root, queue, env, boards, roots, order):
        rs, plat, a = self.rs, self.plat, self.a
        os.makedirs(root, exist_ok=True)
        cfg = self.base_cfg(root, queue, env)
        cfg["s0_fill1"], p = rs.s0_fill1(cfg["env_pcbr"], cfg["plan"], cfg["plan_sha256"], True)   # JUDGE_MERGED A2 (a)
        if p:
            raise SystemExit(p)
        cfg.update(rs.scored_setup(a, root, boards))   # JENV.json, template and language check, re-measure, pin
        cfg["run_roots"] = roots
        cfg["code_id"] = rs.code_identity(cfg, rs.code_info(), rs.package_sha256())
        cfg.update({"run_id": self.run_id, "created": plat.now_utc(), "host": socket.gethostname(),
                    "cpus": plat.cpu_count(), "mem_limit_gb": plat.mem_limit_gb(), "pids_max": plat.pids_max(),
                    "pids_current": plat.pids_current(), "total": len(boards),
                    "pool": {"driver": "pool", "out": self.out, "ledger": self.ledger, "workers": a.slots,
                             "job_order": order, "driver_sha256": rs.sha256_file(os.path.abspath(__file__)),
                             "job_sha256": rs.sha256_file(JOB),
                             "note": "workers = the pool's slots, shared by both arms and every queue; job_order = "
                                     "this queue's jobs [set dir, id] in the order they start (JUDGE_MERGED 5.6)"}})
        rs.jdump(os.path.join(root, "set.json"), cfg)
        return cfg

    def setup(self):
        a, rs, plat = self.a, self.rs, self.plat
        if os.path.exists(self.out):
            raise SystemExit("exists " + self.out + " (a pool run makes a new out dir)")
        common, on = parse_env(a.env, "--env"), parse_env(a.on_env, "--on-env")
        clash = set(common) & set(on)
        if clash:
            raise SystemExit("--on-env repeats --env keys %s" % sorted(clash))
        self.arm_env = {"off": dict(common), "on": dict(common, **on)}
        for arm in ("off", "on"):   # JUDGE_MERGED A2 (a): an undeclared PCBR_S0_FILL1 stops the run before anything exists
            _, p = rs.s0_fill1(rs.pcbr_env(os.environ, self.arm_env[arm]), os.path.abspath(a.plan),
                               rs.sha256_file(a.plan), True)
            if p:
                raise SystemExit("arm %s: %s" % (arm, p))
        pm, pc = plat.pids_max(), plat.pids_current()
        need = a.slots * (a.threads + 60)
        if pm and pc is not None and pc + need > 0.6 * pm:
            raise SystemExit("pids: %d used + %d needed > 60%% of pids.max %d" % (pc, need, pm))
        if a.slots * a.threads > 2 * plat.cpu_count():
            raise SystemExit("slots x threads = %d > 2 x %d cpus" % (a.slots * a.threads, plat.cpu_count()))
        if a.timeout is None or a.timeout_hard is None:
            pw, ht = rs.default_timeouts()
            a.timeout = pw if a.timeout is None else a.timeout
            a.timeout_hard = ht if a.timeout_hard is None else a.timeout_hard
        import pinseed
        man, msha = pinseed.load(os.path.abspath(a.pin))
        proot = os.path.abspath(a.pin_root) if a.pin_root else pinseed.default_root(man, plat.data())
        with open(a.jenv, "rb") as f:
            env_id = hashlib.sha256(f.read()).hexdigest()
        self.run_id = time.strftime("%Y%m%d-%H%M%S")
        names, todo, seen_dirs = set(), [], set()
        register = rs.plan_register_path()
        for name, qf, off, onr in a.queue:
            if name in names:
                raise SystemExit("queue %s twice" % name)
            names.add(name)
            qf = os.path.abspath(qf)
            sets = {"off": os.path.abspath(off), "on": os.path.abspath(onr)}
            for d in sets.values():
                if norm(d) in seen_dirs:
                    raise SystemExit("set dir %s named twice" % d)
                seen_dirs.add(norm(d))
                for n in ("set.json", "rows.jsonl"):
                    if os.path.exists(os.path.join(d, n)):
                        raise SystemExit("exists %s (a pool makes new sets)" % os.path.join(d, n))
            boards = rs.load_queue({"queue": qf})
            missing = [b["id"] for b in boards if not os.path.exists(b["pcb"])]
            if missing:
                raise SystemExit("%d boards missing, e.g. %s" % (len(missing), missing[:3]))
            probs = pinseed.preflight(man, proot, boards)   # 1.8: before any set or row exists
            if probs:
                raise SystemExit("pin %s, queue %s: %d problems; the pool does not start: %s" % (
                    man.get("pin_id"), name, len(probs), probs[:5]))
            order = job_order(boards)
            first = order[0][2] if order else "off"
            roots = rs.run_roots_of([sets["off"], sets["on"]], sets[first])
            # final JM 5.1 (M14): a plan that already ran on this board list is refused here, before anything exists
            probe = dict(self.base_cfg(sets[first], qf, self.arm_env[first]), run_id=self.run_id,
                         environment_id=env_id, pin={"id": man.get("pin_id"), "manifest_sha256": msha})
            rs.plan_line(a.plan, probe, sets[first], boards, False, a.rerun_of, a.rerun_cause,
                         registers=(register, os.path.join(sets[first], rs.PLAN_RUNS)), commit_of=lambda p: None,
                         run_roots=roots)
            todo.append((name, qf, sets, boards, order, roots))
        for sub in ("locks", "jobs", "logs"):
            os.makedirs(os.path.join(self.out, sub))
        self.free = list(range(a.slots))
        for name, qf, sets, boards, order, roots in todo:
            jo = [[sets[arm], b["id"]] for _, b, arm in order]
            cfgs = {arm: self.make_set(sets[arm], qf, self.arm_env[arm], boards, roots, jo) for arm in ("off", "on")}
            ap = rs.arm_problems(cfgs["off"], cfgs["on"])
            if ap:   # 5.6: the arms agree (they are made from one argument list; this is the check)
                raise SystemExit("the arms' set.json differ in %s (JUDGE_MERGED 5.6)" % ap)
            if cfgs["off"]["code_id"] != cfgs["on"]["code_id"]:
                raise SystemExit("the arms' code identities differ: %s" % rs.identity_diff(cfgs["off"]["code_id"],
                                                                                         cfgs["on"]["code_id"]))
            self.queues.append({"name": name, "queue": qf, "sets": sets, "boards": boards, "cfg": cfgs, "order": order,
                                "roots": roots})
        # R2-16: every arm's start line of the plan register, in one call per queue, before any job
        for q in self.queues:
            first = q["order"][0][2] if q["order"] else "off"
            arms = [(q["cfg"][first], q["sets"][first])] + [(q["cfg"][x], q["sets"][x]) for x in ("off", "on") if x != first]
            q["plan_lines"] = rs.plan_run_lines(a.plan, arms, q["boards"], register, a.rerun_of, a.rerun_cause)
        self.plan = []
        for q in self.queues:
            for k, b, arm in q["order"]:
                self.plan.append({"q": q["name"], "arm": arm, "id": b["id"], "board": b, "root": q["sets"][arm],
                                  "first": q["order"].index((k, b, arm)) % 2 == 0})
        c0 = self.queues[0]["cfg"]["off"]
        self.code_id = c0["code_id"]
        cmd = [sys.executable, os.path.abspath(__file__)] + list(sys.argv[1:])
        import jenv as jenv_mod   # RUN_RECORDS.md rule 1: the driver's own run record, before any job
        for q in self.queues:
            for arm in ("off", "on"):
                with open(os.path.join(q["sets"][arm], "driver.RUNARGS.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(jenv_mod.run_record(cmd, cwd=os.getcwd(), env=dict(os.environ), extra={
                        "run_id": self.run_id, "t": plat.now_utc(), "driver": "pool", "out": self.out})) + "\n")
        jdump(os.path.join(self.out, POOL_FILE), {
            "t": utc(), "run_id": self.run_id, "slots": a.slots, "threads": a.threads, "arm_env": self.arm_env,
            "environment_id": c0["environment_id"], "pin": c0["pin"], "template": c0["template"],
            "template_sha256": c0["template_sha256"], "plan": c0["plan"], "plan_sha256": c0["plan_sha256"],
            "code_id": self.code_id, "jenv": os.path.abspath(a.jenv), "pin_manifest": os.path.abspath(a.pin),
            "pin_root": proot, "template_arg": a.template, "timeout": a.timeout, "timeout_hard": a.timeout_hard,
            "mem": {"hard": a.mem_hard, "pw": a.mem_pw, "frac": a.mem_frac, "action": a.mem_action},
            "queues": [{"name": q["name"], "queue": q["queue"], "sets": q["sets"], "boards": len(q["boards"]),
                        "run_roots": q["roots"]} for q in self.queues],
            "order": [[p["q"], p["arm"], p["id"]] for p in self.plan], "run_env": run_env(os.environ),
            "run_set": os.path.join(HERE, "run_set.py"), "run_set_sha256": rs.sha256_file(os.path.join(HERE, "run_set.py")),
            "driver_sha256": rs.sha256_file(os.path.abspath(__file__)), "job_sha256": rs.sha256_file(JOB),
            "pcbr": a.pcbr, "pcbr_sha256": rs.sha256_file(a.pcbr), "budget_gb": self.budget, "host": socket.gethostname(),
            "pid": os.getpid()})
        with open(os.path.join(self.out, "pool.RUNARGS.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(jenv_mod.run_record(cmd, cwd=os.getcwd(), env=dict(os.environ), extra={
                "run_id": self.run_id, "t": plat.now_utc(), "driver": "pool"})) + "\n")
        self.led({"event": "run", "run_id": self.run_id, "roots": [r for q in self.queues for r in q["roots"]],
                  "code_id": self.code_id, "workers": a.slots, "pid": os.getpid(), "resume": False})
        self.log("plan: %d jobs over %d queues, %d slots x %d threads, budget %s GB" % (
            len(self.plan), len(self.queues), a.slots, a.threads, round(self.budget, 1) if self.budget else None))

    # ---- rule 6: the pre-start sample
    def foreign(self, job, slot, s):
        ln = dict(s, phase="pre", id=job["id"], slot=slot, run_id=self.run_id, q=job["q"], arm=job["arm"],
                  root=job["root"], own_pid=os.getpid())
        with self.xlock(job["root"]):
            with open(os.path.join(job["root"], self.rs.FOREIGN_LOG), "a", encoding="utf-8") as f:
                f.write(json.dumps(ln) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def quiet(self, job, slot):
        """Rule 6 lines 1-3: a timed job does not start while a guard is broken; every sample is a pre line. -> the
        quiet sample, or None when the run is stopping."""
        import quiet as quiet_mod
        while not self.stop:
            s = quiet_mod.sample(self.rs.QUIET_WINDOW_S, os.getpid())
            self.foreign(job, slot, s)
            if s.get("ok"):
                return s
            self.poll()
            time.sleep(1.0)
        return None

    # ---- one job
    def cap(self, b):
        return float(self.a.mem_hard if self.rs.is_hard(b) else self.a.mem_pw)

    def where(self, job):
        """The job's root in the ledger: the set dir, or a partner rerun's own dir (v2 F9, B) with set_root and partner."""
        if job.get("partner_root"):
            return {"root": job["partner_root"], "set_root": job["root"], "partner": True}
        return {"root": job["root"]}

    def start(self, job, slot, pre):
        key = (norm(job["root"]), job["id"])
        att = self.attempts.get(key, 0)
        self.attempts[key] = att + 1
        tagn = "%s__%s__%s__a%d" % (job["q"], job["arm"], job["id"], att)
        res = os.path.join(self.out, "jobs", tagn + ".json")
        pref = os.path.join(self.out, "jobs", tagn + ".pre.json")
        jdump(pref, pre)
        jlock = os.path.join(self.out, "locks", "j%d.lock" % slot)
        wlock = os.path.join(self.out, "locks", "w%d.lock" % slot)
        env = dict(os.environ)
        env["PCBR_KICAD_LOCK"] = jlock   # the judge step's KiCad lock: the worker's own
        cmd = [sys.executable, JOB, "work", "--root", job["root"], "--id", job["id"], "--slot", str(slot),
               "--lock", wlock, "--rows-lock", rows_lock_path(self.out, job["root"]), "--result", res,
               "--status", os.path.join(self.out, "jobs", tagn + ".status.json"), "--pre", pref,
               "--pool-pid", str(os.getpid())]
        if job.get("kind") == "partner":   # v2 F9, B: <set>/resume/<id>.r<k>, a new dir per partner rerun
            k = 1
            while os.path.exists(os.path.join(job["root"], "resume", "%s.r%d" % (job["id"], k))):
                k += 1
            job["partner_root"] = os.path.join(job["root"], "resume", "%s.r%d" % (job["id"], k))
            cmd += ["--partner-root", job["partner_root"]]
        lf = open(os.path.join(self.out, "logs", tagn + ".log"), "w", encoding="utf-8", errors="replace")
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, env=env, cwd=job["root"],
                             close_fds=True)
        lf.close()
        # L21: the job's creation time, read while p is un-waited (its pid cannot be reused yet); kill_running checks it
        job.update({"p": p, "pid_start": self.plat.proc_start(p.pid), "slot": slot, "t0": time.time(), "result": res,
                    "attempt": att})
        self.running[slot] = job
        self.led(dict({"event": "start", "run_id": self.run_id, "q": job["q"], "arm": job["arm"], "id": job["id"],
                       "attempt": att, "slot": slot}, **self.where(job), pid=p.pid, pre_t=pre.get("t"),
                      judge_lock=jlock, board_lock=wlock, load=loadavg(), cgroup_gb=cgroup_gb()))

    def finish(self, slot, rc):
        job = self.running.pop(slot)
        r = jload(job["result"], {}) or {}
        base = dict({"run_id": self.run_id, "q": job["q"], "arm": job["arm"], "id": job["id"], "attempt": job["attempt"],
                     "slot": slot}, **self.where(job))
        base.update({"pid": job["p"].pid, "rc": rc, "own_pid": r.get("own_pid"),
                     "wall_s": round(time.time() - job["t0"], 1), "load": loadavg(), "cgroup_gb": cgroup_gb()})
        if r.get("run_stop") is not None:   # the router's environment stop: no row; the run stops (v2 F9: resumed)
            self.led(dict(base, event="run_stop", recorded=False, stop=r.get("run_stop")))
            self.stopped = dict(r["run_stop"], q=job["q"], arm=job["arm"], id=job["id"])
            self.stop = True
        elif r.get("recorded"):
            kc = r.get("kcfg") or {}
            self.led(dict(base, event="end", recorded=True, error=r.get("error"), kinds=r.get("kinds"),
                          job_dir=r.get("job_dir"),
                          kcfg={k: {"path": v.get("path"), "listing_sha256": v.get("listing_sha256")} for k, v in kc.items()} or None,
                          environment_id=r.get("environment_id"), pin_check_ok=(r.get("pin_check") or {}).get("ok"),
                          mem_killed=r.get("mem_killed"), timed_out=r.get("timed_out"), peak_gb=r.get("peak_gb")))
        else:   # the job's process ended without a row: that arm's own failure, its kind-7 row comes from the close
            self.led(dict(base, event="abort", recorded=False, error=r.get("error"),
                          why=r.get("why") or "the job process ended without a row (rc %s)" % rc))
        if not job["first"]:   # the board's second job: its worker is free again
            self.free.append(slot)
            self.reserved -= self.cap(job["board"])
        self.log("end %s %s %s a%d slot %d rc %s recorded %s err %s" % (
            job["q"], job["arm"], job["id"][:40], job["attempt"], slot, rc, bool(r.get("recorded")),
            str(r.get("error"))[:80] if r.get("error") else None))
        job["rc"], job["res"] = rc, r
        return job

    def fits(self, cap):
        if self.budget is None or (not self.running and self.reserved <= 0):
            return True
        if self.reserved + cap > self.budget:
            return False
        free = self.plat.free_mem_gb()
        return free is None or free >= cap

    def poll(self):
        for slot in list(self.running):
            rc = self.running[slot]["p"].poll()
            if rc is not None:
                self.finish(slot, rc)

    def run_jobs(self, todo):
        """Strictly in the job order (5.6): the head job starts when its worker is ready (a board's first job: the free
        worker that waited longest and its memory cap fits; its second job: the first's worker, once the first ended)
        and the pre-start sample is quiet; no later job starts before it."""
        i = 0
        while (i < len(todo) or self.running) and not self.stop:
            self.poll()
            if self.stop:
                break
            slot = None
            if i < len(todo):
                j = todo[i]
                key = (j["q"], j["id"])
                if j["first"]:
                    if self.free and self.fits(self.cap(j["board"])):
                        slot = self.free[0]
                elif key in self.pair_slot and self.pair_slot[key] not in self.running:
                    slot = self.pair_slot[key]
            if slot is None:
                time.sleep(0.5)
                continue
            pre = self.quiet(j, slot)
            if pre is None:
                break
            if j["first"]:
                self.free.remove(slot)
                self.reserved += self.cap(j["board"])
                self.pair_slot[key] = slot
            self.start(j, slot, pre)
            i += 1

    def kill_running(self):
        """L21 (coordinator 11-17): each job's tree through plat.kill_tree with the creation time read at its start
        (once a job ended and was reaped its pid can be reused); every member is checked again just before its
        signal. A job with no creation time recorded is not killed, and a line names it."""
        for slot, j in list(self.running.items()):
            if j.get("pid_start") is None:
                self.log("slot %s: job pid %s has no creation time recorded: not killed" % (slot, j["p"].pid))
                continue
            self.plat.kill_tree(j["p"].pid, start=j["pid_start"], log=self.log)

    def write_stop(self, name, rec):
        for q in self.queues:
            for root in q["sets"].values():
                jdump(os.path.join(root, name), rec)
        jdump(os.path.join(self.out, name), rec)

    def on_term(self, signum, frame):
        self.log("signal %d: stopping, killing running jobs" % signum)
        self.stop = True
        killed = [[j["q"], j["arm"], j["id"]] for j in self.running.values()]
        self.kill_running()
        self.write_stop("STOPPED.json", {"t": utc(), "signal": signum, "killed": killed, "run_id": self.run_id})

    def signals(self):
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, self.on_term)

    def run(self):
        self.signals()
        self.setup()
        return self.go([dict(p) for p in self.plan])

    # ---- v2 F9: the resume of a stopped pool (final JM 5.3 "An interrupted run", JM:329; coordinator 11-17 13:1x: B)
    def void_all(self, diff, why):
        """VOID (v2 F9, counts as a look, v2 3.5): VOID.json in every set of the run, a void line in each set's ledger
        (no id) and one void event in the pool ledger; SystemExit. Rows are kept."""
        rs = self.rs
        d = {"t": self.plat.now_utc(), "run_id": self.run_id, "rule": "v2 F9 / JUDGE_MERGED 5.3 'An interrupted run' "
             "(AUDIT_MERGED M02), the shared pool", "diff": sorted(set(diff)), "why": why, "counts_as_a_look": True}
        roots = [r for q in self.queues for r in q["roots"]]
        for root in roots:
            jdump(os.path.join(root, rs.VOID_FILE), d)
            rs.append_jsonl(os.path.join(root, "box_done_%s.jsonl" % self.run_id),
                            {"run_id": self.run_id, "event": "void", "t": d["t"], "diff": d["diff"]})
        self.led({"event": "void", "run_id": self.run_id, "roots": roots, "diff": d["diff"], "why": why})
        raise SystemExit("the resume of %s cannot run under the run's code, pack, pin and environment (%s: %s): the run "
                         "is VOID and counts as a look (v2 F9); VOID.json written in %d sets" % (
                             self.out, ", ".join(d["diff"]), why, len(roots)))

    def resume(self, pj, cause):
        """v2 F9 (JM:329): only the jobs the ledger shows unfinished, under the run's tag, pack, pin, environment id,
        worker layout and limits (POOL.json and set.json; a difference in code, pack, pin or environment: VOID). A board
        with a job cut (in flight, or its first job ended and its second never started) runs again, both arms back to
        back on one worker in the board's arm order: an arm with no finished job from fresh (its partial boards/ and
        judge/ dirs moved to partial/<id>.r<k>/, listed); an arm whose job finished (a row, or an abort) as a partner
        rerun in its own dir and files (rows_resume.jsonl ...; JM:332's precedent): its first row, its files and its own
        failure stand. Boards never started run as planned. One resume event (cause, the stop's marker, partials,
        pairs), each set's resume line, every arm's plan line (resume), a run event; then the jobs in the job order."""
        rs, plat, a = self.rs, self.plat, self.a
        self.run_id = pj["run_id"]
        self.arm_env = pj["arm_env"]
        register = rs.plan_register_path()
        led = rs.read_jsonl(self.ledger)
        olds = {}
        for qj in pj["queues"]:
            boards = rs.load_queue({"queue": qj["queue"]})
            sets = qj["sets"]
            cfgs = {arm: jload(os.path.join(sets[arm], "set.json"), {}) or {} for arm in ("off", "on")}
            order = job_order(boards)
            self.queues.append({"name": qj["name"], "queue": qj["queue"], "sets": sets, "boards": boards, "cfg": cfgs,
                                "order": order, "roots": qj.get("run_roots") or sorted(sets.values())})
        # identity (VOID first, as run_set's f9_check): environment restorable, code / pack / pin / env the run's
        diff, why = [], []
        for q in self.queues:
            for arm in ("off", "on"):
                root, old = q["sets"][arm], q["cfg"][arm]
                new = self.base_cfg(root, q["queue"], self.arm_env[arm])
                try:
                    new.update(rs.scored_setup(a, root, q["boards"]))
                except rs.EnvNotRestored as e:
                    self.void_all(["environment"], "%s: %s" % (root, e))
                new["code_id"] = rs.code_identity(new, rs.code_info(), rs.package_sha256())
                d = rs.identity_diff(old.get("code_id"), new["code_id"])
                if old.get("env_pcbr") != new.get("env_pcbr"):
                    d.append("env_pcbr")
                for k in ("queue_sha256", "threads", "workers", "timeout", "timeout_hard", "mem_hard_gb", "mem_pw_gb",
                          "mem_frac", "mem_action", "env", "plan_sha256"):
                    if old.get(k) != new.get(k):
                        d.append(k)
                if d:
                    diff += d
                    why.append("%s: %s" % (root, sorted(set(d))))
                olds[root] = old
        if diff:
            self.void_all(diff, "between the run before the stop and the resume: " + "; ".join(why))
        if not (cause or "").strip():
            raise SystemExit("a resume names the stop's cause outside both arms (machine, link, session, disk, the slot "
                             "rule; v2 F9): give --resume-cause TEXT")
        # the jobs' states from the pool ledger
        starts, ends = {}, set()
        for e in led:
            sr = e.get("set_root") if e.get("partner") else e.get("root")
            if not sr or not e.get("id"):
                continue
            key = (norm(sr), e["id"])
            if e.get("event") == "start":
                starts.setdefault(key, []).append(e)
            elif e.get("event") in ("end", "abort"):
                ends.add((key, e.get("attempt"), bool(e.get("partner"))))
        def done(key, s):
            return (key, s.get("attempt"), bool(s.get("partner"))) in ends

        alive = [ss[-1]["pid"] for key, ss in starts.items()
                 if not done(key, ss[-1]) and ss[-1].get("pid") and plat.pid_alive(ss[-1]["pid"])]
        if alive:
            raise SystemExit("job processes of this pool still run (pids %s): stop them first (v2 F9: in-flight jobs run "
                             "again from fresh, their dirs moved aside)" % alive)

        def finished_fresh(key):   # the arm's own (not partner) job ended: its row or its own failure stands
            return any(done(key, s) for s in starts.get(key, []) if not s.get("partner"))
        stop = None
        for k in ("RUN_STOP", "FAILED", "STOPPED"):
            p = os.path.join(self.out, k + ".json")
            if os.path.exists(p):
                stop = {"marker": k, "record": jload(p)}
                break
        stop = stop or {"marker": "DIED", "record": None}
        todo, pairs, parts = [], [], []
        for q in self.queues:
            for i in range(0, len(q["order"]), 2):
                pair = q["order"][i:i + 2]
                keys = [(norm(q["sets"][arm]), b["id"]) for _, b, arm in pair]
                latest = [starts.get(key, [])[-1] if starts.get(key) else None for key in keys]
                if all(s is not None and done(key, s) for key, s in zip(keys, latest)):
                    continue   # finished: both arms' last jobs ended
                cut = any(s is not None for s in latest)
                jobs = []
                for (k_, b, arm), key in zip(pair, keys):
                    kind = "partner" if cut and finished_fresh(key) else "fresh"
                    j = {"q": q["name"], "arm": arm, "id": b["id"], "board": b, "root": q["sets"][arm],
                         "first": not jobs, "kind": kind}
                    jobs.append(j)
                    if cut and kind == "fresh":   # its partial dirs aside, kept and listed (JM:329)
                        root = q["sets"][arm]
                        n = 1
                        while os.path.exists(os.path.join(root, "partial", "%s.r%d" % (b["id"], n))):
                            n += 1
                        base = os.path.join(root, "partial", "%s.r%d" % (b["id"], n))
                        moved = {"id": b["id"], "root": root, "from": [], "to": []}
                        for src, name in ((os.path.join(root, "boards", b["id"]), "board"),
                                          (os.path.join(root, "judge", b["id"]), "judge")):
                            if os.path.exists(src):
                                os.makedirs(base, exist_ok=True)
                                os.replace(src, os.path.join(base, name))
                                moved["from"].append(src)
                                moved["to"].append(os.path.join(base, name))
                        if moved["from"]:
                            parts.append(moved)
                if cut:
                    pairs.append({"q": q["name"], "id": pair[0][1]["id"],
                                  "jobs": [{"arm": j["arm"], "root": j["root"], "kind": j["kind"]} for j in jobs]})
                todo += jobs
        roots = [r for q in self.queues for r in q["roots"]]
        line = {"run_id": self.run_id, "event": "resume", "t": plat.now_utc(), "cause": cause.strip(), "stop": stop}
        for root in roots:
            rs.append_jsonl(os.path.join(root, "box_done_%s.jsonl" % self.run_id),
                            dict(line, partials=[p for p in parts if norm(p["root"]) == norm(root)]))
        self.led(dict({k: v for k, v in line.items() if k != "t"}, roots=roots, partials=parts, pairs=pairs))
        for name in ("RUN_STOP.json", "FAILED.json", "STOPPED.json"):
            for d in [self.out] + roots:
                p = os.path.join(d, name)
                if os.path.exists(p):
                    os.replace(p, p + ".prev")
        for q in self.queues:   # the plan register: every arm's resume line (it continues its root's start)
            first = q["order"][0][2] if q["order"] else "off"
            for arm in [first] + [x for x in ("off", "on") if x != first]:
                root = q["sets"][arm]
                ln = rs.plan_line(q["cfg"][arm].get("plan") or a.plan, q["cfg"][arm], root, q["boards"], True,
                                  registers=(register, os.path.join(root, rs.PLAN_RUNS)),
                                  run_roots=q["cfg"][arm].get("run_roots"))
                rs.plan_write(ln, root, register)
        for key, ss in starts.items():
            self.attempts[key] = len(ss)
        self.free = list(range(a.slots))
        self.code_id = self.queues[0]["cfg"]["off"].get("code_id")
        pj = dict(pj, pid=os.getpid(), resumes=(pj.get("resumes") or []) + [{"t": utc(), "cause": cause.strip(),
                                                                              "stop": stop["marker"], "pid": os.getpid()}])
        jdump(os.path.join(self.out, POOL_FILE), pj)
        self.led({"event": "run", "run_id": self.run_id, "roots": roots, "code_id": self.code_id, "workers": a.slots,
                  "pid": os.getpid(), "resume": True})
        self.log("resume %s: %d jobs (%d pairs cut, %d partial dirs), stop %s" % (
            self.run_id, len(todo), len(pairs), len(parts), stop["marker"]))
        return todo

    def go(self, todo):
        self.run_jobs(todo)
        if self.stopped is not None:   # v2 F9: the run is resumed; no close step, tables or DONE.json
            killed = [[j["q"], j["arm"], j["id"]] for j in self.running.values()]
            self.kill_running()
            rec = {"run_id": self.run_id, "rc": self.rs.RUN_STOP_RC, "t": utc(), "stop": self.stopped, "killed": killed}
            self.write_stop(self.rs.RUN_STOP_FILE, rec)
            self.log("run stopped for its environment (%s); %s" % (self.stopped.get("stop"), self.rs.RUN_STOP_FILE))
            return self.rs.RUN_STOP_RC
        if self.stop:
            self.log("stopped; no DONE (an interrupted run is resumed, v2 F9)")
            return 3
        fin = {}
        for q in self.queues:
            for arm in ("off", "on"):
                res = os.path.join(self.out, "jobs", "finish__%s__%s.json" % (q["name"], arm))
                rc = subprocess.run([sys.executable, JOB, "finish", "--root", q["sets"][arm], "--result", res],
                                    stdin=subprocess.DEVNULL, cwd=q["sets"][arm], env=dict(os.environ)).returncode
                fin["%s_%s" % (q["name"], arm)] = {"rc": rc, "result": jload(res)}
        self.report(fin)
        return 0 if all(v["rc"] == 0 for v in fin.values()) else 1

    def report(self, fin):
        import bench
        per = {}
        for q in self.queues:
            for arm in ("off", "on"):
                rows, _ = bench.load_rows(os.path.join(q["sets"][arm], "rows.jsonl"))
                k7 = [i for i, r in rows.items() if "missing board" in (r.get("kinds") or [])]
                err = [i for i, r in rows.items() if r.get("error") and i not in k7]
                per["%s_%s" % (q["name"], arm)] = {"root": q["sets"][arm], "rows": len(rows), "error_rows": len(err),
                                                   "error_ids": sorted(err), "kind7_rows": len(k7), "kind7_ids": sorted(k7),
                                                   "finish": fin.get("%s_%s" % (q["name"], arm))}
        led = [json.loads(x) for x in open(self.ledger, encoding="utf-8") if x.strip()]
        ends = [e for e in led if e.get("event") in ("end", "abort") and (e.get("error") or not e.get("recorded"))]
        out = {"t": utc(), "out": self.out, "ledger": self.ledger, "sets": per,
               "jobs_with_error_or_no_row": [{k: e.get(k) for k in ("q", "arm", "id", "attempt", "slot", "rc", "event",
                                                                    "recorded", "error", "t")} for e in ends]}
        jdump(os.path.join(self.out, "POOL_DONE.json"), out)
        md = ["# Pool: %s" % self.out, "",
              "Per set: rows / error rows (not kind 7) / kind-7 rows: %s." % "; ".join(
                  "%s %d / %d / %d" % (k, v["rows"], v["error_rows"], v["kind7_rows"]) for k, v in per.items()),
              "", "| queue | arm | board | slot | rc | row written | error |", "|---|---|---|---|---|---|---|"]
        for e in ends:
            md.append("| %s | %s | %s | %s | %s | %s | %s |" % (e["q"], e["arm"], e["id"][:40], e["slot"], e.get("rc"),
                                                                 "yes" if e.get("recorded") else "no",
                                                                 str(e.get("error") or e.get("why"))[:120]))
        with open(os.path.join(self.out, "POOL.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        self.log("POOL DONE", json.dumps({k: [v["rows"], v["error_rows"], v["kind7_rows"]] for k, v in per.items()}))


def pool_alive(out):
    pj = jload(os.path.join(out, POOL_FILE), {}) or {}
    pid = pj.get("pid")
    if not pid or os.path.exists(os.path.join(out, "POOL_DONE.json")):
        return None
    rs = import_run_set()
    if not rs.plat.pid_alive(pid):
        return None
    cl = rs.plat.proc_cmdline(pid) if not rs.plat.IS_WIN else None
    if cl is not None and not any(x.endswith("pool.py") for x in cl):
        return None
    return pid


def cmd_close(a):
    """5.3's close step on every set of POOL.json (a pool whose driver died; after a finished pool it writes nothing).
    v2 F9 (JM 5.3): a set the router's environment stop ended, a VOID set, or a planned set with a board left to start
    is not closed (rc 1; nothing is written in any set): an interrupted run is resumed."""
    out = os.path.abspath(a.out)
    if pool_alive(out):
        print("pool driver still running (pid %s); not closed" % pool_alive(out))
        return 1
    rs = import_run_set()
    pj = jload(os.path.join(out, POOL_FILE))
    if not pj:
        raise SystemExit("no %s in %s" % (POOL_FILE, out))
    sets = [("%s_%s" % (q["name"], arm), root) for q in pj.get("queues") or [] for arm, root in sorted((q.get("sets") or {}).items())]
    why = []
    if os.path.exists(os.path.join(out, rs.RUN_STOP_FILE)):
        why.append("the run stopped for its environment (%s): resume it" % os.path.join(out, rs.RUN_STOP_FILE))
    for lab, root in sets:
        if os.path.exists(os.path.join(root, rs.VOID_FILE)):
            why.append("%s is VOID (%s)" % (lab, os.path.join(root, rs.VOID_FILE)))
            continue
        cfg = jload(os.path.join(root, "set.json"), {}) or {}
        if cfg.get("plan"):
            left = rs.unfinished(root, cfg)
            if left:
                why.append("%s has a plan and %d unfinished boards (%s)" % (lab, len(left), left[:10]))
    if why:
        print("not closed (v2 F9, JUDGE_MERGED 5.3: an interrupted run is resumed, and the close step writes kind-7 rows "
              "only when the resume has nothing left to start): %s" % "; ".join(why))
        return 1
    closed = {lab: rs.close_set(root) for lab, root in sets}
    print(json.dumps({"out": out, "closed": closed}))
    return 0


def cmd_resume(a):
    """v2 F9: the resume of a stopped pool (Pool.resume) under POOL.json's arguments; refused while the pool runs, after
    it finished, or for a VOID or closed set."""
    out = os.path.abspath(a.out)
    pj = jload(os.path.join(out, POOL_FILE))
    if not pj:
        raise SystemExit("no %s in %s" % (POOL_FILE, out))
    if pool_alive(out):
        print("pool driver still running (pid %s); not resumed" % pool_alive(out))
        return 1
    if os.path.exists(os.path.join(out, "POOL_DONE.json")):
        raise SystemExit("the pool finished (%s): nothing to resume" % os.path.join(out, "POOL_DONE.json"))
    rs = import_run_set()
    for q in pj.get("queues") or []:
        for root in (q.get("sets") or {}).values():
            rs.refuse_void(root)
            rs.refuse_closed(root)
    m = pj.get("mem") or {}
    ns = argparse.Namespace(out=out, pcbr=pj["pcbr"], slots=pj["slots"], threads=pj["threads"], jenv=pj["jenv"],
                            pin=pj["pin_manifest"], pin_root=pj.get("pin_root"), template=pj.get("template_arg"),
                            plan=pj["plan"], rerun_of=None, rerun_cause=None, env=[], on_env=[], timeout=pj["timeout"],
                            timeout_hard=pj["timeout_hard"], mem_hard=m.get("hard"), mem_pw=m.get("pw"),
                            mem_frac=m.get("frac"), mem_action=m.get("action"))
    p = Pool(ns)
    p.signals()
    todo = p.resume(pj, a.resume_cause)
    return p.go(todo)


def cmd_steps(a):
    """kicad_watch.sh's tsv with queue, arm, id, attempt and slot from the ledger (by the work or judge dir in the argv)."""
    out = os.path.abspath(a.out)
    led = [json.loads(x) for x in open(os.path.join(out, LEDGER), encoding="utf-8") if x.strip()]
    starts = [e for e in led if e.get("event") == "start"]
    rows = []
    with open(a.tsv, encoding="utf-8", errors="replace") as f:
        head = f.readline().rstrip("\n").split("\t")
        for ln in f:
            v = ln.rstrip("\n").split("\t")
            if len(v) < len(head):
                continue
            d = dict(zip(head, v))
            hit = None
            for s in starts:
                # the job's work or judge dir named in the argv, followed by a separator, a space or the end
                for x in (os.path.join(s["root"], "boards", s["id"]), os.path.join(s["root"], "judge", s["id"])):
                    if any(x + c in d["args"] for c in ("/", "\\", " ")) or d["args"].endswith(x):
                        if s["t"] <= d["seen_utc"]:
                            hit = s
            d.update({"q": hit and hit["q"], "arm": hit and hit["arm"], "id": hit and hit["id"],
                      "attempt": hit and hit.get("attempt"), "slot": hit and hit["slot"]})
            d["step"] = ("signoff" if "signoff.py" in d["args"] else "ingest") + (
                " " + d["args"].split("ingest.py", 1)[1].split()[0] if "ingest.py " in d["args"] else "")
            rows.append(d)
    dst = os.path.join(out, a.dst)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("order\tseen_utc\tstart\tq\tarm\tid\tattempt\tslot\tstep\tload1\tcgroup_gb\tpid\n")
        for k, d in enumerate(rows):
            f.write("\t".join(str(x) for x in (k, d["seen_utc"], d["start"], d["q"], d["arm"], d["id"], d["attempt"],
                                               d["slot"], d["step"], d["load1"], d["cgroup_gb"], d["pid"])) + "\n")
    un = sum(1 for d in rows if d["arm"] is None)
    print("KiCad steps %d (not matched to a job %d) -> %s" % (len(rows), un, dst))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="pool.py")
    sub = ap.add_subparsers(dest="mode")
    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--pcbr", required=True)
    r.add_argument("--slots", type=int, required=True)
    r.add_argument("--threads", type=int, default=4)
    r.add_argument("--queue", nargs=4, action="append", required=True, metavar=("NAME", "QUEUE", "OFF_SET", "ON_SET"))
    r.add_argument("--jenv")
    r.add_argument("--pin")
    r.add_argument("--pin-root")
    r.add_argument("--template")
    r.add_argument("--plan")
    r.add_argument("--rerun-of")
    r.add_argument("--rerun-cause")
    r.add_argument("--env", action="append", default=[])
    r.add_argument("--on-env", action="append", default=[])
    r.add_argument("--timeout", type=int)
    r.add_argument("--timeout-hard", type=int)
    r.add_argument("--mem-hard", type=float, default=6.0)
    r.add_argument("--mem-pw", type=float, default=2.0)
    r.add_argument("--mem-frac", type=float, default=0.85)
    r.add_argument("--mem-action", choices=["kill", "log"], default="kill")
    c = sub.add_parser("close")
    c.add_argument("--out", required=True)
    rr = sub.add_parser("resume")
    rr.add_argument("--out", required=True)
    rr.add_argument("--resume-cause")
    s = sub.add_parser("steps")
    s.add_argument("--out", required=True)
    s.add_argument("--tsv", required=True)
    s.add_argument("--dst", default="KICAD_STEPS.tsv")
    a = ap.parse_args(argv)
    if a.mode == "run":
        if not a.jenv or not a.pin or not a.plan:
            raise SystemExit("pool.py runs scored jobs only: give --jenv (JUDGE_MERGED 3.8), --pin (1.8) and --plan "
                             "(5.1 'A table run has a plan', the gate text or the table plan)")
        if not os.path.isfile(a.plan):
            raise SystemExit("no plan file %s" % a.plan)
        if bool(a.rerun_of) != bool((a.rerun_cause or "").strip()):
            raise SystemExit("--rerun-of and --rerun-cause go together (JUDGE_MERGED 5.1)")
        a.pcbr = os.path.abspath(a.pcbr)
        if not os.path.exists(a.pcbr):
            raise SystemExit("no pcbr binary " + a.pcbr)
        return Pool(a).run()
    if a.mode == "close":
        return cmd_close(a)
    if a.mode == "resume":
        return cmd_resume(a)
    if a.mode == "steps":
        return cmd_steps(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
