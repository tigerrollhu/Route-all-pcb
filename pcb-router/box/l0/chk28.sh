#!/bin/bash
# chk28.sh: the class-gap FILL differences (H40 router, H43 judge), board_neck counters, L0's judge reports for the A/B probe (G)
P=/root/pcbr/data/runs/pair; PY=/root/pcbr/venv/bin/python
$PY /root/pcbr/tmp/fill_probe.py $P/classgap_boards_off/boards/H40_antmicro-jetson-orin-baseboard/board.pcbr $P/classgap_boards/boards/H40_antmicro-jetson-orin-baseboard/board.pcbr
$PY /root/pcbr/tmp/fill_probe.py $P/classgap_boards_off/judge/H43_antmicro-kria-k26-devboard/board.pcbr $P/classgap_boards/judge/H43_antmicro-kria-k26-devboard/board.pcbr
grep -o 'board_neck_written[^,]*' $P/classgap_boards*/boards/*/ingest_report.json | head -3; echo "board_neck files: $(ls $P/classgap_boards*/boards/*/board_neck.pcbr 2>/dev/null | wc -l)"
J=$(ls -d /root/pcbr/data/runs/box/pw679_fd79fd0_L0new/judge/0199_* 2>/dev/null | head -1); echo "L0 judge dir 0199: $J"
for k in class_dru_min_nm pair_gap_nm fab_via class_width_nm; do echo "$k: $(grep -c $k $J/ingest_report.json 2>/dev/null)"; done
