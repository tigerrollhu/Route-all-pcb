"""Convert each hard-tier board to KiCad 9 format and measure the human reference.

For every board in hardtier/manifest.json (+ the bundled vme-wren demo):
  work/<slug>/ref.kicad_pcb (+ .kicad_pro, .kicad_dru)  <- LoadBoard+SaveBoard round trip
  stats.json, DRC as saved, DRC after zone refill.
Writes D:\\fuether\\pcb-route\\hardtier\\ref_table.jsonl (one row per board). Resume-safe.
"""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\harness")
from kicad_env import KICAD_PY, kicad_env  # noqa: E402
import evaluate  # noqa: E402

MANIFEST = r"D:\fuether\pcb-route\hardtier\manifest.json"
WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
OUT = r"D:\fuether\pcb-route\hardtier\ref_table.jsonl"
KB = r"D:\fuether\pcb-route\harness\kboard.py"
WREN = r"C:\Users\notin\pcb-route-data\boards\demos\vme-wren\vme-wren.kicad_pcb"


def kpy(*args, timeout=1800):
    p = subprocess.run([KICAD_PY, KB] + list(args), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=kicad_env(), timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stdout[-800:] + p.stderr[-800:])


def boards():
    out = []
    for r in json.load(open(MANIFEST, encoding="utf-8")):
        if r.get("repo", "").startswith("KiCad/"):
            out.append({"n": r["n"], "board": r["board"], "pcb": WREN, "slug": "01_cern-vme-wren"})
            continue
        pcb = [f for f in r.get("files", []) if f.endswith(".kicad_pcb")]
        if not pcb:
            continue
        out.append({"n": r["n"], "board": r["board"], "pcb": os.path.join(r["dir"], pcb[0]),
                    "slug": os.path.basename(r["dir"])})
    return out


def main():
    done = set()
    if os.path.exists(OUT):
        for line in open(OUT, encoding="utf-8"):
            done.add(json.loads(line)["slug"])
    for b in boards():
        if b["slug"] in done:
            continue
        wd = os.path.join(WORK, b["slug"])
        os.makedirs(wd, exist_ok=True)
        row = {"slug": b["slug"], "n": b["n"], "board": b["board"], "src": b["pcb"]}
        try:
            stem = os.path.splitext(b["pcb"])[0]
            for ext in (".kicad_pro", ".kicad_dru"):
                if os.path.exists(stem + ext):
                    shutil.copy(stem + ext, os.path.join(wd, "orig" + ext))
            orig_copy = os.path.join(wd, "orig.kicad_pcb")
            shutil.copy(b["pcb"], orig_copy)
            ref = os.path.join(wd, "ref.kicad_pcb")
            kpy("convert", orig_copy, ref)
            if os.path.exists(os.path.join(wd, "orig.kicad_dru")):
                shutil.copy(os.path.join(wd, "orig.kicad_dru"), os.path.join(wd, "ref.kicad_dru"))
            st = evaluate.board_stats(ref, workdir=wd)
            json.dump(st, open(os.path.join(wd, "ref_stats.json"), "w", encoding="utf-8"), indent=1)
            d1 = evaluate.run_drc(ref, workdir=wd)
            refill = os.path.join(wd, "ref_refill.kicad_pcb")
            for ext in (".kicad_pro", ".kicad_dru"):
                if os.path.exists(os.path.join(wd, "ref" + ext)):
                    shutil.copy(os.path.join(wd, "ref" + ext), os.path.join(wd, "ref_refill" + ext))
            kpy("refill", ref, refill)
            d2dir = os.path.join(wd, "drc_refill")
            os.makedirs(d2dir, exist_ok=True)
            d2 = evaluate.run_drc(refill, workdir=d2dir)
            row.update({
                "layers": st["copper_layers"], "pads": st["pads"], "nets": st["nets_with_pads"],
                "footprints": st["footprints"], "vias": st["vias"], "via_types": st["via_types"],
                "wl_mm": round(st["wirelength_mm"], 1), "min_width_mm": st["min_track_width_mm"],
                "rules": st["rules"], "n_netclasses": len(st["netclasses"]), "zones": len(st["zones"]),
                "drc_saved": {"errors": d1["drc_errors"], "unconnected": d1["unconnected"],
                              "by_type": d1["by_type"]},
                "drc_refill": {"errors": d2["drc_errors"], "unconnected": d2["unconnected"],
                               "by_type": d2["by_type"]},
            })
        except Exception as e:
            row["error"] = repr(e)[-1500:]
        with open(OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(b["slug"], row.get("layers"), row.get("pads"),
              row.get("drc_saved", {}).get("errors"), row.get("drc_refill", {}).get("errors"),
              row.get("error", ""), flush=True)


if __name__ == "__main__":
    main()
