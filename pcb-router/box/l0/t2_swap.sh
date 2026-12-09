#!/bin/bash
# t2_swap.sh: replace the queued T2 driver (G, 11-15 ~19:00Z, the checker's caveat on PCBR_F_TAU0): stop the first
# queue (t2_box.sh, PID given) by its exact PID while it waits for P5 (no set started), keep its copy as
# t2_box_v1.sh and t2_pair.py as t2_pair_v1.py (moves, nothing deleted), put the v2 files in place; then write
# R/LEAKWL_T1_CHECK_PASS (coordinator's word). The v2 driver is launched separately after its commit.
R=/root/pcbr/data/runs/box; G=/root/pcbr/tmp; P=${1:?pid of the queued t2_box.sh}
a=$(tr '\0' ' ' < /proc/$P/cmdline 2>/dev/null)
[ "$a" = "bash /root/pcbr/tmp/t2_box.sh e4262d1-T2-202611151850 " ] || { echo "$P is not the queued t2_box.sh: [$a]"; exit 1; }
for q in pw679 pwm36; do for x in T2off T2on; do [ -e $R/${q}_e4262d1_$x ] && { echo "a T2 set exists: stop"; exit 1; }; done; done
kill $P; sleep 2; [ -d /proc/$P ] && { echo "$P still alive"; exit 1; }
echo "$(date -u +%FT%TZ) first T2 queue stopped by its PID $P (no set started); v2 replaces it (t2_swap.sh)" >> $R/t2_e4262d1/ENV.txt
mv $G/t2_box.sh $G/t2_box_v1.sh; mv $G/t2_pair.py $G/t2_pair_v1.py
mv $G/t2_box_v2.sh.new $G/t2_box.sh; mv $G/t2_pair_v2.py.new $G/t2_pair.py
bash -n $G/t2_box.sh && /root/pcbr/venv/bin/python -m py_compile $G/t2_pair.py && echo "v2 syntax ok"
sha256sum $G/t2_box.sh $G/t2_pair.py $G/t2_box_v1.sh $G/t2_pair_v1.py | cut -c1-16
[ -e $R/LEAKWL_T1_CHECK_PASS ] && { echo "exists LEAKWL_T1_CHECK_PASS"; exit 1; }
echo "PASS t=$(date -u +%FT%TZ): LEAKWL T1 independent check passed (judge d75befa); PCBR_F_TAU0 check passed (judge 3fd92a7, router e4262d1); written by G on the coordinator's word" > $R/LEAKWL_T1_CHECK_PASS
cat $R/LEAKWL_T1_CHECK_PASS
