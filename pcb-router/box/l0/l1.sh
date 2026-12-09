#!/bin/bash
# l1.sh <tag> <gate s7>: L1 = A's S0 landing (router 05a3269, parent 4307add = the step-2 gate's commit; coordinator
# 11-15). L0's env exactly (l0_start.sh) for NEW = default and NEW-N = PCBR_NECKS=0; **no OLD arm** (coordinator 11-15:
# L0 already measured the leak with OLD; L1's question, what A's S0 landing changes, is answered by NEW with NEW-N as
# the neck reference); every arm PCBR_S3_ADAPT=0, PCBR_A16=0, timeouts 900 / 3600; PW-679 two arms at once 8 x 4,
# then PW-M 6 x 4. Sets pw679_<s7>_L1{new,newn}, pwm36_<s7>_L1{new,newn}. Compared with the gate run (pw679_<gate>_G2*, pwm36_<gate>_G2*):
# box/route_gate.py per set and arm, then box/l1_cmp.py (before -> after tables, paired lines, S0 board.pcbr by
# record with the 2 nm FILL rule). Marker $R/L1_<s7>_DONE.
# Judge lock (coordinator 11-15, after the identity test R/lockid_L0new2): per set only if the independent re-check of
# that test passed before gate2 ended: marker $R/LOCK_PERSET_PASS (G writes it on the coordinator's word), present
# and not newer than $R/G2_4307add_DONE when this script starts (chain3 starts it right after gate2). Then each set is
# started by start_lock.sh (box.sh start with the set's own judge lock and a byte copy of the KiCad config; header
# "judge lock: per set, config copy <sha>" in $O/ENV.txt and <set>/JUDGE_LOCK.txt). Else box.sh start with the shared
# box lock, exactly as l1_prelock.sh. ENV.txt names the lock used. Nothing else changed.
. /root/pcbr/env.sh
T=$1; GT=$2; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
C=/root/pcbr/code/$T
[ -f $C/BUILD.done ] || { echo "tag $T not built"; exit 1; }
for q in pw679 pwm36; do for a in new newn; do [ -e $R/${q}_${s7}_L1$a ] && { echo "exists ${q}_${s7}_L1$a"; exit 1; }
  [ -s $R/${q}_${GT}_G2$a/DONE.json ] || { echo "gate set ${q}_${GT}_G2$a not done"; exit 1; }; done; done
O=$R/l1_$s7; mkdir -p $O
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
echo "tag=$T gate=$GT start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" > $O/ENV.txt
if [ -s $R/LOCK_PERSET_PASS ] && [ -e $R/G2_4307add_DONE ] && [ ! $R/LOCK_PERSET_PASS -nt $R/G2_4307add_DONE ]; then JL=perset
  echo "judge lock: per set (start_lock.sh); LOCK_PERSET_PASS $(date -u -r $R/LOCK_PERSET_PASS +%FT%TZ): $(head -c 300 $R/LOCK_PERSET_PASS)" >> $O/ENV.txt
else JL=shared
  echo "judge lock: shared box lock $PCBR_DATA/runs/.kicad_lock_D (box.sh start, as l1_prelock.sh): no LOCK_PERSET_PASS before G2_4307add_DONE" >> $O/ENV.txt
fi
st() { if [ $JL = perset ]; then LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh "$@"; else bash $X start "$@"; fi; }
# coordinator 11-15: no new work beside running work until P3 ends
while [ ! -s $R/P3_fd79fd0_DONE ] && pgrep -f '^bash /root/pcbr/tmp/p3.sh' > /dev/null; do sleep 60; done
echo "P3 done ($(cat $R/P3_fd79fd0_DONE 2>/dev/null || echo 'no marker, p3.sh gone')) $(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
# T4 slot (coordinator 11-15 ~15:10Z: "don't hold L1 for PE1"; cap the hold at 15 min, only for T4's quiet minutes):
# while t4_d1.sh waits without T4_D1_DONE, L1 holds here at most 15 min, ending as soon as T4_D1_DONE appears. At the
# cap, a T4 run already in progress (its pcbr, time limit 247.5 s) is let finish so it is not measured under L1's
# load; a T4 that has not started waits for the next real gap. Logged in ENV.txt.
if [ ! -e $R/T4_D1_DONE ] && pgrep -f '^bash /root/pcbr/tmp/t4_d1.sh' > /dev/null; then
  h0=$(date +%s)
  echo "$(date -u +%FT%TZ) T4 slot: L1 holds at most 15 min for C's T4 (t4_d1.sh waiting for an idle box)" >> $O/ENV.txt
  while [ ! -e $R/T4_D1_DONE ] && [ $(( $(date +%s) - h0 )) -lt 900 ]; do sleep 20; done
  if [ ! -e $R/T4_D1_DONE ] && pgrep -f 'bin/d1baf90-202611150515/pcbr detail' > /dev/null; then
    echo "$(date -u +%FT%TZ) T4 slot: cap reached with T4's run in progress; L1 waits for it" >> $O/ENV.txt
    while [ ! -e $R/T4_D1_DONE ] && pgrep -f 'bin/d1baf90-202611150515/pcbr detail' > /dev/null; do sleep 10; done
  fi
  echo "$(date -u +%FT%TZ) T4 slot ends after $(( ($(date +%s) - h0) / 60 )) min: T4_D1_DONE $(cat $R/T4_D1_DONE 2>/dev/null || echo '- (T4 waits for the next gap)')" >> $O/ENV.txt
fi
echo "L1 starts $(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
start() {  # <queue> <set prefix> <workers>
  st ${2}_L1new $1 $3 4 $common || { echo "start ${2}_L1new failed"; exit 1; }
  st ${2}_L1newn $1 $3 4 $common --env PCBR_NECKS=0 || { echo "start ${2}_L1newn failed"; exit 1; }
}
waitset() { for s in "$@"; do while [ ! -s $R/$s/DONE.json ]; do sleep 30; done; done; }
start q5_pcbworld_679 pw679_$s7 8
echo "$(date -u +%FT%TZ) PW-679 arms started" >> $O/ENV.txt
waitset pw679_${s7}_L1new pw679_${s7}_L1newn
echo "$(date -u +%FT%TZ) PW-679 arms done" >> $O/ENV.txt
bash $X use $T
start q_pwm pwm36_$s7 6
echo "$(date -u +%FT%TZ) PW-M arms started" >> $O/ENV.txt
waitset pwm36_${s7}_L1new pwm36_${s7}_L1newn
echo "$(date -u +%FT%TZ) PW-M arms done" >> $O/ENV.txt
for q in pw679 pwm36; do for a in new newn; do
  $PY $G/route_gate.py $R/${q}_${GT}_G2$a $R/${q}_${s7}_L1$a $O --label ${q}_$a > $O/GATE_${q}_$a.txt 2>&1
done; done
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/L1_${s7}_DONE
