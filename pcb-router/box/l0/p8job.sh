#!/bin/bash
# p8job.sh <step>: V's P8 job, the S5 price rungs (MERGED §3 P8; coordinator-approved 11-15) at tag fd79fd0-202611142309.
# Tools T=/root/pcbr/p8_tools: p6_via.py + p8_rungs.py from judge e22015e, l0_table.py from a55aadb, score.py from router
# 1c85885 (py/score.py). Fully automatic, interim layer roles. Steps: smoke | full [workers, default 24] (detached by the caller, marker
# $O/run/DONE.json) | report (needs the P6 job's list dir). Env: env.sh; PCBR_HUMAN_REF / ROLE_HUMAN / NECKS / H_RETRY
# unset; BLAS / OMP 1; nice 5. During full the 1-min load average goes to $O/load.log every 10 min.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
P=/root/pcbr/venv/bin/python; T=/root/pcbr/p8_tools; R=$PCBR_DATA/runs/box; C=/root/pcbr/code/fd79fd0-202611142309
O=$R/p8rungs_fd79fd0; X=/root/pcbr/bin/fd79fd0-202611142309/pcbr
SETS="pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn"
COMMON="--code $C --pcbr $X --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --timeout 3600"
mkdir -p $O
loadlog() { while kill -0 $1 2>/dev/null; do echo "$(date -u +%FT%TZ) $2 $(cut -d' ' -f1 /proc/loadavg)" >> $O/load.log; sleep 600; done; }
case $1 in
  smoke)
    echo "tools $(sha256sum $T/*.py | cut -c1-16 | tr '\n' ' ')" >> $O/ENV.txt
    [ -s $O/smoke_ids.txt ] || { echo "no smoke_ids.txt"; exit 1; }
    nice -n 5 $P $T/p8_rungs.py run $R/pw679_fd79fd0_L0new $O/run --ids $O/smoke_ids.txt --workers 2 $COMMON > $O/smoke_driver.log 2>&1
    echo "smoke rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  full)
    W=${2:-24}
    echo "full start $(date -u +%FT%TZ) workers $W load $(cut -d' ' -f1 /proc/loadavg) cores $(nproc)" >> $O/ENV.txt
    nice -n 5 $P $T/p8_rungs.py run $R/pw679_fd79fd0_L0new $O/run --workers $W $COMMON > $O/run_driver.log 2>&1 &
    pid=$!; loadlog $pid p8 & wait $pid; echo "full rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  report)
    nice -n 5 $P $T/p8_rungs.py report $R --sets $SETS --p8 $O/run --code $C --list $R/p6via_fd79fd0/list --score $T \
      --md $O/P8_REPORT.md --json $O/P8_REPORT.json > $O/report.log 2>&1
    echo "report rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  *) echo "step?"; exit 2 ;;
esac
