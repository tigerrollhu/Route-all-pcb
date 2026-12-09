#!/bin/bash
# pairchk.sh: why A's pairs package (pairs_A_1115g) counts 0 pairs on every board (G)
R=/root/pcbr/data/runs/box; P=$R/pairs_A_1115g
head -n 12 $P/pad_entry_pw679_G2new_L1new.log | cut -c1-300
echo "== jsonl row"; head -n 2 $P/pad_entry_pw679_G2new_L1new.jsonl | cut -c1-600
echo "== a board with a ~dp class"; grep -l '~dp' $R/pw679_05a3269_L1new/boards/*/board.pcbr | head -n 3 | while read f; do echo "$f: $(grep -c '^PAIR\|^DIFFPAIR\|^DP ' $f) pair lines; $(grep -o '^[A-Z]*' $f | sort | uniq -c | tr '\n' ' ' | cut -c1-300)"; done
echo "== pairs_box.sh"; ls /root/pcbr/pairs 2>&1 | head; grep -n 'board\|python\|\.py' /root/pcbr/pairs/pairs_box.sh 2>/dev/null | head -n 20
