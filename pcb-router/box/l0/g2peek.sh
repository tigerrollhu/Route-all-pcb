#!/bin/bash
# g2peek.sh: what a gate2 / L0 board leaves on disk (work dir and judge dir), sizes, for the re-check package (G)
R=/root/pcbr/data/runs/box
for s in pw679_4307add_G2new pw679_fd79fd0_L0new pw679_fd79fd0_L0old pwm36_4307add_G2new; do
  b=$(ls $R/$s/boards | head -n 3 | tail -n 1)
  echo "== $s / $b"; ls -la $R/$s/boards/$b | awk '{print $5, $9}'
  echo "-- judge dir"; ls -la $R/$s/judge/$b 2>/dev/null | awk '{print $5, $9}'; ls -la $R/$s/judge/$b/fab_floor 2>/dev/null | awk '{print $5, $9}'
  echo "-- set dir"; ls $R/$s | head -20
  echo "-- counts: fab_floor.json $(ls $R/$s/judge/*/fab_floor/fab_floor.json 2>/dev/null | wc -l), judge human_stats $(ls $R/$s/judge/*/human_stats.json 2>/dev/null | wc -l), work human_stats $(ls $R/$s/boards/*/human_stats.json 2>/dev/null | wc -l), routes $(ls $R/$s/boards/*/*.routes 2>/dev/null | wc -l)"
  echo "-- sizes: fab_floor $(du -cb $R/$s/judge/*/fab_floor/fab_floor.json 2>/dev/null | tail -n 1), rows $(du -b $R/$s/rows.jsonl)"
  echo "-- route file names: $(ls $R/$s/boards/*/*.routes 2>/dev/null | sed 's#.*/##' | sort | uniq -c | tr '\n' ' ')"
done
