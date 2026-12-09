#!/bin/bash
# abj_viatest.sh [dev tree] [out dir]: the router-contract test of A's judge package on the box (coordinator 11-15), on
# H38 (the board of A's PC run, runs\viatest_H38_out), with the dev tree (default /root/pcbr/abj/dev, the 1115c one;
# /root/pcbr/abj/dev_d for 1115d), as A's run_viatest.ps1: judge S0 (ingest.py ref)
# on the board, lk_viatest.py's four copies, fab_floor.py --no-drc on each, then lk_viatest_rows.py (the verdict half).
# One KiCad process at a time. Expected: vA fails as router contract with C2 passing, vB passes, vC fails (G)
. /root/pcbr/env.sh
D=${1:-/root/pcbr/abj/dev}; KPY=/usr/bin/python3; W=${2:-$PCBR_DATA/runs/box/abj_viatest_H38}; ID=H38_haasoscope-pro-adc-fpga-board
PCB=$(ls $PCBR_DATA/boards/hardtier_k9/38_haasoscope-pro-adc-fpga-board/ref_refill.kicad_pcb 2>/dev/null || ls $PCBR_DATA/e0check_item2_pkg/inputs/orig/$ID/ref_refill.kicad_pcb)
[ -e $W ] && { echo "exists $W"; exit 1; }; mkdir -p $W
unset PYTHONHOME PYTHONPATH VIRTUAL_ENV PCBR_BGA_MINVIA PCBR_HUMAN_REF PCBR_VIP PCBR_ROLES PCBR_ROLE_HUMAN
export OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
{ echo "pcb $PCB"; sha256sum $PCB | cut -c1-64; echo "(E0 package orig H38: 8493c736a8f3a43f...)"; sha256sum $D/tools/fab_floor.py $D/router/py/bench.py $D/router/py/ingest.py $D/results/S0_LAND/scripts/lk_viatest*.py | cut -c1-16,65-; } > $W/ENV.txt
E=$W/err.txt
$KPY -B $D/router/py/ingest.py ref $PCB $W/judge --id $ID 2>> $E > /dev/null; echo "ref rc $?" | tee -a $W/ENV.txt
$KPY -B $D/results/S0_LAND/scripts/lk_viatest.py $D $W/judge/ingest_report.json $PCB $W/cases 2>> $E > $W/viatest_stdout.txt; echo "viatest rc $?" | tee -a $W/ENV.txt
for c in base vA vB vC; do
  $KPY -B $D/tools/fab_floor.py $W/cases/$c.kicad_pcb $W/cases/$c.fab.json --report $W/judge/ingest_report.json --workdir $W/fw --no-drc 2>> $E > /dev/null
  echo "fab $c rc $?" | tee -a $W/ENV.txt
done
/root/pcbr/venv/bin/python -I $D/results/S0_LAND/scripts/lk_viatest_rows.py $D $W/cases > $W/verdicts.txt 2>&1; echo "rows rc $?" | tee -a $W/ENV.txt
cat $W/verdicts.txt
/root/pcbr/venv/bin/python -c 'import json,sys; c=json.load(open(sys.argv[1])); print({k: c[k] for k in ("net", "class", "outside_point", "bga_centre", "normalized_vias")}); print(c["cases"])' $W/cases/cases.json
