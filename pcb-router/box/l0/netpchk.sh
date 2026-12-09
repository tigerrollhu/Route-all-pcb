#!/bin/bash
# netpchk.sh: why T-NETP's three boards ended rc=1 at wall 0, and what m6_netp.sh (PID 389063) does now (G)
R=/root/pcbr/data/runs/box; O=$R/m6_netp1
cat $O/ENV.txt; echo "== INPUTS"; head -n 30 $O/INPUTS.txt
for h in H01 H07 H13; do echo "== $h"; ls -la $O/$h | head -n 20; for f in $O/$h/*.log $O/$h/*.err $O/$h/*.txt; do [ -f $f ] && { echo "-- $f"; tail -n 15 $f; }; done; done
echo "== runs.jsonl"; cat $O/runs.jsonl
echo "== m6_netp.sh state"; ps -o pid,stat,etime,wchan:20,args -p 389063 | cut -c1-150; ls -la /proc/389063/fd 2>/dev/null | tail -n 5
pstree -p 389063 2>/dev/null | head -n 5
ls -la $R/m6_netp1_ja 2>&1 | head -n 10
