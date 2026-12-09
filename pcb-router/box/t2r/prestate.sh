#!/bin/bash
# prestate.sh (G, 11-16): the box-state line before the full T2R (director's condition 2): free memory, the running
# process list (our job kinds counted; every non-kernel process listed) and load. Written to
# $R/T2R_FULL_9c73490_PRESTATE.txt (for the T2R read-out); read-only otherwise.
R=/root/pcbr/data/runs/box; P=$R/T2R_FULL_9c73490_PRESTATE.txt
[ -e $P ] && { echo "exists $P"; exit 1; }
{
  echo "T2R full pre-start box state $(date -u +%FT%TZ)"
  echo "load $(cut -d' ' -f1-3 /proc/loadavg); nproc $(nproc)"
  echo "memory: $(grep -E '^(MemTotal|MemAvailable|MemFree):' /proc/meminfo | tr -s ' ' | tr '\n' ' ')"
  echo "cgroup memory.current $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.current) of memory.max $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.max)"
  echo "job processes: run_set $(pgrep -fc '[r]un_set.py') pcbr $(ps -eo comm | grep -c '^pcbr$') java $(pgrep -fc '[j]ava') kicad-python $(pgrep -fc '[/]usr/bin/python3 ') venv-python $(pgrep -fc '[v]env/bin/python') t2r $(pgrep -fc '[t]2r_pool.py|[t]2r_job.py') band/proof/rejudge/f1/h15x $(pgrep -fc '[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[f]1_run.py|[h]15x_')"
  echo "every process (pid ppid etimes pcpu rss args), kernel threads left out:"
  ps -eo pid,ppid,etimes,pcpu,rss,args --sort=pid | awk 'NR==1 || $6 !~ /^\[/' | cut -c1-200
} > $P
cat $P
