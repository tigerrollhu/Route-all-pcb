#!/bin/bash
# p5_ro.sh: P5's read-out (section 4.16) -- before the marker: rows and p5est.py; after R/P5_f8a1aa4_DONE: ENV tail,
# gen_readout per set (generators, tiers, skips, PTH lines, the whole list against 4x), p5_credit per set (W/L, picks,
# cands[0] check), p5_leak.py per set (c1 / c2 not worse, c3* wins in the leak sets), the boards that ran beside the
# pair-close run (p5ovl.py), the T2 driver's state; then a pack of the read-out files and both sets' rows ->
# outbox/p5_f8a1aa4_ro.tgz (G)
R=/root/pcbr/data/runs/box; O=$R/p5_f8a1aa4; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
C=/root/pcbr/code/f8a1aa4-L0-202611150747; P=/root/pcbr/outbox/p5_f8a1aa4_ro.tgz
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
if [ ! -s $R/P5_f8a1aa4_DONE ]; then
  echo "== not done"; tail -n 3 $O/ENV.txt | cut -c1-300; tail -n 2 $O/load.log
  nice -n 10 $PY $G/p5est.py $R | cut -c1-400
  exit 0
fi
cat $R/P5_f8a1aa4_DONE
echo "== ENV tail"; tail -n 12 $O/ENV.txt | cut -c1-400
for q in pw679 pwm36; do
  echo "==== GEN_READOUT $q"; head -c 16000 $O/GEN_READOUT_$q.txt
  echo "==== P5_CREDIT $q (head)"; head -n 30 $O/P5_CREDIT_${q}_f8a1aa4_P5.md | cut -c1-400; grep -c '^| ' $O/P5_CREDIT_${q}_f8a1aa4_P5.md
  grep '^- ' $O/P5_CREDIT_${q}_f8a1aa4_P5.md | cut -c1-400
  echo "==== p5_leak $q"
  nice -n 10 $PY -I $G/p5_leak.py --run $R/${q}_f8a1aa4_P5 --base $R/${q}_fd79fd0_L0new --code $C --tools /root/pcbr/p5tools/tools \
    --leak $G/leaksets_1115.json --md $O/P5_LEAK_$q.md
done
echo "==== boards beside pair-close (18:40:05-19:06:32Z) and the T2 tag build (18:48:45-18:49:27Z)"
echo "labels (coordinator 11-15): boards whose run overlapped 18:40:05-19:06:32Z = 'pair-close beside'; 18:48:45-18:49:27Z = 'T2 tag build beside'" > $O/P5_BESIDE.txt
nice -n 10 $PY $G/p5ovl.py $R $C "T2_tag_build_beside=2026-11-15T18:48:45Z,2026-11-15T18:49:27Z" "pair-close_beside=2026-11-15T18:40:05Z,2026-11-15T19:06:32Z" >> $O/P5_BESIDE.txt 2>&1
head -n 3 $O/P5_BESIDE.txt; grep '^==\|boards (' $O/P5_BESIDE.txt
echo "==== T2 driver"; ps -eo pid,etime,args | grep '[t]2_box.sh' | cut -c1-160; tail -n 4 $R/t2_e4262d1_q2/ENV.txt | cut -c1-300
[ -e $P ] || { tar -czf $P -C $R p5_f8a1aa4 pw679_f8a1aa4_P5/rows.jsonl pw679_f8a1aa4_P5/set.json pw679_f8a1aa4_P5/DONE.json \
  pw679_f8a1aa4_P5/box_meta.jsonl pwm36_f8a1aa4_P5/rows.jsonl pwm36_f8a1aa4_P5/set.json pwm36_f8a1aa4_P5/DONE.json pwm36_f8a1aa4_P5/box_meta.jsonl P5_f8a1aa4_DONE; }
sha256sum $P; stat -c %s $P
