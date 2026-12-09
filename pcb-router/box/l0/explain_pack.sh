#!/bin/bash
# explain_pack.sh: A's request (11-15) on the L1 A/B's 0533 / 0301 humans: the humans_r2 fab_floor.json + stderr per side,
# the L1new judge-side ingest_report.json of both, and L0new's for 0301 -> outbox/explain_0533_0301.tgz (G). Copies only.
R=/root/pcbr/data/runs/box; H=abj_dev_e_l1/humans_r2; P=/root/pcbr/outbox/explain_0533_0301.tgz
[ -e $P ] && { echo "exists $P"; exit 1; }
cd $R
L=$P.list; : > $L
for s in head dev_d; do for b in '0533_headstage-adapter_headstage adapter' '0301_flatpack2-adapter_EltekFlatpack2'; do
  for f in fab_floor.json fab_floor.stderr.txt; do p="$H/$s/$b/$f"; [ -f "$p" ] && echo "$p" >> $L || echo "missing $p"; done; done; done
for b in '0533_headstage-adapter_headstage adapter' '0301_flatpack2-adapter_EltekFlatpack2'; do
  p="pw679_05a3269_L1new/judge/$b/ingest_report.json"; [ -f "$p" ] && echo "$p" >> $L || echo "missing $p"; done
b='0301_flatpack2-adapter_EltekFlatpack2'
p="pw679_fd79fd0_L0new/judge/$b/ingest_report.json"
if [ -f "$p" ]; then echo "$p" >> $L; else echo "L0new has no $p"; ls -d pw679_fd79fd0_L0new/judge 2>&1; ls "pw679_fd79fd0_L0new/boards/$b/" | grep -i report; fi
ls "$H/head/$b" "$H/dev_d/$b"
tar -czf $P -T $L; sha256sum $P; stat -c %s $P
while IFS= read -r f; do echo "$(sha256sum "$f" | cut -d' ' -f1)  $f"; done < $L
