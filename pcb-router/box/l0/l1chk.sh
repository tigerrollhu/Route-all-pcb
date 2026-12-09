#!/bin/bash
# l1chk.sh: L1 read-out details: 0199's routes before -> after per arm (SOURCE / time lines dropped), its row verdict
# fields, and the four sets' time sums against gate2's (G)
R=/root/pcbr/data/runs/box; b=0199_kitspace_USB-LED-Otter
for a in new newn; do
  A=$R/pw679_4307add_G2$a/boards/$b; B=$R/pw679_05a3269_L1$a/boards/$b
  echo "==== arm $a"; ls $B | head -n 30
  for f in $(cd $B && ls *.routes); do
    x=$(grep -v -E '^(SOURCE|STAT .*time)' $A/$f | sha256sum | cut -c1-12); y=$(grep -v -E '^(SOURCE|STAT .*time)' $B/$f | sha256sum | cut -c1-12)
    echo "$f before $x after $y $( [ $x = $y ] && echo SAME || echo DIFF )"; done
  echo "-- board.pcbr diff"; diff $A/board.pcbr $B/board.pcbr | head -n 12
done
/root/pcbr/venv/bin/python /root/pcbr/tmp/l1rows.py $R $b
