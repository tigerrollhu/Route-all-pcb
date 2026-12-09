"""l1_cmp.py: one run against its parent run, arm by arm (owner: G; coordinator 11-15: L1 at 05a3269 against the step-2
gate run at 4307add, its parent, so the difference is A's S0 landing alone).

  python l1_cmp.py <runs/box> <out dir> --before OLD NEW NEWN --after OLD NEW NEWN [--before-m ...] [--after-m ...]
                   --code <code dir> --d3 <d3.json> [--pwt <q_pwt.json>] [--label X]

An arm given as "-" in --after (coordinator 11-15: L1 has no OLD arm) is left out everywhere, with its --before set;
the leak paired line (NEW-N vs OLD) needs OLD and is then left out too.

Verdicts and counts from tools/l0_table.py (same directory or on sys.path; bench.evaluate_row of --code): per arm and
tier (D3-A / B / C from d3.json, PW-T, PW-679, PW-M) before -> after: (a), (b), c1, c2, c3, c5, routed / 100; the
boards that changed state per arm (lost / gained; BACKSTOP rows never compared); 2.13 paired lines per arm (after
against before, l0_table.paired: open = pcbnew's count, cost = wl_mm + 50 mm x vias, no continuity correction).
S0: per arm, every board's board.pcbr before -> after: identical; FILL within 2 nm (same FILL record with every
coordinate within 2 nm, every other line identical; listed: the relaxed rows); or changed, with the record types of the
lines that differ (as multisets) and one example each.
Writes <out>/<label>.json and .md.
"""
import argparse
import collections
import json
import os
import sys

ARMS = ("OLD", "NEW", "NEW-N")


def fill_equal(a, b):
    ta, tb = a.split(), b.split()
    if len(ta) != len(tb) or ta[:3] != tb[:3]:
        return False
    for x, y in zip(ta[3:], tb[3:]):
        if x != y:
            try:
                if abs(int(x) - int(y)) > 2:
                    return False
            except ValueError:
                return False
    return True


def pcbr_cmp(pa, pb):
    try:
        A = open(pa, "rb").read().decode("ascii", "replace").split("\n")
        B = open(pb, "rb").read().decode("ascii", "replace").split("\n")
    except OSError:
        return {"verdict": "missing"}
    if A == B:
        return {"verdict": "identical"}
    if len(A) == len(B):
        d = [(x, y) for x, y in zip(A, B) if x != y]
        if all(x.startswith("FILL ") and fill_equal(x, y) for x, y in d):
            return {"verdict": "FILL within 2 nm", "fill_lines": len(d)}
    ca, cb = collections.Counter(A), collections.Counter(B)
    oa, ob = ca - cb, cb - ca
    rec = {}
    for side, o in (("before", oa), ("after", ob)):
        for ln, n in o.items():
            t = (ln.split() or ["(blank)"])[0]
            r = rec.setdefault(t, {"before": 0, "after": 0, "ex_before": None, "ex_after": None})
            r[side] += n
            r["ex_" + side] = r["ex_" + side] or ln[:160]
    return {"verdict": "changed", "records": rec}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--before", nargs=3, required=True)
    ap.add_argument("--after", nargs=3, required=True)
    ap.add_argument("--before-m", nargs=3)
    ap.add_argument("--after-m", nargs=3)
    ap.add_argument("--code", required=True)
    ap.add_argument("--d3", required=True)
    ap.add_argument("--pwt")
    ap.add_argument("--label", default="L1_vs_gate")
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import l0_table as T
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench
    T.BENCH = bench
    with open(os.path.join(a.code, "baseline", "q5_pcbworld_679.json"), encoding="utf-8") as f:
        allid = sorted(x["id"] for x in json.load(f))
    with open(a.pwt or os.path.join(a.code, "box", "q_pwt.json"), encoding="utf-8") as f:
        pwt = {x["id"] for x in json.load(f)}
    with open(a.d3, encoding="utf-8") as f:
        d3 = json.load(f)
    tiers = collections.OrderedDict([("D3-A (easy)", [i for i in allid if i in set(d3["easy"]["train"])]),
                                     ("D3-B (medium)", [i for i in allid if i in set(d3["medium"]["train"])]),
                                     ("D3-C (hard)", [i for i in allid if i in set(d3["hard"]["train"])]),
                                     ("PW-T", [i for i in allid if i in pwt]), ("PW-679", allid)])
    arms = [k for k, s in zip(ARMS, a.after) if s != "-"]
    if a.after_m and [k for k, s in zip(ARMS, a.after_m) if s != "-"] != arms:
        ap.error("--after and --after-m must leave out the same arms")
    Bf = {k: T.rows(os.path.join(a.runs, s)) for k, s in zip(ARMS, a.before) if k in arms}
    Af = {k: T.rows(os.path.join(a.runs, s)) for k, s in zip(ARMS, a.after) if k in arms}
    BM = {k: T.rows(os.path.join(a.runs, s)) for k, s in zip(ARMS, a.before_m) if k in arms} if a.before_m else {}
    AM = {k: T.rows(os.path.join(a.runs, s)) for k, s in zip(ARMS, a.after_m) if k in arms} if a.after_m else {}
    if BM:
        tiers["PW-M (own run)"] = sorted(set().union(*[set(BM[k]) for k in arms]))

    def cnt(R, ids):
        c = collections.Counter()
        for i in ids:
            r = R.get(i)
            c["a"] += T.ok(r)
            c["b"] += T.beats(r)
            for k in ("c1", "c2", "c3", "c5"):
                c[k] += T.crit(r, k)
            c["backstop"] += bool(T.bs_stages(r))
            u, _ = T.unrouted(r) if r else (None, None)
            if r and r.get("connections") is not None and u is not None:
                c["C"] += int(r["connections"])
                c["U"] += min(u, int(r["connections"]))
        d = dict(c, boards=len(ids))
        d["routed_per_100"] = round(100.0 * (d.get("C", 0) - d.get("U", 0)) / d["C"], 2) if d.get("C") else None
        return d
    def sel(v):
        return {k: s for k, s in zip(ARMS, v or []) if k in arms}
    res = {"label": a.label, "arms": arms, "before": {"PW-679": sel(a.before), "PW-M": sel(a.before_m)},
           "after": {"PW-679": sel(a.after), "PW-M": sel(a.after_m)}, "code": a.code,
           "tiers": {}, "changed_state": {}, "paired": {}, "s0_board_pcbr": {}}
    for t, ids in tiers.items():
        P, Q = (BM, AM) if t.startswith("PW-M") else (Bf, Af)
        res["tiers"][t] = {k: {"before": cnt(P[k], ids), "after": cnt(Q[k], ids)} for k in arms}
    for name, P, Q, ids in (("PW-679", Bf, Af, allid),) + ((("PW-M", BM, AM, tiers.get("PW-M (own run)", [])),) if BM else ()):
        for k in arms:
            nob = lambda i: not (T.bs_stages(P[k].get(i)) or T.bs_stages(Q[k].get(i)))   # noqa: E731
            res["changed_state"]["%s %s" % (name, k)] = {
                "lost": sorted(i for i in ids if nob(i) and T.ok(P[k].get(i)) and not T.ok(Q[k].get(i))),
                "gained": sorted(i for i in ids if nob(i) and T.ok(Q[k].get(i)) and not T.ok(P[k].get(i))),
                "not compared (BACKSTOP)": sorted(i for i in ids if not nob(i))}
            res["paired"]["%s %s: after vs before" % (name, k)] = T.paired(P[k], Q[k], ids)
        # L0's two paired lines (leak: NEW-N vs OLD; necks: NEW vs NEW-N), on the before run and on the after run
        for side, D in (("before", P), ("after", Q)):
            if "OLD" in arms:
                res["paired"]["%s leak, %s run: NEW-N vs OLD" % (name, side)] = T.paired(D["OLD"], D["NEW-N"], ids)
            res["paired"]["%s necks, %s run: NEW vs NEW-N" % (name, side)] = T.paired(D["NEW-N"], D["NEW"], ids)
    for name, bs, as_, ids in (("PW-679", a.before, a.after, allid),) + ((("PW-M", a.before_m, a.after_m, tiers.get("PW-M (own run)", [])),) if a.before_m else ()):
        for k, sb, sa in zip(ARMS, bs, as_):
            if k not in arms:
                continue
            per = {i: pcbr_cmp(T.board_file(os.path.join(a.runs, sb), i), T.board_file(os.path.join(a.runs, sa), i)) for i in ids}
            res["s0_board_pcbr"]["%s %s" % (name, k)] = {
                "counts": dict(collections.Counter(v["verdict"] for v in per.values())),
                "fill_within_2nm": {i: v["fill_lines"] for i, v in per.items() if v["verdict"] == "FILL within 2 nm"},
                "changed": {i: v["records"] for i, v in per.items() if v["verdict"] == "changed"},
                "changed_boards_by_record_type": dict(sorted(collections.Counter(
                    t for v in per.values() if v["verdict"] == "changed" for t in v["records"]).items())),
                "missing": sorted(i for i, v in per.items() if v["verdict"] == "missing")}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, a.label + ".json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    md = ["# %s: before -> after, arm by arm" % a.label, "", "before: %s" % json.dumps(res["before"]), "after: %s" % json.dumps(res["after"]),
          "", "Verdicts: tools/l0_table.py (bench.evaluate_row of %s); (a) = all four, no backstop / crash row; (b) = (a) and "
          "vias < human and WL < human, strictly." % a.code, "",
          "| tier | arm | boards | (a) | (b) | c1 | c2 | c3 | c5 | routed/100 | backstop |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for t, v in res["tiers"].items():
        for k in arms:
            b, x = v[k]["before"], v[k]["after"]
            md.append("| %s | %s | %d | %s |" % (t, k, b["boards"], " | ".join(
                "%s -> %s" % (b.get(c, 0), x.get(c, 0)) for c in ("a", "b", "c1", "c2", "c3", "c5", "routed_per_100", "backstop"))))
    md += ["", "Changed state (after against before):"]
    for key, v in res["changed_state"].items():
        md.append("- %s: lost %d %s; gained %d %s; not compared (BACKSTOP) %s" % (
            key, len(v["lost"]), " ".join(i[:4] for i in v["lost"]), len(v["gained"]), " ".join(i[:4] for i in v["gained"]),
            " ".join(i[:4] for i in v["not compared (BACKSTOP)"]) or "none"))
    md += ["", "2.13 paired lines (after against before; our own numbers):"]
    for key, v in res["paired"].items():
        md.append("- %s: %s" % (key, json.dumps(v)))
    md += ["", "S0 board.pcbr before -> after (FILL rule: a FILL record with every coordinate within 2 nm, every other line "
           "identical, counts as equal; such rows are listed):"]
    for key, v in res["s0_board_pcbr"].items():
        md.append("- %s: %s" % (key, json.dumps(v["counts"])))
        if v["changed"]:
            md.append("  - changed boards by record type: %s" % json.dumps(v["changed_boards_by_record_type"]))
        if v["fill_within_2nm"]:
            md.append("  - FILL within 2 nm (relaxed): %s" % "; ".join("%s (%d lines)" % (i, n) for i, n in sorted(v["fill_within_2nm"].items())))
        for i, rec in sorted(v["changed"].items()):
            md.append("  - changed %s: %s" % (i, "; ".join("%s -%d +%d (e.g. %s | %s)" % (t, r["before"], r["after"], r["ex_before"], r["ex_after"])
                                                          for t, r in sorted(rec.items()))[:900]))
        if v["missing"]:
            md.append("  - missing: %s" % " ".join(i[:4] for i in v["missing"]))
    with open(os.path.join(a.out, a.label + ".md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:40]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
