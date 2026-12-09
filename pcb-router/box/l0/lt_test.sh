#!/bin/bash
# lt_test.sh: tools/l0_table.py with the not-comparable banner, on L0 read with head's bench (G)
. /root/pcbr/env.sh
mkdir -p /root/pcbr/tmp/lt_test && cp /root/pcbr/tmp/lt_up/l0_table.py /root/pcbr/tmp/lt_test/
T=/root/pcbr/abj/tools; R=/root/pcbr/data/runs/box
cd /root && nice -n 5 /root/pcbr/venv/bin/python /root/pcbr/tmp/lt_test/l0_table.py $R /root/pcbr/tmp/lt_test/out --pw pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn --pwm pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn --code /root/pcbr/abj/head --d3 $T/pcbworld_d3.json --pwt $T/q_pwt.json --router fd79fd0 --judge a8d2baa > /root/pcbr/tmp/lt_test/log.txt 2>&1; echo rc=$?
head -12 /root/pcbr/tmp/lt_test/out/L0_TABLE.md; tail -3 /root/pcbr/tmp/lt_test/log.txt
