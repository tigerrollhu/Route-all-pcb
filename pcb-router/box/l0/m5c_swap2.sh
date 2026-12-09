#!/bin/bash
# m5c_swap2.sh: install the pair-close run's second form (coordinator 11-15: classgap_boards_off instead of the 11-14
# HT-P dirs) while chain7 still waits for CHAIN6_DONE: m5_close_box.sh <- m5_close_box.sh.new (old kept as
# m5_close_box_v1.sh), m5c_tools/m5c_judge.py and m5c_report.py <- the staged ones (old kept as *_v1.py), plus
# m5c_tools/cgoff_pc.sha256; then the input check against the PC's copy, run now (G)
R=/root/pcbr/data/runs/box; G=/root/pcbr/tmp; TL=/root/pcbr/m5c_tools; S=$G/m5c_new_; HT=/root/pcbr/data/runs/pair/classgap_boards_off
[ -s $R/CHAIN6_DONE ] && { echo "CHAIN6_DONE exists: not swapping"; exit 1; }
pgrep -f "^bash $G/m5_close_box.sh" > /dev/null && { echo "m5_close_box.sh is running: not swapping"; exit 1; }
[ -e $R/m5close_825e58a ] && { echo "m5close_825e58a exists: not swapping"; exit 1; }
bash -n $G/m5_close_box.sh.new || exit 1
/root/pcbr/venv/bin/python -m py_compile $S/m5c_judge.py $S/m5c_report.py || exit 1
cp -p $G/m5_close_box.sh $G/m5_close_box_v1.sh && mv -f $G/m5_close_box.sh.new $G/m5_close_box.sh || exit 1
for f in m5c_judge m5c_report; do cp -p $TL/$f.py $TL/${f}_v1.py && cp -p $S/$f.py $TL/$f.py || exit 1; done
cp -p $S/cgoff_pc.sha256 $TL/cgoff_pc.sha256
sha256sum $G/m5_close_box.sh $G/m5_close_box_v1.sh $TL/m5c_judge.py $TL/m5c_report.py $TL/m5c_judge_v1.py $TL/m5c_report_v1.py $TL/cgoff_pc.sha256 | cut -c1-16,65-
(cd $HT && sha256sum -c --quiet $TL/cgoff_pc.sha256) && echo "inputs: classgap_boards_off = the PC's copy ($(grep -c . $TL/cgoff_pc.sha256) files)" || echo "INPUTS DIFFER"
ls -d /root/pcbr/abj/head /root/pcbr/abj/dev_d /root/pcbr/abj/dev_e
pgrep -af '^bash /root/pcbr/tmp/chain7.sh'; tail -n 2 $R/CHAIN7.log
