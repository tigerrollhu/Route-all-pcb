#!/bin/bash
# abj_stage.sh: stage A's judge package for the judge A/B (coordinator 11-15). head = router 05a3269 + judge a8d2baa:
# the box's 05a3269-202611150251 code dir (its tools/fab_floor.py and harness/evaluate.py are a8d2baa's, its router
# 05a3269's); dev = a copy of it with judge_A_1115c.tar unpacked over it. Trees /root/pcbr/abj/{head,dev}. Nothing is
# run here: the A/B waits for A's 92-board human numbers (G)
S=/root/pcbr/code/05a3269-202611150251; A=/root/pcbr/abj; T=/root/pcbr/tmp/judge_A_1115c.tar
[ -e $A ] && { echo "exists $A"; exit 1; }
echo "tar sha256 $(sha256sum $T | cut -c1-64)"
du -sh $S
mkdir -p $A && cp -a $S $A/head && cp -a $S $A/dev && tar -xf $T -C $A/dev --no-same-owner || exit 1
sha256sum $A/head/tools/fab_floor.py $A/dev/tools/fab_floor.py $A/head/harness/evaluate.py $A/dev/harness/evaluate.py \
  $A/head/router/py/bench.py $A/dev/router/py/bench.py $A/dev/results/S0_LAND/scripts/*.py | cut -c1-16,65-
echo "== head vs dev"; diff -rq $A/head $A/dev
echo "== head vs the code dir"; diff -rq $S $A/head && echo same
/usr/bin/python3 -m py_compile $A/dev/tools/fab_floor.py $A/dev/harness/evaluate.py $A/dev/router/py/bench.py && echo compile-ok
ls -la /root/pcbr/tmp/rejudge_l0.py /root/pcbr/tmp/rejudge_cmp.py 2>&1
