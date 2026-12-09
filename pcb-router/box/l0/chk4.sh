#!/bin/bash
# chk4.sh: DRC-report set differences of the noise floor by section / type; the P6 via smoke's res fields (G)
R=/root/pcbr/data/runs/box; O=$R/rj_floor_a8d2baa; P=$R/p6via_fd79fd0
nice -n 5 /root/pcbr/venv/bin/python /root/pcbr/tmp/rj/rj_drcdiff.py $O $O/NOISE_FLOOR_DRCDIFF.json
for f in $P/run/one/*.json; do echo "== $(basename $f)"; /root/pcbr/venv/bin/python - $f <<'EOF'
import json, sys
j = json.load(open(sys.argv[1]))
r = j["res"]
print("res keys", sorted(r.keys()))
print("skip", r.get("skip"), "| judge_errors", r.get("judge_errors"))
print(json.dumps(r)[:1500])
EOF
done
