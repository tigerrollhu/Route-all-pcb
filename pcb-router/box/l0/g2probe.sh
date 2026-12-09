#!/bin/bash
# g2probe.sh: which work-dir files the S6 repair loop and S3's zero-via rerun leave (for HASHES_2), on L0 and gate2 (G)
R=/root/pcbr/data/runs/box
for s in pw679_fd79fd0_L0new pw679_4307add_G2new; do
  d=$(ls -d $R/$s/boards/0121_* | head -n 1); echo "== $d"; ls -la $d | cut -c30-
done
echo "== names in work dirs, all 12 sets, with counts"
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn \
         pw679_4307add_G2old pw679_4307add_G2new pw679_4307add_G2newn pwm36_4307add_G2old pwm36_4307add_G2new pwm36_4307add_G2newn; do
  echo "-- $s: $(ls $R/$s/boards/*/ | grep -v ':$' | grep -v '^$' | sort | uniq -c | sort -rn | awk '{printf "%s:%s ", $2, $1}')"
done
echo "== board_v.pcbr per set"; for s in $(ls -d $R/*_fd79fd0_L0* $R/*_4307add_G2*); do echo "$(basename $s) $(ls $s/boards/*/board_v.pcbr 2>/dev/null | wc -l)"; done
echo "== stages.json board_file board_v"; for s in $(ls -d $R/*_fd79fd0_L0* $R/*_4307add_G2*); do echo "$(basename $s) $(grep -l 'board_v.pcbr' $s/boards/*/stages.json 2>/dev/null | wc -l)"; done
