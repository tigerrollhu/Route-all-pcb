#!/bin/bash
# chain6b.sh: chain6.sh plus the A/B rerun on L1 ahead of the ROLES gate (coordinator 11-15: "put this ahead of the
# ROLES gate if L1 finishes first"): waits for CHAIN5_DONE (T-NETP, after L1), ABJ_L1_DONE (abj_go_l1.sh with A's
# 1115e package; any rc) and the 4d75aec tag's build, then roles_gate.sh 4d75aec-202611150419 05a3269. Replaces
# chain6.sh (stopped by its PID while it waited); writes the same CHAIN6_DONE, so chain7.sh (pair-close) follows it.
# Log $R/CHAIN6.log (G)
R=/root/pcbr/data/runs/box; s=$R/CHAIN6.log; T=4d75aec-202611150419
log() { echo "$(date -u +%FT%TZ) $* load $(cut -d' ' -f1 /proc/loadavg)" >> $s; }
log "chain6b start (replaces chain6)"
while [ ! -s $R/CHAIN5_DONE ]; do sleep 30; done
[ -s $R/L1_05a3269_DONE ] || { log "no L1_05a3269_DONE; stop"; exit 1; }
while [ ! -s $R/ABJ_L1_DONE ]; do sleep 30; done
log "A/B rerun on L1 ended: $(cat $R/ABJ_L1_DONE)"
while [ ! -f /root/pcbr/code/$T/BUILD.done ]; do sleep 30; done
grep -q 'rc=0' /root/pcbr/code/$T/BUILD.done || { log "build of $T failed: $(cat /root/pcbr/code/$T/BUILD.done)"; exit 1; }
log "T-NETP done, A/B rerun done, $T built; ROLES gate starts"
bash /root/pcbr/tmp/roles_gate.sh $T 05a3269 > $R/roles_gate.out 2>&1; log "ROLES gate rc=$? marker $(cat $R/ROLES_4d75aec_DONE 2>/dev/null)"
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/CHAIN6_DONE
