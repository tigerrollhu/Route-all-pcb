#!/bin/bash
# h15pull.sh (G, 11-16): read-only pack of the HT-35 gate's four H15 work dirs (ROLES_HT35_FABLE.md 1.2 item 1:
# pipeline.json, stages.json, row.json, bench.log, board.pcbr, detail.routes, opt.routes, s0_stats.json; RI's holds
# fewer) and the four sets' rows.jsonl / set.json, so the H15X checker can compare B-I with RIfl's stored opt.routes
R=/root/pcbr/data/runs/box; X=/root/pcbr/outbox/ht35_h15_files.tgz; H=H15_olimex-imx8mp-som-rev-b
[ -e $X ] && { echo "exists $X"; exit 1; }
L=""
for s in RM RMfl RIfl RI; do
  for f in pipeline.json stages.json row.json bench.log board.pcbr detail.routes opt.routes s0_stats.json; do
    [ -e $R/ht35_9c73490_$s/boards/$H/$f ] && L="$L ht35_9c73490_$s/boards/$H/$f"
  done
  L="$L ht35_9c73490_$s/rows.jsonl ht35_9c73490_$s/set.json"
done
tar -czf $X -C $R $L || exit 1
sha256sum $X; ls -l $X; tar -tzf $X | wc -l
