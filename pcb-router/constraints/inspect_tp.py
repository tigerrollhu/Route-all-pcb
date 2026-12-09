"""Debug helper: summarise tuning patterns of a board (from nets.json).

  venv\\Scripts\\python.exe inspect_tp.py <slug>
"""
import collections
import json
import os
import sys

WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
slug = sys.argv[1]
d = json.load(open(os.path.join(WORK, slug, "constraints", "nets.json"), encoding="utf-8"))
tp = d.get("tuning_patterns", [])
print("patterns", len(tp))
c = collections.Counter((t.get("mode"), t.get("override"), t.get("tmin"), t.get("target"), t.get("tmax"),
                         t.get("smin"), t.get("skew"), t.get("smax")) for t in tp)
for k, n in c.most_common(25):
    print(n, k)
nets = collections.defaultdict(list)
for t in tp:
    nets[(t.get("mode"), t.get("target"))].append(t.get("net"))
for k, v in list(nets.items())[:20]:
    print(k, len(v), sorted(set(v))[:8])
