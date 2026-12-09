#!/bin/bash
# projdiff.sh (G): read-only; sha256 of every sign-off input next to bare.kicad_pcb, RI vs RIfl vs RM, 6 boards
R=/root/pcbr/data/runs/box/ht35_9c73490_
for b in H04_antmicro-rdimm-ddr5-tester H37_thunderscope-rev-5-3 H41_antmicro-oculink-10gbe-adapter H07_antmicro-osm-l-bmc-som H12_antmicro-stm32h7-hdmi-board H38_haasoscope-pro-adc-fpga-board; do
  for f in bare.kicad_pcb bare.kicad_pro bare.kicad_prl bare.kicad_dru apply.json; do
    l="${b:0:3} $f"
    for s in RI RIfl RM; do
      p=$R$s/boards/$b/$f
      if [ -e $p ]; then l="$l | $s $(sha256sum $p | cut -c1-10) $(stat -c %s $p)"; else l="$l | $s -"; fi
    done
    echo "$l"
  done
done
