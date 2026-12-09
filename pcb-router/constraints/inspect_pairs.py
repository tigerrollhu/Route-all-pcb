"""Debug helper: list KiCad-detected diff pairs with interface guess, net class and tuning-pattern modes.

  venv\\Scripts\\python.exe inspect_pairs.py <slug> [iface-filter]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hardrules as H  # noqa: E402

WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
slug = sys.argv[1]
flt = sys.argv[2] if len(sys.argv) > 2 else None
d = json.load(open(os.path.join(WORK, slug, "constraints", "nets.json"), encoding="utf-8"))
nets = d["nets"]
for nm, r in nets.items():
    r["name"] = nm
tpm = {}
for t in d.get("tuning_patterns", []):
    tpm.setdefault(t.get("net"), set()).add(t.get("mode"))
seen = set()
for nm, r in sorted(nets.items()):
    if "dp_partner" not in r or nm in seen:
        continue
    seen.update([nm, r["dp_partner"]])
    io = H.dp_iface(r["dp_base"], r.get("netclass"))
    if flt and io != flt:
        continue
    print("%-8s %-28s %-60s tp=%s len=%.1f" % (io, r.get("netclass"), nm, sorted(tpm.get(nm, set()) | tpm.get(r["dp_partner"], set())), r["len"]))
