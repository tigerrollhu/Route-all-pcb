"""S0 + S0h for agent H's dev runs (pipeline.py's own commands, under its KiCad lock). Owner: H.

  venv python h_s0.py <boards.json> <ids.txt> <out_root> --pcbr EXE

Per board out_root\\boards\\<id>\\ keeps board.pcbr, human.routes, human_trim.routes, human_stats.json (what
h_dev.py needs) and drops the rest of S0's output (bare.kicad_pcb etc.: no sign-off in dev runs).
"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
KEEP = ("board.pcbr", "human.routes", "human_trim.routes", "human_stats.json")


def main():
    import pipeline
    ap = argparse.ArgumentParser()
    ap.add_argument("boards")
    ap.add_argument("ids")
    ap.add_argument("out_root")
    ap.add_argument("--pcbr", required=True)
    a = ap.parse_args()
    with open(a.boards, encoding="utf-8-sig") as f:
        q = {b["id"]: b for b in json.load(f)}
    with open(a.ids, encoding="utf-8") as f:
        ids = [x.strip() for x in f if x.strip()]
    for bid in ids:
        wd = os.path.join(a.out_root, "boards", bid)
        if all(os.path.exists(os.path.join(wd, n)) for n in KEEP):
            continue
        if shutil.disk_usage(a.out_root if os.path.exists(a.out_root) else os.path.dirname(a.out_root)).free < 5e9:
            print(json.dumps({"stopped": "C: under 5 GB free"}), flush=True)
            return 4
        os.makedirs(wd, exist_ok=True)
        log = []
        cmd = [pipeline._kicad_py(), pipeline.INGEST, "one", q[bid]["pcb"], wd, "--id", bid]
        with pipeline.kicad_lock():
            rc, out, err, dt = pipeline._run(cmd, 300, pipeline._env_kicad(), log)
        rc2 = None
        if rc == 0:
            rc2, out2, err2, dt2 = pipeline._run([a.pcbr, "opt", os.path.join(wd, "board.pcbr"), os.path.join(wd, "human.routes"),
                                                  os.path.join(wd, "human_trim.routes")], 60, pipeline._env_rust(), log)
        for n in os.listdir(wd):
            p = os.path.join(wd, n)
            if n not in KEEP:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
        print(json.dumps({"id": bid, "ingest_rc": rc, "trim_rc": rc2, "s": round(dt, 1), "err": (err or "")[-200:] if rc else ""}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
