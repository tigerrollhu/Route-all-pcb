#!/bin/bash
# pack_rj.sh: the noise floor's read-outs and rows for the PC (G): RJCMP_*, NOISE_FLOOR*, ENV.txt, cmp_*.txt, and per set
# and pass rows.jsonl / runs.jsonl / RUN.json / DONE.json
O=/root/pcbr/data/runs/box/rj_floor_a8d2baa; G=/root/pcbr/tmp/rj_floor_pack; rm -rf $G; mkdir -p $G
cp -a $O/RJCMP_* $O/NOISE_FLOOR* $O/ENV.txt $O/DONE $O/cmp_*.txt $O/*.log $G/ 2>/dev/null
for d in $O/*/r1 $O/*/r2; do s=$(basename $(dirname $d)); k=$(basename $d); mkdir -p $G/$s/$k
  cp -a $d/rows.jsonl $d/runs.jsonl $d/RUN.json $d/DONE.json $G/$s/$k/; done
cd /root/pcbr/tmp && tar -cJf rj_floor_pack.tar.xz rj_floor_pack && sha256sum rj_floor_pack.tar.xz && ls -la rj_floor_pack.tar.xz
