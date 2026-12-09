"""E's M4a escape set on the box: plan_escape.py run per board, J boards at a time (owner: G).

  python run_escape.py --code DIR --pcbr BIN --boards DIR --out DIR [--variant strict|a3] [--jobs J]
                       [--only H01,H02]

Per board dir <boards>/<Hxx_slug> (sorted; those holding board.pcbr), as E runs it on Windows:
  env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PCBR_ESCAPE_EXE=<pcbr> PCBR_CHECK_EXE=<pcbr> PYTHONPATH=<code>/router/py
      <python> <code>/router/py/plan_escape.py run <boards>/<Hxx_slug> <out>/<Hxx> --variant V > <out>/<Hxx>/stdout.txt 2>&1
<Hxx> = the first 3 characters of the dir name. A board whose <out>/<Hxx>/rows.json exists is skipped
(resume). Each board is one single-threaded process chain; boards share no state.
Writes <out>/status.json (live), <out>/escape_runs.jsonl (per board: rc, wall s), <out>/DONE.json last.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "router", "py"))
import plat  # noqa: E402


def main(argv):
    ap = argparse.ArgumentParser(prog="run_escape.py")
    ap.add_argument("--code", required=True)
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--boards", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variant", default="strict", choices=["strict", "a3"])
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    rpy = os.path.join(a.code, "router", "py")
    script = os.path.join(rpy, "plan_escape.py")
    dirs = sorted(d for d in os.listdir(a.boards) if os.path.exists(os.path.join(a.boards, d, "board.pcbr")))
    if a.only:
        keep = {x.strip() for x in a.only.split(",")}
        dirs = [d for d in dirs if d[:3] in keep or d in keep]
    todo = [d for d in dirs if not os.path.exists(os.path.join(a.out, d[:3], "rows.json"))]
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", PCBR_ESCAPE_EXE=a.pcbr,
               PCBR_CHECK_EXE=a.pcbr, PYTHONPATH=rpy)
    meta = {"code": a.code, "pcbr": a.pcbr, "boards": a.boards, "variant": a.variant, "jobs": a.jobs,
            "total": len(dirs), "skipped": len(dirs) - len(todo), "started_utc": plat.now_utc()}
    with open(os.path.join(a.out, "set.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    running = {}
    t_start = time.time()

    def status():
        st = dict(meta, t=plat.now_utc(), done=len(dirs) - len(todo) - len(running),
                  running=[{"board": d, "pid": p.pid, "s": round(time.time() - t0, 1)} for d, (p, t0, _) in running.items()])
        tmp = os.path.join(a.out, "status.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, os.path.join(a.out, "status.json"))

    while todo or running:
        while todo and len(running) < a.jobs:
            d = todo.pop(0)
            od = os.path.join(a.out, d[:3])
            os.makedirs(od, exist_ok=True)
            fo = open(os.path.join(od, "stdout.txt"), "w", encoding="utf-8", errors="replace")
            p = subprocess.Popen([sys.executable, script, "run", os.path.join(a.boards, d), od, "--variant", a.variant],
                                 stdout=fo, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                 start_new_session=not plat.IS_WIN)
            running[d] = (p, time.time(), fo)
        for d in list(running):
            p, t0, fo = running[d]
            if p.poll() is not None:
                fo.close()
                del running[d]
                rec = {"board": d, "rc": p.returncode, "wall_s": round(time.time() - t0, 1),
                       "rows": os.path.exists(os.path.join(a.out, d[:3], "rows.json")), "t": plat.now_utc()}
                with open(os.path.join(a.out, "escape_runs.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
        status()
        time.sleep(2)
    done = dict(meta, finished_utc=plat.now_utc(), wall_s=round(time.time() - t_start, 1))
    with open(os.path.join(a.out, "DONE.json"), "w", encoding="utf-8") as f:
        json.dump(done, f, indent=1)
    print("escape set done", json.dumps(done))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
