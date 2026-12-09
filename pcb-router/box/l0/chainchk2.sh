#!/bin/bash
# chainchk2.sh: one light check of the HT-35 gate (G): time, load, marker, rows per HT-35 set, the gate's last ENV
# line, driver counts
cd /root/pcbr/data/runs/box || exit 1
date -u +%T
cut -d' ' -f1 /proc/loadavg
[ -s ROLES_HT35_DONE ] && echo "HAVE ROLES_HT35_DONE"
n=""
for s in RI RM RIrr RMrr RIfl RMfl; do [ -d ht35_9c73490_$s ] && n="$n $s=$(grep -c . ht35_9c73490_$s/rows.jsonl 2>/dev/null)"; done
echo "rows$n"
echo "gate: $(tail -n 1 roles_ht35b_9c73490-202611151253/ENV.txt | cut -c1-120)"
echo "drivers gate=$(ps -eo args | grep -c '[r]oles_ht35b.sh') run_set=$(pgrep -fc '[r]un_set.py run') pcbr=$(ps -eo comm | grep -c '^pcbr$') mem $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB"
