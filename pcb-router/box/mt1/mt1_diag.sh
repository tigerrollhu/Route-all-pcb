#!/bin/bash
# mt1_diag.sh (G, 11-16; director's ruling 10, design/CRASH_RETRY_FABLE.md §7 / §6 item 1): a diagnostic, reported only.
# One KiCad sign-off apply per case: tag 9c73490-202611151253's router/py/signoff.py --kicad-apply, run directly under
# KiCad's python (/usr/bin/python3; no retry at that commit; no test hook exists in that tree, checked below; the
# PCBR_TEST_* hooks unset anyway). Four runs, one at a time, alone, in this order:
#   H12 as-is, H12 MT1, H37 MT1, H37 as-is
# Per run, a new dir <out>/<run>: in/ = copies of the identity test's staged inputs (B_signoff/<id>/in/wd: bare.kicad_pcb
# and its .kicad_pro / .kicad_prl / .kicad_dru; apply.json of the board's accepted old run, = the gate's); xdg/config = a
# fresh copy of the config template /root/pcbr/xdg/config (run_set's, listing hash d9c873407d0423a8), xdg/cache empty;
# MT1 runs add <out>/<run>/xdg/config/kicad/9.0/kicad_advanced (this kit's file: MaximumThreads=1).
# The env as harness kicad_env() gives the apply (PYTHONHOME / PYTHONPATH / VIRTUAL_ENV out, PATH with /usr/local/bin
# first, OMP / OPENBLAS = 1) plus XDG_CONFIG_HOME / XDG_CACHE_HOME of the run, and PYTHONDONTWRITEBYTECODE=1 so the tag
# tree gets no new __pycache__ files. Records: FACTS.txt (core settings, where kicad_advanced is read, template and tag
# checks), per run RESULT.txt (rc, signal, seconds), stdout / stderr, sha256 of inputs and of the config before / after,
# and the apply process's peak thread count, read from outside (/proc/<pid>/status every 0.2 s) to see whether
# MaximumThreads=1 took effect.
# The identity test's dirs and the template are only read. Deletes nothing.
# Usage: bash mt1_diag.sh <out dir (new)>
set -u
O=${1:?out dir}
K=$(cd "$(dirname "$0")" && pwd)
[ -e "$O" ] && { echo "exists $O"; exit 1; }
mkdir -p "$O"
C=/root/pcbr/code/9c73490-202611151253
SR=/root/pcbr/data/runs/box/signoff_retry_9c73490-202611151253/B_signoff
TPL=/root/pcbr/xdg/config
KPY=/usr/bin/python3
KS=/root/pcbr/build/kicad-src
lst() { ( cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum ); }
quiet() {
  local n k j
  n=$(pgrep -fc '[r]un_set.py|[t]2r_pool.py|[t]2r_job.py|[b]and_driver.py|[p]roof_box.py|[s]5u_run.py|[s]ignoff_retry_box.py|[r]ejudge_|[c]argo |[r]ustc ')
  k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava')
  echo "quiet check $(date -u +%FT%TZ): jobs $n pcbr $k java $j; load $(cut -d' ' -f1-3 /proc/loadavg)"
  [ "$n$k$j" = "000" ]
}
{
  echo "== mt1_diag.sh $(date -u +%FT%TZ) sha256 $(sha256sum "$0" | cut -c1-64); kit $K"
  echo "kicad_advanced (kit) sha256 $(sha256sum $K/kicad_advanced | cut -c1-64); content: $(cat $K/kicad_advanced)"
  echo "== core dumps (read only)"
  echo "ulimit -c: $(ulimit -c)"
  echo "core_pattern: $(cat /proc/sys/kernel/core_pattern)"
  echo "core_uses_pid: $(cat /proc/sys/kernel/core_uses_pid 2>&1)"
  ls -la /var/lib/vastai_kaalia/data 2>&1 | head -n 20
  echo "== where kicad_advanced is read (KiCad 9.0.8 source on the box, $KS, and the installed library)"
  echo "source tree: $(ls -d $KS 2>&1); version: $(cat $KS/kicad_version.txt $KS/VERSION 2>/dev/null | head -n 2)"
  grep -rn -e 'kicad_advanced' $KS/common --include=*.cpp --include=*.h 2>&1 | head -n 20
  grep -n -e 'MaximumThreads' -e 'AdvancedConfig\|GetUserSettingsPath\|getAdvancedCfgFilename\|configFilename' $KS/common/advanced_config.cpp 2>&1 | head -n 40
  grep -n -A10 'getAdvancedCfgFilename()' $KS/common/advanced_config.cpp 2>&1 | head -n 40
  grep -n -A25 'PATHS::GetUserSettingsPath\|PATHS::getUserSettingsPath\|PATHS::CalculateUserSettingsPath' $KS/common/paths.cpp 2>&1 | head -n 90
  grep -rn 'm_MaximumThreads' $KS/common $KS/include $KS/libs 2>&1 | head -n 20
  for L in $(ls /usr/local/lib/libkicommon.so* /usr/local/lib/x86_64-linux-gnu/libkicommon.so* /usr/local/lib/kicad/libkicommon.so* 2>/dev/null); do
    echo "$L: lines with MaximumThreads $(grep -c -a MaximumThreads $L), with kicad_advanced $(grep -c -a kicad_advanced $L), sha256 $(sha256sum $L | cut -c1-16)"
  done
  echo "== template $TPL (files, sha256)"
  lst $TPL
  echo "== tag $C: test hooks in *.py (expect none)"
  grep -rln -e _test_segv -e PCBR_TEST_ $C --include=*.py || echo "none"
  echo "signoff.py sha256 $(sha256sum $C/router/py/signoff.py | cut -c1-64)"
  echo "== PCBR_TEST_* in this env (expect none): $(env | grep -c '^PCBR_TEST_')"
} > $O/FACTS.txt 2>&1
one() {
  local name=$1 bid=$2 mt=$3 src=$4 d f rc sig t0 t1
  d=$O/$name
  quiet >> $O/RUNS.log || { echo "$name: box not quiet, stop" >> $O/RUNS.log; exit 4; }
  mkdir -p $d/in $d/xdg
  for f in bare.kicad_pcb bare.kicad_pro bare.kicad_prl bare.kicad_dru; do
    [ -f $SR/$bid/in/wd/$f ] && cp -p $SR/$bid/in/wd/$f $d/in/$f
  done
  cp -p $SR/$bid/runs/$src/boards/$bid/apply.json $d/in/apply.json || { echo "$name: no apply.json" >> $O/RUNS.log; exit 1; }
  cp -a $TPL $d/xdg/config
  mkdir $d/xdg/cache
  [ "$mt" = 1 ] && cp -p $K/kicad_advanced $d/xdg/config/kicad/9.0/kicad_advanced
  lst $d/in > $d/inputs.sha256
  lst $d/xdg/config > $d/config_before.sha256
  ls -la /var/lib/vastai_kaalia/data > $d/coredir_before.txt 2>&1
  t0=$(date +%s.%N)
  ( cd $d && exec env -u PYTHONHOME -u PYTHONPATH -u VIRTUAL_ENV -u PCBR_TEST_APPLY_SEGV -u PCBR_TEST_PASS1_SEGV \
      PATH=/usr/local/bin:$PATH OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 \
      XDG_CONFIG_HOME=$d/xdg/config XDG_CACHE_HOME=$d/xdg/cache \
      timeout 1800 $KPY $C/router/py/signoff.py --kicad-apply $d/in/bare.kicad_pcb $d/in/apply.json $d/out.kicad_pcb $d/out_stats.json \
      > $d/stdout.txt 2> $d/stderr.txt ) &
  tp=$!
  # read-only watch from outside: the apply process's thread count (/proc/<pid>/status), sampled every 0.2 s
  maxth=0; ns=0
  while kill -0 $tp 2>/dev/null; do
    for c in $(pgrep -P $tp); do
      th=$(awk '/^Threads:/{print $2}' /proc/$c/status 2>/dev/null)
      [ -n "$th" ] && { ns=$((ns + 1)); [ "$th" -gt "$maxth" ] && maxth=$th; }
    done
    sleep 0.2
  done
  wait $tp
  rc=$?
  t1=$(date +%s.%N)
  echo "max threads of the apply process $maxth over $ns samples" > $d/threads.txt
  sig=-; [ $rc -gt 128 ] && [ $rc -lt 160 ] && sig=$((rc - 128)) && sig="$sig ($(kill -l $sig 2>/dev/null))"
  [ $rc = 124 ] && sig="timeout 1800 s"
  lst $d/xdg/config > $d/config_after.sha256
  lst $d/xdg/cache > $d/cache_after.sha256
  ls -la /var/lib/vastai_kaalia/data > $d/coredir_after.txt 2>&1
  {
    echo "run $name board $bid MaximumThreads=1: $([ $mt = 1 ] && echo yes || echo no) apply.json from $src"
    echo "rc $rc signal $sig seconds $(awk -v a=$t0 -v b=$t1 'BEGIN{printf "%.2f", b-a}')"
    echo "out.kicad_pcb $([ -f $d/out.kicad_pcb ] && sha256sum $d/out.kicad_pcb | cut -c1-64 || echo absent)"
    echo "out_stats.json $([ -f $d/out_stats.json ] && sha256sum $d/out_stats.json | cut -c1-64 || echo absent)"
    echo "config changed by the run: $(cmp -s $d/config_before.sha256 $d/config_after.sha256 && echo no || echo yes); cache files after: $(wc -l < $d/cache_after.sha256)"
    echo "stderr bytes $(wc -c < $d/stderr.txt); core dir changed: $(cmp -s $d/coredir_before.txt $d/coredir_after.txt && echo no || echo yes)"
    cat $d/threads.txt
  } > $d/RESULT.txt
  echo "$(date -u +%FT%TZ) $name: $(sed -n 2p $d/RESULT.txt)" >> $O/RUNS.log
}
echo "start $(date -u +%FT%TZ)" > $O/RUNS.log
one 1_H12_asis H12_antmicro-stm32h7-hdmi-board 0 old_try1
one 2_H12_mt1 H12_antmicro-stm32h7-hdmi-board 1 old_try1
one 3_H37_mt1 H37_thunderscope-rev-5-3 1 old_try2
one 4_H37_asis H37_thunderscope-rev-5-3 0 old_try2
echo "end $(date -u +%FT%TZ)" >> $O/RUNS.log
cat $O/RUNS.log
