#!/bin/bash
# outdiff.sh: how gate2's out.kicad_pcb differs from L0's on a few boards (lines that differ, first ones shown) (G)
R=/root/pcbr/data/runs/box
for b in 0003_kitspace_grove_adaptor 0199_$(ls $R/pw679_fd79fd0_L0new/boards | grep '^0199' | cut -d_ -f2-) ; do
  for a in new old; do
    A=$R/pw679_fd79fd0_L0$a/boards/$b/out.kicad_pcb; B=$R/pw679_4307add_G2$a/boards/$b/out.kicad_pcb
    [ -f $A ] || continue
    echo "== $b $a: lines $(wc -l < $A) / $(wc -l < $B); differing lines $(diff $A $B | grep -c '^[<>]')"
    diff $A $B | head -n 8 | cut -c1-200
  done
done
b=$(ls $R/pwm36_fd79fd0_L0new/boards | head -n 1)
echo "== pwm $b: differing lines $(diff $R/pwm36_fd79fd0_L0new/boards/$b/out.kicad_pcb $R/pwm36_4307add_G2new/boards/$b/out.kicad_pcb | grep -c '^[<>]')"
diff $R/pwm36_fd79fd0_L0new/boards/$b/out.kicad_pcb $R/pwm36_4307add_G2new/boards/$b/out.kicad_pcb | grep '^[<>]' | sed 's/[0-9.-]\+/N/g' | sort | uniq -c | sort -rn | head -n 8 | cut -c1-200
