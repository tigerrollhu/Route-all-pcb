#!/bin/bash
# chk_m6b.sh: how m6_ja1 was judged (G)
M=/root/pcbr/data/runs/box/m6_ja1
ls -la $M | head -30
for f in $M/*.txt $M/*.json $M/*.sh $M/*.md $M/*.log; do [ -f "$f" ] && { echo "== $f"; head -c 1500 "$f"; echo; }; done
ls $M/* -d | head -20
grep -l judge_hard /root/pcbr/tmp/*.sh /root/pcbr/tmp/*.py 2>/dev/null | head
grep -n 'import judge_hard\|sys.path\|TOOLS\|ROOT' /root/pcbr/code/4307add-202611150243/router/py/tune_m6.py | head -12
