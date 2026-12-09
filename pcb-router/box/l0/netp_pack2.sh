#!/bin/bash
# netp_pack2.sh: T-NETP r2's light pack again, now with M6_JUDGE.md and H07's second ja judge (m6_netp1_ja_r2_h07):
# every json / jsonl / txt / md / log / routes under the three dirs, no board copies, no KiCad config copies
# -> outbox/m6_netp1_r2_light2.tgz (light.tgz kept) (G)
R=/root/pcbr/data/runs/box; P=/root/pcbr/outbox/m6_netp1_r2_light2.tgz
[ -e $P ] && { echo "exists $P"; exit 1; }
cd $R
find m6_netp1_r2 m6_netp1_ja_r2 m6_netp1_ja_r2_h07 -type f \( -name '*.json' -o -name '*.jsonl' -o -name '*.txt' -o -name '*.md' -o -name '*.log' -o -name '*.routes' \) -size -20M | grep -v '/kcfg/' | sort > $P.list
tar -czf $P -T $P.list; sha256sum $P; stat -c %s $P; wc -l < $P.list
