#!/bin/bash
# tprobe.sh: set start / end times and row counts for the wall estimates (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0new pw679_4307add_G2old pw679_4307add_G2new pw679_4307add_G2newn pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100 pwm36_fd79fd0_P3s1 pwm36_fd79fd0_P3s2; do
  c=$(grep -o '"created": "[^"]*"' $R/$s/set.json | cut -d'"' -f4); d=$(grep -o '"t": "[^"]*"' $R/$s/DONE.json 2>/dev/null | cut -d'"' -f4)
  echo "$s created $c done ${d:--} rows $(grep -c . $R/$s/rows.jsonl) last row $(date -u -r $R/$s/rows.jsonl +%FT%TZ)"
done
echo "== abj_1115d"; head -c 600 $R/abj_1115d/ENV.txt; echo; tail -n 3 $R/abj_1115d/ENV.txt
echo "== abj_dev_e_l1"; ls $R/abj_dev_e_l1 2>/dev/null | head; tail -n 3 $R/abj_go_l1b.out 2>/dev/null
echo "== m6_netp1"; ls $R/m6_netp1 2>/dev/null | head; tail -n 3 $R/m6_netp1/ENV.txt 2>/dev/null
echo "== gate2 ENV"; tail -n 4 $R/gate2_4307add/ENV.txt
echo "== pe1 smoke"; cat $R/pe1smoke_bde9bc4/ENV.txt
