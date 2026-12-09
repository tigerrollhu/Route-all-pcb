#!/usr/bin/env bash
# FX-CLEANUP's bash half (run by run_fx.py): sources box/cleanup.sh with PCBR_CLEANUP_LIB=1 (its functions only; the
# script returns before its body), points PROC at a stand-in proc dir and replaces kill with a stand-in that records.
#   bash fx.sh <cleanup.sh> <stand-in proc dir> <kill log>
set -u
SCRIPT=$1; FAKE=$2; KLOG=$3
: > "$KLOG"
PCBR_CLEANUP_LIB=1 . "$SCRIPT" || { echo "RESULT source_failed"; exit 0; }
PROC=$FAKE
kill() { echo "$*" >> "$KLOG"; return 0; }
echo "RESULT ours $(ours | sort | tr '\n' ' ')"
out=$(sig_checked STOP 5101 9000); rc=$?
echo "RESULT stop5101 $rc $out"
cp "$KLOG" "$KLOG.1"
: > "$KLOG"
# 5103 ends and its pid is taken by another process (another starttime and command line)
printf '5103 (sshd) S 1 5103 5103 0 -1 4194560 100 0 0 0 0 0 0 0 20 0 1 0 9999 0 0\n' > "$FAKE/5103/stat"
printf 'sshd\0-D\0' > "$FAKE/5103/cmdline"
out=$(sig_checked KILL 5103 9100); rc=$?
echo "RESULT kill5103 $rc $out"
