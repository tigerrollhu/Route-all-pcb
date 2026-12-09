#!/bin/bash
# t2r_pack.sh (G, 11-16): read-only pack of the T2R run and its read-out for the PC and the fresh checker. $1 = run name
# (full), $2 = the sets' suffix (T2R). Into /root/pcbr/outbox/t2r_9c73490_<name>.tgz: the read-out folder (without its
# rows_* copies), the run's summary files, the four sets' rows / set / DONE / tables, the v2 copies' rows and run files,
# the markers and the prestate, the scripts as they ran. sha256 printed. Deletes nothing (G)
s7=9c73490; R=/root/pcbr/data/runs/box; X=/root/pcbr/outbox
N=${1:-full}; SF=${2:-T2R}; P=t2r_${s7}_$N; OUT=$X/$P.tgz
[ -e $OUT ] && { echo "exists $OUT"; exit 1; }
mkdir -p $X
L=""
add() { for f in "$@"; do [ -e $R/$f ] && L="$L $f"; done; }
for f in $(cd $R && ls -d ${P}_ro/* | grep -v '/rows_'); do L="$L $f"; done
add $P/ENV.txt $P/pool.log $P/load.log $P/kicad_steps.tsv $P/VALID.txt $P/VALID_v2.txt $P/valid.json
add $P/pool/POOL.md $P/pool/POOL_DONE.json $P/pool/LEDGER.jsonl $P/pool/PLAN.json $P/pool/KICAD_STEPS.tsv $P/pool/KICAD_STEPS_v2.tsv
for q in pw679 pwm36; do add $P/T2R_PAIR_$q.md $P/T2R_CREDIT_$q.md $P/t2r_credit_$q.log $P/t2_pair_$q.log; done
for q in pw679 pwm36; do for a in off on; do s=${q}_${s7}_${SF}_$a
  add $s/rows.jsonl $s/set.json $s/DONE.json $s/TABLE.md $s/TABLE.json $s/box_meta.jsonl $P/v2_$s.log
  add $P/v2_$s/rows.jsonl $P/v2_$s/runs.jsonl $P/v2_$s/RUN.json $P/v2_$s/DONE.json
done; done
add T2R_${N^^}_${s7}_DONE T2R_${N^^}_RO_${s7}_DONE T2R_FULL_${s7}_PRESTATE.txt
tar -czf $OUT -C $R $L -C /root/pcbr/tmp t2rp2 t2rro t2_pair.py || exit 1
sha256sum $OUT; ls -l $OUT; tar -tzf $OUT | wc -l
