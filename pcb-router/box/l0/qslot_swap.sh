#!/bin/bash
# qslot_swap.sh: install l1.sh with the quiet-slot hold (G, 11-15) while l1.sh is not running: the box's l1.sh must be
# the lock-gated one (sha256 e42e7157...), kept as l1_noslot.sh; l1.sh.new moved into place; p5tools staged (G)
G=/root/pcbr/tmp
pgrep -f "^bash $G/l1.sh" > /dev/null && { echo "l1.sh is running: no swap"; exit 1; }
[ "$(sha256sum $G/l1.sh | cut -c1-8)" = e42e7157 ] || { echo "box l1.sh is not e42e7157: $(sha256sum $G/l1.sh)"; exit 1; }
[ -e $G/l1_noslot.sh ] && { echo "exists l1_noslot.sh"; exit 1; }
bash -n $G/l1.sh.new || exit 1
mv $G/l1.sh $G/l1_noslot.sh && mv $G/l1.sh.new $G/l1.sh && echo "l1.sh = $(sha256sum $G/l1.sh | cut -c1-16) (old kept as l1_noslot.sh)"
pgrep -af "^bash $G/(chain3|l1)" | cut -c1-120
mkdir -p /root/pcbr/p5tools/results/P5/scripts /root/pcbr/p5tools/tools
mv $G/p5_credit.py /root/pcbr/p5tools/results/P5/scripts/p5_credit.py && mv $G/l0_table_5128537.py /root/pcbr/p5tools/tools/l0_table.py
sha256sum /root/pcbr/p5tools/results/P5/scripts/p5_credit.py /root/pcbr/p5tools/tools/l0_table.py | cut -c1-16,66-
for f in pe1_wall.sh p5_box.sh; do bash -n $G/$f && echo "$f syntax ok"; done
cat /root/pcbr/code/bde9bc4-202611150755/BUILD.done 2>/dev/null || echo "bde9bc4 build running: $(tail -n 2 /root/pcbr/logs/build_bde9bc4-202611150755.log)"
