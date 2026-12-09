"""t2r_pool.py (G, 11-16): T2R's shared-pool driver. One run environment for both arms (director 11-15 ~22:10,
design/FABFLOOR_LEAKWL_FABLE.md, judge cb5d7f9; the design the coordinator approved 11-16):
  - one pool of slots for both arms. The jobs alternate off / on board by board: board k runs off then on for even k
    and on then off for odd k, boards largest first (as run_set). A free slot (the lowest that has waited longest, as
    run_set's free list) takes the next job that fits in memory (run_set's admission rule). No arm has its own workers,
    locks or start time;
  - every job is its own process (t2r_job.py) with its arm's env and fresh copies of the one KiCad config template.
    The template is a byte copy of /root/pcbr/xdg/config whose listing hash (start_lock.sh's) must be the expected
    one (d9c873407d0423a8). Per job, in a new dir <out>/kcfg/<arm>/<queue>/<id>[.r<n>]: board/config/kicad (the board
    process's, as run_set's kcfg/wK) and judge/config (the judge step's, as start_lock.sh's judgecfg/<set>), each with
    an empty cache, each checked against the template;
  - rows go through the tag's unedited run_set.Driver.work into the arm's set dir, which has the layout of a run_set set;
  - the T2R error rule (FABFLOOR_LEAKWL_FABLE.md, 48c1433). After the pass, every error row (a row with `error`, or a
    job that left no row) is rerun alone (nothing else in the pool), at most 2 times, each time with fresh template
    copies. The board's old work and judge dirs are renamed <id>.err<n> first (kept, not deleted), so the rerun starts
    clean; the rerun row is appended (bench.load_rows: the last row of an id wins). A board that still errors is
    dropped from both arms and named; more than 5 dropped over all queues of the run: VOID;
  - LEDGER.jsonl: per job start and end: queue, arm, id, attempt, slot, config dir, the listing hash of its copies,
    job pid, UTC, load and cgroup GB at start and end, rc, the row's error, the peak GB;
  - each set ends as run_set's does (t2r_job.py finish: bench.write_tables, the backstop column, DONE.json); then
    POOL_DONE.json and POOL.md (error counts per arm before and after the reruns, an imbalance flag for the checker,
    the dropped boards, VOID).

  python t2r_pool.py run --out DIR --code TAG --pcbr BIN --slots N --threads T --template DIR --template-hash H16
      --queue NAME QUEUE.json OFF_SET_DIR ON_SET_DIR [--queue ...] --env K=V ... --on-env K=V ...
      [--timeout 3600 --timeout-hard 3600 --mem-hard 6 --mem-pw 2 --mem-frac 0.85 --mem-action kill --retries 2]
  python t2r_pool.py steps --out DIR --tsv kicad_steps.tsv       (KiCad step log joined with the ledger: arm, slot)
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
import time

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = os.path.join(HERE, "t2r_job.py")
VOID_DROPS = 5
ENV_RE_K = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ENV_RE_V = re.compile(r"^[A-Za-z0-9_.,:/+@-]*$")   # run_set start's rule for --env values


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


def listing_py(d):
    """sha256 over the sorted (relpath, size, sha256) of every regular file under d (our own copies' check)."""
    out = []
    for dp, dn, fn in os.walk(d):
        dn.sort()
        for n in sorted(fn):
            p = os.path.join(dp, n)
            if os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as f:
                    out.append("%s %d %s" % (hashlib.sha256(f.read()).hexdigest(), os.path.getsize(p), os.path.relpath(p, d)))
    out.sort()
    return hashlib.sha256("\n".join(out).encode()).hexdigest()[:16], len(out)


def listing_bash(d):
    """start_lock.sh's listing and its hash (sha256 of `echo "$lst"`), run by bash itself so sort order and format
    are the same."""
    sh = ('cd "$1" && find . -type f | sort | while read f; do echo "$(sha256sum "$f" | cut -c1-64) $(stat -c %s "$f") $f"; done')
    lst = subprocess.run(["bash", "-c", sh, "_", d], capture_output=True, text=True, check=True).stdout.rstrip("\n")
    return lst, hashlib.sha256((lst + "\n").encode()).hexdigest()[:16]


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


class Pool:
    def __init__(self, a):
        self.a = a
        self.out = os.path.abspath(a.out)
        sys.path.insert(0, os.path.join(a.code, "box"))
        import run_set  # the tag's (for set.json, the queue, caps); not edited
        self.rs = run_set
        self.plat = run_set.plat
        self.stop = False
        self.running = {}   # slot -> job
        self.free = list(range(a.slots))
        self.reserved = 0.0
        lim = self.plat.mem_limit_gb()
        self.budget = lim * a.mem_frac if lim else None
        self.ledger = os.path.join(self.out, "LEDGER.jsonl")
        self.queues = []    # {name, queue, sets: {off: dir, on: dir}, boards}

    def log(self, *x):
        print(utc(), *x, flush=True)

    def led(self, rec):
        rec = dict(rec, t=utc())
        with open(self.ledger, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    # ---- setup
    def make_template(self):
        src = os.path.abspath(self.a.template)
        dst = os.path.join(self.out, "template", "config")
        shutil.copytree(src, dst, symlinks=True)
        ls, hs = listing_bash(src)
        ld, hd = listing_bash(dst)
        if ls != ld:
            raise SystemExit("template copy differs from %s (listing)" % src)
        if hd != self.a.template_hash:
            raise SystemExit("template listing hash %s, expected %s" % (hd, self.a.template_hash))
        self.tpl = dst
        self.tpl_judge = listing_py(dst)
        self.tpl_board = listing_py(os.path.join(dst, "kicad"))
        with open(os.path.join(self.out, "template", "CONFIG.txt"), "w", encoding="utf-8") as f:
            f.write("template %s copied from %s at %s; start_lock listing hash %s (expected %s)\n%s\n" % (
                dst, src, utc(), hd, self.a.template_hash, ld))
        self.log("template", dst, "hash", hd, "files", self.tpl_judge[1])

    def make_set(self, root, queue, env, boards):
        rs, plat = self.rs, self.plat
        if os.path.exists(root):
            raise SystemExit("exists " + root)
        os.makedirs(root)
        commit, tag = rs.code_commit()
        a = self.a
        cfg = {"env": env or None, "queue": queue, "queue_sha256": rs.sha256_file(queue), "pcbr": a.pcbr,
               "pcbr_sha256": rs.sha256_file(a.pcbr), "workers": a.slots, "threads": a.threads, "layers": None, "only": None,
               "only_file": None, "limit": None, "redo": False, "from_stage": None, "limits": None, "timeout": a.timeout,
               "timeout_hard": a.timeout_hard, "fr": None, "results": None, "title": os.path.basename(root),
               "mem_hard_gb": a.mem_hard, "mem_pw_gb": a.mem_pw, "mem_frac": a.mem_frac, "mem_action": a.mem_action,
               "code": rs.CODE, "commit": commit, "tag": tag, "python": sys.executable,
               "run_id": time.strftime("%Y%m%d-%H%M%S"), "created": plat.now_utc(), "host": socket.gethostname(),
               "cpus": plat.cpu_count(), "mem_limit_gb": plat.mem_limit_gb(), "pids_max": plat.pids_max(),
               "pids_current": plat.pids_current(), "total": len(boards),
               "t2r_pool": {"out": self.out, "slots": a.slots, "driver_sha256": rs.sha256_file(os.path.abspath(__file__)),
                            "job_sha256": rs.sha256_file(JOB), "note": "workers = the pool's slots, shared by both arms"}}
        self.rs.jdump(os.path.join(root, "set.json"), cfg)
        return cfg

    def setup(self):
        a, rs, plat = self.a, self.rs, self.plat
        if os.path.exists(self.out):
            raise SystemExit("exists " + self.out)
        for sub in ("locks", "jobs", "logs", "kcfg"):
            os.makedirs(os.path.join(self.out, sub))
        common, on = parse_env(a.env, "--env"), parse_env(a.on_env, "--on-env")
        clash = set(common) & set(on)
        if clash:
            raise SystemExit("--on-env repeats --env keys %s" % sorted(clash))
        self.arm_env = {"off": dict(common), "on": dict(common, **on)}
        pm, pc = plat.pids_max(), plat.pids_current()
        need = a.slots * (a.threads + 60)
        if pm and pc is not None and pc + need > 0.6 * pm:
            raise SystemExit("pids: %d used + %d needed > 60%% of pids.max %d" % (pc, need, pm))
        if a.slots * a.threads > 2 * plat.cpu_count():
            raise SystemExit("slots x threads = %d > 2 x %d cpus" % (a.slots * a.threads, plat.cpu_count()))
        self.make_template()
        names = set()
        for name, qf, off, onr in a.queue:
            if name in names:
                raise SystemExit("queue %s twice" % name)
            names.add(name)
            qf = os.path.abspath(qf)
            boards = rs.load_queue({"queue": qf})
            missing = [b["id"] for b in boards if not os.path.exists(b["pcb"])]
            if missing:
                raise SystemExit("%d boards missing, e.g. %s" % (len(missing), missing[:3]))
            sets = {"off": os.path.abspath(off), "on": os.path.abspath(onr)}
            cfgs = {arm: self.make_set(sets[arm], qf, self.arm_env[arm], boards) for arm in ("off", "on")}
            boards.sort(key=lambda b: -(os.path.getsize(b["pcb"]) if os.path.exists(b["pcb"]) else 0))   # as run_set
            self.queues.append({"name": name, "queue": qf, "sets": sets, "boards": boards, "cfg": cfgs})
        plan = []
        for q in self.queues:
            for k, b in enumerate(q["boards"]):
                for arm in (("off", "on") if k % 2 == 0 else ("on", "off")):
                    plan.append({"q": q["name"], "arm": arm, "id": b["id"], "board": b, "root": q["sets"][arm]})
        self.plan = plan
        jdump(os.path.join(self.out, "PLAN.json"), {
            "t": utc(), "slots": a.slots, "threads": a.threads, "arm_env": self.arm_env, "template": self.tpl,
            "template_hash": a.template_hash, "queues": [{"name": q["name"], "queue": q["queue"], "sets": q["sets"],
                                                          "boards": len(q["boards"])} for q in self.queues],
            "order": [[p["q"], p["arm"], p["id"]] for p in plan],
            "run_set": os.path.join(a.code, "box", "run_set.py"), "run_set_sha256": rs.sha256_file(os.path.join(a.code, "box", "run_set.py")),
            "driver_sha256": rs.sha256_file(os.path.abspath(__file__)), "job_sha256": rs.sha256_file(JOB),
            "pcbr": a.pcbr, "pcbr_sha256": rs.sha256_file(a.pcbr), "budget_gb": self.budget, "host": socket.gethostname()})
        self.log("plan: %d jobs over %d queues, %d slots x %d threads, budget %s GB" % (
            len(plan), len(self.queues), a.slots, a.threads, round(self.budget, 1) if self.budget else None))

    # ---- one job
    def fresh_copies(self, job):
        d = os.path.join(self.out, "kcfg", job["arm"], job["q"], job["id"] + (".r%d" % job["attempt"] if job["attempt"] else ""))
        if os.path.exists(d):
            raise RuntimeError("config dir exists " + d)
        shutil.copytree(os.path.join(self.tpl, "kicad"), os.path.join(d, "board", "config", "kicad"), symlinks=True)
        shutil.copytree(self.tpl, os.path.join(d, "judge", "config"), symlinks=True)
        os.makedirs(os.path.join(d, "board", "cache"))
        os.makedirs(os.path.join(d, "judge", "cache"))
        hb = listing_py(os.path.join(d, "board", "config", "kicad"))
        hj = listing_py(os.path.join(d, "judge", "config"))
        if hb != self.tpl_board or hj != self.tpl_judge:
            raise RuntimeError("fresh copy differs from the template: board %s / %s, judge %s / %s" % (hb, self.tpl_board, hj, self.tpl_judge))
        return d, hb[0], hj[0]

    def start(self, job, slot):
        a = self.a
        kc, hb, hj = self.fresh_copies(job)
        tagn = "%s__%s__%s__a%d" % (job["q"], job["arm"], job["id"], job["attempt"])
        res = os.path.join(self.out, "jobs", tagn + ".json")
        env = dict(os.environ)
        env["PCBR_KICAD_LOCK"] = os.path.join(self.out, "locks", "j%d.lock" % slot)
        env["XDG_CONFIG_HOME"] = os.path.join(kc, "judge", "config")
        env["XDG_CACHE_HOME"] = os.path.join(kc, "judge", "cache")
        cmd = [sys.executable, JOB, "work", "--code", a.code, "--root", job["root"], "--id", job["id"], "--slot", str(slot),
               "--board-kc", os.path.join(kc, "board"), "--lock", os.path.join(self.out, "locks", "w%d.lock" % slot),
               "--rows-lock", os.path.join(self.out, "locks", "rows_%s.lock" % os.path.basename(job["root"])),
               "--result", res, "--status", os.path.join(self.out, "jobs", tagn + ".status.json")]
        lf = open(os.path.join(self.out, "logs", tagn + ".log"), "w", encoding="utf-8", errors="replace")
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, env=env, cwd=job["root"],
                             close_fds=True)
        lf.close()
        cap = float(a.mem_hard if self.rs.is_hard(job["board"]) else a.mem_pw)
        job.update({"p": p, "slot": slot, "t0": time.time(), "cap": cap, "kc": kc, "result": res})
        self.reserved += cap
        self.running[slot] = job
        self.led({"event": "start", "q": job["q"], "arm": job["arm"], "id": job["id"], "attempt": job["attempt"], "slot": slot,
                  "config_dir": kc, "board_cfg_hash": hb, "judge_cfg_hash": hj, "template_hash": a.template_hash,
                  "pid": p.pid, "load": loadavg(), "cgroup_gb": cgroup_gb(), "root": job["root"]})

    def finish(self, slot, rc):
        job = self.running.pop(slot)
        self.reserved -= job["cap"]
        self.free.append(slot)
        r = jload(job["result"], {}) or {}
        job["rc"], job["res"] = rc, r
        self.led({"event": "end", "q": job["q"], "arm": job["arm"], "id": job["id"], "attempt": job["attempt"], "slot": slot,
                  "config_dir": job["kc"], "pid": job["p"].pid, "rc": rc, "recorded": r.get("recorded"),
                  "error": r.get("error"), "mem_killed": r.get("mem_killed"), "timed_out": r.get("timed_out"),
                  "peak_gb": r.get("peak_gb"), "wall_s": round(time.time() - job["t0"], 1), "load": loadavg(),
                  "cgroup_gb": cgroup_gb()})
        self.log("end %s %s %s a%d slot %d rc %s err %s" % (job["q"], job["arm"], job["id"][:40], job["attempt"], slot, rc,
                                                            str(r.get("error"))[:80] if r.get("error") else None))
        return job

    def fits(self, cap):
        if self.budget is None or not self.running:
            return True
        if self.reserved + cap > self.budget:
            return False
        free = self.plat.free_mem_gb()
        return free is None or free >= cap

    def run_jobs(self, todo, alone=False):
        """Run `todo` in order on the pool (alone: one at a time). Returns the finished jobs."""
        done = []
        todo = list(todo)
        while (todo or self.running) and not self.stop:
            for slot in list(self.running):
                rc = self.running[slot]["p"].poll()
                if rc is not None:
                    done.append(self.finish(slot, rc))
            started = False
            if todo and self.free and not (alone and self.running):
                for i, j in enumerate(todo):
                    cap = float(self.a.mem_hard if self.rs.is_hard(j["board"]) else self.a.mem_pw)
                    if self.fits(cap):
                        todo.pop(i)
                        self.start(j, self.free.pop(0))
                        started = True
                        break
            if not started:
                time.sleep(1)
        return done

    def on_term(self, signum, frame):
        self.log("signal %d: stopping, killing running jobs" % signum)
        self.stop = True
        for slot, j in list(self.running.items()):
            self.plat.kill_tree(j["p"].pid)
        jdump(os.path.join(self.out, "STOPPED.json"), {"t": utc(), "signal": signum,
                                                        "killed": [[j["q"], j["arm"], j["id"]] for j in self.running.values()]})

    # ---- after the pass
    def last_rows(self, root):
        import bench
        return bench.load_rows(os.path.join(root, "rows.jsonl"))[0]

    def errors_now(self):
        """(q, arm, id) whose current row is an error row, or that have no row."""
        out = []
        for q in self.queues:
            for arm in ("off", "on"):
                rows = self.last_rows(q["sets"][arm])
                for b in q["boards"]:
                    r = rows.get(b["id"])
                    if r is None or r.get("error"):
                        out.append((q["name"], arm, b["id"], "no row" if r is None else str(r.get("error"))[:300]))
        return out

    def set_aside(self, root, bid, n):
        """The failed attempt's work and judge dirs renamed <id>.err<n> (kept), so the rerun starts clean."""
        moved = []
        for sub in ("boards", "judge"):
            src = os.path.join(root, sub, bid)
            if os.path.exists(src):
                dst = src + ".err%d" % n
                if os.path.exists(dst):
                    raise RuntimeError("exists " + dst)
                os.rename(src, dst)
                moved.append(dst)
        return moved

    def run(self):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, self.on_term)
        self.setup()
        jobs = [dict(p, attempt=0) for p in self.plan]
        self.run_jobs(jobs)
        before = self.errors_now() if not self.stop else []
        reruns = []
        for n in range(1, self.a.retries + 1):
            if self.stop:
                break
            errs = self.errors_now()
            if not errs:
                break
            for qn, arm, bid, why in errs:
                if self.stop:
                    break
                q = [x for x in self.queues if x["name"] == qn][0]
                b = [x for x in q["boards"] if x["id"] == bid][0]
                moved = self.set_aside(q["sets"][arm], bid, n)
                self.led({"event": "rerun", "q": qn, "arm": arm, "id": bid, "attempt": n, "why": why, "set_aside": moved})
                self.run_jobs([{"q": qn, "arm": arm, "id": bid, "board": b, "root": q["sets"][arm], "attempt": n}], alone=True)
                reruns.append({"q": qn, "arm": arm, "id": bid, "attempt": n, "why": why})
        if self.stop:
            self.log("stopped; no DONE")
            return 3
        after = self.errors_now()
        fin = {}
        for q in self.queues:
            for arm in ("off", "on"):
                res = os.path.join(self.out, "jobs", "finish__%s__%s.json" % (q["name"], arm))
                rc = subprocess.run([sys.executable, JOB, "finish", "--code", self.a.code, "--root", q["sets"][arm], "--result", res],
                                    stdin=subprocess.DEVNULL, cwd=q["sets"][arm], env=dict(os.environ)).returncode
                fin["%s_%s" % (q["name"], arm)] = {"rc": rc, "result": jload(res)}
        self.report(before, after, reruns, fin)
        return 0

    def report(self, before, after, reruns, fin):
        per = {}
        for q in self.queues:
            for arm in ("off", "on"):
                per["%s_%s" % (q["name"], arm)] = {
                    "before": sum(1 for e in before if e[0] == q["name"] and e[1] == arm),
                    "after": sum(1 for e in after if e[0] == q["name"] and e[1] == arm)}
        flags = []
        for q in self.queues:
            o, n = per[q["name"] + "_off"]["before"], per[q["name"] + "_on"]["before"]
            if o != n and max(o, n) >= 3:
                flags.append("%s: error rows before the reruns off %d vs on %d (flag for the checker)" % (q["name"], o, n))
        dropped = sorted({(e[0], e[2]) for e in after})
        led = [json.loads(l) for l in open(self.ledger, encoding="utf-8") if l.strip()]
        ends = [e for e in led if e["event"] == "end"]
        err_detail = []
        for e in ends:
            if e.get("error") or not e.get("recorded"):
                st = [s for s in led if s["event"] == "start" and s["q"] == e["q"] and s["arm"] == e["arm"]
                      and s["id"] == e["id"] and s["attempt"] == e["attempt"]]
                st = st[-1] if st else {}
                err_detail.append({"q": e["q"], "arm": e["arm"], "id": e["id"], "attempt": e["attempt"], "slot": e["slot"],
                                   "start": st.get("t"), "end": e["t"], "load_start": st.get("load"), "load_end": e.get("load"),
                                   "cgroup_gb_start": st.get("cgroup_gb"), "cgroup_gb_end": e.get("cgroup_gb"),
                                   "peak_gb": e.get("peak_gb"), "rc": e.get("rc"), "error": e.get("error")})
        out = {"t": utc(), "errors_per_arm": per, "imbalance_flags": flags, "reruns": reruns,
               "dropped": [{"q": q, "id": i} for q, i in dropped], "n_dropped": len(dropped),
               "void": len(dropped) > VOID_DROPS, "error_rows": err_detail, "finish": fin,
               "sets": {q["name"]: q["sets"] for q in self.queues}}
        jdump(os.path.join(self.out, "POOL_DONE.json"), out)
        md = ["# T2R pool: %s" % self.out, "",
              "Error rows per arm, before / after the reruns alone (at most %d each): %s." % (
                  self.a.retries, "; ".join("%s %d / %d" % (k, v["before"], v["after"]) for k, v in per.items())),
              "Imbalance flags: %s." % ("; ".join(flags) if flags else "none"),
              "Dropped from both arms (still erroring after the reruns): %d %s%s." % (
                  len(dropped), ["%s %s" % d for d in dropped], " -> VOID (more than %d)" % VOID_DROPS if out["void"] else ""),
              "", "| queue | arm | board | attempt | slot | start | end | load start / end | cgroup GB | peak GB | rc | error |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for e in err_detail:
            md.append("| %s | %s | %s | %s | %s | %s | %s | %s / %s | %s / %s | %s | %s | %s |" % (
                e["q"], e["arm"], e["id"][:40], e["attempt"], e["slot"], e["start"], e["end"], (e["load_start"] or [None])[0],
                (e["load_end"] or [None])[0], e["cgroup_gb_start"], e["cgroup_gb_end"], e["peak_gb"], e["rc"],
                str(e["error"])[:120]))
        with open(os.path.join(self.out, "POOL.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        self.log("POOL DONE", json.dumps({"errors_per_arm": per, "dropped": len(dropped), "void": out["void"]}))


def cmd_steps(a):
    """kicad_watch.sh's tsv with arm, queue, id, attempt and slot from the ledger (by the work dir in the argv)."""
    out = os.path.abspath(a.out)
    led = [json.loads(l) for l in open(os.path.join(out, "LEDGER.jsonl"), encoding="utf-8") if l.strip()]
    starts = [e for e in led if e["event"] == "start"]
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
                # the job's work or judge dir named in the argv, followed by "/", a space or the end
                if any(x + "/" in d["args"] or x + " " in d["args"] or d["args"].endswith(x)
                       for x in (os.path.join(s["root"], "boards", s["id"]), os.path.join(s["root"], "judge", s["id"]))):
                    if s["t"] <= d["seen_utc"]:
                        hit = s
            d.update({"q": hit and hit["q"], "arm": hit and hit["arm"], "id": hit and hit["id"], "attempt": hit and hit["attempt"],
                      "slot": hit and hit["slot"]})
            d["step"] = ("signoff" if "signoff.py" in d["args"] else "ingest") + (" " + d["args"].split("ingest.py", 1)[1].split()[0]
                                                                                 if "ingest.py " in d["args"] else "")
            rows.append(d)
    dst = os.path.join(out, a.dst)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("order\tseen_utc\tstart\tq\tarm\tid\tattempt\tslot\tstep\tload1\tcgroup_gb\tpid\n")
        for k, d in enumerate(rows):
            f.write("\t".join(str(x) for x in (k, d["seen_utc"], d["start"], d["q"], d["arm"], d["id"], d["attempt"], d["slot"],
                                               d["step"], d["load1"], d["cgroup_gb"], d["pid"])) + "\n")
    un = sum(1 for d in rows if d["arm"] is None)
    print("KiCad steps %d (not matched to a job %d) -> %s" % (len(rows), un, dst))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="t2r_pool.py")
    sub = ap.add_subparsers(dest="mode")
    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--code", required=True)
    r.add_argument("--pcbr", required=True)
    r.add_argument("--slots", type=int, required=True)
    r.add_argument("--threads", type=int, default=4)
    r.add_argument("--template", required=True)
    r.add_argument("--template-hash", required=True)
    r.add_argument("--queue", nargs=4, action="append", required=True, metavar=("NAME", "QUEUE", "OFF_SET", "ON_SET"))
    r.add_argument("--env", action="append", default=[])
    r.add_argument("--on-env", action="append", default=[])
    r.add_argument("--timeout", type=int, default=3600)
    r.add_argument("--timeout-hard", type=int, default=3600)
    r.add_argument("--mem-hard", type=float, default=6.0)
    r.add_argument("--mem-pw", type=float, default=2.0)
    r.add_argument("--mem-frac", type=float, default=0.85)
    r.add_argument("--mem-action", choices=["kill", "log"], default="kill")
    r.add_argument("--retries", type=int, default=2)
    s = sub.add_parser("steps")
    s.add_argument("--out", required=True)
    s.add_argument("--tsv", required=True)
    s.add_argument("--dst", default="KICAD_STEPS.tsv")
    a = ap.parse_args(argv)
    if a.mode == "run":
        a.code = os.path.abspath(a.code)
        a.pcbr = os.path.abspath(a.pcbr)
        return Pool(a).run()
    if a.mode == "steps":
        return cmd_steps(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
