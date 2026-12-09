#!/bin/bash
# run_diag.sh (G, 11-16): the HT-35 arm I diagnostic, one step at a time, alone on the box, after ROLES_HT35_DONE.
# (a) ht35hist.py (read-only), (d) ht35diag.py all (KiCad steps alone: 4 ingest crashes, 6 sign-off applies in the
# four env x roles cells), (e) ht35cross.py (pcbr check, read-only on the sets). Marker R/HT35DIAG_9c73490_DONE.
set -u
. /root/pcbr/env.sh
R=/root/pcbr/data/runs/box
D=/root/pcbr/tmp/ht35d
O=$R/ht35diag_9c73490_r1
PY=/root/pcbr/venv/bin/python
note() { echo "$(date -u +%FT%TZ) $*"; }
trap 'note "exit"; echo "rc=$? t=$(date -u +%FT%TZ)" > $R/HT35DIAG_9c73490_DONE' EXIT
[ -s $R/ROLES_HT35_DONE ] || { note "no ROLES_HT35_DONE: stop"; exit 3; }
n=$(pgrep -fc '[r]un_set.py run'); g=$(ps -eo args | grep -c '[r]oles_ht35b.sh'); k=$(ps -eo comm | grep -c '^pcbr$')
[ "$n$g$k" = "000" ] || { note "box not quiet: run_set $n gate $g pcbr $k: stop"; exit 4; }
[ -e $O ] && { note "exists: $O"; exit 5; }
note "load $(cut -d' ' -f1-3 /proc/loadavg)"
note "(a) history"; nice -n 10 $PY -I $D/ht35hist.py $D/hist.json > $D/hist.txt 2>&1; note "(a) rc $?"
note "(d) KiCad steps alone"; $PY -I $D/ht35diag.py $O all; note "(d) rc $?"
note "(e) cross-check"; $PY -I $D/ht35cross.py > $D/cross.txt 2>&1; note "(e) rc $?"
note "load $(cut -d' ' -f1-3 /proc/loadavg)"
