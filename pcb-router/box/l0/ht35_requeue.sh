#!/bin/bash
# ht35_requeue.sh: stop the first HT-35 gate driver by its exact PID 197346 and queue roles_ht35b.sh with the same
# arguments (coordinator 11-15 ~22:20Z: the gate's start also waits for the P5 v7 listing's marker). Guards: PID
# 197346's command line is exactly the queued gate's; T2_e4262d1_DONE does not exist yet (so the driver is still in
# its first wait: no tag unpacked, no set, no build); its out dir holds only ENV.txt with its one queue line;
# vip7_p5.sh is queued (its ENV.txt exists, no marker). Owner G.
R=/root/pcbr/data/runs/box; T=9c73490-202611151253
SHA=f2672470b4070466def172f5c1697755a8e7ba9ba499c03017d86d7f7c779d7b; JG=839caa69bd8e5719842628798e5e3d45f886cac2
EXP="bash /root/pcbr/tmp/roles_ht35.sh $T $SHA $JG"; O=$R/roles_ht35_$T
args=$(ps -o args= -p 197346)
[ "$args" = "$EXP" ] || { echo "PID 197346 is not the queued gate: '$args'"; exit 1; }
[ -e $R/T2_e4262d1_DONE ] && { echo "T2_e4262d1_DONE exists: the gate may be past its first wait"; exit 1; }
[ "$(ls $O)" = "ENV.txt" ] && [ "$(grep -c . $O/ENV.txt)" = 1 ] || { echo "the gate's dir holds more than its queue line"; ls -la $O; exit 1; }
[ -e /root/pcbr/code/$T ] && { echo "the tag is unpacked"; exit 1; }
[ -s $R/vip7_P5_f8a1aa4_ro/ENV.txt ] && [ ! -e $R/VIP7_P5_f8a1aa4_DONE ] || { echo "vip7_p5.sh is not queued"; exit 1; }
[ -e $R/roles_ht35b_$T ] && { echo "exists roles_ht35b_$T"; exit 1; }
echo "$(date -u +%FT%TZ) stopping PID 197346: $args"
kill 197346
for i in 1 2 3 4 5; do ps -p 197346 > /dev/null || break; sleep 1; done
ps -p 197346 > /dev/null && { echo "PID 197346 still alive"; exit 1; }
echo "$(date -u +%FT%TZ) PID 197346 gone; its dir $O kept as it was"
cd /root; setsid nohup bash /root/pcbr/tmp/roles_ht35b.sh $T $SHA $JG > /root/pcbr/tmp/roles_ht35b.out 2>&1 < /dev/null &
echo "$(date -u +%FT%TZ) queued roles_ht35b.sh, PID $!"
sleep 3
ps -o pid,ppid,etime,args -p $!
cat $R/roles_ht35b_$T/ENV.txt; cat /root/pcbr/tmp/roles_ht35b.out
