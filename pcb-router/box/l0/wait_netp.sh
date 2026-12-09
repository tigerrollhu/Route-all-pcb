#!/bin/bash
# wait_netp.sh: wait up to 9 min for M6_NETP1_R2_DONE, then run the read-out netp_ro.sh (G)
R=/root/pcbr/data/runs/box
for i in $(seq 1 54); do [ -s $R/M6_NETP1_R2_DONE ] && break; sleep 10; done
[ -s $R/M6_NETP1_R2_DONE ] || { echo "not done $(date -u +%T)"; cut -c1-150 $R/m6_netp1_ja_r2/runs.jsonl; exit 0; }
bash /root/pcbr/tmp/netp_ro.sh
