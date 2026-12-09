#!/bin/bash
# tagpeek.sh (G): read-only; what the HT-35 tag holds for the T2R pool driver, and the R2 proof's progress
C=/root/pcbr/code/9c73490-202611151253
cat $C/BUILD.done | head -c 600; echo
ls $C | tr '\n' ' '; echo
ls $C/box | tr '\n' ' '; echo
sha256sum $C/box/run_set.py /root/pcbr/tmp/start_lock.sh /root/pcbr/box.sh | cut -c1-80
wc -l $C/box/run_set.py /root/pcbr/tmp/start_lock.sh
echo "-- R2 proof"
tail -n 5 /root/pcbr/data/runs/box/r2band_db89d628_res3/proof.log | cut -c1-300
cat /proc/loadavg
