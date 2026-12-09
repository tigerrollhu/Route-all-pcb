#!/bin/bash
# r2v3_band.sh (G, 11-16): pcb-place's v3 supplement of the R2 noise band, alone, the way R2 ran (r2_run3.sh):
# band_driver.py --workers 8 on the package copy /root/pcbr/data/r2band_db89d628_v3/r2band with --jobs jobs_v3.jsonl
# (264 jobs), out <O> = R/r2band_db89d628_v3_res (the proof gate <O>/proof/proof.json is supp_check.py's, written by
# r2v3_proof.sh; proof_box.py's own run is R/r2band_db89d628_v3_proofbox). Starts only after R/R2BAND_db89d628_v3_PROOF_DONE reads
# rc=0 step=done and on a quiet box. Marker R/R2BAND_db89d628_v3_DONE (rc and step).
set -u
. /root/pcbr/env.sh
R=/root/pcbr/data/runs/box
P=/root/pcbr/data/r2band_db89d628_v3/r2band
O=$R/r2band_db89d628_v3_res
MK=$R/R2BAND_db89d628_v3_DONE
note() { echo "$(date -u +%FT%TZ) $*"; }
[ -e $MK ] && { note "exists: $MK"; exit 5; }
grep -q '^rc=0 step=done ' $R/R2BAND_db89d628_v3_PROOF_DONE 2>/dev/null || { note "proof marker does not read rc=0 step=done"; exit 4; }
for x in results.jsonl DONE env.json work; do [ -e $O/$x ] && { note "exists: $O/$x"; exit 5; }; done
step=start
trap 'rc=$?; note "exit rc=$rc step=$step"; echo "rc=$rc step=$step t=$(date -u +%FT%TZ)" > $MK' EXIT
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[f]reerouting|[j]ava')
f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[k]icad_watch|[s]5u_run.py|[s]ignoff_retry_box.py|[t]2r_pool.py|[t]2r_ro|[s]upp_check.py')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k java $j other $f"; exit 4; }
export XDG_CONFIG_HOME=$O/kcfg/config XDG_CACHE_HOME=$O/kcfg/cache XDG_DATA_HOME=$O/kcfg/data XDG_STATE_HOME=$O/kcfg/state
export KICAD_CLI=/usr/local/bin/kicad-cli KICAD_PY=/usr/bin/python3 JAVA=/usr/bin/java
export FREEROUTING_JAR=/root/pcbr/data/dl/freerouting/freerouting-2.5.0.jar
note "env KICAD_CLI=$KICAD_CLI KICAD_PY=$KICAD_PY JAVA=$JAVA FREEROUTING_JAR=$FREEROUTING_JAR ($(sha256sum $FREEROUTING_JAR | cut -c1-16)); jobs_v3 $(sha256sum $P/jobs_v3.jsonl | cut -c1-16) ($(wc -l < $P/jobs_v3.jsonl) lines); load $(cut -d' ' -f1-3 /proc/loadavg)"
cd $P
step=band
note "band_driver start (--workers 8 --jobs $P/jobs_v3.jsonl)"
/usr/bin/python3 box/band_driver.py --pkg $P --out $O --jobs $P/jobs_v3.jsonl --workers 8 > $O/band.log 2>&1
rc=$?
note "band_driver rc $rc; DONE: $(cat $O/DONE 2>/dev/null)"
step=done
exit $rc
