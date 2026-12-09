"""pcbr_recdiff.py <set A> <set B> <out.json>: per board of both sets, board.pcbr record types that differ (G; landing test
read-out). Lines compared as multisets per record type (first token): counts of lines only in A / only in B, plus the
first example of each. Raw bytes otherwise; no normalisation."""
import collections
import json
import os
import sys


def lines(p):
    with open(p, "rb") as f:
        return f.read().decode("ascii", "replace").split("\n")


def main(a, b, out):
    res = {}
    for bid in sorted(set(os.listdir(os.path.join(a, "boards"))) & set(os.listdir(os.path.join(b, "boards")))):
        pa, pb = (os.path.join(d, "boards", bid, "board.pcbr") for d in (a, b))
        if not (os.path.exists(pa) and os.path.exists(pb)):
            res[bid] = "missing"
            continue
        A, B = collections.Counter(lines(pa)), collections.Counter(lines(pb))
        if A == B:
            res[bid] = "same lines"
            continue
        oa, ob = A - B, B - A
        rec = collections.defaultdict(lambda: {"only_A": 0, "only_B": 0, "ex_A": None, "ex_B": None})
        for ln, n in oa.items():
            r = rec[(ln.split() or ["(blank)"])[0]]
            r["only_A"] += n
            r["ex_A"] = r["ex_A"] or ln[:160]
        for ln, n in ob.items():
            r = rec[(ln.split() or ["(blank)"])[0]]
            r["only_B"] += n
            r["ex_B"] = r["ex_B"] or ln[:160]
        res[bid] = dict(rec)
    types = collections.Counter(t for v in res.values() if isinstance(v, dict) for t in v)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"A": a, "B": b, "record_types_differing (boards)": types, "boards": res}, f, indent=1)
    print("boards", len(res), "record types differing (boards):", dict(types))
    for bid, v in list(res.items())[:3]:
        print(bid[:4], json.dumps(v)[:600])


if __name__ == "__main__":
    main(*sys.argv[1:4])
