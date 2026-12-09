#!/bin/bash
# pe1_swap.sh: stop pe1_beside.sh by its PID (it waits for load1 <= 10 between H37 and H40; no pcbr child) and start
# pe1_h40.sh detached (G)
G=/root/pcbr/tmp; P=2693172
[ "$(tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null)" = "bash /root/pcbr/tmp/pe1_beside.sh " ] || { echo "PID $P is not pe1_beside.sh"; exit 1; }
pgrep -P $P -af . | grep -q 'pcbr pair' && { echo "pe1_beside.sh has a pcbr child: not stopped"; exit 1; }
kill $P && echo "pe1_beside.sh $P stopped"
bash -n $G/pe1_h40.sh || exit 1
cd /root
setsid nohup bash $G/pe1_h40.sh > $G/pe1_h40.out 2>&1 < /dev/null &
sleep 3; pgrep -af 'pe1_(beside|h40).sh'; pgrep -af 'pcbr pair' | cut -c1-110; tail -n 2 /root/pcbr/data/runs/box/pe1beside_bde9bc4/ENV.txt
