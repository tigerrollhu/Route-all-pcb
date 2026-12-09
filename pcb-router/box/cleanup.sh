#!/usr/bin/env bash
# box/cleanup.sh: delete all our code and data from the box before it is returned (owner: G).
#
#   bash /root/pcbr_cleanup.sh            dry run: lists our processes and what would be deleted
#   bash /root/pcbr_cleanup.sh --yes      stops our processes (exact PIDs), deletes $BOX, verifies
#
# "Ours" = the tree $BOX (default /root/pcbr; install.sh put env.sh, venv, rustup, cargo, pip cache,
# KiCad's XDG config/cache, TMPDIR, code, boards, runs, logs, archives there) and this script.
# Processes: only those whose command line names a path under $BOX/ (our drivers, pipelines,
# pcbr, KiCad python, cargo, java with our jar), each printed with its full command line first,
# killed by exact PID. Outside $BOX only the /tmp files PCBWorld's prep scripts leave (listed
# below) are deleted. System packages (KiCad, Java, build tools
# from apt) and the PPA entry stay: they are no code or data of ours. Run it from outside $BOX
# (sync.ps1 copies it to /root/pcbr_cleanup.sh).
set -uo pipefail
BOX=${PCBR_BOX:-/root/pcbr}
YES=0
[ "${1:-}" = --yes ] && YES=1
PROC=/proc

# L21 (coordinator 11-17): a pid names a process only with its starttime (/proc/<pid>/stat field 22, clock ticks since
# boot); a listed pid can end and be reused before its signal, so each signal goes through sig_checked
start_of() {  # the starttime of the live process $1, or nothing (rc 1)
  local s
  s=$(cat "$PROC/$1/stat" 2>/dev/null) || return 1
  s=${s##*) }
  set -- $s
  [ -n "${20:-}" ] || return 1
  echo "${20}"
}

ours() {  # "pid:starttime" of processes whose argv names a path under $BOX/, never this script or its parent shell;
          # the starttime read before and after the command line, so the pair names the process whose argv matched
  local me=$$ pp=$PPID
  for d in "$PROC"/[0-9]*; do
    local p=${d#"$PROC"/} s1 s2
    [ "$p" = "$me" ] || [ "$p" = "$pp" ] && continue
    [ -r "$d/cmdline" ] || continue
    s1=$(start_of "$p") || continue
    if tr '\0' '\n' < "$d/cmdline" 2>/dev/null | grep -qF "$BOX/"; then
      s2=$(start_of "$p") || continue
      [ "$s1" = "$s2" ] && echo "$p:$s1"
    fi
  done
}

sig_checked() {  # kill -$1 the pid $2 only while it is the process created at starttime $3; else nothing and a line
  local now
  now=$(start_of "$2")
  if [ -n "$now" ] && [ "$now" = "$3" ]; then kill "-$1" "$2" 2>/dev/null; return 0; fi
  echo "  not $1: pid $2 is no longer the process listed (starttime $3, now ${now:-gone})"
  return 1
}

# FX-CLEANUP sources this file with PCBR_CLEANUP_LIB=1 for the functions above; nothing below runs then
if [ "${PCBR_CLEANUP_LIB:-}" = 1 ]; then return 0 2>/dev/null || exit 0; fi

# guard: an absolute path, our marker file inside, not a system directory
case "$BOX" in /root/pcbr*|/workspace/pcbr*) ;; *) echo "refusing: BOX=$BOX is not /root/pcbr* or /workspace/pcbr*"; exit 2 ;; esac
if [ -d "$BOX" ] && [ ! -f "$BOX/.pcbr_box" ]; then echo "refusing: $BOX has no .pcbr_box marker (not created by install.sh)"; exit 2; fi
SELF=$(readlink -f "$0")
case "$SELF" in "$BOX"/*) echo "refusing: run this script from outside $BOX (cp it to /root/pcbr_cleanup.sh)"; exit 2 ;; esac

echo "== processes with a path under $BOX/ on their command line"
PIDS=$(ours)
for e in $PIDS; do p=${e%%:*}; echo "  $p (starttime ${e#*:}): $(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null | cut -c1-300)"; done
[ -z "$PIDS" ] && echo "  none"
# PCBWorld's prep scripts (run by prep_pw.py) write these to /tmp: a fixed helper file of
# make_guide.py, and mkdtemp dirs of drc_fix_v9.py / convert_v9.py that a killed run leaves behind
TMPS=$(ls -d /tmp/_make_guide_refill_helper.py /tmp/drc_v9_* /tmp/convert_v9_* 2>/dev/null)
echo "== would delete"
[ -d "$BOX" ] && du -sh "$BOX" 2>/dev/null
for t in $TMPS; do echo "  $t"; done
echo "  $SELF (this script)"
if [ $YES -ne 1 ]; then echo "dry run; pass --yes to do it"; exit 0; fi

for round in 1 2 3; do
  PIDS=$(ours)
  [ -z "$PIDS" ] && break
  for e in $PIDS; do sig_checked STOP "${e%%:*}" "${e#*:}"; done   # freeze first: no new children
  for e in $PIDS; do sig_checked KILL "${e%%:*}" "${e#*:}" && echo "killed ${e%%:*}"; done
  sleep 1
done
LEFT=$(ours)
[ -n "$LEFT" ] && { echo "processes still alive: $LEFT; not deleting"; exit 1; }

if [ -d "$BOX" ]; then
  rm -rf --one-file-system "$BOX"
fi
if [ -e "$BOX" ]; then echo "FAIL: $BOX still exists"; exit 1; fi
for t in $TMPS; do case "$t" in /tmp/_make_guide_refill_helper.py|/tmp/drc_v9_*|/tmp/convert_v9_*) rm -rf "$t"; echo "deleted $t" ;; esac; done
echo "deleted $BOX"
echo "check: $(ls -d "$BOX" 2>&1 | head -1)"
echo "remaining under /root: $(ls -A /root 2>/dev/null | tr '\n' ' ')"
rm -f "$SELF"
echo "CLEANUP OK $(date -u +%FT%TZ)"
