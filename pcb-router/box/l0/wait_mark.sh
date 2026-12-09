#!/bin/bash
# wait_mark.sh <marker name in R> <max seconds>: wait for a marker, then print it (G)
R=/root/pcbr/data/runs/box; n=0
while [ ! -s $R/$1 ] && [ $n -lt $2 ]; do sleep 10; n=$((n + 10)); done
date -u +%FT%TZ; cat $R/$1 2>/dev/null || echo "no $1 after $2 s"
