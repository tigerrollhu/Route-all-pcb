#!/bin/bash
# pack_small.sh: (1) the landing test's read-outs (roles_441f46c: *.json / *.md / *.txt, ENV, rc), (2) A's extra boards
# from L0's sets (out.kicad_pcb + judge/<id>/fab_floor/*: 0199 in L0new / L0newn / L0old, 0589 in L0new) (G)
R=/root/pcbr/data/runs/box; L=/root/pcbr/data/land/roles_441f46c; G=/root/pcbr/tmp/small; rm -rf $G; mkdir -p $G/land $G/extra
cp -a $L/*.json $L/*.md $L/*.txt $G/land/
for x in pw679_fd79fd0_L0new:0199 pw679_fd79fd0_L0newn:0199 pw679_fd79fd0_L0old:0199 pw679_fd79fd0_L0new:0589; do
  s=${x%%:*}; b=$(ls -d $R/$s/boards/${x##*:}_* | head -1); id=$(basename $b); d=$G/extra/$s/$id; mkdir -p $d
  cp -a $b/out.kicad_pcb $d/; [ -d $R/$s/judge/$id/fab_floor ] && cp -a $R/$s/judge/$id/fab_floor $d/
done
(cd $G/extra && find . -type f | sort | xargs sha256sum > MANIFEST.txt)
cd /root/pcbr/tmp && tar -cJf small.tar.xz -C $G land extra && sha256sum small.tar.xz && ls -la small.tar.xz && cat $G/extra/MANIFEST.txt
