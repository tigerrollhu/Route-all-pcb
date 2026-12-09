#!/bin/bash
# t2chk.sh: one light check for the T2 -> HT-35 chain (G): time, load, markers, rows per T2 arm, driver counts
cd /root/pcbr/data/runs/box || exit 1
date -u +%T
cut -d' ' -f1 /proc/loadavg
for m in T2_e4262d1_DONE ROLES_HT35_DONE; do [ -s $m ] && echo HAVE $m; done
n=""
for s in pw679_e4262d1_T2off pw679_e4262d1_T2on pwm36_e4262d1_T2off pwm36_e4262d1_T2on; do
  [ -d $s ] && n="$n ${s%%_*}/${s##*_}=$(grep -c . $s/rows.jsonl 2>/dev/null)"
done
echo "rows$n"
echo "drivers t2=$(ps -eo args | grep -c '[t]2_box.sh') roles=$(ps -eo args | grep -c '[r]oles_ht35.sh') pcbr=$(ps -eo comm | grep -c '^pcbr$')"
