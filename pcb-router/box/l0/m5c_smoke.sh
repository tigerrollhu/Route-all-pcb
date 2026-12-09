#!/bin/bash
# m5c_smoke.sh: a one-board smoke test of the pair-close run's pieces before the unattended chain (G): H41 (the
# smallest: 4-13 s per pcbr pair run on the PC), arm dash, off and on; m5c_s0j.py, m5c_judge.py, m5c_report.py.
# All at nice 19 beside the gates (one KiCad process at a time). Out $R/m5c_smoke/ (G)
. /root/pcbr/env.sh
T=825e58a-202611150444; R=$PCBR_DATA/runs/box; O=$R/m5c_smoke; TL=/root/pcbr/m5c_tools; B=/root/pcbr/bin/$T/pcbr
C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python; HT=$PCBR_DATA/runs/pcbr_ht/boards; h=H41
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O/c0_dash
bd=$(ls -d $HT/${h}_*)
echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)" > $O/ENV.txt
nice -n 19 $PY $TL/m5c_s0j.py all --code $C --out $O/s0j --pcbr $B $(basename $bd) > $O/s0j.log 2>&1
echo "s0j rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
for tag in off on; do
  kv=""; [ $tag = on ] && kv="PCBR_PAIR_CLOSE=post"
  t0=$(date +%s.%N)
  nice -n 19 env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    RAYON_NUM_THREADS=1 $kv $B pair $bd/board.pcbr $TL/empty.routes $O/c0_dash/${h}_$tag.routes --report $O/c0_dash/${h}_$tag.txt \
    --time-limit 0 > $O/c0_dash/${h}_$tag.out 2> $O/c0_dash/${h}_$tag.err
  rc=$?; t1=$(date +%s.%N)
  echo "$h $tag wall=$(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") exit=$rc env=$kv" >> $O/c0_dash/walls.txt
done
$PY $C/router/py/m5_close_tally.py c0 $O/c0_dash off on > $O/TALLY_dash.txt 2>&1
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 nice -n 19 $PY $TL/m5c_judge.py all --head /root/pcbr/abj/head --devd /root/pcbr/abj/dev_d \
  --runs $O --s0j $O/s0j --out $O/judge --jobs 1 --arms dash --boards $h > $O/judge.log 2>&1
echo "judge rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
$PY $TL/m5c_report.py $O > $O/report.log 2>&1
echo "report rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $O/DONE
