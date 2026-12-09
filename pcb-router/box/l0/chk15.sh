#!/bin/bash
# chk15.sh: memory before P3 beside the gate (coordinator 11-15: projected peak under ~70 % of box RAM): box RAM, the
# cgroup limit and use now, and the per-board peaks (box_meta.jsonl peak_gb, PSS of the board's process tree) of L0's
# NEW / OLD / NEW-N sets, with the largest sums at the projected concurrency (G)
R=/root/pcbr/data/runs/box
date -u +%FT%TZ; cat /proc/loadavg
grep -E 'MemTotal|MemAvailable|SwapTotal' /proc/meminfo
for f in memory.max memory.current memory.peak memory.swap.max; do echo "cgroup $f $(cat /sys/fs/cgroup/$f 2>/dev/null)"; done
echo "running pipeline.py: $(pgrep -fc 'router/py/pipeline.py')"
/root/pcbr/venv/bin/python - $R <<'EOF'
import json, os, sys, statistics as st
R = sys.argv[1]
def peaks(s):
    p = os.path.join(R, s, "box_meta.jsonl")
    out = []
    if os.path.exists(p):
        for ln in open(p):
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if d.get("peak_gb") is not None:
                out.append((float(d["peak_gb"]), d.get("id") or d.get("board"), d.get("wall_s") or d.get("wall")))
    return out
for s in ("pw679_fd79fd0_L0new", "pw679_fd79fd0_L0old", "pw679_fd79fd0_L0newn", "pwm36_fd79fd0_L0new", "pw679_4307add_G2new"):
    v = sorted(peaks(s), reverse=True)
    if not v:
        print(s, "no box_meta peaks"); continue
    g = [x[0] for x in v]
    print("%s n=%d mean=%.2f median=%.2f p90=%.2f max=%.2f (%s) top8=%.1f top24=%.1f top44=%.1f top68=%.1f" % (
        s, len(g), st.mean(g), st.median(g), g[int(0.1 * len(g))], g[0], v[0][1], sum(g[:8]), sum(g[:24]), sum(g[:44]), sum(g[:68])))
    print("  top 12:", [(round(x[0], 2), str(x[1])[:4]) for x in v[:12]])
EOF
ps -eo rss,args | grep -v grep | grep -E 'pipeline.py|pcbr |kicad|run_set' | awk '{s+=$1} END {printf "RSS of pipeline/pcbr/kicad/run_set processes now: %.1f GB\n", s/1048576}'
