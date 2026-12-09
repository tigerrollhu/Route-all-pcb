#!/bin/bash
# chk32.sh: state after gate2: chain drivers, L1's ENV (P3 wait, T4 slot), T4, gate2 read-out files, P3 marker, vip (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
echo "== bash drivers"; pgrep -af '^bash /root/pcbr/tmp/' | cut -c1-150
echo "== run_set drivers"; pgrep -af 'run_set.py run' | grep -o 'root [^ ]*' | sed 's#.*/##'
echo "== l1 ENV"; cat $R/l1_05a3269/ENV.txt 2>/dev/null
echo "== P3 marker: $(cat $R/P3_fd79fd0_DONE 2>/dev/null || echo -)"; tail -n 3 $R/p3_fd79fd0/ENV.txt 2>/dev/null
echo "== T4"; cat $R/t4_d1_d1baf90/ENV.txt 2>/dev/null; cat $R/T4_D1_DONE 2>/dev/null
echo "== gate2"; tail -n 4 $R/gate2_4307add/ENV.txt; ls $R/gate2_4307add/
echo "== CHAIN3.log"; tail -n 5 $R/CHAIN3.log
echo "== vip 1115i"; cat /root/pcbr/tmp/vip_go2.out; grep -c . $R/vip_A_1115i/SUMMARY.txt 2>/dev/null
