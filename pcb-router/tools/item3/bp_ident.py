"""Item 3 BUSPLAN phase A identity read (design\\ITEM3_HARD_FABLE.md 5.2; brief design\\ITEM3_BUILD_BRIEF.md).

  venv python -I bp_ident.py ident1|ident2|leak [--out <file.json>]

ident1 (item 1): per board, D\\ident1\\<H>\\escape.routes (switch unset, busplan tree) against the stored
  <M6>\\rows\\<H>\\escape.routes: every T, V, ARRAY, SLOT, SERVED and NOESC line, in order. Where D\\ident1m\\<H> exists
  (the same run on master 83cada5's py, without the block), it is compared with ident1 (does the block move it?) and with
  the stored row. Whether the stored escapes reproduce is information (ruling 6 (b)); the K3 reference is ident1.
ident2 (item 2): D\\ident2\\<H> (PCBR_BUSPLAN = a plan with no MEMBER line, development boards only) against
  D\\ident1\\<H>: the same record lines, and escape_plan.txt byte for byte.
leak (items 3, 4): D\\leak\\{a,b,c}\\bus_plan.txt and escape.routes byte for byte (a = as is, b = judge side absent,
  c = human.routes altered); a against a2 (the first run repeated): bus_plan.txt and every SLOT line.
"""
import argparse
import hashlib
import json
import os
import sys

D = r"C:\Users\notin\pcb-route-data\runs\busplan"
M6 = r"C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6"
ALL9 = ["H20", "H21", "H22", "H07", "H01", "H02", "H13", "H15", "H18"]
DEV = ["H01", "H02", "H13", "H15", "H18"]
KINDS = ("T", "V", "ARRAY", "SLOT", "SERVED", "NOESC")


def recs(path):
    out = {k: [] for k in KINDS}
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split(None, 1)
            if t and t[0] in out:
                out[t[0]].append(ln.rstrip("\r\n"))
    return out


def cmp_routes(a, b):
    if not (os.path.exists(a) and os.path.exists(b)):
        return {"equal": None, "missing": [p for p in (a, b) if not os.path.exists(p)]}
    ra, rb = recs(a), recs(b)
    per = {}
    first = None
    for k in KINDS:
        n = max(len(ra[k]), len(rb[k]))
        d = sum(1 for i in range(n) if i >= len(ra[k]) or i >= len(rb[k]) or ra[k][i] != rb[k][i])
        per[k] = {"a": len(ra[k]), "b": len(rb[k]), "differ": d}
        if d and first is None:
            i = next(i for i in range(n) if i >= len(ra[k]) or i >= len(rb[k]) or ra[k][i] != rb[k][i])
            first = {"kind": k, "index": i, "a": ra[k][i] if i < len(ra[k]) else None, "b": rb[k][i] if i < len(rb[k]) else None}
    return {"equal": all(v["differ"] == 0 for v in per.values()), "per_kind": per, "first_diff": first}


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("ident1", "ident2", "leak"))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    res = {}
    if a.what == "ident1":
        for h in ALL9:
            new = os.path.join(D, "ident1", h, "escape.routes")
            r = {"vs_stored": cmp_routes(new, os.path.join(M6, "rows", h, "escape.routes"))}
            mm = os.path.join(D, "ident1m", h, "escape.routes")
            if os.path.exists(mm):
                r["vs_master"] = cmp_routes(new, mm)
                r["master_vs_stored"] = cmp_routes(mm, os.path.join(M6, "rows", h, "escape.routes"))
            res[h] = r
            print("%s ident1 vs stored: %s%s" % (h, r["vs_stored"]["equal"], "" if "vs_master" not in r else
                                                "; vs master (block moves it?) equal=%s; master vs stored equal=%s" % (
                                                    r["vs_master"]["equal"], r["master_vs_stored"]["equal"])))
            if r["vs_stored"].get("per_kind"):
                print("   " + json.dumps(r["vs_stored"]["per_kind"]))
    elif a.what == "ident2":
        for h in DEV:
            n2, n1 = os.path.join(D, "ident2", h), os.path.join(D, "ident1", h)
            r = cmp_routes(os.path.join(n2, "escape.routes"), os.path.join(n1, "escape.routes"))
            r["escape_plan_equal"] = sha(os.path.join(n2, "escape_plan.txt")) == sha(os.path.join(n1, "escape_plan.txt"))
            res[h] = r
            print("%s ident2 (empty plan) vs ident1: routes %s, escape_plan.txt %s" % (h, r["equal"], r["escape_plan_equal"]))
    else:
        arms = ["a", "b", "c", "a2"]
        sh = {arm: {f: sha(os.path.join(D, "leak", arm, f)) for f in ("bus_plan.txt", "escape.routes")} for arm in arms}
        res["sha256"] = sh
        res["item3_leak_identical"] = all(sh[x] == sh["a"] for x in ("b", "c")) and sh["a"]["bus_plan.txt"] is not None
        sa = recs(os.path.join(D, "leak", "a", "escape.routes"))["SLOT"] if sh["a"]["escape.routes"] else None
        s2 = recs(os.path.join(D, "leak", "a2", "escape.routes"))["SLOT"] if sh["a2"]["escape.routes"] else None
        res["item4_same_twice"] = sh["a"]["bus_plan.txt"] == sh["a2"]["bus_plan.txt"] and sa is not None and sa == s2
        print("leak (item 3): bus_plan.txt and escape.routes byte-identical in a, b, c: %s" % res["item3_leak_identical"])
        print("same answer twice (item 4): bus_plan.txt and every SLOT line equal in a, a2: %s" % res["item4_same_twice"])
        print(json.dumps(sh, indent=1))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
