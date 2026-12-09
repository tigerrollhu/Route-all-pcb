#!/bin/bash
# chk9.sh: chain3 / P8 / E1 state, and whether bench.py / signoff.py (the verdict code l1_cmp.py imports) differ
# between the L0, gate and L1 code tags (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cat /proc/loadavg
echo "== CHAIN3.log"; tail -n 12 $R/CHAIN3.log 2>/dev/null
echo "== P8"; grep -h 'rc=' $R/p8rungs_fd79fd0/ENV.txt 2>/dev/null | tail -3; wc -l < $R/p8rungs_fd79fd0/run/done.jsonl 2>/dev/null
ls $R/p8rungs_fd79fd0 2>/dev/null | head -30
echo "== E1"; ls $R/E1H37_* 2>/dev/null; cat $R/e1h37_4307add/E1_READOUT.txt 2>/dev/null | head -20
ls $R/e1h37_4307add 2>/dev/null | head; tail -n 3 $R/e1h37_4307add/rows.jsonl 2>/dev/null | cut -c1-300
echo "== code tags"; ls -d /root/pcbr/code/*
L0=$(ls -d /root/pcbr/code/fd79fd0-* | head -1); G=/root/pcbr/code/4307add-202611150243; L=/root/pcbr/code/05a3269-202611150251
for f in router/py/bench.py router/py/signoff.py harness/evaluate.py harness/drc.py; do
  echo "$f: L0-G $(cmp -s $L0/$f $G/$f && echo same || echo DIFF) G-L1 $(cmp -s $G/$f $L/$f && echo same || echo DIFF) sha $(sha256sum $L0/$f $G/$f $L/$f 2>/dev/null | cut -c1-12 | tr '\n' ' ')"
done
diff $G/router/py/bench.py $L/router/py/bench.py | head -40
echo "== procs"; ps -eo pid,etimes,args --sort=-etimes | grep -v grep | grep 'chain3\|e1h37\|gate2\|l1.sh\|p8job\|run_set' | cut -c1-200 | head -20
