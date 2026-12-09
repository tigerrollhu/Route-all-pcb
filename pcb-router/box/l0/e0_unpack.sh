#!/bin/bash
# e0_unpack.sh: unpack E0 item 2's package into its own new dir and start e0_item2.sh detached (G)
D=/root/pcbr/data/e0check_item2_pkg; T=/root/pcbr/tmp/item2_box.tgz
[ -e $D ] && { echo exists $D; exit 1; }
sha256sum $T | cut -c1-64
mkdir -p $D && tar -xzf $T -C $D && ls -la $D
bash -n /root/pcbr/tmp/e0_item2.sh && echo syntax-ok
cd /root && setsid nohup bash /root/pcbr/tmp/e0_item2.sh $D /root/pcbr/data/runs/box/e0check_item2 > /root/pcbr/data/runs/box/e0check_item2.out 2>&1 < /dev/null &
sleep 20; cat /root/pcbr/data/runs/box/e0check_item2/_g/sha256_check.txt | tail -n 4; cat /root/pcbr/data/runs/box/e0check_item2/_g/ENV.txt; cat /root/pcbr/data/runs/box/e0check_item2.out
