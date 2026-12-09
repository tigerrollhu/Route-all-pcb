"""Judge a P5 candidate's stored copper with P5's own judge (owner: G; coordinator 11-15 ~22:40Z, the admitted-list
replay). No routing, no generator: per board, the candidate's final routes boards/<id>/cand/<gen>/opt.routes (the
repair loop copies its best result back there) go through the path the kept candidate took: signoff.signoff (apply
to the bare board with zone fill, KiCad DRC, the human ref, criterion 3), then bench.augment (judge extras, fab floor)
in the set layout, then bench.evaluate_row; the code is --code (the P5 tag), unchanged. This is box/rejudge_l0.py
(the judge A/B's rejudge) with the candidate as the source:
  - the work dir is seeded as pipeline._seed_candidate seeds a candidate: the candidate's board.pcbr, the board's
    bare.kicad_pcb, s0_stats.json and bare_stats.json; plus the candidate's opt.routes, and the board's own
    pipeline.json (the file bench.judge_extras reads for its pcbr when it judged the kept candidate in the board dir);
  - the judge dir is the pin (JUDGE_MERGED 1.1, 1.8; the 1.4 code line): <out>/judge/<id> is seeded from the pin's
    files and checked (box/judge_job.py seed); the board's own judge dir, its ref cache and fr_pcbworld are not read;
    a failed seed gives a skipped row with pin_check ok false;
  - time_s = the candidate row's time_s minus its own t_signoff_s, so the new sign-off adds its own (c5 only);
  - the candidate row's tier, split, layers, s3_backstop, s5_backstop, backstop, reproducible, detail_stats and
    gen_tier are carried over (as rejudge_l0.py carries the row's); kept_gen = the candidate's generator.
Check per board (CHECK in row["rejudge"]): the new out_stats.json and apply.json against the candidate's stored ones
(they survive the pipeline's _drop_kicad; timing keys ending in _s, e.g. apply_s, left out), and vias / wl_mm /
unconnected / c1 / c3 / excess_drc against the candidate's row.json.
Each board in its own fresh process = one job, with its own KiCad lock slot, a fresh copy of the pinned config
template and PCB_JENV (JUDGE_MERGED 3.2, 3.4-3.7; box/judge_job.py: `run` checks JENV.json and every board against
the pin first; RUN.json records "scored", runs.jsonl each job's config copy).

  python3 rejudge_cand.py run <set dir> <out dir> --code <code dir> --picks FILE --jenv <JENV.json>
                              --pin <REF_PIN_<id>.json> --pin-root <pin files root> [--template DIR] [--jobs N]
  python3 rejudge_cand.py one <set dir> <out dir> --code <code dir> --id <id> --gen <gen>
FILE: one "<id>\\t<gen>" per line. Output: <out>/boards/<id>/ (row.json, out.kicad_pcb, ...), <out>/judge/<id>/,
<out>/rows.jsonl (FILE order), runs.jsonl, RUN.json, DONE.json; <out>/logs/<id>_<gen>.RUNARGS.json, the job's run
record (RUN_RECORDS.md rules 1-2, M15), written before its process. Writes only under <out>.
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

SEED_FROM_BOARD = ("bare.kicad_pcb", "s0_stats.json", "bare_stats.json", "pipeline.json")
SEED_FROM_CAND = ("board.pcbr", "opt.routes")


HERE = os.path.dirname(os.path.abspath(__file__))


def setup(code):
    sys.path.insert(0, os.path.join(code, "router", "py"))
    sys.path.insert(0, os.path.join(code, "harness"))
    if HERE not in sys.path:
        sys.path.append(HERE)


def read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read_picks(p):
    out = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                i, g = ln.rstrip("\n").split("\t")
                out.append((i, g))
    return out


def cmd_one(a):
    setup(a.code)
    import bench
    import judge_job
    import plat
    import signoff
    cfg = (read_json(os.path.join(a.out, "RUN.json")) or {}).get("scored")
    if not cfg:
        sys.exit("%s has no scored setup (run `run` with --jenv / --pin; JUDGE_MERGED 1.1, 3.8)" % os.path.join(a.out, "RUN.json"))
    bid, gen = a.id, a.gen
    bsrc = os.path.join(a.set, "boards", bid)
    src = os.path.join(bsrc, "cand", gen)
    wd, jd = os.path.join(a.out, "boards", bid), os.path.join(a.out, "judge", bid)
    for d in (wd, jd):
        if os.path.exists(d):
            sys.exit("exists %s" % d)   # never overwritten (run refuses an existing <out>)
    os.makedirs(wd)
    row0 = read_json(os.path.join(src, "row.json"))
    res = {"id": bid, "gen": gen}
    need = [os.path.join(src, n) for n in SEED_FROM_CAND] + [os.path.join(bsrc, n) for n in SEED_FROM_BOARD]
    missing = [p for p in need if not os.path.exists(p)]
    pc = None
    if not row0 or row0.get("error") or not row0.get("orig") or missing:
        res["skip"] = "candidate not judgeable: %s" % ("no row.json" if not row0 else row0.get("error") or (
            "missing %s" % [os.path.relpath(p, a.set) for p in missing] if missing else "no orig"))
        row = dict(row0 or {"id": bid}, rejudge_skip=res["skip"])
    else:
        pc = judge_job.seed(cfg, bid, jd)   # the judge side is the pin only (1.1, 1.8)
        if not pc["ok"]:
            res["skip"] = "pin seed failed (JUDGE_MERGED 1.8): %s" % "; ".join(pc["problems"])[:600]
            row = dict(row0, rejudge_skip=res["skip"])
    if pc and pc["ok"]:
        for n in SEED_FROM_CAND:
            shutil.copy2(os.path.join(src, n), os.path.join(wd, n))
        for n in SEED_FROM_BOARD:
            shutil.copy2(os.path.join(bsrc, n), os.path.join(wd, n))
        orig = plat.map_path(row0["orig"])
        t0 = float(row0.get("time_s") or 0.0) - float(row0.get("t_signoff_s") or 0.0)
        with bench._kicad_lock():
            row = signoff.signoff(wd, orig, os.path.join(wd, "opt.routes"), time_s=t0, out=None, judge_dir=jd)
        row["id"] = bid
        row["orig"] = row0["orig"]
        row["human_ref"] = row0.get("human_ref")
        for k in ("tier", "split", "layers", "s3_backstop", "s5_backstop", "backstop", "reproducible", "detail_stats", "gen_tier"):
            if k in row0 and k not in row:
                row[k] = row0[k]
        bench.augment(row, wd)
        e = bench.evaluate_row(row, human=bench.human_stats(wd) or {})
        res.update({k: e.get(k) for k in ("c1", "c2", "c3", "c5", "all4", "excess", "unconnected")})
        chk = {}
        for n in ("out_stats.json", "apply.json"):
            x, y = read_json(os.path.join(src, n)), read_json(os.path.join(wd, n))
            if x is None or y is None:
                chk[n] = "missing (%s)" % ("candidate" if x is None else "rejudge")
                continue
            # timing fields (out_stats.json's apply_s) are the machine's, not the copper's
            keys = sorted(k for k in set(x) | set(y) if not k.endswith("_s"))
            dk = [k for k in keys if x.get(k) != y.get(k)]
            chk[n] = "equal" if not dk else "differ: %s" % dk[:12]
        for k in ("vias", "wl_mm", "unconnected", "c1_complete", "c3_vias_wl", "excess_drc"):
            chk["row " + k] = "equal" if row0.get(k) == row.get(k) else "differ: candidate %r, rejudge %r" % (row0.get(k), row.get(k))
        res["check"] = chk
        res["check_ok"] = all(v == "equal" for v in chk.values())
    row["pin_check"] = pc
    row["kicad_language"] = judge_job.row_language()   # RULES_GAPS 18:18: this job's config copy's language
    row["rejudge"] = {"set": os.path.abspath(a.set), "cand": gen, "code": os.path.abspath(a.code), "check": res.get("check"),
                      "check_ok": res.get("check_ok"), "skip": res.get("skip"), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      "environment_id": cfg.get("environment_id"), "pin": (cfg.get("pin") or {}).get("id")}
    row["kept_gen"] = gen
    with open(os.path.join(wd, "row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    print("REJUDGE " + json.dumps(res), flush=True)
    return 0


def cmd_run(a):
    setup(a.code)
    import judge_job
    import plat
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        sys.exit("exists %s" % out)
    picks = read_picks(a.picks)
    boards = []
    for bid, gen in picks:
        r0 = read_json(os.path.join(a.set, "boards", bid, "cand", gen, "row.json")) or {}
        if r0.get("orig"):
            boards.append({"id": bid, "pcb": plat.map_path(r0["orig"])})
    # before the first board (JUDGE_MERGED 1.8, 3.7): the environment and every board against the pin
    cfg = judge_job.scored(a.jenv, a.pin, a.pin_root, a.template, boards)
    os.makedirs(out)
    jobs = max(1, a.jobs)
    slots = list(range(jobs))
    lock = threading.Lock()
    rp = os.path.join(out, "runs.jsonl")
    with open(os.path.join(out, "RUN.json"), "w", encoding="utf-8") as f:
        json.dump({"set": os.path.abspath(a.set), "code": os.path.abspath(a.code), "jobs": jobs, "boards": len(picks),
                   "picks": picks, "scored": cfg, "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "load": open("/proc/loadavg").read().split()[:3] if os.path.exists("/proc/loadavg") else None}, f, indent=1)

    def go(pick):   # one board in a fresh process = one job: its own KiCad lock slot and a fresh config copy (3.4)
        bid, gen = pick
        with lock:
            k = slots.pop()
        try:
            base = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
            base["PCBR_KICAD_LOCK"] = os.path.join(out, "locks", "j%d.lock" % k)
            with lock:
                os.makedirs(os.path.join(out, "locks"), exist_ok=True)
                os.makedirs(os.path.join(out, "logs"), exist_ok=True)
                env, meta = judge_job.job(out, "%s_%s" % (bid, gen), cfg, base)
            cmd = [sys.executable, os.path.abspath(__file__), "one", a.set, out, "--code", a.code, "--id", bid, "--gen", gen]
            logp = os.path.join(out, "logs", bid[:4] + "_" + gen + ".log")
            # M15 (RUN_RECORDS.md rules 1-2): the job's run record next to its log, before its process starts
            judge_job.write_run_record(os.path.join(out, "logs", "%s_%s.RUNARGS.json" % (bid, gen)), cmd, env, meta,
                                       id=bid, gen=gen, log=logp, timeout_s=a.timeout)
            t0 = time.time()
            with open(logp, "w", encoding="utf-8", errors="replace") as lf:
                try:
                    rc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, timeout=a.timeout).returncode
                except subprocess.TimeoutExpired:
                    rc = "timeout"
            with lock:
                with open(rp, "a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(meta, id=bid, gen=gen, rc=rc, wall_s=round(time.time() - t0, 1))) + "\n")
        finally:
            with lock:
                slots.append(k)

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        list(ex.map(go, picks))
    with open(os.path.join(out, "rows.jsonl"), "w", encoding="utf-8") as f:
        for bid, _ in picks:
            p = os.path.join(out, "boards", bid, "row.json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as g:
                    f.write(json.dumps(json.load(g)) + "\n")
    with open(os.path.join(out, "DONE.json"), "w", encoding="utf-8") as f:
        json.dump({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "boards": len(picks)}, f)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("run", "one"))
    ap.add_argument("set")
    ap.add_argument("out")
    ap.add_argument("--code", required=True)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--picks")
    ap.add_argument("--id")
    ap.add_argument("--gen")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--jenv", help="run: the pinned environment's JENV.json (JUDGE_MERGED 3.1)")
    ap.add_argument("--pin", help="run: the pin's manifest REF_PIN_<id>.json (1.1, 1.8)")
    ap.add_argument("--pin-root", help="run: the pin's files root (<data root>\\judge_pins\\<pin id>)")
    ap.add_argument("--template", help="run: the config template (default: JENV.json's)")
    a = ap.parse_args(argv)
    a.set, a.code = os.path.abspath(a.set), os.path.abspath(a.code)
    return cmd_one(a) if a.mode == "one" else cmd_run(a)


if __name__ == "__main__":
    raise SystemExit(main())
