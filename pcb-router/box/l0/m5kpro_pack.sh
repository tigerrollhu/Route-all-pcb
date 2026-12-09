#!/bin/bash
# m5kpro_pack.sh: the files the pair-close light pack left out, the judged copies' KiCad project files (*.kicad_pro,
# *.kicad_prl), for the independent check of the KiCad verdict -> outbox/m5close_825e58a_kpro.tgz (G)
R=/root/pcbr/data/runs/box; P=/root/pcbr/outbox/m5close_825e58a_kpro.tgz
[ -e $P ] && { echo "exists $P"; exit 1; }
(cd $R && find m5close_825e58a -type f \( -name '*.kicad_pro' -o -name '*.kicad_prl' \) | sort > /root/pcbr/tmp/m5kpro.list)
echo "$(grep -c . /root/pcbr/tmp/m5kpro.list) files"; head -n 3 /root/pcbr/tmp/m5kpro.list
tar -czf $P -C $R -T /root/pcbr/tmp/m5kpro.list && sha256sum $P && stat -c %s $P
