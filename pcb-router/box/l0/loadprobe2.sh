#!/bin/bash
# loadprobe2.sh: what the box's processes are doing (state and stage per board process) and the finish rate per set
# over the last 30 and 60 min from each set's ledger, with the ETA at that rate (G; coordinator 11-15 load question)
R=/root/pcbr/data/runs/box
echo "now $(date -u +%FT%TZ)"
echo "== processes by kind and state (top 25)"
ps -eo stat=,args= | awk '{s=substr($1,1,1); $1=""; a=$0; sub(/^ +/, "", a); n=split(a, w, " "); k=w[1]; if (k ~ /python/ && n > 1) k=k " " w[2]; if (k ~ /pcbr$/ && n > 1) k=k " " w[2]; if (k ~ /kicad-cli/ && n > 3) k=k " " w[2] " " w[3]; c[s " " k]++} END {for (x in c) print c[x], x}' | sort -rn | head -n 25
echo "== board processes with a work dir under a set (one line per set and stage)"
ps -eo pid=,stat=,etimes=,args= | grep -E '/runs/box/[^/ ]+/boards/' | grep -v grep | \
  sed -E 's#.*(/runs/box/[^/ ]+)/boards/([^/ ]+).*#\1 \2#' | awk '{c[$1]++} END {for (x in c) print c[x], x}' | sort
echo "== lock waiters (flock / lockf in wchan)"
ps -eo pid=,wchan:32=,args= | awk '$2 ~ /flock|lock|futex/ && $0 ~ /pipeline|kboard|ingest|evaluate|kicad/ {print $1, $2, substr($0, index($0,$3), 160)}' | head -n 20
L=$PCBR_DATA/runs/.kicad_lock_D; [ -n "$PCBR_DATA" ] || L=/root/pcbr/data/runs/.kicad_lock_D
echo "== the runners' judge lock $L (bench._kicad_lock: PCBR_KICAD_LOCK of the run_set driver, unset there): open by"
for p in $(pgrep -f 'run_set.py run'); do
  n=$(ls -l /proc/$p/fd 2>/dev/null | grep -c kicad_lock_D); echo "  driver $p $(ps -o args= -p $p | grep -o 'runs/box/[^ ]*' | head -n 1): $n open fds on the lock"
done
grep -c . /proc/locks | sed 's/^/  \/proc\/locks entries: /'
/root/pcbr/venv/bin/python -I - $R $(ls -d $R/pw679_4307add_G2* $R/pw679_fd79fd0_P3* 2>/dev/null) <<'EOF'
import json, os, sys, datetime as dt
now = dt.datetime.now(dt.timezone.utc)
for d in sys.argv[2:]:
    p = os.path.join(d, "box_meta.jsonl")
    if not os.path.exists(p):
        print(os.path.basename(d), "no box_meta.jsonl"); continue
    ts = []
    for ln in open(p, encoding="utf-8"):
        try:
            m = json.loads(ln)
            t0 = m["t_start"]
            t0 = (dt.datetime.fromtimestamp(float(t0), dt.timezone.utc) if isinstance(t0, (int, float))
                  else dt.datetime.fromisoformat(str(t0).replace("Z", "+00:00")))
            ts.append(t0 + dt.timedelta(seconds=float(m["wall_s"])))
        except Exception:
            pass
    n = sum(1 for ln in open(os.path.join(d, "rows.jsonl"), encoding="utf-8") if ln.strip())
    r30 = sum(1 for x in ts if (now - x).total_seconds() <= 1800) / 30.0
    r60 = sum(1 for x in ts if (now - x).total_seconds() <= 3600) / 60.0
    left = 679 - n
    eta = (now + dt.timedelta(minutes=left / r60)).strftime("%H:%MZ") if r60 else "-"
    eta30 = (now + dt.timedelta(minutes=left / r30)).strftime("%H:%MZ") if r30 else "-"
    print("%s: rows %d, left %d; rate %.2f/min (30 min), %.2f/min (60 min); ETA %s (30-min rate) / %s (60-min rate)"
          % (os.path.basename(d), n, left, r30, r60, eta30, eta))
EOF
