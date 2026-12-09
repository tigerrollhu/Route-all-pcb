#!/bin/bash
# abjls.sh: what is in abj_dev_e_l1/head and dev_e (sizes, table files), to pack the A/B's light files (G)
O=/root/pcbr/data/runs/box/abj_dev_e_l1
for s in head dev_e; do echo "== $s"; du -sh $O/$s/* | head; ls $O/$s/* | head -n 12; done
find $O -maxdepth 3 -name '*.md' -o -maxdepth 3 -name 'TABLE*' | head -n 30
echo "== hum_r2"; cat /root/hum_r2.out
echo "== netp r2"; cat /root/pcbr/data/runs/box/m6_netp1_r2/ENV.txt; cat /root/pcbr/data/runs/box/m6_netp1_r2.out; tail -n 3 /root/pcbr/data/runs/box/m6_netp1_r2/H01/box_stdout.txt
