#!/bin/bash
# abj_go_l1b.sh <judge tar> <tar sha256> <dev name> [jobs per side]: abj_go_l1.sh (a192747) with L1 cut to NEW and
# NEW-N (coordinator 11-15: L1 drops its OLD arm, on PW-679 and PW-M; the A/B rerun covers L1's four sets). It replaces
# the armed abj_go_l1.sh, which is stopped by its exact PID while it still waits for L1 (box/l0/abj_swap_l1b.sh).
# Reuses the dev tree abj_go_l1.sh built and the router-contract test passed on (R/abj_rctest_<dev>/RCTEST.txt), after
# checking it: every file of the package byte-equal in it (cmp), and head vs dev differing only in the package's three
# files plus results/. Out dir $R/abj_<dev>_l1 (abj_go_l1.sh's ENV.txt kept as ENV_v1.txt). Waits for L1_05a3269_DONE.
#  1. box/judge_fields.py on the four sets (FIELDS.md: any board missing class_dru_min_nm, pair_gap_nm or fab_via);
#  2. box/rejudge_l0.py on the four sets with head and dev side by side (nice 5, one fresh process per board);
#  3. box/abj_humans.py: the PW humans (human board as routed, fab_floor with the DRC part; reports of L1new);
#  4. box/abj_cmp.py on the four sets (expected list by arm; pre-landing rows listed, not counted; router_contract
#     real / not checked); tables: A's bench.write_tables per tree and set (tools/l0_table.py needs the OLD arm: its
#     groups come from OLD's rows), with no Freerouting file.
# Marker $R/ABJ_L1_DONE, written on every exit (chain6b.sh waits for it) (G)
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
TAR=$1; TSHA=$2; DN=$3; J=${4:-12}; A=/root/pcbr/abj; DEV=$A/$DN; R=$PCBR_DATA/runs/box; O=$R/abj_${DN}_l1; TL=$A/tools
PY=/root/pcbr/venv/bin/python
trap 'echo "rc=$? t=$(date -u +%FT%TZ)" > $R/ABJ_L1_DONE' EXIT
[ -n "$DN" ] || { echo "usage: abj_go_l1b.sh <tar> <sha256> <dev name> [jobs]"; exit 2; }
[ -d $DEV ] || { echo "no dev tree $DEV"; exit 1; }
mkdir -p $O; [ "$(ls $O)" = "ENV.txt" ] || [ -z "$(ls $O)" ] || { echo "$O holds more than abj_go_l1.sh's ENV.txt"; exit 1; }
[ -f $O/ENV.txt ] && mv $O/ENV.txt $O/ENV_v1.txt
s=$(sha256sum $TAR | cut -c1-64); [ "$s" = "$TSHA" ] || { echo "tar sha256 $s != $TSHA" > $O/ENV.txt; exit 1; }
[ "$(sha256sum $A/head/tools/fab_floor.py | cut -c1-16)" = 21871363c04f3141 ] || { echo "head fab_floor.py changed" > $O/ENV.txt; exit 1; }
X=$(mktemp -d /root/pcbr/tmp/l1b_XXXX); tar -xf $TAR -C $X --no-same-owner || exit 1
for f in $(tar -tf $TAR | grep -v '/$'); do cmp -s $X/$f $DEV/$f && echo "same $f" || echo "DIFFERS $f"; done > $O/tar_compare.txt
rm -rf $X
grep -q DIFFERS $O/tar_compare.txt && { echo "dev tree differs from the package (tar_compare.txt)" > $O/ENV.txt; exit 1; }
diff -rq -x __pycache__ $A/head $DEV > $O/head_vs_dev.txt
[ "$(cat $O/head_vs_dev.txt)" = "Files $A/head/harness/evaluate.py and $DEV/harness/evaluate.py differ
Only in $DEV: results
Files $A/head/router/py/bench.py and $DEV/router/py/bench.py differ
Files $A/head/tools/fab_floor.py and $DEV/tools/fab_floor.py differ" ] || { echo "head vs dev: unexpected files" > $O/ENV.txt; exit 1; }
SETS="pw679_05a3269_L1new pw679_05a3269_L1newn pwm36_05a3269_L1new pwm36_05a3269_L1newn"
{ echo "package $TAR sha256 $s; dev tree $DEV (built by abj_go_l1.sh, ENV_v1.txt; package files byte-equal, tar_compare.txt); $(grep -m1 -n 'FAB_FLOOR_VERSION =' $DEV/tools/fab_floor.py)"
  echo "sets (L1 without OLD, coordinator 11-15): $SETS"
  echo "router-contract test on this tree: $(grep -E '^(rows:|verdicts|rc_unchecked rc|banner rc)' $R/abj_rctest_$DN/RCTEST.txt 2>/dev/null | tr '\n' ';')"
  echo "== head vs dev"; cat $O/head_vs_dev.txt
  echo "waiting for L1_05a3269_DONE $(date -u +%FT%TZ)"; } > $O/ENV.txt 2>&1
while [ ! -s $R/L1_05a3269_DONE ]; do sleep 60; done
{ echo "start $(date -u +%FT%TZ) jobs per side $J load $(cut -d' ' -f1-3 /proc/loadavg); L1 marker $(cat $R/L1_05a3269_DONE)"
  sha256sum $A/head/tools/fab_floor.py $DEV/tools/fab_floor.py $A/head/harness/evaluate.py $DEV/harness/evaluate.py \
    $A/head/router/py/bench.py $DEV/router/py/bench.py $TL/*.py $0 2>/dev/null | cut -c1-16,65-; } >> $O/ENV.txt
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
  for st in $SETS; do
    nice -n 5 $PY -I -c 'import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], "router", "py")); import bench; bench.write_tables(sys.argv[2], fr_path=os.path.join(sys.argv[2], "no_fr.jsonl"), title=sys.argv[3])' \
      $A/$arm $O/$arm/$st "$st ($arm: 05a3269 + a8d2baa$([ $arm != head ] && echo " + $(basename $TAR)"))" > $O/$arm/$st/tables.log 2>&1
    echo "tables $arm $st rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
  done
done
exit 0
