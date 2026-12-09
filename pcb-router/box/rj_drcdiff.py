"""rj_drcdiff.py <noise floor dir> <out.json>: for every board whose DRC report (sign-off drc/drc.json, fab floor
fab_drc/drc.json) is not identical as a set between two judgements, the section / type of the items on one side only,
and whether the per-type counts agree (G; noise floor read-out). Pairs R1-R2, L0-R1, L0-R2 of each set in RJCMP_*.json."""
import collections
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rejudge_cmp import drc_items  # noqa: E402


def main(d, out):
    res, tot = {}, collections.Counter()
    for p in sorted(glob.glob(os.path.join(d, "RJCMP_*.json"))):
        with open(p, encoding="utf-8") as f:
            j = json.load(f)
        S = j["summary"]
        base = {"L0": S["set"], "R1": S["r1"], "R2": S["r2"]}
        for pr, s in S["pairs"].items():
            a, b = pr.split("-")
            for kind, sub in (("drc_set", ("boards", "drc", "drc.json")), ("fab_drc_set", ("judge", "fab_floor", "fab_drc", "drc.json"))):
                for bid in s.get(kind + "_differs", {}):
                    pa = os.path.join(base[a], sub[0], bid, *sub[1:])
                    pb = os.path.join(base[b], sub[0], bid, *sub[1:])
                    A, B = drc_items(pa), drc_items(pb)
                    if A is None or B is None:
                        res.setdefault(S["label"], {}).setdefault(pr, {}).setdefault(kind, {})[bid] = "missing"
                        continue
                    ta = collections.Counter((k[0], k[2]) for k in (A - B).elements())
                    tb = collections.Counter((k[0], k[2]) for k in (B - A).elements())
                    ca = collections.Counter((k[0], k[2]) for k in A.elements())
                    cb = collections.Counter((k[0], k[2]) for k in B.elements())
                    res.setdefault(S["label"], {}).setdefault(pr, {}).setdefault(kind, {})[bid] = {
                        "only_a": {"%s/%s" % k: v for k, v in ta.items()}, "only_b": {"%s/%s" % k: v for k, v in tb.items()},
                        "type_counts_equal": ca == cb}
                    for k in set(ta) | set(tb):
                        tot["%s %s %s/%s" % (pr, kind, k[0], k[1])] += 1
                    tot["%s %s type counts %s" % (pr, kind, "equal" if ca == cb else "DIFFER")] += 1
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"totals (boards)": dict(sorted(tot.items())), "boards": res}, f, indent=1)
    for k, v in sorted(tot.items()):
        print(k, v)


if __name__ == "__main__":
    main(*sys.argv[1:3])
