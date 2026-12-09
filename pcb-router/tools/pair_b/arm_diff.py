"""Per-pair change between two arms: clean in A and not in B (lost) and the reverse (gained), with status, cfail, esc.
  python arm_diff.py <dirA>/<tagA> <dirB>/<tagB> [boards]
"""
import os
import sys

BOARDS = ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]


def rows(path):
    out = {}
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if t and t[0] == "PAIR":
            out[t[3]] = dict(x.split("=", 1) for x in t[5:] if "=" in x)
    return out


def clean(kv):
    return kv.get("status") == "clean" and kv.get("open", "0") == "0"


(da, ta), (db, tb) = sys.argv[1].rsplit("/", 1), sys.argv[2].rsplit("/", 1)
boards = sys.argv[3].split(",") if len(sys.argv) > 3 else BOARDS
tg = tl = 0
for h in boards:
    pa, pb = os.path.join(da, "%s_%s.txt" % (h, ta)), os.path.join(db, "%s_%s.txt" % (h, tb))
    if not (os.path.exists(pa) and os.path.exists(pb)):
        continue
    a, b = rows(pa), rows(pb)
    lost = [k for k in a if clean(a[k]) and not clean(b.get(k, {}))]
    gain = [k for k in b if clean(b[k]) and not clean(a.get(k, {}))]
    ra = sum(v.get("routed") == "1" for v in a.values())
    rb = sum(v.get("routed") == "1" for v in b.values())
    print("%s: clean %d -> %d (gained %d, lost %d); routed %d -> %d" % (h, sum(map(clean, a.values())), sum(map(clean, b.values())), len(gain), len(lost), ra, rb))
    tg += len(gain)
    tl += len(lost)
    for tag, ks in (("lost", lost), ("gain", gain)):
        for k in ks:
            x, y = a.get(k, {}), b.get(k, {})
            print("   %s %s: %s r=%s cfail=%s | %s r=%s cfail=%s esc=%s" % (tag, k[-30:], x.get("status"), x.get("routed"), x.get("cfail"), y.get("status"), y.get("routed"), y.get("cfail"), y.get("esc")))
print("total gained %d, lost %d" % (tg, tl))
