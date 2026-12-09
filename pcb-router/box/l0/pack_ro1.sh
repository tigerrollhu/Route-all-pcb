#!/bin/bash
# pack_ro1.sh: gate2's GATE files + ENV, P3's report dir (P3_REPORT.md / .json, ENV, load.log), T4's dir, L1's ENV ->
# outbox/readouts_1115a.tgz (G)
R=/root/pcbr/data/runs/box
tar -czf /root/pcbr/outbox/readouts_1115a.tgz -C $R gate2_4307add p3_fd79fd0 t4_d1_d1baf90 l1_05a3269/ENV.txt 2>&1 | tail -n 3
sha256sum /root/pcbr/outbox/readouts_1115a.tgz; stat -c %s /root/pcbr/outbox/readouts_1115a.tgz
ls -la $R/p3_fd79fd0 | head -20
date -u +%FT%TZ; tail -n 3 $R/l1_05a3269/ENV.txt; pgrep -af 'run_set.py run' | grep -o 'root [^ ]*' | sed 's#.*/##'
