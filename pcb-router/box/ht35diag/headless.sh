#!/bin/bash
# headless.sh (G): read-only headless check for the R2 pack's kquiet (the older form, always wx.App(False))
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  local b c; b=${PCBR_BOX:-/root/pcbr}; c=$(readlink -f "$b/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  PCBR_DATA=${PCBR_DATA:-$b/data} python3 -B "$c/harness/kicad_env.py" run -- "$@"
}
echo "DISPLAY=${DISPLAY:-unset} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-unset}"
echo "xvfb-run: $(command -v xvfb-run || echo none); Xvfb: $(command -v Xvfb || echo none)"
cd /root/pcbr/tmp
echo "== import wx in /usr/bin/python3"
timeout 60 /usr/bin/python3 -c 'import wx; print("wx", wx.version())' 2>&1 | tail -n 2; echo "rc ${PIPESTATUS[0]}"
echo "== the pack kquiet body (wx.App(False) headless), then import pcbnew"
cat > /root/pcbr/tmp/ht35d/kq_old_test.py <<'EOF'
try:
    import wx
    _app = wx.App(False) if not wx.GetApp() else wx.GetApp()
    wx.Log.SetActiveTarget(wx.LogStderr())
    wx.Log.SetLogLevel(wx.LOG_Warning)
    print("wx app made:", _app)
except Exception as e:
    print("wx missing or failed:", repr(e))
import pcbnew
print("pcbnew", pcbnew.Version())
EOF
kpriv timeout 60 /usr/bin/python3 /root/pcbr/tmp/ht35d/kq_old_test.py 2>&1 | grep -v "Font '" | tail -n 5; echo "rc ${PIPESTATUS[0]}"
