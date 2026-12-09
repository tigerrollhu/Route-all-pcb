#!/bin/bash
# lrprobe.sh: what leak_rows_1115 would take: the P3 and P8 sets' row files, sizes, P3 / P8 report locations (G)
R=/root/pcbr/data/runs/box
for s in pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100; do
  echo "$s: $(ls $R/$s 2>&1 | tr '\n' ' ' | cut -c1-200)"; ls -la $R/$s/rows.jsonl $R/$s/set.json 2>&1 | cut -c1-160; done
echo "== p8rungs_fd79fd0"; ls -la $R/p8rungs_fd79fd0 | head -n 30
for d in $(ls -d $R/p8rungs_fd79fd0/*/ 2>/dev/null | head -n 8); do echo "$d: $(ls $d | head -n 6 | tr '\n' ' ') ... $(ls $d | wc -l) entries; $(du -sh $d | cut -f1)"; done
find $R/p8rungs_fd79fd0 -maxdepth 3 -name '*.jsonl' | head -n 20 | while read f; do echo "$(stat -c %s $f) $f"; done
echo "== p3"; ls -la $R/p3_fd79fd0 | head -n 20
du -sh $R/p8rungs_fd79fd0 $R/p3_fd79fd0 2>/dev/null
