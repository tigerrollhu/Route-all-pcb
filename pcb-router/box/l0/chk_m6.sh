#!/bin/bash
# chk_m6.sh: what the box has for M6's T-NETP judge: m6_ja1 runs, K9 boards, HT ingests, judge_hard versions (G)
. /root/pcbr/env.sh
D=$PCBR_DATA
ls -d $D/runs/box/m6_ja1* $D/runs/m6* 2>/dev/null | head
ls $D/boards/hardtier_k9 2>/dev/null | grep -E '^(01|07|13)_' ; ls $D/boards/hardtier_k9/01_cern-vme-wren 2>/dev/null | head
ls -d $D/runs/pcbr_ht/boards/H01_* $D/runs/pcbr_ht/boards/H07_* $D/runs/pcbr_ht/boards/H13_* 2>/dev/null
for c in /root/pcbr/code/*/; do [ -f $c/tools/judge_hard.py ] && echo "$(basename $c) judge_hard $(sha256sum $c/tools/judge_hard.py | cut -c1-16) $(grep -m1 -oE 'JUDGE_VERSION *= *[^ ]+' $c/tools/judge_hard.py)"; done
cat $D/runs/box/m6_ja1*/M6_JUDGE.md 2>/dev/null | head -20
