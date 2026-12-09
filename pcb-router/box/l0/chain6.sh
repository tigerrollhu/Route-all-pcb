#!/bin/bash
# chain6.sh: the PCBR_ROLES flip gate (roles_gate.sh at 4d75aec-202611150419 against L1 05a3269) after T-NETP (chain5's
# CHAIN5_DONE, which comes after L1) and the tag's build (G; coordinator 11-15: after L1 and T-NETP, beside P3's tail).
# Log $R/CHAIN6.log, marker $R/CHAIN6_DONE.
R=/root/pcbr/data/runs/box; s=$R/CHAIN6.log; T=4d75aec-202611150419
log() { echo "$(date -u +%FT%TZ) $* load $(cut -d' ' -f1 /proc/loadavg)" >> $s; }
log start
while [ ! -s $R/CHAIN5_DONE ]; do sleep 30; done
[ -s $R/L1_05a3269_DONE ] || { log "no L1_05a3269_DONE; stop"; exit 1; }
while [ ! -f /root/pcbr/code/$T/BUILD.done ]; do sleep 30; done
grep -q 'rc=0' /root/pcbr/code/$T/BUILD.done || { log "build of $T failed: $(cat /root/pcbr/code/$T/BUILD.done)"; exit 1; }
log "T-NETP done, $T built; ROLES gate starts"
bash /root/pcbr/tmp/roles_gate.sh $T 05a3269 > $R/roles_gate.out 2>&1; log "ROLES gate rc=$? marker $(cat $R/ROLES_4d75aec_DONE 2>/dev/null)"
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN6_DONE
