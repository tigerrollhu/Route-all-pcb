#!/bin/bash
# humchk.sh: why abj_humans.py errored on all 679 PW humans in the L1 A/B (G)
R=/root/pcbr/data/runs/box; O=$R/abj_dev_e_l1
echo "== call in abj_go_l1b.sh"; grep -n 'humans' /root/pcbr/tmp/abj_go_l1b.sh | cut -c1-300
echo "== first humans.jsonl rows"; head -n 2 $O/humans/humans.jsonl | cut -c1-1500
echo "== _env"; ls $O/humans/_env | head -n 3; d=$O/humans/_env/$(ls $O/humans/_env | head -n 1); ls -la $d | head; for f in $d/*; do [ -f $f ] && { echo "-- $f"; tail -c 1500 $f; echo; }; done
echo "== abj_humans.py head"; ls -la /root/pcbr/tmp/abj_humans.py /root/pcbr/abj_humans.py 2>&1; grep -n 'dev_d\|argv\|def main\|rc\b' /root/pcbr/tmp/abj_humans.py | head -n 30
echo "== L0 run of humans"; ls $R/abj_dev_d/humans 2>&1 | head -n 5; head -n 6 $R/abj_dev_d/humans/HUMANS.md 2>&1
