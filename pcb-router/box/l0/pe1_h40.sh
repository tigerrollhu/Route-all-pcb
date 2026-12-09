#!/bin/bash
# pe1_h40.sh: H40's beside run now, whatever the load (pe1_beside.sh waited for load1 <= 10 while gate2's PW-M arms
# run; stopped by its PID so H40 does not land in T4's slot later). Same command and environment as pe1_beside.sh,
# 5 s load samples; into $R/pe1beside_bde9bc4 (H38, H37 there already). Then box/pe1_readout.py over the beside and smoke
# dirs -> PE1_READOUT.txt; outbox/pe1beside_bde9bc4.tgz; marker $R/PE1_BESIDE_DONE (G)
. /root/pcbr/env.sh
T=bde9bc4-202611150755; s7=bde9bc4; R=$PCBR_DATA/runs/box; X=/root/pcbr/bin/$T/pcbr
BD=$PCBR_DATA/runs/pair/classgap_boards_off/boards; O=$R/pe1beside_$s7; P=$O/pe1; id=H40_antmicro-jetson-orin-baseboard; h=H40
[ -e $P/${h}_pe1.txt ] || [ -e $O/load_$h.txt ] && { echo "H40 already there"; exit 1; }
OTHER='run_set.py run|rejudge_l0.py|m5c_judge.py|abj_humans.py|ingest.py|tune_m6.py|run_judge.py|pcbr detail|cargo'
echo "$(date -u +%FT%TZ) pe1_beside.sh stopped by its PID while it waited for load1 <= 10 (gate2's PW-M arms); H40 by pe1_h40.sh now, whatever the load" >> $O/ENV.txt
echo "$(date -u +%FT%TZ) $h start, load $(cut -d' ' -f1-3 /proc/loadavg), run_set drivers $(pgrep -fc 'run_set.py run')" >> $O/ENV.txt
( while :; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1,4 /proc/loadavg) other $(pgrep -fc "$OTHER") pair $(pgrep -fc 'pcbr pair') drivers $(pgrep -fc 'run_set.py run')" >> $O/load_$h.txt; sleep 5; done ) &
LP=$!
t0=$(date +%s.%N)
env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 \
  $X pair $BD/$id/board.pcbr - $P/${h}_pe1.routes --report $P/${h}_pe1.txt --time-limit 0 > $P/${h}_pe1.out 2> $P/${h}_pe1.err
rc=$?; t1=$(date +%s.%N); kill $LP; echo $rc > $P/${h}_pe1.exit
echo "$(date -u +%FT%TZ) $h done rc=$rc wall $(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") s, load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
/root/pcbr/venv/bin/python /root/pcbr/tmp/pe1_readout.py $O $R/pe1smoke_$s7 > $O/PE1_READOUT.txt 2>&1
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/pe1beside_$s7.tgz -C $R pe1beside_$s7 pe1smoke_$s7
sha256sum /root/pcbr/outbox/pe1beside_$s7.tgz >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/PE1_BESIDE_DONE
