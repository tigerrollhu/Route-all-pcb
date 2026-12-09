#!/bin/bash
# qslot_swap2.sh (coordinator 11-15 ~15:10Z: don't hold L1 for PE1; T4 only, at most 15 min): stop pe1_wall.sh by its
# PID (it only waited), move R/QSLOT_WANT aside, install l1.sh with the 15-min T4 hold (box l1.sh 245c0e25 kept as
# l1_qslot90.sh) while l1.sh is not running, then start pe1_beside.sh detached (G)
G=/root/pcbr/tmp; R=/root/pcbr/data/runs/box; P=2541545
if [ "$(tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null)" = "bash /root/pcbr/tmp/pe1_wall.sh " ]; then
  kill $P && echo "$(date -u +%FT%TZ) stopped by its PID $P (coordinator: PE1 is timed beside the sets, pe1_beside.sh; no quiet-slot run)" >> $R/pe1wall_bde9bc4/ENV.txt && echo "pe1_wall.sh $P stopped"
else echo "PID $P is not pe1_wall.sh: $(tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null)"; fi
[ -e $R/QSLOT_WANT ] && mv $R/QSLOT_WANT $R/QSLOT_WANT.cancelled && echo "QSLOT_WANT moved to QSLOT_WANT.cancelled"
pgrep -f "^bash $G/l1.sh" > /dev/null && { echo "l1.sh is running: no swap"; exit 1; }
[ "$(sha256sum $G/l1.sh | cut -c1-8)" = 245c0e25 ] || { echo "box l1.sh is not 245c0e25: $(sha256sum $G/l1.sh)"; exit 1; }
[ -e $G/l1_qslot90.sh ] && { echo "exists l1_qslot90.sh"; exit 1; }
bash -n $G/l1.sh.new || exit 1
mv $G/l1.sh $G/l1_qslot90.sh && mv $G/l1.sh.new $G/l1.sh && echo "l1.sh = $(sha256sum $G/l1.sh | cut -c1-16) (old kept as l1_qslot90.sh)"
bash -n $G/pe1_beside.sh || exit 1
cd /root
setsid nohup bash $G/pe1_beside.sh > $G/pe1_beside.out 2>&1 < /dev/null &
sleep 2; pgrep -af 'pe1_(beside|smoke|wall).sh'; pgrep -af 'pcbr pair' | cut -c1-120
tail -n 3 $R/pe1smoke_bde9bc4/ENV.txt
