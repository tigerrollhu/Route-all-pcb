#!/bin/bash
# rj_smoke.sh: smoke of box/rejudge_l0.py + box/rejudge_cmp.py (G): 3 boards each of L0 OLD / NEW (PW-679) and 2 of
# PW-M NEW-N, rejudged twice at L0's code tag, then compared.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
PY=/root/pcbr/venv/bin/python; C=/root/pcbr/code/fd79fd0-202611142309; T=/root/pcbr/tmp/rj; R=$PCBR_DATA/runs/box
O=$R/rj_floor_smoke; [ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
printf '%s\n' 0001_rufs__autosave-simple_kicad_schema_and_pcb_v1 $(ls $R/pw679_fd79fd0_L0new/boards | sed -n '200p;650p') > $O/ids_pw.txt
ls $R/pwm36_fd79fd0_L0newn/boards | head -2 > $O/ids_pwm.txt
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
  case $s in pwm*) ids=$O/ids_pwm.txt;; *) ids=$O/ids_pw.txt;; esac
  for k in 1 2; do
    nice -n 5 $PY $T/rejudge_l0.py run $R/$s $O/$s/r$k --code $C --ids $ids --jobs 3 > $O/$s.r$k.log 2>&1
  done
  # the compare reads the set's rows for the ids only: a sub-set view
  mkdir -p $O/$s/L0/boards; : > $O/$s/L0/rows.jsonl
  for b in $(cat $ids); do ln -s $R/$s/boards/$b $O/$s/L0/boards/$b; cp $R/$s/boards/$b/row.json /dev/null
    $PY -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1]))))' $R/$s/boards/$b/row.json >> $O/$s/L0/rows.jsonl; done
  [ -d $R/$s/judge ] && { mkdir -p $O/$s/L0/judge; for b in $(cat $ids); do [ -d $R/$s/judge/$b ] && ln -s $R/$s/judge/$b $O/$s/L0/judge/$b; done; }
  $PY $T/rejudge_cmp.py $O/$s/L0 $O/$s/r1 $O/$s/r2 --code $C --label smoke_$s --out $O > $O/cmp_$s.txt 2>&1
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $O/DONE
