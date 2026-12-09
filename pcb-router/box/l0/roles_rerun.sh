#!/bin/bash
# roles_rerun.sh <tag> <q: pw679|pwm36> <ids file> <ref s7>: the ROLES gate's moved boards, rerun alone on a quiet box
# (coordinator 11-15): at the ROLES tag twice, one worker x 4 threads, gate env (L0 NEW): first PCBR_ROLES unset (the
# default, merged), then PCBR_ROLES=interim. roles_cmp.py of each rerun against L1's NEW set on those boards only.
# Identical under interim = the flip moved the board; still different = one of the other commits after 05a3269 did.
# Sets <q>_<s7>_ROLESrr_merged / _interim; out $R/roles_<s7>/rerun_<q>/ (G)
# Judge lock (coordinator 11-15): per set (start_lock.sh; header in $O/ENV.txt and
# <set>/JUDGE_LOCK.txt) only if $R/LOCK_PERSET_PASS exists when this run starts (coordinator 11-15: L1 keeps the gate2 anchor; later runs need not wait out the shared lock); else box.sh start
# with the shared box lock, exactly as roles_rerun_prelock.sh. ENV.txt names the lock used.
. /root/pcbr/env.sh
T=$1; Q=$2; IDS=$3; REF=$4; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
C=/root/pcbr/code/$T; O=$R/roles_$s7/rerun_$Q; mkdir -p $O
case $Q in pw679) QF=q5_pcbworld_679 ;; pwm36) QF=q_pwm ;; *) echo "q?"; exit 2 ;; esac
SRC=$(ls $C/baseline/$QF.json $C/box/$QF.json 2>/dev/null | head -1); [ -n "$SRC" ] || { echo "no queue $QF"; exit 1; }
QJ=$O/q_rerun.json
$PY - $SRC $IDS $QJ <<'EOF'
import json, sys
q = json.load(open(sys.argv[1], encoding="utf-8"))
want = {x.strip() for x in open(sys.argv[2], encoding="utf-8") if x.strip()}
sub = [x for x in q if x["id"] in want]
json.dump(sub, open(sys.argv[3], "w", encoding="utf-8"), indent=1)
print(len(sub), "of", len(want), "boards")
EOF
while [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ] || awk '{exit !($1 >= 8)}' /proc/loadavg; do sleep 60; done   # quiet box
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg); running run_set: $(pgrep -fc '[r]un_set.py run')" >> $O/ENV.txt
if [ -s $R/LOCK_PERSET_PASS ]; then JL=perset
  echo "judge lock: per set (start_lock.sh); LOCK_PERSET_PASS $(date -u -r $R/LOCK_PERSET_PASS +%FT%TZ): $(head -c 300 $R/LOCK_PERSET_PASS)" >> $O/ENV.txt
else JL=shared
  echo "judge lock: shared box lock $PCBR_DATA/runs/.kicad_lock_D (box.sh start, as roles_rerun_prelock.sh): no LOCK_PERSET_PASS at start" >> $O/ENV.txt
fi
st() { if [ $JL = perset ]; then LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh "$@"; else bash $X start "$@"; fi; }
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
for mode in merged interim; do
  S=${Q}_${s7}_ROLESrr_$mode
  [ -e $R/$S ] && { echo "exists $S"; exit 1; }
  if [ $mode = merged ]; then st $S $QJ 1 4 $common || exit 1; else st $S $QJ 1 4 $common --env PCBR_ROLES=interim || exit 1; fi
  while [ ! -s $R/$S/DONE.json ]; do sleep 20; done
  echo "$S done $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
  $PY $G/roles_cmp.py $R/${Q}_${REF}_L1new $R/$S $O --label ${Q}_$mode --ids $IDS $([ $Q = pwm36 ] && echo --pwm) > $O/ROLES_${Q}_$mode.txt 2>&1
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $O/DONE
