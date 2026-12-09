#!/bin/bash
# jitter_h02_g.sh <tag> <suffix>: the H02 part of A's jitter_box.sh alone (G, 11-15): in _r3 the fill step of H02 ended
# rc -11 (SIGSEGV) in 2 of 4 runs (fix run 0, base run 0; board.pcbr without the fill), in _r2 in 0 of 4. Same call as
# jitter_box_g.sh's H02 line (fix 3 runs + base 1, --box = A's PC fix board.pcbr, every run's board.pcbr kept, nice 10,
# own XDG copy), no PW shards beside it. Out $PCBR_DATA/runs/box/jit_<tag><suffix>, outbox jit_<tag><suffix>.tgz,
# marker JIT_<tag><suffix>_DONE.
. /root/pcbr/env.sh
T=$1; SUF=$2; C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python; KPY=/usr/bin/python3; J=/root/pcbr/tmp/jit
K9=$PCBR_DATA/boards/hardtier_k9; O=$PCBR_DATA/runs/box/jit_$T$SUF; W=/root/pcbr/tmp/jitwork_$T$SUF; ING=$C/router/py/ingest.py
[ -n "$T" ] && [ -n "$SUF" ] || { echo "usage: jitter_h02_g.sh <tag> <suffix>"; exit 2; }
[ -e $O ] && { echo "exists $O"; exit 1; }
(cd $J && sha256sum -c SHA256SUMS) || { echo "input check failed"; exit 1; }
grep -q 'def kicad_one_thread' $ING || { echo "$ING has no kicad_one_thread"; exit 1; }
mkdir -p $O/logs; rm -rf $W; mkdir -p $W/xdgh/config $W/xdgh/cache
cp -a $XDG_CONFIG_HOME/kicad $W/xdgh/config/
{ echo "tag=$T H02 only, start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
  sha256sum $ING $J/lk_jitter.py $J/lk_jitter_sum.py | cut -c1-16,65-; } > $O/ENV.txt
XDG_CONFIG_HOME=$W/xdgh/config XDG_CACHE_HOME=$W/xdgh/cache nice -n 10 $PY $J/lk_jitter.py H02 $ING $O/rows_h02.jsonl \
  $W/h02 --roles merged --mode one --runs 3 --base-runs 1 --box $J/h02_pc_fix --keep $O/h02_keep --keep-all \
  --boards $K9 --kpy $KPY > $O/logs/h02.log 2>&1
echo "h02 rc=$? $(date -u +%FT%TZ)" > $O/rc.txt
$PY $J/lk_jitter_sum.py $O/rows_h02.jsonl > $O/SUM_h02.txt 2>&1
(cd $O/h02_keep && sha256sum * > SHA256SUMS_keep.txt)
echo "end $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
rm -rf $W
cd $PCBR_DATA/runs/box && tar -czf /root/pcbr/outbox/jit_$T$SUF.tgz jit_$T$SUF
sha256sum /root/pcbr/outbox/jit_$T$SUF.tgz > /root/pcbr/outbox/jit_$T$SUF.tgz.sha256
echo "rc=0 t=$(date -u +%FT%TZ)" > $PCBR_DATA/runs/box/JIT_${T}${SUF}_DONE
cat $O/SUM_h02.txt
