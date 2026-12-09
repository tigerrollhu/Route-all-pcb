#!/bin/bash
# st2.sh: every queued driver after L1: alive or not, its log tail and markers (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
for p in 596202 1199899 1938022 1584828 2715092 2506186 1665360 389063; do
  if [ -d /proc/$p ]; then echo "ALIVE $p $(tr '\0' ' ' < /proc/$p/cmdline | cut -c1-110)"; else echo "gone  $p"; fi; done
echo "== children of the drivers"
pgrep -af 'abj_|rejudge_l0|pairs_|m6_netp|tune_m6|run_judge|roles_gate|run_set.py|p5_box|start_lock|m5_close|pcbr ' | grep -v pgrep | cut -c1-170 | head -n 30
echo "== markers"; ls -1t $R/*_DONE | head -n 8 | while read f; do echo "$(basename $f): $(cat $f | head -c 100)"; done
echo "== abj_dev_e_l1"; ls $R/abj_dev_e_l1 2>&1 | head -n 20; tail -n 12 $R/abj_dev_e_l1/ENV.txt 2>&1
echo "== m6_netp1"; tail -n 8 $R/m6_netp1/ENV.txt 2>&1; ls $R/m6_netp1 2>&1 | head -n 20
echo "== pairs"; ls -d $R/pairs_* 2>&1 | head -n 5; tail -n 6 /root/pairs_after_l1.out 2>/dev/null; tail -n 6 $R/pairs_after_l1.out 2>/dev/null
echo "== chain logs"; tail -n 3 $R/CHAIN5.log $R/CHAIN6.log $R/CHAIN7.log 2>&1
