#!/bin/bash
# p1_l0.sh <tag>: the formal P1 gate at L0's router commit (coordinator 11-14), then L0's arms if it passes.
# P1: leak_test pipeline suite on the 21 PW sample boards (lk_pw2.sh, 3 workers per arm, 900 s), default all arms
# (PCBR_S3_ADAPT=0) must be identical on every board of every arm with `same` identical; HUMAN_REF=1 must fail.
. /root/pcbr/env.sh
T=$1; s7=${T%%-*}; L=/root/pcbr/data/leak; G=/root/pcbr/data/runs/box/P1_GATE_$s7.txt
for x in lf_$s7 href_$s7; do [ -e $L/$x ] && { echo "exists $x"; exit 1; }; done
bash /root/pcbr/tmp/lk_pw2.sh $T lf_$s7 a,same,del,shift,vias,wl,width,inner,drc,fill,r1,r2,r3,r4,r5,r6,r7,r8,r10 PCBR_S3_ADAPT=0 &
bash /root/pcbr/tmp/lk_pw2.sh $T href_$s7 a,same,shift,vias,r1,r2,r3,r6,r7,r8,r10 PCBR_S3_ADAPT=0 PCBR_HUMAN_REF=1 &
wait
python3 - $L/lf_$s7/LEAK_lf_$s7/LEAK_REPORT.md $L/href_$s7/LEAK_href_$s7/LEAK_REPORT.md $G <<'EOF'
import re, sys
lf, hr, out = (open(p, encoding="utf-8").read() for p in sys.argv[1:3]) if False else (open(sys.argv[1], encoding="utf-8").read(), open(sys.argv[2], encoding="utf-8").read(), sys.argv[3])
def per_arm(t):
    m = re.search(r"^Identical per arm \(of the boards run\): (.*)$", t, re.M)
    return {a: (int(x), int(y)) for a, x, y in re.findall(r"(\w+) (\d+)/(\d+)", m.group(1))} if m else {}
L, H = per_arm(lf), per_arm(hr)
lf_ok = bool(L) and all(x == y and y > 0 for x, y in L.values()) and "identical on every board" in lf
hr_same = H.get("same", (0, 1))[0] == H.get("same", (0, 1))[1] and "identical on every board" in hr
hr_fail = any(x < y for a, (x, y) in H.items() if a != "same")
ok = lf_ok and hr_same and hr_fail
txt = "P1 gate: %s\n default: %s\n HUMAN_REF=1: %s\n default n/n on every arm: %s; HUMAN_REF=1 control same identical: %s; HUMAN_REF=1 detects (some arm differs): %s\n" % (
    "PASS" if ok else "FAIL", L, H, lf_ok, hr_same, hr_fail)
open(out, "w").write(txt); print(txt)
sys.exit(0 if ok else 1)
EOF
if [ $? = 0 ]; then
  echo "$(date -u +%FT%TZ) P1 passed; starting L0 arms" >> $G
  bash /root/pcbr/tmp/l0_start.sh $T
else
  echo "$(date -u +%FT%TZ) P1 FAILED; L0 not started" >> $G
fi