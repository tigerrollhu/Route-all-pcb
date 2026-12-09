#!/bin/bash
# c7chk.sh: chain7 still waiting? which m5_close_box.sh / m5c_report.py it will run; nothing of m5close running (G)
R=/root/pcbr/data/runs/box
ps -o pid,etime,args -p 1584828 | cut -c1-120
pgrep -af 'm5_close_box|m5c_report|m5c_judge' | grep -v pgrep
grep -n 'm5_close_box\|DONE' /root/pcbr/tmp/chain7.sh | head -n 12
sha256sum /root/pcbr/tmp/m5_close_box.sh /root/pcbr/m5c_tools/m5c_report.py | cut -c1-16,65-
ls $R/CHAIN6_DONE $R/CHAIN7_DONE $R/M5CLOSE_825e58a_DONE 2>&1; ls -d $R/m5close_825e58a 2>&1
