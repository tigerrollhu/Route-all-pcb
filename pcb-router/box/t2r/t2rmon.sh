#!/bin/bash
# t2rmon.sh (G, 11-16): read-only; the full T2R's progress: rows per set, error ends so far, running jobs, load, marker
R=/root/pcbr/data/runs/box; O=$R/t2r_9c73490_full
echo "$(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg) rows $(for s in pw679_9c73490_T2R_off pw679_9c73490_T2R_on pwm36_9c73490_T2R_off pwm36_9c73490_T2R_on; do printf '%s ' $(grep -c . $R/$s/rows.jsonl 2>/dev/null); done)ends $(grep -c '"event": "end"' $O/pool/LEDGER.jsonl 2>/dev/null) err_ends $(grep '"event": "end"' $O/pool/LEDGER.jsonl 2>/dev/null | grep -c -v '"error": null') jobs $(pgrep -fc '[t]2r_job.py') last $(tail -n 1 $O/pool.log | cut -c1-24) step $(tail -n 1 $O/ENV.txt | cut -c21-90) | $(cat $R/T2R_FULL_9c73490_DONE 2>/dev/null)"
