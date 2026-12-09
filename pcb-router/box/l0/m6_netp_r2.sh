#!/bin/bash
# m6_netp_r2.sh: T-NETP again (G, 11-15), as m6_netp.sh (b48272a) with two changes:
#  - step 1 runs tune_m6.py through box/netp_wrap.py (its PC paths mapped to the box's: m6_netp1 ended rc=1 on all three
#    boards, tune_prep.HT a PC path) with --exe the PC rows' exe string (only recorded; untune / tune do not run), its
#    own KiCad lock and KiCad config copy;
#  - every step checks its result and ends with a marker instead of waiting on a judge that never started.
# New folders m6_netp1_r2, requests/m6_netp1_ja_r2, runs/box/m6_netp1_ja_r2; m6_netp1 and requests/m6_netp1_ja stay as
# they are. Label "assisted: critical nets pre-routed". Marker $R/M6_NETP1_R2_DONE.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
R=$PCBR_DATA/runs/box; C=/root/pcbr/code/4307add-202611150243; PY=/root/pcbr/venv/bin/python; X=/root/pcbr/box.sh
W=/root/pcbr/tmp/netp_wrap.py; P=/root/pcbr/bin/4307add-202611150243/pcbr
I=$PCBR_DATA/box_sync/requests/m6_netp1_in; O=$R/m6_netp1_r2; Q=$PCBR_DATA/box_sync/requests/m6_netp1_ja_r2; N=m6_netp1_ja_r2
M=$R/M6_NETP1_R2_DONE
fin() { echo "rc=$1 t=$(date -u +%FT%TZ) $2" > $M; exit $1; }
[ -e $O ] && { echo "exists $O"; exit 1; }; [ -e $Q ] && { echo "exists $Q"; exit 1; }; [ -e $R/$N ] && { echo "exists $R/$N"; exit 1; }
mkdir -p $O $Q
declare -A H=( [H01]=4dcfd6a8193ad1ed [H07]=37df1ef6cd789504 [H13]=e3808ef0e494f993 )
for b in H01 H07 H13; do
  s=$(sha256sum $I/$b/tuned.routes | cut -c1-16)
  [ "$s" = "${H[$b]}" ] || { echo "$b tuned.routes sha256 $s != ${H[$b]}"; fin 1 "input hash"; }
  echo "$b tuned.routes sha256 $s ok; board_len.pcbr $(sha256sum $I/$b/board_len.pcbr | cut -c1-16)" >> $O/INPUTS.txt
  cp -a $I/$b $O/$b
done
mkdir -p $O/kcfg/config; cp -a /root/.config/kicad $O/kcfg/config/
export PCBR_KICAD_LOCK=$O/kicad.lock XDG_CONFIG_HOME=$O/kcfg/config XDG_CACHE_HOME=$O/kcfg/cache
{ echo "label: assisted: critical nets pre-routed; code $C; via box/netp_wrap.py (sha256 $(sha256sum $W | cut -c1-16)); pcbr $P"
  echo "rerun of m6_netp1 (rc=1 on all three: tune_prep.HT a PC path); start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)"
  echo "judge_hard.py $(sha256sum $C/tools/judge_hard.py | cut -c1-16); KiCad lock $PCBR_KICAD_LOCK; KiCad config copy $XDG_CONFIG_HOME"; } > $O/ENV.txt
one() { b=$1; t0=$(date +%s)
  e=$($PY -c "import json,sys; print(json.load(open(sys.argv[1]))['exe'])" $O/$b/m6_row.json)
  (cd $C/router/py && nice -n 5 $PY $W $C $P $b $O/$b --stages apply,judge --exe "$e" > $O/$b/box_stdout.txt 2>&1)
  echo "{\"board\": \"$b\", \"rc\": $?, \"wall_s\": $(( $(date +%s) - t0 ))}" >> $O/runs.jsonl; }
for b in H01 H07 H13; do one $b & done; wait
cat $O/runs.jsonl >> $O/ENV.txt
grep -q '"rc": [1-9]' $O/runs.jsonl && fin 1 "tune_m6 failed (runs.jsonl)"
# the m6_ja1 judge on the same boards
$PY - $O $Q <<'EOF' || fin 1 "ja request"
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
unset PCBR_KICAD_LOCK XDG_CONFIG_HOME XDG_CACHE_HOME   # run_judge.py gives each board its own lock and config copy
bash $X judge-start $N box_sync/requests/m6_netp1_ja_r2 6c4ac76-202611141517 3 || fin 1 "judge-start"
n=0; while [ ! -s $R/$N/JUDGE_MARK ]; do sleep 15; n=$((n+1)); [ $n -gt 960 ] && fin 1 "ja judge not done in 4 h"; done
echo "ja judge $(cat $R/$N/JUDGE_MARK) $(date -u +%FT%TZ)" >> $O/ENV.txt
E="--earlier H01=$R/m6_ja1/H01/judge H07=$R/m6_ja1/H07/judge H13=$R/m6_ja1/H13/judge"
$PY /root/pcbr/tmp/m6_judge_md.py $O/M6_JUDGE.md "m6_netp1_r2 judge (assisted: critical nets pre-routed): judge_hard v6 at 6c4ac76 (the m6_ja1 judge, sha256 deac6a55), K9 rules, human calibration; tuned.kicad_pcb from tune_m6.py --stages apply at 4307add (box/netp_wrap.py); earlier = m6_ja1" \
  H01=$R/$N/H01/judge H07=$R/$N/H07/judge H13=$R/$N/H13/judge $E > /dev/null
$PY /root/pcbr/tmp/m6_judge_md.py $O/M6_JUDGE_4307add.md "m6_netp1_r2 judge as commanded (assisted: critical nets pre-routed): tune_m6.py --stages apply,judge at 4307add (box/netp_wrap.py), its tools/judge_hard.py v6 (sha256 00c261c2, L0's judge repo; the 6c4ac76 one apart from the leak-guard paths); earlier = m6_ja1" \
  H01=$O/H01/judge H07=$O/H07/judge H13=$O/H13/judge $E > /dev/null
fin 0 "M6_JUDGE.md, M6_JUDGE_4307add.md"
