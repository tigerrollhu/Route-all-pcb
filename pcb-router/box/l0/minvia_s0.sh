#!/bin/bash
# minvia_s0.sh [tag]: B's min-via S0 boards (coordinator 11-15; light, seven single-process runs, allowed beside the
# gate). classgap_s0.sh's OFF arm exactly (same tag fc51a6a, same loop, same env and unset list, the same HT-35
# boards.json), with PCBR_BGA_MINVIA=1 added (set after the unset list); PCBR_PAIR_CLASSGAP unset, PCBR_ROLES=interim.
# `ingest.py batch-ht <boards.json> $OUT --k9 <K9 root> --only <id> --no-drc`, one process per board, from the tag's
# router/py, nice 10, per-process XDG dirs. Out $PCBR_DATA/runs/pair/minvia_boards; then box/minvia_cmp.py against
# classgap_boards_off (record kinds, FILL under the 2 nm rule, VIAMIN rows per BGA region) and the pull archive
# /root/pcbr/tmp/minvia_pull.tgz (boards, judge, logs, ENV, rc, ingest_log, the check). Marker
# $PCBR_DATA/runs/pair/MINVIA_DONE (G)
. /root/pcbr/env.sh
T=${1:-fc51a6a-202611150500}; C=/root/pcbr/code/$T; X=/root/pcbr/bin/$T/pcbr; PY=/root/pcbr/venv/bin/python; P=$PCBR_DATA/runs/pair
K9=$PCBR_DATA/boards/hardtier_k9; G=/root/pcbr/tmp; BJ=$P/classgap_ht35_boards.json; O=$P/minvia_boards; OFF=$P/classgap_boards_off
IDS="H37_thunderscope-rev-5-3 H38_haasoscope-pro-adc-fpga-board H39_antmicro-com-express-7-baseboard H40_antmicro-jetson-orin-baseboard H41_antmicro-oculink-10gbe-adapter H42_antmicro-thunderbolt-10gbe-adapter H43_antmicro-kria-k26-devboard"
grep -q 'rc=0' $C/BUILD.done || { echo "build of $T: $(cat $C/BUILD.done)"; exit 1; }
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O/logs
grep -q "^tag=$T " $OFF/ENV.txt || { echo "classgap_boards_off is not at $T"; exit 1; }
{ echo "tag=$T commit $(grep -o '"commit": *"[0-9a-f]*"' $C/PACKAGE.json) start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
  echo "arm MINVIA: classgap_s0.sh's OFF arm + PCBR_BGA_MINVIA=1; PCBR_PAIR_CLASSGAP unset; PCBR_ROLES=interim; PCBR_EXE=$X ($(sha256sum $X | cut -c1-16)); K9 $K9; boards.json $BJ ($(sha256sum $BJ | cut -c1-16))"
  echo "unset: PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_BGA_MINVIA PCBR_VIP PCBR_A16 PCBR_KICAD_THREADS KICAD_CONFIG_HOME PCBR_PAIR_CLASSGAP, then PCBR_BGA_MINVIA=1"
  echo "reference: $OFF ($(head -n 1 $OFF/ENV.txt))"; } > $O/ENV.txt
one() {  # <id>
  local id=$1 w=$O/_xdg/${1:0:3} t0
  mkdir -p $w/config $w/cache
  [ -d $XDG_CONFIG_HOME/kicad ] && cp -a $XDG_CONFIG_HOME/kicad $w/config/ 2>/dev/null
  t0=$(date +%s)
  (cd $C/router/py && env -u PCBR_HUMAN_REF -u PCBR_ROLE_HUMAN -u PCBR_NECKS -u PCBR_BGA_MINVIA -u PCBR_VIP -u PCBR_A16 \
     -u PCBR_KICAD_THREADS -u KICAD_CONFIG_HOME -u PCBR_PAIR_CLASSGAP OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
     PCBR_ROLES=interim PCBR_EXE=$X XDG_CONFIG_HOME=$w/config XDG_CACHE_HOME=$w/cache PCBR_BGA_MINVIA=1 \
     nice -n 10 $PY ingest.py batch-ht $BJ $O --k9 $K9 --only $id --no-drc > $O/logs/${id:0:3}.log 2>&1
   echo "MINVIA $id rc=$? wall_s=$(( $(date +%s) - t0 ))" >> $O/rc.txt)
}
pids=""
for id in $IDS; do one $id & pids="$pids $!"; done
wait $pids
echo "done $(date -u +%FT%TZ): $(grep -c 'rc=0' $O/rc.txt) of 7 rc=0 load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
$PY -I $G/minvia_cmp.py $O $OFF $P/minvia_cmp > $P/minvia_cmp.log 2>&1
echo "cmp rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
cp -a $P/minvia_cmp $P/minvia_cmp.log $O/
cd $P && nice -n 10 tar -cf - minvia_boards/boards minvia_boards/judge minvia_boards/logs minvia_boards/ENV.txt \
  minvia_boards/rc.txt minvia_boards/ingest_log.jsonl minvia_boards/minvia_cmp minvia_boards/minvia_cmp.log 2>/dev/null | \
  nice -n 10 gzip -1 > $G/minvia_pull.tgz
echo "pull $(sha256sum $G/minvia_pull.tgz | cut -c1-64) files $(tar -tzf $G/minvia_pull.tgz | wc -l)" >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $P/MINVIA_DONE
