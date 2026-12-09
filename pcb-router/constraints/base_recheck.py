"""Re-run the board's own DRC (ref.kicad_dru) on a fresh copy of ref, to tell rule effects from
run-to-run differences in non-constraint violation counts.

  venv\\Scripts\\python.exe base_recheck.py <slug> [<slug> ...]
Writes <board>\\constraints\\base\\ (base.kicad_pcb/.kicad_pro/.kicad_dru, base_drc.json) and prints
by-type counts: ref_table baseline | own rules re-run | hard.kicad_dru validation.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hardrules as H  # noqa: E402
import run_board as RB  # noqa: E402

for slug in sys.argv[1:]:
    bd = os.path.join(RB.WORK, slug)
    cd = os.path.join(bd, "constraints")
    od = os.path.join(cd, "base")
    os.makedirs(od, exist_ok=True)
    for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru"):
        src = os.path.join(bd, "ref" + ext)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(od, "base" + ext))
    rep = RB.run_drc(os.path.join(od, "base.kicad_pcb"), os.path.join(od, "base_drc.json"))
    row = RB.ref_row(slug)
    base = H.by_type_nosev(row["drc_saved"]["by_type"])
    rerun = H.by_type_nosev(rep)
    chk = json.load(open(os.path.join(cd, "report.json"), encoding="utf-8"))["validation"]["by_type"]
    keys = sorted(set(base) | set(rerun) | set(chk))
    diff = {k: (base.get(k, 0), rerun.get(k, 0), chk.get(k, 0)) for k in keys
            if len({base.get(k, 0), rerun.get(k, 0), chk.get(k, 0)}) > 1}
    print(slug, "baseline | own-rules rerun | hard validation:", diff,
          "unconnected", row["drc_saved"]["unconnected"], len(rep.get("unconnected_items", [])))
