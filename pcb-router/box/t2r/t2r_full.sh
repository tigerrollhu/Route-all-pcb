#!/bin/bash
# t2r_full.sh (G, 11-16): the full T2R on the director's go only (FABFLOOR_LEAKWL_FABLE.md: T2R's tree, lines, error
# rule 48c1433, one run environment cb5d7f9). Tag 9c73490-202611151253 (router 9c73490, judge 839caa6, fab_floor v7).
# Arms exactly as the smoke and the 4-board pool test (t2r_ptest.sh, IDENTICAL to the smoke on 06:48:20Z 11-16): the
# same unset list, timeouts 3600 / 3600, S3_ADAPT=0, A16=0, ROLES=interim, P5's eight generators, PCBR_F_TAU0=0.10 and
# PCBR_SEED0=1 on both, PCBR_F_BAND2=1 only on. One pool (t2r_pool.py) for both arms and both queues: PW-679 (679
# boards) then PW-M (36), jobs alternating off / on by board, 16 slots x 4 threads (T2's PW-679 load: 8 + 8 workers),
# a fresh template copy (d9c873407d0423a8) per job, the error rule inside the pool (reruns alone, at most 2; dropped
# boards named; > 5 dropped: VOID). Then the read-outs' inputs:
#   - t2r_valid.py on the four sets (the validity line and the record guards) and with --v2;
#   - the v2 copy: every row rejudged under L0's pack (code/fd79fd0-202611142309, judge 7c86795) by the tag's
#     box/rejudge_l0.py, --jobs 16, one set after the other (label "v2, pooled line only");
#   - t2_pair.py per queue (F record guard, picks, time);
#   - P5's verdict tool per queue, on vs off under the tag's judge (as T2): T2R_CREDIT_<q>.md (a read-out aid; the
#     lines are read in the read-out, with the error rule's dropped boards out of both arms);
#   - the KiCad step log joined with the pool's ledger (arm, slot, start order).
# Labels: rows "T2R, seed 1, fab_floor v7 full (judge 839caa6)"; the rejudge copy "v2, pooled line only".
# Gate: R/T2R_PTEST2_9c73490_DONE reads identity=IDENTICAL; the box is quiet. Out $R/t2r_9c73490_full; sets
# {pw679,pwm36}_9c73490_T2R_{off,on}; marker $R/T2R_FULL_9c73490_DONE (rc, step, pool verdict). Deletes nothing (G)
set -u
. /root/pcbr/env.sh
T=9c73490-202611151253; s7=9c73490; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; D=/root/pcbr/tmp/t2rp2
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/$T; L0=/root/pcbr/code/fd79fd0-202611142309; PT=/root/pcbr/p5tools
O=$R/t2r_${s7}_full; MK=$R/T2R_FULL_${s7}_DONE
SETS="pw679_${s7}_T2R_off pw679_${s7}_T2R_on pwm36_${s7}_T2R_off pwm36_${s7}_T2R_on"
LABEL="T2R, seed 1, fab_floor v7 full (judge 839caa6)"; LABEL2="v2, pooled line only"
step=start; pv=-
note() { echo "$(date -u +%FT%TZ) $*" >> $O/ENV.txt; }
[ -e $O ] && { echo "exists $O"; exit 1; }
[ -e $MK ] && { echo "exists $MK"; exit 1; }
mkdir -p $O
trap 'rc=$?; touch $O/WATCH_STOP; note "exit rc=$rc step=$step pool=$pv"; echo "rc=$rc step=$step pool=$pv t=$(date -u +%FT%TZ) label: $LABEL" > $MK' EXIT
echo "T2R full ($LABEL) tag=$T start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
note "scripts: $(cd $D && sha256sum t2r_pool.py t2r_job.py t2r_valid.py t2r_q.py kicad_watch.sh | cut -c1-16,65- | tr '\n' ' ')"
note "tag run_set.py $(sha256sum $C/box/run_set.py | cut -c1-16); rejudge_l0.py $(sha256sum $C/box/rejudge_l0.py | cut -c1-16)"
grep -q 'rc=0' $C/BUILD.done 2>/dev/null || { note "tag $T not built"; exit 1; }
grep -q 'identity=IDENTICAL' $R/T2R_PTEST2_${s7}_DONE 2>/dev/null || { note "the 4-board pool test is not IDENTICAL"; exit 4; }
note "pool test: $(head -c 200 $R/T2R_PTEST2_${s7}_DONE)"
for s in $SETS; do [ -e $R/$s ] && { note "exists $R/$s"; exit 1; }; done
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava'); f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[t]2r_pool.py|[t]2r_job.py|[h]15x_')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k java $j other $f"; exit 4; }
step=parse
for s in t2r_pool.py t2r_job.py t2r_valid.py; do $PY -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' $D/$s >> $O/ENV.txt 2>&1 || { note "$s does not parse"; exit 1; }; done
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_ROLES PCBR_LB_PTH
unset PCBR_BGA_MINVIA PCBR_BACKSTOP PCBR_SEED0 PCBR_GENERATORS PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
note "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')"
common="--env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --env PCBR_ROLES=interim --env PCBR_GENERATORS=G1a,G1b,G2,G_S5R,G_VIA,G_OPEN,G_R25,G_R100 --env PCBR_F_TAU0=0.10 --env PCBR_SEED0=1"
ON="--on-env PCBR_F_BAND2=1"
[ "$(echo " $common " | grep -o ' PCBR_F_TAU0=[^ ]*' | tr -d ' ')" = "PCBR_F_TAU0=0.10" ] || { note "common lacks exactly one PCBR_F_TAU0=0.10"; exit 1; }
[ "$(echo " $common " | grep -o ' PCBR_SEED0=[^ ]*' | tr -d ' ')" = "PCBR_SEED0=1" ] || { note "common lacks exactly one PCBR_SEED0=1"; exit 1; }
echo " $common " | grep -q 'BAND2' && { note "common holds a BAND2 switch"; exit 1; }
note "switch strings checked: common has PCBR_F_TAU0=0.10 and PCBR_SEED0=1 once each, no BAND2; on arm adds $ON"
bash $X use $T >> $O/ENV.txt 2>&1 || exit 1
PCBR=$(readlink -f /root/pcbr/bin/current/pcbr)
note "pcbr $PCBR ($(sha256sum $PCBR | cut -c1-16)); queues $(sha256sum $C/baseline/q5_pcbworld_679.json $C/box/q_pwm.json | cut -c1-16,65- | tr '\n' ' ')"
echo "cgroup memory at start $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.current) of $(awk '{printf "%.1f GB", $1/1073741824}' /sys/fs/cgroup/memory.max)" >> $O/ENV.txt
bash $D/kicad_watch.sh $O/kicad_steps.tsv $O/WATCH_STOP 1 &
( while [ ! -e $O/WATCH_STOP ]; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB rows $(for s in $SETS; do printf '%s ' $(grep -c . $R/$s/rows.jsonl 2>/dev/null); done)" >> $O/load.log; sleep 60; done ) &
step=pool
$PY $D/t2r_pool.py run --out $O/pool --code $C --pcbr $PCBR --slots 16 --threads 4 \
  --template /root/pcbr/xdg/config --template-hash d9c873407d0423a8 \
  --queue pw679 $C/baseline/q5_pcbworld_679.json $R/pw679_${s7}_T2R_off $R/pw679_${s7}_T2R_on \
  --queue pwm36 $C/box/q_pwm.json $R/pwm36_${s7}_T2R_off $R/pwm36_${s7}_T2R_on \
  --timeout 3600 --timeout-hard 3600 $common $ON > $O/pool.log 2>&1; rc=$?
note "t2r_pool rc $rc: $(tail -n 1 $O/pool.log | head -c 400)"
[ $rc = 0 ] || exit 1
pv=$($PY -c 'import json,sys; d=json.load(open(sys.argv[1])); print("VOID" if d["void"] else "dropped=%d" % d["n_dropped"])' $O/pool/POOL_DONE.json)
note "pool: $pv; $(head -n 5 $O/pool/POOL.md | tail -n 3 | tr '\n' ' ' | head -c 600)"
touch $O/WATCH_STOP; sleep 2
$PY $D/t2r_pool.py steps --out $O/pool --tsv $O/kicad_steps.tsv >> $O/ENV.txt 2>&1
step=valid
$PY $D/t2r_valid.py --sets $(for s in $SETS; do printf '%s ' $R/$s; done) --json $O/valid.json > $O/VALID.txt 2>&1
note "t2r_valid rc $? : $(tail -n 1 $O/VALID.txt)"
step=pair
for q in pw679 pwm36; do
  $PY $G/t2_pair.py $R/${q}_${s7}_T2R_off $R/${q}_${s7}_T2R_on $O/T2R_PAIR_$q.md > $O/t2_pair_$q.log 2>&1; note "t2_pair $q rc $?"
  $PY $PT/results/P5/scripts/p5_credit.py --run $R/${q}_${s7}_T2R_on --base $R/${q}_${s7}_T2R_off --code $C --tools $PT/tools \
    --md $O/T2R_CREDIT_$q.md > $O/t2r_credit_$q.log 2>&1; note "p5_credit $q on vs off (v7, read-out aid) rc $?"
done
step=v2
for s in $SETS; do
  $PY $C/box/rejudge_l0.py run $R/$s $O/v2_$s --code $L0 --jobs 16 > $O/v2_$s.log 2>&1; note "v2 rejudge ($LABEL2) $s rc $?"
done
$PY $D/t2r_valid.py --sets $(for s in $SETS; do printf '%s ' $R/$s; done) --v2 $(for s in $SETS; do printf '%s ' $O/v2_$s; done) > $O/VALID_v2.txt 2>&1
note "t2r_valid with v2 rc $?"
step=done
