"""Router-contract count of a routes file's vias against the board's via padstacks (coordinator 11-15, VIAMIN arm;
the judge's via_below_class rule, FORMAT.md Change 2026-11-15a item 36):
  python via_contract.py <board.pcbr> <routes> [more routes ...]
A via (V net span x y dia drill) is below its class when its padstack is under every VIARULE row of the net's class on
that span (dia < row dia or drill < row drill for each row). It is exempt when its land disc (dia / 2) lies wholly
inside a BGA region with a VIAMIN record of (class, span, region) and it is at least that minimum. Prints per file:
vias, below class, exempt, violations (below and not exempt: must be 0).
"""
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402


def disc_in_region(reg, x, y, r):
    for poly in reg["polys"]:
        outer, holes = poly[0], poly[1:]
        if pcbr_io._in_ring(x, y, outer) and pcbr_io._ring_dist(x, y, outer) >= r and not any(
                pcbr_io._in_ring(x, y, h) or pcbr_io._ring_dist(x, y, h) < r for h in holes):
            return True
    return False


b = pcbr_io.read_board(sys.argv[1])
rows = {}
for v in b["viarules"]:
    rows.setdefault((v["cls"], v["sid"]), []).append((v["dia"], v["drill"]))
vmin = {}
for m in b.get("viamin", []):
    vmin.setdefault((m["cls"], m["sid"]), []).append(m)
for path in sys.argv[2:]:
    n = below = exempt = bad = 0
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "V":
            continue
        net, sid, x, y, dia, drill = (int(q) for q in t[1:7])
        n += 1
        cls = b["nets"][net]["cls"]
        rs = rows.get((cls, sid), [])
        if not rs or not all(dia < d or drill < dr for d, dr in rs):
            continue
        below += 1
        ok = any(dia >= m["dia"] and drill >= m["drill"] and disc_in_region(b["regions"][m["rid"]], x, y, dia / 2.0)
                 for m in vmin.get((cls, sid), []))
        exempt += ok
        bad += not ok
    print("%s: vias %d, below class %d, exempt (inside a BGA region, at least VIAMIN) %d, violations %d" % (path, n, below, exempt, bad))
