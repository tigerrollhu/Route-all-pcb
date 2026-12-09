#!/bin/bash
# t2_box.sh <tag>: LEAKWL T2 on the box (coordinator 11-15). Tag from t2_tag.sh: P5's tag tree (f8a1aa4-L0: L0's tree,
# the six f8a1aa4 files, L0's exe and judge) with router/py/score.py at e4262d1 (ff8b429 own() / valid(), d027fa0
# PCBR_F_BAND2, e4262d1 PCBR_F_TAU0). Arms on P5's sets and generator list exactly as p5_box.sh runs them (the same
# unset list, so the same seeds: PCBR_SEED0 unset; timeouts 3600 / 3600; S3_ADAPT=0, A16=0, ROLES=interim, GENERATORS
# G1a,G1b,G2,G_S5R,G_VIA,G_OPEN,G_R25,G_R100; per-set judge lock + KiCad config copy via start_lock.sh), both arms with
# PCBR_F_TAU0=0.10:
#   T2off: PCBR_F_BAND2 unset;   T2on: PCBR_F_BAND2=1 (PCBR_F_BAND2_P unset: p = 25, the default).
# The two arms of a queue run together, as P5's workers (PW-679 8 x 4 each, PW-M 6 x 4 each): PW-679's pair first
# (64 threads), then PW-M's pair (48), so the load stays under the box's 92 CPUs and both arms of a board see the same
# load. Gate: waits for R/P5_f8a1aa4_DONE and R/LEAKWL_T1_CHECK_PASS (written on the coordinator's word when T1's
# independent check passes), and LOCK_PERSET_PASS. Read-outs when all four are DONE, out $R/t2_<s7>/:
#   - per set, paired by board, W/L on (a), (b), c3, c1 for on against off: results/P5/scripts/p5_credit.py --run <on>
#     --base <off> (P5's verdict tool; its baseline-candidate check reads off's kept row here, so its lines there are
#     not a gate) -> T2_CREDIT_<q>.md; each arm against L0 NEW as P5 read it -> T2_CREDIT_<q>_<arm>_vs_L0new.md;
#   - per-board time and picks, and the F record guard (tau0 0.10 both arms, band2 only on): box/t2_pair.py ->
#     T2_PAIR_<q>.md;
#   - the 4x cap reading and generator coverage per set: router/py/gen_readout.py (--set pw679 / pwm, and --per-board).
# Marker $R/T2_<s7>_DONE (G)
# v2 (11-15 ~19:00Z, the checker's caveat: PCBR_F_TAU0 takes any value in (0, 1)): the arms' env strings are asserted
# before the start (PCBR_F_TAU0=0.10 exactly once on both; PCBR_F_BAND2=1 only on T2on) and again on each set.json's
# env after it; t2_pair.py checks row["f"] on every board (tau0 == PCBR_F_TAU0 == 0.10 on both arms, band2 / band2_p 25
# only on T2on) and exits 2 on any failure, and then the marker reads rc=1 "F RECORD GUARD FAIL" and
# $R/T2_<s7>_FGUARD_FAIL lists the boards. Out dir $R/t2_<s7>_q2 (the first queue's $R/t2_<s7>, stopped by its PID
# while it waited, is kept).
. /root/pcbr/env.sh
T=${1:?tag}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/$T; O=$R/t2_${s7}_q2; PT=/root/pcbr/p5tools
fail() { echo "$(date -u +%FT%TZ) FAIL: $*" >> $O/ENV.txt; echo "rc=1 t=$(date -u +%FT%TZ) $*" > $R/T2_${s7}_DONE; exit 1; }
grep -q 'rc=0' $C/BUILD.done 2>/dev/null || { echo "tag $T not ready"; exit 1; }
for q in pw679 pwm36; do for a in T2off T2on; do [ -e $R/${q}_${s7}_$a ] && { echo "exists ${q}_${s7}_$a"; exit 1; }; done; done
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
echo "tag=$T queued=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
sed -n '/^== new tag tree/,/^== code_parts/p' $C/COMPOSITE.txt >> $O/ENV.txt
while [ ! -s $R/P5_f8a1aa4_DONE ] || [ ! -s $R/LEAKWL_T1_CHECK_PASS ]; do sleep 60; done
echo "$(date -u +%FT%TZ) P5_f8a1aa4_DONE: $(cat $R/P5_f8a1aa4_DONE); LEAKWL_T1_CHECK_PASS: $(head -c 300 $R/LEAKWL_T1_CHECK_PASS)" >> $O/ENV.txt
[ -s $R/LOCK_PERSET_PASS ] || { echo "no LOCK_PERSET_PASS: stop" >> $O/ENV.txt; exit 1; }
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
( while :; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB rows $(for q in pw679 pwm36; do for a in T2off T2on; do printf '%s ' $(grep -c . $R/${q}_${s7}_$a/rows.jsonl 2>/dev/null); done; done)" >> $O/load.log
    [ -s $R/pwm36_${s7}_T2off/DONE.json ] && [ -s $R/pwm36_${s7}_T2on/DONE.json ] && break; sleep 300; done ) &
pair() {  # <q> <queue file> <workers>: both arms at once, then wait for both
  q=$1; qf=$2; w=$3
  bash $X use $T || exit 1
  LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ${q}_${s7}_T2off $qf $w 4 $common >> $O/ENV.txt 2>&1 || { echo "start ${q} T2off failed" >> $O/ENV.txt; exit 1; }
  bash $X use $T || exit 1
  LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ${q}_${s7}_T2on $qf $w 4 $common $ON >> $O/ENV.txt 2>&1 || { echo "start ${q} T2on failed" >> $O/ENV.txt; exit 1; }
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
}
pair pw679 q5_pcbworld_679 8
pair pwm36 q_pwm 6
cd $O
for q in pw679 pwm36; do gs=$([ $q = pw679 ] && echo pw679 || echo pwm)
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
  [ $rc = 0 ] || { echo "$q: $(grep -c '^- ' $O/T2_PAIR_$q.md) F record problems, see $O/T2_PAIR_$q.md" >> $R/T2_${s7}_FGUARD_FAIL; GF=1; }
done
[ -n "$GF" ] && fail "F RECORD GUARD FAIL (tau0 != 0.10 or band2 on the wrong arm): $(tr '\n' ' ' < $R/T2_${s7}_FGUARD_FAIL)"
echo "rc=0 t=$(date -u +%FT%TZ) F record guard PASS on both queues" > $R/T2_${s7}_DONE
