#!/bin/bash
# start_lock.sh <set> <queue> <workers> <threads> [run_set.py options]: `box.sh start` with the set's own judge lock
# and KiCad config dir (coordinator 11-15, adopted after the identity test box/lockid.py, R/lockid_L0new2). The
# run_set driver runs the judge step (bench.augment: judge extras + fab_floor) in its own process under
# PCBR_KICAD_LOCK of its environment; unset, that is runs/.kicad_lock_D, one lock for every driver on the box. Here the
# driver gets
#   PCBR_KICAD_LOCK  = $PCBR_DATA/runs/box/judgecfg/<set>/judge.lock
#   XDG_CONFIG_HOME  = $PCBR_DATA/runs/box/judgecfg/<set>/config  (a byte copy of /root/pcbr/xdg/config, made now)
#   XDG_CACHE_HOME   = $PCBR_DATA/runs/box/judgecfg/<set>/cache   (empty, as /root/pcbr/xdg/cache is)
# Everything else as box.sh start: env.sh, the queue resolved as box.sh resolves it, code/current's run_set.py,
# bin/current's pcbr. The board processes are unchanged (run_set gives each worker its own lock and config copy, seeded
# from the driver's XDG_CONFIG_HOME, which is this byte copy). KiCad rewrites kicad/9.0/kicad_common.json of the
# shared config on every judge run, so the copy is checked against the source and retaken (up to 10 times) until both
# listings agree. Prints "judge lock: per set, config copy <sha16>" (sha256 of the copy's "sha256 size path" listing),
# also written to judgecfg/<set>/CONFIG.txt, copied to <set>/JUDGE_LOCK.txt once run_set has made the set dir, and
# appended to $LOCK_LOG when that is set (the caller's run header) (G)
# XDG_DATA_HOME / XDG_STATE_HOME stay the box's shared /root/pcbr/xdg/data and /root/pcbr/xdg/state (env.sh), as for
# every driver and worker so far: confirmed on the box 2026-11-15 14:00Z (independent lock check's note) that both hold
# no file: data = 10 empty dirs (kicad/9.0/{plugins,scripting,template,projects,symbols,footprints,3dmodels,3rdparty}),
# all made 11-14 18:46Z and unchanged since; state = empty (box/l0/xdgdata.sh). Each start re-counts their files into
# CONFIG.txt and warns when that is not 0.
BOX=/root/pcbr; . $BOX/env.sh
set_name=$1; qn=$2; workers=$3; threads=$4; shift 4
JC=$PCBR_DATA/runs/box/judgecfg/$set_name
[ -e $JC ] && { echo "start_lock.sh: exists $JC"; exit 1; }
q=""
for c in "$qn" "$BOX/code/current/baseline/$qn" "$BOX/code/current/baseline/$qn.json" "$BOX/code/current/box/$qn" "$BOX/code/current/box/$qn.json"; do
  [ -f "$c" ] && { q=$(readlink -f "$c"); break; }
done
[ -n "$q" ] || { echo "start_lock.sh: no queue $qn"; exit 1; }
code=$(readlink -f "$BOX/code/current") || exit 1
pcbr=$(readlink -f "$BOX/bin/current/pcbr") || exit 1
listing() { (cd $1 && find . -type f | sort | while read f; do echo "$(sha256sum "$f" | cut -c1-64) $(stat -c %s "$f") $f"; done); }
mkdir -p $JC/cache || exit 1
ok=0
for try in 1 2 3 4 5 6 7 8 9 10; do
  rm -rf $JC/config; cp -a /root/pcbr/xdg/config $JC/config || exit 1
  lst=$(listing $JC/config); src=$(listing /root/pcbr/xdg/config)
  [ "$lst" = "$src" ] && { ok=1; break; }
  sleep 2
done
[ $ok = 1 ] || { echo "start_lock.sh: the copy differs from /root/pcbr/xdg/config after 10 tries"; exit 1; }
h=$(echo "$lst" | sha256sum | cut -c1-16)
line="judge lock: per set, config copy $h"
nds=$(find /root/pcbr/xdg/data /root/pcbr/xdg/state -type f 2>/dev/null | wc -l)
{ echo "set $set_name $(date -u +%FT%TZ): $line (copy try $try)"; echo "$lst"
  echo "shared XDG_DATA_HOME + XDG_STATE_HOME (/root/pcbr/xdg/data, /root/pcbr/xdg/state): $nds files (expected 0)"; } > $JC/CONFIG.txt
[ "$nds" = 0 ] || echo "start_lock.sh: WARNING the shared XDG data / state dirs hold $nds files (expected 0)"
echo "$line ($JC)"
[ -n "$LOCK_LOG" ] && echo "$(date -u +%FT%TZ) set $set_name: $line ($JC/CONFIG.txt)" >> "$LOCK_LOG"
export PCBR_KICAD_LOCK=$JC/judge.lock XDG_CONFIG_HOME=$JC/config XDG_CACHE_HOME=$JC/cache
"$BOX/venv/bin/python" "$code/box/run_set.py" start "$q" --set "$set_name" --pcbr "$pcbr" --workers "$workers" --threads "$threads" "$@"
rc=$?
[ -d $PCBR_DATA/runs/box/$set_name ] && cp $JC/CONFIG.txt $PCBR_DATA/runs/box/$set_name/JUDGE_LOCK.txt
exit $rc
