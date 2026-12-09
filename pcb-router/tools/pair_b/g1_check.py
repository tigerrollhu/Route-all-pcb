"""G1 gap-floor check (coordinator 11-15): a human-mode run of the new build against the old one changes only pairs
whose G1 gap the new floor changes (the `g1gap:` lines PCBR_PAIR_G1GAP_LIST=1 writes to stderr).
  python g1_check.py <dirA>/<tagA> <dirB>/<tagB> [boards] [--drop f1,f2]
A = old build, B = new build with the list switch (its <H>_<tag>.err holds the list). Per board: the pairs whose PAIR
line (seconds= and the --drop fields aside) or whose copper (the routes records of either net, as a multiset) differ,
the listed pairs, and the changed pairs that are not listed. Copper records of nets outside every pair are compared too.
"""
import os
import re
import sys
from collections import Counter

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

BOARDS = ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
DROP = ["seconds="]


def pairs(path):
    out = {}
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if t and t[0] == "PAIR":
            kv = " ".join(x for x in t[5:] if not any(x.startswith(d) for d in DROP))
            out[(int(t[1]), int(t[2]))] = (pcbr_io.dec(t[3]), kv)
    return out


def copper(path):
    by = {}
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if len(t) > 2 and t[0] not in ("STAT", "SOURCE", "STAGE", "PCBR-ROUTES", "END") and t[1].lstrip("-").isdigit():
            by.setdefault(int(t[1]), Counter())[ln.rstrip("\n")] += 1
    return by


def main():
    args = sys.argv[1:]
    if "--drop" in args:
        i = args.index("--drop")
        DROP.extend(f + "=" for f in args[i + 1].split(","))
        del args[i:i + 2]
    (da, ta), (db, tb) = args[0].rsplit("/", 1), args[1].rsplit("/", 1)
    boards = args[2].split(",") if len(args) > 2 else BOARDS
    ok = 0
    for h in boards:
        pa, pb = pairs(os.path.join(da, "%s_%s.txt" % (h, ta))), pairs(os.path.join(db, "%s_%s.txt" % (h, tb)))
        ca, cb = copper(os.path.join(da, "%s_%s.routes" % (h, ta))), copper(os.path.join(db, "%s_%s.routes" % (h, tb)))
        listed = {}
        for ln in open(os.path.join(db, "%s_%s.err" % (h, tb)), encoding="utf-8", errors="replace"):
            m = re.match(r"g1gap: (.*) L(\d+): gap (\d+) -> (\d+)", ln)
            if m:
                listed.setdefault(m.group(1), []).append("L%s %s->%s" % m.group(2, 3, 4))
        name_of = {k: v[0] for k, v in list(pa.items()) + list(pb.items())}
        net_pair = {}
        for k in name_of:
            net_pair[k[0]] = k
            net_pair[k[1]] = k
        changed = set(k for k in set(pa) | set(pb) if pa.get(k, (None, None))[1] != pb.get(k, (None, None))[1])
        other = 0
        for net in set(ca) | set(cb):
            if ca.get(net) != cb.get(net):
                if net in net_pair:
                    changed.add(net_pair[net])
                else:
                    other += 1
        lst = set(k for k, nm in name_of.items() if nm in listed)
        bad = sorted(changed - lst)
        good = not bad and other == 0
        ok += good
        print("%s: pairs %d, changed %d, listed %d (changed %d), changed and not listed %d, other nets changed %d%s" % (
            h, len(pb), len(changed), len(lst), len(changed & lst), len(bad), other, "" if good else "  <-- FAIL"))
        for k in sorted(lst):
            a, b = pa.get(k, ("", "")), pb.get(k, ("", ""))
            st = lambda kv: next((x for x in kv.split() if x.startswith("status=")), "-")  # noqa: E731
            print("   listed %s %s: %s -> %s%s" % (name_of[k], ",".join(listed[name_of[k]]), st(a[1]), st(b[1]), " (changed)" if k in changed else ""))
        for k in bad[:10]:
            print("   NOT LISTED %s: %s | %s" % (name_of[k], pa.get(k, ("", "-"))[1][:150], pb.get(k, ("", "-"))[1][:150]))
    print("pass on %d / %d boards" % (ok, len(boards)))


main()
