#!/bin/bash
# abj_go.sh <jobs per side>: the judge A/B with A's judge_A_1115d.tar (coordinator 11-15). dev_d = a fresh copy of
# head (/root/pcbr/abj/head: router 05a3269 + judge a8d2baa) with the tar over it; the router-contract test on dev_d
# (box/l0/abj_viatest.sh), compared line for line with the 1115c result; then box/rejudge_l0.py on L0's six sets with
# head and with dev_d side by side (nice 5, one fresh process per board, like the noise floor); then box/abj_cmp.py
# (each side by its own bench.evaluate_row, flips against A's expected list) and tools/l0_table.py on both rejudges.
# Out $R/abj_1115d/; rejudges $R/abj_1115d/{head,dev_d}/<set>. Marker $R/ABJ_1115D_DONE (G)
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
J=${1:-12}; A=/root/pcbr/abj; T=/root/pcbr/tmp/judge_A_1115d.tar; R=$PCBR_DATA/runs/box; O=$R/abj_1115d; TL=$A/tools
PY=/root/pcbr/venv/bin/python
[ -e $A/dev_d ] && { echo "exists $A/dev_d"; exit 1; }; [ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
s=$(sha256sum $T | cut -c1-64)
[ "$s" = 3adfa33a87d3b533c294085d7b02ce888ae2093bc8d92be8eba08b92ed7788d2 ] || { echo "tar sha256 $s"; exit 1; }
cp -a $A/head $A/dev_d && tar -xf $T -C $A/dev_d --no-same-owner || exit 1
{ echo "start $(date -u +%FT%TZ) jobs per side $J load $(cut -d' ' -f1-3 /proc/loadavg); tar sha256 $s"
  sha256sum $A/dev_d/tools/fab_floor.py $A/dev_d/harness/evaluate.py $A/dev_d/router/py/bench.py $A/dev_d/results/S0_LAND/scripts/* | cut -c1-16,65-
  echo "== head vs dev_d"; diff -rq $A/head $A/dev_d
  sha256sum $TL/* | cut -c1-16,65-; } > $O/ENV.txt 2>&1
/usr/bin/python3 -m py_compile $A/dev_d/tools/fab_floor.py $A/dev_d/harness/evaluate.py $A/dev_d/router/py/bench.py || exit 1
bash /root/pcbr/tmp/abj_viatest.sh $A/dev_d $R/abj_viatest_H38_d > $O/viatest_d.txt 2>&1
if cmp -s $R/abj_viatest_H38/verdicts.txt $R/abj_viatest_H38_d/verdicts.txt; then echo "viatest 1115d verdicts = 1115c, line for line" >> $O/ENV.txt
else echo "viatest 1115d verdicts DIFFER from 1115c" >> $O/ENV.txt; diff $R/abj_viatest_H38/verdicts.txt $R/abj_viatest_H38_d/verdicts.txt >> $O/ENV.txt; fi
SETS="pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn"
side() {  # <arm>
  for st in $SETS; do
    echo "$1 $st start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
    nice -n 5 $PY $TL/rejudge_l0.py run $R/$st $O/$1/$st --code $A/$1 --jobs $J > $O/$1.$st.log 2>&1
    echo "$1 $st done $(date -u +%FT%TZ) rc=$? rows=$(wc -l < $O/$1/$st/rows.jsonl)" >> $O/ENV.txt
  done
}
side head & side dev_d & wait
nice -n 5 $PY $TL/abj_cmp.py $R $O --head-code $A/head --dev-code $A/dev_d --head-root $O/head --dev-root $O/dev_d --sets $SETS > $O/abj_cmp.log 2>&1
echo "abj_cmp rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
for arm in head dev_d; do
  nice -n 5 $PY $TL/l0_table.py $O/$arm $O/table_$arm --pw pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn \
    --pwm pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn --code $A/$arm --d3 $TL/pcbworld_d3.json --pwt $TL/q_pwt.json \
    --marked 0021,0170,0206,0420,0533,0589,0678 --router fd79fd0 --judge "$arm (05a3269 + a8d2baa$([ $arm = dev_d ] && echo ' + judge_A_1115d'))" \
    --script-commit fd1a3c4 > $O/table_$arm.log 2>&1
  echo "table $arm rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/ABJ_1115D_DONE
