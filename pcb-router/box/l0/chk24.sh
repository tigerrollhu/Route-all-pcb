#!/bin/bash
# chk24.sh: dev_d's fab_floor.py (1115d, v4) docstring head and main(), judge_hard's roots and human cache, build state (G)
F=/root/pcbr/abj/dev_d/tools/fab_floor.py
sed -n '1,60p' $F | cut -c1-200
echo "-----"; sed -n '/^def main/,$p' $F | cut -c1-200
echo "-----"; grep -n '^PCBR_ROOT\|^DATA\|^CACHE\|^K9' /root/pcbr/abj/head/tools/judge_hard.py
ls /root/pcbr/data/runs/judge_hard/human_cache 2>/dev/null | tr '\n' ' '; echo
ls /root/pcbr/data/runs/pcbr_ht/; cat /root/pcbr/code/825e58a-202611150444/BUILD.done 2>/dev/null; tail -n 3 /root/pcbr/logs/build_825e58a-202611150444.log
