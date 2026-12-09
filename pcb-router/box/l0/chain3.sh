#!/bin/bash
# chain3.sh: P8's report after its full run; the E1 repeat on H37 once P8 and the first E1 run are both done (alone on
# the box); then the step-2 gate (gate2.sh); then L1 (l1.sh) (G; coordinator-approved order 11-15)
R=/root/pcbr/data/runs/box; G2=4307add-202611150243; L1=05a3269-202611150251; s=/root/pcbr/data/runs/box/CHAIN3.log
log() { echo "$(date -u +%FT%TZ) $* load $(cut -d' ' -f1 /proc/loadavg)" >> $s; }
log start
while ! grep -q '^full rc=' $R/p8rungs_fd79fd0/ENV.txt; do sleep 20; done
log "P8 full done"; bash /root/pcbr/tmp/p8job.sh report; log "P8 report done"
while [ ! -e $R/E1H37_4307add_DONE ]; do sleep 20; done
log "E1 first run done; repeat starts"
bash /root/pcbr/tmp/e1h37.sh $G2 _r2 > $R/e1h37_r2.out 2>&1; log "E1 repeat done"
bash /root/pcbr/tmp/gate2.sh $G2 fd79fd0 > $R/gate2.out 2>&1; log "gate done"
while [ ! -f /root/pcbr/code/$L1/BUILD.done ]; do sleep 20; done
bash /root/pcbr/tmp/l1.sh $L1 4307add > $R/l1.out 2>&1; log "L1 done"
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN3_DONE
