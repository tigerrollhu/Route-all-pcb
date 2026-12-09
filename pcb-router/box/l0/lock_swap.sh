#!/bin/bash
# lock_swap.sh: adopt per-set judge locks (coordinator 11-15, after R/lockid_L0new2 and R/lockstart_test_*): put
# start_lock.sh and the four set-starting scripts that have not started (l1.sh, roles_gate.sh, rerun_alone.sh,
# roles_rerun.sh) in place from the staged .new files, each only when no bash process runs it; old copies kept as
# <name>_prelock.sh (G)
G=/root/pcbr/tmp; cd $G || exit 1
for f in l1 roles_gate rerun_alone roles_rerun start_lock; do
  [ -s $f.sh.new ] || { echo "no $f.sh.new"; exit 1; }
  bash -n $f.sh.new || { echo "syntax $f.sh.new"; exit 1; }
  pgrep -f "^bash $G/$f.sh" > /dev/null && { echo "$f.sh is running: not swapping anything"; exit 1; }
  [ -e ${f}_prelock.sh ] && { echo "exists ${f}_prelock.sh"; exit 1; }
done
for f in l1 roles_gate rerun_alone roles_rerun; do cp -p $f.sh ${f}_prelock.sh || exit 1; mv -f $f.sh.new $f.sh || exit 1; done
mv -f start_lock.sh.new start_lock.sh || exit 1
sha256sum l1.sh roles_gate.sh rerun_alone.sh roles_rerun.sh start_lock.sh l1_prelock.sh roles_gate_prelock.sh rerun_alone_prelock.sh roles_rerun_prelock.sh | cut -c1-16,65-
grep -c start_lock.sh l1.sh roles_gate.sh rerun_alone.sh roles_rerun.sh
echo "still box.sh start in:"; grep -l 'X start' l1.sh roles_gate.sh rerun_alone.sh roles_rerun.sh || echo "  none of the four"
pgrep -af '^bash /root/pcbr/tmp/(chain3|chain6b|gate2|p3)\.sh'
