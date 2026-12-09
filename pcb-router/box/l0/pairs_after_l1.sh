#!/bin/bash
# pairs_after_l1.sh: A's python-only pairs package (pairs_A_1115g.tar, sha256 76010d35..., judge 6e26073
# results\S0_LAND\scripts; B's item 12 step 4 and the row-21 pad-entry count) on the box's S0 dirs, once L1's NEW sets
# exist (G, 11-15). Per queue, after <q>_05a3269_L1new/DONE.json: three runs of `sh pairs/pairs_box.sh <old> <new> <out>
# <label>`, one at a time (the script itself: /usr/bin/python3, nice 19, reads only board.pcbr and ingest_report.json):
#   <q>_L0old_L1new  old = <q>_fd79fd0_L0old/boards  (both changes together)
#   <q>_L0new_L1new  old = <q>_fd79fd0_L0new/boards  (row 32 alone, 05a3269)
#   <q>_G2new_L1new  old = <q>_4307add_G2new/boards  (when that set is done)
# new = <q>_05a3269_L1new/boards. Out $R/pairs_A_1115g/; SUMMARY.txt = per label the TOTAL line, the boards with a
# nonzero opt or -cy column, and pad_entry_sum's first 9 lines (what A asked for). Marker $R/PAIRS_A_1115G_DONE.
R=/root/pcbr/data/runs/box; J=/root/pcbr/tmp/pairsA; O=$R/pairs_A_1115g
trap 'echo "rc=$? t=$(date -u +%FT%TZ)" > $R/PAIRS_A_1115G_DONE' EXIT
[ -e $O ] && { echo "exists $O"; exit 1; }
(cd $J/pairs && sha256sum -c SHA256SUMS) || { echo "package check failed"; exit 1; }
mkdir -p $O; echo "start $(date -u +%FT%TZ); package $(sha256sum /root/pcbr/tmp/pairs_A_1115g.tar | cut -c1-16)" > $O/ENV.txt
one() {  # <old set> <new set> <label>
  if [ ! -s $R/$1/DONE.json ]; then echo "$3: skipped, $1 not done" | tee -a $O/ENV.txt; return; fi
  echo "$3: $1 -> $2 start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
  sh $J/pairs/pairs_box.sh $R/$1/boards $R/$2/boards $O $3 > $O/run_$3.log 2>&1
  echo "$3: rc=$? end $(date -u +%FT%TZ)" >> $O/ENV.txt
  { echo "== $3 ($1 -> $2)"; grep '^TOTAL' $O/pair_rows_cat_$3.txt
    echo "boards with opt or -cy nonzero:"; awk 'NR > 1 && $1 != "TOTAL" && ($(NF-4) != 0 || $(NF-3) != 0)' $O/pair_rows_cat_$3.txt
    echo "pad_entry_sum (first 9 lines):"; head -n 9 $O/pad_entry_sum_$3.txt; echo; } >> $O/SUMMARY.txt
}
for q in pw679 pwm36; do
  N=${q}_05a3269_L1new
  while [ ! -s $R/$N/DONE.json ]; do sleep 120; done
  one ${q}_fd79fd0_L0old $N ${q}_L0old_L1new
  one ${q}_fd79fd0_L0new $N ${q}_L0new_L1new
  one ${q}_4307add_G2new $N ${q}_G2new_L1new
done
cat $O/SUMMARY.txt
