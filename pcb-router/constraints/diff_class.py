"""List boards whose classification (current code, no KiCad) differs from their report.json.

  venv\\Scripts\\python.exe diff_class.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_board as RB  # noqa: E402


def sig(skew, dp, dps, ln):
    return (sorted((tuple(sorted(g["nets"])), round(g["spec"], 4)) for g in skew),
            sorted((g["iface"], tuple(sorted(tuple(p) for p in g["pairs"]))) for g in dp),
            sorted((g["iface"], g["spec"], tuple(sorted(tuple(p) for p in g["pairs"]))) for g in dps),
            sorted((tuple(g["nets"]), g["tmin"], g["tmax"]) for g in ln))


for s in sorted(os.listdir(RB.WORK)):
    p = os.path.join(RB.WORK, s, "constraints", "report.json")
    if not os.path.exists(p):
        continue
    rep = json.load(open(p, encoding="utf-8"))
    b = RB.Board(s)
    b.extract()
    b.load_own()
    b.classify()
    a = sig(rep["skew_groups"], rep["dp_rules"], rep["dps_rules"], rep["len_rules"])
    c = sig(b.skew_groups, b.dp_rules, b.dps_rules, b.len_rules)
    names = ("skew", "dp", "dps", "len")
    d = [names[i] for i in range(4) if a[i] != c[i]]
    print("%-45s %s" % (s, ("CHANGED " + ",".join(d)) if d else "same"))
