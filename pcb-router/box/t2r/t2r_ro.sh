#!/bin/bash
# t2r_ro.sh (G, 11-16): the T2R read-out after its marker reads rc=0 step=done. $1 = run name (full, or ptest2 for the
# dry run on the 4-board pool test), $2 = the sets' suffix (T2R, or T2Rpt). Read-only on the run: writes only the new
# folder $R/t2r_9c73490_<name>_ro and its marker $R/T2R_<NAME>_RO_9c73490_DONE. Per set and judge tree one process
# (t2r_ro.py verdicts: the tag's bench for v7, L0's for the v2 copy); gen_readout.py (the tag's) per arm on the rows with
# the dropped boards out; then t2r_ro.py report (the lines, the error rule, admission, the notes). Deletes nothing (G)
set -u
. /root/pcbr/env.sh
s7=9c73490; T=9c73490-202611151253; R=$PCBR_DATA/runs/box; PY=/root/pcbr/venv/bin/python
C=/root/pcbr/code/$T; L0=/root/pcbr/code/fd79fd0-202611142309; PT=/root/pcbr/p5tools; D=/root/pcbr/tmp/t2rro
N=${1:-full}; SF=${2:-T2R}
O=$R/t2r_${s7}_$N; MK=$R/T2R_${N^^}_${s7}_DONE; RO=$R/t2r_${s7}_${N}_ro; MK2=$R/T2R_${N^^}_RO_${s7}_DONE
[ -e $RO ] && { echo "exists $RO"; exit 1; }
[ -e $MK2 ] && { echo "exists $MK2"; exit 1; }
grep -q '^rc=0 step=done ' $MK 2>/dev/null || { echo "marker $MK does not read rc=0 step=done"; exit 4; }
mkdir -p $RO
step=start
trap 'rc=$?; echo "rc=$rc step=$step t=$(date -u +%FT%TZ) $(tail -n 1 $RO/report.log 2>/dev/null)" > $MK2' EXIT
echo "T2R read-out $N ($SF) start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) script sha256 $(sha256sum $0 | cut -c1-16) t2r_ro.py $(sha256sum $D/t2r_ro.py | cut -c1-16)" > $RO/ENV.txt
$PY -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' $D/t2r_ro.py >> $RO/ENV.txt 2>&1 || { echo "t2r_ro.py does not parse" >> $RO/ENV.txt; exit 1; }
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
step=verdicts
for q in pw679 pwm36; do for a in off on; do s=${q}_${s7}_${SF}_$a
  $PY $D/t2r_ro.py verdicts --code $C --tools $PT/tools --set $R/$s --out $RO/v7_$s.json >> $RO/ENV.txt 2>&1 || { echo "v7 verdicts $s failed" >> $RO/ENV.txt; exit 1; }
  $PY $D/t2r_ro.py verdicts --code $L0 --tools $PT/tools --set $O/v2_$s --out $RO/v2_$s.json >> $RO/ENV.txt 2>&1 || { echo "v2 verdicts $s failed" >> $RO/ENV.txt; exit 1; }
done; done
step=flags
FS=""
for q in pw679 pwm36; do for a in off on; do FS="$FS --set $q $a $R/${q}_${s7}_${SF}_$a"; done; done
$PY $D/t2r_ro.py flags --ledger $O/pool/LEDGER.jsonl $FS --out $RO/FLAGS.json > $RO/flags.log 2>&1 || { echo "flags failed" >> $RO/ENV.txt; exit 1; }
cat $RO/flags.log >> $RO/ENV.txt
step=gen
DROP6=$($PY -c 'import json,sys; print(" ".join(d["id"] for d in json.load(open(sys.argv[1]))["dropped"] if d["q"] == sys.argv[2]))' $O/pool/POOL_DONE.json pw679)
DROPM=$($PY -c 'import json,sys; print(" ".join(d["id"] for d in json.load(open(sys.argv[1]))["dropped"] if d["q"] == sys.argv[2]))' $O/pool/POOL_DONE.json pwm36)
echo "dropped pw679: [$DROP6] pwm36: [$DROPM]" >> $RO/ENV.txt
GEN=""
for q in pw679 pwm36; do gs=$([ $q = pw679 ] && echo pw679 || echo pwm); dr=$([ $q = pw679 ] && echo "$DROP6" || echo "$DROPM")
  for a in off on; do s=${q}_${s7}_${SF}_$a
    $PY $D/t2r_ro.py filter --rows $R/$s/rows.jsonl --drop $dr --out $RO/rows_$s.jsonl >> $RO/ENV.txt 2>&1 || exit 1
    $PY $C/router/py/gen_readout.py $RO/rows_$s.jsonl --set $gs > $RO/GEN_READOUT_$s.txt 2>&1; echo "gen_readout $s rc $?" >> $RO/ENV.txt
    GEN="$GEN --gen $s $RO/GEN_READOUT_$s.txt"
  done
done
step=notes
cat > $RO/NOTES.txt <<'EOF'
- T2R = T2's two arms on a newer router, with a new seed. Rows: "T2R, seed 1, fab_floor v7 full (judge 839caa6)"; the
  rejudge copy under L0's pack (code/fd79fd0-202611142309, judge 7c86795): "v2, pooled line only".
- The rc 4 false start: the first start of the 4-board pool test (t2r_ptest.sh, 06:37:00Z 11-16) exited rc 4 at its own
  quiet check before anything ran: the check's [h]15x pattern matched the launching ssh command line. The test ran as
  ptest2 (IDENTICAL to the smoke on all 16 pairs); the first start's dir t2r_9c73490_ptest and marker
  T2R_PTEST_9c73490_DONE are kept as they are.
- The steps-matcher fix: in ptest2 the KiCad step log joined 18 of 20 steps to the pool's ledger (the ingest ref argv has
  the judge dir followed by " --id", not "/"). The matcher of t2r_pool.py's steps subcommand now takes the dir followed
  by "/", a space or the end of the line (KICAD_STEPS_v2.tsv: 20 of 20). The steps subcommand only; the run path of
  t2r_pool.py is byte-equal to the tested copy (t2rp 1c7c1e31 / t2rp2 2364f223; the full run used t2rp2).
- One scp during the run: at 06:55Z 11-16, about a minute after the start, the read-only monitor t2rmon.sh was copied to
  /root/pcbr/tmp/t2rp2 (a new file; nothing the run reads). No other upload until the run's marker.
- T2R_CREDIT_<q>.md (p5_credit.py --run on --base off, written by the run as a read-out aid) keeps the dropped boards,
  and its line "baseline candidate equal to the base set's row" compares the on arm's cands[0] with the off arm's KEPT
  row, which differs wherever the off arm kept a generator (both T2R arms run the generators). The admission line here
  compares cands[0] between the two arms instead; the W / L here leave the dropped boards out of both arms.
- The monitor during the run (director's rule 11-16: status files only, never board, routes or work files; no more
  often than every 5 min). Each read ran /root/pcbr/tmp/t2rp2/t2rmon.sh over ssh from the PC and touched exactly:
  /proc/loadavg; R/{pw679,pwm36}_9c73490_T2R_{off,on}/rows.jsonl (line count); R/t2r_9c73490_full/pool/LEDGER.jsonl
  (end events and error ends counted); the process table (pgrep t2r_job.py); R/t2r_9c73490_full/pool.log (last line);
  R/t2r_9c73490_full/ENV.txt (last line); the marker R/T2R_FULL_9c73490_DONE; then /sys/fs/cgroup/memory.current and
  /proc/meminfo (MemAvailable). Monitor 1: one read 06:55:32Z, then a loop 06:55:51Z-07:03:58Z every ~122 s (5 reads),
  stopped 07:05:5xZ when the rule came (its interval was shorter than 5 min). Monitor 2: launched 07:06:07Z, first
  read ~07:09Z, then every 300 s plus the ssh time, until the marker.
- The jobs' own flags after the run (director 11-16): per board the final attempt's rc / recorded / error (ledger), the
  row's backstop column, s3_backstop / s5_backstop, crash, timeout, and STAT backstop / time_cut of every route file
  under boards/<id> (t2r_ro.py flags -> FLAGS.json; the section "The jobs' own flags" below). All 0: nothing is
  rerun for this; a board that hit a limit is rerun alone under the error rule.
- Prestate: R/T2R_FULL_9c73490_PRESTATE.txt (06:53:51Z), quoted below.
EOF
step=report
$PY $D/t2r_ro.py report --pool-done $O/pool/POOL_DONE.json \
  --v7 pw679 $RO/v7_pw679_${s7}_${SF}_off.json $RO/v7_pw679_${s7}_${SF}_on.json \
  --v7 pwm36 $RO/v7_pwm36_${s7}_${SF}_off.json $RO/v7_pwm36_${s7}_${SF}_on.json \
  --v2 pw679 $RO/v2_pw679_${s7}_${SF}_off.json $RO/v2_pw679_${s7}_${SF}_on.json \
  --v2 pwm36 $RO/v2_pwm36_${s7}_${SF}_off.json $RO/v2_pwm36_${s7}_${SF}_on.json \
  $GEN --t2-prior 6 1 --valid-txt $O/VALID.txt $O/VALID_v2.txt --pair-md $O/T2R_PAIR_pw679.md $O/T2R_PAIR_pwm36.md \
  --credit-md $O/T2R_CREDIT_pw679.md $O/T2R_CREDIT_pwm36.md \
  --load-log $O/load.log --ledger $O/pool/LEDGER.jsonl --flags $RO/FLAGS.json --marker $MK --prestate $R/T2R_FULL_${s7}_PRESTATE.txt \
  --notes $RO/NOTES.txt --env-txt $O/ENV.txt --md $RO/T2R_READOUT.md --json $RO/T2R_READOUT.json > $RO/report.log 2>&1 || { tail -n 5 $RO/report.log >> $RO/ENV.txt; exit 1; }
step=done
