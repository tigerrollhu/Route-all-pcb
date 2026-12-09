#!/bin/bash
# run_signoff_retry.sh [<out dir>]: box identity test of the KiCad crash retry at its two sites (router retry-9c73490 =
# 9c73490 + the fix: S0 pass 1 in pipeline.py, the sign-off apply in signoff.py), against the HT-35 gate's tag
# 9c73490-202611151253 and its arm I run folders. See README.md here.
#  - <out dir>: default $PCBR_DATA/runs/box/signoff_retry_<tag>; must not exist. Log <out>.log, archive <out>.tar.gz.
#  - SR_TAG / SR_SET override the tag dir name under /root/pcbr/code and the gate set dir; SR_PARTS=A or B runs one part.
# One process at a time, nice 10. Reads the tag and the gate's folders, writes only under <out>.
set -u
. /root/pcbr/env.sh
F=$(cd "$(dirname "$0")" && pwd)
PY=/root/pcbr/venv/bin/python
T=${SR_TAG:-9c73490-202611151253}
C=/root/pcbr/code/$T
S=${SR_SET:-$PCBR_DATA/runs/box/ht35_9c73490_RI}
P=${SR_PARTS:-A,B}
O=${1:-$PCBR_DATA/runs/box/signoff_retry_$T}
[ -d "$C" ] || { echo "STOP: no tag dir $C"; exit 2; }
[ -d "$S/boards" ] || { echo "STOP: no gate set $S/boards"; exit 2; }
[ -e "$O" ] && { echo "STOP: exists $O (pass a new out dir as \$1)"; exit 2; }
[ -e "$O.log" ] && { echo "STOP: exists $O.log"; exit 2; }
if grep -q $'\r' "$F/run_signoff_retry.sh" "$F/signoff_retry_box.py" "$F/signoff_new.py" "$F/pipeline_new.py" "$F/EXPECTED.json"; then
  echo "STOP: a file in $F holds a CR; copy the folder byte for byte"; exit 2
fi
if [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ]; then echo "note: a run_set driver is alive (timings will be slower; it runs anyway)"; fi
LOG=$O.log
echo "signoff_retry start $(date -u +%FT%TZ) tag $T set $S parts $P out $O load $(cut -d' ' -f1-3 /proc/loadavg)" | tee "$LOG"
( cd "$F" && sha256sum run_signoff_retry.sh signoff_retry_box.py signoff_new.py pipeline_new.py EXPECTED.json ) >> "$LOG" 2>&1
nice -n 10 env -u PCBR_TEST_APPLY_SEGV -u PCBR_TEST_PASS1_SEGV OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  "$PY" -I "$F/signoff_retry_box.py" run --code "$C" --set "$S" --parts "$P" --new-signoff "$F/signoff_new.py" \
  --new-pipeline "$F/pipeline_new.py" --expect "$F/EXPECTED.json" --out "$O" >> "$LOG" 2>&1
rc=$?
echo "signoff_retry end $(date -u +%FT%TZ) rc=$rc" | tee -a "$LOG"
cp "$LOG" "$O/" 2>/dev/null
tar -czf "$O.tar.gz" --exclude='*.kicad_pcb' --exclude='*.kicad_pro' --exclude='*.kicad_prl' --exclude='*.kicad_dru' \
  --exclude='*.pcbr' --exclude='*.routes' --exclude='drc.json' --exclude='apply.json' --exclude='model.json' \
  --exclude='xdg' --exclude='refdrc' --exclude='_nodru' --exclude="$(basename "$O")/code" \
  -C "$(dirname "$O")" "$(basename "$O")" && echo "send back: $O.tar.gz ($(du -h "$O.tar.gz" | cut -f1))"
grep -m1 '^\*\*Verdict' "$O/SUMMARY.md" 2>/dev/null || cat "$O/STOP.json" 2>/dev/null
exit $rc
