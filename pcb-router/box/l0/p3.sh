#!/bin/bash
# p3.sh: MERGED.md P3 (coordinator 11-15; user-approved plan): noise band, seeds, price sensitivity at L0's commit
# fd79fd0-202611142309 with L0's NEW arm env (l0_start.sh: PCBR_S3_ADAPT=0, PCBR_A16=0, PCBR_H_RETRY / HUMAN_REF /
# ROLE_HUMAN / NECKS unset, judge at its defaults, timeouts 900 / 3600 s) and layout (PW-679 8 workers x 4 threads,
# PW-M 6 x 4). Full pipeline runs, S6 repair included. Fully automatic, interim layer roles.
# Arms: PCBR_SEED0=1 / 2 on PW-679 and PW-M; PCBR_LAMBDA_FREE_MM=25 / 100 on PW-679 (pipeline.py passes it to S5 as
# PCBR_LAMBDA_NM, the same price; checked per row by p3_report.py's env record). The six sets start together: 44
# workers, against L0's 42 (its three PW-679 arms and, from 35 min in, its three PW-M arms ran at once; load 15-19).
# Coordinator 11-15: P3 runs beside gate2 and L1 at nice 0 (memory checked first, box/l0/chk15.sh); its time sums are
# labelled "under shared load (~N/92)", N = the mean of load.log's samples, and c5 / cap readings from them are provisional.
# Report: /root/pcbr/p3_tools/p3_report.py -> $R/p3_fd79fd0/P3_REPORT.md / .json. Marker $R/P3_fd79fd0_DONE.
. /root/pcbr/env.sh
T=fd79fd0-202611142309; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; O=$R/p3_fd79fd0; TL=/root/pcbr/p3_tools
PY=/root/pcbr/venv/bin/python
[ -f /root/pcbr/code/$T/BUILD.done ] || { echo "tag $T not built"; exit 1; }
S679="pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100"; SM="pwm36_fd79fd0_P3s1 pwm36_fd79fd0_P3s2"
for s in $S679 $SM; do [ -e $R/$s ] && { echo "exists $s"; exit 1; }; done
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_SEED0 PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM
{ echo "P3 start $(date -u +%FT%TZ) tag $T load $(cut -d' ' -f1-3 /proc/loadavg)"; env | grep '^PCBR' | sort
  sha256sum $TL/*.py | cut -c1-16,65-; } > $O/ENV.txt
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
bash $X start pw679_fd79fd0_P3s1 q5_pcbworld_679 8 4 $common --env PCBR_SEED0=1
bash $X start pw679_fd79fd0_P3s2 q5_pcbworld_679 8 4 $common --env PCBR_SEED0=2
bash $X start pw679_fd79fd0_P3l25 q5_pcbworld_679 8 4 $common --env PCBR_LAMBDA_FREE_MM=25
bash $X start pw679_fd79fd0_P3l100 q5_pcbworld_679 8 4 $common --env PCBR_LAMBDA_FREE_MM=100
bash $X start pwm36_fd79fd0_P3s1 q_pwm 6 4 $common --env PCBR_SEED0=1
bash $X start pwm36_fd79fd0_P3s2 q_pwm 6 4 $common --env PCBR_SEED0=2
echo "six sets started $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
n=0
for s in $S679 $SM; do
  while [ ! -s $R/$s/DONE.json ]; do
    [ $((n % 10)) -eq 0 ] && echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) waiting $s" >> $O/load.log
    n=$((n + 1)); sleep 60
  done
  echo "$s done $(date -u +%FT%TZ)" >> $O/ENV.txt
done
LD=$(awk '{s += $3; n++} END {if (n) printf "%.0f", s / n}' $O/load.log)
echo "mean load over the run (load.log) $LD of 92" >> $O/ENV.txt
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 nice -n 5 $PY $TL/p3_report.py $R --code /root/pcbr/code/$T --score $TL --tools $TL \
  --time-label "under shared load (~$LD/92)" \
  --l0 pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn --l0m pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn \
  --seeds pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 --seeds-m pwm36_fd79fd0_P3s1 pwm36_fd79fd0_P3s2 \
  --price pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100 --md $O/P3_REPORT.md --json $O/P3_REPORT.json > $O/report.log 2>&1
echo "report rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/P3_fd79fd0_DONE
