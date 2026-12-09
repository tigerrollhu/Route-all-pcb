#!/bin/bash
# item12_s0.sh: ITEM12 step 0, three zero-code probes (design\ITEM12_DECISION.md rows 0a / 0b / 0c; coordinator 11-15).
# Label of every output: "probe, not a reported row; S0 fc51a6a". Router bde9bc4 (the PE1 build of pe1_smoke / pe1_beside),
# PE1 environment: env -i, PCBR_PAIR_ESC=ball, the four thread vars = 1, --time-limit 0, no --threads; inputs
# classgap_boards_off (S0 fc51a6a-202611150500). One pcbr pair at a time, beside the sets; 5 s load + RSS samples per run.
# PCBR_PAIR_LOG=1 on every run, for the stderr line "pair: N jobs, lattice pitch P" (logging only; no routing input).
#   0a  H38, H41 with PCBR_PITCH=125000
#   0b  H42, H38, H37 with PCBR_PAIR_POPS1=599999
#   0c  H38 with a pre-route file of whole-layer LOPEN records for its inner signal layers (ids 1-8, LAYER type
#       signal, role P), in place of "-"
# Out R/item12_s0_bde9bc4; outbox/item12_s0_bde9bc4.tgz; marker R/ITEM12_S0_DONE (G)
. /root/pcbr/env.sh
T=bde9bc4-202611150755; R=$PCBR_DATA/runs/box; X=/root/pcbr/bin/$T/pcbr
BD=$PCBR_DATA/runs/pair/classgap_boards_off/boards; O=$R/item12_s0_bde9bc4
[ -e $O ] && { echo "exists $O"; exit 1; }
mkdir -p $O/0a $O/0b $O/0c || exit 1
echo "probe, not a reported row; S0 fc51a6a" > $O/LABEL.txt
{ echo "$(date -u +%FT%TZ) item12_s0.sh start; label: $(cat $O/LABEL.txt)"
  echo "pcbr $X sha256 $(sha256sum $X | cut -c1-64)"
  for h in H37 H38 H41 H42; do d=$(ls -d $BD/${h}_*); echo "$h $(basename $d) board.pcbr sha256 $(sha256sum $d/board.pcbr | cut -c1-64)"; done
} >> $O/ENV.txt
# 0c's stub: PCBR-ROUTES 1, SOURCE = H38's board hash (as in its PE1 routes), LOPEN <id> - for ids 1-8, END
S=$O/0c/H38_t3stub.routes
{ echo "PCBR-ROUTES 1"; echo "SOURCE c4733d269a7ab7ac"; echo "STAGE t3stub"
  for l in 1 2 3 4 5 6 7 8; do echo "LOPEN $l -"; done; echo "END"; } > $S
echo "0c stub $S sha256 $(sha256sum $S | cut -c1-64); H38 LAYER records:" >> $O/ENV.txt
grep '^LAYER ' $(ls -d $BD/H38_*)/board.pcbr >> $O/ENV.txt
probe_one() { # step board pre-route extra-env...
  st=$1; h=$2; pre=$3; shift 3
  d=$(ls -d $BD/${h}_*); P=$O/$st; b=${h}_$st
  echo "$(date -u +%FT%TZ) $st $h start; extra env [$*]; pre-route $pre; load $(cut -d' ' -f1-3 /proc/loadavg); run_set drivers $(pgrep -fc 'run_set.py run')" >> $O/ENV.txt
  t0=$(date +%s.%N)
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 PCBR_PAIR_LOG=1 "$@" \
    $X pair $d/board.pcbr $pre $P/$b.routes --report $P/$b.txt --time-limit 0 > $P/$b.out 2> $P/$b.err &
  pid=$!
  while kill -0 $pid 2> /dev/null; do
    echo "$(date -u +%FT%TZ) $(cut -d' ' -f1,4 /proc/loadavg) rss_kb $(ps -o rss= -p $pid) drivers $(pgrep -fc 'run_set.py run')" >> $P/load_$h.txt
    sleep 5
  done
  wait $pid; rc=$?; t1=$(date +%s.%N); echo $rc > $P/$b.exit
  echo "$(date -u +%FT%TZ) $st $h done rc=$rc wall $(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") s; load $(cut -d' ' -f1-3 /proc/loadavg); pitch line: $(grep -m1 'lattice pitch' $P/$b.err)" >> $O/ENV.txt
}
probe_one 0a H38 - PCBR_PITCH=125000
probe_one 0a H41 - PCBR_PITCH=125000
probe_one 0b H42 - PCBR_PAIR_POPS1=599999
probe_one 0b H38 - PCBR_PAIR_POPS1=599999
probe_one 0b H37 - PCBR_PAIR_POPS1=599999
probe_one 0c H38 $S
echo "$(date -u +%FT%TZ) item12_s0.sh end" >> $O/ENV.txt
(cd $O && find . -type f | sort | while read f; do echo "$(sha256sum "$f" | cut -c1-64) $f"; done) > $R/item12_s0_bde9bc4_SHA256.txt
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/item12_s0_bde9bc4.tgz -C $R item12_s0_bde9bc4 item12_s0_bde9bc4_SHA256.txt
sha256sum /root/pcbr/outbox/item12_s0_bde9bc4.tgz; stat -c %s /root/pcbr/outbox/item12_s0_bde9bc4.tgz
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/ITEM12_S0_DONE
