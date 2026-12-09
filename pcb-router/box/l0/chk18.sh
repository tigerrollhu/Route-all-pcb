#!/bin/bash
# chk18.sh: the box state for results\BOX_STATE.md: live drivers (PID, start), markers, sets (rows / done), load (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cat /proc/loadavg
for p in chain3.sh chain5.sh chain6.sh p3.sh abj_go.sh roles_gate.sh m6_netp.sh l1.sh gate2.sh; do
  for pid in $(pgrep -f "^bash /root/pcbr/tmp/$p"); do echo "$p pid $pid start $(ps -o lstart= -p $pid) args $(ps -o args= -p $pid | cut -c1-120)"; done
done
for m in CHAIN3_DONE CHAIN5_DONE CHAIN6_DONE G2_4307add_DONE L1_05a3269_DONE M6_NETP1_DONE P3_fd79fd0_DONE ABJ_1115D_DONE ROLES_4d75aec_DONE E0_ITEM2_DONE; do
  echo "$m: $([ -s $R/$m ] && cat $R/$m || echo absent)"; done
for s in $(ls -d $R/pw679_4307add_G2* $R/pwm36_4307add_G2* $R/pw679_05a3269_L1* $R/pwm36_05a3269_L1* $R/pw679_fd79fd0_P3* $R/pwm36_fd79fd0_P3* $R/pw679_4d75aec_* $R/pwm36_4d75aec_* 2>/dev/null); do
  echo "$(basename $s) rows $(wc -l < $s/rows.jsonl 2>/dev/null) done $([ -s $s/DONE.json ] && echo y || echo n)"; done
tail -n 4 $R/CHAIN3.log; tail -n 3 $R/CHAIN5.log; tail -n 3 $R/CHAIN6.log; tail -n 4 $R/p3_fd79fd0/ENV.txt; tail -n 6 $R/abj_1115d/ENV.txt
cat $R/gate2_4307add/ENV.txt 2>/dev/null | tail -n 4
