"""VIAMIN coverage per board: pairs with array ends (esc= ends > 0 in the PE1 report), their class, the class via
(VIARULE span 0) and whether a VIAMIN row of that class gives a smaller padstack (the only case M3 acts on).
  python viamin_cov.py <boards dir> <report dir> <tag> <boards>
"""
import os
import sys
from collections import Counter

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

bd, rd, tag, boards = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(",")
for h in boards:
    d = [x for x in os.listdir(bd) if x.startswith(h + "_")][0]
    cls_of, rule, vmin, cname, reg = {}, {}, {}, {}, {}
    for ln in open(os.path.join(bd, d, "board.pcbr"), encoding="utf-8"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "NET":
            cls_of[int(t[1])] = int(t[3])
        elif t[0] == "CLASS":
            cname[int(t[1])] = t[2]
        elif t[0] == "VIARULE" and t[2] == "0":
            rule.setdefault(int(t[1]), (int(t[4]), int(t[5])))
        elif t[0] == "VIAMIN":
            vmin.setdefault(int(t[1]), []).append((int(t[3]), int(t[4]), int(t[5])))
        elif t[0] == "REGION":
            reg[int(t[1])] = t[4]
    c = Counter()
    for ln in open(os.path.join(rd, "%s_%s.txt" % (h, tag)), encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
        esc = kv.get("esc", "0/0/").split("/")
        if int(esc[1]) == 0:
            continue
        k = cls_of[int(t[1])]
        rv = rule.get(k)
        rows = vmin.get(k, [])
        smaller = [r for r in rows if rv and (r[1] < rv[0] or r[2] < rv[1])]
        tagc = "smaller" if smaller else ("row, not smaller" if rows else "no row")
        c[(cname.get(k, k), rv, tagc, tuple(sorted({reg.get(r[0]) for r in rows})))] += 1
    print(h)
    for key, n in sorted(c.items(), key=lambda kv: -kv[1]):
        print("   %3d pairs  class %-18s via %s  VIAMIN: %s %s" % (n, key[0], key[1], key[2], ",".join(x for x in key[3] if x)))
