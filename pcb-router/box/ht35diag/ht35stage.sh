#!/bin/bash
# ht35stage.sh (G): pack, for the PC, arm I's sign-off inputs on the 6 sign-off-failure boards of the HT-35 gate
# (ht35_9c73490_RI, first run), its judge dirs (no fab_floor / judge_x), RI's KiCad config copy (d9c87340) and the
# tag's python (router/py, harness). Read-only on the sets; writes only /root/pcbr/tmp/ht35_pcsign_9c73490.tgz.
set -u
R=/root/pcbr/data/runs/box
C=/root/pcbr/code/9c73490-202611151253
OUT=/root/pcbr/tmp/ht35_pcsign_9c73490.tgz
[ -e $OUT ] && { echo "exists: $OUT"; exit 1; }
B="H04_antmicro-rdimm-ddr5-tester H07_antmicro-osm-l-bmc-som H12_antmicro-stm32h7-hdmi-board H37_thunderscope-rev-5-3 H38_haasoscope-pro-adc-fpga-board H41_antmicro-oculink-10gbe-adapter"
F="board.pcbr bare.kicad_pcb bare.kicad_pro bare.kicad_prl bare.kicad_dru bare_stats.json s0_stats.json opt.routes apply.json row.json pipeline.json stages.json bench.log"
L=/root/pcbr/tmp/ht35_pcsign_list.txt
: > $L
for b in $B; do
  for f in $F; do [ -e $R/ht35_9c73490_RI/boards/$b/$f ] && echo ht35_9c73490_RI/boards/$b/$f >> $L; done
  echo ht35_9c73490_RI/judge/$b >> $L
done
echo judgecfg/ht35_9c73490_RI/config >> $L
echo judgecfg/ht35_9c73490_RI/CONFIG.txt >> $L
echo "files listed: $(wc -l < $L)"
du -shc $(sed "s|^|$R/|" $L) | tail -n 1
du -sh $C/router/py $C/harness
nice -n 19 ionice -c3 tar -czf $OUT --exclude=fab_floor --exclude=judge_x --exclude=__pycache__ \
  -C $R -T $L -C $C router/py harness
echo "tar rc $?"
ls -la $OUT; sha256sum $OUT
echo "== orig sha256"
for b in $B; do
  o=$(/root/pcbr/venv/bin/python -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["orig"])' $R/ht35_9c73490_RI/boards/$b/pipeline.json)
  echo "$b $(sha256sum "$o" | cut -c1-16) $o"
done
