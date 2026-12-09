#!/bin/bash
# loadprobe3.sh: each running board of every live set (running.json): its process tree now (pid, state, cpu%, args
# head) and the newest file in its work dir, to see where the wall time of the running boards goes (G)
R=/root/pcbr/data/runs/box
for s in $(ls -d $R/pw679_4307add_G2* $R/pw679_fd79fd0_P3* 2>/dev/null); do
  [ -s $s/DONE.json ] && continue
  /root/pcbr/venv/bin/python -I -c 'import json,sys; [print(r["pid"], r["id"], int(r["elapsed"])) for r in json.load(open(sys.argv[1]))["running"]]' $s/running.json | \
  while read pid id el; do
    tree=$(pstree -p $pid 2>/dev/null | grep -o '([0-9]*)' | tr -d '()' | tr '\n' ',' | sed 's/,$//')
    leaf=$(ps -o pid=,stat=,pcpu=,etimes=,comm= -p ${tree:-$pid} 2>/dev/null | awk '{print $5 "(" $2 "," $3 "%)"}' | tr '\n' ' ')
    nf=$(ls -t $s/boards/$id 2>/dev/null | head -n 1)
    echo "$(basename $s) $id el=${el}s | ${leaf:-NO PROCESS} | newest $nf"
  done
done
