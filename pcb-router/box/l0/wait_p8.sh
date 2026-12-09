#!/bin/bash
# wait_p8.sh [max s]: wait until P8 logs "full rc=" in its ENV.txt or max seconds pass; then progress + load (G)
R=/root/pcbr/data/runs/box; O=$R/p8rungs_fd79fd0; M=${1:-300}; t=0
while ! grep -q '^full rc=' $O/ENV.txt && [ $t -lt $M ]; do sleep 20; t=$((t + 20)); done
echo "P8 done $(wc -l < $O/run/done.jsonl) / 679"; tail -2 $O/ENV.txt; cat $O/load.log; cat /proc/loadavg
grep -c '"timed_out": true' $O/run_driver.log; grep -vc '"rc": 0' $O/run/done.jsonl
