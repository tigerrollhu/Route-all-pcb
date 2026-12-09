#!/bin/bash
# e1h37.sh <tag>: REVIEW_BACKSTOP E1 (section 5; coordinator queue): one H37 run on the box at the step-2 exe, alone,
# one worker x 4 threads, PCBR_BACKSTOP=10 (S3's wall backstop and pipeline's S3 kill off in effect), otherwise the
# default env (PCBR_S3_ADAPT=0 and PCBR_A16=0 set explicitly, both their defaults). Read-out: S3's STAT seconds /
# seconds_work (detail.routes); above 3.2 H37 depends on step 3. Set e1h37_<s7>; marker $R/E1H37_<s7>_DONE.
. /root/pcbr/env.sh
T=$1; L=${2:-}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python
[ -f $C/BUILD.done ] || { echo "tag $T not built"; exit 1; }
S=e1h37_$s7$L; [ -e $R/$S ] && { echo "exists $S"; exit 1; }   # [label]: a repeat gets its own set (e.g. _r2)
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA
Q=/root/pcbr/tmp/q_h37_$s7.json
$PY - $C $Q <<'EOF'
import json, os, sys
code, out = sys.argv[1], sys.argv[2]
q = []
for n in ("q2_hard10.json", "q4_hard_rest.json"):
    q += [x for x in json.load(open(os.path.join(code, "baseline", n))) if x["id"].startswith("H37_")]
assert len(q) == 1, q
json.dump(q, open(out, "w"), indent=1)
print(q[0]["id"])
EOF
echo "tag=$T set=$S start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) running: $(pgrep -fc 'p8_rungs.py one') p8 boards, $(pgrep -fc 'run_set.py run') run_set" > /root/pcbr/tmp/E1H37_$s7$L.env
bash $X use $T || exit 1
bash $X start $S $Q 1 4 --timeout 5400 --timeout-hard 7200 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --env PCBR_BACKSTOP=10
n=0; while [ ! -s $R/$S/DONE.json ]; do sleep 20; n=$((n + 1)); [ $((n % 3)) = 0 ] && echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $R/$S/load_samples.txt; done
b=$(ls $R/$S/boards | head -1)
{ cat /root/pcbr/tmp/E1H37_$s7$L.env; echo "done=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)"; cat $R/$S/load_samples.txt; grep -E '^STAT (seconds|seconds_work|seconds_est|seconds_excess|backstop|batched|chk_seg_calls|chk_via_calls|iterations|open) ' $R/$S/boards/$b/detail.routes; } > $R/$S/E1_READOUT.txt
$PY - $R/$S/boards/$b/detail.routes >> $R/$S/E1_READOUT.txt <<'EOF'
import sys
st = {}
for ln in open(sys.argv[1], encoding="ascii", errors="replace"):
    t = ln.split()
    if len(t) >= 3 and t[0] == "STAT":
        st[t[1]] = t[2]
s, w = float(st.get("seconds", "nan")), float(st.get("seconds_work", "nan"))
print("S3 wall / work = %.3f / %.3f = %.3f; above 3.2: %s" % (s, w, s / w, s / w > 3.2))
EOF
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/E1H37_${s7}${L}_DONE
