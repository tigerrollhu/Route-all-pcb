#!/bin/bash
# st4.sh: the two r2 runs and ROLES (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
echo "== hum_r2"; tail -n 14 /root/hum_r2.out; wc -l < $R/abj_dev_e_l1/humans_r2/humans.jsonl; cat $R/HUMANS_R2_DONE 2>/dev/null
echo "== netp r2"; cat $R/m6_netp1_r2/runs.jsonl; cat $R/M6_NETP1_R2_DONE 2>/dev/null; tail -n 4 $R/m6_netp1_r2.out
for b in H01 H07 H13; do echo "-- $b"; tail -n 3 $R/m6_netp1_r2/$b/box_stdout.txt | cut -c1-300; ls $R/m6_netp1_r2/$b/judge 2>/dev/null | head -n 5; done
ls $R/m6_netp1_ja_r2 2>&1 | head; cat $R/m6_netp1_ja_r2/runs.jsonl 2>/dev/null | cut -c1-200
echo "== ROLES"; for s in pw679_4d75aec_ROLESnew pwm36_4d75aec_ROLESnew; do echo "$s $(wc -l < $R/$s/rows.jsonl 2>/dev/null)"; done
