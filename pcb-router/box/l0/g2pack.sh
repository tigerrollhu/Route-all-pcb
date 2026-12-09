#!/bin/bash
# g2pack.sh: gate2's re-check package (box/g2pack.py) at nice 19 / ionice idle, then tar.xz to the outbox (G)
R=/root/pcbr/data/runs/box; ST=/root/pcbr/stage/gate2_4307add_rows; O=/root/pcbr/outbox/gate2_4307add_rows.tar.xz
[ -e $O ] && { echo "exists $O"; exit 1; }
date -u +%FT%TZ
nice -n 19 ionice -c 3 /root/pcbr/venv/bin/python -I /root/pcbr/tmp/g2pack.py $R $ST $R/gate2_4307add /root/pcbr/code/4307add-202611150243 || exit 1
du -sb $ST
nice -n 19 tar -cJf $O -C /root/pcbr/stage gate2_4307add_rows || exit 1
sha256sum $O; stat -c %s $O; date -u +%FT%TZ
