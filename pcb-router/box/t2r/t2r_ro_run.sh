#!/bin/bash
# t2r_ro_run.sh (G, 11-16): HELPER ONLY, added after seeing the v7 numbers; the read-out logic is unchanged. It runs the
# frozen read-out (t2r_ro.py / t2r_ro.sh / t2r_pack.sh of d9589f6, box/t2r/READOUT_FROZEN.md) as it is, and adds:
#   - RUNARGS.txt in $4 (the dir of this launch's .out; design/RUN_RECORDS.md): before each process starts, its argv,
#     cwd, the sha256 of each file in its argv, and the env by RUN_RECORDS.md's prefixes only (never the whole env);
#   - a quiet-box check before each start (exit 4 if any job process runs);
#   - mode run: after the frozen t2r_ro.sh <name> <suffix>, the second version's flags step: t2r_ro_d590027.py (t2r_ro.py
#     at d590027) flags with the same arguments, python and BLAS env as t2r_ro.sh's flags step, into
#     $RO/FLAGS_d590027.json; compared with the frozen $RO/FLAGS.json by cmp, with diff kept in $RO/FLAGS_DIFF.txt;
#     then $RO/NOTES_ADDED.txt (G saw the v7 numbers before the read-out was built; no numbers in it);
#   - mode pack: the frozen t2r_pack.sh <name> <suffix>.
# Usage: bash t2r_ro_run.sh run|pack <name> <suffix> <log dir>. Deletes nothing (G)
set -u
. /root/pcbr/env.sh
MODE=$1; N=$2; SF=$3; L=$4
D=/root/pcbr/tmp/t2rro; s7=9c73490; R=$PCBR_DATA/runs/box; PY=/root/pcbr/venv/bin/python
RO=$R/t2r_${s7}_${N}_ro; O=$R/t2r_${s7}_$N
[ -d $L ] || { echo "no log dir $L"; exit 1; }
rec() {
  {
    echo "== $(date -u +%FT%TZ) launch (t2r_ro_run.sh $MODE $N $SF, pid $$)"
    echo "argv: $*"
    echo "cwd: $(pwd)"
    for f in "$@"; do [ -f "$f" ] && echo "sha256 $(sha256sum "$f")"; done
    echo "env (design/RUN_RECORDS.md prefixes only):"
    env | grep -E '^(PCBR_|S5U_|KICAD|JAVA|PYTHON|OMP_|OPENBLAS_|RAYON_|MKL_|CARGO_|RUSTUP_|PATH=)|^[A-Za-z0-9_]*_NUM_THREADS=' | sort
  } >> $L/RUNARGS.txt
}
quiet() {
  n=$(pgrep -fc '[r]un_set.py'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava')
  f=$(pgrep -fc '[t]2r_pool.py|[t]2r_job.py|[r]ejudge_|[h]15x_|[b]and_driver.py|[p]roof_box.py|[f]1_run.py|[s]5u_run.py|[s]ignoff_retry_box.py|[t]2r_ro\.py|[t]2r_ro_d590027|[g]en_readout.py|[k]icad_watch.sh')
  echo "$(date -u +%FT%TZ) quiet check: run_set $n pcbr $k java $j other $f; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $L/RUNARGS.txt
  [ "$n$k$j$f" = "0000" ] || { echo "box not quiet" >> $L/RUNARGS.txt; exit 4; }
}
cd /root/pcbr
if [ $MODE = run ]; then
  quiet
  rec bash $D/t2r_ro.sh $N $SF
  bash $D/t2r_ro.sh $N $SF; rc=$?
  echo "$(date -u +%FT%TZ) t2r_ro.sh $N $SF rc $rc; marker: $(cat $R/T2R_${N^^}_RO_${s7}_DONE 2>/dev/null | head -c 300)" >> $L/RUNARGS.txt
  [ $rc = 0 ] || exit $rc
  [ -e $RO/FLAGS_d590027.json ] && { echo "exists $RO/FLAGS_d590027.json" >> $L/RUNARGS.txt; exit 1; }
  export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
  FS=""
  for q in pw679 pwm36; do for a in off on; do FS="$FS --set $q $a $R/${q}_${s7}_${SF}_$a"; done; done
  rec $PY $D/t2r_ro_d590027.py flags --ledger $O/pool/LEDGER.jsonl $FS --out $RO/FLAGS_d590027.json
  $PY $D/t2r_ro_d590027.py flags --ledger $O/pool/LEDGER.jsonl $FS --out $RO/FLAGS_d590027.json > $RO/flags_d590027.log 2>&1; rc2=$?
  echo "$(date -u +%FT%TZ) flags (t2r_ro.py at d590027) rc $rc2" >> $L/RUNARGS.txt
  [ $rc2 = 0 ] || exit 5
  if cmp -s $RO/FLAGS.json $RO/FLAGS_d590027.json; then
    echo "FLAGS.json (t2r_ro.py d9589f6, frozen) vs FLAGS_d590027.json (t2r_ro.py d590027): IDENTICAL (cmp)" > $RO/FLAGS_DIFF.txt
  else
    { echo "FLAGS.json (t2r_ro.py d9589f6, frozen) vs FLAGS_d590027.json (t2r_ro.py d590027): DIFFER; diff below"
      diff $RO/FLAGS.json $RO/FLAGS_d590027.json; } > $RO/FLAGS_DIFF.txt
  fi
  echo "$(date -u +%FT%TZ) $(head -n 1 $RO/FLAGS_DIFF.txt)" >> $L/RUNARGS.txt
  cat > $RO/NOTES_ADDED.txt <<'EOF'
Added by G's helper t2r_ro_run.sh (helper only, added after seeing the v7 numbers; the read-out logic is unchanged):
- G saw T2R's v7 numbers before this read-out was built and run: between about 10:41Z and 10:55Z 11-16, small ssh
  reads of the run's own files, among them the p5_credit read-out aids T2R_CREDIT_<q>.md (~10:52-10:53Z), gave the on
  vs off counts for PW-679 (a) and PW-M (a); G logged them in results/BOX_STATE.md (commit d590027). They are not part
  of this read-out: only the frozen scripts' output counts.
- The read-out scripts are frozen at d9589f6 (box/t2r/READOUT_FROZEN.md). t2r_ro.py at d590027 (its flags step only:
  nz() and a single-value backstop) ran as a second version: FLAGS_d590027.json, compared with the frozen FLAGS.json in
  FLAGS_DIFF.txt.
- The run records (RUNARGS.txt) are in /root/pcbr/tmp/t2rro_logs/<name>/ beside each launch's run.out.
EOF
  echo "$(date -u +%FT%TZ) done" >> $L/RUNARGS.txt
  exit 0
fi
if [ $MODE = pack ]; then
  quiet
  rec bash $D/t2r_pack.sh $N $SF
  bash $D/t2r_pack.sh $N $SF; rc=$?
  echo "$(date -u +%FT%TZ) t2r_pack.sh $N $SF rc $rc" >> $L/RUNARGS.txt
  exit $rc
fi
echo "mode $MODE?"; exit 1
