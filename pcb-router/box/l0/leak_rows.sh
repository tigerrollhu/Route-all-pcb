#!/bin/bash
# leak_rows.sh: leak_rows_1115 (coordinator 11-15), text files only, for the two blind Fables' per-board candidate data on
# the rebuilt v7 leak sets: P3's four PW-679 sets' rows, P8's rung rows, both reports, the tools and drivers as run, and
# F_LEDGER.jsonl (box/f_ledger_dump.py: F's inputs and pick per board, rebuilt and checked against the reports).
# Sizes first; over 300 MB: stop (then only the 33 board ids' rows). Out outbox/leak_rows_1115.tgz (G)
R=/root/pcbr/data/runs/box; S=/root/pcbr/tmp/leakrows; OUT=/root/pcbr/outbox/leak_rows_1115.tgz; PY=/root/pcbr/venv/bin/python
for x in $S $OUT; do [ -e $x ] && { echo "exists $x"; exit 1; }; done
mkdir -p $S
nice -n 19 env OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 $PY -I /root/pcbr/tmp/f_ledger_dump.py --runs $R --code /root/pcbr/code/fd79fd0-202611142309 \
  --p3-tools /root/pcbr/p3_tools --p8-tools /root/pcbr/p8_tools --p3-report $R/p3_fd79fd0/P3_REPORT.json \
  --p8-report $R/p8rungs_fd79fd0/P8_REPORT.json --p8 $R/p8rungs_fd79fd0/run --out $S/F_LEDGER.jsonl > $S/F_LEDGER_check.txt 2>&1
echo "f_ledger_dump rc=$?: $(cat $S/F_LEDGER_check.txt | tail -n 3)"
cp /root/pcbr/tmp/f_ledger_dump.py $S/
RF=(); for s in pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100; do RF+=("$s/rows.jsonl" "$s/set.json" "$s/DONE.json"); done
RF+=(p3_fd79fd0/P3_REPORT.json p3_fd79fd0/P3_REPORT.md p3_fd79fd0/ENV.txt p3_fd79fd0/report.log)
RF+=(p8rungs_fd79fd0/P8_REPORT.json p8rungs_fd79fd0/P8_REPORT.md p8rungs_fd79fd0/ENV.txt p8rungs_fd79fd0/report.log)
for x in r50 r25 r100 rrel; do RF+=("p8rungs_fd79fd0/run/$x/rows.jsonl"); done
RF+=(p8rungs_fd79fd0/run/RUN.json p8rungs_fd79fd0/run/DONE.json)
TF=(p3_tools/l0_table.py p3_tools/p3_report.py p3_tools/score.py p8_tools/l0_table.py p8_tools/p6_via.py p8_tools/p8_rungs.py p8_tools/score.py tmp/p3.sh tmp/p8job.sh)
cat > $S/NOTE.txt << 'EOF'
leak_rows_1115 (coordinator 11-15). Fully automatic, interim layer roles; PW-679; L0's code fd79fd0-202611142309.
Paths: files under data/runs/box keep their path relative to /root/pcbr/data/runs/box; tools and drivers relative to
/root/pcbr (p3_tools/, p8_tools/, tmp/p3.sh = P3's driver, tmp/p8job.sh = P8's); F_LEDGER.jsonl, f_ledger_dump.py,
F_LEDGER_check.txt, NOTE.txt and MANIFEST.txt at the top.
Rows: P3 sets pw679_fd79fd0_P3s1 / P3s2 (PCBR_SEED0=1 / 2) and P3l25 / P3l100 (PCBR_LAMBDA_FREE_MM=25 / 100), each
<set>/rows.jsonl in L0's set layout (one or more rows per board; the last row of an id counts, as l0_table.rows reads
it). P8: p8rungs_fd79fd0/run/<rung>/rows.jsonl for r50 (= L0 NEW's S5 at 50 mm, the anchor), r25, r100, rrel; S5
only, from L0 NEW's stored S3 routes, no S6 repair loop.
F's pick: no router stage stores it; the read-out scripts compute it from the rows.
  P3: p3_tools/p3_report.py (run by tmp/p3.sh; ENV.txt / report.log in p3_fd79fd0/), P3_REPORT.json
      groups."PW-679".seeds_generator.per_board.<id> = {kept, counted} (candidates seed 0 = L0 NEW rows, seed 1, seed 2)
      and .price_generator.per_board.<id> (50 mm = L0 NEW, 25 mm, 100 mm); F's input per candidate = score.own(row),
      None for a BACKSTOP / crash row or an invalid sign-off.
  P8: p8_tools/p8_rungs.py report (run by tmp/p8job.sh; p8rungs_fd79fd0/report.log), P8_REPORT.json per_board[] =
      {board, kept, kept_counts, pair, per-rung verdicts}; F's input = score.own(row) where p6_via.usable(row).
  F_LEDGER.jsonl: the same computation redone by f_ledger_dump.py with the very tools above, one line per board and
      pick ("P3 seeds", "P3 price", "P8"): order, sets, own (the Ledger's inputs), ledger (score.Ledger.record(): every
      candidate's key, anchor, kept), kept, the report's pick, equal. F_LEDGER_check.txt: how many equal the reports.
  leak_winback.py (results\L0 win-back) reads exactly these per_board fields; it computes no pick of its own.
L0 NEW's rows (P3's seed 0 / 50 mm candidates) are not repeated here: runs\L0_rows_fd79fd0 on the PC.
EOF
tot=0
for f in "${RF[@]}"; do tot=$((tot + $(stat -c %s $R/$f))); done
for f in "${TF[@]}"; do tot=$((tot + $(stat -c %s /root/pcbr/$f))); done
for f in F_LEDGER.jsonl F_LEDGER_check.txt f_ledger_dump.py NOTE.txt; do tot=$((tot + $(stat -c %s $S/$f))); done
echo "$(date -u +%FT%TZ) files $(( ${#RF[@]} + ${#TF[@]} + 4 )) total $tot bytes (limit 300e6)"
[ $tot -gt 300000000 ] && { echo "over 300 MB: stop; take the 33 ids' rows only"; exit 2; }
{ echo "# leak_rows_1115: sha256 size path (data/runs/box/..., pcbr/..., or top)"
  for f in "${RF[@]}"; do echo "$(sha256sum $R/$f | cut -c1-64) $(stat -c %s $R/$f) data/runs/box/$f"; done
  for f in "${TF[@]}"; do echo "$(sha256sum /root/pcbr/$f | cut -c1-64) $(stat -c %s /root/pcbr/$f) pcbr/$f"; done
  for f in F_LEDGER.jsonl F_LEDGER_check.txt f_ledger_dump.py NOTE.txt; do echo "$(sha256sum $S/$f | cut -c1-64) $(stat -c %s $S/$f) $f"; done
} > $S/MANIFEST.txt
nice -n 19 tar -czf $OUT --transform 's,^\(pw679_\|p3_fd79\|p8rungs\),data/runs/box/\1,;s,^\(p3_tools\|p8_tools\|tmp\)/,pcbr/\1/,' \
  -C $S MANIFEST.txt NOTE.txt F_LEDGER.jsonl F_LEDGER_check.txt f_ledger_dump.py -C $R "${RF[@]}" -C /root/pcbr "${TF[@]}" || { echo "tar failed"; exit 1; }
echo "$(date -u +%FT%TZ) $(sha256sum $OUT | cut -c1-64) $(stat -c %s $OUT) $OUT"
tar -tzf $OUT | head -n 4; tar -tzf $OUT | grep -c .
