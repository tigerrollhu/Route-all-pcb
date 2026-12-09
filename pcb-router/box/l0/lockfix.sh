#!/bin/bash
# lockfix.sh: the independent lock check's two notes (coordinator 11-15). (1) lockid.py with multiset lists for judge_x
# (staged as lockid.py.new; the old kept as lockid_v1.py), `reread` of R/lockid_L0new2 (results_v1/, LOCKID_v1.* kept),
# the new headline. (2) start_lock.sh.new (header: shared XDG data / state confirmed empty; their file count in
# CONFIG.txt), checked on one board (lockstart_test.sh _b), then put in place when no start_lock.sh runs (old kept as
# start_lock_v1.sh) (G)
G=/root/pcbr/tmp; R=/root/pcbr/data/runs/box; PY=/root/pcbr/venv/bin/python
cd $G || exit 1
$PY -m py_compile lockid.py.new || exit 1
pgrep -f 'lockid.py' > /dev/null && { echo "lockid.py running: stop"; exit 1; }
[ -e lockid_v1.py ] || cp -p lockid.py lockid_v1.py
mv -f lockid.py.new lockid.py
$PY -I $G/lockid.py reread $R/lockid_L0new2 > $G/lockid_reread.out 2>&1; echo "reread rc=$?"
sed -n 1,6p $R/lockid_L0new2/LOCKID.md
echo "== v1 headline"; sed -n 5p $R/lockid_L0new2/LOCKID_v1.md
grep -E '0601|0677|0678|0665' $R/lockid_L0new2/LOCKID.md | grep '^|' | cut -c1-260
ls $R/lockid_L0new2
echo "== start_lock.sh.new on one board"
bash -n start_lock.sh.new || exit 1
bash $G/lockstart_test.sh _b
pgrep -f "^bash $G/start_lock.sh" > /dev/null && { echo "start_lock.sh running: not swapping"; exit 1; }
[ -e start_lock_v1.sh ] || cp -p start_lock.sh start_lock_v1.sh
mv -f start_lock.sh.new start_lock.sh
sha256sum lockid.py lockid_v1.py start_lock.sh start_lock_v1.sh | cut -c1-16,65-
