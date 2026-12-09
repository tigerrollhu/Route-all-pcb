"""f_ledger_dump.py: F's per-board inputs and pick (P4 score.py Ledger records) for P3's two picks and P8's, rebuilt
exactly as p3_report.py and p8_rungs.py report compute them, for leak_rows_1115 (coordinator 11-15). Owner G.

  python3 -I f_ledger_dump.py --runs <runs/box> --code <L0 code dir> --p3-tools <dir> --p8-tools <dir>
      --p3-report <P3_REPORT.json> --p8-report <P8_REPORT.json> --p8 <p8rungs run dir> --out <F_LEDGER.jsonl>

One line per board and pick ("P3 seeds", "P3 price", "P8"): generator order, each candidate's own numbers (the
Ledger's input), the Ledger record (keys, anchors, kept) and the pick as the report has it, with equal = the rebuilt
kept generator is the report's. PW-679 only.
  P3 (p3_report.py): candidates = rows of L0 NEW (seed 0 = 50 mm, the anchor), then seed 1, seed 2 / 25 mm, 100 mm;
     own(r) = None for a BACKSTOP / crash row (l0_table.bs_stages, "crash"), else score.own(r) if score.valid.
  P8 (p8_rungs.py report): candidates = rows of r50 (anchor), r25, r100, rrel; own(r) = score.own(r) where
     p6_via.usable(r), else None."""
import argparse
import importlib
import json
import os
import sys


def fresh(name, path):
    sys.path.insert(0, path)
    sys.modules.pop(name, None)
    m = importlib.import_module(name)
    sys.path.remove(path)
    return m


def main():
    ap = argparse.ArgumentParser()
    for k in ("--runs", "--code", "--p3-tools", "--p8-tools", "--p3-report", "--p8-report", "--p8", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--l0new", default="pw679_fd79fd0_L0new")
    ap.add_argument("--seeds", nargs=2, default=["pw679_fd79fd0_P3s1", "pw679_fd79fd0_P3s2"])
    ap.add_argument("--price", nargs=2, default=["pw679_fd79fd0_P3l25", "pw679_fd79fd0_P3l100"])
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench
    out = open(a.out, "w", encoding="utf-8")
    n_eq = {}
    # P3, with P3's own tools
    T = fresh("l0_table", a.p3_tools)
    T.BENCH = bench
    S3 = fresh("score", a.p3_tools)
    p3 = json.load(open(a.p3_report, encoding="utf-8"))["groups"]["PW-679"]

    def bad(r):
        return (not r) or bool(r.get("crash")) or bool(T.bs_stages(r))

    def own3(r):
        if bad(r):
            return None
        o = S3.own(r)
        return o if S3.valid(o) else None
    rows = {s: T.rows(os.path.join(a.runs, s)) for s in [a.l0new] + a.seeds + a.price}
    for pick, names, sets, gkey in (("P3 seeds", ["seed 0 (L0 NEW)", "seed 1", "seed 2"], [a.l0new] + a.seeds, "seeds_generator"),
                                    ("P3 price", ["50 mm (L0 NEW)", "25 mm", "100 mm"], [a.l0new] + a.price, "price_generator")):
        per = p3[gkey]["per_board"]
        eq = 0
        for i in sorted(rows[a.l0new]):
            L = S3.Ledger()
            owns = [own3(rows[s].get(i)) for s in sets]
            for n, o in zip(names, owns):
                L.add(n, o)
            rec = L.record()
            kn = names[L.kept] if L.kept is not None else None
            rp = (per.get(i) or {})
            e = kn == rp.get("kept")
            eq += e
            out.write(json.dumps({"id": i, "pick": pick, "order": names, "sets": sets, "own": owns, "ledger": rec,
                                  "kept": kn, "report": rp, "equal": e}) + "\n")
        n_eq[pick] = (eq, len(rows[a.l0new]))
    # P8, with P8's own tools
    sys.modules.pop("l0_table", None)
    V = fresh("p6_via", a.p8_tools)
    S8 = fresh("score", a.p8_tools)
    T8 = fresh("l0_table", a.p8_tools)
    T8.BENCH = bench
    arms = ("r50", "r25", "r100", "rrel")
    P = {arm: T8.rows(os.path.join(a.p8, arm)) for arm in arms}
    p8 = {b["board"]: b for b in json.load(open(a.p8_report, encoding="utf-8"))["per_board"]}
    eq = 0
    for i in sorted(p8):
        owns = []
        for arm in arms:
            r = P[arm].get(i)
            owns.append(S8.own(r) if V.usable(r) else None)
        L = S8.Ledger()
        for arm, o in zip(arms, owns):
            L.add(arm, o)
        rec = L.record()
        kn = arms[L.kept] if L.kept is not None else None
        rp = {k: p8[i].get(k) for k in ("kept", "kept_counts", "pair", "skip")}
        e = kn == rp["kept"]
        eq += e
        out.write(json.dumps({"id": i, "pick": "P8", "order": list(arms), "sets": ["p8rungs run/" + x for x in arms], "own": owns,
                              "ledger": rec, "kept": kn, "report": rp, "equal": e}) + "\n")
    n_eq["P8"] = (eq, len(p8))
    out.close()
    print(json.dumps({k: "%d of %d equal to the report's pick" % v for k, v in n_eq.items()}))


if __name__ == "__main__":
    main()
