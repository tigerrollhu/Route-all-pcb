#!/bin/bash
# wait_any.sh <max s> <marker> ...: wait until one of the markers (paths under runs/box) exists or max seconds pass;
# then the progress of every running set (rows / total), the chains' logs and the load (G)
R=/root/pcbr/data/runs/box; M=$1; shift; t=0
hit() { for m in "$@"; do [ -s $R/$m ] && { echo "marker $m: $(cat $R/$m)"; return 0; }; done; return 1; }
while ! hit "$@" && [ $t -lt $M ]; do sleep 30; t=$((t + 30)); done
date -u +%FT%TZ; cat /proc/loadavg
for s in pw679_4307add_G2old pw679_4307add_G2new pw679_4307add_G2newn pwm36_4307add_G2old pwm36_4307add_G2new pwm36_4307add_G2newn \
         pw679_05a3269_L1old pw679_05a3269_L1new pw679_05a3269_L1newn pwm36_05a3269_L1old pwm36_05a3269_L1new pwm36_05a3269_L1newn \
         pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100 pwm36_fd79fd0_P3s1 pwm36_fd79fd0_P3s2; do
  [ -d $R/$s ] && echo "$s rows $(wc -l < $R/$s/rows.jsonl 2>/dev/null) done $([ -s $R/$s/DONE.json ] && echo y || echo n)"
done
tail -n 3 $R/CHAIN3.log; tail -n 2 $R/CHAIN5.log; tail -n 3 $R/p3_fd79fd0/ENV.txt
