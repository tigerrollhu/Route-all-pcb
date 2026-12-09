#!/bin/bash
# chain2.sh: P6 via report, then the open-half repeat, then its report (G); 1-min load sampled every 60 s into
# $R/loadmon_p6open_p8.log while this runs
R=/root/pcbr/data/runs/box
( while [ ! -e $R/CHAIN2_DONE ]; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1 /proc/loadavg)" >> $R/loadmon_p6open_p8.log; sleep 60; done ) &
bash /root/pcbr/tmp/p6job.sh report
bash /root/pcbr/tmp/p6job.sh open
bash /root/pcbr/tmp/p6job.sh open_report
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN2_DONE
