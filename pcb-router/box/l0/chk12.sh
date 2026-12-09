#!/bin/bash
# chk12.sh: P8's boards still running (not in done.jsonl), how long, and the processes (G)
O=/root/pcbr/data/runs/box/p8rungs_fd79fd0; date -u +%FT%TZ; cat /proc/loadavg
tail -n 3 $O/run_driver.log | cut -c1-300
ps -eo pid,etimes,args --sort=-etimes | grep -v grep | grep 'pcbr \|pipeline.py\|p8_rungs\|signoff' | cut -c1-260 | head -12
ls -t $O/run/logs | head -5
ls -dt $O/run/one/* 2>/dev/null | head -3
