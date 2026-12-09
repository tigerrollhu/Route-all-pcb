"""Freerouting baseline queue: the python equivalent of tools\\run_queue.ps1 (owner: G).

  python run_queue.py [--steps q1,q2,q3,q4] [--jobs 1] [--rows-dir DIR] [--runs-root DIR] [--timeout-scale 1]

Defaults reproduce run_queue.ps1 exactly: the same four harness\\batch_fr.py calls in the same
order (q1 PCBWorld test -> q2 hard 10 -> q3 PCBWorld multilayer -> q4 hard rest), the same timeouts
(1800 s PCBWorld, 3600 s hard) and --passes 10, rows into baseline\\fr_pcbworld_rows.jsonl /
fr_hard_rows.jsonl, work dirs under <data root>\\runs\\fr_pcbworld / fr_hard, BLAS/OMP threads 1.
batch_fr.py skips ids already in its rows file, so the queue resumes where it stopped.

--jobs J > 1 (the box): each step's boards are dealt round-robin into J shard lists
(<rows-dir>\\shards\\<step>_<k>.json), J batch_fr.py processes run side by side with their own rows
file (<rows file>.shard<k>), and once all of a step's shards end their rows are appended to the
step's rows file (ids not yet there). Board paths in the queue files are mapped to this
machine's data root (router\\py\\plat.py). On the box use --rows-dir <set dir> so the rows land in
the set; the run ends with "queue done" (box.sh fr-start adds the FR_DONE marker).
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import plat  # noqa: E402

B = os.path.join(ROOT, "baseline")
BATCH = os.path.join(ROOT, "harness", "batch_fr.py")
STEPS = {  # name: (queue file, runs subdir, rows file, timeout s)
    "q1": ("q1_pcbworld_test.json", "fr_pcbworld", "fr_pcbworld_rows.jsonl", 1800),
    "q2": ("q2_hard10.json", "fr_hard", "fr_hard_rows.jsonl", 3600),
    "q3": ("q3_pcbworld_multilayer.json", "fr_pcbworld", "fr_pcbworld_rows.jsonl", 1800),
    "q4": ("q4_hard_rest.json", "fr_hard", "fr_hard_rows.jsonl", 3600),
}


def stamp():
    return time.strftime("%m-%d %H:%M:%S")


def ids_in(path):
    out = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.add(json.loads(line)["id"])
                except Exception:  # noqa: BLE001
                    pass
    return out


def merge(rows, shard_files):
    """Append shard rows whose id is not yet in `rows`, then remove the shard file."""
    have = ids_in(rows)
    for srows in shard_files:
        if not os.path.exists(srows):
            continue
        with open(srows, encoding="utf-8") as fi, open(rows, "a", encoding="utf-8") as fo:
            for line in fi:
                try:
                    bid = json.loads(line)["id"]
                except Exception:  # noqa: BLE001
                    continue
                if bid not in have:
                    fo.write(line if line.endswith("\n") else line + "\n")
                    have.add(bid)
        os.replace(srows, srows + ".merged")


def main(argv):
    ap = argparse.ArgumentParser(prog="run_queue.py")
    ap.add_argument("--steps", default="q1,q2,q3,q4")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--rows-dir", default=B)
    ap.add_argument("--runs-root", default=plat.data("runs"))
    ap.add_argument("--passes", type=int, default=10)
    ap.add_argument("--timeout-scale", type=float, default=1.0)
    ap.add_argument("--dry", action="store_true", help="print the batch_fr.py commands, run nothing")
    a = ap.parse_args(argv)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    py = sys.executable
    os.makedirs(a.rows_dir, exist_ok=True)
    print("queue start " + stamp(), flush=True)
    for step in a.steps.split(","):
        qf, sub, rows_name, tmo = STEPS[step]
        tmo = int(tmo * a.timeout_scale)
        rows = os.path.join(a.rows_dir, rows_name)
        runs = os.path.join(a.runs_root, sub)
        with open(os.path.join(B, qf), encoding="utf-8") as f:
            boards = json.load(f)
        mapped = [dict(b, pcb=plat.map_path(b["pcb"])) for b in boards]
        if a.jobs <= 1 and all(m["pcb"] == b["pcb"] for m, b in zip(mapped, boards)):
            # exactly the run_queue.ps1 call
            cmd = [py, "-I", BATCH, os.path.join(B, qf), runs, rows, "--timeout", str(tmo), "--passes", str(a.passes)]
            if a.dry:
                print("DRY", subprocess.list2cmdline(cmd))
            else:
                subprocess.run(cmd, env=env)
        elif a.dry:
            done = ids_in(rows)
            todo = [b for b in mapped if b["id"] not in done]
            print("DRY %s: %d boards, %d without a row in %s, %d shards of %s" % (
                step, len(mapped), len(todo), rows, max(1, a.jobs), [len(todo[k::max(1, a.jobs)]) for k in range(max(1, a.jobs))]))
        else:
            # rows of an interrupted earlier run first
            merge(rows, sorted(p for p in glob.glob(rows + ".shard*") if not p.endswith(".merged")))
            done = ids_in(rows)
            todo = [b for b in mapped if b["id"] not in done]
            sd = os.path.join(a.rows_dir, "shards")
            os.makedirs(sd, exist_ok=True)
            procs = []
            for k in range(max(1, a.jobs)):
                part = todo[k::max(1, a.jobs)]
                if not part:
                    continue
                lp = os.path.join(sd, "%s_%d.json" % (step, k))
                with open(lp, "w", encoding="utf-8") as f:
                    json.dump(part, f, indent=1)
                srows = rows + ".shard%d" % k
                log = open(os.path.join(sd, "%s_%d.log" % (step, k)), "a", encoding="utf-8")
                procs.append((subprocess.Popen([py, "-I", BATCH, lp, runs, srows, "--timeout", str(tmo),
                                                "--passes", str(a.passes)], env=env, stdout=log,
                                               stderr=subprocess.STDOUT), srows, log))
            for p, srows, log in procs:
                p.wait()
                log.close()
            merge(rows, [srows for _, srows, _ in procs])
        print("%s done %s" % (step, stamp()), flush=True)
    print("queue done " + stamp(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
