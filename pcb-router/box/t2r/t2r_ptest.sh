#!/bin/bash
# t2r_ptest.sh (G, 11-16): the T2R pool driver's 4-board test with the identity check (coordinator 11-16, director's
# addition). The smoke's 4 boards (PW-679 0167 + 0589, PW-M 0390 + 0425), the smoke's seeds and arms, on the HT-35
# tag 9c73490-202611151253, through t2r_pool.py: one pool of 8 slots x 4 threads for both arms and both queues (the
# smoke's 8 boards at once), jobs alternating off / on by board, a fresh template copy per job (template hash
# d9c873407d0423a8). Arms exactly as the smoke (t2r_smoke.sh: the same unset list, timeouts 3600 / 3600, S3_ADAPT=0,
# A16=0, ROLES=interim, P5's eight generators, PCBR_F_TAU0=0.10 and PCBR_SEED0=1 both, PCBR_F_BAND2=1 only on).
# Then, as the smoke: the v2 copy (rejudge_l0.py of the tag, L0's pack, --jobs 2), t2r_valid.py, t2_pair.py per queue,
# the KiCad step log joined with the ledger; then t2r_ident.py: every test row against its smoke row, arm rows and v2
# rows, with the excluded-field list written in t2r_ident.py (EXCLUDED_ARM / EXCLUDED_V2) and in README.md before
# this ran. Gate: R2 and H15X have written their markers, the box is quiet. Out $R/t2r_9c73490_ptest; sets
# {pw679,pwm36}_9c73490_T2Rpt_{off,on}; scripts in /root/pcbr/tmp/t2rp (the smoke's /root/pcbr/tmp/t2r kept as it ran); marker $R/T2R_PTEST_9c73490_DONE (rc, step, identity). Deletes nothing (G)
set -u
. /root/pcbr/env.sh
T=9c73490-202611151253; s7=9c73490; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; D=/root/pcbr/tmp/t2rp
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/$T; L0=/root/pcbr/code/fd79fd0-202611142309
# $1 = run name (default ptest): out $R/t2r_9c73490_<name>, marker $R/T2R_<NAME>_9c73490_DONE. ptest2 after the first
# start stopped at its own quiet check (06:37:00Z: the launching ssh command line held "h15x"; nothing ran)
N=${1:-ptest}
S=$R/t2r_${s7}_smoke; O=$R/t2r_${s7}_$N; MK=$R/T2R_${N^^}_${s7}_DONE
SETS="pw679_${s7}_T2Rpt_off pw679_${s7}_T2Rpt_on pwm36_${s7}_T2Rpt_off pwm36_${s7}_T2Rpt_on"
step=start; ident=-
note() { echo "$(date -u +%FT%TZ) $*" >> $O/ENV.txt; }
[ -e $O ] && { echo "exists $O"; exit 1; }
[ -e $MK ] && { echo "exists $MK"; exit 1; }
mkdir -p $O
trap 'rc=$?; touch $O/WATCH_STOP; note "exit rc=$rc step=$step identity=$ident"; echo "rc=$rc step=$step identity=$ident t=$(date -u +%FT%TZ)" > $MK' EXIT
echo "T2R pool 4-board test tag=$T start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
note "scripts: $(cd $D && sha256sum t2r_pool.py t2r_job.py t2r_ident.py t2r_valid.py t2r_q.py kicad_watch.sh | cut -c1-16,65- | tr '\n' ' ')"
note "tag run_set.py $(sha256sum $C/box/run_set.py | cut -c1-16)"
grep -q 'rc=0' $C/BUILD.done 2>/dev/null || { note "tag $T not built"; exit 1; }
[ -s $R/R2BAND_db89d628_r3_DONE ] || { note "R2 has not written DONE"; exit 4; }
[ -s $R/H15X_9c73490_DONE ] || { note "H15X has not written DONE"; exit 4; }
note "R2: $(head -c 160 $R/R2BAND_db89d628_r3_DONE); H15X: $(head -c 200 $R/H15X_9c73490_DONE)"
for s in $SETS; do [ -e $R/$s ] && { note "exists $R/$s"; exit 1; }; done
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava'); f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[t]2r_pool.py|[h]15x')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k java $j other $f"; exit 4; }
step=parse
for s in t2r_pool.py t2r_job.py t2r_ident.py t2r_valid.py; do $PY -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' $D/$s >> $O/ENV.txt 2>&1 || { note "$s does not parse"; exit 1; }; done
step=queues
$PY $D/t2r_q.py $C/baseline/q5_pcbworld_679.json $O/q_pw679_smoke.json 0167_ 0589_ >> $O/ENV.txt 2>&1 || exit 1
$PY $D/t2r_q.py $C/box/q_pwm.json $O/q_pwm36_smoke.json 0390_ 0425_ >> $O/ENV.txt 2>&1 || exit 1
for q in pw679 pwm36; do
  a1=$(sha256sum < $S/q_${q}_smoke.json | cut -c1-64); a2=$(sha256sum < $O/q_${q}_smoke.json | cut -c1-64)
  [ "$a1" = "$a2" ] || { note "queue $q differs from the smoke's: $a1 / $a2"; exit 1; }
  note "queue $q = the smoke's (${a1:0:16})"
done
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
want=$($PY -c 'import json,sys; print(json.load(open(sys.argv[1]))["pcbr"])' $R/pw679_${s7}_T2Rsmk_off/set.json)
[ "$PCBR" = "$want" ] || { note "pcbr $PCBR is not the smoke's $want"; exit 1; }
note "pcbr $PCBR ($(sha256sum $PCBR | cut -c1-16)) = the smoke's"
bash $D/kicad_watch.sh $O/kicad_steps.tsv $O/WATCH_STOP 1 &
( while [ ! -e $O/WATCH_STOP ]; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB" >> $O/load.log; sleep 30; done ) &
step=pool
$PY $D/t2r_pool.py run --out $O/pool --code $C --pcbr $PCBR --slots 8 --threads 4 \
  --template /root/pcbr/xdg/config --template-hash d9c873407d0423a8 \
  --queue pw679 $O/q_pw679_smoke.json $R/pw679_${s7}_T2Rpt_off $R/pw679_${s7}_T2Rpt_on \
  --queue pwm36 $O/q_pwm36_smoke.json $R/pwm36_${s7}_T2Rpt_off $R/pwm36_${s7}_T2Rpt_on \
  --timeout 3600 --timeout-hard 3600 $common $ON > $O/pool.log 2>&1; rc=$?
note "t2r_pool rc $rc: $(tail -n 1 $O/pool.log | head -c 300)"
[ $rc = 0 ] || exit 1
touch $O/WATCH_STOP; sleep 2
$PY $D/t2r_pool.py steps --out $O/pool --tsv $O/kicad_steps.tsv >> $O/ENV.txt 2>&1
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
  $PY $G/t2_pair.py $R/${q}_${s7}_T2Rpt_off $R/${q}_${s7}_T2Rpt_on $O/T2R_PAIR_$q.md > $O/t2_pair_$q.log 2>&1; note "t2_pair $q rc $?"
done
step=ident
args=""
for q in pw679 pwm36; do for a in off on; do
  sm=${q}_${s7}_T2Rsmk_$a; te=${q}_${s7}_T2Rpt_$a
  args="$args --pair $R/$sm $R/$te --v2pair $S/v2_$sm $O/v2_$te --set-of $S/v2_$sm $R/$sm --set-of $O/v2_$te $R/$te"
done; done
$PY $D/t2r_ident.py $args --out $O > $O/ident.log 2>&1; rc=$?
ident=$(grep '^T2R_IDENT ' $O/ident.log | tail -n 1 | cut -d' ' -f2)
note "t2r_ident rc $rc: ${ident:-none}"
step=done
