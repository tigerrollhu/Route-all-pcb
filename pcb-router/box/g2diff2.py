"""g2diff2.py: which fields differ between L0's and gate2's s6_best/out_stats.json and s6_best/drc/drc.json (G).
  python3 -I g2diff2.py <runs root> <HASHES_2.tsv>   -> per file kind, the JSON paths that differ and on how many boards"""
import collections
import json
import os
import sys

R, HT = sys.argv[1:3]
PAIRS = [("%s_fd79fd0_L0%s" % (q, a), "%s_4307add_G2%s" % (q, a)) for q in ("pw679", "pwm36") for a in ("old", "new", "newn")]


def nouuid(x):
    if isinstance(x, dict):
        return {k: nouuid(v) for k, v in x.items() if "uuid" not in k.lower()}
    if isinstance(x, list):
        # nested lists (a DRC item's two "items") sorted too: KiCad may name the two ends in either order
        return sorted((nouuid(v) for v in x), key=lambda v: json.dumps(v, sort_keys=True))
    return x


def flat(x, p=""):
    """JSON paths; a list is one value: its items sorted, with every uuid field dropped (KiCad gives new copper new
    uuids, and the DRC items name them)"""
    if isinstance(x, dict):
        for k, v in x.items():
            yield from flat(v, p + "/" + str(k))
    elif isinstance(x, list):
        yield (p + "[] (uuid fields dropped)", json.dumps(sorted(json.dumps(nouuid(v), sort_keys=True) for v in x)))
    else:
        yield (p, json.dumps(x))


H = collections.defaultdict(set)
for ln in open(HT, encoding="utf-8"):
    t = ln.rstrip("\n").split("\t")
    if t[0] != "set" and t[2] in ("s6_best/out_stats.json", "s6_best/drc/drc.json"):
        H[(t[0], t[2])].add(t[1])
diff = {n: collections.Counter() for n in ("s6_best/out_stats.json", "s6_best/drc/drc.json")}
pairs_n = collections.Counter()
for L, G in PAIRS:
    for n in diff:
        for b in sorted(H[(L, n)] & H[(G, n)]):
            a = dict(flat(json.load(open(os.path.join(R, L, "boards", b, n), encoding="utf-8"))))
            g = dict(flat(json.load(open(os.path.join(R, G, "boards", b, n), encoding="utf-8"))))
            pairs_n[n] += 1
            for k in sorted(set(a) | set(g)):
                if a.get(k) != g.get(k):
                    diff[n][k] += 1
for n, c in diff.items():
    print("%s: %d pairs; differing JSON paths (boards): %s" % (n, pairs_n[n], dict(c.most_common(30))))
