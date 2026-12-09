"""Debug helper: list parts that carry memory-like nets (from nets.json) to tune the classifier.

  venv\\Scripts\\python.exe inspect_mem.py <slug> [<ref> ...]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hardrules as H  # noqa: E402

WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
slug = sys.argv[1]
refs = sys.argv[2:]
d = json.load(open(os.path.join(WORK, slug, "constraints", "nets.json"), encoding="utf-8"))
nets, fps = d["nets"], d["footprints"]
by = {}
for nm, r in nets.items():
    r["name"] = nm
    for ref, num, x, y, pf in r.get("padinfo", []):
        by.setdefault(ref, []).append((nm, num, pf))
rows = []
for ref, lst in by.items():
    roles = {}
    for nm, num, pf in lst:
        ro = H.mem_role(nm, pf)
        if ro:
            roles[ro] = roles.get(ro, 0) + 1
    if roles.get("dq", 0) + roles.get("strobe", 0) >= 4:
        rows.append((ref, roles))
for ref, roles in sorted(rows, key=lambda t: -sum(t[1].values())):
    fp = fps.get(ref, {})
    print(ref, fp.get("value"), "|", fp.get("fpid"), "| npads", fp.get("npads"), roles)
for ref in refs:
    print("==", ref)
    for nm, num, pf in sorted(by.get(ref, []), key=lambda t: t[0]):
        print("  %-6s %-14s %-40s role=%s chan=%s" % (num, pf, nm, H.mem_role(nm, pf), H.chan_token(nm)))
