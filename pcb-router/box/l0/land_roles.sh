#!/bin/bash
# land_roles.sh <tag> <ref s7>: PCBR_ROLES landing test (LAYERS_MERGED.md 1.8 item 3; coordinator 11-15) at a tag with
# R's 441f46c and without REVIEW_BACKSTOP step 2. Two arms at the tag: mrg (PCBR_ROLES=merged) and int (PCBR_ROLES
# unset). Comparisons:
#   (i)  mrg against int at the tag: the landing test itself;
#   (ii) int against L0 NEW (pw679_<ref>_L0new / pwm36_<ref>_L0new): are the commits fd79fd0..tag inert;
#   and mrg against L0 NEW (LAYERS_MERGED's wording).
#  1. PW-679, every board with layers <= 2 in L0 NEW's rows: router-side S0 (ingest.py batch --no-judge), 24 chunks
#     per arm; board.pcbr raw byte for byte (box/landing_cmp.py).
#  2. PW-M 36: the full pipeline with L0 NEW's env (PCBR_S3_ADAPT=0, PCBR_A16=0, timeouts 900 / 3600, 6 x 4), both
#     arms at once; every router route file after the `same` filter, verdicts by evaluate_row (box/route_gate.py).
# Marker $R/LAND_<s7>_DONE.
. /root/pcbr/env.sh
T=$1; REF=$2; s7=${T%%-*}; C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python; R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh
O=$PCBR_DATA/land/roles_$s7; G=/root/pcbr/tmp
[ -f $C/BUILD.done ] || { echo "tag $T not built"; exit 1; }
[ -e $O ] && { echo "exists $O"; exit 1; }
for a in mrg int; do [ -e $R/pwm36_${s7}_$a ] && { echo "exists pwm36_${s7}_$a"; exit 1; }; done
mkdir -p $O
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA
echo "tag=$T ref=$REF start=$(date -u +%FT%TZ)" > $O/ENV.txt
bash $X use $T || exit 1
common="--timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
bash $X start pwm36_${s7}_mrg q_pwm 6 4 $common --env PCBR_ROLES=merged
bash $X start pwm36_${s7}_int q_pwm 6 4 $common
$PY - $C $R/pw679_${REF}_L0new $O 24 <<'EOF'
import json, os, sys
code, ref, out, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
sys.path.insert(0, os.path.join(code, "router", "py"))
import plat
lay = {}
for ln in open(os.path.join(ref, "rows.jsonl")):
    if ln.strip():
        r = json.loads(ln)
        lay[r["id"]] = r.get("layers")
q = json.load(open(os.path.join(code, "baseline", "q5_pcbworld_679.json")))
e = [dict(x, pcb=plat.map_path(x["pcb"])) for x in sorted(q, key=lambda x: x["id"]) if lay.get(x["id"]) is not None and int(lay[x["id"]]) <= 2]
for arm in ("mrg", "int"):
    for k in range(n):
        os.makedirs(os.path.join(out, arm, "c%02d" % k), exist_ok=True)
        json.dump(e[k::n], open(os.path.join(out, arm, "c%02d" % k, "boards.json"), "w"), indent=1)
print(len(e), "boards (layers <= 2) in", n, "chunks per arm")
EOF
for arm in mrg int; do
  for k in $(seq -f %02g 0 23); do
    d=$O/$arm/c$k; mkdir -p $d/xdg/config $d/xdg/cache; [ -d $HOME/.config/kicad ] && cp -a $HOME/.config/kicad $d/xdg/config/ 2>/dev/null
    if [ $arm = mrg ]; then ev="env PCBR_ROLES=merged"; else ev="env -u PCBR_ROLES"; fi
    (cd $C/router/py && $ev XDG_CONFIG_HOME=$d/xdg/config XDG_CACHE_HOME=$d/xdg/cache OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
       PCBR_S3_ADAPT=0 PCBR_A16=0 $PY ingest.py batch $d/boards.json $d/wd --no-judge > $d/batch.log 2>&1; echo "$arm c$k rc=$?" >> $O/rc.txt) &
  done
  wait
  mkdir -p $O/$arm/boards
  for p in $O/$arm/c*/wd/boards/*; do ln -s "$p" "$O/$arm/boards/$(basename "$p")"; done
done
$PY $G/landing_cmp.py $R/pw679_${REF}_L0new $O/int $O/mrg $O/LAND_S0_i_mrg_vs_int.json > $O/LAND_S0_i_mrg_vs_int.txt 2>&1
$PY $G/landing_cmp.py $R/pw679_${REF}_L0new $R/pw679_${REF}_L0new $O/int $O/LAND_S0_ii_int_vs_L0new.json > $O/LAND_S0_ii_int_vs_L0new.txt 2>&1
$PY $G/landing_cmp.py $R/pw679_${REF}_L0new $R/pw679_${REF}_L0new $O/mrg $O/LAND_S0_mrg_vs_L0new.json > $O/LAND_S0_mrg_vs_L0new.txt 2>&1
echo "S0 done $(date -u +%FT%TZ)" >> $O/ENV.txt
while [ ! -s $R/pwm36_${s7}_mrg/DONE.json ] || [ ! -s $R/pwm36_${s7}_int/DONE.json ]; do sleep 30; done
$PY $G/route_gate.py $R/pwm36_${s7}_int $R/pwm36_${s7}_mrg $O --label pwm_i_mrg_vs_int > $O/GATE_pwm_i_mrg_vs_int.txt 2>&1
$PY $G/route_gate.py $R/pwm36_${REF}_L0new $R/pwm36_${s7}_int $O --label pwm_ii_int_vs_L0new > $O/GATE_pwm_ii_int_vs_L0new.txt 2>&1
$PY $G/route_gate.py $R/pwm36_${REF}_L0new $R/pwm36_${s7}_mrg $O --label pwm_mrg_vs_L0new > $O/GATE_pwm_mrg_vs_L0new.txt 2>&1
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/LAND_${s7}_DONE
