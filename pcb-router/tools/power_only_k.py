"""KiCad python: power_only_k.py <in.kicad_pcb> <out.kicad_pcb>
A power-only stand-in for a routed board (fromto_false_test.py, when no M3 output exists): a copy of the board
with every track, arc and via removed whose net has no zone (the nets a power-only run leaves open, as in
D's probe 'H13 human, every non-zone-net track/via removed', results\\M3\\NOTES.md); zones are refilled."""
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\harness")
import kquiet  # noqa: E402,F401
import pcbnew  # noqa: E402
import kboard  # noqa: E402

src, dst = sys.argv[1], sys.argv[2]
b = pcbnew.LoadBoard(src)
zone_nets = set(z.GetNetCode() for z in b.Zones() if not z.GetIsRuleArea() and z.GetNetCode() > 0)
gone = [t for t in b.GetTracks() if t.GetNetCode() not in zone_nets]
for t in gone:
    b.Remove(t)
ok, _ = kboard.refill(b)
pcbnew.SaveBoard(dst, b)
print("removed", len(gone), "of", len(gone) + len(b.GetTracks()), "track items; zone nets", len(zone_nets), "refill", ok)
