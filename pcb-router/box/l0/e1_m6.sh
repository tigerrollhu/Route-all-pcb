#!/bin/bash
# e1_m6.sh <tag>: E's E1 (escape capacity, planner only; LAYERS_MERGED.md 2.1) and the M6 DDR escapes (E's spec 11-15;
# coordinator-approved, idle cores: nice 10). Tag >= 762180c (441f46c, py/e1_capacity.py --plans, P4 498e6c2).
#  1. S0 of HT-35 (q2_hard10 + q4_hard_rest), one fresh `ingest.py batch-ht <board> --no-drc` per board, 24 at a time:
#     set int (PCBR_ROLES unset; with the judge side, as N0) and set mrg (PCBR_ROLES=merged; --no-judge);
#     PCBR_HUMAN_REF and PCBR_BGA_MINVIA unset. board.pcbr + ingest_report.json kept.
#  2. E1: one `py/e1_capacity.py <out>/<arm>__<board>.json <arm> --plans <out>/plans_<arm> <board dir>` per (arm, board),
#     16 at a time; I / A / I0ref on int, M / D on mrg; PCBR_ESC_LAYERS / PCBR_ESC_NETW per arm, PCBR_ROLES as the arm's
#     S0; L0FB / PULL / VSIZE / THERMAL / LAT at their defaults; BLAS = 1.
#  3. M6: run_escape.py strict on H01 H02 H07 H13 H15 H18 H20 H21 H22 from set int, I0's env (as N0), then
#     plan_escape.py judge per board; label "interim layer roles".
# Pack: /root/pcbr/tmp/e1_m6_<s7>.tar.xz (E1 out whole; M6 rows + router dirs without human.routes; S0 board.pcbr +
# ingest_report.json of both sets).
. /root/pcbr/env.sh
T=$1; C=/root/pcbr/code/$T; X=/root/pcbr/bin/$T/pcbr; PY=/root/pcbr/venv/bin/python; s7=${T%%-*}
[ -f $C/BUILD.done ] || { echo "tag $T not built"; exit 1; }
H=$PCBR_DATA/runs/ht35_e1_$s7; E1=$PCBR_DATA/runs/box/e1_$s7; M6=$PCBR_DATA/runs/box/m6_strict_${s7}
for d in $H $E1 $M6; do [ -e $d ] && { echo "exists $d"; exit 1; }; done
mkdir -p $H $E1 $M6
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_BGA_MINVIA PCBR_ROLES PCBR_ESC_LAYERS PCBR_ESC_NETW PCBR_ESC_L0FB PCBR_ESC_PULL PCBR_ESC_VSIZE PCBR_ESC_THERMAL PCBR_ESC_LAT
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
echo "tag=$T start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg)" > $H/ENV.txt
$PY - $C $H <<'EOF'
import json, os, sys
code, H = sys.argv[1], sys.argv[2]
q = []
for n in ("q2_hard10.json", "q4_hard_rest.json"):
    q += json.load(open(os.path.join(code, "baseline", n)))
for s in ("int", "mrg"):
    for x in q:
        w = os.path.join(H, "w", s, x["id"][:3])
        os.makedirs(w, exist_ok=True)
        json.dump([x], open(os.path.join(w, "boards.json"), "w"), indent=1)
print(len(q), "HT boards per set")
EOF
s0one() {  # <set> <wdir>
  s=$1; w=$2
  mkdir -p $w/xdg/config $w/xdg/cache; [ -d $HOME/.config/kicad ] && cp -a $HOME/.config/kicad $w/xdg/config/ 2>/dev/null
  if [ $s = mrg ]; then ev="env PCBR_ROLES=merged"; nj="--no-judge"; else ev="env -u PCBR_ROLES"; nj=""; fi
  (cd $C/router/py && nice -n 10 $ev XDG_CONFIG_HOME=$w/xdg/config XDG_CACHE_HOME=$w/xdg/cache \
     $PY ingest.py batch-ht $w/boards.json $w/root --no-drc $nj > $w/batch.log 2>&1; echo "$s $(basename $w) rc=$?" >> $H/rc.txt)
}
export -f s0one; export C PY H
ls -d $H/w/int/* $H/w/mrg/* | awk -F/ '{print $(NF-1), $0}' | xargs -P 24 -n 2 bash -c 's0one "$0" "$1"'
for s in int mrg; do
  mkdir -p $H/$s/boards $H/$s/judge
  for w in $H/w/$s/*; do for k in boards judge; do [ -d $w/root/$k ] && for d in $w/root/$k/*; do [ -d "$d" ] && mv "$d" $H/$s/$k/; done; done; done
done
echo "S0 done $(date -u +%FT%TZ): int $(ls $H/int/boards | wc -l), mrg $(ls $H/mrg/boards | wc -l), rc != 0: $(grep -vc 'rc=0' $H/rc.txt)" | tee -a $H/ENV.txt
# 2. E1
{ echo "E1 planner only; tag=$T; S0 sets $H/int (interim layer roles: I, A, I0ref) and $H/mrg (merged layer roles: M, D)";
  echo "env: PCBR_ROLES / PCBR_ESC_LAYERS / PCBR_ESC_NETW per arm; L0FB PULL VSIZE THERMAL LAT unset (defaults); BLAS=1; nice 10; start=$(date -u +%FT%TZ)"; } > $E1/ENV.txt
e1one() {  # <arm> <board dir>
  arm=$1; d=$2; b=$(basename $d)
  case $arm in
    I) ev="PCBR_ROLES=interim PCBR_ESC_LAYERS=role PCBR_ESC_NETW=1";; A) ev="PCBR_ROLES=interim PCBR_ESC_LAYERS=type PCBR_ESC_NETW=1";;
    M) ev="PCBR_ROLES=merged PCBR_ESC_LAYERS=role PCBR_ESC_NETW=1";; D) ev="PCBR_ROLES=merged PCBR_ESC_LAYERS=all PCBR_ESC_NETW=1";;
    I0ref) ev="PCBR_ROLES=interim PCBR_ESC_LAYERS=role PCBR_ESC_NETW=0";;
  esac
  mkdir -p $E1/logs $E1/plans_$arm
  t0=$(date +%s)
  (cd $C/router && nice -n 10 env $ev PCBR_ESCAPE_EXE=$X PCBR_CHECK_EXE=$X $PY py/e1_capacity.py $E1/${arm}__${b}.json $arm --plans $E1/plans_$arm $d \
     > $E1/logs/${arm}__${b}.log 2>&1; echo "{\"arm\": \"$arm\", \"board\": \"$b\", \"rc\": $?, \"wall_s\": $(( $(date +%s) - t0 ))}" >> $E1/runs.jsonl)
}
export -f e1one; export E1 X
{ for d in $H/int/boards/*/; do for a in I A I0ref; do echo "$a ${d%/}"; done; done
  for d in $H/mrg/boards/*/; do for a in M D; do echo "$a ${d%/}"; done; done; } | xargs -P 16 -n 2 bash -c 'e1one "$0" "$1"'
echo "E1 done $(date -u +%FT%TZ): runs $(wc -l < $E1/runs.jsonl), rc != 0: $(grep -vc '"rc": 0' $E1/runs.jsonl)" | tee -a $E1/ENV.txt
# 3. M6 escapes from set int
base="PCBR_ESC_L0FB=1 PCBR_ESC_PULL=1 PCBR_ESC_VSIZE=1 PCBR_ESC_THERMAL=0 PCBR_ESC_LAT=auto"
BL="H01 H02 H07 H13 H15 H18 H20 H21 H22"
{ echo "interim layer roles"; echo "$base code=$T exe=$T nice=10 PCBR_HUMAN_REF / PCBR_ROLES / PCBR_ESC_NETW unset; boards = $H/int/boards (fresh S0 at $T), judge side $H/int/judge"; } > $M6/ENV.txt
for b in $BL; do d=$(ls -d $H/int/boards/${b}_*); echo "$(basename $d) board.pcbr sha256 $(sha256sum $d/board.pcbr | cut -c1-16)"; done > $M6/BOARDS.txt
(cd $C && nice -n 10 env $base $PY $C/box/run_escape.py --code $C --pcbr $X --boards $H/int/boards --out $M6 \
   --variant strict --jobs 9 --only $(echo $BL | tr ' ' ',') > /root/pcbr/logs/esc_m6_strict_${s7}.log 2>&1)
for b in $BL; do
  j=$(ls -d $H/int/judge/${b}_* 2>/dev/null | head -1)
  if [ -n "$j" ] && [ -f "$j/human.routes" ]; then
    (cd $C/router/py && PYTHONPATH=$C/router/py PCBR_ESCAPE_EXE=$X PCBR_CHECK_EXE=$X \
       $PY plan_escape.py judge $j $M6/$b > $M6/$b/judge_stdout.txt 2>&1; echo "$b judge rc=$?" >> $M6/JUDGE.txt)
  else echo "$b judge skipped: no judge dir / human.routes" >> $M6/JUDGE.txt; fi
done
echo "rc=0 t=$(date -u +%FT%TZ)" > $M6/ESC_DONE
# pack
O=/root/pcbr/tmp/e1_m6_$s7; mkdir -p $O/m6/rows $O/m6/router_dirs $O/s0/int $O/s0/mrg
cp -a $E1 $O/e1
cp -a $M6/{ENV.txt,BOARDS.txt,JUDGE.txt,escape_runs.jsonl,DONE.json,set.json,ESC_DONE} $O/m6/rows/ 2>/dev/null
for b in $BL; do mkdir -p $O/m6/rows/$b
  for f in rows.json escape_report.txt escape_plan.txt plan_escape.log escape.routes escape_check.txt stdout.txt judge_stdout.txt empty_check.txt; do
    [ -f $M6/$b/$f ] && cp -a $M6/$b/$f $O/m6/rows/$b/; done
  d=$(ls -d $H/int/boards/${b}_*); rsync -a --exclude human.routes $d $O/m6/router_dirs/
done
for s in int mrg; do for d in $H/$s/boards/*/; do b=$(basename $d); mkdir -p $O/s0/$s/$b
  for f in board.pcbr ingest_report.json; do [ -f $d$f ] && cp -a $d$f $O/s0/$s/$b/; done; done; done
cp -a $H/ENV.txt $H/rc.txt $O/s0/
cd /root/pcbr/tmp && tar -cJf e1_m6_$s7.tar.xz e1_m6_$s7 && ls -la e1_m6_$s7.tar.xz && sha256sum e1_m6_$s7.tar.xz
echo "e1_m6 done $(date -u +%FT%TZ)" | tee -a $H/ENV.txt
