#!/bin/bash
# install_c7.sh: put the edited m5_close_box.sh and m5c_report.py in place while chain7 waits (not while the driver runs);
# the old ones are kept as m5_close_box_9af5459b.sh and m5c_tools/m5c_report_v2.py (G)
N1=/root/pcbr/tmp/m5_close_box.sh.new; N2=/root/pcbr/m5c_tools/m5c_report.py.new
[ -f $N1 ] && [ -f $N2 ] || { echo "no .new files"; exit 1; }
pgrep -f '^bash /root/pcbr/tmp/m5_close_box.sh' > /dev/null && { echo "m5_close_box.sh is running: not installed"; exit 1; }
[ -e /root/pcbr/data/runs/box/CHAIN6_DONE ] && { echo "CHAIN6_DONE is there: not installed"; exit 1; }
for x in /root/pcbr/tmp/m5_close_box_9af5459b.sh /root/pcbr/m5c_tools/m5c_report_v2.py; do [ -e $x ] && { echo "exists $x"; exit 1; }; done
cp -p /root/pcbr/tmp/m5_close_box.sh /root/pcbr/tmp/m5_close_box_9af5459b.sh
cp -p /root/pcbr/m5c_tools/m5c_report.py /root/pcbr/m5c_tools/m5c_report_v2.py
mv $N1 /root/pcbr/tmp/m5_close_box.sh; chmod +x /root/pcbr/tmp/m5_close_box.sh
mv $N2 /root/pcbr/m5c_tools/m5c_report.py
sha256sum /root/pcbr/tmp/m5_close_box.sh /root/pcbr/tmp/m5_close_box_9af5459b.sh /root/pcbr/m5c_tools/m5c_report.py /root/pcbr/m5c_tools/m5c_report_v2.py | cut -c1-16,65-
bash -n /root/pcbr/tmp/m5_close_box.sh && echo "bash -n ok"
ps -o pid,etime,args -p 1584828 | tail -n 1 | cut -c1-80
