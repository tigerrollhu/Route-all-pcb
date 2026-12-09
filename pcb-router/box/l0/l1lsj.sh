#!/bin/bash
# l1lsj.sh: what an L1 board has in boards/<id>/ and judge/<id>/, where fab_floor.json sits; set-level files (G)
S=/root/pcbr/data/runs/box/pw679_05a3269_L1new; b=0199_kitspace_USB-LED-Otter
ls -la $S | head -n 20
echo "== judge/$b"; ls -la $S/judge/$b
echo "== boards/$b/drc"; ls -la $S/boards/$b/drc | head
find $S -maxdepth 4 -name 'fab_floor*.json' | head -n 5; find $S -name 'fab_floor*.json' | wc -l
echo "== l1_tools"; ls -la /root/pcbr/l1_tools; sha256sum /root/pcbr/l1_tools/* /root/pcbr/tmp/l1cmp.sh | cut -c1-16
grep -n 'fab_floor.json\|human_stats\|out_stats\|bare_stats\|ingest_report\|row_base\|judge_dir' /root/pcbr/code/05a3269-202611150251/router/py/bench.py | head -n 30
