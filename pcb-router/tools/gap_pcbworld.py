"""Gap analysis of a baseline rows file against the five criteria, by tier.

  python gap_pcbworld.py <rows.jsonl> <queue.json> [<queue2.json> ...] --legacy

Prints per tier: boards, per-criterion pass counts, and for failures how far off they are
(unconnected count / completion, excess DRC types, via and wire-length ratios to human).
1115g (coordinator 11-15): these counts have no fab floor and no router contract (bench.evaluate_row has both), so
the tool is legacy: without --legacy it prints the banner and exits 2; with --legacy the banner heads the output.
"""
import json
import os
import statistics as st
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from summarize_rows import LEGACY, excess  # noqa: E402


def excess_types(row, refbt):
    route = row.get("drc_route_by_type") or {}
    ref_route = row.get("ref_drc_route_by_type") or {}
    out = Counter()
    for k, v in (row.get("drc_by_type") or {}).items():
        sev, typ = k.split(":", 1)
        if sev != "error":
            continue
        r, R = route.get(k, 0), ref_route.get(k, 0)
        e = max(0, r - R) + max(0, (v - r) - (refbt.get(k, 0) - R))
        if e:
            out[typ] += e
    return out


def q(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    return xs[min(len(xs) - 1, int(p * (len(xs) - 1) + 0.5))]


def main():
    args = [x for x in sys.argv[1:] if x != "--legacy"]
    if "--legacy" not in sys.argv[1:]:
        print(LEGACY + " (pass --legacy to run it anyway)", file=sys.stderr)
        sys.exit(2)
    print(LEGACY)
    rows = [json.loads(l) for l in open(args[0], encoding="utf-8") if l.strip()]
    meta = {}
    for qf in args[1:]:
        for b in json.load(open(qf, encoding="utf-8")):
            meta[b["id"]] = b
    by_tier = defaultdict(list)
    for r in rows:
        rid = r.get("id") or os.path.basename(os.path.dirname(r.get("board", "")))
        m = meta.get(rid)
        if m is None:
            continue
        by_tier[m.get("tier", "?") + "/L%s" % m.get("layers")].append(r)
    tiers = sorted(by_tier)
    tot = Counter()
    for t in tiers + ["ALL"]:
        rs = [r for tt in tiers for r in by_tier[tt]] if t == "ALL" else by_tier[t]
        rs = [r for r in rs if not r.get("error")]
        c = Counter()
        unc, comp, vratio, wratio, vover, wover = [], [], [], [], [], []
        types = Counter()
        pads = []
        for r in rs:
            refbt = r.get("ref_drc_by_type") or {}
            ex = excess(r, refbt)
            c1 = r["unconnected"] == 0
            c2 = ex == 0
            cv = r["vias"] <= r["vias_ref"]
            cw = r["wl_mm"] <= r["wl_ref_mm"]
            c5 = (r.get("time_s") or 1e9) <= 3600
            c["n"] += 1
            c["c1"] += c1
            c["c2"] += c2
            c["vias"] += cv
            c["wl"] += cw
            c["c3"] += cv and cw
            c["c5"] += c5
            c["all"] += c1 and c2 and cv and cw and c5
            c["c3_given_c1"] += c1 and cv and cw
            pads.append(r.get("pads") or 0)
            if not c1:
                unc.append(r["unconnected"])
                comp.append(r["completion"])
            if not c2:
                types.update(excess_types(r, refbt))
            if r["vias_ref"]:
                vratio.append(r["vias"] / r["vias_ref"])
            if r["wl_ref_mm"]:
                wratio.append(r["wl_mm"] / r["wl_ref_mm"])
            if not cv:
                vover.append(r["vias"] - r["vias_ref"])
            if not cw:
                wover.append(100.0 * (r["wl_mm"] / r["wl_ref_mm"] - 1))
        n = c["n"] or 1
        print("== %s: %d boards (pads median %s, max %s)" % (t, c["n"], q(pads, .5), max(pads or [0])))
        print("   C1 complete %d | C2 no excess DRC %d | vias<=h %d | WL<=h %d | C3 %d | C5 %d | ALL %d (%.0f%%)"
              % (c["c1"], c["c2"], c["vias"], c["wl"], c["c3"], c["c5"], c["all"], 100.0 * c["all"] / n))
        if unc:
            print("   incomplete: %d boards; unconnected median %s (max %s); completion median %.3f (min %.3f)"
                  % (len(unc), q(unc, .5), max(unc), q(comp, .5), min(comp)))
        if types:
            print("   excess DRC types: %s" % dict(types.most_common()))
        if vratio:
            print("   vias/human median %.2f (p90 %.2f); over-human boards %d, excess vias median %s"
                  % (q(vratio, .5), q(vratio, .9), len(vover), q(vover, .5)))
        if wratio:
            print("   WL/human median %.3f (p90 %.3f); over-human boards %d, excess WL%% median %s"
                  % (q(wratio, .5), q(wratio, .9), len(wover), None if not wover else round(q(wover, .5), 1)))
        print("   among complete boards: vias+WL<=human %d / %d" % (c["c3_given_c1"], c["c1"]))


if __name__ == "__main__":
    main()
