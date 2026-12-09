#!/bin/bash
# p3_go.sh: stop chain4.sh (exact PID, ours; it only waited for CHAIN3_DONE) and start p3.sh and chain5.sh detached
# (G; coordinator 11-15: P3 beside gate2 / L1, memory checked with chk15.sh; T-NETP after L1 by chain5.sh)
R=/root/pcbr/data/runs/box
P=$1
if [ -n "$P" ] && ps -o args= -p $P | grep -q '^bash /root/pcbr/tmp/chain4.sh$'; then
  kill $P; sleep 2
  echo "$(date -u +%FT%TZ) stopped by G (kill $P): replaced by chain5.sh; P3 runs beside gate2 / L1 (coordinator 11-15)" >> $R/CHAIN4.log
fi
ps -o pid,args -p $P | cat
[ -s $R/CHAIN4_DONE ] && echo "CHAIN4_DONE exists?"
grep -E 'MemAvailable' /proc/meminfo; cat /proc/loadavg
cd /root
setsid nohup bash /root/pcbr/tmp/p3.sh > $R/p3.out 2>&1 < /dev/null &
setsid nohup bash /root/pcbr/tmp/chain5.sh > $R/chain5.out 2>&1 < /dev/null &
sleep 40
cat $R/p3_fd79fd0/ENV.txt; cat $R/p3.out | tail -n 20; cat $R/CHAIN5.log
pgrep -af 'p3.sh|chain5.sh|chain3.sh' | grep -v pgrep
ls -la /root/pcbr/code/current; cat /proc/loadavg
