#!/bin/bash
# st.sh: box status read-out (G): load, landing test, running sets, our detached jobs.
R=/root/pcbr/data/runs/box; L=/root/pcbr/data/land/roles_441f46c
date -u +%FT%TZ; cut -d' ' -f1-4 /proc/loadavg; nproc
echo "--- landing"; ls $R/LAND_441f46c_DONE 2>/dev/null; tail -3 $L/ENV.txt; wc -l < $L/rc.txt; grep -vc 'rc=0' $L/rc.txt
for f in $L/LAND_S0_*.txt $L/GATE_*.txt; do [ -f $f ] && { echo "== $(basename $f)"; head -5 $f; }; done
for s in pwm36_441f46c_mrg pwm36_441f46c_int; do
  n=$(wc -l < $R/$s/rows.jsonl 2>/dev/null); echo "$s rows=$n done=$([ -s $R/$s/DONE.json ] && echo y || echo n)"
done
echo "--- procs"; pgrep -af '[r]un_set.py run' | cut -c1-160; pgrep -fc '[p]cbr' ; pgrep -af 'rejudge_l0|e1_m6|e1_capacity|run_escape' | cut -c1-160 | head -8
echo "--- disk"; df -h /root | tail -1; free -g | head -2
