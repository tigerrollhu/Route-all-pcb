"""Copper per layer of a pcbr pair arm, and the mechanism line of item 12's merged-roles probe on H37
(design\\ITEM12_NEXT_FABLE.md section 3: at least 6 of H37's 60 pairs have a segment on Int2 or Int3).
  python layer_use.py <boards_dir> <dir> <tag> <H> [<layer>,<layer>... [<line>]]
Per copper layer (index, name, role in that board.pcbr): pairs with a track on it, tracks, length mm. A pair is a
PAIR line of <H>_<tag>.txt (status not `nothing`); its copper is every track of its two nets in <H>_<tag>.routes.
With layers: "MECH pairs with a track on <layers>: N of M" and, with <line>, "met" when N >= line, else "not met".
"""
import math
import os
import sys
from collections import defaultdict

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402


def main():
    bdir, d, tag, h = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    want = [int(x) for x in sys.argv[5].split(",")] if len(sys.argv) > 5 else []
    line = int(sys.argv[6]) if len(sys.argv) > 6 else None
    bid = next(x for x in sorted(os.listdir(bdir)) if x.startswith(h + "_"))
    b = pcbr_io.read_board(os.path.join(bdir, bid, "board.pcbr"))
    idx = {n["name"]: i for i, n in enumerate(b["nets"])}
    pairs = []
    for ln in open(os.path.join(d, "%s_%s.txt" % (h, tag)), encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
        if kv.get("status") == "nothing":
            continue
        p, n = idx.get(pcbr_io.dec(t[3])), idx.get(pcbr_io.dec(t[4]))
        pairs.append((pcbr_io.dec(t[3]), p, n))
    rt = pcbr_io.read_routes(os.path.join(d, "%s_%s.routes" % (h, tag)))
    on = defaultdict(set)   # net -> layers with a track
    segs, mm = defaultdict(int), defaultdict(float)
    for tr in rt["tracks"]:
        on[tr["net"]].add(tr["layer"])
        segs[tr["layer"]] += 1
        mm[tr["layer"]] += math.dist(tr["a"], tr["b"]) / 1e6
    print("%s %s %s: %d pairs; board %s" % (h, tag, d, len(pairs), bid))
    for i, la in enumerate(b["layers"]):
        np_ = sum(1 for _, p, n in pairs if i in on.get(p, ()) or i in on.get(n, ()))
        print("  L%d %s (role %s): pairs %d, tracks %d, %.1f mm" % (i, la["name"], la["role"], np_, segs[i], mm[i]))
    if want:
        names = ", ".join("L%d %s" % (i, b["layers"][i]["name"]) for i in want)
        hit = [nm for nm, p, n in pairs if any(i in on.get(p, ()) or i in on.get(n, ()) for i in want)]
        verdict = "" if line is None else ("; line >= %d: %s" % (line, "met" if len(hit) >= line else "not met"))
        print("MECH pairs with a track on %s: %d of %d%s" % (names, len(hit), len(pairs), verdict))
        for nm in hit:
            print("   " + nm)


if __name__ == "__main__":
    main()
