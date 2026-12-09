#!/bin/bash
# chain1.sh: after the noise floor's DONE, its read-out (rj_read.sh) and the P6 via smoke (p6job.sh smoke) (G)
R=/root/pcbr/data/runs/box
while [ ! -s $R/rj_floor_a8d2baa/DONE ]; do sleep 20; done
bash /root/pcbr/tmp/rj/rj_read.sh > $R/rj_read.out 2>&1 &
bash /root/pcbr/tmp/p6job.sh smoke > $R/p6_smoke.out 2>&1
wait
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN1_DONE
