#!/bin/bash
# st6.sh: drivers alive, ROLES rows, markers, load (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
for p in 1938022 1584828 2506186 2796242; do
  if [ -d /proc/$p ]; then echo "ALIVE $p $(tr '\0' ' ' < /proc/$p/cmdline | cut -c1-100)"; else echo "gone  $p"; fi; done
for s in pw679_4d75aec_ROLESnew pwm36_4d75aec_ROLESnew; do echo "$s rows $(wc -l < $R/$s/rows.jsonl) done $(head -c 80 $R/$s/DONE.json 2>/dev/null)"; done
tail -n 3 $R/roles_4d75aec/ENV.txt; ls $R/ROLES_4d75aec_DONE $R/CHAIN6_DONE 2>&1
tail -n 2 $R/CHAIN7.log 2>/dev/null; pgrep -af 'p5_box|chain7|m5_close' | grep -v pgrep | cut -c1-120
