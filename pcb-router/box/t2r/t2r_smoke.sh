#!/bin/bash
# t2r_smoke.sh (G, 11-16): T2R smoke on the HT-35 gate's tag 9c73490-202611151253 (router 9c73490, judge 839caa6;
# director's ruling on T2R's tree, FABFLOOR_LEAKWL_FABLE.md). Both T2R arms on 4 boards: PW-679 0167 + 0589, PW-M
# 0390 + 0425, each arm 2 workers x 4 threads, all four sets at once. Arms exactly as T2 (box/l0/t2_box.sh v2: the same
# unset list, timeouts 3600 / 3600, S3_ADAPT=0, A16=0, ROLES=interim, P5's eight generators, PCBR_F_TAU0=0.10 both,
# PCBR_F_BAND2=1 only on the on arm) plus PCBR_SEED0=1 in both. Then:
#   - the validity line on every row (t2r_valid.py: fab_floor_version 7, fab_inputs "landing", router_contract_checked,
#     judge not dirty) and the record guards (tau0, band2, seed, 600 det-s);
#   - the v2 copy: every smoke row rejudged under L0's pack (code/fd79fd0-202611142309, judge 7c86795) with
#     box/rejudge_l0.py (the tag's copy): can v2 judge the new tree's rows?
#   - t2_pair.py (F record guard) per queue;
#   - kicad_watch.sh: start time, load and cgroup memory of every KiCad python step in both arms (slot from bench.log).
# Out $R/t2r_9c73490_smoke; marker $R/T2R_SMOKE_9c73490_DONE (rc, step). Never beside another job: stops if the box
# is not quiet (G)
set -u
. /root/pcbr/env.sh
T=9c73490-202611151253; s7=9c73490; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; D=/root/pcbr/tmp/t2r
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/$T; L0=/root/pcbr/code/fd79fd0-202611142309; O=$R/t2r_${s7}_smoke
SETS="pw679_${s7}_T2Rsmk_off pw679_${s7}_T2Rsmk_on pwm36_${s7}_T2Rsmk_off pwm36_${s7}_T2Rsmk_on"
step=start
note() { echo "$(date -u +%FT%TZ) $*" >> $O/ENV.txt; }
[ -e $O ] && { echo "exists $O"; exit 1; }
mkdir -p $O
trap 'rc=$?; touch $O/WATCH_STOP; note "exit rc=$rc step=$step"; echo "rc=$rc step=$step t=$(date -u +%FT%TZ)" > $R/T2R_SMOKE_${s7}_DONE' EXIT
echo "T2R smoke tag=$T start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
grep -q 'rc=0' $C/BUILD.done 2>/dev/null || { note "tag $T not built"; exit 1; }
for s in $SETS; do [ -e $R/$s ] && { note "exists $R/$s"; exit 1; }; done
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[f]reerouting'); f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k freerouting $j other $f"; exit 4; }
step=queues
$PY $D/t2r_q.py $C/baseline/q5_pcbworld_679.json $O/q_pw679_smoke.json 0167_ 0589_ >> $O/ENV.txt 2>&1 || exit 1
$PY $D/t2r_q.py $C/box/q_pwm.json $O/q_pwm36_smoke.json 0390_ 0425_ >> $O/ENV.txt 2>&1 || exit 1
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_ROLES PCBR_LB_PTH
unset PCBR_BGA_MINVIA PCBR_BACKSTOP PCBR_SEED0 PCBR_GENERATORS PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
note "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')"
common="--timeout 3600 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --env PCBR_ROLES=interim --env PCBR_GENERATORS=G1a,G1b,G2,G_S5R,G_VIA,G_OPEN,G_R25,G_R100 --env PCBR_F_TAU0=0.10 --env PCBR_SEED0=1"
ON="--env PCBR_F_BAND2=1"
[ "$(echo " $common " | grep -o ' PCBR_F_TAU0=[^ ]*' | tr -d ' ')" = "PCBR_F_TAU0=0.10" ] || { note "common lacks exactly one PCBR_F_TAU0=0.10"; exit 1; }
[ "$(echo " $common " | grep -o ' PCBR_SEED0=[^ ]*' | tr -d ' ')" = "PCBR_SEED0=1" ] || { note "common lacks exactly one PCBR_SEED0=1"; exit 1; }
echo " $common " | grep -q 'BAND2' && { note "common holds a BAND2 switch"; exit 1; }
note "switch strings checked: common has PCBR_F_TAU0=0.10 and PCBR_SEED0=1 once each, no BAND2; on arm adds $ON"
bash $D/kicad_watch.sh $O/kicad_steps.tsv $O/WATCH_STOP 1 &
( while [ ! -e $O/WATCH_STOP ]; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB" >> $O/load.log; sleep 30; done ) &
step=start_sets
bash $X use $T >> $O/ENV.txt 2>&1 || exit 1
for q in pw679 pwm36; do
  LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ${q}_${s7}_T2Rsmk_off $O/q_${q}_smoke.json 2 4 $common >> $O/ENV.txt 2>&1 || { note "start ${q} off failed"; exit 1; }
  LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ${q}_${s7}_T2Rsmk_on $O/q_${q}_smoke.json 2 4 $common $ON >> $O/ENV.txt 2>&1 || { note "start ${q} on failed"; exit 1; }
done
note "4 sets started; load $(cut -d' ' -f1-3 /proc/loadavg)"
step=wait
for s in $SETS; do while [ ! -s $R/$s/DONE.json ]; do sleep 20; done; note "$s DONE: $(tr -d '\n' < $R/$s/DONE.json | head -c 260)"; done
step=valid
$PY $D/t2r_valid.py --sets $(for s in $SETS; do printf '%s ' $R/$s; done) --json $O/valid.json > $O/VALID.txt 2>&1
note "t2r_valid rc $? : $(tail -n 1 $O/VALID.txt)"
step=v2
for s in $SETS; do
  $PY $C/box/rejudge_l0.py run $R/$s $O/v2_$s --code $L0 --jobs 2 > $O/v2_$s.log 2>&1; note "v2 rejudge $s rc $?"
done
$PY $D/t2r_valid.py --sets $(for s in $SETS; do printf '%s ' $R/$s; done) --v2 $(for s in $SETS; do printf '%s ' $O/v2_$s; done) > $O/VALID_v2.txt 2>&1
note "t2r_valid with v2 rc $?"
step=pair
for q in pw679 pwm36; do
  $PY $G/t2_pair.py $R/${q}_${s7}_T2Rsmk_off $R/${q}_${s7}_T2Rsmk_on $O/T2R_PAIR_$q.md > $O/t2_pair_$q.log 2>&1; note "t2_pair $q rc $?"
done
step=done
