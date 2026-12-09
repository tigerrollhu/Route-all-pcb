#!/bin/bash
# launch_rec.sh (G, 11-16): the run record and the quiet check for one box launch (design/RUN_RECORDS.md), then the
# command itself, unchanged, in the foreground.
#   bash launch_rec.sh <log dir> <command ...>
# Writes <log dir>/RUNARGS.txt before the command starts: argv, cwd, the sha256 of every file named in the argv, and
# the env by RUN_RECORDS.md's prefixes only (never the whole env), as the launch sees it and as it reads after
# /root/pcbr/env.sh (which the box scripts source). Exit 4 if a job process runs (the box must be quiet). The
# command's stdout / stderr go where the launcher's go (the launch's run.out in <log dir>); its rc is appended.
# Deletes nothing (G)
set -u
L=$1; shift
[ -d "$L" ] || { echo "no log dir $L"; exit 1; }
[ -e "$L/RUNARGS.txt" ] && { echo "exists $L/RUNARGS.txt"; exit 1; }
PFX='^(PCBR_|S5U_|KICAD|JAVA|PYTHON|OMP_|OPENBLAS_|RAYON_|MKL_|CARGO_|RUSTUP_|PATH=)|^[A-Za-z0-9_]*_NUM_THREADS='
n=$(pgrep -fc '[r]un_set.py'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava')
f=$(pgrep -fc '[t]2r_pool.py|[t]2r_job.py|[r]ejudge_|[h]15x_|[b]and_driver.py|[p]roof_box.py|[f]1_run.py|[s]5u_run.py|[s]ignoff_retry_box.py|[t]2r_ro\.py|[g]en_readout.py|[k]icad_watch.sh|[c]argo |[r]ustc ')
{
  echo "== $(date -u +%FT%TZ) launch (launch_rec.sh, pid $$)"
  echo "quiet check: run_set $n pcbr $k java $j other $f; load $(cut -d' ' -f1-3 /proc/loadavg)"
  echo "memory: $(grep -E '^(MemTotal|MemAvailable):' /proc/meminfo | tr -s ' ' | tr '\n' ' ')"
  echo "argv: $*"
  echo "cwd: $(pwd)"
  for a in "$@"; do [ -f "$a" ] && echo "sha256 $(sha256sum "$a")"; done
  echo "env at launch (design/RUN_RECORDS.md prefixes only):"
  env | grep -E "$PFX" | sort
  echo "env after /root/pcbr/env.sh (the same prefixes only):"
  ( . /root/pcbr/env.sh; env | grep -E "$PFX" | sort )
} > "$L/RUNARGS.txt"
[ "$n$k$j$f" = "0000" ] || { echo "box not quiet: not started" >> "$L/RUNARGS.txt"; echo "box not quiet"; exit 4; }
"$@"; rc=$?
echo "$(date -u +%FT%TZ) rc $rc" >> "$L/RUNARGS.txt"
exit $rc
