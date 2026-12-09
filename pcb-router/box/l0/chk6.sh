#!/bin/bash
# chk6.sh: P8 smoke pass check (skip, judge_errors, budget.sig_ok, control.r50_equals_new_s5), load samples, P6 progress (G)
R=/root/pcbr/data/runs/box; O=$R/p8rungs_fd79fd0; P=$R/p6via_fd79fd0
cat $O/ENV.txt; tail -5 $O/smoke_load.log; tail -3 $O/smoke_driver.log
for f in $O/run/one/*.json; do echo "== $(basename $f)"; /root/pcbr/venv/bin/python - $f <<'EOF'
import json, sys
j = json.load(open(sys.argv[1]))
r = j.get("res", j)
rs = r.get("router_side") or {}
print("skip", r.get("skip"), "| judge_errors", r.get("judge_errors"))
print("budget", json.dumps(rs.get("budget"))[:400])
print("control", json.dumps(rs.get("control"))[:400])
print("keys", sorted(r.keys()))
EOF
done
echo "p6 done $(wc -l < $P/run/done.jsonl) / 43; DONE.json $([ -s $P/run/DONE.json ] && echo y || echo n)"; tail -2 $P/ENV.txt; cat /proc/loadavg
