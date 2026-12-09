"""p5_leak.py --run <P5 set> --base <L0 NEW set> --code <P5 tag> --tools <dir with l0_table.py> --leak <leaksets.json>
[--md out.md]: P5's wins against L0 NEW beside p5_credit.py (G, 11-15): per criterion c1 / c2 / c3 / c3* (= c1 and c2
and c3) / (a) / (b), won and lost, credited to F's kept_gen; the wins on c3 / (a) / (b) whose board keeps c1 and c2
(not worse); and the c3* wins inside the WL-only c3 leak sets of leak_winback.py (OLD->NEW 53, OLD->NEW-N 48; and the
36 / 34 left after P8 + P3's selector results). Verdicts by tools/l0_table.py with --code's bench.evaluate_row, as
p5_credit.py and leak_winback.py read them. Read-only."""
import argparse
import collections
import json
import os
import sys

CRIT = ("c1", "c2", "c3", "c3s", "a", "b")


def main(argv=None):
    ap = argparse.ArgumentParser()
    for k in ("--run", "--base", "--code", "--tools", "--leak"):
        ap.add_argument(k, required=True)
    ap.add_argument("--md")
    a = ap.parse_args(argv)
    for p in (os.path.join(a.code, "harness"), os.path.join(a.code, "router", "py"), os.path.abspath(a.tools)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import bench
    import l0_table
    l0_table.BENCH = bench
    R, B = l0_table.rows(a.run), l0_table.rows(a.base)
    ids = sorted(set(R) & set(B))
    leak = json.load(open(a.leak, encoding="utf-8"))

    def v(r):
        c = {k: l0_table.crit(r, k) for k in ("c1", "c2", "c3")}
        c["c3s"] = c["c1"] and c["c2"] and c["c3"]
        c["a"], c["b"] = l0_table.ok(r), l0_table.beats(r)
        return c
    won, lost = collections.defaultdict(list), collections.defaultdict(list)
    by_gen = collections.defaultdict(lambda: collections.Counter())
    tot = {k: [0, 0] for k in CRIT}
    clean_wins = collections.defaultdict(list)
    for i in ids:
        vb, vr = v(B[i]), v(R[i])
        kg = R[i].get("kept_gen") or "base"
        for k in CRIT:
            tot[k][0] += vb[k]
            tot[k][1] += vr[k]
            if vr[k] and not vb[k]:
                won[k].append(i)
                by_gen[kg]["%s won" % k] += 1
            elif vb[k] and not vr[k]:
                lost[k].append(i)
                by_gen[kg]["%s lost" % k] += 1
        c12_ok = not (vb["c1"] and not vr["c1"]) and not (vb["c2"] and not vr["c2"])
        for k in ("c3", "a", "b"):
            if vr[k] and not vb[k] and c12_ok:
                clean_wins[k].append(i)
    o = ["# P5 against L0 NEW: criteria, c1 / c2 not worse, leak-set wins (p5_leak.py, reported only)", "",
         "run %s, base %s, %d boards in both (run rows %d, base rows %d)" % (a.run, a.base, len(ids), len(R), len(B)), "",
         "| criterion | base -> run | won | lost |", "|---|---|---|---|"]
    for k in CRIT:
        o.append("| %s | %d -> %d | %d | %d |" % (k, tot[k][0], tot[k][1], len(won[k]), len(lost[k])))
    o += ["", "c1 lost: %s" % [x[:4] for x in lost["c1"]], "c2 lost: %s" % [x[:4] for x in lost["c2"]], "",
          "wins with c1 and c2 not worse on the board: c3 %d %s; (a) %d %s; (b) %d %s" % (
              len(clean_wins["c3"]), [x[:4] for x in clean_wins["c3"]], len(clean_wins["a"]), [x[:4] for x in clean_wins["a"]],
              len(clean_wins["b"]), [x[:4] for x in clean_wins["b"]]), "",
          "by F's kept_gen: %s" % json.dumps({g: dict(c) for g, c in sorted(by_gen.items())}), "", "## c3* wins inside the WL-only leak sets", ""]
    w = set(won["c3s"])
    for name, s in leak.items():
        s = [x for x in s]
        hit = sorted(x for x in s if x in w)
        o.append("- %s (%d boards, %d in this run): c3* won %d %s" % (name, len(s), sum(1 for x in s if x in R), len(hit), [x[:4] for x in hit]))
    txt = "\n".join(o) + "\n"
    print(txt)
    if a.md:
        open(a.md, "w", encoding="utf-8").write(txt)


if __name__ == "__main__":
    main()
