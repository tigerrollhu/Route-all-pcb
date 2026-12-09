#!/bin/bash
# chain7.sh: the pair-close judged run (m5_close_box.sh at 825e58a-202611150444) after the ROLES gate (chain6's
# CHAIN6_DONE) (G; coordinator 11-15: "one more box item for after the ROLES gate"). Log $R/CHAIN7.log, marker CHAIN7_DONE.
R=/root/pcbr/data/runs/box; s=$R/CHAIN7.log; T=825e58a-202611150444
log() { echo "$(date -u +%FT%TZ) $* load $(cut -d' ' -f1 /proc/loadavg)" >> $s; }
log start
while [ ! -s $R/CHAIN6_DONE ]; do sleep 30; done
grep -q 'rc=0' /root/pcbr/code/$T/BUILD.done || { log "build of $T: $(cat /root/pcbr/code/$T/BUILD.done)"; exit 1; }
log "ROLES gate done; pair-close run starts"
bash /root/pcbr/tmp/m5_close_box.sh $T > $R/m5_close_box.out 2>&1; log "pair-close rc=$? marker $(cat $R/M5CLOSE_825e58a_DONE 2>/dev/null)"
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN7_DONE
