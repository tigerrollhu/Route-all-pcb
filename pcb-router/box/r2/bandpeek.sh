#!/bin/bash
# bandpeek.sh (G): read-only; R2 band progress (rows done, job plan if the driver logged it, times), load and memory
O=/root/pcbr/data/runs/box/r2band_db89d628_res3
date -u +%FT%TZ
echo "load $(cut -d' ' -f1-3 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB"
echo "results rows $(grep -c . $O/results.jsonl)"
grep -v '^{' $O/band.log | head -n 12 | cut -c1-300
/root/pcbr/venv/bin/python -I - $O <<'EOF'
import json, sys, collections
O = sys.argv[1]
rows = [json.loads(l) for l in open(O + "/results.jsonl") if l.strip()]
t = sum(float(r.get("time_s") or 0) for r in rows)
arms = collections.Counter(r.get("arm") for r in rows)
err = sum(1 for r in rows if r.get("error"))
print("rows", len(rows), "errors", err, "sum time_s %.0f" % t, "mean %.1f" % (t / max(1, len(rows))), "arms", dict(arms))
try:
    e = json.load(open(O + "/env.json"))
    print("env.json keys", sorted(e)[:30])
    for k in ("jobs", "n_jobs", "total_jobs", "plan", "workers", "boards"):
        if k in e:
            print(k, json.dumps(e[k])[:300])
except Exception as x:
    print("env.json", repr(x))
EOF
