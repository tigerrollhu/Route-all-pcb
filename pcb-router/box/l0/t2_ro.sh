#!/bin/bash
# t2_ro.sh: LEAKWL T2's read-out (section 4.19) -- before R/T2_e4262d1_DONE: rows per set and the driver's ENV tail;
# after it: the marker, the F record guard (T2_PAIR_<q>.md, FGUARD_FAIL if any), on-vs-off credit (T2_CREDIT_<q>.md),
# each arm against L0 NEW, gen_readout's whole-list (4x) and coverage lines; then a pack of the read-out dir and the
# four sets' rows -> outbox/t2_e4262d1_ro.tgz (G)
R=/root/pcbr/data/runs/box; O=$R/t2_e4262d1_q2; P=/root/pcbr/outbox/t2_e4262d1_ro.tgz
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
for q in pw679 pwm36; do for a in T2off T2on; do s=${q}_e4262d1_$a; [ -d $R/$s ] && echo "$s rows $(grep -c . $R/$s/rows.jsonl 2>/dev/null) done $([ -s $R/$s/DONE.json ] && echo yes || echo no)"; done; done
if [ ! -s $R/T2_e4262d1_DONE ]; then echo "== not done"; tail -n 4 $O/ENV.txt | cut -c1-300; tail -n 2 $O/load.log 2>/dev/null; exit 0; fi
cat $R/T2_e4262d1_DONE; cat $R/T2_e4262d1_FGUARD_FAIL 2>/dev/null
echo "== ENV tail"; tail -n 16 $O/ENV.txt | cut -c1-400
for q in pw679 pwm36; do
  echo "==== T2_PAIR $q"; head -n 40 $O/T2_PAIR_$q.md | cut -c1-300
  echo "==== T2_CREDIT $q (on vs off)"; head -n 24 $O/T2_CREDIT_$q.md | cut -c1-300; grep '^- ' $O/T2_CREDIT_$q.md | cut -c1-300
  for a in T2off T2on; do echo "==== $q $a vs L0 NEW"; head -n 14 $O/T2_CREDIT_${q}_${a}_vs_L0new.md | cut -c1-300
    echo "-- gen_readout $q $a"; grep -i 'whole list\|over the 600\|backstop or crash\|admission\|timeout' $O/GEN_READOUT_${q}_e4262d1_$a.txt | cut -c1-300; done
done
[ -e $P ] || tar -czf $P -C $R t2_e4262d1_q2 T2_e4262d1_DONE $(ls $R | grep '^T2_e4262d1_FGUARD_FAIL$') \
  $(for q in pw679 pwm36; do for a in T2off T2on; do s=${q}_e4262d1_$a; echo $s/rows.jsonl $s/set.json $s/DONE.json $s/box_meta.jsonl; done; done)
sha256sum $P; stat -c %s $P
