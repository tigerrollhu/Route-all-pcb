#!/bin/bash
# p6job.sh <step>: V's P6 jobs at tag fd79fd0-202611142309 (coordinator-approved 11-15; tools in /root/pcbr/p6via_tools:
# p6_via.py at 5a964f8, l0_table.py at a55aadb). Fully automatic, interim layer roles. Steps:
#   list | smoke | full | report          (via half; full is detached by the caller, marker $O/run/DONE.json)
#   open | open_report                     (open-half repeat; marker $O/open/DONE.json)
# Env: env.sh; PCBR_HUMAN_REF / ROLE_HUMAN / NECKS / H_RETRY unset; BLAS / OMP 1; nice 5. During full / open the 1-min
# load average is logged at start and every 10 min to $O/load.log.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
P=/root/pcbr/venv/bin/python; S=/root/pcbr/p6via_tools/p6_via.py; R=$PCBR_DATA/runs/box; C=/root/pcbr/code/fd79fd0-202611142309
O=$R/p6via_fd79fd0; X=/root/pcbr/bin/fd79fd0-202611142309/pcbr
SETS="pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn"
COMMON="--code $C --pcbr $X --threads 4 --budget 60 --s5 60 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --timeout 2400"
mkdir -p $O
loadlog() { while kill -0 $1 2>/dev/null; do echo "$(date -u +%FT%TZ) $2 $(cut -d' ' -f1 /proc/loadavg)" >> $O/load.log; sleep 600; done; }
case $1 in
  list)
    echo "list start $(date -u +%FT%TZ) $(sha256sum $S /root/pcbr/p6via_tools/l0_table.py | cut -c1-16 | tr '\n' ' ')" >> $O/ENV.txt
    nice -n 5 $P $S list $R --sets $SETS --code $C --out $O/list > $O/list_stdout.txt 2>&1; echo "list rc=$?" >> $O/ENV.txt ;;
  smoke)
    head -2 $O/list/via_fail_ids.txt > $O/smoke_ids.txt
    nice -n 5 $P $S run $R/pw679_fd79fd0_L0new $O/run --ids $O/smoke_ids.txt --workers 2 $COMMON > $O/smoke_driver.log 2>&1
    echo "smoke rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  full)
    echo "full start $(date -u +%FT%TZ)" >> $O/ENV.txt
    nice -n 5 $P $S run $R/pw679_fd79fd0_L0new $O/run --ids $O/list/via_fail_ids.txt --workers 12 $COMMON > $O/run_driver.log 2>&1 &
    pid=$!; loadlog $pid via & wait $pid; echo "full rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  report)
    nice -n 5 $P $S report $R --sets $SETS --p6 $O/run --code $C --list $O/list --md $O/P6_VIA_REPORT.md --json $O/P6_VIA_REPORT.json > $O/report.log 2>&1
    echo "report rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  open)
    echo "open start $(date -u +%FT%TZ)" >> $O/ENV.txt
    nice -n 5 $P $S run $R/pw679_fd79fd0_L0new $O/open --ids $O/list/open_1_5_ids.txt --mode open --workers 12 \
      --code $C --pcbr $X --threads 4 --s5 60 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0 --timeout 2400 > $O/open_driver.log 2>&1 &
    pid=$!; loadlog $pid open & wait $pid; echo "open rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  open_report)
    nice -n 5 $P $S report $R --sets $SETS --p6 $O/open --code $C --list $O/list --mode open --md $O/P6_OPEN_L0_REPORT.md \
      --json $O/P6_OPEN_L0_REPORT.json > $O/open_report.log 2>&1
    echo "open_report rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt ;;
  *) echo "step?"; exit 2 ;;
esac
