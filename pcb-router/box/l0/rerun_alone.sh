#!/bin/bash
# rerun_alone.sh <tag> <q: pw679|pwm36> <arm: old|new|newn> <ids file> <ref set> <gate set> <label> [K=V ...]: the
# moved boards of a gate (gate2, L1, P3) rerun alone on a quiet box before they are attributed to code (coordinator
# 11-15). Waits until no run_set.py worker runs and load1 < 8; one worker x 4 threads; the arm's L0 env (l0_start.sh:
# OLD = PCBR_HUMAN_REF=1, NEW = default, NEW-N = PCBR_NECKS=0; PCBR_S3_ADAPT=0, PCBR_A16=0, timeouts 900 / 3600) plus
# any K=V given (as --env). Set <q>_<s7>_RR<label>. Then route_gate.py --ids (/root/pcbr/rr_tools) of the rerun
# against <ref set> (did the board come back?) and against <gate set> (did the move hold?).
# Out $R/rerun_<s7>_<label>/; marker DONE there (G)
# Judge lock (coordinator 11-15): per set (start_lock.sh; header in $O/ENV.txt and
# <set>/JUDGE_LOCK.txt) only if $R/LOCK_PERSET_PASS exists when this run starts (coordinator 11-15: L1 keeps the gate2 anchor; later runs need not wait out the shared lock); else box.sh start
# with the shared box lock, exactly as rerun_alone_prelock.sh. ENV.txt names the lock used.
. /root/pcbr/env.sh
T=$1; Q=$2; ARM=$3; IDS=$4; REFS=$5; GATES=$6; L=$7; shift 7; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp
PY=/root/pcbr/venv/bin/python; TL=/root/pcbr/rr_tools; C=/root/pcbr/code/$T; O=$R/rerun_${s7}_$L; S=${Q}_${s7}_RR$L
[ -f $C/BUILD.done ] || { echo "tag $T not built"; exit 1; }
[ -e $R/$S ] && { echo "exists $S"; exit 1; }; [ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
case $Q in pw679) QF=q5_pcbworld_679 ;; pwm36) QF=q_pwm ;; *) echo "q?"; exit 2 ;; esac
case $ARM in old) AE="--env PCBR_HUMAN_REF=1" ;; new) AE="" ;; newn) AE="--env PCBR_NECKS=0" ;; *) echo "arm?"; exit 2 ;; esac
SRC=$(ls $C/baseline/$QF.json $C/box/$QF.json 2>/dev/null | head -1); [ -n "$SRC" ] || { echo "no queue $QF"; exit 1; }
cp $IDS $O/ids.txt
$PY - $SRC $O/ids.txt $O/q_rerun.json <<'EOF'
import json, sys
q = json.load(open(sys.argv[1], encoding="utf-8"))
want = {x.strip() for x in open(sys.argv[2], encoding="utf-8") if x.strip()}
sub = [x for x in q if x["id"] in want]
json.dump(sub, open(sys.argv[3], "w", encoding="utf-8"), indent=1)
print(len(sub), "of", len(want), "boards")
EOF
EX=""; for kv in "$@"; do EX="$EX --env $kv"; done
while [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ] || awk '{exit !($1 >= 8)}' /proc/loadavg; do sleep 60; done
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
echo "tag=$T q=$Q arm=$ARM extra=[$*] ref=$REFS gate=$GATES start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" > $O/ENV.txt
sha256sum $TL/route_gate.py | cut -c1-16,65- >> $O/ENV.txt
if [ -s $R/LOCK_PERSET_PASS ]; then JL=perset
  echo "judge lock: per set (start_lock.sh); LOCK_PERSET_PASS $(date -u -r $R/LOCK_PERSET_PASS +%FT%TZ): $(head -c 300 $R/LOCK_PERSET_PASS)" >> $O/ENV.txt
else JL=shared
  echo "judge lock: shared box lock $PCBR_DATA/runs/.kicad_lock_D (box.sh start, as rerun_alone_prelock.sh): no LOCK_PERSET_PASS at start" >> $O/ENV.txt
fi
bash $X use $T || exit 1
if [ $JL = perset ]; then
  LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh $S $O/q_rerun.json 1 4 --timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 $AE $EX || { echo "start $S failed"; exit 1; }
else
  bash $X start $S $O/q_rerun.json 1 4 --timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 $AE $EX
fi
while [ ! -s $R/$S/DONE.json ]; do sleep 20; done
echo "$S done $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
$PY $TL/route_gate.py $R/$REFS $R/$S $O --label vs_ref --ids $O/ids.txt > $O/GATE_vs_ref.txt 2>&1
$PY $TL/route_gate.py $R/$GATES $R/$S $O --label vs_gate --ids $O/ids.txt > $O/GATE_vs_gate.txt 2>&1
echo "rc=0 t=$(date -u +%FT%TZ)" > $O/DONE
