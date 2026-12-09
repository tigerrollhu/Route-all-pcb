#!/bin/bash
# p5probe.sh: facts for queuing P5 and PE1's ball wall (G): L0 NEW's set.json / DONE.json / wall, the L0 tag's
# run_set.py against later tags' (per-worker judge lock and config seeding), PE1's input boards (G)
R=/root/pcbr/data/runs/box; C=/root/pcbr/code; PY=/root/pcbr/venv/bin/python
for s in pw679_fd79fd0_L0new pwm36_fd79fd0_L0new; do
  echo "== $s"
  $PY - $R/$s <<'EOF'
import json, os, sys
d = sys.argv[1]
c = json.load(open(os.path.join(d, "set.json")))
print({k: c.get(k) for k in ("created", "run_id", "workers", "threads", "timeout", "timeout_hard", "env", "pcbr", "pcbr_sha256", "code", "commit", "tag", "total", "mem_hard_gb", "mem_pw_gb", "mem_frac")})
p = os.path.join(d, "DONE.json")
if os.path.exists(p):
    print("DONE", open(p).read()[:300])
n = 0; tsum = 0.0; tmax = 0.0; mx = 0.0
for ln in open(os.path.join(d, "rows.jsonl")):
    if not ln.strip():
        continue
    r = json.loads(ln); n += 1
    t = r.get("time_s") or 0; tsum += t; tmax = max(tmax, t)
    m = r.get("peak_rss_gb") or r.get("mem_peak_gb") or 0
    mx = max(mx, m or 0)
print("rows %d time_s sum %.0f max %.0f peak mem field %.2f" % (n, tsum, tmax, mx))
print("row keys:", sorted(k for k in r.keys() if "mem" in k or "rss" in k or "time" in k or k.startswith("code")))
print("code_parts", r.get("code_parts"))
EOF
  ls -la --time-style=+%FT%TZ $R/$s/set.json $R/$s/DONE.json 2>/dev/null
done
echo "== run_set.py per tag"; for t in fd79fd0-202611142309 05a3269-202611150251 e8afcb3-202611150556; do sha256sum $C/$t/box/run_set.py | cut -c1-16; grep -c 'XDG_CONFIG_HOME' $C/$t/box/run_set.py; done
diff $C/fd79fd0-202611142309/box/run_set.py $C/05a3269-202611150251/box/run_set.py | head -60
echo "== L0 tag PACKAGE"; $PY -c "import json; p=json.load(open('$C/fd79fd0-202611142309/PACKAGE.json')); print({k: p[k] for k in p if k != 'files'}); print(len(p['files']))"
echo "== PE1 inputs"; for h in H37_thunderscope-rev-5-3 H38_haasoscope-pro-adc-fpga-board H40_antmicro-jetson-orin-baseboard; do
  f=/root/pcbr/data/runs/pair/classgap_boards_off/boards/$h/board.pcbr; echo "$h $(sha256sum $f | cut -c1-16) $(stat -c %s $f)"; done
ls /root/pcbr/data/runs/pair/classgap_boards_off | head
echo "== rustc / cargo"; ls /root/.cargo/bin 2>/dev/null | head; nproc
