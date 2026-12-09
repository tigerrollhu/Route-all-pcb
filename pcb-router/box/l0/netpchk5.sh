#!/bin/bash
# netpchk5.sh: tune_prep.ingest_dir at 4307add, the box's pcbr_ht boards for H01 / H07 / H13, the 4307add pcbr binary,
# the PC rows' exe field, kicad_lock; and 0199 under head in the L1 A/B (G)
C=/root/pcbr/code/4307add-202611150243
sed -n 45,80p $C/router/py/tune_prep.py
sed -n 150,200p $C/router/py/pipeline.py
ls -d /root/pcbr/data/runs/pcbr_ht/boards/H01* /root/pcbr/data/runs/pcbr_ht/boards/H07* /root/pcbr/data/runs/pcbr_ht/boards/H13*
ls /root/pcbr/data/runs/pcbr_ht/boards/H01*/ | head -n 20
ls -la /root/pcbr/bin/4307add-202611150243/
I=/root/pcbr/data/box_sync/requests/m6_netp1_in
for b in H01 H07 H13; do grep -o -E '"(exe|slug|board)": "[^"]*"' $I/$b/m6_row.json | tr '\n' ' '; echo; done
grep -o -E '"times_s": \{[^}]*\}' $I/H01/m6_row.json
df -h /root | tail -n 1
grep -o -E '0199_kitspace_USB-LED-Otter[^]]{0,400}' /root/pcbr/data/runs/box/abj_dev_e_l1/ABJ.json | head -n 3
