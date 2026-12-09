#!/bin/bash
# chain4.sh: after chain3 (gate2, L1): T-NETP (m6_netp.sh), then P3 (p3.sh) (G; coordinator order 11-15: gate2 ->
# L1 -> T-NETP -> P3). Each step only when the one before left its marker. Log $R/CHAIN4.log, marker $R/CHAIN4_DONE.
R=/root/pcbr/data/runs/box; s=$R/CHAIN4.log
log() { echo "$(date -u +%FT%TZ) $* load $(cut -d' ' -f1 /proc/loadavg)" >> $s; }
log start
while [ ! -s $R/CHAIN3_DONE ]; do sleep 30; done
[ -s $R/L1_05a3269_DONE ] || { log "chain3 done without L1_05a3269_DONE; stop"; exit 1; }
log "L1 done; T-NETP starts"
bash /root/pcbr/tmp/m6_netp.sh > $R/m6_netp1.out 2>&1; log "T-NETP rc=$? marker $(cat $R/M6_NETP1_DONE 2>/dev/null)"
[ -s $R/M6_NETP1_DONE ] || { log "no M6_NETP1_DONE; P3 not started"; exit 1; }
bash /root/pcbr/tmp/p3.sh > $R/p3.out 2>&1; log "P3 rc=$? marker $(cat $R/P3_fd79fd0_DONE 2>/dev/null)"
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN4_DONE
