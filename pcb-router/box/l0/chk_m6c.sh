#!/bin/bash
# chk_m6c.sh: judge_hard 6c4ac76 vs 4307add, and the imports of the 6c4ac76 one (G)
A=/root/pcbr/code/6c4ac76-202611141517; B=/root/pcbr/code/4307add-202611150243
diff $A/tools/judge_hard.py $B/tools/judge_hard.py | head -60; echo "diff lines: $(diff $A/tools/judge_hard.py $B/tools/judge_hard.py | wc -l)"
grep -n '^import\|^from\|^    import\|^        import' $A/tools/judge_hard.py | head -20
for f in harness/evaluate.py router/py/tune_kicad.py router/py/pipeline.py; do echo "$f same: $(cmp -s $A/$f $B/$f && echo y || echo n)"; done
cat /proc/loadavg; wc -l < /root/pcbr/data/runs/box/p8rungs_fd79fd0/run/done.jsonl
