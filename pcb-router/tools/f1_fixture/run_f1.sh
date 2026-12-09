#!/bin/bash
# run_f1.sh [<tag>] [<out dir>]: F1 judge fixture on the box (design/FABFLOOR_LEAKWL_FABLE.md section 1; judge fixture,
# not a reading of any arm). Runs f1_run.py inside the HT-35 gate's tag tree: router 9c73490, judge 839caa6, clean.
#  - <tag>: a dir under /root/pcbr/code; default = the one tag whose PACKAGE.json has exactly that router commit and
#    judge commit (none or several: stop, name it).
#  - <out dir>: default $PCBR_DATA/runs/box/F1_<tag>; must not exist. Log <out>.log, archive <out>.tar.gz.
# Light: one process at a time, nice 10, minutes. Start it after the HT-35 gate and its diagnostic (no run_set driver).
set -u
. /root/pcbr/env.sh
F=$(cd "$(dirname "$0")" && pwd)
PY=/root/pcbr/venv/bin/python
RJ=9c7349085f174e7e4ee247b1907d391920a6dcee
JJ=839caa69bd8e5719842628798e5e3d45f886cac2
T=${1:-}
if [ -z "$T" ]; then
  T=$($PY - "$RJ" "$JJ" <<'EOF'
import glob, json, os, sys
hits = []
for p in sorted(glob.glob("/root/pcbr/code/*/PACKAGE.json")):
    d = os.path.dirname(p)
    if os.path.islink(d):
        continue
    try:
        k = json.load(open(p, encoding="utf-8"))
    except Exception:
        continue
    if k.get("commit") == sys.argv[1] and k.get("judge_git") == sys.argv[2]:
        hits.append(os.path.basename(d))
print(" ".join(hits))
EOF
)
  n=$(echo $T | wc -w)
  [ "$n" = 1 ] || { echo "STOP: $n tags under /root/pcbr/code with router $RJ and judge $JJ ('$T'); pass the tag as \$1"; exit 2; }
fi
C=/root/pcbr/code/$T
[ -d "$C" ] || { echo "STOP: no $C"; exit 2; }
O=${2:-$PCBR_DATA/runs/box/F1_$T}
[ -e "$O" ] && { echo "STOP: exists $O (pass a new out dir as \$2)"; exit 2; }
[ -e "$O.log" ] && { echo "STOP: exists $O.log"; exit 2; }
if [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ]; then echo "note: a run_set driver is alive (F1 is light; it runs anyway)"; fi
LOG=$O.log
echo "F1 start $(date -u +%FT%TZ) tag $T out $O fixture $F load $(cut -d' ' -f1-3 /proc/loadavg)" | tee "$LOG"
( cd "$F" && sha256sum run_f1.sh f1_run.py make_boards.py check_boards.py cases.json ) >> "$LOG" 2>&1
nice -n 10 env OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 "$PY" -I "$F/f1_run.py" --code "$C" --fixture "$F" --out "$O" \
  --expect-router "$RJ" --expect-judge "$JJ" --expect-fab-version 7 >> "$LOG" 2>&1
rc=$?
echo "F1 end $(date -u +%FT%TZ) rc=$rc" | tee -a "$LOG"
cp "$LOG" "$O/" 2>/dev/null
tar -czf "$O.tar.gz" -C "$(dirname "$O")" "$(basename "$O")" && echo "send back: $O.tar.gz ($(du -h "$O.tar.gz" | cut -f1))"
grep -m1 '^\*\*Verdict' "$O/F1_SUMMARY.md" 2>/dev/null || cat "$O/STOP.json" 2>/dev/null
exit $rc
