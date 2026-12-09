#!/bin/bash
# st5.sh: ROLES rate (rows per 5 min, time_s and lock_wait_s of the rows so far) against L1new's same boards; humans r2 (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
/root/pcbr/venv/bin/python - $R <<'EOF'
import json, os, sys, statistics
R = sys.argv[1]
for q in ("pw679", "pwm36"):
    s = os.path.join(R, q + "_4d75aec_ROLESnew", "rows.jsonl")
    rows = [json.loads(l) for l in open(s) if l.strip()]
    l1 = {}
    for l in open(os.path.join(R, q + "_05a3269_L1new", "rows.jsonl")):
        if l.strip():
            r = json.loads(l); l1[r["id"]] = r
    ts = [r.get("time_s") for r in rows]; lw = [r.get("lock_wait_s") for r in rows]
    l1t = [l1[r["id"]].get("time_s") for r in rows if r["id"] in l1]
    print(q, "rows", len(rows), "sum time_s", round(sum(t or 0 for t in ts), 1), "L1 same boards", round(sum(t or 0 for t in l1t), 1),
          "lock_wait max", max([x or 0 for x in lw] or [0]))
    print("  ids", [r["id"][:4] for r in rows][:40])
EOF
ls /root/pcbr/data/runs/box/pw679_4d75aec_ROLESnew/boards | wc -l
echo "== hum_r2"; wc -l < $R/abj_dev_e_l1/humans_r2/humans.jsonl; cat $R/HUMANS_R2_DONE 2>/dev/null
