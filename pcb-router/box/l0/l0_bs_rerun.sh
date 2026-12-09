#!/bin/bash
# l0_bs_rerun.sh <tag>: after all six L0 sets are DONE, rerun every board whose row ended S3 / S5 on the wall backstop,
# alone (1 worker x 4 threads, one board at a time, nothing else of ours running), same arm and env, into <set>_bsr.
# Writes $R/L0_<s7>_BSR_DONE with the list.
. /root/pcbr/env.sh
T=$1; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh
for q in pw679 pwm36; do for a in old new newn; do [ -s $R/${q}_${s7}_L0$a/DONE.json ] || { echo "not done: ${q}_${s7}_L0$a"; exit 1; }; done; done
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
out=$R/L0_${s7}_BSR_DONE.tmp; : > $out
for q in pw679:q5_pcbworld_679 pwm36:q_pwm; do
  p=${q%%:*}; queue=${q#*:}
  for a in old new newn; do
    s=${p}_${s7}_L0$a
    ids=$(python3 -c 'import json,sys
ids=[]
for l in open(sys.argv[1]):
    if l.strip():
        r=json.loads(l)
        if r.get("backstop"): ids.append(r["id"])
print(",".join(sorted(set(ids))))' $R/$s/rows.jsonl)
    [ -z "$ids" ] && { echo "$s: none" >> $out; continue; }
    case $a in old) ex="--env PCBR_HUMAN_REF=1";; newn) ex="--env PCBR_NECKS=0";; *) ex="";; esac
    echo "$ids" | tr ',' '\n' > $R/${s}_bsr.ids
    bash $X start ${s}_bsr $queue 1 4 $common $ex --only-file $R/${s}_bsr.ids
    while [ ! -s $R/${s}_bsr/DONE.json ]; do sleep 20; done
    echo "$s: $ids -> ${s}_bsr" >> $out
  done
done
mv $out $R/L0_${s7}_BSR_DONE
