#!/bin/bash
# chk5.sh: core count, load, P8 tool shas, smoke-board candidates (stages of 0344 / 0001 in L0 NEW), P6 progress (G)
echo "nproc $(nproc) cpuinfo $(grep -c ^processor /proc/cpuinfo) cgroup $(cat /sys/fs/cgroup/cpu.max 2>/dev/null)"
cat /proc/loadavg
sha256sum /root/pcbr/p8_tools/*.py /root/pcbr/tmp/p8job.sh
bash -n /root/pcbr/tmp/p8job.sh && echo SYN_OK
R=/root/pcbr/data/runs/box/pw679_fd79fd0_L0new
for b in $(ls $R/boards | grep -E '^(0344|0001|0002|0003)_'); do
  echo "== $b"; /root/pcbr/venv/bin/python - $R/boards/$b/stages.json <<'EOF'
import json, sys
s = json.load(open(sys.argv[1]))
st = s.get("stages", s)
print(sorted(st.keys()) if isinstance(st, dict) else type(st))
for k in ("S5", "S6"):
    if isinstance(st, dict) and k in st:
        print(k, json.dumps(st[k])[:300])
EOF
done
P=/root/pcbr/data/runs/box/p6via_fd79fd0
echo "p6 done $(wc -l < $P/run/done.jsonl)"; tail -2 $P/load.log
