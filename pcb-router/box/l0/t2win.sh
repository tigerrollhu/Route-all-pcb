#!/bin/bash
# t2win.sh: every trace of T2 on the box with its time (coordinator 11-15 ~19:25Z: the window in which anything of T2
# ran beside P5), the pair-close run's window, and the P5 tag's clock lines (via_lns budget, wall timeouts) as the box
# has them, with git blob ids for the citation. Read-only (G)
B=/root/pcbr; R=$B/data/runs/box; T2=e4262d1-T2-202611151850; P5=f8a1aa4-L0-202611150747; C=$B/code/$P5/router/py
date -u +%FT%TZ
echo "== T2 tag build (t2_tag.sh)"
for f in $B/inbox/t2_e4262d1.tar $B/inbox/t2_e4262d1_r2.tar $B/stage/t2_e4262d1 $B/stage/t2_e4262d1/py/score.py $B/stage/t2_e4262d1_r2 \
         $B/stage/t2_e4262d1_r2/py/score.py $B/code/$T2 $B/code/$T2/PACKAGE.json $B/code/$T2/COMPOSITE.txt $B/stage/t2_e4262d1_r2/test_score.log \
         $B/code/$T2/BUILD.done $B/bin/$T2/pcbr.sha256; do
  [ -e $f ] && echo "$(date -u -r $f +%FT%TZ) mtime $f"; done
head -n 1 $B/code/$T2/COMPOSITE.txt; cat $B/code/$T2/BUILD.done
grep -h 'PACKAGE.json\|created_utc' $B/code/$T2/PACKAGE.json | head -n 3
echo "== T2 drivers"
for d in $R/t2_e4262d1 $R/t2_e4262d1_q2; do echo "-- $d"; cat $d/ENV.txt 2>/dev/null | cut -c1-240; ls $d; done
echo "-- processes naming t2:"; ps -eo pid,lstart,etime,args | grep '[t]2_box\|[t]2q_box\|[t]2_pair\|e4262d1-T2' | cut -c1-200
echo "-- T2 sets and judge configs (expect none):"; ls -d $R/*_e4262d1_T2* $R/judgecfg/*e4262d1* 2>&1 | head
echo "-- T2 markers:"; ls -l --time-style=+%FT%TZ $R/T2_* $R/LEAKWL_T1_CHECK_PASS 2>&1
echo "== pair-close window"; grep 'started\|done\|judge rc\|report rc\|^tag=' $R/m5close_825e58a/ENV.txt | cut -c1-120
tail -n 3 $R/m5close_825e58a/judge.log | cut -c1-160; head -n 2 $R/m5close_825e58a/judge.log | cut -c1-160
echo "== P5 tag clock lines (box files)"
for f in pipeline.py via_lns.py p6_open.py; do
  echo "-- $f sha256 $(sha256sum $C/$f | cut -c1-16) git blob $(/root/pcbr/venv/bin/python -c 'import hashlib,sys; b=open(sys.argv[1],"rb").read(); print(hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()[:12])' $C/$f)"; done
grep -n 'VIA_BUDGET_WORK_S\|class _WorkClock\|via_lns.time = \|def time(self)\|budget_s=VIA\|via_lns._run = \|rc == -9\|S5_BACKSTOP\* \|STORED_S5_WORK_S \* S5_BACKSTOP\|^S5_BACKSTOP\|s6_nom=S6_NOM' $C/pipeline.py | cut -c1-170
grep -n 'def _run\|timeout=timeout\|tl_alone \* 3\|tl_nb \* 3\|budget_s=60\|while time.time() - t0 < budget_s\|time.time() - t0 > budget_s\|, 600)' $C/via_lns.py | cut -c1-170
grep -n 'TL_ALONE = \|TL_NB = \|TL_S5 = \|\* 4 + 60\|, 120)\|from via_lns import' $C/p6_open.py | cut -c1-170
