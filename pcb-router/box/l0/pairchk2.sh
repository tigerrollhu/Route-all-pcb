#!/bin/bash
# pairchk2.sh: the pairs package's run log, its row table head, and how it finds a pair (G)
P=/root/pcbr/data/runs/box/pairs_A_1115g; J=/root/pcbr/tmp/pairsA/pairs
ls $P | tail -n 12; head -n 20 $P/run_pw679_G2new_L1new.log | cut -c1-250; head -n 4 $P/pair_rows_cat_pw679_G2new_L1new.txt | cut -c1-250
echo "== package"; ls $J; cat $J/pairs_box.sh | head -n 30
grep -n 'DIFFPAIR\|PAIR\b\|"pairs"\|diff_pairs\|startswith("PAIR\|~dp\|def pairs' $J/*.py | head -n 20
grep -c '' /root/pcbr/data/runs/box/pw679_05a3269_L1new/boards/0677_kitspace_glasgow/ingest_report.json; grep -o '"[a-z_]*pair[a-z_]*": [^,]\{0,60\}' /root/pcbr/data/runs/box/pw679_05a3269_L1new/boards/0677_kitspace_glasgow/ingest_report.json | head -n 8
grep -o '"[a-z_]*pair[a-z_]*": [^,]\{0,60\}' /root/pcbr/data/runs/box/pw679_05a3269_L1new/judge/0677_kitspace_glasgow/ingest_report.json 2>/dev/null | head -n 8
