"""Split the baseline work into ordered board lists for the Freerouting queue."""
import json
import os

B = r"D:\fuether\pcb-route\baseline"
pw = json.load(open(os.path.join(B, "pcbworld_boards.json"), encoding="utf-8"))
test = [b for b in pw if b["split"] == "test"]
ml = [b for b in pw if b["split"] != "test"]
json.dump(test, open(os.path.join(B, "q1_pcbworld_test.json"), "w", encoding="utf-8"), indent=1)
json.dump(ml, open(os.path.join(B, "q3_pcbworld_multilayer.json"), "w", encoding="utf-8"), indent=1)

man = json.load(open(r"D:\fuether\pcb-route\hardtier\manifest.json", encoding="utf-8"))
WREN = r"C:\Users\notin\pcb-route-data\boards\demos\vme-wren\vme-wren.kicad_pcb"
hard = []
for r in man:
    if r.get("repo", "").startswith("KiCad/"):
        pcb = WREN
        slug = "01_cern-vme-wren"
    else:
        f = [x for x in r.get("files", []) if x.endswith(".kicad_pcb")]
        if not f:
            continue
        pcb = os.path.join(r["dir"], f[0])
        slug = os.path.basename(r["dir"])
    hard.append({"id": "H" + slug, "pcb": pcb, "board": r["board"], "n": r["n"]})
first = [24, 22, 21, 20, 18, 13, 15, 7, 2, 1]  # small -> huge, one per kind
byn = {h["n"]: h for h in hard}
q2 = [byn[n] for n in first if n in byn]
q4 = [h for h in hard if h["n"] not in first]
json.dump(q2, open(os.path.join(B, "q2_hard10.json"), "w", encoding="utf-8"), indent=1)
json.dump(q4, open(os.path.join(B, "q4_hard_rest.json"), "w", encoding="utf-8"), indent=1)
print(len(test), len(q2), len(ml), len(q4))
