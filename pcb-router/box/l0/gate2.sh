#!/bin/bash
# gate2.sh <tag> <L0 s7>: the REVIEW_BACKSTOP step-2 gate (coordinator 11-15): L0's three arms at the step-2 tag, L0's
# env and layout (l0_start.sh): OLD = PCBR_HUMAN_REF=1, NEW = default, NEW-N = PCBR_NECKS=0; every arm PCBR_S3_ADAPT=0,
# PCBR_A16=0, timeouts 900 / 3600; PW-679 three arms at once 8 x 4, then PW-M three arms at once 6 x 4. Sets
# pw679_<s7>_G2{old,new,newn}, pwm36_<s7>_G2{old,new,newn}. Then box/route_gate.py per set and arm against L0's set
# (every router route file after the `same` filter, verdicts by evaluate_row, BACKSTOP, board.pcbr raw identity).
# Marker $R/G2_<s7>_DONE.
. /root/pcbr/env.sh
T=$1; REF=$2; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
[ -f /root/pcbr/code/$T/BUILD.done ] || { echo "tag $T not built"; exit 1; }
for q in pw679 pwm36; do for a in old new newn; do [ -e $R/${q}_${s7}_G2$a ] && { echo "exists ${q}_${s7}_G2$a"; exit 1; }; done; done
O=$R/gate2_$s7; mkdir -p $O
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
echo "tag=$T ref=$REF start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" > $O/ENV.txt
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
start() {  # <queue> <set prefix> <workers>
  bash $X start ${2}_G2old $1 $3 4 $common --env PCBR_HUMAN_REF=1
  bash $X start ${2}_G2new $1 $3 4 $common
  bash $X start ${2}_G2newn $1 $3 4 $common --env PCBR_NECKS=0
}
waitset() { for s in "$@"; do while [ ! -s $R/$s/DONE.json ]; do sleep 30; done; done; }
start q5_pcbworld_679 pw679_$s7 8
echo "$(date -u +%FT%TZ) PW-679 arms started" >> $O/ENV.txt
waitset pw679_${s7}_G2old pw679_${s7}_G2new pw679_${s7}_G2newn
echo "$(date -u +%FT%TZ) PW-679 arms done" >> $O/ENV.txt
bash $X use $T
start q_pwm pwm36_$s7 6
echo "$(date -u +%FT%TZ) PW-M arms started" >> $O/ENV.txt
waitset pwm36_${s7}_G2old pwm36_${s7}_G2new pwm36_${s7}_G2newn
echo "$(date -u +%FT%TZ) PW-M arms done" >> $O/ENV.txt
for q in pw679 pwm36; do for a in old new newn; do
  $PY $G/route_gate.py $R/${q}_${REF}_L0$a $R/${q}_${s7}_G2$a $O --label ${q}_$a > $O/GATE_${q}_$a.txt 2>&1
done; done
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/G2_${s7}_DONE
