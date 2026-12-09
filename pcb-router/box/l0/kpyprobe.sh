#!/bin/bash
# kpyprobe.sh: the box's KiCad python (env.sh, kicad_env.py), and the sha256 of L0's six rows.jsonl (G)
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  local b c; b=${PCBR_BOX:-/root/pcbr}; c=$(readlink -f "$b/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  PCBR_DATA=${PCBR_DATA:-$b/data} python3 -B "$c/harness/kicad_env.py" run -- "$@"
}
R=/root/pcbr/data/runs/box
grep -n -i 'kicad\|XDG\|PY' /root/pcbr/env.sh | head -20
grep -n 'KICAD_PY' /root/pcbr/code/fd79fd0-202611142309/harness/kicad_env.py | head -8
for p in /usr/bin/python3 /usr/local/bin/python3; do [ -x $p ] && echo "$p: $(kpriv $p -c 'import pcbnew, sys; print(sys.version.split()[0], pcbnew.__file__, pcbnew.Version())' 2>&1 | tail -n 1)"; done
echo "== L0 rows.jsonl"
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
  echo "$(sha256sum $R/$s/rows.jsonl | cut -c1-64) $(stat -c %s $R/$s/rows.jsonl) $s/rows.jsonl"; done
echo "== orig paths of PW-679 OLD rows: $(grep -o '"orig": "[^"]*"' $R/pw679_fd79fd0_L0old/rows.jsonl | sort -u | wc -l) unique"
grep -o '"orig": "[^"]*"' $R/pw679_fd79fd0_L0old/rows.jsonl | head -n 2
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
