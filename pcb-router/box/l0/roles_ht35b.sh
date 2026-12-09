#!/bin/bash
# roles_ht35b.sh <tag> <tarball sha256> <judge commit>: the HT-35 ROLES gate on the box, requeued (coordinator 11-15
# ~22:20Z: the P5 v7 listing and the admitted-list rejudge go first, after T2 and before this gate). roles_ht35.sh
# (839caa6) with three changes: the start condition also waits for R/VIP7_P5_f8a1aa4_DONE (any rc; box/l0/vip7_p5.sh)
# and for no lk_vip_v7_list / rejudge_cand process; out dir R/roles_ht35b_<tag>/ (the first queue's R/roles_ht35_<tag>/
# stays in place with its one queue line). Everything else is roles_ht35.sh's. (Judge repo
# design/ROLES_HT35_GATE.md, bf97f00; coordinator 11-15 ~19:50Z, plan approved with four points). Owner G.
#  - Start condition: R/P5_f8a1aa4_DONE and R/T2_e4262d1_DONE (whatever its rc: an F-guard failure in T2 does not touch
#    this gate) and R/VIP7_P5_f8a1aa4_DONE (any rc), then no T2 set or worker alive (no t2_box.sh process, no
#    `run_set.py run` driver, no pcbr worker) and no lk_vip_v7_list / rejudge_cand process.
#  - Only then the tag: inbox/code_<tag>.tar.xz (pack_commit.py: router 9c73490 or later + ONE judge commit) checked by
#    sha256, `box.sh unpack-code` (its build of pcbr runs here, never beside P5 or T2), BUILD.done rc=0.
#  - Checks before arming, all to ENV.txt / COMPOSITE.txt: PACKAGE.json commit holds 9c73490, judge_git = <judge
#    commit>, judge trees equal that commit (COMPOSITE.txt RESULT: ALL EQUAL); baseline/ and constraints/ (ignored by
#    git, packed from the working copy) against the L0 / P5 tags' copies, file by file; layer_roles.mode(): unset ->
#    interim, interim -> interim, merged -> merged; tools/fab_floor.py FAB_FLOOR_VERSION = 7; queue box/q_ht35.json = 35
#    boards; LOCK_PERSET_PASS.
#  - Arms, started together, paired, per-set judge locks (start_lock.sh), 8 workers x 4 threads each (64 threads),
#    run_set's hard-tier memory cap 6 GB per board: arm I --env PCBR_ROLES=interim, arm M --env PCBR_ROLES=merged; both
#    L1 NEW's env (L1's unset list, PCBR_S3_ADAPT=0, PCBR_A16=0, no generators) with timeouts 3600 / 3600. Each set.json
#    env checked: PCBR_ROLES as set, no PCBR_GENERATORS.
#  - Read-out box/roles_ht35_ro.py (section 2) -> $O; then the reruns alone on a quiet box (no run_set driver, load1 < 8),
#    one worker x 4 threads, one set at a time: rerun_both.ids on arm I then arm M; rerun_I.ids on arm I; rerun_M.ids on
#    arm M; then the read-out again with the reruns.
# Out R/roles_ht35_<tag>/ (sets ht35_<s7>_RI, _RM, _RIrr, _RMrr, _RIfl, _RMfl); marker R/ROLES_HT35_DONE.
. /root/pcbr/env.sh
T=${1:?tag}; SHA=${2:?tarball sha256}; JG=${3:?judge commit}; s7=${T%%-*}
R=$PCBR_DATA/runs/box; X=/root/pcbr/box.sh; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python; RH=/root/pcbr/rh_tools
O=$R/roles_ht35b_$T; C=/root/pcbr/code/$T; A=/root/pcbr/inbox/code_$T.tar.xz; M=$R/ROLES_HT35_DONE; W=8
[ -e $O ] && { echo "exists $O"; exit 1; }; [ -e $M ] && { echo "exists $M"; exit 1; }
for s in RI RM RIrr RMrr RIfl RMfl; do [ -e $R/ht35_${s7}_$s ] && { echo "exists ht35_${s7}_$s"; exit 1; }; done
mkdir -p $O
fail() { echo "$(date -u +%FT%TZ) FAIL: $*" >> $O/ENV.txt; echo "rc=1 t=$(date -u +%FT%TZ) $*" > $M; exit 1; }
echo "tag=$T queued=$(date -u +%FT%TZ) driver sha256 $(sha256sum $0 | cut -c1-16) judge=$JG tarball sha256 $SHA load $(cut -d' ' -f1-3 /proc/loadavg)" > $O/ENV.txt
# 1. start condition
while [ ! -s $R/P5_f8a1aa4_DONE ] || [ ! -s $R/T2_e4262d1_DONE ] || [ ! -s $R/VIP7_P5_f8a1aa4_DONE ]; do sleep 60; done
echo "$(date -u +%FT%TZ) P5_f8a1aa4_DONE: $(cat $R/P5_f8a1aa4_DONE); T2_e4262d1_DONE: $(cat $R/T2_e4262d1_DONE); VIP7_P5_f8a1aa4_DONE: $(cat $R/VIP7_P5_f8a1aa4_DONE)" >> $O/ENV.txt
while pgrep -f '[t]2_box.sh' > /dev/null || [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ] || pgrep -x pcbr > /dev/null || pgrep -f '[l]k_vip_v7_list|[r]ejudge_cand' > /dev/null; do sleep 60; done
echo "$(date -u +%FT%TZ) no T2 set or worker alive (no t2_box.sh, no run_set driver, no pcbr), no listing or rejudge; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
# 2. the tag, built now
[ "$(sha256sum $A | cut -c1-64)" = "$SHA" ] || fail "tarball sha256 differs"
[ -e $C ] && fail "exists $C"
bash $X unpack-code code_$T.tar.xz >> $O/ENV.txt 2>&1 || fail "unpack-code"
n=0; while ! grep -q 'rc=' $C/BUILD.done 2>/dev/null; do sleep 30; n=$((n+1)); [ $n -gt 180 ] && fail "no BUILD.done after 90 min"; done
grep -q 'rc=0' $C/BUILD.done || fail "build: $(cat $C/BUILD.done)"
echo "$(date -u +%FT%TZ) built: $(cat $C/BUILD.done); pcbr sha256 $(sha256sum /root/pcbr/bin/$T/pcbr | cut -c1-16)" >> $O/ENV.txt
# 3. checks
{ echo "== box checks $(date -u +%FT%TZ)"
  $PY - $C/PACKAGE.json $JG <<'EOF'
import json, subprocess, sys
p = json.load(open(sys.argv[1]))
print("PACKAGE.json commit", p["commit"], "judge_git", p.get("judge_git"), "judge_dirty_files", p.get("judge_dirty_files"),
      "judge_trees_equal_commit", p.get("judge_trees_equal_commit"))
ok = p.get("judge_git") == sys.argv[2] and p.get("judge_trees_equal_commit") is True and p.get("judge_dirty_files") == []
print("PACKAGE CHECK", "PASS" if ok else "FAIL")
EOF
  grep '^RESULT' $C/COMPOSITE.txt
  for o in fd79fd0-202611142309 f8a1aa4-L0-202611150747; do for t in baseline constraints; do
    echo "-- $t against code/$o: $(diff -rq -x __pycache__ $C/$t /root/pcbr/code/$o/$t > /tmp/rh_diff.txt 2>&1; echo rc=$?) $(grep -c . /tmp/rh_diff.txt) lines"; head -n 8 /tmp/rh_diff.txt; done; done
  (cd $C/router/py && env -u PCBR_ROLES $PY -c 'import layer_roles as l; print("mode unset", l.mode())'
   PCBR_ROLES=interim $PY -c 'import layer_roles as l; print("mode interim", l.mode())'
   PCBR_ROLES=merged $PY -c 'import layer_roles as l; print("mode merged", l.mode())')
  grep -n '^FAB_FLOOR_VERSION' $C/tools/fab_floor.py
  $PY -c 'import json,sys; q=json.load(open(sys.argv[1])); print("queue q_ht35", len(q), "boards")' $C/box/q_ht35.json
} >> $C/COMPOSITE.txt 2>&1
sed -n '/^== box checks/,$p' $C/COMPOSITE.txt >> $O/ENV.txt
grep -q 'PACKAGE CHECK PASS' $C/COMPOSITE.txt || fail "PACKAGE CHECK"
grep -q '^RESULT: ALL EQUAL' $C/COMPOSITE.txt || fail "judge trees differ from $JG"
grep -q 'mode unset interim' $C/COMPOSITE.txt && grep -q 'mode interim interim' $C/COMPOSITE.txt && grep -q 'mode merged merged' $C/COMPOSITE.txt || fail "layer_roles.mode"
grep -q 'FAB_FLOOR_VERSION = 7' $C/tools/fab_floor.py || fail "fab_floor is not v7"
grep -q 'queue q_ht35 35 boards' $C/COMPOSITE.txt || fail "queue"
[ -s $R/LOCK_PERSET_PASS ] || fail "no LOCK_PERSET_PASS"
for f in roles_ht35_ro.py LAYERS_MERGED_roles.json; do [ -s $RH/$f ] || fail "no $RH/$f"; done
sha256sum $RH/* | cut -c1-16,65- >> $O/ENV.txt
# 4. the arms
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
unset PCBR_GENERATORS PCBR_SEED0 PCBR_LB_PTH PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
unset PCBR_PAIR_CLASSGAP PCBR_VIP PCBR_KICAD_THREADS
echo "PCBR_* left in the driver env: $(env | grep '^PCBR_' | sort | tr '\n' ' ')" >> $O/ENV.txt
common="--timeout 3600 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0"
setenv_check() {  # <set> <roles>
  $PY - $R/$1/set.json $2 <<'EOF' >> $O/ENV.txt 2>&1
import json, sys
c = json.load(open(sys.argv[1])); e = c["env"]
ok = e.get("PCBR_ROLES") == sys.argv[2] and "PCBR_GENERATORS" not in e
print(sys.argv[1], "code", c["code"], "pcbr", c["pcbr_sha256"][:16], "workers", c.get("workers"), "threads", c.get("threads"),
      "timeouts", c["timeout"], c["timeout_hard"], "env", e, "CHECK", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
EOF
}
( while :; do echo "$(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg) cgroup $(awk '{printf "%.1f", $1/1073741824}' /sys/fs/cgroup/memory.current) GB rows $(grep -c . $R/ht35_${s7}_RI/rows.jsonl 2>/dev/null) $(grep -c . $R/ht35_${s7}_RM/rows.jsonl 2>/dev/null)" >> $O/load.log
    [ -s $R/ht35_${s7}_RI/DONE.json ] && [ -s $R/ht35_${s7}_RM/DONE.json ] && break; sleep 300; done ) &
bash $X use $T || fail "box.sh use"
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ht35_${s7}_RI q_ht35 $W 4 $common --env PCBR_ROLES=interim >> $O/ENV.txt 2>&1 || fail "start arm I"
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh ht35_${s7}_RM q_ht35 $W 4 $common --env PCBR_ROLES=merged >> $O/ENV.txt 2>&1 || fail "start arm M"
echo "$(date -u +%FT%TZ) arms I + M started; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
setenv_check ht35_${s7}_RI interim || fail "arm I set.json env"
setenv_check ht35_${s7}_RM merged || fail "arm M set.json env"
for s in RI RM; do while [ ! -s $R/ht35_${s7}_$s/DONE.json ]; do sleep 60; done
  echo "$(date -u +%FT%TZ) ht35_${s7}_$s DONE: $(tr -d '\n' < $R/ht35_${s7}_$s/DONE.json | head -c 300)" >> $O/ENV.txt; done
# 5. read-out, reruns, read-out again
RO="$PY $RH/roles_ht35_ro.py --ri $R/ht35_${s7}_RI --rm $R/ht35_${s7}_RM --code $C --roles-json $RH/LAYERS_MERGED_roles.json --pcbr /root/pcbr/bin/$T/pcbr --jobs 8"
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 $RO --out $O/first > $O/first.log 2>&1; echo "$(date -u +%FT%TZ) read-out 1 rc=$?" >> $O/ENV.txt
sub() {  # <ids file> <queue out>
  $PY - $C/box/q_ht35.json $1 $2 <<'EOF'
import json, sys
q = json.load(open(sys.argv[1])); want = {x.strip() for x in open(sys.argv[2]) if x.strip()}
json.dump([x for x in q if x["id"] in want], open(sys.argv[3], "w"), indent=1)
EOF
}
alone() {  # <set> <queue file> <roles>
  while [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ] || awk '{exit !($1 >= 8)}' /proc/loadavg; do sleep 60; done
  bash $X use $T || fail "box.sh use"
  LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh $1 $2 1 4 $common --env PCBR_ROLES=$3 >> $O/ENV.txt 2>&1 || fail "start $1"
  setenv_check $1 $3 || fail "$1 set.json env"
  while [ ! -s $R/$1/DONE.json ]; do sleep 60; done
  echo "$(date -u +%FT%TZ) $1 DONE ($(grep -c . $R/$1/rows.jsonl) rows)" >> $O/ENV.txt
}
RR=""
if [ -s $O/first/rerun_both.ids ]; then sub $O/first/rerun_both.ids $O/q_rr_both.json
  alone ht35_${s7}_RIrr $O/q_rr_both.json interim; alone ht35_${s7}_RMrr $O/q_rr_both.json merged
  RR="$RR --rr-i $R/ht35_${s7}_RIrr --rr-m $R/ht35_${s7}_RMrr"; fi
if [ -s $O/first/rerun_I.ids ]; then sub $O/first/rerun_I.ids $O/q_rr_I.json; alone ht35_${s7}_RIfl $O/q_rr_I.json interim; RR="$RR --rr-fi $R/ht35_${s7}_RIfl"; fi
if [ -s $O/first/rerun_M.ids ]; then sub $O/first/rerun_M.ids $O/q_rr_M.json; alone ht35_${s7}_RMfl $O/q_rr_M.json merged; RR="$RR --rr-fm $R/ht35_${s7}_RMfl"; fi
echo "reruns: both $(grep -c . $O/first/rerun_both.ids 2>/dev/null) I $(grep -c . $O/first/rerun_I.ids 2>/dev/null) M $(grep -c . $O/first/rerun_M.ids 2>/dev/null)" >> $O/ENV.txt
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 $RO --out $O $RR > $O/readout.log 2>&1; rc=$?
echo "$(date -u +%FT%TZ) read-out rc=$rc" >> $O/ENV.txt
echo "rc=$rc t=$(date -u +%FT%TZ) $(grep -m1 'reading:' $O/ROLES_HT35.md)" > $M
