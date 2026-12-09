#!/bin/bash
# e0_item2.sh <pkg dir> <out dir>: the independent E0 checker's item 2 (leak test) on H03 / H07 / H38, three arms
# (orig, own, r1m), executed exactly as the checker's package writes it (MANIFEST.json runs[]: the strip / one / fill
# command strings, run with eval, $PY $CODE $PKG $OUT set here). G executes only. Label "E0 item 2, independent
# check, box". As results\ROLES_E0\roles_run.py: strip's stderr -> $OUT/<arm>/strip/<id>/strip.stderr.txt; `one` into a
# new, empty $OUT/<arm>/one_merged/<id>, its and fill's stderr appended to <that dir>/ingest.stderr.txt; fill only when
# `one` returned 0 and wrote model.json, once more when it was killed by a signal (bash rc > 128). Runs one after
# another (each step its own process; the KiCad config dir is env.sh's, shared). stdout of each step, the rcs
# ($OUT/_g/rc.jsonl), the input check ($OUT/_g/sha256_check.txt) and the env (ENV.txt) go to $OUT/_g.
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  local b c; b=${PCBR_BOX:-/root/pcbr}; c=$(readlink -f "$b/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  PCBR_DATA=${PCBR_DATA:-$b/data} python3 -B "$c/harness/kicad_env.py" run -- "$@"
}
. /root/pcbr/env.sh
PKG=$1; OUT=$2
CODE=/root/pcbr/code/441f46c-202611150130/router
PY=${PCB_KICAD_PY:-/usr/bin/python3}
[ -f $PKG/MANIFEST.json ] || { echo "no $PKG/MANIFEST.json"; exit 1; }
[ -e $OUT ] && { echo "exists $OUT"; exit 1; }
mkdir -p $OUT/_g; L=$OUT/_g
(cd $PKG && sha256sum -c SHA256SUMS) > $L/sha256_check.txt 2>&1; rc=$?
echo "sha256sum -c rc=$rc" >> $L/sha256_check.txt
[ $rc -eq 0 ] || { echo "input check failed"; exit 1; }
{ echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"; echo "PY=$PY"; echo "CODE=$CODE"; echo "PKG=$PKG"; echo "OUT=$OUT"
  sha256sum $PKG/MANIFEST.json $CODE/py/ingest.py | cut -c1-16,65-
  kpriv $PY -c 'import pcbnew; print("pcbnew", pcbnew.Version())'
  env | grep -E '^(PCBR|PCB_|PYTHON|VIRTUAL_ENV|OPENBLAS|OMP|LANG|LC_|XDG_CONFIG)' | sort; } > $L/ENV.txt 2>&1
/root/pcbr/venv/bin/python - $PKG/MANIFEST.json > $L/runs.tsv <<'EOF'
import json, sys
for r in json.load(open(sys.argv[1], encoding="utf-8"))["runs"]:
    print("\t".join([r["arm"], r["id"], r["strip"], r["one"], r["fill"]]))
EOF
while IFS=$'\t' read -r arm id cs co cf; do
  sd=$OUT/$arm/strip/$id; od=$OUT/$arm/one_merged/$id; lg=$L/$arm.$id
  mkdir -p $sd; : > $sd/strip.stderr.txt
  t0=$(date +%s); eval "$cs" > $lg.strip.stdout.txt 2>> $sd/strip.stderr.txt; r1=$?; t1=$(date +%s)
  mkdir -p $od; : > $od/ingest.stderr.txt
  eval "$co" > $lg.one.stdout.txt 2>> $od/ingest.stderr.txt; r2=$?; t2=$(date +%s)
  r3=null; r3b=null
  if [ $r2 -eq 0 ] && [ -f $od/model.json ]; then
    eval "$cf" > $lg.fill.stdout.txt 2>> $od/ingest.stderr.txt; r3=$?
    if [ $r3 -gt 128 ]; then eval "$cf" > $lg.fill2.stdout.txt 2>> $od/ingest.stderr.txt; r3b=$?; fi
  fi
  t3=$(date +%s)
  echo "{\"arm\": \"$arm\", \"id\": \"$id\", \"rc_strip\": $r1, \"rc_one\": $r2, \"rc_fill\": $r3, \"rc_fill_retry\": $r3b, \"model_json\": $([ -f $od/model.json ] && echo true || echo false), \"s_strip\": $((t1 - t0)), \"s_one\": $((t2 - t1)), \"s_fill\": $((t3 - t2)), \"load\": \"$(cut -d' ' -f1 /proc/loadavg)\"}" >> $L/rc.jsonl
done < $L/runs.tsv
echo "end $(date -u +%FT%TZ)" >> $L/ENV.txt
# the return list: strip/<id>/input/*, one_merged/<id>/{board.pcbr, ingest_report.json, ingest.stderr.txt}, _g/
cd $OUT && { find . -path '*/strip/*/input/*' -type f; find . -path '*/one_merged/*' -type f \( -name board.pcbr -o -name ingest_report.json -o -name ingest.stderr.txt \); find ./_g -type f ! -name 'RETURN_*'; } | sort > $L/RETURN_LIST.txt
xargs -a $L/RETURN_LIST.txt -d '\n' sha256sum > $L/RETURN_SHA256SUMS.txt
tar -czf /root/pcbr/tmp/e0check_item2_out.tgz -T $L/RETURN_LIST.txt _g/RETURN_LIST.txt _g/RETURN_SHA256SUMS.txt
sha256sum /root/pcbr/tmp/e0check_item2_out.tgz > /root/pcbr/tmp/e0check_item2_out.tgz.sha256
echo "rc=0 t=$(date -u +%FT%TZ)" > /root/pcbr/data/runs/box/E0_ITEM2_DONE
