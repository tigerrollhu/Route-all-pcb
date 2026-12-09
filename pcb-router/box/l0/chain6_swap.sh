#!/bin/bash
# chain6_swap.sh <chain6 pid>: start chain6b.sh (detached) and stop chain6.sh by its exact PID while it still waits for
# CHAIN5_DONE (G; coordinator 11-15: the A/B rerun on L1 goes ahead of the ROLES gate)
R=/root/pcbr/data/runs/box; P=$1
[ -s $R/CHAIN5_DONE ] && { echo "CHAIN5_DONE exists: chain6 may be past its wait; not swapping"; exit 1; }
args=$(ps -o args= -p $P)
case "$args" in "bash /root/pcbr/tmp/chain6.sh"*) ;; *) echo "pid $P is not chain6.sh: $args"; exit 1 ;; esac
[ -n "$(pgrep -P $P -f roles_gate.sh)" ] && { echo "chain6 already runs roles_gate"; exit 1; }
cd /root && setsid nohup bash /root/pcbr/tmp/chain6b.sh > $R/chain6b.out 2>&1 < /dev/null &
sleep 2
kill $P && echo "$(date -u +%FT%TZ) chain6.sh pid $P stopped (replaced by chain6b.sh)" >> $R/CHAIN6.log
sleep 1; ps -o pid=,args= -p $P || echo "chain6 gone"
pgrep -f '^bash /root/pcbr/tmp/chain6b.sh' | while read q; do echo "chain6b pid $q start $(ps -o lstart= -p $q)"; done
tail -n 3 $R/CHAIN6.log
