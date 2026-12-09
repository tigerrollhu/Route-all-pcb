#!/bin/bash
# st3.sh: pairs_after_l1's output, the two r2 runs, ROLES progress, load (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg; free -g | head -n 2
echo "== pairs"; cat $R/PAIRS_A_1115G_DONE; ls -la $R/pairs_A_1115g 2>&1 | head -n 20; ls /root/*pairs* $R/*pairs*.out $R/*pairs*.log 2>/dev/null
for f in $R/pairs_A_1115g/*.md $R/pairs_A_1115g/*.txt $R/pairs_A_1115g/*.log; do [ -f $f ] && { echo "-- $f"; head -c 1500 $f; echo; }; done
echo "== hum_r2"; tail -n 3 /root/hum_r2.out; wc -l $R/abj_dev_e_l1/humans_r2/humans.jsonl 2>&1
echo "== netp r2"; cat $R/m6_netp1_r2/runs.jsonl 2>&1; tail -n 3 $R/m6_netp1_r2/H01/box_stdout.txt; cat $R/M6_NETP1_R2_DONE 2>&1
echo "== ROLES"; tail -n 4 $R/roles_gate.out; for s in pw679_4d75aec_ROLESnew pwm36_4d75aec_ROLESnew; do echo "$s $(wc -l < $R/$s/rows.jsonl 2>/dev/null)"; done
