#!/bin/bash
# kicad_watch.sh <out.tsv> <stop file> [<interval s>] (G, T2R): logs every KiCad python process (ingest.py / signoff.py
# under /usr/bin/python3) the first time it is seen: pid, start time (ps lstart), first-seen UTC, load, cgroup GB, and
# its argv (which names the set and board dir). Light: one ps per interval (default 1 s). Ends when <stop file> exists.
out=$1; stop=$2; iv=${3:-1}
declare -A seen
printf 'pid\tstart\tseen_utc\tload1\tcgroup_gb\targs\n' > $out
while [ ! -e $stop ]; do
  ld=$(cut -d' ' -f1 /proc/loadavg); mg=$(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current)
  while read -r pid l1 l2 l3 l4 l5 args; do
    [ -n "${seen[$pid]}" ] && continue
    seen[$pid]=1
    printf '%s\t%s %s %s %s %s\t%s\t%s\t%s\t%s\n' "$pid" "$l1" "$l2" "$l3" "$l4" "$l5" "$(date -u +%FT%TZ)" "$ld" "$mg" "$args" >> $out
  done < <(ps -eo pid=,lstart=,args= | grep -E '/usr/bin/python3 .*(ingest|signoff)\.py' | grep -v grep)
  sleep $iv
done
