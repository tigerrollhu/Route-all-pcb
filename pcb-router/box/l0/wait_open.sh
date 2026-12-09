#!/bin/bash
# wait_open.sh [max s]: wait until the P6 open half logs "open rc=" in ENV.txt or max seconds pass, then chk8.sh (G)
R=/root/pcbr/data/runs/box; M=${1:-300}; t=0
while ! grep -q '^open rc=' $R/p6via_fd79fd0/ENV.txt && [ $t -lt $M ]; do sleep 20; t=$((t + 20)); done
bash /root/pcbr/tmp/chk8.sh
