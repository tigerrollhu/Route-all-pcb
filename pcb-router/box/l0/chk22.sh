#!/bin/bash
# chk22.sh: what the pair-close judged run can reuse on the box: HT-P board dirs, K9 rules, judge-side ingest
# reports with a fab_rule block for H37-H43, the abj trees' differences (G)
D=/root/pcbr/data; R=$D/runs/box
ls -d $D/runs/pcbr_ht/boards/H3[7-9]_* $D/runs/pcbr_ht/boards/H4[0-3]_* 2>/dev/null | head; echo "--- k9"
for h in H37 H38 H39 H40 H41 H42 H43; do ls -d $D/boards/hardtier_k9/*/ 2>/dev/null | grep -c . ; break; done
ls $D/boards/hardtier_k9 | head -50 | tr '\n' ' '; echo
echo "--- judge-side reports (newest first) per board"
for h in H37 H38 H39 H40 H41 H42 H43; do
  for f in $(ls -t $R/*/judge/${h}_*/ingest_report.json 2>/dev/null | head -40); do
    if grep -q '"fab_rule"' $f; then echo "$h $f $(stat -c %y $f | cut -c1-16) imp=$(grep -c '"impedance"' $f) bga=$(grep -c '"fab_bga_regions"' $f)"; break; fi
  done
done
echo "--- abj head vs dev_d"; sed -n '/== head vs dev_d/,/^[0-9a-f]\{16\} /p' $R/abj_1115d/ENV.txt | head -20
sha256sum /root/pcbr/abj/head/tools/judge_hard.py /root/pcbr/abj/dev_d/tools/judge_hard.py /root/pcbr/abj/head/tools/fab_floor.py /root/pcbr/abj/dev_d/tools/fab_floor.py | cut -c1-16,65-
grep -n 'FAB_FLOOR_VERSION =' /root/pcbr/abj/head/tools/fab_floor.py /root/pcbr/abj/dev_d/tools/fab_floor.py
grep -n 'add_argument' /root/pcbr/abj/dev_d/tools/fab_floor.py | head
