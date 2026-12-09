#!/bin/bash
# netpchk6.sh: judge_hard 4307add vs 6c4ac76, PC paths in judge_hard_k.py / fab paths, tune_m6's __main__, input hashes
# of the box HT dirs, 0199 in the L1 A/B, head's fab_floor.py options (G)
A=/root/pcbr/code/4307add-202611150243; B=/root/pcbr/code/6c4ac76-202611141517
diff $B/tools/judge_hard.py $A/tools/judge_hard.py | head -n 30
echo "== judge_hard_k PC paths"; grep -n 'C:\\\|r"C' $A/tools/judge_hard_k.py | head -n 5
echo "== judge_hard other PC paths"; grep -n 'C:\\\|r"C' $A/tools/judge_hard.py | head -n 8
echo "== tune_m6 main"; tail -n 4 $A/router/py/tune_m6.py
echo "== HT hashes"; for h in H01_cern-vme-wren H07_antmicro-osm-l-bmc-som H13_zynq-7020-som-pinguz97; do
  for f in board.pcbr human.routes; do echo "$h $f $(sha256sum /root/pcbr/data/runs/pcbr_ht/boards/$h/$f | cut -c1-16)"; done; done
echo "== 0199 in ABJ.json"; /root/pcbr/venv/bin/python /root/pcbr/tmp/abj0199.py /root/pcbr/data/runs/box/abj_dev_e_l1/ABJ.json | head -n 12
echo "== head fab_floor"; ls -la /root/pcbr/abj/head/tools/fab_floor.py /root/pcbr/abj/dev_e/tools/fab_floor.py; grep -n 'add_argument\|FAB_FLOOR_VERSION =' /root/pcbr/abj/head/tools/fab_floor.py | head -n 12
ls /root/pcbr/abj/head/harness/kicad_env.py /root/pcbr/abj/tools/
