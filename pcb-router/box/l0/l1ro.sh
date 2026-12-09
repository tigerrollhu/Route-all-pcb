#!/bin/bash
# l1ro.sh: L1's read-out after L1_05a3269_DONE: the by-hand l1cmp.sh, then R/l1_05a3269 (ENV, GATE_*, cmp/) ->
# outbox/l1_05a3269_ro.tgz; prints the gate summaries and the cmp md (G)
R=/root/pcbr/data/runs/box; O=/root/pcbr/outbox/l1_05a3269_ro.tgz
[ -s $R/L1_05a3269_DONE ] || { echo "no L1_05a3269_DONE"; exit 1; }
[ -e $O ] && { echo "exists $O"; exit 1; }
cat $R/L1_05a3269_DONE; tail -n 8 $R/l1_05a3269/ENV.txt
for s in pw679_05a3269_L1new pw679_05a3269_L1newn pwm36_05a3269_L1new pwm36_05a3269_L1newn; do
  echo "$s: $(grep -E -o '"(done|errors|mem_killed|timeouts|skipped)": [0-9]+' $R/$s/DONE.json | tr '\n' ' ')"; done
[ -f /root/pcbr/tmp/rowflags.py ] && /root/pcbr/venv/bin/python /root/pcbr/tmp/rowflags.py $R/pw679_05a3269_L1new $R/pw679_05a3269_L1newn $R/pwm36_05a3269_L1new $R/pwm36_05a3269_L1newn 2>&1 | tail -n 8
bash /root/pcbr/tmp/l1cmp.sh
echo "== GATE files"; ls $R/l1_05a3269
for f in $R/l1_05a3269/GATE_*.txt; do echo "-- $f"; head -n 25 $f; done
echo "== cmp md"; cat $R/l1_05a3269/cmp/L1_05a3269.md 2>/dev/null | head -c 14000
tar -czf $O -C $R l1_05a3269; sha256sum $O; stat -c %s $O
