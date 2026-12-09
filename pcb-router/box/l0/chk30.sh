#!/bin/bash
# chk30.sh: state check before the per-set lock switch: our bash drivers and run_set drivers, which scripts still start
# run_set sets via box.sh start, the markers of the queue, the jitter run's progress (G)
R=/root/pcbr/data/runs/box; G=/root/pcbr/tmp
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
echo "== bash drivers"; pgrep -af '^bash /root/pcbr/tmp/' || true
echo "== run_set drivers"; pgrep -af 'run_set.py (drive|run)' | cut -c1-220 || true
echo "== box.sh start callers"; grep -l 'X start\|box.sh start' $G/*.sh 2>/dev/null
echo "== markers"; for m in P3_fd79fd0_DONE G2_4307add_DONE CHAIN6_DONE CHAIN7_DONE L1_05a3269_DONE ABJ_L1_DONE JIT_e8afcb3-202611150556_r2_DONE LOCKID_DONE; do
  [ -e $R/$m ] && echo "$m: $(cat $R/$m)" || echo "$m: -"; done
echo "== jitter r2"; J=$R/jit_e8afcb3-202611150556_r2; for f in $J/rows_*.jsonl; do echo "$(basename $f) $(grep -c . $f)"; done; cat $J/rc.txt 2>/dev/null
echo "== P3"; ls $R | grep -i p3 | head
