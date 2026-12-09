"""PCBWorld's PCBench prep chain on the box, on all 1182 PCBench boards (owner: G).

  python prep_pw.py --pw DIR --pcbs DIR --work DIR [--workers N] [--steps 0,1,2,3]

The paper's own scripts (tools/datagen/pcbench_prep, unchanged, as tools/prep_pcbworld_subset.py ran
them on the PC's 154-board sample): 0 convert_v9 -> <work>/v9, 1 drc_fix_v9 -> <work>/newdrc (boards with
0 errors at --severity-error), 2 make_guide (processed_v9_guide_v3.*), 3 sort_prefix -> <work>/exacad_sorted
(NNNN_<name> by (pins, nets, components)). make_dsn_orp (DSN for Freerouting) is not run.
KiCad = harness kicad_env (stock 9.0.8; KICAD_CLI_UNCAPPED=0), KiCad processes in $PCB_KICAD_LANG.
Writes <work>/prep_steps.jsonl (step, rc, wall s).
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
sys.path.insert(0, os.path.join(ROOT, "harness"))
import plat  # noqa: E402
from kicad_env import KICAD_CLI, KICAD_PY, kicad_env  # noqa: E402


def main(argv):
    ap = argparse.ArgumentParser(prog="prep_pw.py")
    ap.add_argument("--pw", required=True)
    ap.add_argument("--pcbs", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--workers", default="32")
    ap.add_argument("--steps", default="0,1,2,3")
    a = ap.parse_args(argv)
    pp = os.path.join(a.pw, "tools", "datagen", "pcbench_prep")
    os.makedirs(a.work, exist_ok=True)
    env = kicad_env()
    env.update({
        "PCBENCH_PCBS_ROOT": a.pcbs,
        "PCBENCH_V9_ROOT": os.path.join(a.work, "v9"),
        "PCBENCH_NEWDRC_OUT": os.path.join(a.work, "newdrc"),
        "PCBENCH_SORTED_OUT": os.path.join(a.work, "exacad_sorted"),
        "PCBNEW_PYTHON": KICAD_PY,
        "KICAD_CLI": KICAD_CLI,
        "KICAD_CLI_UNCAPPED": "0",
        "PYTHONPATH": a.pw,
        "PYTHONUTF8": "1",
    })
    py = sys.executable
    steps = {
        "0": [py, os.path.join(pp, "convert_v9.py"), "--workers", a.workers],
        "1": [py, os.path.join(pp, "drc_fix_v9.py"), "--workers", a.workers],
        "2": [py, os.path.join(pp, "make_guide.py"), "--base-dir", os.path.join(a.work, "newdrc"), "--stem", "processed_v9",
              "--suffix", "_guide_v3", "--workers", a.workers, "--log", os.path.join(a.work, "make_guide_log.json")],
        "3": [py, os.path.join(pp, "sort_prefix.py")],
    }
    for k in a.steps.split(","):
        t0 = time.time()
        print("=== step %s %s %s" % (k, os.path.basename(steps[k][1]), plat.now_utc()), flush=True)
        p = subprocess.run(steps[k], env=env, cwd=pp)
        rec = {"step": k, "script": os.path.basename(steps[k][1]), "rc": p.returncode, "wall_s": round(time.time() - t0, 1)}
        with open(os.path.join(a.work, "prep_steps.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        print("=== step %s exit %s (%.0f s)" % (k, p.returncode, rec["wall_s"]), flush=True)
        if p.returncode != 0:
            return p.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
