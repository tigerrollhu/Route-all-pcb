#!/bin/bash
# s5u.sh (D, 11-16): the S5 clock fix's box runs (design/S5_CLOCK_FIX.md section 6; README.md here). G stages and starts
# it; nothing else on the box. Read-only on the stored sets; deletes nothing.
#   bash s5u.sh U1     tag T1 (router 5c38418), PCBR_S5UNITS=count, then s5u_rule.py on its U.json
#   bash s5u.sh U2     tag T2 (T1 + the constants commit), PCBR_S5UNITS=1
# Fill in before staging (G): S5U_T1 / S5U_T2 (tag dir names under /root/pcbr/bin and /root/pcbr/code), S5U_PW (the
# stored PW S5 set of §2.1, a dir name under runs/box; required) and S5U_PW_IDS (a board-id file, optional),
# S5U_CORES (one per job). Label of every output: "S5 clock fix test: interim identity + H15 diagnostic; not a gate row".
set -u
RUN=${1:?U1 or U2}
. /root/pcbr/env.sh
S5U_T1=${S5U_T1:-}
S5U_T2=${S5U_T2:-}
S5U_PW=${S5U_PW:?the stored PW S5 set of section 2.1, a dir name under runs/box (required: code check F3)}
S5U_PW_IDS=${S5U_PW_IDS:-}
S5U_CORES=${S5U_CORES:-2-17}
GATE=9c73490-202611151253
R=$PCBR_DATA/runs/box; PY=/root/pcbr/venv/bin/python; D=/root/pcbr/tmp/s5u
case $RUN in
  U1) T=${S5U_T1:?tag dir of T1}; MODE=count ;;
  U2) T=${S5U_T2:?tag dir of T2}; MODE=charge ;;
  *) echo "U1 or U2"; exit 2 ;;
esac
E=/root/pcbr/bin/$T/pcbr; C=/root/pcbr/code/$T; GE=/root/pcbr/bin/$GATE/pcbr
O=$R/s5u_$RUN; MK=$R/S5U_${RUN}_DONE
LABEL="S5 clock fix test: interim identity + H15 diagnostic; not a gate row"
step=start; ver=-
note() { echo "$(date -u +%FT%TZ) $*" >> $O/ENV.txt; }
[ -e $O ] && { echo "exists $O"; exit 1; }
[ -e $MK ] && { echo "exists $MK"; exit 1; }
mkdir -p $O
trap 'rc=$?; touch $O/LOAD_STOP; note "exit rc=$rc step=$step verdict=$ver"; echo "rc=$rc run=$RUN step=$step verdict=$ver t=$(date -u +%FT%TZ) label: $LABEL" > $MK' EXIT
echo "S5U $RUN ($LABEL) tag=$T mode=$MODE start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
note "scripts: s5u_run.py $(sha256sum $D/s5u_run.py | cut -c1-16) s5u_rule.py $(sha256sum $D/s5u_rule.py | cut -c1-16) route_gate.py $(sha256sum $D/route_gate.py | cut -c1-16); exe $E $(sha256sum $E | cut -c1-16); gate exe $GE $(sha256sum $GE | cut -c1-16)"
# the box must be quiet (h15x.sh's check)
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava'); f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[t]2r_pool.py|[r]2_run')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k java $j other $f"; exit 4; }
# the gate driver's unset list (box/l0/roles_ht35.sh:71-73, as h15x.sh); the sets' own set.json env comes back per cell
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
unset PCBR_GENERATORS PCBR_SEED0 PCBR_LB_PTH PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
unset PCBR_PAIR_CLASSGAP PCBR_VIP PCBR_KICAD_THREADS PCBR_A16 PCBR_S3_ADAPT PCBR_S5UNITS PCBR_CHKUNITS PCBR_OPT_CLOCK PCBR_OPT_WORKSCALE
note "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')"
( while [ ! -e $O/LOAD_STOP ]; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB" >> $O/load.log; sleep 20; done ) &
step=parse
for s in s5u_run.py s5u_rule.py; do $PY -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' $D/$s >> $O/ENV.txt 2>&1 || { note "$s does not parse"; exit 1; }; done
ISETS="--iset PW=$R/$S5U_PW --iset RI=$R/ht35_9c73490_RI --iset RIfl=$R/ht35_9c73490_RIfl"
IDS=""; [ -n "$S5U_PW_IDS" ] && IDS="--ids PW=$S5U_PW_IDS"
step=$RUN
$PY -I $D/s5u_run.py --mode $MODE --pcbr $E --gate-pcbr $GE --code $C --route-gate $D/route_gate.py --out $O/run --cores $S5U_CORES \
  $ISETS $IDS --h15-i $R/ht35_9c73490_RIfl --h15-m $R/ht35_9c73490_RMfl > $O/run.log 2>&1; rc=$?
ver=$(grep "^S5U_${RUN}_VERDICT " $O/run.log | tail -n 1 | cut -d' ' -f2)
note "$RUN rc $rc verdict ${ver:-none}; load $(cut -d' ' -f1-3 /proc/loadavg)"
[ "$rc" = 0 ] && [ -n "$ver" ] || { ver=${ver:-none}; exit 1; }
if [ "$RUN" = U1 ] && [ "$ver" = PASS ]; then
  step=rule
  $PY -I $D/s5u_rule.py $O/run/U.json --out $O/rule > $O/rule.log 2>&1; rc=$?
  rl=$(grep '^S5U_RULE ' $O/rule.log | tail -n 1 | cut -d' ' -f2-)
  ver="PASS rule: ${rl:-none} (rc $rc)"
  note "rule rc $rc: ${rl:-none}"
  [ "$rc" = 0 ] && [ -n "$rl" ] || exit 1
fi
step=done
