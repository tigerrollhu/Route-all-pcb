#!/bin/bash
# rj_floor.sh <jobs>: the judge noise floor (coordinator 11-15). Two fresh rejudges (box/rejudge_l0.py, one fresh
# process per board) of L0's stored copper, all three arms, PW-679 + PW-M, at L0's code tag fd79fd0-202611142309
# (judge-side code: harness = judge-repo a8d2baa = 9f04c87, router-side signoff / bench at fd79fd0). Pass 1 over all six
# sets, then pass 2. The read-out (box/rejudge_cmp.py per set: R1 vs R2, L0 vs R1, L0 vs R2) runs after DONE.
# Out: $R/rj_floor_a8d2baa/<set>/r1, r2; marker $R/rj_floor_a8d2baa/DONE.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
J=${1:-32}; PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/fd79fd0-202611142309; T=/root/pcbr/tmp/rj; R=$PCBR_DATA/runs/box
O=$R/rj_floor_a8d2baa; [ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
SETS="pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn"
{ echo "start=$(date -u +%FT%TZ) jobs=$J code=$C nice=5 load=$(cut -d' ' -f1-3 /proc/loadavg)"; sha256sum $T/rejudge_l0.py $0; } > $O/ENV.txt
for k in 1 2; do
  for s in $SETS; do
    echo "pass $k $s start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
    nice -n 5 $PY $T/rejudge_l0.py run $R/$s $O/$s/r$k --code $C --jobs $J > $O/$s.r$k.log 2>&1
    echo "pass $k $s done $(date -u +%FT%TZ) rc=$? rows=$(wc -l < $O/$s/r$k/rows.jsonl)" >> $O/ENV.txt
  done
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $O/DONE
