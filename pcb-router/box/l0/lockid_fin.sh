#!/bin/bash
# lockid_fin.sh <out name>: the identity test's final read-out once the run step has ended: marker, no lockid process
# left, lockid_cls.py redone over own + shared, then LOCKID_CLASSES.md, LOCKID.md's head and CONFIG.txt (G)
R=/root/pcbr/data/runs/box; O=$R/${1:-lockid_L0new2}
echo "== marker"; cat $R/LOCKID_DONE 2>/dev/null || echo "no LOCKID_DONE"
echo "== processes"; pgrep -af 'lockid' | grep -v lockid_fin || echo "none"
echo "== classes"; cd /root/pcbr/tmp && /root/pcbr/venv/bin/python -I /root/pcbr/tmp/lockid_cls.py $O || exit 1
cat $O/LOCKID_CLASSES.md
echo "== LOCKID.md head"; head -n 40 $O/LOCKID.md
echo "== CONFIG.txt"; cat $O/CONFIG.txt
echo "== shared.txt"; cat $O/shared.txt
