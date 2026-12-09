"""KiCad python: copy a board with one net edited for a negative test.

  python neg_edit.py <in.kicad_pcb> <out.kicad_pcb> <netname> [remove|detour] [delta_mm]
    remove: delete the longest straight segment of the net (breaks the net)
    detour: replace the longest straight segment A-B by A-M-B, M offset sideways so the net gets
            delta_mm longer (default 5 mm); connectivity is kept, so fromTo-based rules still apply
"""
import math
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\harness")
import kquiet  # noqa: E402,F401
import pcbnew  # noqa: E402

src, dst, net = sys.argv[1], sys.argv[2], sys.argv[3]
mode = sys.argv[4] if len(sys.argv) > 4 else "remove"
delta = float(sys.argv[5]) if len(sys.argv) > 5 else 5.0
b = pcbnew.LoadBoard(src)
segs = [t for t in b.GetTracks() if t.GetNetname() == net and t.Type() == pcbnew.PCB_TRACE_T]
if not segs:
    raise SystemExit("no segments on " + net)
s = max(segs, key=lambda t: t.GetLength())
L = s.GetLength()
if mode == "remove":
    print("removed %.4f mm on %s" % (L * 1e-6, net))
    b.Remove(s)
else:
    # copy the end points: GetStart()/GetEnd() return views that follow SetEnd()
    A = pcbnew.VECTOR2I(int(s.GetStart().x), int(s.GetStart().y))
    B = pcbnew.VECTOR2I(int(s.GetEnd().x), int(s.GetEnd().y))
    a = L / 2.0
    d = delta * 1e6
    h = math.sqrt((a + d / 2.0) ** 2 - a ** 2)
    ux, uy = (B.x - A.x) / L, (B.y - A.y) / L
    mx, my = (A.x + B.x) / 2.0 - uy * h, (A.y + B.y) / 2.0 + ux * h
    M = pcbnew.VECTOR2I(int(round(mx)), int(round(my)))
    s.SetEnd(M)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(M)
    t.SetEnd(B)
    t.SetWidth(s.GetWidth())
    t.SetLayer(s.GetLayer())
    t.SetNet(s.GetNet())
    b.Add(t)
    print("detour on %s: segment %.4f mm -> %.4f mm (+%.4f mm, offset %.3f mm)"
          % (net, L * 1e-6, (s.GetLength() + t.GetLength()) * 1e-6, (s.GetLength() + t.GetLength() - L) * 1e-6, h * 1e-6))
pcbnew.SaveBoard(dst, b)
