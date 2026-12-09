#!/bin/bash
# outpack_1116.sh (G, 11-16): read-only packs for the PC (coordinator 11-16): H15X (the whole out dir, the scripts as
# they ran, its marker) and the T2R 4-board pool test's summary files (ptest2, plus the first start's ENV.txt and
# marker, kept as they are). Into /root/pcbr/outbox; sha256 printed.
R=/root/pcbr/data/runs/box; X=/root/pcbr/outbox; s7=9c73490
for f in $X/h15x_9c73490.tgz $X/t2r_ptest2_summary.tgz; do [ -e $f ] && { echo "exists $f"; exit 1; }; done
mkdir -p $X
tar -czf $X/h15x_9c73490.tgz -C $R h15x_9c73490 H15X_9c73490_DONE -C /root/pcbr/tmp h15x/h15x.sh h15x/h15x_a.py h15x/h15x_b.py h15x/README.md h15x/h15x.out || exit 1
P=t2r_${s7}_ptest2
L="$P/ENV.txt $P/pool.log $P/pool/POOL.md $P/pool/POOL_DONE.json $P/pool/LEDGER.jsonl $P/pool/PLAN.json $P/pool/KICAD_STEPS.tsv $P/pool/KICAD_STEPS_v2.tsv $P/kicad_steps.tsv $P/load.log"
L="$L $P/IDENT.md $P/IDENT.json $P/ident.log $P/VALID.txt $P/VALID_v2.txt $P/valid.json $P/T2R_PAIR_pw679.md $P/T2R_PAIR_pwm36.md"
for s in pw679_${s7}_T2Rpt_off pw679_${s7}_T2Rpt_on pwm36_${s7}_T2Rpt_off pwm36_${s7}_T2Rpt_on; do L="$L $s/DONE.json $s/set.json"; done
L="$L T2R_PTEST2_${s7}_DONE t2r_${s7}_ptest/ENV.txt T2R_PTEST_${s7}_DONE"
tar -czf $X/t2r_ptest2_summary.tgz -C $R $L -C /root/pcbr/tmp t2rp/t2r_ptest.sh t2rp/t2r_pool.py t2rp/t2r_job.py t2rp/t2r_ident.py t2rp2/t2r_pool.py || exit 1
sha256sum $X/h15x_9c73490.tgz $X/t2r_ptest2_summary.tgz
ls -l $X/h15x_9c73490.tgz $X/t2r_ptest2_summary.tgz
tar -tzf $X/h15x_9c73490.tgz | wc -l; tar -tzf $X/t2r_ptest2_summary.tgz | wc -l
