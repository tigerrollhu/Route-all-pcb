#!/bin/bash
# chk16.sh: what E0 item 2 needs on the box: env.sh, the 441f46c tag's router / harness, the KiCad python, disk (G)
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  local b c; b=${PCBR_BOX:-/root/pcbr}; c=$(readlink -f "$b/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  PCBR_DATA=${PCBR_DATA:-$b/data} python3 -B "$c/harness/kicad_env.py" run -- "$@"
}
cat /root/pcbr/env.sh
ls -d /root/pcbr/code/441f46c-202611150130/router/py/ingest.py /root/pcbr/code/441f46c-202611150130/harness/kicad_env.py
sha256sum /root/pcbr/code/441f46c-202611150130/router/py/ingest.py | cut -c1-16
kpriv /usr/bin/python3 -c 'import pcbnew; print("pcbnew", pcbnew.Version())'
ls /usr/local/bin/kicad-cli /usr/bin/kicad-cli 2>&1
df -h /root/pcbr | tail -1
ls -d /root/pcbr/data/e0check* /root/pcbr/data/runs/box/e0check* 2>&1
