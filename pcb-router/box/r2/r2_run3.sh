#!/bin/bash
# r2_run3.sh (G, 11-16; C6/6b fix: proof_box 44b06470, dsn_canon bed8836d, MANIFEST a6b9d712): pcb-place's R2 noise band on the box, alone. proof_box.py first; the band only if its
# summary.ok is true (else stop). The run gets its own KiCad config / cache / data / state dirs (a copy of the seed),
# so the box's shared seed is never written. Marker R/R2BAND_db89d628_r3_DONE (rc and step).
set -u
. /root/pcbr/env.sh
R=/root/pcbr/data/runs/box
P=/root/pcbr/data/r2band_db89d628/r2band
O=$R/r2band_db89d628_res3
step=start
note() { echo "$(date -u +%FT%TZ) $*"; }
trap 'rc=$?; note "exit rc=$rc step=$step"; echo "rc=$rc step=$step t=$(date -u +%FT%TZ)" > $R/R2BAND_db89d628_r3_DONE' EXIT
[ -e $O ] && { note "exists: $O"; exit 5; }
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[f]reerouting'); f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[k]icad_watch')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k freerouting $j other $f"; exit 4; }
mkdir -p $O/kcfg/config $O/kcfg/cache $O/kcfg/data $O/kcfg/state
cp -a /root/pcbr/xdg/config/kicad $O/kcfg/config/
export XDG_CONFIG_HOME=$O/kcfg/config XDG_CACHE_HOME=$O/kcfg/cache XDG_DATA_HOME=$O/kcfg/data XDG_STATE_HOME=$O/kcfg/state
export KICAD_CLI=/usr/local/bin/kicad-cli KICAD_PY=/usr/bin/python3 JAVA=/usr/bin/java
export FREEROUTING_JAR=/root/pcbr/data/dl/freerouting/freerouting-2.5.0.jar
note "env KICAD_CLI=$KICAD_CLI KICAD_PY=$KICAD_PY JAVA=$JAVA FREEROUTING_JAR=$FREEROUTING_JAR ($(sha256sum $FREEROUTING_JAR | cut -c1-16))"
note "kquiet harness $(sha256sum $P/harness/kquiet.py | cut -c1-16) tools $(sha256sum $P/tools/kquiet.py | cut -c1-16); load $(cut -d' ' -f1-3 /proc/loadavg)"
cd $P
step=proof
note "proof_box start"
/usr/bin/python3 box/proof_box.py --pkg $P --out $O > $O/proof.log 2>&1
rc=$?
note "proof_box rc $rc"
ok=$(/usr/bin/python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["summary"].get("ok"))' $O/proof/proof.json 2>&1)
note "proof summary.ok = $ok"
[ "$rc" = 0 ] && [ "$ok" = "True" ] || { step=proof_failed; exit 3; }
step=band
note "band_driver start (--workers 8)"
/usr/bin/python3 box/band_driver.py --pkg $P --out $O --workers 8 > $O/band.log 2>&1
rc=$?
note "band_driver rc $rc; DONE file: $(ls $O/DONE 2>/dev/null)"
step=done
exit $rc
