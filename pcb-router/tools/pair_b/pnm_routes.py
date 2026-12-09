"""pair_neck_mismatch as fab_floor v2 states it (judge a8d2baa tools\\fab_floor.py lines 224-286, the rule the step-2
check applies with KiCad: results\\M5\\split_check\\pnm_k.py), read here on a pcbr routes file without KiCad, for
item 12's row-30 fix (coordinator 11-15). A count only; the judge's KiCad run stays the measure.
- A track of an impedance / diff-pair net (judge ingest_report impedance.nets) is necked when its width is under cw,
  the class or DRU rule width of its class on its layer (fab_rule.class_width_nm; designer_unset values are no bound).
- A pair (impedance.pairs) is flagged when exactly one member has necked copper, or when a neck-to-width transition
  (an end point shared by a necked and a full-width track of the net) has no transition of the partner within
  FAB_PAIR_NECK_TOL_NM.
- An ARC record stands for its tracks as one track from the first's start to the last's end (the end points the judge
  sees).
  python pnm_routes.py <board set root> <dir> <tag>[,<tag>...] [boards] [--judge <root>]
Prints per board and tag: pairs with neck, flagged, and each flagged pair with its reason and necked lengths.
--judge <root>: the judge's ingest_report from <root>\\judge\\<id> instead of the board set's own (a board set made
router side only, such as item 12's merged-roles probe on H37, read against the interim set's judge).
"""
import json
import math
import os
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402
from ingest import FAB_PAIR_NECK_TOL_NM, designer_unset  # noqa: E402

BOARDS = ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
UNSET = 1 << 62


def one(board, report, routes):
    rep = json.load(open(report, encoding="utf-8"))
    fr = rep["fab_rule"]
    impl = bool(fr.get("implausible_settings"))
    imp = rep.get("impedance") or {}
    nets = set(imp.get("nets", []))
    pairs = [tuple(p) for p in imp.get("pairs", [])]
    ncls, cwt = fr.get("net_class", {}), fr.get("class_width_nm", {})
    names = [n["name"] for n in board["nets"]]
    rt = pcbr_io.read_routes(routes)
    tr = rt["tracks"]
    segs = []  # (net name, layer, width, start, end)
    skip = set()
    for a in rt.get("arcs", []):
        t0, n = a["t0"], a["n"]
        segs.append((names[tr[t0]["net"]], tr[t0]["layer"], tr[t0]["width"], tr[t0]["a"], tr[t0 + n - 1]["b"]))
        skip.update(range(t0, t0 + n))
    for i, t in enumerate(tr):
        if i not in skip:
            segs.append((names[t["net"]], t["layer"], t["width"], t["a"], t["b"]))
    necked, full = {}, {}
    for name, layer, w, a, b in segs:
        if name not in nets:
            continue
        v = (cwt.get(ncls.get(name, "")) or {}).get(str(layer))
        cw = UNSET if v is None or designer_unset(int(v), impl) else int(v)
        if cw < UNSET and w < cw:
            necked.setdefault(name, []).append((a, b))
        else:
            full.setdefault(name, []).extend([a, b])

    def trans(net):
        ends = set()
        for a, b in necked.get(net, ()):
            ends.add(a)
            ends.add(b)
        fe = set(full.get(net, ()))
        return sorted(e for e in ends if e in fe)

    tol2 = FAB_PAIR_NECK_TOL_NM ** 2
    rows, with_neck = [], 0
    for p, n in pairs:
        lp = sum(math.dist(a, b) for a, b in necked.get(p, ()))
        ln = sum(math.dist(a, b) for a, b in necked.get(n, ()))
        if lp == 0 and ln == 0:
            continue
        with_neck += 1
        why = None
        if (lp == 0) != (ln == 0):
            why = "one member necked"
        else:
            tp, tn = trans(p), trans(n)
            lone = [t for t in tp if not any((t[0] - u[0]) ** 2 + (t[1] - u[1]) ** 2 <= tol2 for u in tn)]
            lone += [u for u in tn if not any((t[0] - u[0]) ** 2 + (t[1] - u[1]) ** 2 <= tol2 for t in tp)]
            if lone:
                why = "%d lone transition(s)" % len(lone)
        if why:
            rows.append((p, why, round(lp / 1e6, 3), round(ln / 1e6, 3)))
    return with_neck, rows


def main():
    argv = list(sys.argv)
    jroot = None
    if "--judge" in argv:
        i = argv.index("--judge")
        jroot = argv[i + 1]
        del argv[i:i + 2]
    root, d, tags = argv[1], argv[2], argv[3].split(",")
    boards = argv[4].split(",") if len(argv) > 4 else BOARDS
    tot = {t: 0 for t in tags}
    for h in boards:
        bid = next(x for x in sorted(os.listdir(os.path.join(root, "boards"))) if x.startswith(h + "_"))
        board = pcbr_io.read_board(os.path.join(root, "boards", bid, "board.pcbr"))
        rep = os.path.join(jroot or root, "judge", bid, "ingest_report.json")
        for t in tags:
            rf = os.path.join(d, "%s_%s.routes" % (h, t))
            if not os.path.exists(rf):
                continue
            wn, rows = one(board, rep, rf)
            tot[t] += len(rows)
            print("%s %s: pairs with neck %d, pair_neck_mismatch %d" % (h, t, wn, len(rows)))
            for p, why, lp, ln in rows:
                print("   %s: %s (necked %.3f / %.3f mm)" % (p, why, lp, ln))
    for t in tags:
        print("all %s: pair_neck_mismatch %d" % (t, tot[t]))


if __name__ == "__main__":
    main()
