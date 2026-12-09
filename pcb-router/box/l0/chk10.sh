#!/bin/bash
# chk10.sh <set>: a one-board set's row in short (verdict fields, times, backstops) and its E1 read-out (G)
S=/root/pcbr/data/runs/box/$1
/root/pcbr/venv/bin/python - $S <<'EOF'
import json, sys
for ln in open(sys.argv[1] + "/rows.jsonl"):
    r = json.loads(ln)
    keys = ("id", "all4", "all4_pipeline", "c1_complete", "c2_drc_clean", "c3_vias_wl", "c5_time", "vias", "h_vias", "wl_mm",
            "unconnected", "time_s", "t_signoff_s", "s3_backstop", "s5_backstop", "backstop", "crash", "timed_out")
    print(json.dumps({k: r.get(k) for k in keys}))
    print("stage times:", json.dumps({k: v for k, v in r.items() if k.startswith("t_") or k.endswith("_s")})[:800])
EOF
grep -v '^20' $S/E1_READOUT.txt
cat $S/DONE.json 2>/dev/null | head -c 600; echo
