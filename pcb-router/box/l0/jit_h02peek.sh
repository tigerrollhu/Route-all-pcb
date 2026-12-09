#!/bin/bash
# jit_h02peek.sh <suffix>: the H02 row of a jitter run: rc / errors / stage seconds per run, the log, the kept files (G)
J=/root/pcbr/data/runs/box/jit_e8afcb3-202611150556$1
cat $J/logs/h02.log
/root/pcbr/venv/bin/python -I - $J/rows_h02.jsonl <<'EOF'
import json, sys
for ln in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(ln)
    print("keys", sorted(r))
    for arm in ("base", "fix"):
        for k, x in enumerate(r.get(arm, {}).get("runs", [])):
            short = {kk: (vv if not isinstance(vv, (dict, list)) or len(json.dumps(vv)) < 400 else json.dumps(vv)[:400]) for kk, vv in x.items()}
            print(arm, k, json.dumps(short)[:1500])
EOF
ls -la $J/h02_keep
