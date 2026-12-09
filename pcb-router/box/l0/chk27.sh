#!/bin/bash
# chk27.sh: A/B probes (0199 on L0new; the humans 0021 0206 0301 0677) and the class-gap run's state (G)
O=/root/pcbr/data/runs/box/abj_1115d; PY=/root/pcbr/venv/bin/python
cd /root && $PY /root/pcbr/tmp/abj_probe.py $O pw679_fd79fd0_L0new 0199 0021 0206 0301 0677 2>&1 | cut -c1-2500
grep -n '0199\|human' $O/abj_cmp.log | head -20
P=/root/pcbr/data/runs/pair; cat $P/classgap_boards/rc.txt $P/classgap_boards_off/rc.txt 2>/dev/null; cat $P/CLASSGAP_DONE 2>/dev/null; cat $P/classgap_grep.txt 2>/dev/null
