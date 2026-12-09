#!/bin/bash
# chk33.sh: gate2 sets' DONE counters and row flags; P3_REPORT.md; T4 / L1 slot state; vip 1115i (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
for s in pw679_4307add_G2old pw679_4307add_G2new pw679_4307add_G2newn pwm36_4307add_G2old pwm36_4307add_G2new pwm36_4307add_G2newn; do
  echo "$s: $(grep -E -o '"(done|errors|mem_killed|timeouts|skipped)": [0-9]+' $R/$s/DONE.json | tr '\n' ' ')"
done
[ -f /root/pcbr/tmp/rowflags.py ] && /root/pcbr/venv/bin/python /root/pcbr/tmp/rowflags.py $R/pw679_4307add_G2old $R/pw679_4307add_G2new $R/pw679_4307add_G2newn $R/pwm36_4307add_G2old $R/pwm36_4307add_G2new $R/pwm36_4307add_G2newn 2>&1 | tail -n 12
echo "== P3_REPORT.md"; head -c 12000 $R/p3_fd79fd0/P3_REPORT.md
echo; echo "== T4"; tail -n 3 $R/t4_d1_d1baf90/ENV.txt; cat $R/t4_d1_d1baf90/T4_READOUT.txt 2>/dev/null | tail -n 14
echo "== L1"; tail -n 4 $R/l1_05a3269/ENV.txt
echo "== vip"; cat /root/pcbr/tmp/vip_go2.out
