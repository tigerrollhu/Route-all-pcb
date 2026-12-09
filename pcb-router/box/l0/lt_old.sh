#!/bin/bash
# lt_old.sh: the previous l0_table.py (d30e3921) with lt_test.sh's arguments, then the diff to the new output (G)
. /root/pcbr/env.sh
T=/root/pcbr/abj/tools; R=/root/pcbr/data/runs/box; O=/root/pcbr/tmp/lt_test
cd /root && nice -n 5 /root/pcbr/venv/bin/python $T/l0_table.py $R $O/out_old --pw pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn --pwm pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn --code /root/pcbr/abj/head --d3 $T/pcbworld_d3.json --pwt $T/q_pwt.json --router fd79fd0 --judge a8d2baa > $O/log_old.txt 2>&1; echo rc=$?
diff $O/out_old/L0_TABLE.md $O/out/L0_TABLE.md
