#!/bin/bash
# m5kpcb.sh: what the pair-close light pack left out (KiCad board files of the judged copies), count and size (G)
O=/root/pcbr/data/runs/box/m5close_825e58a
for e in kicad_pcb kicad_pro kicad_prl kicad_sch; do
  echo "$e: $(find $O -name "*.$e" | wc -l) files, $(find $O -name "*.$e" -print0 | du -ch --files0-from=- 2>/dev/null | tail -n 1 | cut -f1)"; done
find $O -name '*.kicad_pcb' | head -n 3
du -sh $O
