#!/bin/bash
# lock_swap2.sh: the lock gating (coordinator 11-15: per set only if the independent re-check passed before gate2
# ends, else as the *_prelock.sh scripts): the four set-starting scripts from the staged .new files, each only when no
# bash process runs it; the per-set-only versions kept as <name>_perset1.sh. First the decision line of the scripts
# on four cases in a scratch dir (G)
G=/root/pcbr/tmp; cd $G || exit 1
T=$G/lockgate_test; rm -rf $T; mkdir -p $T
dec() { R=$1; if [ -s $R/LOCK_PERSET_PASS ] && [ -e $R/G2_4307add_DONE ] && [ ! $R/LOCK_PERSET_PASS -nt $R/G2_4307add_DONE ]; then echo perset; else echo shared; fi; }
mkdir -p $T/a $T/b $T/c $T/d
echo rc=0 > $T/a/G2_4307add_DONE
echo pass > $T/b/LOCK_PERSET_PASS; touch -d '2026-11-15 13:00' $T/b/LOCK_PERSET_PASS; echo rc=0 > $T/b/G2_4307add_DONE
echo rc=0 > $T/c/G2_4307add_DONE; touch -d '2026-11-15 13:00' $T/c/G2_4307add_DONE; echo pass > $T/c/LOCK_PERSET_PASS
echo pass > $T/d/LOCK_PERSET_PASS
echo "no pass: $(dec $T/a) | pass before gate2 end: $(dec $T/b) | pass after: $(dec $T/c) | pass, gate2 not ended: $(dec $T/d)"
rm -rf $T
# the scripts' own line must be the tested one
for f in l1 roles_gate rerun_alone roles_rerun; do
  grep -c -F 'if [ -s $R/LOCK_PERSET_PASS ] && [ -e $R/G2_4307add_DONE ] && [ ! $R/LOCK_PERSET_PASS -nt $R/G2_4307add_DONE ]; then JL=perset' $f.sh.new
done
for f in l1 roles_gate rerun_alone roles_rerun; do
  [ -s $f.sh.new ] || { echo "no $f.sh.new"; exit 1; }
  bash -n $f.sh.new || { echo "syntax $f.sh.new"; exit 1; }
  pgrep -f "^bash $G/$f.sh" > /dev/null && { echo "$f.sh is running: not swapping anything"; exit 1; }
  [ -e ${f}_perset1.sh ] && { echo "exists ${f}_perset1.sh"; exit 1; }
done
for f in l1 roles_gate rerun_alone roles_rerun; do echo "== $f"; diff ${f}_prelock.sh $f.sh.new; done
for f in l1 roles_gate rerun_alone roles_rerun; do cp -p $f.sh ${f}_perset1.sh || exit 1; mv -f $f.sh.new $f.sh || exit 1; done
sha256sum l1.sh roles_gate.sh rerun_alone.sh roles_rerun.sh l1_prelock.sh roles_gate_prelock.sh rerun_alone_prelock.sh roles_rerun_prelock.sh | cut -c1-16,65-
ls -la /root/pcbr/data/runs/box/LOCK_PERSET_PASS 2>/dev/null || echo "no LOCK_PERSET_PASS (shared lock until the re-check passes)"
pgrep -af '^bash /root/pcbr/tmp/(chain3|chain6b|gate2|p3)\.sh'
