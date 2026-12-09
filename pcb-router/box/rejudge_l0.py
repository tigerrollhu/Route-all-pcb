"""Full judge rerun of a finished box set's stored copper (owner: G): the judge noise floor and the judge A/B
(coordinator 11-15). No routing: per board the set's final opt.routes (the copper S6 signed off) goes through the
judge's own sign-off (signoff.signoff: apply to the bare board with zone fill, KiCad DRC with refill, the human ref,
criterion 3) and bench.augment (judge extras, fab floor), in L0's set layout, as tools/p6_via.py's judge_side does.
Each board in its own fresh process with its own KiCad lock and config dir.

  python3 rejudge_l0.py run <set dir> <out dir> --code <code dir> --jenv <JENV.json> --pin <REF_PIN_<id>.json>
                            --pin-root <pin files root> [--template DIR] [--jobs N] [--ids FILE]
  python3 rejudge_l0.py one <set dir> <out dir> --code <code dir> --id <id>         (what `run` runs per board)

The judge side is the pin (JUDGE_MERGED 1.1, 1.8; the 1.4 code line): <out>/judge/<id> is seeded from the pin's
files and checked (box/judge_job.py seed); the set's judge files and any ref cache are not read, and no fr_pcbworld
ref_from. A failed seed gives a skipped row with pin_check ok false (the copy fails validity, 5.5). The router side is
copied as stored (board.pcbr, bare.*, opt.routes, pipeline.json for the judge extras' pcbr), and the copper judged is
the copper the run kept (5.7): kept.routes and kept_board.pcbr where a candidate was kept (the row's kept_gen),
else opt.routes and board.pcbr; their sha256 go in row["rejudge"]. time_s = the row's time_s minus its own
t_signoff_s, so the new sign-off adds its own. The row's backstop fields are carried over.
Environment (3.2, 3.4-3.7): `run` checks JENV.json (template hash, language) and every board against the pin before
the first board (judge_job.scored); each board is a job with a fresh copy of the pinned template (kcfg) and PCB_JENV
(the KiCad helper then refuses a step off its copy or in another language). RUN.json records "scored" (environment
id, template hash, pin id, manifest sha256, pin root); runs.jsonl each job's dir and config copy.
Output: <out>/boards/<id>/row.json, <out>/rows.jsonl (queue order), runs.jsonl, RUN.json, DONE.json; <out>/logs/<id>.log
and <out>/logs/<id>.RUNARGS.json, the job's run record (RUN_RECORDS.md rules 1-2, M15), written before its process.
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
HERE = os.path.dirname(os.path.abspath(__file__))


def setup(code):
    sys.path.insert(0, os.path.join(code, "router", "py"))
    sys.path.insert(0, os.path.join(code, "harness"))
    if HERE not in sys.path:
        sys.path.append(HERE)


def sha256(p):
    import hashlib
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_rows(d):
    """{id: the id's FIRST row}, ids in order of first appearance (JUDGE_MERGED 5.3, JM:330; coordinator 11-17 14:1x on
    J's line 39; v2 F7 fix, before: the last row of an id won)"""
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
    import judge_job
    import plat
    import signoff
    bid = a.id
    run_cfg = bench.read_json(os.path.join(a.out, "RUN.json")) or {}
    cfg = run_cfg.get("scored")
    if not cfg:
        raise SystemExit("%s has no scored setup (run `run` with --jenv / --pin; JUDGE_MERGED 1.1, 3.8)" % os.path.join(a.out, "RUN.json"))
    src = os.path.join(a.set, "boards", bid)
    wd, jd = os.path.join(a.out, "boards", bid), os.path.join(a.out, "judge", bid)
    for d in (wd, jd):
        if os.path.isdir(d):
            shutil.rmtree(d)
    os.makedirs(wd)
    row0 = bench.read_json(os.path.join(src, "row.json"))
    res = {"id": bid}
    routes, board, label = judge_job.kept_files(src, row0 or {})
    pc = None
    if not row0 or bench.no_result(row0) or not row0.get("orig") or not os.path.exists(routes):
        res["skip"] = "no signed-off row (no result, no orig or no %s)" % os.path.basename(routes)
        row = dict(row0 or {"id": bid}, rejudge_skip=res["skip"])
    else:
        pc = judge_job.seed(cfg, bid, jd)   # the judge side is the pin only (1.1, 1.8)
        if not pc["ok"]:
            res["skip"] = "pin seed failed (JUDGE_MERGED 1.8): %s" % "; ".join(pc["problems"])[:600]
            row = dict(row0, rejudge_skip=res["skip"])
    if pc and pc["ok"]:
        for n in BOARD_FILES:
            if os.path.exists(os.path.join(src, n)):
                shutil.copy2(os.path.join(src, n), os.path.join(wd, n))
        shutil.copy2(routes, os.path.join(wd, "opt.routes"))   # 5.7: the copper the run kept
        shutil.copy2(board, os.path.join(wd, "board.pcbr"))
        res["copper"], res["board"] = os.path.basename(routes), os.path.basename(board)
        res["sha256"] = {n: sha256(os.path.join(wd, n)) for n in ("opt.routes", "board.pcbr")}
        orig = plat.map_path(row0["orig"])
        t0 = float(row0.get("time_s") or 0.0) - float(row0.get("t_signoff_s") or 0.0)
        with bench._kicad_lock():
            row = signoff.signoff(wd, orig, os.path.join(wd, "opt.routes"), time_s=t0, out=None, judge_dir=jd)
        row["id"] = bid
        row["orig"] = row0["orig"]
        row["human_ref"] = row0.get("human_ref")
        for k in ("tier", "split", "layers", "s3_backstop", "s5_backstop", "backstop", "reproducible", "detail_stats",
                  "kept_gen"):
            if k in row0 and k not in row:
                row[k] = row0[k]
        bench.augment(row, wd)
        e = bench.evaluate_row(row, human=bench.human_stats(wd) or {})
        res.update({k: e.get(k) for k in ("c1", "c2", "c3", "c5", "all4", "excess", "unconnected")})
    row["pin_check"] = pc
    row["kicad_language"] = judge_job.row_language()   # RULES_GAPS 18:18: this job's config copy's language
    row["rejudge"] = {"set": os.path.abspath(a.set), "code": os.path.abspath(a.code), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      "copied": label, "environment_id": cfg.get("environment_id"), "pin": (cfg.get("pin") or {}).get("id")}
    row["rejudge"].update({k: res[k] for k in ("copper", "board", "sha256") if k in res})
    with open(os.path.join(wd, "row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    print("REJUDGE " + json.dumps(res), flush=True)
    return 0


def cmd_run(a):
    setup(a.code)
    import judge_job
    out = os.path.abspath(a.out)
    rows, order = read_rows(a.set)
    ids = order
    if a.ids:
        want = [x.strip() for x in open(a.ids, encoding="utf-8") if x.strip()]
        ids = [i for i in order if i in set(want)]
    # before the first board (JUDGE_MERGED 1.8, 3.7): the environment and every board against the pin
    cfg = judge_job.scored(a.jenv, a.pin, a.pin_root, a.template,
                           [{"id": i, "pcb": map_orig(a.code, rows[i].get("orig"))} for i in ids if rows[i].get("orig")])
    os.makedirs(out, exist_ok=True)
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
    with open(os.path.join(out, "RUN.json"), "w", encoding="utf-8") as f:
        json.dump({"set": os.path.abspath(a.set), "code": os.path.abspath(a.code), "jobs": jobs, "boards": len(ids),
                   "todo": len(todo), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "scored": cfg,
                   "load": open("/proc/loadavg").read().split()[:3] if os.path.exists("/proc/loadavg") else None}, f, indent=1)

    def go(bid):   # one board in a fresh process = one job: its own KiCad lock slot and a fresh config copy (3.4)
        with lock:
            k = slots.pop()
        try:
            base = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
            base["PCBR_KICAD_LOCK"] = os.path.join(out, "locks", "j%d.lock" % k)
            with lock:
                os.makedirs(os.path.join(out, "locks"), exist_ok=True)
                os.makedirs(os.path.join(out, "logs"), exist_ok=True)
                env, meta = judge_job.job(out, bid, cfg, base)
            cmd = [sys.executable, os.path.abspath(__file__), "one", a.set, out, "--code", a.code, "--id", bid]
            logp = os.path.join(out, "logs", bid + ".log")
            # M15 (RUN_RECORDS.md rules 1-2): the job's run record next to its log, before its process starts
            judge_job.write_run_record(os.path.join(out, "logs", bid + ".RUNARGS.json"), cmd, env, meta, id=bid,
                                       log=logp, timeout_s=a.timeout)
            t0 = time.time()
            with open(logp, "w", encoding="utf-8", errors="replace") as lf:
                try:
                    rc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, timeout=a.timeout).returncode
                except subprocess.TimeoutExpired:
                    rc = "timeout"
            with lock:
                with open(rp, "a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(meta, id=bid, rc=rc, wall_s=round(time.time() - t0, 1))) + "\n")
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
    ap.add_argument("--jenv", help="run: the pinned environment's JENV.json (JUDGE_MERGED 3.1)")
    ap.add_argument("--pin", help="run: the pin's manifest REF_PIN_<id>.json (1.1, 1.8)")
    ap.add_argument("--pin-root", help="run: the pin's files root (<data root>\\judge_pins\\<pin id>)")
    ap.add_argument("--template", help="run: the config template (default: JENV.json's)")
    a = ap.parse_args(argv)
    a.set, a.code = os.path.abspath(a.set), os.path.abspath(a.code)
    return cmd_one(a) if a.mode == "one" else cmd_run(a)


def map_orig(code, orig):
    import plat
    return plat.map_path(orig)


if __name__ == "__main__":
    raise SystemExit(main())
