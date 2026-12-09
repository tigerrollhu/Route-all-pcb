"""fakequiet.py (Q2 driver fixtures): a stand-in for the rule 6 quiet check (q2quiet.ps1), so that the fixtures do not
depend on how busy the PC is. It reads <state>/quiet.json: {"fail_first": n} fails the first n checks of the test,
{"always_fail": true} fails every one. Exit 0 = quiet, 1 = not quiet; one line of output, as the real check prints.
Arguments after the state dir (the driver's own pids, <DRIVER_PIDS>) are logged to <state>/quiet_args.jsonl (P2
check P19).
With --sample it stands for q2quiet.ps1 -Sample (P2 check P5): one JSON line of raw counters, System's (pid 4) and
Idle's (pid 0) processor time and the timestamp in 100 ns, and the logical processors: t the clock, System t / 4,
Idle 6 t, 8 processors (Part 7: by the clock, not a counter): between two samples System used 0.25 cores and the
machine 2.

  python -I fakequiet.py <state dir> [<driver pids>]
  python -I fakequiet.py --sample <state dir>
"""
import json
import os
import sys
import time

if sys.argv[1] == "--sample":
    # Part 7: the counters follow the clock (t in 100 ns; System a quarter of it, Idle six times it), so that samples
    # several runs take at once (the parallel driver) still give 0.25 and 2.0 between any two of them
    t = int(time.time() * 10 ** 7)
    print(json.dumps({"t_100ns": t, "system_100ns": t // 4, "idle_100ns": t * 6, "ncpu": 8}))
    sys.exit(0)
st = sys.argv[1]
if sys.argv[2:]:
    with open(os.path.join(st, "quiet_args.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[2:]) + "\n")
cfg = {}
p = os.path.join(st, "quiet.json")
if os.path.exists(p):
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
nf = os.path.join(st, "quiet_n.txt")
n = 1 + (int(open(nf).read()) if os.path.exists(nf) else 0)
with open(nf, "w") as f:
    f.write(str(n))
ok = not cfg.get("always_fail") and n > int(cfg.get("fail_first", 0))
print("fakequiet check %d: System(pid 4)_cores=0.5 foreign_sum_cores=%s max_single=%s -> %s"
      % (n, "0.2" if ok else "3.0", "0.1" if ok else "2.5", "PASS" if ok else "FAIL"))
sys.exit(0 if ok else 1)
