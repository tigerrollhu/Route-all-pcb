#!/bin/bash
# lock_swap3.sh: roles_gate.sh, rerun_alone.sh, roles_rerun.sh with the per-run anchor (coordinator 11-15: per set if
# R/LOCK_PERSET_PASS exists when that run starts; L1 keeps the gate2 anchor), from the staged .new files, each only
# when no bash process runs it; the gate2-anchor versions kept as <name>_g2anchor.sh (G)
G=/root/pcbr/tmp; cd $G || exit 1
for f in roles_gate rerun_alone roles_rerun; do
  [ -s $f.sh.new ] || { echo "no $f.sh.new"; exit 1; }
  bash -n $f.sh.new || { echo "syntax $f.sh.new"; exit 1; }
  pgrep -f "^bash $G/$f.sh" > /dev/null && { echo "$f.sh is running: not swapping anything"; exit 1; }
  [ -e ${f}_g2anchor.sh ] && { echo "exists ${f}_g2anchor.sh"; exit 1; }
  grep -c -F 'if [ -s $R/LOCK_PERSET_PASS ]; then JL=perset' $f.sh.new
done
for f in roles_gate rerun_alone roles_rerun; do echo "== $f"; diff $f.sh $f.sh.new; done
for f in roles_gate rerun_alone roles_rerun; do cp -p $f.sh ${f}_g2anchor.sh || exit 1; mv -f $f.sh.new $f.sh || exit 1; done
sha256sum l1.sh roles_gate.sh rerun_alone.sh roles_rerun.sh | cut -c1-16,65-
grep -c 'G2_4307add_DONE' l1.sh
ls -la /root/pcbr/data/runs/box/LOCK_PERSET_PASS 2>/dev/null || echo "no LOCK_PERSET_PASS"
