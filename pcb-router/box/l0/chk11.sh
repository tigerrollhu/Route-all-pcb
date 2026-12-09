#!/bin/bash
# chk11.sh <set>: the row's detail_stats (S3's attempts) and the STAT lines of every S3 route file of the board (G)
S=/root/pcbr/data/runs/box/$1
/root/pcbr/venv/bin/python - $S <<'EOF'
import json, sys
for ln in open(sys.argv[1] + "/rows.jsonl"):
    r = json.loads(ln)
    print(json.dumps(r.get("detail_stats"))[:1200])
EOF
B=$(ls -d $S/boards/* | head -1); ls -la $B | head -40
for f in $B/*.routes; do echo "== $f"; grep -h '^STAT seconds\|^STAT backstop\|^STAT iterations' $f | tr '\n' ' '; echo; done
