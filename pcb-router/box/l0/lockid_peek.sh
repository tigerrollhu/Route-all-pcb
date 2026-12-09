#!/bin/bash
# lockid_peek.sh [out name]: the identity test's per-board results so far (identical or the first differences) (G)
O=/root/pcbr/data/runs/box/${1:-lockid_L0new}
/root/pcbr/venv/bin/python -I - $O <<'EOF'
import glob, json, os, sys
o = sys.argv[1]
for m in ("own", "shared"):
    fs = sorted(glob.glob(os.path.join(o, m, "results", "*.json")))
    n = sum(1 for f in fs if json.load(open(f)).get("identical"))
    print(m, "results", len(fs), "identical", n)
    for f in fs:
        r = json.load(open(f))
        if not r.get("identical"):
            print("  ", r["set"], r["id"], "row", r["row_diff"][:4], "verdict", r["verdict_diff"], "fab", str(r["fab_diff"])[:300], "jx", r["judge_x_diff"][:3])
EOF
