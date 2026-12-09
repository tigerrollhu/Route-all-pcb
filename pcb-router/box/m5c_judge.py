"""The pair-close judged run's KiCad judge (owner G; coordinator 11-15). Any python >= 3.8.

  python m5c_judge.py all --head <tree> --devd <tree> --runs <run root> --s0j <dir> --out <dir> --jobs N
                          --jenv <JENV.json> [--template DIR]
  python m5c_judge.py one --head <tree> --devd <tree> --runs <run root> --s0j <dir> --out <dir> --arm A --h H37 --tag off

Per routed copper <runs>/c0_<arm>/<H>_<tag>.routes (+ .txt, pcbr pair's PAIR report), into <out>/<arm>/<H>_<tag>/:
1. B's judge path unchanged: pair_m5.run_board(H, dir, skip_route=True, wd=<HT-P board dir>) of the head tree
   (router 05a3269 + judge a8d2baa; pair_m5.py, pcbr_io.py, signoff.py equal 825e58a's), through box/run_pair.py's
   setup (judge_hard's PC paths -> plat.data): routes -> pcbr_io.routes_to_apply_json -> signoff.py
   --kicad-apply-nofill onto bare.kicad_pcb -> tools/judge_hard.py (no refill, no pcbr c2) -> m5_pairs.json (per
   pair kicad_clean = routed, no KiCad pair-rule hit, connected). judge_hard.py is byte-identical in head and dev_d
   (sha256 00c261c2...), so this pair-rule DRC runs once and serves both judges.
2. The applied board again from the same apply.json (signoff.py --kicad-apply-nofill, KiCad python), then
   tools/fab_floor.py of head (v2) and of dev_d (1115d, v4, --detail) on it with --report <s0j>/<id>/ingest_report.json
   (the judge-side S0 at the run tag, PCBR_ROLES=interim; m5c_s0j.py) and --no-drc -> fab_head.json, fab_dev_d.json;
   the applied board is then deleted (big files are not kept).
The pairs were routed on the 11-14 S0 and are judged against the current S0's rules, so impedance_neck and
pair_neck_mismatch are read only as off -> on deltas per arm (m5c_report.py).
Scheduling: per board the first job runs alone (it fills judge_hard's human cache), then the rest, N at a time; each
job is one fresh process with its own KiCad lock and a fresh copy of the pinned config template under PCB_JENV
(JUDGE_MERGED 3.2, 3.4; box/judge_job.env_job; the copy's dir and hash go in judge_runs.jsonl).

Current-S0 boards (coordinator 11-15, the run's second form): --boards-root <ingest.py batch-ht root> (classgap_boards_off:
router side boards/<id>/, judge side judge/<id>/) instead of the 11-14 HT-P dirs and --s0j. pair_m5's work dir is then
<out>/_wd/<id>/ with links to the routed-on board's boards/<id>/board.pcbr and bare.kicad_pcb and to judge/<id>/human.routes
(the human's vias, measurement only); fab_floor's --report is judge/<id>/ingest_report.json (the board's own landing
report). --deve <tree> adds a third fab_floor (dev_e, A's 1115e, v5, --detail) beside head and dev_d.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

ARMS = ("dflt", "dash", "ball")
BOARDS = ("H37", "H38", "H39", "H40", "H41", "H42", "H43")
TAGS = ("off", "on")
HERE = os.path.dirname(os.path.abspath(__file__))


def arg(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def board_dir(h, broot=None, out=None):
    """The HT-P board dir (11-14), or with broot the composite work dir <out>/_wd/<id> for a batch-ht root."""
    if not broot:
        sys.path.insert(0, HERE)
        import plat
        root = plat.data("runs", "pcbr_ht", "boards")
        return next(os.path.join(root, d) for d in sorted(os.listdir(root)) if d.startswith(h + "_"))
    bid = next(d for d in sorted(os.listdir(os.path.join(broot, "boards"))) if d.startswith(h + "_"))
    wd = os.path.join(out, "_wd", bid)
    os.makedirs(wd, exist_ok=True)
    for n, src in (("board.pcbr", ("boards", "board.pcbr")), ("bare.kicad_pcb", ("boards", "bare.kicad_pcb")),
                   ("human.routes", ("judge", "human.routes"))):
        s = os.path.join(broot, src[0], bid, src[1])
        if not os.path.exists(s):
            raise RuntimeError("missing " + s)
        try:
            os.symlink(s, os.path.join(wd, n))
        except FileExistsError:
            if os.path.realpath(os.path.join(wd, n)) != os.path.realpath(s):
                raise
    return wd


def one(argv):
    head, devd, runs, s0j, out = (arg(argv, k) for k in ("--head", "--devd", "--runs", "--s0j", "--out"))
    deve, broot = arg(argv, "--deve"), arg(argv, "--boards-root")
    arm, h, tag = arg(argv, "--arm"), arg(argv, "--h"), arg(argv, "--tag")
    sys.path.insert(0, HERE)
    import run_pair
    pm = run_pair.setup(head)
    import shutil
    from kicad_env import KICAD_PY, kicad_env
    wd = board_dir(h, broot, out)
    bid = os.path.basename(wd)
    jd = os.path.join(out, arm, "%s_%s" % (h, tag))
    os.makedirs(jd, exist_ok=True)
    src = os.path.join(runs, "c0_" + arm, "%s_%s" % (h, tag))
    shutil.copy2(src + ".routes", os.path.join(jd, "pair.routes"))
    shutil.copy2(src + ".txt", os.path.join(jd, "pair_report.txt"))
    rec = {"arm": arm, "board": h, "id": bid, "tag": tag, "routes_sha256": sha(src + ".routes"), "head": head, "dev_d": devd,
           "dev_e": deve, "boards_root": broot,
           "wd_files": {n: (os.path.realpath(os.path.join(wd, n)), sha(os.path.join(wd, n)))
                        for n in ("board.pcbr", "bare.kicad_pcb", "human.routes")} if broot else None}
    t0 = time.time()
    summ = pm.run_board(h, jd, skip_route=True, wd=wd, judge=True)
    rec["judge_s"] = round(time.time() - t0, 1)
    rec["summary"] = {k: summ.get(k) for k in ("pairs", "routed", "clean_ours", "clean_kicad", "clean_kicad_rules",
                                               "kicad_hits_by_type", "unconnected_pairs", "agree", "disagree")}
    # fab_floor on the same applied board (rebuilt from the same apply.json)
    pcb = os.path.join(jd, "fab_in.kicad_pcb")
    t1 = time.time()
    pr = subprocess.run([KICAD_PY, os.path.join(head, "router", "py", "signoff.py"), "--kicad-apply-nofill",
                         os.path.join(wd, "bare.kicad_pcb"), os.path.join(jd, "apply.json"), pcb,
                         os.path.join(jd, "fab_in_stats.json")], capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=kicad_env(), timeout=3600)
    if pr.returncode != 0 or not os.path.exists(pcb):
        raise RuntimeError("apply for fab_floor failed: %s %s" % (pr.stdout[-600:], pr.stderr[-600:]))
    rep = os.path.join(broot, "judge", bid, "ingest_report.json") if broot else os.path.join(s0j, bid, "ingest_report.json")
    rec["report"] = rep
    rec["s0j_report_sha256"] = sha(rep)
    trees = [("head", head, []), ("dev_d", devd, ["--detail"])] + ([("dev_e", deve, ["--detail"])] if deve else [])
    for name, tree, extra in trees:
        ff = os.path.join(tree, "tools", "fab_floor.py")
        o = os.path.join(jd, "fab_%s.json" % name)
        p = subprocess.run([KICAD_PY, ff, pcb, o, "--report", rep, "--no-drc"] + extra, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=kicad_env(), timeout=3600)
        with open(os.path.join(jd, "fab_%s.stderr.txt" % name), "w", encoding="utf-8") as f:
            f.write(p.stderr)
        rec["fab_" + name] = {"rc": p.returncode, "sha256": sha(ff)}
        if p.returncode == 0:
            x = json.load(open(o, encoding="utf-8"))
            rec["fab_" + name].update({"version": x.get("fab_floor_version"), "by_type": x.get("by_type")})
    rec["fab_s"] = round(time.time() - t1, 1)
    os.remove(pcb)
    with open(os.path.join(jd, "m5c_judge.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    print("M5C_JUDGE " + json.dumps({k: rec[k] for k in ("arm", "board", "tag", "judge_s", "fab_s")}), flush=True)
    return 0


def all_(argv):
    out = arg(argv, "--out")
    jobs = int(arg(argv, "--jobs", "12"))
    os.makedirs(out, exist_ok=True)
    keep = [x for k in ("--head", "--devd", "--deve", "--runs", "--s0j", "--boards-root", "--out") if arg(argv, k)
            for x in (k, arg(argv, k))]
    log, lock = os.path.join(out, "judge_runs.jsonl"), threading.Lock()
    import judge_job
    jenv, tpl = arg(argv, "--jenv"), arg(argv, "--template")
    judge_job.read_jenv(jenv, tpl)   # JUDGE_MERGED 3.2: the pinned template, checked before the first job

    def run(arm, h, tag):
        wd = os.path.join(out, "_env", "%s_%s_%s" % (arm, h, tag))
        os.makedirs(wd, exist_ok=True)
        env = dict(os.environ)
        env.update({"PCBR_KICAD_LOCK": os.path.join(wd, "kicad.lock"), "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
        for k in ("PCBR_HUMAN_REF", "PCBR_ROLES", "PCBR_ROLE_HUMAN", "PCBR_NECKS"):
            env.pop(k, None)
        with lock:   # 3.2, 3.4: a fresh copy of the pinned template per job, never the live config
            kv, kmeta = judge_job.env_job(os.path.join(wd, "kcfg"), jenv, tpl)
        env.update(kv)
        t0 = time.time()
        with open(os.path.join(wd, "stdout.txt"), "w", encoding="utf-8") as lf:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "one"] + keep + ["--arm", arm, "--h", h, "--tag", tag],
                               env=env, stdout=lf, stderr=subprocess.STDOUT)
        r = {"arm": arm, "board": h, "tag": tag, "rc": p.returncode, "wall_s": round(time.time() - t0, 1),
             "end_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "load1": os.getloadavg()[0], **kmeta}
        with lock:
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps(r) + "\n")
        print(json.dumps(r), flush=True)

    def pool(items, n):
        sem = threading.Semaphore(n)

        def w(it):
            with sem:
                run(*it)
        ts = [threading.Thread(target=w, args=(it,)) for it in items]
        for t in ts:
            t.start()
        for t in ts:
            t.join()

    arms = arg(argv, "--arms", ",".join(ARMS)).split(",")
    boards = arg(argv, "--boards", ",".join(BOARDS)).split(",")
    first = [(arms[0], h, TAGS[0]) for h in boards]
    rest = [(a, h, t) for a in arms for h in boards for t in TAGS if (a, h, t) not in first]
    pool(first, len(first))
    pool(rest, jobs)
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit(one(sys.argv) if cmd == "one" else all_(sys.argv) if cmd == "all" else 2)
