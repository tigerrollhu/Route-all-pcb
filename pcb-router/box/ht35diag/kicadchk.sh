#!/bin/bash
# kicadchk.sh (G): read-only KiCad check on the box (version, kicad-cli, pcbnew import); installs nothing
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  local b c; b=${PCBR_BOX:-/root/pcbr}; c=$(readlink -f "$b/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  PCBR_DATA=${PCBR_DATA:-$b/data} python3 -B "$c/harness/kicad_env.py" run -- "$@"
}
for c in /usr/local/bin/kicad-cli /usr/bin/kicad-cli; do [ -x $c ] && echo "kicad-cli at $c: $(kpriv $c version 2>/dev/null | head -n 1)"; done
command -v kicad-cli && kpriv kicad-cli version --format about 2>/dev/null | head -n 8
echo "== python3 used by the harness (PCB_KICAD_PY default /usr/bin/python3): $(readlink -f /usr/bin/python3) $(/usr/bin/python3 -V 2>&1)"
kpriv /usr/bin/python3 - <<'EOF' 2>&1 | grep -v "Font '"
import pcbnew
print("import pcbnew ok:", pcbnew.__file__)
print("pcbnew.Version():", pcbnew.Version())
try:
    print("pcbnew.FullVersion():", pcbnew.FullVersion())
except Exception as e:
    print("FullVersion n/a", e)
EOF
echo "== venv python: $(/root/pcbr/venv/bin/python -V 2>&1); import pcbnew there:"
kpriv /root/pcbr/venv/bin/python -c 'import pcbnew' 2>&1 | tail -n 1 || true
echo "== packages"; dpkg -l 2>/dev/null | grep -iE '^ii +kicad' | awk '{print $2, $3}' | head -n 10
ls -la /usr/local/lib/python3*/dist-packages/pcbnew.py /usr/lib/python3/dist-packages/pcbnew.py 2>/dev/null
