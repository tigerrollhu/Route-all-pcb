"""Run the Freerouting baseline over a list of boards, one at a time, appending rows.

  python batch_fr.py <boards.json> <runs_root> <rows.jsonl> [--timeout 1800] [--passes 10]

boards.json: [{"id": "...", "pcb": "C:/.../board.kicad_pcb", ...}, ...]
Boards already present in rows.jsonl are skipped (resume-safe).
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("boards")
    ap.add_argument("runs_root")
    ap.add_argument("rows")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--passes", type=int, default=10)
    # neckdown off: necked traces are finer than the board's own minimum width (criterion 2)
    # fanout off: Freerouting 2.5.0's fanout stage also draws sub-minimum-width escapes
    ap.add_argument("--fr-args", default="--router.optimizer.max_threads=2 --router.automatic_neckdown=false "
                                         "--router.fanout.max_passes=0")
    a = ap.parse_args()
    boards = json.load(open(a.boards, encoding="utf-8"))
    done = set()
    if os.path.exists(a.rows):
        for line in open(a.rows, encoding="utf-8"):
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    for b in boards:
        if b["id"] in done:
            continue
        wd = os.path.join(a.runs_root, b["id"])
        t0 = time.time()
        cmd = [sys.executable, os.path.join(HERE, "run_freerouting.py"), b["pcb"], wd,
               "--passes", str(a.passes), "--timeout", str(a.timeout), "--fr-args=" + a.fr_args]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=a.timeout + 900)
            rowp = os.path.join(wd, "row.json")
            if p.returncode == 0 and os.path.exists(rowp):
                row = json.load(open(rowp, encoding="utf-8"))
            else:
                row = {"error": "runner failed", "tail": (p.stdout + p.stderr)[-1500:]}
        except subprocess.TimeoutExpired:
            row = {"error": "runner timeout"}
        row["id"] = b["id"]
        for k, v in b.items():
            if k not in row and k != "pcb":
                row[k] = v
        row["wall_s"] = round(time.time() - t0, 1)
        with open(a.rows, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(b["id"], {k: row.get(k) for k in ("completion", "drc_errors", "vias", "vias_ref",
                                                 "wl_mm", "wl_ref_mm", "time_s", "error")}, flush=True)


if __name__ == "__main__":
    main()
