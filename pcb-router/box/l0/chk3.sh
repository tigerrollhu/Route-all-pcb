#!/bin/bash
# chk3.sh: noise floor summary head and the P6 via smoke's pass check (G)
R=/root/pcbr/data/runs/box; O=$R/rj_floor_a8d2baa; P=$R/p6via_fd79fd0
head -30 $O/NOISE_FLOOR.md | cut -c1-400
echo "--- smoke"
for a in id ctrl move; do echo "$a rows: $(wc -l < $P/run/$a/rows.jsonl 2>/dev/null)"; done
for f in $P/run/one/*.json; do echo "== $f"; /root/pcbr/venv/bin/python - $f <<'EOF'
import json, sys
j = json.load(open(sys.argv[1]))
print("keys", sorted(j.keys()))
print("skip", j.get("skip"), "judge_errors", j.get("judge_errors"))
EOF
done
cat $R/p6_smoke.out; tail -2 $P/ENV.txt; cat /proc/loadavg
