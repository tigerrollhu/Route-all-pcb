"""g2diff3.py: the s6_best/drc/drc.json unconnected_items that differ between L0 and gate2 after uuid fields are dropped:
per board, count of items each side, and how they differ (the same nets, other anchor items / positions?) (G)"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
R, HT = sys.argv[1:3]
PAIRS = [("%s_fd79fd0_L0%s" % (q, a), "%s_4307add_G2%s" % (q, a)) for q in ("pw679", "pwm36") for a in ("old", "new", "newn")]
N = "s6_best/drc/drc.json"


def nouuid(x):
    if isinstance(x, dict):
        return {k: nouuid(v) for k, v in x.items() if "uuid" not in k.lower()}
    if isinstance(x, list):
        return sorted((nouuid(v) for v in x), key=lambda v: json.dumps(v, sort_keys=True))
    return x


have = set()
for ln in open(HT, encoding="utf-8"):
    t = ln.rstrip("\n").split("\t")
    if t[0] != "set" and t[2] == N:
        have.add((t[0], t[1]))
shown = 0
for L, G in PAIRS:
    for b in sorted({x for (s, x) in have if s == L} & {x for (s, x) in have if s == G}):
        a = json.load(open(os.path.join(R, L, "boards", b, N), encoding="utf-8")).get("unconnected_items") or []
        g = json.load(open(os.path.join(R, G, "boards", b, N), encoding="utf-8")).get("unconnected_items") or []
        A = sorted(json.dumps(nouuid(v), sort_keys=True) for v in a)
        B = sorted(json.dumps(nouuid(v), sort_keys=True) for v in g)
        if A == B:
            continue
        nets = lambda lst: sorted(tuple(sorted(i.get("description", "")[:60] for i in (v.get("items") or []))) for v in lst)  # noqa: E731
        print("%s %s: unconnected items %d / %d; only L0 %d, only gate2 %d" % (L, b, len(a), len(g), len(set(A) - set(B)), len(set(B) - set(A))))
        if shown < 3:
            for s in sorted(set(A) - set(B))[:2]:
                print("   L0 only:", s[:400])
            for s in sorted(set(B) - set(A))[:2]:
                print("   G2 only:", s[:400])
            shown += 1
