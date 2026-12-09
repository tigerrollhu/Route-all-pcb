#!/bin/bash
# rj_smoke_cmp.sh: rerun box/rejudge_cmp.py on the smoke's three sets (G)
. /root/pcbr/env.sh
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/fd79fd0-202611142309; O=/root/pcbr/data/runs/box/rj_floor_smoke
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
  t0=$(date +%s); nice -n 5 $PY /root/pcbr/tmp/rj/rejudge_cmp.py $O/$s/L0 $O/$s/r1 $O/$s/r2 --code $C --label smoke2_$s --out $O --jobs 3 > $O/cmp2_$s.txt 2>&1; echo "cmp $s rc=$? $(( $(date +%s) - t0 )) s"
  grep -E '^## |verdict flips:|FILL|without fill|differs: [1-9]|  - ' $O/cmp2_$s.txt | cut -c1-300
done
tail -2 $O/cmp2_pwm36_fd79fd0_L0newn.txt
