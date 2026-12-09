#!/bin/bash
# lclass2.sh: the label audit's remaining evidence (G, read-only): T4's input board and its state; the jitter runs'
# kept .pcbr files (any name) with LAYER / LCLASS counts on one inner-layer board each
R=/root/pcbr/data/runs/box; D=/root/pcbr/data
b=$D/runs/ht35_c42456b/boards/H37_thunderscope-rev-5-3/board.pcbr
echo "T4 input $b: LAYER $(grep -c '^LAYER ' $b) LCLASS $(grep -c '^LCLASS ' $b) sha256 $(sha256sum $b | cut -c1-16)"
ls -l --time-style=+%FT%TZ $R/T4_D1_DONE 2>&1; cat $R/T4_D1_DONE 2>/dev/null; ls $R/t4_d1_d1baf90 | head
for d in $R/jit_e8afcb3-202611150556_r3 $R/jit_e8afcb3-202611150556_h02r4 $R/jit_e8afcb3-202611150556_r2; do
  n=$(find $d -name '*.pcbr' -type f | wc -l); echo "== $d: $n .pcbr files"
  find $d -name '*.pcbr' -type f | head -n 2000 | while read f; do l=$(grep -c '^LAYER ' "$f"); if [ $l -gt 2 ]; then
    echo "   inner-layer example ${f#$d/}: LAYER $l LCLASS $(grep -c '^LCLASS ' "$f")"; break; fi; done
  echo "   inner-layer files with LCLASS: $(find $d -name '*.pcbr' -type f -exec grep -l '^LCLASS ' {} + 2>/dev/null | wc -l)"
done
