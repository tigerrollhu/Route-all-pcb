#!/bin/bash
# l1chk2.sh: 0199 NEW arm: the raw detail / opt .routes diff gate2 -> L1, and the row's c2 / drc fields both sides (G)
R=/root/pcbr/data/runs/box; b=0199_kitspace_USB-LED-Otter
A=$R/pw679_4307add_G2new/boards/$b; B=$R/pw679_05a3269_L1new/boards/$b
for f in detail.routes opt.routes; do echo "== $f"; diff $A/$f $B/$f | cut -c1-200 | head -n 16; done
for s in $A $B; do echo "== $s"; grep -o -E '"(c2_drc_clean|drc_errors|drc_route_errors|excess_drc|all4)": [^,]*' $s/row.json | tr '\n' ' '; echo
  grep -o -E '"(drc_by_type|excess_by_type)": \{[^}]*\}' $s/row.json; done
