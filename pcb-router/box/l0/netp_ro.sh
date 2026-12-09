#!/bin/bash
# netp_ro.sh: T-NETP r2 read-out after M6_NETP1_R2_DONE: the two md files, runs, and a light pack of both judges
# (judge.json and every json / txt / md / log under <H>/judge, no board copies) -> outbox/m6_netp1_r2_light.tgz (G)
R=/root/pcbr/data/runs/box; O=$R/m6_netp1_r2; J=$R/m6_netp1_ja_r2; P=/root/pcbr/outbox/m6_netp1_r2_light.tgz
cat $R/M6_NETP1_R2_DONE || exit 1
[ -e $P ] && { echo "exists $P"; exit 1; }
cat $O/ENV.txt; echo "== M6_JUDGE.md"; cat $O/M6_JUDGE.md; echo "== M6_JUDGE_4307add.md"; cat $O/M6_JUDGE_4307add.md
du -sh $O $J
cd $R
L=$(find m6_netp1_r2 m6_netp1_ja_r2 -type f \( -name '*.json' -o -name '*.jsonl' -o -name '*.txt' -o -name '*.md' -o -name '*.log' -o -name '*.routes' \) -size -20M | grep -v '/kcfg/' | sort)
tar -czf $P $L; sha256sum $P; stat -c %s $P; echo "$L" | wc -l
