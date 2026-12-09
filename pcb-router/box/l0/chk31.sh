#!/bin/bash
# chk31.sh: state check before queuing P5 and PE1's ball wall: bash and run_set drivers, markers, rows per running set,
# memory, load, the built tags (G)
R=/root/pcbr/data/runs/box; G=/root/pcbr/tmp
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
awk '/MemTotal|MemAvailable/ {printf "%s %.1f GB\n", $1, $2/1048576}' /proc/meminfo
echo "cgroup mem: $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.current 2>/dev/null) of $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.max 2>/dev/null); peak $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.peak 2>/dev/null)"
echo "disk: $(df -h /root/pcbr | awk 'NR==2 {print $4" free of "$2}')"
echo "== bash drivers"; pgrep -af '^bash /root/pcbr/tmp/' || true
echo "== run_set drivers"; pgrep -af 'run_set.py (drive|run)' | cut -c1-200 || true
echo "== other heavy"; pgrep -af 'rejudge_l0.py|m5c_judge.py|pcbr pair|pcbr detail|cargo|tune_m6.py' | cut -c1-160 | head -20 || true
echo "== markers"; for m in G2_4307add_DONE P3_fd79fd0_DONE L1_05a3269_DONE ABJ_L1_DONE CHAIN5_DONE CHAIN6_DONE ROLES_4d75aec_DONE CHAIN7_DONE M5CLOSE_825e58a_DONE T4_D1_DONE PAIRS_A_1115G_DONE LOCK_PERSET_PASS; do
  [ -e $R/$m ] && echo "$m: $(head -c 200 $R/$m)" || echo "$m: -"; done
echo "== sets with a driver.pid newer than 11-15 08:00Z: rows / total"
for d in $R/*/; do
  [ -f $d/set.json ] || continue
  [ $d/set.json -nt /root/pcbr/data/runs/box/LOCK_PERSET_PASS ] || [ ! -f $d/DONE.json ] || continue
  n=$(grep -c . $d/rows.jsonl 2>/dev/null); t=$(grep -o '"total": [0-9]*' $d/set.json | grep -o '[0-9]*$')
  echo "$(basename $d) rows $n / $t $( [ -f $d/DONE.json ] && echo DONE)"
done
echo "== abj"; ls $R | grep -i abj | head; for d in $R/abj_1115*; do [ -d $d ] && { echo "$d"; ls $d | head -20; }; done
echo "== code tags"; ls -1t /root/pcbr/code | head -12; echo "current -> $(readlink -f /root/pcbr/code/current)"
echo "== bin fd79fd0"; cat /root/pcbr/bin/fd79fd0-202611142309/pcbr.sha256
echo "== T4"; cat $R/t4_d1_d1baf90/ENV.txt 2>/dev/null | head -5
