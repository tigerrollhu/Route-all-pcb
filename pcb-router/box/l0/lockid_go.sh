#!/bin/bash
# lockid_go.sh [out name]: the judge-lock identity test (coordinator 11-15; light, beside the gate): box/lockid.py on 30 boards of
# L0's NEW sets (20 PW-679 with 0199, 0589, 0021 and the other marked boards, 10 PW-M) with L0's own code tree
# (fd79fd0-202611142309: router fd79fd0, judge 7c86795, whose harness/ and tools/ judge code is a8d2baa's: ENV.txt
# shows the diff against /root/pcbr/abj/head's judge files), 5 judges at once, each its own lock and a byte copy of the
# box's KiCad config; 3 of them again under the shared lock (control). Out $R/lockid_L0new/ (LOCKID.md, CONFIG.txt);
# marker $R/LOCKID_DONE (G)
. /root/pcbr/env.sh
R=$PCBR_DATA/runs/box; O=$R/${1:-lockid_L0new}; C=/root/pcbr/code/fd79fd0-202611142309; PY=/root/pcbr/venv/bin/python
G=/root/pcbr/tmp; PW=$R/pw679_fd79fd0_L0new; PM=$R/pwm36_fd79fd0_L0new
trap 'echo "rc=$? t=$(date -u +%FT%TZ)" > $R/LOCKID_DONE' EXIT
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
$PY -I - $PW $PM $O <<'EOF'
import json, os, sys
pw, pm, out = sys.argv[1:4]
def rows(d):
    r = []
    for ln in open(os.path.join(d, "rows.jsonl"), encoding="utf-8"):
        if ln.strip():
            r.append(json.loads(ln))
    return r
def ok(d, r):
    return not r.get("crash") and os.path.exists(os.path.join(d, "boards", r["id"], "out.kicad_pcb"))
P = [r for r in rows(pw) if ok(pw, r)]
M = [r for r in rows(pm) if ok(pm, r)]
marked = ["0199", "0589", "0021", "0170", "0206", "0301", "0420", "0533", "0677", "0678"]
pick = [r["id"] for m in marked for r in P if r["id"].startswith(m + "_")][:10]
rest = [r["id"] for r in P if r["id"] not in pick]
step = max(1, len(rest) // 10)
pick += rest[::step][:20 - len(pick)]
mp = [r["id"] for r in M][::max(1, len(M) // 10)][:10]
with open(os.path.join(out, "ids.txt"), "w") as f:
    f.write("".join("%s %s\n" % (os.path.basename(pw), i) for i in pick) + "".join("%s %s\n" % (os.path.basename(pm), i) for i in mp))
# control: three boards whose judge_x scratch differed in the first run (0589: side S0 hash; 0677 PW-679 and 0678
# PW-M: the DRC item named in an unconnected pair), so the shared lock shows whether those differences are its own too
ctl = [(os.path.basename(pw), next(i for i in pick if i.startswith("0589_"))), (os.path.basename(pw), next(i for i in pick if i.startswith("0677_"))),
       (os.path.basename(pm), next(i for i in mp if i.startswith("0678_")))]
with open(os.path.join(out, "shared.txt"), "w") as f:
    f.write("".join("%s %s\n" % c for c in ctl))
print("PW-679 rows with a board %d, picked %d (marked found %d); PW-M %d, picked %d" % (len(P), len(pick), len([i for i in pick if i[:4] in marked]), len(M), len(mp)))
EOF
{ echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg); code $C ($(grep -o '"judge_git": *"[0-9a-f]*"' $C/PACKAGE.json))"
  echo "== judge files: L0's tree vs /root/pcbr/abj/head (router 05a3269 + judge a8d2baa)"
  for f in harness/evaluate.py harness/kicad_env.py tools/fab_floor.py router/py/bench.py; do
    echo "$f: $(sha256sum $C/$f | cut -c1-16) vs $(sha256sum /root/pcbr/abj/head/$f | cut -c1-16)"
    cmp -s $C/$f /root/pcbr/abj/head/$f || diff $C/$f /root/pcbr/abj/head/$f | head -n 12; done
  echo "== ids"; cat $O/ids.txt; echo "== shared (control)"; cat $O/shared.txt
  echo "lockid.py $(sha256sum $G/lockid.py | cut -c1-16)"; } > $O/ENV.txt 2>&1
nice -n 5 $PY $G/lockid.py run $O --code $C --sets $PW $PM --ids $O/ids.txt --shared $O/shared.txt --jobs 5 > $O/run.log 2>&1
echo "end $(date -u +%FT%TZ) rc=$? load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
exit 0
