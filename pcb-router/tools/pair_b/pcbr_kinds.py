"""Record kinds that differ between two board.pcbr files (item 12's merged-roles probe on H37, precheck 1;
design\\ITEM12_NEXT_FABLE.md section 3). Lines are compared as multisets, per kind (the first token).
  python pcbr_kinds.py <A board.pcbr> <B board.pcbr> [--merged <layers>] [--allow K,K,...]
Prints, per kind with a difference: lines in A, lines in B, lines only in A, lines only in B, and up to 3 examples.
--merged 2,3: precheck 1 as written. Expected differences only: LAYER records of the listed layers with the role
token P in A and S in B (all else on the line equal), and the kinds LBOARD, LCLASS, LSHARE and PROTECT added in B
(none in A). Any other kind with a difference is named with its counts, and the last line reads
"PRECHECK1 STOP: ..." (exit 1) unless the kind is in --allow (the coordinator's ruling); else "PRECHECK1 PASS".
Without --merged: the list only (exit 0).
"""
import sys
from collections import Counter, defaultdict

ADDED = ("LBOARD", "LCLASS", "LSHARE", "PROTECT")


def lines_of(p):
    with open(p, encoding="utf-8") as f:
        return [ln.rstrip("\r\n") for ln in f if ln.strip()]


def main():
    argv = list(sys.argv)
    merged, allow = None, set()
    if "--merged" in argv:
        i = argv.index("--merged")
        merged = {int(x) for x in argv[i + 1].split(",")}
        del argv[i:i + 2]
    if "--allow" in argv:
        i = argv.index("--allow")
        allow = {x for x in argv[i + 1].split(",") if x}
        del argv[i:i + 2]
    a, b = lines_of(argv[1]), lines_of(argv[2])
    ca, cb = Counter(a), Counter(b)
    only_a, only_b = ca - cb, cb - ca
    na, nb = Counter(ln.split(" ", 1)[0] for ln in a), Counter(ln.split(" ", 1)[0] for ln in b)
    oa, ob = defaultdict(list), defaultdict(list)
    for ln, n in only_a.items():
        oa[ln.split(" ", 1)[0]] += [ln] * n
    for ln, n in only_b.items():
        ob[ln.split(" ", 1)[0]] += [ln] * n
    kinds = sorted(set(oa) | set(ob))
    print("A %s: %d lines; B %s: %d lines; kinds with a difference: %d" % (argv[1], len(a), argv[2], len(b), len(kinds)))
    for k in kinds:
        print("%s: A %d, B %d, only in A %d, only in B %d" % (k, na[k], nb[k], len(oa[k]), len(ob[k])))
        for ln in sorted(oa[k])[:3]:
            print("   A- " + ln[:200])
        for ln in sorted(ob[k])[:3]:
            print("   B+ " + ln[:200])
    if merged is None:
        return 0
    bad = []
    for k in kinds:
        if k == "LAYER":
            ok = True
            la = {int(ln.split()[1]): ln.split() for ln in oa[k]}
            lb = {int(ln.split()[1]): ln.split() for ln in ob[k]}
            if set(la) != merged or set(lb) != merged or len(oa[k]) != len(merged) or len(ob[k]) != len(merged):
                ok = False
            else:
                for i in merged:
                    x, y = la[i], lb[i]
                    if x[:-1] != y[:-1] or x[-1] != "P" or y[-1] != "S":
                        ok = False
            if not ok:
                bad.append("LAYER (not only layers %s from P to S)" % ",".join(str(i) for i in sorted(merged)))
        elif k in ADDED:
            if na[k] != 0:
                bad.append("%s (present in A: %d)" % (k, na[k]))
        elif k not in allow:
            bad.append("%s (only in A %d, only in B %d)" % (k, len(oa[k]), len(ob[k])))
    missing = [k for k in ("LAYER",) if k not in kinds]
    if missing:
        bad.append("LAYER (no role change found)")
    if bad:
        print("PRECHECK1 STOP: other kinds differ: " + "; ".join(bad))
        return 1
    print("PRECHECK1 PASS: only LAYER %s (P to S) and the added %s differ%s" % (
        ",".join(str(i) for i in sorted(merged)), ", ".join(k for k in ADDED if k in kinds),
        (" (allowed by ruling: %s)" % ",".join(sorted(allow & set(kinds)))) if allow & set(kinds) else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
