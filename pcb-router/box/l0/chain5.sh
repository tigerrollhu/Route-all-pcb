#!/bin/bash
# chain5.sh: T-NETP (m6_netp.sh) after chain3's L1 (G; coordinator 11-15: P3 now runs beside gate2 / L1 and no longer
# waits for T-NETP, so chain4.sh is replaced by this). Log $R/CHAIN5.log, marker $R/CHAIN5_DONE.
R=/root/pcbr/data/runs/box; s=$R/CHAIN5.log
log() { echo "$(date -u +%FT%TZ) $* load $(cut -d' ' -f1 /proc/loadavg)" >> $s; }
log start
while [ ! -s $R/CHAIN3_DONE ]; do sleep 30; done
[ -s $R/L1_05a3269_DONE ] || { log "chain3 done without L1_05a3269_DONE; stop"; exit 1; }
log "L1 done; T-NETP starts"
bash /root/pcbr/tmp/m6_netp.sh > $R/m6_netp1.out 2>&1; log "T-NETP rc=$? marker $(cat $R/M6_NETP1_DONE 2>/dev/null)"
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN5_DONE
