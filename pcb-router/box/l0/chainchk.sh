#!/bin/bash
# chainchk.sh: one light check of the T2 -> vip7 slot -> HT-35 chain (G): time, load, markers, rows per T2 arm and
# per HT-35 arm, the slot's last ENV line, driver counts
cd /root/pcbr/data/runs/box || exit 1
date -u +%T
cut -d' ' -f1 /proc/loadavg
for m in T2_e4262d1_DONE VIP7_P5_f8a1aa4_DONE ROLES_HT35_DONE; do [ -s $m ] && echo "HAVE $m"; done
n=""
for s in pw679_e4262d1_T2off pw679_e4262d1_T2on pwm36_e4262d1_T2off pwm36_e4262d1_T2on ht35_9c73490_RI ht35_9c73490_RM; do
  [ -d $s ] && n="$n ${s%%_*}/${s##*_}=$(grep -c . $s/rows.jsonl 2>/dev/null)"
done
echo "rows$n"
[ -s vip7_P5_f8a1aa4_ro/ENV.txt ] && echo "slot: $(tail -n 1 vip7_P5_f8a1aa4_ro/ENV.txt | cut -c1-120)"
echo "drivers t2=$(ps -eo args | grep -c '[t]2_box.sh') vip7=$(ps -eo args | grep -c '[v]ip7_p5.sh') gate=$(ps -eo args | grep -c '[r]oles_ht35b.sh') pcbr=$(ps -eo comm | grep -c '^pcbr$')"
