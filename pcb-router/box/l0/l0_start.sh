#!/bin/bash
# l0_start.sh <tag>: MERGED P2 / L0 (coordinator 11-14, setup approved). One commit, three arms, fresh set dirs:
# OLD = PCBR_HUMAN_REF=1, NEW = default (width rule 2.15), NEW-N = PCBR_NECKS=0. Every arm: PCBR_S3_ADAPT=0,
# PCBR_A16=0, PCBR_H_RETRY unset, judge at its defaults (extras on, fab check on), timeouts 900 / 3600 s (2327794p).
# PW-679 (q5_pcbworld_679): the three arms at once, 8 workers x 4 threads each; then PW-M (q_pwm): the three arms at
# once, 6 workers x 4 threads each. Marker /root/pcbr/data/runs/box/L0_<s7>_DONE.
. /root/pcbr/env.sh
T=$1; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh
[ -f /root/pcbr/code/$T/BUILD.done ] || { echo "tag $T not built"; exit 1; }
for q in pw679 pwm36; do for a in old new newn; do [ -e $R/${q}_${s7}_L0$a ] && { echo "exists ${q}_${s7}_L0$a"; exit 1; }; done; done
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
start() {  # <queue> <set prefix> <workers>
  bash $X start ${2}_L0old $1 $3 4 $common --env PCBR_HUMAN_REF=1
  bash $X start ${2}_L0new $1 $3 4 $common
  bash $X start ${2}_L0newn $1 $3 4 $common --env PCBR_NECKS=0
}
waitset() { for s in "$@"; do while [ ! -s $R/$s/DONE.json ]; do sleep 30; done; done; }
start q5_pcbworld_679 pw679_$s7 8
echo "$(date -u +%FT%TZ) PW-679 arms started"
waitset pw679_${s7}_L0old pw679_${s7}_L0new pw679_${s7}_L0newn
echo "$(date -u +%FT%TZ) PW-679 arms done"
bash $X use $T
start q_pwm pwm36_$s7 6
echo "$(date -u +%FT%TZ) PW-M arms started"
waitset pwm36_${s7}_L0old pwm36_${s7}_L0new pwm36_${s7}_L0newn
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/L0_${s7}_DONE