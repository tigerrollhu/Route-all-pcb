#!/bin/bash
# lockid_pack.sh: the identity test packed for an independent re-check (coordinator 11-15): lockid_pack.py into a
# stage dir, then /root/pcbr/outbox/lockid_L0new2.tgz (top dir lockid_L0new2/) + .sha256 (G)
R=/root/pcbr/data/runs/box; S=/root/pcbr/tmp/lockid_pack_stage; T=/root/pcbr/outbox/lockid_L0new2.tgz
[ -e $S ] && { echo "exists $S"; exit 1; }; [ -e $T ] && { echo "exists $T"; exit 1; }
mkdir -p $S
/root/pcbr/venv/bin/python -I /root/pcbr/tmp/lockid_pack.py $R/lockid_L0new2 $S/lockid_L0new2 || exit 1
tail -n 3 $S/lockid_L0new2/MANIFEST.txt
grep -c . $S/lockid_L0new2/MANIFEST.txt
du -sh $S/lockid_L0new2
find $S/lockid_L0new2 -path '*judge_x*' -type f | sed "s|$S/lockid_L0new2/||" | sort
(cd $S && tar -czf $T lockid_L0new2) || exit 1
sha256sum $T > $T.sha256; cat $T.sha256; stat -c '%s bytes' $T
