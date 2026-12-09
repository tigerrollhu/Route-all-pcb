#!/bin/bash
# p5_box.sh [tag]: P5 on the box (judge results/P5/box_spec.md revision 2, a30c480; coordinator 11-15): PW-679 and PW-M
# on L0's baseline arm with the generator list G1a, G1b, G2, G_S5R, G_VIA, G_OPEN, G_R25, G_R100. Tag
# f8a1aa4-L0-202611150747 (p5_tag.sh): L0's tag tree fd79fd0-202611142309 with the six router/py files of f8a1aa4
# (p5-on-l0) and L0's pcbr (sha256 ccbec9d4...), so L0's judge and run_set driver. Placement (coordinator): after the
# A/B rerun on L1 (ABJ_L1_DONE) and the ROLES gate (ROLES_4d75aec_DONE); pair-close (chain7) and T4 may run beside it.
# Both sets start at once, each through start_lock.sh (its own judge lock and KiCad config copy; header "judge lock:
# per set, config copy <sha>" in $O/ENV.txt and <set>/JUDGE_LOCK.txt). Environment: the spec's unset list plus the
# switches L0's launchers unset (BGA_MINVIA, BACKSTOP) and P3's / P5's own (SEED0, GENERATORS); PCBR_LB_PTH unset;
# timeouts 3600 / 3600. Read-outs when both are DONE: router/py/gen_readout.py per set (--set pw679 / pwm) and
# results/P5/scripts/p5_credit.py against pw679_fd79fd0_L0new / pwm36_fd79fd0_L0new with --code = the tag and --tools
# = /root/pcbr/p5tools/tools (tools/l0_table.py 5128537 only). Out $R/p5_<s7>/; marker $R/P5_<s7>_DONE (G)
. /root/pcbr/env.sh
T=${1:-f8a1aa4-L0-202611150747}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/$T; O=$R/p5_$s7; PT=/root/pcbr/p5tools
grep -q 'rc=0' $C/BUILD.done 2>/dev/null || { echo "tag $T not ready"; exit 1; }
for s in pw679_${s7}_P5 pwm36_${s7}_P5; do [ -e $R/$s ] && { echo "exists $s"; exit 1; }; done
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
echo "tag=$T queued=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" > $O/ENV.txt
sed -n '/^== new tag tree/,/^== code_parts/p' $C/COMPOSITE.txt >> $O/ENV.txt
while [ ! -s $R/ABJ_L1_DONE ] || [ ! -s $R/ROLES_4d75aec_DONE ]; do sleep 60; done
echo "$(date -u +%FT%TZ) ABJ_L1_DONE: $(cat $R/ABJ_L1_DONE); ROLES_4d75aec_DONE: $(cat $R/ROLES_4d75aec_DONE)" >> $O/ENV.txt
[ -s $R/LOCK_PERSET_PASS ] || { echo "no LOCK_PERSET_PASS: stop" >> $O/ENV.txt; exit 1; }
echo "judge lock: per set (start_lock.sh); LOCK_PERSET_PASS $(date -u -r $R/LOCK_PERSET_PASS +%FT%TZ): $(head -c 300 $R/LOCK_PERSET_PASS)" >> $O/ENV.txt
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_ROLES PCBR_LB_PTH
unset PCBR_BGA_MINVIA PCBR_BACKSTOP PCBR_SEED0 PCBR_GENERATORS
echo "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')" >> $O/ENV.txt
awk '/MemAvailable/ {printf "mem available at start %.1f GB\n", $2/1048576}' /proc/meminfo >> $O/ENV.txt
echo "cgroup memory at start $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.current) of $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.max)" >> $O/ENV.txt
common="--timeout 3600 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --env PCBR_ROLES=interim --env PCBR_GENERATORS=G1a,G1b,G2,G_S5R,G_VIA,G_OPEN,G_R25,G_R100"
bash $X use $T || exit 1
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh pw679_${s7}_P5 q5_pcbworld_679 8 4 $common >> $O/ENV.txt 2>&1 || { echo "start pw679 failed" >> $O/ENV.txt; exit 1; }
bash $X use $T || exit 1
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh pwm36_${s7}_P5 q_pwm 6 4 $common >> $O/ENV.txt 2>&1 || { echo "start pwm36 failed" >> $O/ENV.txt; exit 1; }
echo "$(date -u +%FT%TZ) both sets started; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
for s in pw679_${s7}_P5 pwm36_${s7}_P5; do
  $PY -c "import json,sys; c=json.load(open(sys.argv[1])); print(sys.argv[2], 'code', c['code'], 'pcbr', c['pcbr'], c['pcbr_sha256'][:16], 'commit', c['commit'][:7], 'env', c['env'], 'timeouts', c['timeout'], c['timeout_hard'])" $R/$s/set.json $s >> $O/ENV.txt
done
( while :; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB rows $(grep -c . $R/pw679_${s7}_P5/rows.jsonl 2>/dev/null) $(grep -c . $R/pwm36_${s7}_P5/rows.jsonl 2>/dev/null)" >> $O/load.log
    [ -s $R/pw679_${s7}_P5/DONE.json ] && [ -s $R/pwm36_${s7}_P5/DONE.json ] && break; sleep 300; done ) &
for s in pwm36_${s7}_P5 pw679_${s7}_P5; do while [ ! -s $R/$s/DONE.json ]; do sleep 60; done
  echo "$(date -u +%FT%TZ) $s DONE: $(tr -d '\n' < $R/$s/DONE.json | head -c 300)" >> $O/ENV.txt; done
cp $R/pw679_${s7}_P5/JUDGE_LOCK.txt $O/JUDGE_LOCK_pw679.txt 2>/dev/null; cp $R/pwm36_${s7}_P5/JUDGE_LOCK.txt $O/JUDGE_LOCK_pwm36.txt 2>/dev/null
cd $O
$PY $C/router/py/gen_readout.py $R/pw679_${s7}_P5/rows.jsonl --set pw679 > $O/GEN_READOUT_pw679.txt 2>&1; echo "gen_readout pw679 rc=$?" >> $O/ENV.txt
$PY $C/router/py/gen_readout.py $R/pwm36_${s7}_P5/rows.jsonl --set pwm > $O/GEN_READOUT_pwm36.txt 2>&1; echo "gen_readout pwm rc=$?" >> $O/ENV.txt
$PY $C/router/py/gen_readout.py $R/pw679_${s7}_P5/rows.jsonl --set pw679 --per-board > $O/GEN_READOUT_pw679_per_board.txt 2>&1
$PY $C/router/py/gen_readout.py $R/pwm36_${s7}_P5/rows.jsonl --set pwm --per-board > $O/GEN_READOUT_pwm36_per_board.txt 2>&1
for q in pw679 pwm36; do
  $PY $PT/results/P5/scripts/p5_credit.py --run $R/${q}_${s7}_P5 --base $R/${q}_fd79fd0_L0new --code $C --tools $PT/tools \
    --md $O/P5_CREDIT_${q}_${s7}_P5.md > $O/p5_credit_$q.log 2>&1; echo "p5_credit $q rc=$?" >> $O/ENV.txt
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/P5_${s7}_DONE
