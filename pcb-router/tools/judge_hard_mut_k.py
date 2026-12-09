"""KiCad python: mutation for the c2 control of tools\\judge_hard.py (capped types counted by pcbr).

  KiCad9 python judge_hard_mut_k.py <in.kicad_pcb> <out.kicad_pcb>

Adds ONE via next to the closest pair of vias of two different nets (V of net A, W of net B): the new via
has net A, W's drill and a 0.02 mm annular ring, and its hole sits 0.02 mm from W's hole on the side of V.
That one via breaks hole_clearance, hole_to_hole, annular_width and copper clearance (it overlaps W's land)
at once, i.e. the types kicad-cli caps on the hard boards. Prints the edit.
"""
import math
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\harness")
import kquiet  # noqa: E402,F401
import pcbnew  # noqa: E402

src, dst = sys.argv[1], sys.argv[2]
b = pcbnew.LoadBoard(src)
vias = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetCode() > 0
        and t.GetViaType() == pcbnew.VIATYPE_THROUGH]
vias.sort(key=lambda v: (v.GetPosition().x, v.GetPosition().y))
best = None
for i, w in enumerate(vias):
    pw = w.GetPosition()
    for v in vias[i + 1:]:
        pv = v.GetPosition()
        if pv.x - pw.x > 3000000:
            break
        if v.GetNetCode() == w.GetNetCode():
            continue
        d = math.hypot(pv.x - pw.x, pv.y - pw.y)
        if d > 0 and (best is None or d < best[0]):
            best = (d, v, w)
if best is None:
    raise SystemExit("no pair of through vias of two nets within 3 mm")
d, v, w = best
pv, pw = v.GetPosition(), w.GetPosition()
ux, uy = (pv.x - pw.x) / d, (pv.y - pw.y) / d
drill = w.GetDrillValue()
off = drill + 20000  # hole centres one drill + 20 um apart: 20 um of wall between the holes
nv = pcbnew.PCB_VIA(b)
nv.SetPosition(pcbnew.VECTOR2I(int(round(pw.x + ux * off)), int(round(pw.y + uy * off))))
nv.SetViaType(pcbnew.VIATYPE_THROUGH)
nv.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
nv.SetDrill(drill)
try:
    nv.SetWidth(drill + 40000)
except TypeError:  # KiCad 9 padstack API
    nv.SetWidth(drill + 40000, pcbnew.F_Cu)
nv.SetNet(v.GetNet())
b.Add(nv)
p = nv.GetPosition()
print("mutation: via net %s at (%.4f, %.4f) mm, drill %.3f dia %.3f, next to via net %s at (%.4f, %.4f) (pair %.3f mm apart)"
      % (v.GetNetname(), p.x * 1e-6, p.y * 1e-6, drill * 1e-6, (drill + 40000) * 1e-6, w.GetNetname(),
         pw.x * 1e-6, pw.y * 1e-6, d * 1e-6))
pcbnew.SaveBoard(dst, b)
