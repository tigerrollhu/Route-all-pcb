#!/bin/bash
# abj_go_l1.sh <judge tar> <tar sha256> <dev name> [jobs per side]: the judge A/B again, on L1's six sets (coordinator
# 11-15: the L0 run was not a pass, its judge-side reports predate 05a3269's S0 landing; judge-only and light, ahead of
# the ROLES gate). Package: A's judge_A_1115e.tar (fab_floor v5: fab_inputs landing / pre-landing with
# fab_inputs_missing; router_contract "not checked" when the via block is absent, which fails all4), path and sha256
# from the coordinator. Waits for L1_05a3269_DONE. Trees: /root/pcbr/abj/head (router 05a3269 + judge a8d2baa, as the
# L0 run) and /root/pcbr/abj/<dev name> = a fresh copy of head with the tar over it. Each set is judged with its own
# judge-side reports (router 05a3269's S0; rejudge_l0.py copies them fresh). Steps:
#  1. box/judge_fields.py: class_dru_min_nm, pair_gap_nm, fab_via in every L1 judge-side report (FIELDS.md lists any
#     board missing one);
#  2. box/rejudge_l0.py on the six sets with head and with dev side by side (nice 5, one fresh process per board);
#  3. box/abj_humans.py: the PW humans (the human board as the routed board, fab_floor with the DRC part, head and dev;
#     judge-side reports from pw679_05a3269_L1new);
#  4. box/abj_cmp.py (expected list by arm; rows whose fab_inputs say pre-landing are listed, not counted;
#     router_contract real / not checked) and tools/l0_table.py on both.
# Out $R/abj_<dev name>_l1/; marker $R/ABJ_L1_DONE, written on every exit (chain6b.sh waits for it) (G)
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
TAR=$1; TSHA=$2; DN=$3; J=${4:-12}; A=/root/pcbr/abj; DEV=$A/$DN; R=$PCBR_DATA/runs/box; O=$R/abj_${DN}_l1; TL=$A/tools
PY=/root/pcbr/venv/bin/python
trap 'echo "rc=$? t=$(date -u +%FT%TZ)" > $R/ABJ_L1_DONE' EXIT
[ -n "$DN" ] || { echo "usage: abj_go_l1.sh <tar> <sha256> <dev name> [jobs]"; exit 2; }
[ -e $O ] && { echo "exists $O"; exit 1; }; [ -e $DEV ] && { echo "exists $DEV"; exit 1; }; mkdir -p $O
s=$(sha256sum $TAR | cut -c1-64); [ "$s" = "$TSHA" ] || { echo "tar sha256 $s != $TSHA" > $O/ENV.txt; exit 1; }
[ "$(sha256sum $A/head/tools/fab_floor.py | cut -c1-16)" = 21871363c04f3141 ] || { echo "head fab_floor.py changed" > $O/ENV.txt; exit 1; }
cp -a $A/head $DEV && tar -xf $TAR -C $DEV --no-same-owner || exit 1
/usr/bin/python3 -m py_compile $DEV/tools/fab_floor.py $DEV/harness/evaluate.py $DEV/router/py/bench.py || exit 1
SETS="pw679_05a3269_L1old pw679_05a3269_L1new pw679_05a3269_L1newn pwm36_05a3269_L1old pwm36_05a3269_L1new pwm36_05a3269_L1newn"
{ echo "package $TAR sha256 $s; dev tree $DEV; $(grep -m1 -n 'FAB_FLOOR_VERSION =' $DEV/tools/fab_floor.py)"
  echo "== head vs dev"; diff -rq $A/head $DEV
  echo "waiting for L1_05a3269_DONE $(date -u +%FT%TZ)"; } > $O/ENV.txt 2>&1
while [ ! -s $R/L1_05a3269_DONE ]; do sleep 60; done
{ echo "start $(date -u +%FT%TZ) jobs per side $J load $(cut -d' ' -f1-3 /proc/loadavg); L1 marker $(cat $R/L1_05a3269_DONE)"
  sha256sum $A/head/tools/fab_floor.py $DEV/tools/fab_floor.py $A/head/harness/evaluate.py $DEV/harness/evaluate.py \
    $A/head/router/py/bench.py $DEV/router/py/bench.py $TL/*.py 2>/dev/null | cut -c1-16,65-; } >> $O/ENV.txt
# 1. fields
$PY $TL/judge_fields.py $O $(for st in $SETS; do echo $R/$st; done) > $O/fields.log 2>&1
echo "fields rc=$? (1 = some board misses a field; FIELDS.md) $(date -u +%FT%TZ)" >> $O/ENV.txt
# 2. rejudges
side() {  # <tree name>
  for st in $SETS; do
    echo "$1 $st start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
    nice -n 5 $PY $TL/rejudge_l0.py run $R/$st $O/$1/$st --code $A/$1 --jobs $J > $O/$1.$st.log 2>&1
    echo "$1 $st done $(date -u +%FT%TZ) rc=$? rows=$(wc -l < $O/$1/$st/rows.jsonl)" >> $O/ENV.txt
  done
}
side head & side $DN & wait
# 3. humans
nice -n 5 $PY $TL/abj_humans.py run $R/pw679_05a3269_L1new $O/humans --head $A/head --devd $DEV --jobs $J > $O/humans.log 2>&1
echo "humans rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
# 4. read-outs
nice -n 5 $PY $TL/abj_cmp.py $R $O --head-code $A/head --dev-code $DEV --head-root $O/head --dev-root $O/$DN --sets $SETS \
  --dev-label "$(basename $TAR)" > $O/abj_cmp.log 2>&1
echo "abj_cmp rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
for arm in head $DN; do
  nice -n 5 $PY $TL/l0_table.py $O/$arm $O/table_$arm --pw pw679_05a3269_L1old pw679_05a3269_L1new pw679_05a3269_L1newn \
    --pwm pwm36_05a3269_L1old pwm36_05a3269_L1new pwm36_05a3269_L1newn --code $A/$arm --d3 $TL/pcbworld_d3.json --pwt $TL/q_pwt.json \
    --marked 0021,0170,0199,0206,0301,0420,0533,0589,0677,0678 --router 05a3269 --judge "$arm (05a3269 + a8d2baa$([ $arm != head ] && echo " + $(basename $TAR)"))" \
    --script-commit 5128537 > $O/table_$arm.log 2>&1
  echo "table $arm rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
done
exit 0
