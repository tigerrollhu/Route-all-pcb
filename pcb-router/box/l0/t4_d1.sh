#!/bin/bash
# t4_d1.sh [tag] [board.pcbr]: C's T4 (REVIEW_BACKSTOP step 4, the excess clock; coordinator 11-15, idle-box slot):
# router d1baf90 (C's level 2 at 4cebf9f plus the excess clock in detail.rs and lattice.rs), H37 alone. Ported from
# C's c_checks.ps1 step t4_d1 (judge repo results\M2\scripts\rep_same.py: one arm, one run, the environment without
# any PCBR_* plus the arm's switches): `pcbr detail <board.pcbr> <out> --threads 4 --time-limit 247.5` with
# PCBR_CHKUNITS=1 and, by the coordinator, PCBR_BACKSTOP=10 so the backstop cannot cut it. Board = C's file, the HT-35
# S0 at c42456b (runs/ht35_c42456b/boards/H37_thunderscope-rev-5-3/board.pcbr, sha256 edb8f1ec..., = the PC's copy
# runs\box\htbs_afecf0d\H37_...\board.pcbr). Waits for an idle box (no run_set / rejudge / judge / ingest / pair
# process, load1 < 3 on 3 samples a minute apart), like E1's repeat; load sampled every 20 s during the run.
# Read-out: S3's STAT seconds / seconds_est; in band 0.70-1.35 the review's values stand, out of band C scales W_U once
# by that ratio. Out $R/t4_d1_<s7>/ (T4_READOUT.txt); marker $R/T4_D1_DONE (G)
. /root/pcbr/env.sh
T=${1:-d1baf90-202611150515}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/bin/$T/pcbr; PY=/root/pcbr/venv/bin/python
BP=${2:-$PCBR_DATA/runs/ht35_c42456b/boards/H37_thunderscope-rev-5-3/board.pcbr}; O=$R/t4_d1_$s7
while [ ! -f /root/pcbr/code/$T/BUILD.done ]; do sleep 20; done
grep -q 'rc=0' /root/pcbr/code/$T/BUILD.done || { echo "build of $T: $(cat /root/pcbr/code/$T/BUILD.done)"; exit 1; }
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
[ "$(sha256sum $BP | cut -c1-16)" = edb8f1ec10397579 ] || { echo "board.pcbr is not C's file" > $O/ENV.txt; exit 1; }
busy() { [ "$(pgrep -fc 'run_set.py run|rejudge_l0.py|m5c_judge.py|abj_humans.py|ingest.py|tune_m6.py|run_judge.py|pcbr pair|pcbr detail|cargo')" -gt 0 ]; }
q=0; echo "waiting for an idle box from $(date -u +%FT%TZ)" > $O/ENV.txt
while [ $q -lt 3 ]; do
  if busy || awk '{exit !($1 >= 3)}' /proc/loadavg; then q=0; else q=$((q + 1)); fi
  sleep 60
done
{ echo "tag=$T pcbr sha256 $(sha256sum $X | cut -c1-16) board $BP"
  echo "cmd: env -i PATH HOME PCBR_CHKUNITS=1 PCBR_BACKSTOP=10 pcbr detail board.pcbr run0.routes --threads 4 --time-limit 247.5"
  echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"; } >> $O/ENV.txt
( while :; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1 /proc/loadavg)" >> $O/load_samples.txt; sleep 20; done ) &
LP=$!
t0=$(date +%s.%N)
env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_CHKUNITS=1 PCBR_BACKSTOP=10 \
  $X detail $BP $O/run0.routes --threads 4 --time-limit 247.5 > $O/out.txt 2> $O/err.txt
rc=$?; t1=$(date +%s.%N); kill $LP
echo "done $(date -u +%FT%TZ) rc=$rc wall $(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") s load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
{ cat $O/ENV.txt; echo "load samples:"; cat $O/load_samples.txt
  grep -E '^STAT (seconds|seconds_work|seconds_est|seconds_excess|seconds_grace|chk_excess_units|chk_units|backstop|nets_open|vias|threads) ' $O/run0.routes; } > $O/T4_READOUT.txt
$PY - $O/run0.routes >> $O/T4_READOUT.txt <<'EOF'
import sys
st = {}
for ln in open(sys.argv[1], encoding="ascii", errors="replace"):
    t = ln.split()
    if len(t) >= 3 and t[0] == "STAT":
        st[t[1]] = t[2]
s, e = float(st.get("seconds", "nan")), float(st.get("seconds_est", "nan"))
r = s / e
print("T4: S3 seconds / seconds_est = %.3f / %.3f = %.3f; band 0.70-1.35: %s" % (s, e, r, "IN (the review's values stand)" if 0.70 <= r <= 1.35 else "OUT (C scales W_U once by %.3f)" % r))
EOF
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/T4_D1_DONE
