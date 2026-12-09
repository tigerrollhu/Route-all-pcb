#!/bin/bash
# m5_close_box.sh [tag]: the pair-close judged box run (coordinator 11-15; TUNE_ROOM_DECISION.md 1, M5; the builder's
# C0 was GO with 0 lost; the default flips only after this and the fresh checker's C0). Closure = router cb4c0af,
# PCBR_PAIR_CLOSE=post, default off; tag on router 825e58a (holds cb4c0af; its PCBR_CHKUNITS counter is off).
# Boards (coordinator 11-15, second form; the first form used the 11-14 HT-P dirs, which predate A's BGA region): the
# class-gap OFF boards, $PCBR_DATA/runs/pair/classgap_boards_off (fc51a6a S0, PCBR_ROLES=interim, A's BGA region,
# landing fab blocks; checked against the PC's copy, cgoff_pc.sha256). fc51a6a's S0 python equals 825e58a's (the two
# differ in rs/src/pair.rs, py/m5_close_tally.py, notes and API.md only). Route from boards/<id>/board.pcbr; the
# default arm's routes file is judge/<id>/human.routes; the `-` and ball arms take the empty routes file. The judge
# uses judge/<id> (the board's own landing report) for fab_floor's --report: no judge-side ingest step, and routing and
# judging share one S0, so absolute impedance_neck / pair_neck_mismatch counts are reportable (the deltas lead).
# The builder's drivers (cb4c0af py/m5_close_run.ps1, m5_close_c0.ps1): `pcbr pair <board.pcbr> <routes> <out>
# --report <txt> --time-limit 0`, threads 1, every PCBR_PAIR_* / PCBR_HUMAN_REF cleared, only the job's switches set
# (here: env -i). Arms, each PCBR_PAIR_CLOSE unset (off) and =post (on); per arm the 7 boards x off / on start
# together, so a board's off and on run side by side under the same load:
#   dflt  judge/<id>/human.routes ("assisted: critical nets pre-routed")
#   dash  the empty routes file (the builder's runs\pair\t0\empty.routes, sha256 125332de...)
#   ball  PCBR_PAIR_ESC=ball with the empty routes file, B's X1 env (tools\pair_b\arm_run.ps1: threads 1, only that
#         switch, no time limit): the fully automatic arm, "fully automatic, interim layer roles"
# Then: m5_close_tally.py c0 per arm (the builder's tally, tag's router/py); m5c_judge.py --boards-root (pair rules
# once per routed board by head a8d2baa's pair_m5 path, work dir = links to boards/<id>'s board.pcbr and bare.kicad_pcb
# and judge/<id>'s human.routes; fab_floor head v2, dev_d 1115d and dev_e 1115e (v5) on the same applied board);
# m5c_report.py -> M5CLOSE.md / .json. The first form's driver is kept on the box as m5_close_box_v1.sh.
# Out $R/m5close_<s7>/; marker $R/M5CLOSE_<s7>_DONE (G)
. /root/pcbr/env.sh
T=${1:-825e58a-202611150444}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; O=$R/m5close_$s7; TL=/root/pcbr/m5c_tools
B=/root/pcbr/bin/$T/pcbr; C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python; HT=$PCBR_DATA/runs/pair/classgap_boards_off
HEAD=/root/pcbr/abj/head; DEVD=/root/pcbr/abj/dev_d; DEVE=/root/pcbr/abj/dev_e; EMPTY=$TL/empty.routes
BOARDS="H37 H38 H39 H40 H41 H42 H43"
[ -x $B ] || { echo "no $B"; exit 1; }; [ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $O
(cd $HT && sha256sum -c --quiet $TL/cgoff_pc.sha256) > $O/inputs_check.txt 2>&1 || { echo "classgap_boards_off differs from the PC's copy"; exit 1; }
[ "$(sha256sum $EMPTY | cut -c1-64)" = 125332dead848222b312631a34d6faaea637099dbd43cfb8704ecb934c4e0b44 ] || { echo "empty.routes?"; exit 1; }
grep -q 'PCBR_PAIR_CLOSE' $C/router/rs/src/pair_close.rs || { echo "tag $T has no pair_close.rs"; exit 1; }
for d in $HEAD $DEVD $DEVE; do [ -f $d/tools/fab_floor.py ] || { echo "no judge tree $d"; exit 1; }; done
{ echo "tag=$T pcbr sha256 $(sha256sum $B | cut -c1-16) start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
  grep -o '"commit": *"[0-9a-f]*"\|"judge_git": *"[0-9a-f]*"' $C/PACKAGE.json | tr '\n' ' '; echo
  echo "boards: $HT ($(head -n 1 $HT/ENV.txt | cut -c1-80); sha256 = the PC's copy: inputs_check.txt empty = all match, $(grep -c . $TL/cgoff_pc.sha256) files)"
  echo "routing input boards/<id>/board.pcbr; dflt routes judge/<id>/human.routes; judge report judge/<id>/ingest_report.json (landing)"
  echo "judge: head $HEAD (router 05a3269 + judge a8d2baa, fab_floor v2), dev_d $DEVD (+ judge_A_1115d, v4.1), dev_e $DEVE (+ judge_A_1115e, v5)"
  sha256sum $HEAD/tools/judge_hard.py $DEVD/tools/judge_hard.py $HEAD/tools/fab_floor.py $DEVD/tools/fab_floor.py $DEVE/tools/fab_floor.py \
    $HEAD/router/py/pair_m5.py $C/router/py/pair_m5.py $C/router/py/m5_close_tally.py $TL/* | cut -c1-16,65-
  echo "arms: dflt = human.routes (assisted: critical nets pre-routed); dash = empty routes file; ball = PCBR_PAIR_ESC=ball + empty routes file (fully automatic, interim layer roles)"
  echo "per arm: 7 boards x {off: PCBR_PAIR_CLOSE unset, on: =post} started together; env -i (every PCBR_* cleared but the arm's own; each run's full PCBR_* env in c0_<arm>/<H>_<off|on>.env), OMP/OPENBLAS/MKL/RAYON = 1, --time-limit 0, nice 0"
  case $s7 in 825e58a) echo "router tag note: 825e58a predates e769e0e's G1 gap floor (e769e0e is not an ancestor of 825e58a; git merge-base --is-ancestor on the PC, 11-15)" ;; esac
} > $O/ENV.txt
# 1. the routing arms
one() {  # <dir> <board> <tag> <board dir> <routes file> <K=V ...>
  local D=$1 h=$2 tag=$3 bd=$4 rf=$5; shift 5
  local t0 l0 rc t1
  # the run's full PCBR_* environment, as the child gets it (env -i: nothing but the job's own switches)
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    RAYON_NUM_THREADS=1 "$@" /usr/bin/env | grep '^PCBR_' | sort > $D/${h}_$tag.env
  t0=$(date +%s.%N); l0=$(cut -d' ' -f1 /proc/loadavg)
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    RAYON_NUM_THREADS=1 "$@" $B pair $bd/board.pcbr $rf $D/${h}_$tag.routes --report $D/${h}_$tag.txt --time-limit 0 \
    > $D/${h}_$tag.out 2> $D/${h}_$tag.err
  rc=$?; t1=$(date +%s.%N)
  echo "$h $tag wall=$(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") exit=$rc start=$(date -u -d @${t0%.*} +%H:%M:%S) load_start=$l0 env=$*" >> $D/walls.txt
}
for A in dflt dash ball; do
  D=$O/c0_$A; mkdir -p $D
  ( while :; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1 /proc/loadavg)" >> $D/load.log; sleep 30; done ) &
  LP=$!
  pids=""
  for h in $BOARDS; do
    id=$(cd $HT/boards && ls -d ${h}_*); bd=$HT/boards/$id
    case $A in dflt) rf=$HT/judge/$id/human.routes; kv="" ;; dash) rf=$EMPTY; kv="" ;; ball) rf=$EMPTY; kv="PCBR_PAIR_ESC=ball" ;; esac
    one $D $h off $bd $rf $kv & pids="$pids $!"
    one $D $h on $bd $rf $kv PCBR_PAIR_CLOSE=post & pids="$pids $!"
  done
  echo "$A started $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
  wait $pids
  kill $LP
  echo "$A done $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)" >> $O/ENV.txt
  $PY $C/router/py/m5_close_tally.py c0 $D off on > $O/TALLY_$A.txt 2>&1
done
# 2. the KiCad judge, then the read-out
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 nice -n 5 $PY $TL/m5c_judge.py all --head $HEAD --devd $DEVD --deve $DEVE --runs $O \
  --boards-root $HT --out $O/judge --jobs 12 > $O/judge.log 2>&1
echo "judge rc=$? $(date -u +%FT%TZ) jobs ok $(grep -c '"rc": 0' $O/judge/judge_runs.jsonl) of 42" >> $O/ENV.txt
$PY $TL/m5c_report.py $O > $O/report.log 2>&1
echo "report rc=$? $(date -u +%FT%TZ)" >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/M5CLOSE_${s7}_DONE
