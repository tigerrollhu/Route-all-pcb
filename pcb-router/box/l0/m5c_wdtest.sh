#!/bin/bash
# m5c_wdtest.sh: m5c_judge.board_dir's composite work dir for the second form (links only, no KiCad): H40 twice into a
# scratch dir, the links and their targets, then the scratch dir removed (G)
W=/root/pcbr/tmp/m5c_wdtest; rm -rf $W; mkdir -p $W
cd /root/pcbr/m5c_tools && /root/pcbr/venv/bin/python -I - /root/pcbr/data/runs/pair/classgap_boards_off $W <<'EOF'
import os, sys
sys.path.insert(0, os.getcwd())
import m5c_judge as m
w = m.board_dir("H40", sys.argv[1], sys.argv[2])
print(w)
for n in sorted(os.listdir(w)):
    print(" ", n, "->", os.path.realpath(os.path.join(w, n)), os.path.getsize(os.path.join(w, n)))
print("second call same dir:", m.board_dir("H40", sys.argv[1], sys.argv[2]) == w)
EOF
rm -rf $W
