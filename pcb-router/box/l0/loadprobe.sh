#!/bin/bash
# loadprobe.sh: box load and run queue now (coordinator 11-15: gate2 three arms at 8 x 4 plus P3's workers may
# oversubscribe the 92-core quota), cgroup throttling over 20 s, worker / thread counts per set, and every gate2 / P3
# row with a backstop flag, a crash, a timeout or a wall-clock kill so far (box/rowflags.py) (G)
R=/root/pcbr/data/runs/box
echo "now $(date -u +%FT%TZ); loadavg $(cat /proc/loadavg); nproc $(nproc)"
grep -E '^procs_(running|blocked)' /proc/stat | tr '\n' ' '; echo
echo "cgroup cpu.max: $(cat /sys/fs/cgroup/cpu.max 2>/dev/null)"
s0=$(grep -E '^(nr_periods|nr_throttled|throttled_usec|usage_usec) ' /sys/fs/cgroup/cpu.stat | awk '{print $2}' | tr '\n' ' ')
echo "vmstat 1 x 20 (r = run queue):"; vmstat 1 20 | awk 'NR <= 2 || NR % 4 == 0'
s1=$(grep -E '^(nr_periods|nr_throttled|throttled_usec|usage_usec) ' /sys/fs/cgroup/cpu.stat | awk '{print $2}' | tr '\n' ' ')
echo "cpu.stat (usage_usec nr_periods nr_throttled throttled_usec) before: $s0 after: $s1"
set -- $s0; u0=$1; p0=$2; t0=$3; tu0=$4; set -- $s1
awk -v u0=$u0 -v u1=$1 -v p0=$p0 -v p1=$2 -v t0=$t0 -v t1=$3 -v a=$tu0 -v b=$4 'BEGIN {printf "over ~20 s: cpu used %.1f cores; throttled periods %d of %d; throttled time %.2f s\n", (u1-u0)/2e7, t1-t0, p1-p0, (b-a)/1e6}'
echo "pcbr processes $(pgrep -xc pcbr); their threads $(ps -eLo comm= | grep -cx pcbr); run_set.py run $(pgrep -fc 'run_set.py run'); kicad-cli $(pgrep -fc kicad-cli)"
echo "running pcbr threads (state R): $(ps -eLo stat=,comm= | awk '$2 == "pcbr" && $1 ~ /^R/' | wc -l); all R threads $(ps -eLo stat= | grep -c '^R')"
for s in $(ls -d $R/pw679_4307add_G2* $R/pwm36_4307add_G2* $R/pw679_fd79fd0_P3* $R/pwm36_fd79fd0_P3* 2>/dev/null); do
  echo "$(basename $s): rows $(cat $s/rows.jsonl 2>/dev/null | wc -l) done $([ -s $s/DONE.json ] && echo yes || echo no) workers $(pgrep -fc "run_set.py run $(basename $s) ")"
done
/root/pcbr/venv/bin/python -I /root/pcbr/tmp/rowflags.py $R $(ls -d $R/pw679_4307add_G2* $R/pwm36_4307add_G2* $R/pw679_fd79fd0_P3* $R/pwm36_fd79fd0_P3* 2>/dev/null)
echo "P3 ENV / load log tail:"; tail -n 3 $R/p3_fd79fd0/ENV.txt; tail -n 2 $R/p3_fd79fd0/load.log 2>/dev/null
echo "gate2 ENV tail:"; tail -n 4 $R/gate2_4307add/ENV.txt
