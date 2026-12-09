#!/bin/bash
# ja_h07.sh: T-NETP r2's m6_ja1 judge on H07 again, alone (G, 11-15). In m6_netp1_ja_r2 H07's KiCad side ended rc=-11
# (segfault) after 3 s; H01 / H13 judged. New request dir requests/m6_netp1_ja_r2_h07 (H07's tuned.kicad_pcb, the same
# boards.json row), out R/m6_netp1_ja_r2_h07; m6_netp1_ja_r2 stays as it is. Then M6_JUDGE.md from H01 / H13 of
# ja_r2 and H07 of ja_r2_h07. Marker R/M6_NETP1_JA_H07_DONE.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
R=$PCBR_DATA/runs/box; PY=/root/pcbr/venv/bin/python; X=/root/pcbr/box.sh; O=$R/m6_netp1_r2
Q0=$PCBR_DATA/box_sync/requests/m6_netp1_ja_r2; Q=$PCBR_DATA/box_sync/requests/m6_netp1_ja_r2_h07; N=m6_netp1_ja_r2_h07; M=$R/M6_NETP1_JA_H07_DONE
fin() { echo "rc=$1 t=$(date -u +%FT%TZ) $2" > $M; exit $1; }
[ -e $Q ] && { echo "exists $Q"; exit 1; }; [ -e $R/$N ] && { echo "exists $R/$N"; exit 1; }
mkdir -p $Q/H07; cp -p $Q0/H07/tuned.kicad_pcb $Q/H07/tuned.kicad_pcb
$PY - $Q0/boards.json $Q/boards.json <<'EOF'
import json, sys
b = [x for x in json.load(open(sys.argv[1])) if x["id"] == "H07"]
json.dump(b, open(sys.argv[2], "w"), indent=1); print(json.dumps(b))
EOF
echo "sha256 H07 tuned.kicad_pcb $(sha256sum $Q/H07/tuned.kicad_pcb | cut -c1-16) (ja_r2 $(sha256sum $Q0/H07/tuned.kicad_pcb | cut -c1-16)); start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)"
bash $X judge-start $N box_sync/requests/m6_netp1_ja_r2_h07 6c4ac76-202611141517 1 || fin 1 "judge-start"
n=0; while [ ! -s $R/$N/JUDGE_MARK ]; do sleep 10; n=$((n+1)); [ $n -gt 360 ] && fin 1 "not done in 1 h"; done
cat $R/$N/JUDGE_MARK; grep -o -E '"(id|rc|wall_s|judge_json)": [^,]*' $R/$N/runs.jsonl | paste - - - -
[ -s $R/$N/H07/judge/judge.json ] || { tail -n 3 $R/$N/H07/judge_stdout.txt; fin 1 "H07 judge failed again"; }
echo "ja judge H07 again $(cat $R/$N/JUDGE_MARK) $(date -u +%FT%TZ)" >> $O/ENV.txt
E="--earlier H01=$R/m6_ja1/H01/judge H07=$R/m6_ja1/H07/judge H13=$R/m6_ja1/H13/judge"
$PY /root/pcbr/tmp/m6_judge_md.py $O/M6_JUDGE.md "m6_netp1_r2 judge (assisted: critical nets pre-routed): judge_hard v6 at 6c4ac76 (the m6_ja1 judge, sha256 deac6a55), K9 rules, human calibration; tuned.kicad_pcb from tune_m6.py --stages apply at 4307add (box/netp_wrap.py); H07 judged alone again (m6_netp1_ja_r2_h07: its first KiCad side ended rc=-11); earlier = m6_ja1" \
  H01=$R/m6_netp1_ja_r2/H01/judge H07=$R/$N/H07/judge H13=$R/m6_netp1_ja_r2/H13/judge $E > /dev/null || fin 1 "md"
cat $O/M6_JUDGE.md
fin 0 "M6_JUDGE.md"
