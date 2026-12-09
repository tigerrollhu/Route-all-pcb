#!/bin/bash
# lw.sh: box/leak_winback.py with P3's own tools (l0_table.py of /root/pcbr/p3_tools) and L0's code; out R/leak_winback (G)
R=/root/pcbr/data/runs/box; O=$R/leak_winback
[ -e $O ] && { echo "exists $O"; exit 1; }
sha256sum /root/pcbr/p3_tools/l0_table.py /root/pcbr/tmp/leak_winback.py $R/p3_fd79fd0/P3_REPORT.json $R/p8rungs_fd79fd0/P8_REPORT.json | cut -c1-16,66-
cd /root && nice -n 19 env OMP_NUM_THREADS=1 /root/pcbr/venv/bin/python -I /root/pcbr/tmp/leak_winback.py --runs $R --code /root/pcbr/code/fd79fd0-202611142309 \
  --tools /root/pcbr/p3_tools --p3 $R/p3_fd79fd0/P3_REPORT.json --p8 $R/p8rungs_fd79fd0/P8_REPORT.json --out $O
echo "rc=$?"; ls -la $O
tar -czf /root/pcbr/outbox/leak_winback.tgz -C $R leak_winback; sha256sum /root/pcbr/outbox/leak_winback.tgz
