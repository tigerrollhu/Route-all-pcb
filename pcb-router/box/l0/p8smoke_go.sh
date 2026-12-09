#!/bin/bash
# p8smoke_go.sh: write P8's smoke ids (0344, 0001: both without an S6 repair in L0 NEW's stages.json) and run the smoke,
# sampling the 1-min load every 15 s into $O/smoke_load.log (G)
R=/root/pcbr/data/runs/box; O=$R/p8rungs_fd79fd0; mkdir -p $O
[ -e $O/run ] && { echo "exists $O/run"; exit 1; }
ls $R/pw679_fd79fd0_L0new/boards | grep -E '^(0344|0001)_' > $O/smoke_ids.txt
echo "smoke start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cores $(nproc) cgroup $(cat /sys/fs/cgroup/cpu.max)" >> $O/ENV.txt
bash /root/pcbr/tmp/p8job.sh smoke &
pid=$!
while kill -0 $pid 2>/dev/null; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1 /proc/loadavg) pcbr_threads $(ps -eLo comm | grep -c '^pcbr')" >> $O/smoke_load.log; sleep 15; done
wait $pid
