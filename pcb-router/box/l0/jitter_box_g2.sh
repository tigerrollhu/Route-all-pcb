#!/bin/bash
# jitter_box_g2.sh <tag> [suffix]: jitter_box_g.sh plus --keep $O/pw_keep --keep-all on the PW shards (coordinator 11-15: every
# board.pcbr from both parts in the tarball; A's script kept only H02's), and pw_keep/SHA256SUMS_keep.txt.
# jitter_box_g.sh: A's jitter_box.sh (jit_A_1115f.tar, sha256 96e62f38..., script sha256 777cd981...) with one
# fix by G: the shard maker maps each queue path with the tag's plat.map_path (the queue holds the PC's paths; A's
# script found 0 of 679 boards on the box, so its PW part ran on empty shards). Output names take the suffix (_r2).
# jitter_box.sh <tag> (A, coordinator 11-15; G executes): S0 on one KiCad thread, the box's half of the census.
#  (1) PW-679 S0 count with the fix (the L2 trigger): lk_jitter.py on every board of q5_pcbworld_679.json, mode one
#      (strip + one, plus fill on custom-rule boards), fix 2 runs (S0's private MaximumThreads=1 config, the tag's
#      default) and base 1 run (PCBR_KICAD_THREADS=0, KiCad's own config and threads), PCBR_ROLES=merged on both arms.
#      8 shards in parallel, nice 10; inside a shard one KiCad process at a time. Then lk_jitter_sum.py: fix_eq_base,
#      fix_vs_base_fill2nm_only and fix_vs_base_other are the count; det_fix is the fix's repeatability.
#  (2) H02 fix on the box: lk_jitter.py H02, fix 3 runs + base 1 run, --box = A's PC fix board.pcbr of H02 at the
#      same S0 code (shipped as h02_pc_fix/<id>/board.pcbr), every run's board.pcbr kept. Reads the PC's 3 nm against
#      the box: platform (box fix runs agree with each other, differ from the PC fix) or jitter.
# Each shard and the H02 run get their own XDG_CONFIG_HOME / XDG_CACHE_HOME (a copy of the box's KiCad config), as
# classgap_s0.sh does, so no two KiCad processes share a config dir. lk_jitter.py drops PYTHONHOME PYTHONPATH
# VIRTUAL_ENV PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_BGA_MINVIA PCBR_VIP PCBR_PAIR_CLASSGAP PCBR_KICAD_THREADS
# KICAD_CONFIG_HOME PCBR_ROLES PCBR_A16 and sets OPENBLAS_NUM_THREADS=1, PCBR_ROLES=merged.
# Inputs in /root/pcbr/tmp/jit: lk_jitter.py lk_jitter_sum.py h02_pc_fix/ SHA256SUMS. Output $PCBR_DATA/runs/box/jit_<tag>,
# return /root/pcbr/outbox/jit_<tag>.tgz, marker $PCBR_DATA/runs/box/JIT_<tag>_DONE.
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  local b c; b=${PCBR_BOX:-/root/pcbr}; c=$(readlink -f "$b/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  PCBR_DATA=${PCBR_DATA:-$b/data} python3 -B "$c/harness/kicad_env.py" run -- "$@"
}
. /root/pcbr/env.sh
T=$1; SUF=${2:-}; C=/root/pcbr/code/$T; PY=/root/pcbr/venv/bin/python; KPY=/usr/bin/python3; J=/root/pcbr/tmp/jit
META=/root/pcbr/data/queues/q5_pcbworld_679.json; K9=$PCBR_DATA/boards/hardtier_k9; NS=8
O=$PCBR_DATA/runs/box/jit_$T$SUF; W=/root/pcbr/tmp/jitwork_$T$SUF; ING=$C/router/py/ingest.py
H02=H02_antmicro-kintex-7-410t-devboard
[ -n "$T" ] || { echo "usage: jitter_box.sh <tag>"; exit 2; }
[ -e $O ] && { echo "exists $O"; exit 1; }
(cd $J && sha256sum -c SHA256SUMS) || { echo "input check failed"; exit 1; }
while [ ! -f $C/BUILD.done ]; do sleep 20; done
grep -q 'rc=0' $C/BUILD.done || { echo "build of $T: $(cat $C/BUILD.done)"; exit 1; }
grep -q 'def kicad_one_thread' $ING || { echo "$ING has no kicad_one_thread: not the jitter commit"; exit 1; }
mkdir -p $O/shards $O/logs; rm -rf $W; mkdir -p $W
{ echo "tag=$T commit $(grep -o '"commit": *"[0-9a-f]*"' $C/PACKAGE.json) start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg) nproc $(nproc)"
  echo "KPY=$KPY: $(kpriv $KPY -c 'import pcbnew; print("pcbnew", pcbnew.Version())' 2>&1 | tail -1)"
  sha256sum $ING $J/lk_jitter.py $J/lk_jitter_sum.py $META | cut -c1-16,65-
  echo "PCBR_ROLES=merged both arms; fix 2 runs, base 1 run (PW); H02 fix 3, base 1"
  env | grep -E '^(PCBR|PCB_|PYTHON|VIRTUAL_ENV|OPENBLAS|OMP|LANG|LC_|XDG_|KICAD)' | sort; } > $O/ENV.txt 2>&1
# shards: "<id>=<pcb>" lines, round robin over the meta's order; boards whose pcb is missing are listed, not run
$PY - $META $O/shards $NS $C > $O/shards/SHARDS.txt <<'EOF'
import json, os, sys
meta, d, ns = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, os.path.join(sys.argv[4], "router", "py"))
import plat  # G: the queue holds the PC's paths; map them as run_set.load_queue does
q = json.load(open(meta, encoding="utf-8"))
for x in q:
    x["pcb"] = plat.map_path(x["pcb"])
bad = [x["id"] for x in q if any(c in x["id"] + x["pcb"] for c in ",=")]  # lk_jitter's id-list separators
miss = [x["id"] for x in q if not os.path.exists(x["pcb"])]
ok = [x for x in q if os.path.exists(x["pcb"]) and x["id"] not in bad]
print("not runnable (',' or '=' in id or path):", bad)
for k in range(ns):
    with open(os.path.join(d, "s%d.txt" % k), "w", encoding="utf-8") as f:
        f.write("\n".join("%s=%s" % (x["id"], x["pcb"]) for x in ok[k::ns]) + "\n")
print("boards", len(q), "present", len(ok), "missing", len(miss), miss[:20])
EOF
cat $O/shards/SHARDS.txt
xdg() {  # <dir>: a private copy of the box's KiCad config
  mkdir -p $1/config $1/cache; [ -d $XDG_CONFIG_HOME/kicad ] && cp -a $XDG_CONFIG_HOME/kicad $1/config/ 2>/dev/null
}
pids=""
for k in $(seq 0 $((NS - 1))); do
  xdg $W/xdg$k
  (XDG_CONFIG_HOME=$W/xdg$k/config XDG_CACHE_HOME=$W/xdg$k/cache nice -n 10 $PY $J/lk_jitter.py @$O/shards/s$k.txt $ING \
     $O/rows_s$k.jsonl $W/s$k --roles merged --mode one --runs 2 --base-runs 1 --pw $META --kpy $KPY --keep $O/pw_keep --keep-all \
     > $O/logs/s$k.log 2>&1; echo "shard $k rc=$? $(date -u +%FT%TZ)" >> $O/rc.txt) &
  pids="$pids $!"
done
xdg $W/xdgh
(XDG_CONFIG_HOME=$W/xdgh/config XDG_CACHE_HOME=$W/xdgh/cache nice -n 10 $PY $J/lk_jitter.py H02 $ING $O/rows_h02.jsonl \
   $W/h02 --roles merged --mode one --runs 3 --base-runs 1 --box $J/h02_pc_fix --keep $O/h02_keep --keep-all \
   --boards $K9 --kpy $KPY > $O/logs/h02.log 2>&1; echo "h02 rc=$? $(date -u +%FT%TZ)" >> $O/rc.txt) &
pids="$pids $!"
wait $pids
cat $O/rows_s*.jsonl > $O/rows_pw679.jsonl
$PY $J/lk_jitter_sum.py $O/rows_pw679.jsonl > $O/SUM_pw679.txt 2>&1
$PY $J/lk_jitter_sum.py $O/rows_h02.jsonl > $O/SUM_h02.txt 2>&1
(cd $O/h02_keep && sha256sum * > SHA256SUMS_keep.txt)
(cd $O/pw_keep && find . -type f -name '*.pcbr' | sort | while read f; do sha256sum "$f"; done > SHA256SUMS_keep.txt; echo "pw_keep files $(grep -c . SHA256SUMS_keep.txt) bytes $(du -sb . | cut -f1)" >> ../ENV.txt)
echo "end $(date -u +%FT%TZ); rows $(wc -l < $O/rows_pw679.jsonl) of $(grep -o 'present [0-9]*' $O/shards/SHARDS.txt)" >> $O/ENV.txt
rm -rf $W
cd $PCBR_DATA/runs/box && tar -czf /root/pcbr/outbox/jit_$T$SUF.tgz jit_$T$SUF
sha256sum /root/pcbr/outbox/jit_$T$SUF.tgz > /root/pcbr/outbox/jit_$T$SUF.tgz.sha256
echo "rc=0 t=$(date -u +%FT%TZ)" > $PCBR_DATA/runs/box/JIT_${T}${SUF}_DONE
tail -n 4 $O/SUM_pw679.txt; cat $O/SUM_h02.txt
