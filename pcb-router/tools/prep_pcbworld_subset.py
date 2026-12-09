"""Rebuild PCBWorld's D3 board artifacts for our subset with stock KiCad 9.0.8 on Windows.

Runs PCBWorld's own prep scripts (convert_v9 -> drc_fix_v9 -> make_guide), unchanged,
on a PCBs root that holds only the subset folders. Run with the pcb-route venv python.
"""
import json
import os
import shutil
import subprocess
import sys

PW = r"C:\Users\notin\pcb-route-data\src\pcbworld\PCBWorld-main"
PP = os.path.join(PW, "tools", "datagen", "pcbench_prep")
SRC_PCBS = r"C:\Users\notin\pcb-route-data\src\pcbench\PCBench-main\PCBs"
WORK = r"C:\Users\notin\pcb-route-data\boards\pcbworld_subset"
SUBSET = r"D:\fuether\pcb-route\baseline\subset.json"
sys.path.insert(0, r"D:\fuether\pcb-route\harness")
from kicad_env import KICAD_CLI, KICAD_PY  # noqa: E402

WORKERS = os.environ.get("PREP_WORKERS", "2")


def main():
    rows = json.load(open(SUBSET, encoding="utf-8"))
    pcbs = os.path.join(WORK, "PCBs")
    os.makedirs(pcbs, exist_ok=True)
    for r in rows:
        dst = os.path.join(pcbs, r["name"])
        if not os.path.exists(dst):
            shutil.copytree(os.path.join(SRC_PCBS, r["name"]), dst)
    env = dict(os.environ)
    env.update({
        "PCBENCH_PCBS_ROOT": pcbs,
        "PCBENCH_V9_ROOT": os.path.join(WORK, "v9"),
        "PCBENCH_NEWDRC_OUT": os.path.join(WORK, "newdrc"),
        "PCBNEW_PYTHON": KICAD_PY,
        "KICAD_CLI": KICAD_CLI,
        "KICAD_CLI_UNCAPPED": "0",
        "PYTHONPATH": PW,
        "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
        "PYTHONUTF8": "1",  # their scripts call read_text() without encoding
    })
    py = sys.executable
    steps = [
        [py, os.path.join(PP, "convert_v9.py"), "--workers", WORKERS],
        [py, os.path.join(PP, "drc_fix_v9.py"), "--workers", WORKERS],
        # pcbench_prep_win = copy with one Windows fix: hard-coded /tmp helper path -> tempfile dir
        [py, os.path.join(PP + "_win", "make_guide.py"), "--base-dir", os.path.join(WORK, "newdrc"),
         "--stem", "processed_v9", "--suffix", "_guide_v3", "--workers", WORKERS,
         "--log", os.path.join(WORK, "make_guide_log.json")],
    ]
    only = sys.argv[1:]  # optional: step indices to run
    for i, cmd in enumerate(steps):
        if only and str(i) not in only:
            continue
        print("=== step", i, " ".join(os.path.basename(c) for c in cmd[1:2]), flush=True)
        p = subprocess.run(cmd, env=env, cwd=PP)
        print("=== step", i, "exit", p.returncode, flush=True)
        if p.returncode != 0:
            sys.exit(p.returncode)


if __name__ == "__main__":
    main()
