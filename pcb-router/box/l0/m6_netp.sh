#!/bin/bash
# m6_netp.sh: M6's T-NETP box judge (coordinator 11-15; label "assisted: critical nets pre-routed"; rows kept apart from
# every automatic row). Inputs: $PCBR_DATA/box_sync/requests/m6_netp1_in/<H>/ (whole PC dirs runs\m6\b9_netp\<H>),
# tuned.routes hash-checked against M6's list. Per board, set m6_netp1:
#  1. as commanded: router/py/tune_m6.py <H> m6_netp1/<H> --stages apply,judge at 4307add (its tools/judge_hard.py, v6,
#     sha256 00c261c2: L0's judge-repo judge_hard; differs from 6c4ac76's only in the leak-guard paths of the human
#     calibration) -> m6_netp1/<H>/tuned.kicad_pcb, m6_netp1/<H>/judge/judge.json;
#  2. the m6_ja1 judge itself on the same tuned.kicad_pcb: box.sh judge-start m6_netp1_ja at 6c4ac76-202611141517
#     (run_judge.py, judge_hard v6 sha256 deac6a55, K9 rules, human calibration) -> runs/box/m6_netp1_ja/<H>/judge/.
# Marker $R/M6_NETP1_DONE.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
R=$PCBR_DATA/runs/box; C=/root/pcbr/code/4307add-202611150243; PY=/root/pcbr/venv/bin/python; X=/root/pcbr/box.sh
I=$PCBR_DATA/box_sync/requests/m6_netp1_in; O=$R/m6_netp1; Q=$PCBR_DATA/box_sync/requests/m6_netp1_ja
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O $Q
declare -A H=( [H01]=4dcfd6a8193ad1ed [H07]=37df1ef6cd789504 [H13]=e3808ef0e494f993 )
for b in H01 H07 H13; do
  s=$(sha256sum $I/$b/tuned.routes | cut -c1-16)
  [ "$s" = "${H[$b]}" ] || { echo "$b tuned.routes sha256 $s != ${H[$b]}"; exit 1; }
  echo "$b tuned.routes sha256 $s ok; board_len.pcbr $(sha256sum $I/$b/board_len.pcbr | cut -c1-16)" >> $O/INPUTS.txt
  cp -a $I/$b $O/$b
done
echo "label: assisted: critical nets pre-routed; code $C; start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" > $O/ENV.txt
one() { b=$1; t0=$(date +%s); (cd $C/router/py && nice -n 5 $PY tune_m6.py $b $O/$b --stages apply,judge > $O/$b/box_stdout.txt 2>&1)
  echo "{\"board\": \"$b\", \"rc\": $?, \"wall_s\": $(( $(date +%s) - t0 ))}" >> $O/runs.jsonl; }
for b in H01 H07 H13; do one $b & done; wait
cat $O/runs.jsonl >> $O/ENV.txt
# the m6_ja1 judge on the same boards
$PY - $O $Q <<'EOF'
import json, os, shutil, sys
O, Q = sys.argv[1], sys.argv[2]
out = []
for b in ("H01", "H07", "H13"):
    row = json.load(open(os.path.join(O, b, "m6_row.json")))
    os.makedirs(os.path.join(Q, b), exist_ok=True)
    shutil.copy2(os.path.join(O, b, "tuned.kicad_pcb"), os.path.join(Q, b, "tuned.kicad_pcb"))
    t = row.get("times_s") or {}
    out.append({"id": b, "slug": row["slug"], "time_s": round(sum(t.get(k, 0) for k in ("prep", "untune", "tune")), 2)})
json.dump(out, open(os.path.join(Q, "boards.json"), "w"), indent=1)
print(json.dumps(out))
EOF
bash $X judge-start m6_netp1_ja box_sync/requests/m6_netp1_ja 6c4ac76-202611141517 3
while [ ! -s $R/m6_netp1_ja/JUDGE_MARK ]; do sleep 15; done
echo "ja judge $(cat $R/m6_netp1_ja/JUDGE_MARK) $(date -u +%FT%TZ)" >> $O/ENV.txt
E="--earlier H01=$R/m6_ja1/H01/judge H07=$R/m6_ja1/H07/judge H13=$R/m6_ja1/H13/judge"
$PY /root/pcbr/tmp/m6_judge_md.py $O/M6_JUDGE.md "m6_netp1 judge (assisted: critical nets pre-routed): judge_hard v6 at 6c4ac76 (the m6_ja1 judge, sha256 deac6a55), K9 rules, human calibration; tuned.kicad_pcb from tune_m6.py --stages apply at 4307add; earlier = m6_ja1" \
  H01=$R/m6_netp1_ja/H01/judge H07=$R/m6_netp1_ja/H07/judge H13=$R/m6_netp1_ja/H13/judge $E > /dev/null
$PY /root/pcbr/tmp/m6_judge_md.py $O/M6_JUDGE_4307add.md "m6_netp1 judge as commanded (assisted: critical nets pre-routed): tune_m6.py --stages apply,judge at 4307add, its tools/judge_hard.py v6 (sha256 00c261c2, L0's judge repo; the 6c4ac76 one apart from the leak-guard paths); earlier = m6_ja1" \
  H01=$O/H01/judge H07=$O/H07/judge H13=$O/H13/judge $E > /dev/null
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/M6_NETP1_DONE
