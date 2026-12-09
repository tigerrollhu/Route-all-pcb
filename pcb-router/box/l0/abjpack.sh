#!/bin/bash
# abjpack.sh: the L1 A/B's light files -> outbox/abj_dev_e_l1_light.tgz: top-level md / json / txt / logs, humans/ and
# humans_r2/ summaries + humans.jsonl, the smoke record, and per tree (head, dev_e) and set: TABLE.md, CENSUS.md,
# DONE.json, RUN.json, rows.jsonl, runs.jsonl (G)
R=/root/pcbr/data/runs/box; O=/root/pcbr/outbox/abj_dev_e_l1_light.tgz
[ -e $O ] && { echo "exists $O"; exit 1; }
cd $R
L=$(ls abj_dev_e_l1/*.md abj_dev_e_l1/*.json abj_dev_e_l1/*.txt abj_dev_e_l1/*.log)
L="$L abj_dev_e_l1/humans/HUMANS.md abj_dev_e_l1/humans/HUMANS.json abj_dev_e_l1/humans/humans.jsonl"
L="$L abj_dev_e_l1/humans_r2/HUMANS.md abj_dev_e_l1/humans_r2/HUMANS.json abj_dev_e_l1/humans_r2/humans.jsonl"
L="$L $(ls abj_dev_e_l1/humans_r2_smoke/*.json abj_dev_e_l1/humans_r2_smoke/stdout.txt)"
for t in head dev_e; do for s in pw679_05a3269_L1new pw679_05a3269_L1newn pwm36_05a3269_L1new pwm36_05a3269_L1newn; do
  for f in TABLE.md CENSUS.md DONE.json RUN.json rows.jsonl runs.jsonl; do [ -f abj_dev_e_l1/$t/$s/$f ] && L="$L abj_dev_e_l1/$t/$s/$f"; done; done; done
tar -czf $O $L; sha256sum $O; stat -c %s $O; echo "$L" | wc -w
