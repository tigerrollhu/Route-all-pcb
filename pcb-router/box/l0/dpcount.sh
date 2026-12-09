#!/bin/bash
# dpcount.sh: DIFFPAIR records in the work-dir board.pcbr of the sets A's pairs runs will read: boards with any, total (G)
R=/root/pcbr/data/runs/box
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_4307add_G2new pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new; do
  n=0; b=0; t=0
  for f in $R/$s/boards/*/board.pcbr; do
    t=$((t + 1)); c=$(grep -c '^DIFFPAIR ' "$f"); [ "$c" -gt 0 ] && { b=$((b + 1)); n=$((n + c)); }
  done
  echo "$s: boards $t, with DIFFPAIR $b, DIFFPAIR records $n"
done
