"""Build baseline/pcbworld_boards.json from the prepped subset (guide boards + d3 ids)."""
import json
import os

SUBSET = r"D:\fuether\pcb-route\baseline\subset.json"
NEWDRC = r"C:\Users\notin\pcb-route-data\boards\pcbworld_subset\newdrc"
OUT = r"D:\fuether\pcb-route\baseline\pcbworld_boards.json"

rows = json.load(open(SUBSET, encoding="utf-8"))
out, missing = [], []
for r in rows:
    pcb = os.path.join(NEWDRC, r["name"], "processed_v9_guide_v3.kicad_pcb")
    pro = os.path.join(NEWDRC, r["name"], "processed_v9_guide_v3.kicad_pro")
    if os.path.exists(pcb) and os.path.exists(pro):
        out.append({"id": r["id"], "pcb": pcb, "tier": r["tier"], "split": r["split"],
                    "layers": r.get("layers")})
    else:
        missing.append(r["id"])
order = {"easy": 0, "medium": 1, "hard": 2}
out.sort(key=lambda b: (b["split"] == "train_multilayer", order[b["tier"]], b["id"]))
json.dump(out, open(OUT, "w", encoding="utf-8"), indent=1)
print("boards", len(out), "missing", missing)
