"""leak_winback.py: how many of L0's WL-only c3 leak boards P8 and P3 win back (coordinator 11-15, for the parent's
condition "if P8 and P3 together still leave most of the 53 WL-only leak boards, bring the data to two blind Fables").
Owner G. PW-679 only (P8 ran PW-679 only).

  python3 -I leak_winback.py --runs <runs/box> --code <L0 code dir> --tools <dir with l0_table.py> \
      --p3 <P3_REPORT.json> --p8 <P8_REPORT.json> --out <dir>

Leak sets, exactly as p3_report.py builds them from L0's rows (verdicts by l0_table.py with --code's bench.evaluate_row;
a BACKSTOP / crash row fails every criterion): c3 leak OLD->arm = OLD passes c3 and the arm fails it; WL only = the arm's
c3_vias holds and c3_wl fails. Checked against P3's report (64 / 57; WL only 53 / 48).
Wins: c3* (= c1 and c2 and c3) won against L0 NEW, i.e. the result has c3* and L0 NEW does not.
  P8 F's pick        P8_REPORT.json per_board: the kept rung's c1 / c2 / c3 against base (L0 NEW's), on the boards
                     without NEW's S6 repair loop (P8's rows are S5 output only; the 50 repair boards of
                     results/P8/P8_READOUT.md are left out as P8 artefacts; their count is reported);
  P3 F's pick seeds  P3_REPORT.json win_back "F's pick (seeds)" c3s won_ids;
  P3 F's pick price  P3_REPORT.json win_back "F's pick (price)" c3s won_ids;
  union of the three.
Context, "not a selector result": the union of the generators alone, P8 r25 and r100 (same repair exclusion) and P3
seed 1, seed 2, 25 mm, 100 mm.
Writes <out>/LEAK_WINBACK.md, LEAK_WINBACK.json, REMAINING_<set>.txt (one id per line)."""
import argparse
import json
import os
import sys

REPAIR50 = ("0121 0151 0169 0217 0228 0270 0325 0388 0440 0455 0482 0493 0496 0513 0516 0527 0534 0541 0552 0557 0558 "
            "0568 0576 0583 0587 0588 0590 0591 0592 0601 0612 0614 0617 0618 0623 0630 0631 0638 0639 0640 0643 0645 "
            "0649 0652 0657 0658 0662 0663 0675 0676").split()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--code", required=True)
    ap.add_argument("--tools", required=True)
    ap.add_argument("--p3", required=True)
    ap.add_argument("--p8", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--l0", nargs=3, default=["pw679_fd79fd0_L0old", "pw679_fd79fd0_L0new", "pw679_fd79fd0_L0newn"])
    a = ap.parse_args(argv)
    sys.path.insert(0, a.tools)
    import l0_table as T
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench
    T.BENCH = bench
    L = {k: T.rows(os.path.join(a.runs, s)) for k, s in zip(("OLD", "NEW", "NEW-N"), a.l0)}
    ids = sorted(L["NEW"])

    def bad(r):
        return (not r) or bool(r.get("crash")) or bool(T.bs_stages(r))

    def raw_c3(r):
        return (not bad(r)) and T.crit(r, "c3")

    def ev(r, k):
        return bool(((r or {}).get("_e") or {}).get(k)) and not bad(r)

    leak, wl = {}, {}
    for arm in ("NEW", "NEW-N"):
        k = "c3 leak OLD->%s" % arm
        leak[k] = sorted(i for i in ids if raw_c3(L["OLD"].get(i)) and not raw_c3(L[arm].get(i)))
        wl[k] = sorted(i for i in leak[k] if ev(L[arm].get(i), "c3_vias") and not ev(L[arm].get(i), "c3_wl"))
    p3 = json.load(open(a.p3, encoding="utf-8"))
    g3 = p3["groups"]["PW-679"]
    check = {"leak": {k: len(v) for k, v in leak.items()}, "wl_only": {k: len(v) for k, v in wl.items()},
             "P3 report leak": g3["leak_sets"], "P3 report wl_only": g3["leak_sets_wl_only"]}
    check["equal to P3's"] = check["leak"] == g3["leak_sets"] and check["wl_only"] == g3["leak_sets_wl_only"]
    wb3 = g3["win_back vs L0 NEW"]
    p8 = json.load(open(a.p8, encoding="utf-8"))
    rep = set(REPAIR50)
    p8_rep_new = sorted(b["board"][:4] for b in p8["per_board"] if (b.get("new") or {}).get("repair"))

    def p8won(which):
        won, won_rep = [], []
        for b in p8["per_board"]:
            if b.get("skip"):
                continue
            row = b[b["kept"]] if which == "F's pick" else b[which]
            base = b["base"]
            if row["c1"] and row["c2"] and row["c3"] and not (base["c1"] and base["c2"] and base["c3"]):
                (won_rep if b["board"][:4] in rep else won).append(b["board"])
        return sorted(won), sorted(won_rep)

    src, excluded = {}, {}
    src["P8 F's pick"], excluded["P8 F's pick"] = p8won("F's pick")
    src["P3 F's pick (seeds)"] = sorted(wb3["F's pick (seeds)"]["c3s"]["won_ids"])
    src["P3 F's pick (price)"] = sorted(wb3["F's pick (price)"]["c3s"]["won_ids"])
    sel = ["P8 F's pick", "P3 F's pick (seeds)", "P3 F's pick (price)"]
    src["union of the three (selector results)"] = sorted(set().union(*[set(src[s]) for s in sel]))
    gen = {}
    for r in ("r25", "r100"):
        gen["P8 " + r], excluded["P8 " + r] = p8won(r)
    for r in ("seed 1", "seed 2", "25 mm", "100 mm"):
        gen["P3 " + r] = sorted(wb3[r]["c3s"]["won_ids"])
    gen_union = sorted(set().union(*[set(v) for v in gen.values()]))
    res = {"check": check, "p8_repair_boards_in_report": len(p8_rep_new), "p8_repair_list_equal_readout": sorted(p8_rep_new) == sorted(REPAIR50),
           "P8 wins left out on the 50 repair boards": excluded, "sets": {}, "sources": {}, "generators alone (not a selector result)": {}}
    md = ["# WL-only c3 leak boards won back by P8 and P3 (PW-679; fully automatic, interim layer roles)", "",
          "Leak sets from L0's rows as p3_report.py builds them (l0_table.py with %s's bench.evaluate_row): %s; WL only: %s; "
          "equal to P3's report: %s." % (a.code, json.dumps(check["leak"]), json.dumps(check["wl_only"]), check["equal to P3's"]),
          "Win = c3* (c1 and c2 and c3) won against L0 NEW. P8's wins on the 50 S6-repair boards of P8_READOUT.md are left "
          "out (P8 rows are S5 output only): F's pick %s, r25 %s, r100 %s (ids). P8's repair boards in its report = the "
          "read-out's 50: %s." % ([x[:4] for x in excluded["P8 F's pick"]], [x[:4] for x in excluded["P8 r25"]],
                                  [x[:4] for x in excluded["P8 r100"]], res["p8_repair_list_equal_readout"]), ""]
    for k in wl:
        n = len(wl[k])
        md += ["## %s, WL only (%d boards)" % (k, n), "", "| source | won back | remain |", "|---|---|---|"]
        res["sets"][k] = {"wl_only_ids": wl[k]}
        for s in sel + ["union of the three (selector results)"]:
            w = sorted(set(src[s]) & set(wl[k]))
            res["sources"].setdefault(s, {})[k] = w
            md.append("| %s | %d | %d |" % (s, len(w), n - len(w)))
        rem = sorted(set(wl[k]) - set(src["union of the three (selector results)"]))
        res["sets"][k]["remaining_after_union"] = rem
        gw = sorted(set(gen_union) & set(wl[k]))
        res["generators alone (not a selector result)"][k] = {"per generator": {g: sorted(set(v) & set(wl[k])) for g, v in gen.items()},
                                                              "union": gw, "remain": sorted(set(wl[k]) - set(gw))}
        md += ["", "Context, **not a selector result**: union of the generators alone (P8 r25, r100; P3 seed 1, seed 2, "
               "25 mm, 100 mm) wins back %d, %d remain (per generator: %s)." % (
                   len(gw), n - len(gw), ", ".join("%s %d" % (g, len(set(v) & set(wl[k]))) for g, v in gen.items())),
               "", "Remaining after the union of the three selector results (%d): %s" % (len(rem), " ".join(x[:4] for x in rem)), ""]
        fn = os.path.join(a.out, "REMAINING_%s.txt" % k.replace("c3 leak OLD->", "OLD_to_").replace("-", ""))
        os.makedirs(a.out, exist_ok=True)
        with open(fn, "w", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in rem))
        md.append("Ids in %s." % os.path.basename(fn))
        md.append("")
    with open(os.path.join(a.out, "LEAK_WINBACK.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "LEAK_WINBACK.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
