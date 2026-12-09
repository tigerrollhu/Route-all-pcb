#!/bin/bash
# h15x.sh (G, 11-16): H15X on the box (design/ROLES_HT35_FABLE.md 1.3-1.4, Fable f7215be; director's rulings 11-15
# ~22:30, f8cdc9e): after R2's DONE, before T2R's 4-board test, nothing beside it.
#   Step A: h15x_a.py reads the HT-35 gate's stored files in place (no run). If r(RIfl) = STAT seconds / --time-limit of
#     arm I's H15 S5 is 3.0 or more, step B is skipped (not specific to merged). STOP on a missing input, S3 differing in
#     M's two runs, or H15's two board files differing in more than roles.
#   Step B (only on RUN_B): h15x_b.py, `pcbr opt` twice on arm I's rerun copper (B-I: RIfl's board file, B-X: RMfl's),
#     RIfl's detail.routes and --time-limit, one core (taskset), alone, the gate's exe; ~20-25 min.
# Label of every H15X output: "merged layer roles, H15 diagnostic; not a gate row". Not reported outward, enters no
# table. Out $R/h15x_9c73490/ (A/, B/, ENV.txt, load.log); marker $R/H15X_9c73490_DONE: rc, step, decision, verdict.
# Read-only on the gate's sets; deletes nothing (G)
set -u
. /root/pcbr/env.sh
T=9c73490-202611151253; R=$PCBR_DATA/runs/box; C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python; D=/root/pcbr/tmp/h15x
E=/root/pcbr/bin/$T/pcbr; O=$R/h15x_9c73490; MK=$R/H15X_9c73490_DONE
LABEL="merged layer roles, H15 diagnostic; not a gate row"
step=start; dec=-; ver=-
note() { echo "$(date -u +%FT%TZ) $*" >> $O/ENV.txt; }
[ -e $O ] && { echo "exists $O"; exit 1; }
[ -e $MK ] && { echo "exists $MK"; exit 1; }
mkdir -p $O
trap 'rc=$?; touch $O/LOAD_STOP; note "exit rc=$rc step=$step decision=$dec verdict=$ver"; echo "rc=$rc step=$step decision=$dec verdict=$ver t=$(date -u +%FT%TZ) label: $LABEL" > $MK' EXIT
echo "H15X ($LABEL) tag=$T start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) driver sha256 $(sha256sum $0 | cut -c1-16)" > $O/ENV.txt
note "scripts: h15x_a.py $(sha256sum $D/h15x_a.py | cut -c1-16) h15x_b.py $(sha256sum $D/h15x_b.py | cut -c1-16); exe $E $(sha256sum $E | cut -c1-16)"
[ -s $R/R2BAND_db89d628_r3_DONE ] || { note "R2 has not written DONE"; exit 4; }
note "R2 marker: $(head -c 200 $R/R2BAND_db89d628_r3_DONE)"
n=$(pgrep -fc '[r]un_set.py run'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava'); f=$(pgrep -fc '[f]1_run.py|[b]and_driver.py|[p]roof_box.py|[r]ejudge_|[t]2r_pool.py|[r]2_run')
[ "$n$k$j$f" = "0000" ] || { note "box not quiet: run_set $n pcbr $k java $j other $f"; exit 4; }
# the gate driver's unset list (box/l0/roles_ht35.sh:71-73); PCBR_A16 / PCBR_S3_ADAPT come from RIfl's set.json env
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
unset PCBR_GENERATORS PCBR_SEED0 PCBR_LB_PTH PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
unset PCBR_PAIR_CLASSGAP PCBR_VIP PCBR_KICAD_THREADS PCBR_A16 PCBR_S3_ADAPT
note "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')"
( while [ ! -e $O/LOAD_STOP ]; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB" >> $O/load.log; sleep 20; done ) &
step=parse
for s in h15x_a.py h15x_b.py; do $PY -I -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' $D/$s >> $O/ENV.txt 2>&1 || { note "$s does not parse"; exit 1; }; done
step=A
$PY -I $D/h15x_a.py --code $C --sets-root $R --out $O/A > $O/A.log 2>&1; rc=$?
dec=$(grep '^H15X_A_DECISION ' $O/A.log | tail -n 1 | cut -d' ' -f2)
note "step A rc $rc decision ${dec:-none}"
[ "$rc" = 0 ] && [ -n "$dec" ] || { dec=${dec:-none}; exit 1; }
[ "$dec" = RUN_B ] || { step=done; exit 0; }
step=B
note "step B start; load $(cut -d' ' -f1-3 /proc/loadavg)"
$PY -I $D/h15x_b.py --a $O/A/A.json --code $C --pcbr $E --out $O/B --core 2 > $O/B.log 2>&1; rc=$?
ver=$(grep '^H15X_B_VERDICT ' $O/B.log | tail -n 1 | cut -d' ' -f2)
note "step B rc $rc verdict ${ver:-none}; load $(cut -d' ' -f1-3 /proc/loadavg)"
[ "$rc" = 0 ] && [ -n "$ver" ] || { ver=${ver:-none}; exit 1; }
step=done
