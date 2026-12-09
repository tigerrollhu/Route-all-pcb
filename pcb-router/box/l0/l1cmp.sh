#!/bin/bash
# l1cmp.sh: L1's by-hand comparison (BOX_STATE 4.2): l1_cmp.py from /root/pcbr/l1_tools (16d9f9fd = bd2156d), gate2
# NEW / NEW-N -> L1 NEW / NEW-N, PW-679 and PW-M, with 05a3269's code; out R/l1_05a3269/cmp (G)
R=/root/pcbr/data/runs/box
[ -s $R/L1_05a3269_DONE ] || { echo "no L1_05a3269_DONE"; exit 1; }
[ -e $R/l1_05a3269/cmp ] && { echo "exists $R/l1_05a3269/cmp"; exit 1; }
sha256sum /root/pcbr/l1_tools/l1_cmp.py | cut -c1-8
cd /root && nice -n 10 env OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 /root/pcbr/venv/bin/python /root/pcbr/l1_tools/l1_cmp.py $R $R/l1_05a3269/cmp \
  --before - pw679_4307add_G2new pw679_4307add_G2newn --after - pw679_05a3269_L1new pw679_05a3269_L1newn \
  --before-m - pwm36_4307add_G2new pwm36_4307add_G2newn --after-m - pwm36_05a3269_L1new pwm36_05a3269_L1newn \
  --code /root/pcbr/code/05a3269-202611150251 --d3 /root/pcbr/l1_tools/pcbworld_d3.json --pwt /root/pcbr/l1_tools/q_pwt.json --label L1_05a3269
echo "l1_cmp rc=$? $(date -u +%FT%TZ)"
ls $R/l1_05a3269/cmp
