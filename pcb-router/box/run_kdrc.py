"""Long KiCad DRCs on the box, in parallel, one core each (owner: G).

  python run_kdrc.py --dirs DIR --out DIR [--runs 2]

Every subdir of --dirs holding judge.kicad_pcb (+ judge.kicad_pro, judge.kicad_dru) is checked --runs
times: <out>/<board>/run<k>/ gets copies of the three files and harness evaluate.run_drc writes
drc.json there (kicad-cli pcb drc --format json --severity-all --units mm --all-track-errors, zone fills
as saved, no refill). All runs at once. <out>/kdrc_runs.jsonl: board, run, wall s, violations,
unconnected; <out>/DONE.json last.
"""
import argparse
import json
import os
import shutil
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
sys.path.insert(0, os.path.join(ROOT, "harness"))
import plat  # noqa: E402

LOCK = threading.Lock()


def one(src, wd, out, board, k):
    import evaluate
    os.makedirs(wd, exist_ok=True)
    for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru"):
        p = os.path.join(src, "judge" + ext)
        if os.path.exists(p):
            shutil.copyfile(p, os.path.join(wd, "judge" + ext))
    t0 = time.time()
    rec = {"board": board, "run": k, "start_utc": plat.now_utc()}
    try:
        d = evaluate.run_drc(os.path.join(wd, "judge.kicad_pcb"), workdir=wd)
        rec.update(ok=True, violations=d["drc_errors"] + d["drc_warnings"], errors=d["drc_errors"],
                   unconnected=d["unconnected"], report=d["report"])
    except Exception as e:  # noqa: BLE001
        rec.update(ok=False, error=str(e)[-500:])
    rec["wall_s"] = round(time.time() - t0, 1)
    with LOCK, open(os.path.join(out, "kdrc_runs.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec), flush=True)


def main(argv):
    ap = argparse.ArgumentParser(prog="run_kdrc.py")
    ap.add_argument("--dirs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=2)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    boards = sorted(d for d in os.listdir(a.dirs) if os.path.exists(os.path.join(a.dirs, d, "judge.kicad_pcb")))
    t0 = time.time()
    th = []
    for b in boards:
        for k in range(1, a.runs + 1):
            t = threading.Thread(target=one, args=(os.path.join(a.dirs, b), os.path.join(a.out, b, "run%d" % k), a.out, b, k))
            t.start()
            th.append(t)
    for t in th:
        t.join()
    with open(os.path.join(a.out, "DONE.json"), "w", encoding="utf-8") as f:
        json.dump({"boards": boards, "runs": a.runs, "wall_s": round(time.time() - t0, 1), "t": plat.now_utc()}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
