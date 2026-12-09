#!/bin/bash
# pe1_smoke.sh [tag]: pe1_wall.sh's exact command and environment on H38, H37, H40 now, beside the running sets, to
# check the setup and the output against B's reference (esc_leak.py cmp on the PC) before the quiet slot. Not a
# timing: the walls are "under shared load". Out $R/pe1smoke_<s7>/pe1/<H>_pe1.*, outbox/pe1smoke_<s7>.tgz (G)
. /root/pcbr/env.sh
T=${1:-bde9bc4-202611150755}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/bin/$T/pcbr
BD=$PCBR_DATA/runs/pair/classgap_boards_off/boards; O=$R/pe1smoke_$s7; P=$O/pe1
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $P
echo "$(date -u +%FT%TZ) smoke, tag $T, pcbr sha256 $(sha256sum $X | cut -c1-16); not a timing (beside the running sets)" > $O/ENV.txt
for id in H38_haasoscope-pro-adc-fpga-board H37_thunderscope-rev-5-3 H40_antmicro-jetson-orin-baseboard; do h=${id%%_*}
  echo "$(date -u +%FT%TZ) $h start load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
  t0=$(date +%s.%N)
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 \
    $X pair $BD/$id/board.pcbr - $P/${h}_pe1.routes --report $P/${h}_pe1.txt --time-limit 0 > $P/${h}_pe1.out 2> $P/${h}_pe1.err
  rc=$?; t1=$(date +%s.%N); echo $rc > $P/${h}_pe1.exit
  echo "$(date -u +%FT%TZ) $h done rc=$rc wall $(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") s load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
  grep -E '^(RESULT|PROFWALL) ' $P/${h}_pe1.txt >> $O/ENV.txt
done
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/pe1smoke_$s7.tgz -C $R pe1smoke_$s7
sha256sum /root/pcbr/outbox/pe1smoke_$s7.tgz >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/PE1_SMOKE_DONE
