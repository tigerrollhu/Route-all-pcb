#!/bin/bash
# l0_pwm_now.sh <tag>: L0's PW-M arms now, beside the running PW-679 arms (coordinator 11-15 ~06:55Z): the three arms at
# once, 6 workers x 4 threads, the same arguments as l0_start.sh's PW-M step (which is no longer running).
# Load guard (coordinator): while the 1-min load average is above 80, no new PW-M board starts: the three PW-M drivers
# (exact PIDs from driver.pid) get SIGSTOP, running boards are not touched (their own processes keep running); SIGCONT
# when the load is below 70. Every pause is logged in $R/L0_<s7>_loadguard.log.
# Ends with the marker $R/L0_<s7>_DONE once all six sets have DONE.json.
. /root/pcbr/env.sh
T=$1; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; LG=$R/L0_${s7}_loadguard.log
[ -f /root/pcbr/code/$T/BUILD.done ] || { echo "tag $T not built"; exit 1; }
for a in old new newn; do [ -e $R/pwm36_${s7}_L0$a ] && { echo "exists pwm36_${s7}_L0$a"; exit 1; }; done
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
bash $X start pwm36_${s7}_L0old q_pwm 6 4 $common --env PCBR_HUMAN_REF=1
bash $X start pwm36_${s7}_L0new q_pwm 6 4 $common
bash $X start pwm36_${s7}_L0newn q_pwm 6 4 $common --env PCBR_NECKS=0
echo "$(date -u +%FT%TZ) PW-M arms started (load $(cut -d' ' -f1-3 /proc/loadavg))" | tee -a $LG
pids=""
for a in old new newn; do
  p=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["pid"])' $R/pwm36_${s7}_L0$a/driver.pid)
  pids="$pids $p"
done
echo "PW-M driver pids:$pids" >> $LG
paused=0
alldone() { for s in "$@"; do [ -s $R/$s/DONE.json ] || return 1; done; return 0; }
while ! alldone pwm36_${s7}_L0old pwm36_${s7}_L0new pwm36_${s7}_L0newn; do
  l=$(cut -d' ' -f1 /proc/loadavg)
  if [ $paused = 0 ] && awk -v l=$l 'BEGIN{exit !(l > 80)}'; then
    for p in $pids; do kill -STOP $p 2>/dev/null; done; paused=1
    echo "$(date -u +%FT%TZ) load $l > 80: PW-M drivers paused (no new boards)" >> $LG
  elif [ $paused = 1 ] && awk -v l=$l 'BEGIN{exit !(l < 70)}'; then
    for p in $pids; do kill -CONT $p 2>/dev/null; done; paused=0
    echo "$(date -u +%FT%TZ) load $l < 70: PW-M drivers resumed" >> $LG
  fi
  sleep 10
done
[ $paused = 1 ] && for p in $pids; do kill -CONT $p 2>/dev/null; done
echo "$(date -u +%FT%TZ) PW-M arms done" >> $LG
while ! alldone pw679_${s7}_L0old pw679_${s7}_L0new pw679_${s7}_L0newn; do sleep 30; done
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/L0_${s7}_DONE
