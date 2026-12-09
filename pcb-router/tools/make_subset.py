"""Pick the stage-1 PCBWorld sample and write subset.json.

Sample = D3-A test (99) + D3-B test (10) + D3-C test (10) + every D3-C pool board with >2 copper layers.
"""
import json
import re

D3 = r"C:\Users\notin\pcb-route-data\src\pcbworld\PCBWorld-main\configs\datasets\d3.json"
MM = r"C:\Users\notin\pcb-route-data\src\pcbench\PCBench-main\PCBs\master_metadata.json"
OUT = r"D:\fuether\pcb-route\baseline\subset.json"

d3 = json.load(open(D3, encoding="utf-8"))
mm = json.load(open(MM, encoding="utf-8"))


def strip_prefix(s):
    return re.sub(r"^\d{4}_", "", s)


def layers_of(name):
    rec = mm.get(name) if isinstance(mm, dict) else None
    if rec is None and isinstance(mm, dict):
        for k in ("pcbs", "PCBs", "boards"):
            if k in mm and name in mm[k]:
                rec = mm[k][name]
    if isinstance(rec, dict):
        return rec.get("layers")
    return None


print("master_metadata top-level type:", type(mm).__name__,
      (list(mm.keys())[:3] if isinstance(mm, dict) else ""))
rows = []
for tier, split in (("easy", "test"), ("medium", "test"), ("hard", "test")):
    for b in d3[tier][split]:
        rows.append({"id": b, "name": strip_prefix(b), "tier": tier, "split": split})
seen = set(r["id"] for r in rows)
ml = 0
for b in d3["hard"]["train"]:
    L = layers_of(strip_prefix(b))
    if L is not None and int(L) > 2 and b not in seen:
        rows.append({"id": b, "name": strip_prefix(b), "tier": "hard", "split": "train_multilayer", "layers": int(L)})
        ml += 1
for r in rows:
    if "layers" not in r:
        L = layers_of(r["name"])
        r["layers"] = int(L) if L is not None else None
json.dump(rows, open(OUT, "w", encoding="utf-8"), indent=1)
print("rows", len(rows), "multilayer extra", ml)
