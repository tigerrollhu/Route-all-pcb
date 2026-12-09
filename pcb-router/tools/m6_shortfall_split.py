"""M6-2 read-out (coordinator 11-15): each band round's change of shortfall below the hard minimum, split per net into
T falling, rerouting and meander added. Label as the run's.

  venv python m6_shortfall_split.py <gf_dir> [--nets DDR3_DQ6,...] [--json out.json]

Reads <gf_dir>\\tune_report.txt (round 0) and <gf_dir>\\round_<k>\\tune_report.txt (k = 1, 2, ...). Per net, the TUNE
line's q entry q=<fam><k>:<before>:<target>:<hard>:<after> (the rule with the largest shortfall in either round);
shortfall = max(0, hard - after). From round k-1 to round k:
  T part        = hard_k - hard_{k-1}                (the hard minimum moves with T, our longest member)
  reroute part  = -(before_k - before_{k-1})         (the route's length before S4: crossers routed again)
  meander part  = -((after - before)_k - (after - before)_{k-1})   (length S4 added)
  clip          = the rest (a shortfall is never below 0)
so that change = T + reroute + meander + clip (mm). A negative part lowers the shortfall. Totals are over every net
short in either round; --nets lists the nets shown one by one.
"""
import argparse
import json
import os


def q_of(report):
    """{net name: {(fam, k): (before, target, hard, after)}} from TUNE lines (nm)."""
    out = {}
    for ln in open(report, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t or t[0] != "TUNE":
            continue
        for x in t[3:]:
            if not x.startswith("q="):
                continue
            f = x[2:].split(":")
            if len(f) < 5 or "NaN" in f[1:5]:
                continue
            out.setdefault(t[2], {})[f[0]] = tuple(float(v) for v in f[1:5])
    return out


def short(q):
    return max(0.0, q[2] - q[3])


def split(qa, qb):
    """Parts (mm) from round a to round b of one net, on the rule with the largest shortfall in either round."""
    rules = set(qa) & set(qb)
    if not rules:
        return None
    r = max(rules, key=lambda k: max(short(qa[k]), short(qb[k])))
    a, b = qa[r], qb[r]
    ch = short(b) - short(a)
    tp = b[2] - a[2]
    rr = -(b[0] - a[0])
    me = -((b[3] - b[0]) - (a[3] - a[0]))
    return {"rule": r, "short_before_mm": round(short(a) * 1e-6, 3), "short_after_mm": round(short(b) * 1e-6, 3),
            "change_mm": round(ch * 1e-6, 3), "T_mm": round(tp * 1e-6, 3), "reroute_mm": round(rr * 1e-6, 3),
            "meander_mm": round(me * 1e-6, 3), "clip_mm": round((ch - tp - rr - me) * 1e-6, 3),
            "target_mm": [round(a[1] * 1e-6, 3), round(b[1] * 1e-6, 3)], "added_mm": [round((a[3] - a[0]) * 1e-6, 3), round((b[3] - b[0]) * 1e-6, 3)]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gf_dir")
    ap.add_argument("--nets", default="")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    gd = os.path.abspath(a.gf_dir)
    reps = [os.path.join(gd, "tune_report.txt")]
    k = 1
    while os.path.exists(os.path.join(gd, "round_%d" % k, "tune_report.txt")):
        reps.append(os.path.join(gd, "round_%d" % k, "tune_report.txt"))
        k += 1
    watch = [x for x in a.nets.split(",") if x]
    qs = [q_of(r) for r in reps]
    kept = {}
    rj = os.path.join(gd, "rounds.json")
    if os.path.exists(rj):
        for r in json.load(open(rj, encoding="utf-8")).get("rounds", []):
            kept[r["round"]] = bool(r.get("kept"))
    rows = []
    base = 0
    for i in range(1, len(qs)):
        # each round starts from the best round so far (rounds.json: a round not kept is not built on)
        per, tot = {}, {"change_mm": 0.0, "T_mm": 0.0, "reroute_mm": 0.0, "meander_mm": 0.0, "clip_mm": 0.0}
        for n in sorted(set(qs[base]) | set(qs[i])):
            s = split(qs[base].get(n, {}), qs[i].get(n, {}))
            if s is None or (s["short_before_mm"] == 0 and s["short_after_mm"] == 0):
                continue
            per[n] = s
            for kk in tot:
                tot[kk] += s[kk]
        tot = {kk: round(v, 3) for kk, v in tot.items()}
        rows.append({"from_round": base, "to_round": i, "kept": kept.get(i), "total": tot, "nets": {n: per[n] for n in watch if n in per},
                     "all_nets": per})
        print("round %d -> %d (kept %s) total %s" % (base, i, kept.get(i), json.dumps(tot)))
        for n in watch:
            if n in per:
                s = per[n]
                print("  %s short %.3f -> %.3f: T %.3f reroute %.3f meander %.3f clip %.3f (target %s, added %s)" % (
                    n, s["short_before_mm"], s["short_after_mm"], s["T_mm"], s["reroute_mm"], s["meander_mm"], s["clip_mm"], s["target_mm"], s["added_mm"]))
            else:
                print("  %s not short in either round" % n)
        if kept.get(i, True):
            base = i
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"gf_dir": gd, "rounds": rows}, f, indent=1)
    return 0


if __name__ == "__main__":
    main()
