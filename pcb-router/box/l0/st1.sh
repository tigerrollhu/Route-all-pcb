#!/bin/bash
# st1.sh: box state before ITEM12 step 0: load, markers, heavy processes, L1 / P5 progress, memory, disk, the four input dirs (G)
R=/root/pcbr/data/runs/box; BD=/root/pcbr/data/runs/pair/classgap_boards_off/boards
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
echo "== markers"; ls -1t $R/*_DONE 2>/dev/null | head -n 12
echo "== processes"; pgrep -af 'run_set.py run|pcbr pair|p5_box.sh|l1.sh|t4_d1.sh|start_lock.sh|pe1_|vip|cargo' | cut -c1-180 | head -n 30
echo "== rows.jsonl of recent sets"
for s in $(ls -1td $R/*_L1* $R/*_P5* $R/*05a3269* 2>/dev/null | head -n 12); do [ -f $s/rows.jsonl ] && echo "$(basename $s) $(grep -c . $s/rows.jsonl) rows"; done
echo "== p5 log"; tail -n 4 /root/p5_box.out 2>/dev/null; ls /root/*.out 2>/dev/null | head -n 20
free -g | head -n 2; df -h /root | tail -n 1
echo "== inputs"; for h in H37 H38 H41 H42; do d=$(ls -d $BD/${h}_*); echo "$h $(basename $d) $(sha256sum $d/board.pcbr | cut -c1-16)"; done
ls -la /root/pcbr/bin/bde9bc4-202611150755/pcbr
