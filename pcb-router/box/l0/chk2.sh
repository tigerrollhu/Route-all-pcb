#!/bin/bash
# chk2.sh: landing read-out sizes, merged board.pcbr removals, rejudge smoke and E1/M6 progress (G)
L=/root/pcbr/data/land/roles_441f46c; R=/root/pcbr/data/runs/box
du -sh $L/*.json $L/*.md $L/*.txt 2>/dev/null | sort -h | tail -4; du -ch $L/*.json $L/*.md $L/*.txt | tail -1
/root/pcbr/venv/bin/python - $L/PCBR_RECDIFF_pwm_int_vs_mrg.json <<'EOF'
import json, sys, collections
d = json.load(open(sys.argv[1]))
A = collections.Counter(); B = collections.Counter(); ex = {}
for b, v in d["boards"].items():
    if isinstance(v, dict):
        for t, x in v.items():
            A[t] += x["only_A"]; B[t] += x["only_B"]; ex.setdefault(t, set()).add(x["ex_B"])
print("lines only in int:", dict(A), "only in merged:", dict(B))
for t, s in ex.items(): print(t, sorted(x for x in s if x)[:4])
EOF
echo "--- smoke"; cat $R/rj_smoke.out; ls $R/rj_floor_smoke 2>/dev/null; cat $R/rj_floor_smoke/DONE 2>/dev/null
for f in $R/rj_floor_smoke/*/r*/runs.jsonl; do echo "$f: $(cat $f | tr '\n' ' ')"; done
echo "--- e1m6"; tail -2 /root/pcbr/data/runs/box/e1_762180c/ENV.txt; ls $R/m6_strict_762180c 2>/dev/null | head -20; tail -3 /root/pcbr/logs/esc_m6_strict_762180c.log 2>/dev/null
cut -d' ' -f1-3 /proc/loadavg
