#!/bin/bash
# lrprobe2.sh: how P3's and P8's reports were run (ENV.txt, report.log heads, the score.py they used) (G)
R=/root/pcbr/data/runs/box
echo "== p3 ENV"; cat $R/p3_fd79fd0/ENV.txt; echo "== p3 report.log head"; head -n 5 $R/p3_fd79fd0/report.log
echo "== p8 ENV"; cat $R/p8rungs_fd79fd0/ENV.txt; echo "== p8 report.log"; head -n 12 $R/p8rungs_fd79fd0/report.log
echo "== p8 run"; ls $R/p8rungs_fd79fd0/run; cat $R/p8rungs_fd79fd0/run/RUN.json | head -c 1500; echo
ls /root/pcbr/p3_tools /root/pcbr/p8_tools 2>&1 | head -n 20
for f in $(ls /root/pcbr/p3_tools/*.py /root/pcbr/p8_tools/*.py 2>/dev/null); do echo "$(sha256sum $f | cut -c1-16) $(stat -c %s $f) $f"; done
grep -l 'p8_rungs.py report' /root/pcbr/tmp/*.sh 2>/dev/null | head -n 3
grep -l 'p3_report.py' /root/pcbr/tmp/*.sh 2>/dev/null | head -n 3
