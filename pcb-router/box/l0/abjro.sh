#!/bin/bash
# abjro.sh: the A/B rerun on L1 (abj_go_l1b.sh, 1115e on dev_e): ENV, FIELDS.md, ABJ.md, humans; sizes before packing (G)
R=/root/pcbr/data/runs/box; O=$R/abj_dev_e_l1
cat $R/ABJ_L1_DONE; du -sh $O; ls -la $O | head -n 40
echo "== ENV tail"; tail -n 20 $O/ENV.txt
echo "== FIELDS.md"; head -c 3000 $O/FIELDS.md
echo; echo "== ABJ.md"; head -c 12000 $O/ABJ.md
for f in $O/humans*; do echo "== $f"; ls -la $f; [ -f $f ] && head -c 3000 $f; done
