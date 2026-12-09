#!/bin/bash
# r0199chk.sh: which routes file 0199's row was signed off on (apply.json, row.json kept / kept_gen / f, stages.json),
# per set: gate2 / L1 x NEW / NEW-N; every *.routes in the board dir and its input/ (G)
R=/root/pcbr/data/runs/box; b=0199_kitspace_USB-LED-Otter
for s in pw679_4307add_G2new pw679_05a3269_L1new pw679_4307add_G2newn pw679_05a3269_L1newn; do d=$R/$s/boards/$b
  echo "==== $s"; find $d -name '*.routes' -printf '%P %s\n'
  head -c 700 $d/apply.json; echo
  grep -o -E '"(kept|kept_gen|f|anchor|routes|final_routes|signoff[a-z_]*)": [^,]{0,120}' $d/row.json | head -n 8
  grep -o -E '"[a-z_]*routes[a-z_]*": [^,]{0,140}' $d/stages.json $d/pipeline.json 2>/dev/null | head -n 8
done
