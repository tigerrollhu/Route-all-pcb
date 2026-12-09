"""Full judge rerun of a finished box set's stored copper (owner: G): the judge noise floor and the judge A/B
(coordinator 11-15). No routing: per board the copper the run kept (the R4 copy, director 11-16: where a generator
candidate was kept, the run's kept.routes in place of opt.routes and its kept_board.pcbr, when it exists, in place of
board.pcbr, as router 9c73490's pipeline._install_kept left them; else the set's final opt.routes) goes through the
judge's own sign-off (signoff.signoff: apply to the bare board with zone fill, KiCad DRC with refill, the human ref,
criterion 3) and bench.augment (judge extras, fab floor), in L0's set layout, as tools/p6_via.py's judge_side does.
Each board in its own fresh process with its own KiCad lock and config dir.

  python3 rejudge_l0.py run <set dir> <out dir> --code <code dir> [--jobs N] [--ids FILE]
  python3 rejudge_l0.py one <set dir> <out dir> --code <code dir> --id <id>         (what `run` runs per board)

The judge side is fresh: the set's judge files are copied without ref/, fab_floor/ and judge_x/, so the ref cache and
every judge output are rebuilt as the pipeline builds them (ref_stats: runs/fr_pcbworld/<id>/ref_stats.json when it
exists, else a fresh DRC of the human board). Layout: leak-free arms keep judge files in <set>/judge/<id>;
PCBR_HUMAN_REF=1 arms (OLD) in the work dir; both are reproduced. The router side is copied as stored (board.pcbr,
bare.*, opt.routes, pipeline.json for the judge extras' pcbr). time_s = the row's time_s minus its own t_signoff_s, so
the new sign-off adds its own. The row's backstop fields are carried over. Output: <out>/boards/<id>/row.json,
<out>/rows.jsonl (queue order), runs.jsonl, RUN.json, DONE.json.
"""
import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import threading
import time

BOARD_FILES = ("board.pcbr", "bare.kicad_pcb", "bare.kicad_pro", "bare.kicad_prl", "bare.kicad_dru", "bare_stats.json",
               "opt.routes", "pipeline.json")
JUDGE_IN_WD = ("human_stats.json", "human_trim.routes", "human.routes", "ingest_report.json")   # HUMAN_REF=1 layout


def setup(code):
    sys.path.insert(0, os.path.join(code, "router", "py"))
    sys.path.insert(0, os.path.join(code, "harness"))


def read_rows(d):
    out, order = {}, []
    with open(os.path.join(d, "rows.jsonl"), encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                if r["id"] not in out:
                    order.append(r["id"])
                out[r["id"]] = r
    return out, order


def cmd_one(a):
    setup(a.code)
    import bench
    import hashlib
    import plat
    import signoff
    bid = a.id
    src, srcj = os.path.join(a.set, "boards", bid), os.path.join(a.set, "judge", bid)
    wd, jd = os.path.join(a.out, "boards", bid), os.path.join(a.out, "judge", bid)
    for d in (wd, jd):
        if os.path.isdir(d):
            shutil.rmtree(d)
    os.makedirs(wd)
    row0 = bench.read_json(os.path.join(src, "row.json"))
    res = {"id": bid}
    if not row0 or row0.get("crash") or not row0.get("orig") or not os.path.exists(os.path.join(src, "opt.routes")):
        res["skip"] = "no signed-off row (crash, no orig or no opt.routes)"
        row = dict(row0 or {"id": bid}, rejudge_skip=res["skip"])
    else:
        for n in BOARD_FILES:
            if os.path.exists(os.path.join(src, n)):
                shutil.copy2(os.path.join(src, n), os.path.join(wd, n))
        res["copper"], res["board"] = "opt.routes", "board.pcbr"   # R4 (director 11-16): the copper the run kept, as
        if os.path.exists(os.path.join(src, "kept.routes")):       # router 9c73490's pipeline._install_kept left it
            shutil.copy2(os.path.join(src, "kept.routes"), os.path.join(wd, "opt.routes"))
            res["copper"] = "kept.routes"
            if os.path.exists(os.path.join(src, "kept_board.pcbr")):
                shutil.copy2(os.path.join(src, "kept_board.pcbr"), os.path.join(wd, "board.pcbr"))
                res["board"] = "kept_board.pcbr"
        res["sha256"] = {}
        for n in ("opt.routes", "board.pcbr"):   # the two files the sign-off reads, as read
            with open(os.path.join(wd, n), "rb") as f:
                res["sha256"][n] = hashlib.sha256(f.read()).hexdigest()
        if os.path.exists(os.path.join(srcj, "human_stats.json")):
            shutil.copytree(srcj, jd, ignore=shutil.ignore_patterns("fab_floor", "judge_x", "ref"))
            judge = jd
            res["layout"] = "leak-free (judge dir)"
        else:
            for n in JUDGE_IN_WD:
                if os.path.exists(os.path.join(src, n)):
                    shutil.copy2(os.path.join(src, n), os.path.join(wd, n))
            judge = wd
            res["layout"] = "PCBR_HUMAN_REF=1 (work dir)"
        orig = plat.map_path(row0["orig"])
        fr = plat.data("runs", "fr_pcbworld", bid)
        ref_from = fr if os.path.exists(os.path.join(fr, "ref_stats.json")) else None
        t0 = float(row0.get("time_s") or 0.0) - float(row0.get("t_signoff_s") or 0.0)
        with bench._kicad_lock():
            row = signoff.signoff(wd, orig, os.path.join(wd, "opt.routes"), ref_cache=os.path.join(judge, "ref"),
                                  ref_from=ref_from, time_s=t0, out=None, judge_dir=judge)
        row["id"] = bid
        row["orig"] = row0["orig"]
        row["human_ref"] = row0.get("human_ref")
        for k in ("tier", "split", "layers", "s3_backstop", "s5_backstop", "backstop", "reproducible", "detail_stats"):
            if k in row0 and k not in row:
                row[k] = row0[k]
        bench.augment(row, wd)
        e = bench.evaluate_row(row, human=bench.human_stats(wd) or {})
        res.update({k: e.get(k) for k in ("c1", "c2", "c3", "c5", "all4", "excess", "unconnected")})
    row["rejudge"] = {"set": os.path.abspath(a.set), "code": os.path.abspath(a.code), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    row["rejudge"].update({k: res[k] for k in ("copper", "board", "sha256") if k in res})
    with open(os.path.join(wd, "row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    print("REJUDGE " + json.dumps(res), flush=True)
    return 0


def cmd_run(a):
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    rows, order = read_rows(a.set)
    ids = order
    if a.ids:
        want = [x.strip() for x in open(a.ids, encoding="utf-8") if x.strip()]
        ids = [i for i in order if i in set(want)]
    done = set()
    rp = os.path.join(out, "runs.jsonl")
    if os.path.exists(rp):
        for ln in open(rp, encoding="utf-8"):
            try:
                done.add(json.loads(ln)["id"])
            except ValueError:
                pass
    todo = [i for i in ids if i not in done]
    jobs = max(1, a.jobs)
    slots = list(range(jobs))
    lock = threading.Lock()
    src_cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad")
    with open(os.path.join(out, "RUN.json"), "w", encoding="utf-8") as f:
        json.dump({"set": os.path.abspath(a.set), "code": os.path.abspath(a.code), "jobs": jobs, "boards": len(ids),
                   "todo": len(todo), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "load": open("/proc/loadavg").read().split()[:3] if os.path.exists("/proc/loadavg") else None}, f, indent=1)

    def go(bid):   # one board in a fresh process; slot k = its own KiCad lock and config dir
        with lock:
            k = slots.pop()
        try:
            env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
            env["PCBR_KICAD_LOCK"] = os.path.join(out, "locks", "j%d.lock" % k)
            kc = os.path.join(out, "kcfg", "j%d" % k)
            env["XDG_CONFIG_HOME"], env["XDG_CACHE_HOME"] = os.path.join(kc, "config"), os.path.join(kc, "cache")
            with lock:
                os.makedirs(os.path.join(out, "locks"), exist_ok=True)
                os.makedirs(os.path.join(kc, "cache"), exist_ok=True)
                if os.path.isdir(src_cfg) and not os.path.isdir(os.path.join(kc, "config", "kicad")):
                    shutil.copytree(src_cfg, os.path.join(kc, "config", "kicad"))
                os.makedirs(os.path.join(out, "logs"), exist_ok=True)
            t0 = time.time()
            cmd = [sys.executable, os.path.abspath(__file__), "one", a.set, out, "--code", a.code, "--id", bid]
            with open(os.path.join(out, "logs", bid + ".log"), "w", encoding="utf-8", errors="replace") as lf:
                try:
                    rc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, timeout=a.timeout).returncode
                except subprocess.TimeoutExpired:
                    rc = "timeout"
            with lock:
                with open(rp, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"id": bid, "rc": rc, "wall_s": round(time.time() - t0, 1)}) + "\n")
        finally:
            with lock:
                slots.append(k)

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        list(ex.map(go, todo))
    with open(os.path.join(out, "rows.jsonl"), "w", encoding="utf-8") as f:
        for bid in ids:
            p = os.path.join(out, "boards", bid, "row.json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as g:
                    f.write(json.dumps(json.load(g)) + "\n")
    with open(os.path.join(out, "DONE.json"), "w", encoding="utf-8") as f:
        json.dump({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "boards": len(ids)}, f)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("run", "one"))
    ap.add_argument("set")
    ap.add_argument("out")
    ap.add_argument("--code", required=True)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--ids")
    ap.add_argument("--id")
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args(argv)
    a.set, a.code = os.path.abspath(a.set), os.path.abspath(a.code)
    return cmd_one(a) if a.mode == "one" else cmd_run(a)


if __name__ == "__main__":
    raise SystemExit(main())
