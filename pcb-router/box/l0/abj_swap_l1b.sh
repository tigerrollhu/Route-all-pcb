#!/bin/bash
# abj_swap_l1b.sh <abj_go_l1.sh pid> <tar sha256>: the L1 cut (coordinator 11-15: L1 drops its OLD arm). While L1 has
# not started: (1) l1.sh is replaced by l1.sh.new (NEW and NEW-N only, and it waits for P3's end), the old one kept as
# l1_v1.sh; chain3.sh (running) calls l1.sh only after gate2, so it picks up the new file; (2) the armed abj_go_l1.sh
# (still waiting for L1) is stopped by its exact PID, its EXIT trap's ABJ_L1_DONE removed (logged first), and
# abj_go_l1b.sh (L1's four sets, same dev tree) started detached. Log $R/ABJ_SWAP.log (G)
R=/root/pcbr/data/runs/box; G=/root/pcbr/tmp; P=$1; TSHA=$2; L=$R/ABJ_SWAP.log
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $L; }
[ -n "$TSHA" ] || { echo "usage: abj_swap_l1b.sh <pid> <sha256>"; exit 2; }
[ -s $R/L1_05a3269_DONE ] && { log "L1 already done: not swapping"; exit 1; }
[ -e $R/l1_05a3269 ] && { log "L1 has started (l1_05a3269 exists): not swapping"; exit 1; }
pgrep -f "^bash $G/l1.sh" > /dev/null && { log "l1.sh is running: not swapping"; exit 1; }
for f in l1.sh.new abj_go_l1b.sh; do bash -n $G/$f || { log "syntax error in $f"; exit 1; }; done
args=$(ps -o args= -p $P)
case "$args" in "bash $G/abj_go_l1.sh "*) ;; *) log "pid $P is not abj_go_l1.sh: $args"; exit 1 ;; esac
[ -n "$(pgrep -P $P -f 'rejudge_l0|judge_fields|abj_humans|abj_cmp')" ] && { log "abj_go_l1.sh is past its wait"; exit 1; }
# 1. l1.sh
cp -p $G/l1.sh $G/l1_v1.sh && mv -f $G/l1.sh.new $G/l1.sh || exit 1
log "l1.sh replaced: $(sha256sum $G/l1.sh | cut -c1-16) (was $(sha256sum $G/l1_v1.sh | cut -c1-16), kept as l1_v1.sh)"
# 2. abj_go_l1.sh -> abj_go_l1b.sh
kids=$(pgrep -P $P | tr '\n' ' ')
kill $P && log "abj_go_l1.sh pid $P stopped (children $kids)"
n=0; while ps -o pid= -p $P > /dev/null && [ $n -lt 75 ]; do sleep 1; n=$((n + 1)); done
ps -o pid= -p $P > /dev/null && { log "pid $P still alive after 75 s"; exit 1; }
log "pid $P gone after ${n} s"
for k in $kids; do [ "$(ps -o comm= -p $k)" = sleep ] && kill $k && log "its sleep $k stopped"; done
[ -f $R/ABJ_L1_DONE ] && { log "ABJ_L1_DONE from the stopped script: $(cat $R/ABJ_L1_DONE); removed"; rm -f $R/ABJ_L1_DONE; }
cd /root && setsid nohup bash $G/abj_go_l1b.sh $G/judge_A_1115e.tar $TSHA dev_e 12 > $R/abj_go_l1b.out 2>&1 < /dev/null &
sleep 8
q=$(pgrep -f "^bash $G/abj_go_l1b.sh")
log "abj_go_l1b.sh pid ${q:-NONE} start $(ps -o lstart= -p $q 2>/dev/null)"
cat $R/abj_dev_e_l1/ENV.txt; cat $R/abj_go_l1b.out; ls $R/abj_dev_e_l1
grep -c '^same ' $R/abj_dev_e_l1/tar_compare.txt | sed 's/^/package files byte-equal: /'
[ -f $R/ABJ_L1_DONE ] && echo "WARNING ABJ_L1_DONE present: $(cat $R/ABJ_L1_DONE)"
exit 0
