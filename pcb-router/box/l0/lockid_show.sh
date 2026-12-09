#!/bin/bash
# lockid_show.sh <out name> <mode> <set> <id prefix>: one board's identity-test result in full: the judge_x
# differences, classes and DRC counts (G)
f=$(ls /root/pcbr/data/runs/box/$1/$2/results/$3__$4*.json | head -n 1)
/root/pcbr/venv/bin/python -I - "$f" <<'EOF'
import json, sys
r = json.load(open(sys.argv[1]))
print(r["set"], r["id"], "identical", r["identical"], "judged_identical", r.get("judged_identical"))
print("classes", r.get("judge_x_classes"))
print("drc_counts", json.dumps(r.get("drc_counts"))[:1500])
for d in r["judge_x_diff"][:40]:
    print("  ", d[:330])
EOF
