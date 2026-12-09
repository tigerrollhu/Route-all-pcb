#!/bin/bash
# rj_read.sh: the noise floor read-out after rj_floor.sh's DONE (G): box/rejudge_cmp.py per set (R1 vs R2, L0 vs R1,
# L0 vs R2), then box/rj_sum.py into NOISE_FLOOR.md / .json.
. /root/pcbr/env.sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/fd79fd0-202611142309; T=/root/pcbr/tmp/rj; R=$PCBR_DATA/runs/box; O=$R/rj_floor_a8d2baa
[ -s $O/DONE ] || { echo "no DONE"; exit 1; }
sha256sum $T/rejudge_cmp.py $T/rj_sum.py $0 >> $O/ENV.txt
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
  t0=$(date +%s)
  nice -n 5 $PY $T/rejudge_cmp.py $R/$s $O/$s/r1 $O/$s/r2 --code $C --label $s --out $O --jobs 16 > $O/cmp_$s.txt 2>&1
  echo "cmp $s rc=$? $(( $(date +%s) - t0 )) s" >> $O/ENV.txt
done
$PY $T/rj_sum.py $O $O/NOISE_FLOOR.md $O/NOISE_FLOOR.json > $O/sum.txt 2>&1; echo "sum rc=$?" >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $O/READ_DONE
