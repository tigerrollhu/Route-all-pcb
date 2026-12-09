#!/bin/bash
# chk8.sh: open half + P8 progress and load (G)
R=/root/pcbr/data/runs/box
echo "open done $(wc -l < $R/p6via_fd79fd0/open/done.jsonl 2>/dev/null) / 33; P8 done $(wc -l < $R/p8rungs_fd79fd0/run/done.jsonl 2>/dev/null) / 679"
tail -3 $R/p6via_fd79fd0/ENV.txt; tail -2 $R/p8rungs_fd79fd0/ENV.txt
sort -k2 -n $R/loadmon_p6open_p8.log | tail -1 | sed 's/^/max load sample: /'; tail -2 $R/loadmon_p6open_p8.log; cat /proc/loadavg
grep -c '"timed_out": true' $R/p6via_fd79fd0/open_driver.log $R/p8rungs_fd79fd0/run_driver.log 2>/dev/null
ls $R/CHAIN2_DONE 2>/dev/null
