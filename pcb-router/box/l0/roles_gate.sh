#!/bin/bash
# roles_gate.sh <tag> <ref s7>: the PCBR_ROLES=merged flip's own gate (coordinator 11-15). NEW arm only at a tag on
# router 4d75aec (layer_roles.mode() default merged; PCBR_ROLES unset), L0's NEW env and layout (PCBR_S3_ADAPT=0,
# PCBR_A16=0, timeouts 900 / 3600; PW-679 8 x 4, PW-M 6 x 4, the two sets at once), against L1's NEW arm (<ref s7> =
# 05a3269). Sets pw679_<s7>_ROLESnew, pwm36_<s7>_ROLESnew. Read-outs: box/route_gate.py and box/roles_cmp.py per set
# (no inner layer: board.pcbr byte-identical; PW-M: S3 / S5 routes and rows identical, board.pcbr records listed).
# "merged layer roles" rows from this tag on. Out $R/roles_<s7>/; marker $R/ROLES_<s7>_DONE (G)
# Judge lock (coordinator 11-15): per set (start_lock.sh; header in $O/ENV.txt and
# <set>/JUDGE_LOCK.txt) only if $R/LOCK_PERSET_PASS exists when this run starts (coordinator 11-15: L1 keeps the gate2 anchor; later runs need not wait out the shared lock); else box.sh start
# with the shared box lock, exactly as roles_gate_prelock.sh. ENV.txt names the lock used.
. /root/pcbr/env.sh
T=$1; REF=$2; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
[ -f /root/pcbr/code/$T/BUILD.done ] || { echo "tag $T not built"; exit 1; }
for q in pw679 pwm36; do [ -e $R/${q}_${s7}_ROLESnew ] && { echo "exists ${q}_${s7}_ROLESnew"; exit 1; }
  [ -s $R/${q}_${REF}_L1new/DONE.json ] || { echo "ref set ${q}_${REF}_L1new not done"; exit 1; }; done
O=$R/roles_$s7; mkdir -p $O
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
{ echo "tag=$T ref=$REF start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) label: fully automatic, merged layer roles"
  grep -n 'def mode' -A 12 /root/pcbr/code/$T/router/py/layer_roles.py | head -16; env | grep '^PCBR' | sort
  sha256sum $G/route_gate.py $G/roles_cmp.py | cut -c1-16,65-; } > $O/ENV.txt
if [ -s $R/LOCK_PERSET_PASS ]; then JL=perset
  echo "judge lock: per set (start_lock.sh); LOCK_PERSET_PASS $(date -u -r $R/LOCK_PERSET_PASS +%FT%TZ): $(head -c 300 $R/LOCK_PERSET_PASS)" >> $O/ENV.txt
else JL=shared
  echo "judge lock: shared box lock $PCBR_DATA/runs/.kicad_lock_D (box.sh start, as roles_gate_prelock.sh): no LOCK_PERSET_PASS at start" >> $O/ENV.txt
fi
st() { if [ $JL = perset ]; then LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh "$@"; else bash $X start "$@"; fi; }
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
st pw679_${s7}_ROLESnew q5_pcbworld_679 8 4 $common || { echo "start pw679 failed"; exit 1; }
st pwm36_${s7}_ROLESnew q_pwm 6 4 $common || { echo "start pwm36 failed"; exit 1; }
echo "$(date -u +%FT%TZ) both sets started load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
for q in pw679 pwm36; do while [ ! -s $R/${q}_${s7}_ROLESnew/DONE.json ]; do sleep 30; done; echo "$(date -u +%FT%TZ) $q done" >> $O/ENV.txt; done
for q in pw679 pwm36; do
  $PY $G/route_gate.py $R/${q}_${REF}_L1new $R/${q}_${s7}_ROLESnew $O --label ${q}_new > $O/GATE_${q}_new.txt 2>&1
  $PY $G/roles_cmp.py $R/${q}_${REF}_L1new $R/${q}_${s7}_ROLESnew $O --label ${q}_new $([ $q = pwm36 ] && echo --pwm) > $O/ROLES_${q}_new.txt 2>&1
  echo "$q route_gate / roles_cmp done $(date -u +%FT%TZ)" >> $O/ENV.txt
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/ROLES_${s7}_DONE
