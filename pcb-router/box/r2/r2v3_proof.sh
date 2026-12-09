#!/bin/bash
# r2v3_proof.sh (G, 11-16): the controls before pcb-place's v3 supplement of the R2 noise band (264 jobs), alone.
# On the package copy /root/pcbr/data/r2band_db89d628_v3/r2band (r2v3_prep.sh), with R2's env (r2_run3.sh: own KiCad
# config / cache / data / state copies of the seed in <O>/kcfg, the same KICAD_CLI / KICAD_PY / JAVA / jar):
#  1. proof_box.py as for R2, into its own dir <PB> = R/r2band_db89d628_v3_proofbox, never <O> (supp_check.py writes
#     <O>/proof/proof.json); its summary.ok must be true;
#  2. the supplement's own gate box/supp_check.py --band-out R2's res3 (only read) --out <O>: S0-S3; it writes
#     <O>/proof/proof.json, which band_driver.py's proof gate reads (r2v3_band.sh).
# Marker R/R2BAND_db89d628_v3_PROOF_DONE (rc and step).
set -u
. /root/pcbr/env.sh
R=/root/pcbr/data/runs/box
P=/root/pcbr/data/r2band_db89d628_v3/r2band
RB=$R/r2band_db89d628_res3
O=$R/r2band_db89d628_v3_res
PB=$R/r2band_db89d628_v3_proofbox
MK=$R/R2BAND_db89d628_v3_PROOF_DONE
note() { echo "$(date -u +%FT%TZ) $*"; }
[ -e $MK ] && { note "exists: $MK"; exit 5; }
[ -e $O ] && { note "exists: $O"; exit 5; }
[ -e $PB ] && { note "exists: $PB"; exit 5; }
[ -f $RB/env.json ] && [ -f $RB/proof/proof.json ] || { note "no $RB/env.json or proof/proof.json"; exit 1; }
step=start
trap 'rc=$?; note "exit rc=$rc step=$step"; echo "rc=$rc step=$step t=$(date -u +%FT%TZ)" > $MK' EXIT
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[f]reerouting|[j]ava')
f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[k]icad_watch|[s]5u_run.py|[s]ignoff_retry_box.py|[t]2r_pool.py|[t]2r_ro|[s]upp_check.py')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k java $j other $f"; exit 4; }
[ -f $P/MANIFEST_v3.json ] && [ -f $P/jobs_v3.jsonl ] && [ -f $P/box/supp_check.py ] || { note "package copy without the v3 files"; exit 1; }
mkdir $PB
mkdir -p $O/kcfg/config $O/kcfg/cache $O/kcfg/data $O/kcfg/state
cp -a /root/pcbr/xdg/config/kicad $O/kcfg/config/
export XDG_CONFIG_HOME=$O/kcfg/config XDG_CACHE_HOME=$O/kcfg/cache XDG_DATA_HOME=$O/kcfg/data XDG_STATE_HOME=$O/kcfg/state
export KICAD_CLI=/usr/local/bin/kicad-cli KICAD_PY=/usr/bin/python3 JAVA=/usr/bin/java
export FREEROUTING_JAR=/root/pcbr/data/dl/freerouting/freerouting-2.5.0.jar
note "env KICAD_CLI=$KICAD_CLI KICAD_PY=$KICAD_PY JAVA=$JAVA FREEROUTING_JAR=$FREEROUTING_JAR ($(sha256sum $FREEROUTING_JAR | cut -c1-16))"
note "pkg $P MANIFEST $(sha256sum $P/MANIFEST.json | cut -c1-16) MANIFEST_v3 $(sha256sum $P/MANIFEST_v3.json | cut -c1-16) jobs_v3 $(sha256sum $P/jobs_v3.jsonl | cut -c1-16) proof_box $(sha256sum $P/box/proof_box.py | cut -c1-16) supp_check $(sha256sum $P/box/supp_check.py | cut -c1-16) band_driver $(sha256sum $P/box/band_driver.py | cut -c1-16); load $(cut -d' ' -f1-3 /proc/loadavg)"
cd $P
step=proof
note "proof_box start"
/usr/bin/python3 box/proof_box.py --pkg $P --out $PB > $PB/proof.log 2>&1
rc=$?
ok=$(/usr/bin/python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["summary"].get("ok"))' $PB/proof/proof.json 2>&1)
note "proof_box rc $rc; summary.ok = $ok"
[ "$rc" = 0 ] && [ "$ok" = "True" ] || { step=proof_failed; exit 3; }
step=supp
note "supp_check start"
/usr/bin/python3 box/supp_check.py --pkg $P --band-out $RB --out $O > $O/supp.log 2>&1
rc=$?
note "supp_check rc $rc: $(tail -n 1 $O/supp.log | head -c 300)"
[ "$rc" = 0 ] || { step=supp_failed; exit 3; }
step=done
