#!/bin/bash
# r0199pack.sh: 0199's routes for the L1 checker (coordinator 11-15): per set gate2 / L1 x PW-679 NEW / NEW-N,
# boards/<id>/{detail.routes, opt.routes, apply.json (the track list signoff applied: row kept 0, kept_gen base),
# out.kicad_pcb (the signed-off board)} -> outbox/routes_0199.tgz; compare lines (raw, and without SOURCE / seconds
# STAT lines). Also why M6_JUDGE.md is missing (m6_netp1_r2.out tail) (G)
R=/root/pcbr/data/runs/box; b=0199_kitspace_USB-LED-Otter; P=/root/pcbr/outbox/routes_0199.tgz
echo "== m6_netp1_r2.out"; tail -n 12 $R/m6_netp1_r2.out | cut -c1-300; ls $R/m6_netp1_ja_r2/H01 $R/m6_netp1_ja_r2/H01/judge 2>&1 | head -n 12
[ -e $P ] && { echo "exists $P"; exit 1; }
cd $R; L=$P.list; : > $L
for s in pw679_4307add_G2new pw679_05a3269_L1new pw679_4307add_G2newn pw679_05a3269_L1newn; do
  for f in detail.routes opt.routes apply.json out.kicad_pcb; do p="$s/boards/$b/$f"; [ -f "$p" ] && echo "$p" >> $L || echo "missing $p"; done; done
tar -czf $P -T $L; sha256sum $P; stat -c %s $P
while IFS= read -r f; do echo "$(sha256sum "$f" | cut -d' ' -f1)  $(stat -c %s "$f")  $f"; done < $L
for a in new newn; do for f in detail.routes opt.routes apply.json out.kicad_pcb; do
  A=pw679_4307add_G2$a/boards/$b/$f; B=pw679_05a3269_L1$a/boards/$b/$f
  raw=$(cmp -s $A $B && echo same || echo DIFF)
  flt=$(diff -q <(grep -v -E '^SOURCE|^STAT (log7 )?seconds' $A) <(grep -v -E '^SOURCE|^STAT (log7 )?seconds' $B) > /dev/null && echo same || echo DIFF)
  echo "$a $f raw $raw, without SOURCE / seconds STAT lines $flt"; done; done
