#!/bin/bash
# chk26.sh: chk18.sh plus chain7 / m5_close_box / reruns (PIDs, start) and the pair-close markers (G)
bash /root/pcbr/tmp/chk18.sh
R=/root/pcbr/data/runs/box
for p in chain7.sh m5_close_box.sh roles_rerun.sh rerun_alone.sh; do
  for pid in $(pgrep -f "^bash /root/pcbr/tmp/$p"); do echo "$p pid $pid start $(ps -o lstart= -p $pid)"; done
done
for m in CHAIN7_DONE M5CLOSE_825e58a_DONE; do echo "$m: $([ -s $R/$m ] && cat $R/$m || echo absent)"; done
tail -n 3 $R/CHAIN7.log
