#!/bin/bash
# pairs_stage.sh <sha256>: stage A's pairs_A_1115g.tar (checked against the sha256 A gave) into /root/pcbr/tmp/pairsA,
# check its SHA256SUMS, then start pairs_after_l1.sh detached (it waits for L1's NEW sets) (G)
G=/root/pcbr/tmp; T=$G/pairs_A_1115g.tar
[ "$(sha256sum $T | cut -c1-64)" = "$1" ] || { echo "tar sha256 differs"; exit 1; }
rm -rf $G/pairsA; mkdir -p $G/pairsA && tar -xf $T -C $G/pairsA || exit 1
(cd $G/pairsA/pairs && sha256sum -c SHA256SUMS) || exit 1
bash -n $G/pairs_after_l1.sh || exit 1
pgrep -f "^bash $G/pairs_after_l1.sh" > /dev/null && { echo "already running"; exit 1; }
cd /root
setsid nohup bash $G/pairs_after_l1.sh > /root/pcbr/data/runs/box/pairs_after_l1.out 2>&1 < /dev/null &
sleep 3
pgrep -af "^bash $G/pairs_after_l1.sh"
cat /root/pcbr/data/runs/box/pairs_A_1115g/ENV.txt
