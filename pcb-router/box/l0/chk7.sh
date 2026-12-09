#!/bin/bash
# chk7.sh: P6 via run state: DONE.json, done.jsonl ids vs the list, driver log tail, processes (G)
P=/root/pcbr/data/runs/box/p6via_fd79fd0
cat $P/run/DONE.json; echo
tail -5 $P/run_driver.log
/root/pcbr/venv/bin/python - $P <<'EOF'
import json, os, sys
P = sys.argv[1]
ids = [x.strip() for x in open(os.path.join(P, "list", "via_fail_ids.txt")) if x.strip()]
done = [json.loads(l) for l in open(os.path.join(P, "run", "done.jsonl")) if l.strip()]
d = {}
for r in done:
    d[r["id"]] = r
print("list", len(ids), "done lines", len(done), "unique", len(d), "missing", [i[:4] for i in ids if i not in d])
print("rc != 0 / timed out:", [(k[:4], v.get("rc"), v.get("timed_out")) for k, v in d.items() if v.get("rc") != 0 or v.get("timed_out")])
for a in ("id", "ctrl", "move"):
    n = sum(1 for l in open(os.path.join(P, "run", a, "rows.jsonl")) if l.strip())
    print(a, "rows", n)
print("one/", len(os.listdir(os.path.join(P, "run", "one"))))
EOF
pgrep -af 'p6_via.py' | cut -c1-120; tail -3 $P/ENV.txt; cat $P/load.log
