#!/bin/bash
# classgap_s0.sh <tag>: B's class-gap S0 boards (coordinator 11-15; light, spare slots, no quiet box needed). The 7
# HT-P boards, `ingest.py batch-ht <HT-35 boards.json> $OUT --k9 <K9 root> --only <id> --no-drc`, one process per
# board, from the tag's router/py, nice 10; OPENBLAS / OMP = 1, PCBR_ROLES=interim, PCBR_EXE = the tag's pcbr (S0's
# PAIRGEO `pcbr length`); PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_BGA_MINVIA PCBR_VIP PCBR_A16
# PCBR_KICAD_THREADS KICAD_CONFIG_HOME unset; per-process XDG_CONFIG_HOME / XDG_CACHE_HOME (a copy of the box's KiCad
# config), as e1_m6.sh / run_judge.py do. Arms: ON = PCBR_PAIR_CLASSGAP=1 -> $PCBR_DATA/runs/pair/classgap_boards;
# OFF = unset -> .../classgap_boards_off. boards.json = baseline/q2_hard10.json + q4_hard_rest.json of the tag (HT-35).
# Then box/classgap_cmp.py ON against OFF. Marker $PCBR_DATA/runs/pair/CLASSGAP_DONE (G)
. /root/pcbr/env.sh
T=$1; C=/root/pcbr/code/$T; X=/root/pcbr/bin/$T/pcbr; PY=/root/pcbr/venv/bin/python; P=$PCBR_DATA/runs/pair
K9=$PCBR_DATA/boards/hardtier_k9; G=/root/pcbr/tmp
IDS="H37_thunderscope-rev-5-3 H38_haasoscope-pro-adc-fpga-board H39_antmicro-com-express-7-baseboard H40_antmicro-jetson-orin-baseboard H41_antmicro-oculink-10gbe-adapter H42_antmicro-thunderbolt-10gbe-adapter H43_antmicro-kria-k26-devboard"
while [ ! -f $C/BUILD.done ]; do sleep 20; done
grep -q 'rc=0' $C/BUILD.done || { echo "build of $T: $(cat $C/BUILD.done)"; exit 1; }
ON=$P/classgap_boards; OFF=$P/classgap_boards_off
for d in $ON $OFF; do [ -e $d ] && { echo "exists $d"; exit 1; }; mkdir -p $d/logs; done
BJ=$P/classgap_ht35_boards.json
$PY - $C $BJ $IDS <<'EOF'
import json, os, sys
code, bj, ids = sys.argv[1], sys.argv[2], sys.argv[3:]
q = []
for n in ("q2_hard10.json", "q4_hard_rest.json"):
    q += json.load(open(os.path.join(code, "baseline", n)))
json.dump(q, open(bj, "w"), indent=1)
have = {x["id"] for x in q}
print(len(q), "HT-35 boards; the 7 present:", all(i in have for i in ids))
EOF
for O in $ON $OFF; do
  { echo "tag=$T commit $(grep -o '"commit": *"[0-9a-f]*"' $C/PACKAGE.json) start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
    echo "arm $([ $O = $ON ] && echo 'ON: PCBR_PAIR_CLASSGAP=1' || echo 'OFF: PCBR_PAIR_CLASSGAP unset'); PCBR_ROLES=interim; PCBR_EXE=$X ($(sha256sum $X | cut -c1-16)); K9 $K9; boards.json $BJ"
    echo "unset: PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_BGA_MINVIA PCBR_VIP PCBR_A16 PCBR_KICAD_THREADS KICAD_CONFIG_HOME"; } > $O/ENV.txt
done
one() {  # <ON|OFF> <id>
  local arm=$1 id=$2 O cg w
  if [ $arm = ON ]; then O=$ON; cg="PCBR_PAIR_CLASSGAP=1"; else O=$OFF; cg=""; fi
  w=$O/_xdg/${id:0:3}; mkdir -p $w/config $w/cache
  [ -d $XDG_CONFIG_HOME/kicad ] && cp -a $XDG_CONFIG_HOME/kicad $w/config/ 2>/dev/null
  local t0=$(date +%s)
  (cd $C/router/py && env -u PCBR_HUMAN_REF -u PCBR_ROLE_HUMAN -u PCBR_NECKS -u PCBR_BGA_MINVIA -u PCBR_VIP -u PCBR_A16 \
     -u PCBR_KICAD_THREADS -u KICAD_CONFIG_HOME -u PCBR_PAIR_CLASSGAP OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
     PCBR_ROLES=interim PCBR_EXE=$X XDG_CONFIG_HOME=$w/config XDG_CACHE_HOME=$w/cache $cg \
     nice -n 10 $PY ingest.py batch-ht $BJ $O --k9 $K9 --only $id --no-drc > $O/logs/${id:0:3}.log 2>&1
   echo "$arm $id rc=$? wall_s=$(( $(date +%s) - t0 ))" >> $O/rc.txt)
}
pids=""
for id in $IDS; do one ON $id & pids="$pids $!"; one OFF $id & pids="$pids $!"; done
wait $pids
for O in $ON $OFF; do echo "done $(date -u +%FT%TZ): $(grep -c 'rc=0' $O/rc.txt) of 7 rc=0" >> $O/ENV.txt; done
{ for id in $IDS; do echo "$id ON $(grep -c 'implicit:class_dp' $ON/boards/$id/board.pcbr) OFF $(grep -c 'implicit:class_dp' $OFF/boards/$id/board.pcbr)"; done; } > $P/classgap_grep.txt
$PY $G/classgap_cmp.py $ON $OFF $P/classgap_cmp > $P/classgap_cmp.log 2>&1
echo "rc=0 t=$(date -u +%FT%TZ)" > $P/CLASSGAP_DONE
