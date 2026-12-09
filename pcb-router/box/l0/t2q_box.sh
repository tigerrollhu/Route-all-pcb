#!/bin/bash
# t2q_box.sh <tag> <q>: LEAKWL T2 on the box for ONE queue, q = pwm36 or pw679. Written 11-15 ~19:20Z for the
# coordinator's "start T2's PW-M pair now beside P5's PW-679", withdrawn minutes later before anything was staged or
# started ("P5's total has to stay independent of load"): NOT LAUNCHED; t2_box.sh v2 (PID 4115326) stays the one queued
# T2 driver. Kept with both queues gated on P5_f8a1aa4_DONE, so it is safe if ever used. t2_box.sh v2 (3ad23ab) split
# by queue, nothing else changed in the arms, the read-outs or the guards:
#   - tag from t2_tag.sh (P5's tag tree with router/py/score.py at e4262d1); P5's sets, generator list, unset list,
#     timeouts 3600 / 3600, S3_ADAPT=0, A16=0, ROLES=interim, per-set judge lock + KiCad config copy via start_lock.sh;
#   - both arms PCBR_F_TAU0=0.10; T2off: PCBR_F_BAND2 unset; T2on: PCBR_F_BAND2=1 (PCBR_F_BAND2_P unset: p = 25);
#   - the two arms run together, as P5's workers (PW-679 8 x 4 each = 64 threads, PW-M 6 x 4 each = 48);
#   - guards as v2: the switch strings asserted before the start, each set.json's env after it, t2_pair.py's F record
#     check on every row (exit 2 -> marker rc=1 "F RECORD GUARD FAIL", R/T2_<s7>_<q>_FGUARD_FAIL lists the problems).
# Gates: both queues wait for R/P5_f8a1aa4_DONE and R/LEAKWL_T1_CHECK_PASS and need R/LOCK_PERSET_PASS; pw679 also
# waits, so that the load stays under the box's 92 CPUs (64 + 48 > 92), for R/T2_<s7>_pwm36_DONE (written on success
# and on every failure path).
# Read-outs per queue, out $R/t2_<s7>_<q>/: gen_readout per arm (+ --per-board); p5_credit each arm vs L0 NEW
# (T2_CREDIT_<q>_<arm>_vs_L0new.md) and on vs off (T2_CREDIT_<q>.md); t2_pair.py -> T2_PAIR_<q>.md.
# Marker $R/T2_<s7>_<q>_DONE (G)
. /root/pcbr/env.sh
T=${1:?tag}; q=${2:?pwm36 or pw679}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/$T; O=$R/t2_${s7}_$q; PT=/root/pcbr/p5tools; M=$R/T2_${s7}_${q}_DONE
case $q in pw679) qf=q5_pcbworld_679; w=8; gs=pw679 ;; pwm36) qf=q_pwm; w=6; gs=pwm ;; *) echo "q must be pwm36 or pw679"; exit 1 ;; esac
grep -q 'rc=0' $C/BUILD.done 2>/dev/null || { echo "tag $T not ready"; exit 1; }
for a in T2off T2on; do [ -e $R/${q}_${s7}_$a ] && { echo "exists ${q}_${s7}_$a"; exit 1; }; done
[ -e $O ] && { echo "exists $O"; exit 1; }; [ -e $M ] && { echo "exists $M"; exit 1; }; mkdir -p $O
fail() { echo "$(date -u +%FT%TZ) FAIL: $*" >> $O/ENV.txt; echo "rc=1 t=$(date -u +%FT%TZ) $*" > $M; exit 1; }
echo "tag=$T q=$q queued=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
sed -n '/^== new tag tree/,/^== code_parts/p' $C/COMPOSITE.txt >> $O/ENV.txt
if [ $q = pw679 ]; then
  while [ ! -s $R/P5_f8a1aa4_DONE ] || [ ! -s $R/LEAKWL_T1_CHECK_PASS ] || [ ! -s $R/T2_${s7}_pwm36_DONE ]; do sleep 60; done
  echo "$(date -u +%FT%TZ) P5_f8a1aa4_DONE: $(cat $R/P5_f8a1aa4_DONE); T2_${s7}_pwm36_DONE: $(cat $R/T2_${s7}_pwm36_DONE); LEAKWL_T1_CHECK_PASS: $(head -c 300 $R/LEAKWL_T1_CHECK_PASS)" >> $O/ENV.txt
else
  while [ ! -s $R/P5_f8a1aa4_DONE ] || [ ! -s $R/LEAKWL_T1_CHECK_PASS ]; do sleep 60; done
  echo "$(date -u +%FT%TZ) P5_f8a1aa4_DONE: $(cat $R/P5_f8a1aa4_DONE); LEAKWL_T1_CHECK_PASS: $(head -c 300 $R/LEAKWL_T1_CHECK_PASS)" >> $O/ENV.txt
fi
[ -s $R/LOCK_PERSET_PASS ] || fail "no LOCK_PERSET_PASS"
echo "judge lock: per set (start_lock.sh); LOCK_PERSET_PASS $(date -u -r $R/LOCK_PERSET_PASS +%FT%TZ)" >> $O/ENV.txt
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_ROLES PCBR_LB_PTH
unset PCBR_BGA_MINVIA PCBR_BACKSTOP PCBR_SEED0 PCBR_GENERATORS PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
echo "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')" >> $O/ENV.txt
echo "cgroup memory at start $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.current) of $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.max)" >> $O/ENV.txt
common="--timeout 3600 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --env PCBR_ROLES=interim --env PCBR_GENERATORS=G1a,G1b,G2,G_S5R,G_VIA,G_OPEN,G_R25,G_R100 --env PCBR_F_TAU0=0.10"
ON="--env PCBR_F_BAND2=1"
# the arms' switch strings, before anything starts: PCBR_F_TAU0=0.10 exactly once in $common, no BAND2 in $common,
# PCBR_F_BAND2=1 only in $ON
[ "$(echo " $common " | grep -o ' PCBR_F_TAU0=[^ ]*' | tr -d ' ')" = "PCBR_F_TAU0=0.10" ] || fail "common lacks exactly one PCBR_F_TAU0=0.10"
echo " $common " | grep -q 'BAND2' && fail "common holds a BAND2 switch"
[ "$ON" = "--env PCBR_F_BAND2=1" ] || fail "on-arm switch is not PCBR_F_BAND2=1"
echo "switch strings checked: common has PCBR_F_TAU0=0.10 once and no BAND2; on arm adds $ON" >> $O/ENV.txt
( while :; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB rows $(for a in T2off T2on; do printf '%s ' $(grep -c . $R/${q}_${s7}_$a/rows.jsonl 2>/dev/null); done) P5 pw679 $(grep -c . $R/pw679_f8a1aa4_P5/rows.jsonl 2>/dev/null)" >> $O/load.log
    [ -s $R/${q}_${s7}_T2off/DONE.json ] && [ -s $R/${q}_${s7}_T2on/DONE.json ] && break; sleep 300; done ) &
bash $X use $T || fail "box.sh use $T"
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ${q}_${s7}_T2off $qf $w 4 $common >> $O/ENV.txt 2>&1 || fail "start ${q} T2off"
bash $X use $T || fail "box.sh use $T"
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ${q}_${s7}_T2on $qf $w 4 $common $ON >> $O/ENV.txt 2>&1 || fail "start ${q} T2on"
echo "$(date -u +%FT%TZ) $q T2off + T2on started; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
for a in T2off T2on; do
  $PY -c "import json,sys; c=json.load(open(sys.argv[1])); print(sys.argv[2], 'code', c['code'], 'pcbr', c['pcbr'], c['pcbr_sha256'][:16], 'commit', c['commit'][:7], 'env', c['env'], 'timeouts', c['timeout'], c['timeout_hard'])" $R/${q}_${s7}_$a/set.json ${q}_${s7}_$a >> $O/ENV.txt
  # each set's env as run_set recorded it: PCBR_F_TAU0 == "0.10" on both; PCBR_F_BAND2 == "1" on T2on, absent on T2off
  $PY - $R/${q}_${s7}_$a/set.json $a <<'EOF' >> $O/ENV.txt 2>&1 || fail "${q}_${s7}_$a set.json env check"
import json, sys
e = json.load(open(sys.argv[1]))["env"]; on = sys.argv[2] == "T2on"
ok = e.get("PCBR_F_TAU0") == "0.10" and (e.get("PCBR_F_BAND2") == "1" if on else "PCBR_F_BAND2" not in e) and "PCBR_F_BAND2_P" not in e
print(sys.argv[1], "env check", "PASS" if ok else "FAIL", {k: v for k, v in e.items() if k.startswith("PCBR_F_")})
sys.exit(0 if ok else 1)
EOF
done
for a in T2off T2on; do while [ ! -s $R/${q}_${s7}_$a/DONE.json ]; do sleep 60; done
  echo "$(date -u +%FT%TZ) ${q}_${s7}_$a DONE: $(tr -d '\n' < $R/${q}_${s7}_$a/DONE.json | head -c 300)" >> $O/ENV.txt; done
cd $O
for a in T2off T2on; do s=${q}_${s7}_$a
  cp $R/$s/JUDGE_LOCK.txt $O/JUDGE_LOCK_$s.txt 2>/dev/null
  $PY $C/router/py/gen_readout.py $R/$s/rows.jsonl --set $gs > $O/GEN_READOUT_$s.txt 2>&1; echo "gen_readout $s rc=$?" >> $O/ENV.txt
  $PY $C/router/py/gen_readout.py $R/$s/rows.jsonl --set $gs --per-board > $O/GEN_READOUT_${s}_per_board.txt 2>&1
  $PY $PT/results/P5/scripts/p5_credit.py --run $R/$s --base $R/${q}_fd79fd0_L0new --code $C --tools $PT/tools \
    --md $O/T2_CREDIT_${q}_${a}_vs_L0new.md > $O/t2_credit_${q}_${a}_vs_L0new.log 2>&1; echo "p5_credit $s vs L0new rc=$?" >> $O/ENV.txt
done
$PY $PT/results/P5/scripts/p5_credit.py --run $R/${q}_${s7}_T2on --base $R/${q}_${s7}_T2off --code $C --tools $PT/tools \
  --md $O/T2_CREDIT_$q.md > $O/t2_credit_$q.log 2>&1; echo "p5_credit $q on vs off rc=$?" >> $O/ENV.txt
$PY $G/t2_pair.py $R/${q}_${s7}_T2off $R/${q}_${s7}_T2on $O/T2_PAIR_$q.md > $O/t2_pair_$q.log 2>&1; rc=$?
echo "t2_pair $q rc=$rc" >> $O/ENV.txt
if [ $rc != 0 ]; then
  echo "$q: $(grep -c '^- ' $O/T2_PAIR_$q.md) F record problems, see $O/T2_PAIR_$q.md" >> $R/T2_${s7}_${q}_FGUARD_FAIL
  fail "F RECORD GUARD FAIL (tau0 != 0.10 or band2 on the wrong arm): $(tr '\n' ' ' < $R/T2_${s7}_${q}_FGUARD_FAIL)"
fi
echo "rc=0 t=$(date -u +%FT%TZ) F record guard PASS ($q)" > $M
