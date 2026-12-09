#!/bin/bash
# stop l0_start.sh's wait loop (exact PID, checked by its command line), then start l0_pwm_now.sh detached
OLDPID=$1; T=$2; s7=${T%%-*}
cl=$(tr '\0' ' ' < /proc/$OLDPID/cmdline 2>/dev/null)
case "$cl" in
  "bash /root/pcbr/tmp/l0_start.sh $T "*) kill $OLDPID; echo "sent TERM to $OLDPID ($cl)";;
  *) echo "pid $OLDPID is not l0_start.sh ($cl); nothing started"; exit 1;;
esac
for i in $(seq 1 40); do [ -e /proc/$OLDPID ] || break; sleep 1; done
[ -e /proc/$OLDPID ] && { echo "l0_start.sh still alive after 40 s; nothing started"; exit 1; }
echo "l0_start.sh gone"
setsid nohup bash /root/pcbr/tmp/l0_pwm_now.sh $T > /root/pcbr/data/runs/box/L0_${s7}_pwm_now.out 2>&1 < /dev/null &
sleep 20
cat /root/pcbr/data/runs/box/L0_${s7}_pwm_now.out
