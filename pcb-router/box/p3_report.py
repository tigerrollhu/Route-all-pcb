"""p3_report.py: MERGED.md P3 read-outs (owner G; coordinator 11-15). Fully automatic, interim layer roles.

  python p3_report.py <runs/box> --code <code dir> --score <dir with score.py> --l0 OLD NEW NEWN --l0m OLD NEW NEWN
                      --seeds S1 S2 --seeds-m S1 S2 --price P25 P100 --md <file> [--json <file>]

Runs: L0's commit, L0's NEW arm env and layout; seed 0 = L0 NEW, seeds 1 / 2 = PCBR_SEED0=1 / 2 (PW-679 and PW-M);
50 mm = L0 NEW, 25 / 100 mm = PCBR_LAMBDA_FREE_MM=25 / 100 (S3, S5 and the repair loop at one price; PW-679).
Verdicts: tools/l0_table.py (rows / crit / ok / beats, bench.evaluate_row of --code). A BACKSTOP or crash row fails
every criterion here and is never an F candidate. F: P4's score.py (Ledger; generator order seed 0 / 50 mm first, the
anchor); "counted as in 2.9" = kept and better above the WL step (key[:5] smaller than the anchor's).
Read-outs:
 0. env record: each P3 set's PCBR_* env from set.json; per row, arm / arm_lambda_mm, S3's price (detail_stats
    lambda_v_nm), S5's price (opt_stats lambda_v_nm), attempt 0's seed (detail_stats attempt_0 seed=, 1000 + n);
 1. seeds (2.7), per set and seed pair: boards whose copper changed (final routes: opt.routes, else detail.routes;
    every record but STAT / STAGE / END / PCBR-ROUTES), (a) flips each way, net difference, 2 x sqrt(flips); the band =
    the largest net difference between two seeds and not less than 2 x sqrt(flips in both directions), over the pairs;
 2. seeds as a generator (2.9): F over seed 0 / 1 / 2 per board (kept, counted) and each seed alone against seed 0;
    stays when counted on 3 or more boards of PW-679 (1 of PW-M); board time sums for the compute cap (all boards, and
    the boards seed 0 triggers by 2.9's triggers 1 and 3; trigger 2 is not computed here);
 3. price (2.5 / 2.6): F over 50 / 25 / 100 mm per board (anchor 50 = L0 NEW), counted as in 2.9, each price alone
    against 50 mm; the (a) counts of 25 and 100 mm against 50 mm's with the seed band (inside: |net| <= band);
 4. reported, not used: the (a) / (b) counts of the best of three seeds by F;
 5. win-back against L0 NEW, P8's columns: c3 (counted only where c1 and c2 hold: c3* = c1 and c2 and c3), (a), (b)
    won / lost, each with its S6-repair part (boards where L0 NEW or the result used the repair loop), the won c3* in
    the c3 leak sets OLD->NEW and OLD->NEW-N (as P6's list: OLD passes c3, the arm fails it; WL only = the arm's c3
    fails on WL alone), c1 / c2 lost; every c1 or c2 loser listed.
"""
import argparse
import collections
import json
import math
import os
import sys

LABEL = "fully automatic, interim layer roles"
HERE = os.path.dirname(os.path.abspath(__file__))


def copper(path):
    if not path or not os.path.exists(path):
        return None
    out = []
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if t and t[0] not in ("STAT", "STAGE", "END", "PCBR-ROUTES"):
                out.append(ln.rstrip("\n"))
    return out


def final_routes(setdir, bid):
    for n in ("opt.routes", "detail.routes"):
        p = os.path.join(setdir, "boards", bid, n)
        if os.path.exists(p):
            return p
    return None


def repair(r):
    return bool(r) and bool(((r.get("pipeline") or {}).get("S6") or {}).get("repair"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--code", required=True)
    ap.add_argument("--score", required=True)
    ap.add_argument("--tools", default=HERE, help="directory holding tools/l0_table.py")
    ap.add_argument("--l0", nargs=3, required=True)
    ap.add_argument("--l0m", nargs=3, required=True)
    ap.add_argument("--seeds", nargs=2, required=True)
    ap.add_argument("--seeds-m", nargs=2, required=True)
    ap.add_argument("--price", nargs=2, required=True, metavar=("P25", "P100"))
    ap.add_argument("--md", required=True)
    ap.add_argument("--json")
    ap.add_argument("--time-label", default="", help='printed with every time sum, e.g. "under shared load (~25/92)"; '
                                                     "c5 and compute-cap readings from such sums are provisional")
    a = ap.parse_args(argv)
    sys.path.insert(0, a.tools)
    import l0_table as T
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench
    T.BENCH = bench
    sys.path.insert(0, a.score)
    import score

    def load(s):
        return T.rows(os.path.join(a.runs, s))

    def bad(r):
        return (not r) or bool(r.get("crash")) or bool(T.bs_stages(r))

    def V(r):
        e = (r or {}).get("_e") or {}
        if bad(r):
            return {k: False for k in ("c1", "c2", "c3", "c3s", "c3_vias", "c3_wl", "a", "b")}
        c1, c2, c3 = T.crit(r, "c1"), T.crit(r, "c2"), T.crit(r, "c3")
        return {"c1": c1, "c2": c2, "c3": c3, "c3s": c1 and c2 and c3, "c3_vias": bool(e.get("c3_vias")),
                "c3_wl": bool(e.get("c3_wl")), "a": T.ok(r), "b": T.beats(r)}

    def own(r):
        if bad(r):
            return None
        o = score.own(r)
        return o if score.valid(o) else None

    groups = {
        "PW-679": {"l0": dict(zip(("OLD", "NEW", "NEW-N"), a.l0)), "seeds": {"seed 0 (L0 NEW)": a.l0[1], "seed 1": a.seeds[0], "seed 2": a.seeds[1]},
                   "price": {"50 mm (L0 NEW)": a.l0[1], "25 mm": a.price[0], "100 mm": a.price[1]}, "keep_rule": 3},
        "PW-M": {"l0": dict(zip(("OLD", "NEW", "NEW-N"), a.l0m)), "seeds": {"seed 0 (L0 NEW)": a.l0m[1], "seed 1": a.seeds_m[0], "seed 2": a.seeds_m[1]},
                 "price": None, "keep_rule": 1}}
    expect = {a.seeds[0]: ("1", 50.0), a.seeds[1]: ("2", 50.0), a.seeds_m[0]: ("1", 50.0), a.seeds_m[1]: ("2", 50.0),
              a.price[0]: (None, 25.0), a.price[1]: (None, 100.0)}
    res = {"label": LABEL, "args": vars(a), "env_record": {}, "groups": {}}
    md = ["# P3: noise band, seeds, price sensitivity (%s)" % LABEL, "",
          "L0's commit and NEW arm env and layout; seed 0 = 50 mm = L0 NEW. Verdicts: tools/l0_table.py (bench.evaluate_row "
          "of %s). BACKSTOP / crash rows fail every criterion and are never F candidates. F: P4's score.py; counted = kept and "
          "better above the WL step. c3* = c1 and c2 and c3." % a.code, ""]
    # 0. env record
    md += ["## Env record", "", "| set | set.json PCBR env | rows | arm as set | arm_lambda_mm | S3 price (detail_stats) | S5 price (opt_stats) | attempt 0 seed |",
           "|---|---|---|---|---|---|---|---|"]
    cache = {}
    for s, (seed, mm) in expect.items():
        R = cache.setdefault(s, load(s))
        try:
            with open(os.path.join(a.runs, s, "set.json"), encoding="utf-8") as f:
                env = {k: v for k, v in (json.load(f).get("env") or {}).items() if k.startswith("PCBR")}
        except (OSError, ValueError):
            env = None
        want_arm = {"PCBR_SEED0": seed} if seed else {"PCBR_LAMBDA_FREE_MM": ("%g" % mm)}
        c = collections.Counter()
        for i, r in R.items():
            ds, os_ = r.get("detail_stats") or {}, r.get("opt_stats") or {}
            c["rows"] += 1
            c["arm ok"] += (r.get("arm") == want_arm)
            c["arm_lambda_mm ok"] += (r.get("arm_lambda_mm") is not None and abs(float(r["arm_lambda_mm"]) - mm) < 1e-9)
            c["S3 price ok"] += (ds.get("lambda_v_nm") is not None and abs(float(ds["lambda_v_nm"]) - mm * 1e6) < 0.5)
            c["S5 price ok"] += (os_.get("lambda_v_nm") is not None and abs(float(os_["lambda_v_nm"]) - mm * 1e6) < 0.5)
            s0 = [t.split("=", 1)[1] for t in str(ds.get("attempt_0") or "").split(",") if t.startswith("seed=")]
            want_seed = str(1000 + int(seed)) if seed else "0"
            c["seed ok"] += bool(s0) and s0[0] == want_seed
        res["env_record"][s] = {"set_env": env, "want_arm": want_arm, "want_mm": mm, "counts": dict(c)}
        md.append("| %s | %s | %d | %d | %d | %d | %d | %d |" % (s, json.dumps(env), c["rows"], c["arm ok"], c["arm_lambda_mm ok"],
                                                             c["S3 price ok"], c["S5 price ok"], c["seed ok"]))
    for g, G in groups.items():
        L = {k: cache.setdefault(s, load(s)) for k, s in G["l0"].items()}
        ids = sorted(L["NEW"])
        Vb = {i: V(L["NEW"].get(i)) for i in ids}
        leak, wl_only = {}, {}
        for arm in ("NEW", "NEW-N"):
            k = "c3 leak OLD->%s" % arm
            va = {i: V(L[arm].get(i)) for i in ids}
            raw = lambda r: (not bad(r)) and T.crit(r, "c3")   # noqa: E731
            leak[k] = sorted(i for i in ids if raw(L["OLD"].get(i)) and not raw(L[arm].get(i)))
            wl_only[k] = sorted(i for i in leak[k] if va[i]["c3_vias"] and not va[i]["c3_wl"])
        out = {"boards": len(ids), "leak_sets": {k: len(v) for k, v in leak.items()},
               "leak_sets_wl_only": {k: len(v) for k, v in wl_only.items()}}
        md += ["", "## %s (%d boards)" % (g, len(ids)), "", "c3 leak sets (from L0's rows): %s; WL only: %s" % (
            json.dumps(out["leak_sets"]), json.dumps(out["leak_sets_wl_only"]))]
        S = {k: cache.setdefault(s, load(s)) for k, s in G["seeds"].items()}
        names = list(G["seeds"])
        # 1. seeds: pairs
        pairs = {}
        for x, y in ((names[0], names[1]), (names[0], names[2]), (names[1], names[2])):
            dx, dy = (os.path.join(a.runs, G["seeds"][n]) for n in (x, y))
            ch = miss = 0
            for i in ids:
                cx, cy = copper(final_routes(dx, i)), copper(final_routes(dy, i))
                if cx is None or cy is None:
                    miss += 1
                elif cx != cy:
                    ch += 1
            p = {"copper_changed": ch, "routes_missing": miss}
            for c in ("a", "b"):
                lost = sorted(i for i in ids if V(S[x].get(i))[c] and not V(S[y].get(i))[c])
                gained = sorted(i for i in ids if V(S[y].get(i))[c] and not V(S[x].get(i))[c])
                p[c] = {"lost": len(lost), "gained": len(gained), "net": len(gained) - len(lost),
                        "two_sqrt_flips": round(2 * math.sqrt(len(lost) + len(gained)), 2), "lost_ids": lost, "gained_ids": gained}
            pairs["%s -> %s" % (x, y)] = p
        band = max(max(abs(p["a"]["net"]), p["a"]["two_sqrt_flips"]) for p in pairs.values())
        out["seed_pairs"] = pairs
        out["band"] = {"value": band, "ceil": int(math.ceil(band - 1e-9)),
                       "largest |net| (a)": max(abs(p["a"]["net"]) for p in pairs.values()),
                       "largest 2 sqrt(flips) (a)": max(p["a"]["two_sqrt_flips"] for p in pairs.values())}
        out["counts"] = {n: {c: sum(V(S[n].get(i))[c] for i in ids) for c in ("c1", "c2", "c3s", "a", "b")} for n in names}
        out["backstop_or_crash_rows"] = {n: sorted(i for i in ids if bad(S[n].get(i))) for n in names}
        md += ["", "### Seeds (2.7)", "", "Counts: %s" % json.dumps(out["counts"]),
               "BACKSTOP / crash rows: %s" % json.dumps({n: [i[:4] for i in v] for n, v in out["backstop_or_crash_rows"].items()}), "",
               "| pair | copper changed | (a) lost / gained | (a) net | 2 sqrt(flips) | (b) lost / gained | (b) net |", "|---|---|---|---|---|---|---|"]
        for k, p in pairs.items():
            md.append("| %s | %d (routes missing %d) | %d / %d | %+d | %.2f | %d / %d | %+d |" % (
                k, p["copper_changed"], p["routes_missing"], p["a"]["lost"], p["a"]["gained"], p["a"]["net"], p["a"]["two_sqrt_flips"],
                p["b"]["lost"], p["b"]["gained"], p["b"]["net"]))
        md += ["", "Band (2.7, (a) over the three pairs): %.2f -> %d boards (largest |net| %d, largest 2 sqrt(flips) %.2f)." % (
            band, out["band"]["ceil"], out["band"]["largest |net| (a)"], out["band"]["largest 2 sqrt(flips) (a)"])]

        def generator(D, order, keep_rule, title):
            per = {}
            kept = collections.Counter()
            counted = collections.Counter()
            alone = {n: {"kept": 0, "counted": 0} for n in order[1:]}
            no_anchor = collections.Counter()
            for i in ids:
                owns = [own(D[n].get(i)) for n in order]
                Lg = score.Ledger()
                for n, o in zip(order, owns):
                    Lg.add(n, o)
                rec = Lg.record()
                k = Lg.kept
                kn = order[k] if k is not None else None
                kept[kn] += 1
                k0 = rec["cands"][0]["key"]
                cnt = bool(k not in (None, 0) and k0 is not None and rec["cands"][k]["key"][:5] < k0[:5])
                if k not in (None, 0) and k0 is None:
                    no_anchor[kn] += 1
                counted[kn] += cnt
                per[i] = {"kept": kn, "counted": cnt}
                for j, n in enumerate(order[1:], 1):
                    if owns[0] is None or owns[j] is None:
                        continue
                    L2 = score.Ledger()
                    L2.add(order[0], owns[0])
                    L2.add(n, owns[j])
                    r2 = L2.record()
                    if L2.kept == 1:
                        alone[n]["kept"] += 1
                        alone[n]["counted"] += r2["cands"][1]["key"][:5] < r2["cands"][0]["key"][:5]
            stays = {n: alone[n]["counted"] >= keep_rule for n in order[1:]}
            r = {"F kept": dict(kept), "F kept and counted (2.9)": dict(counted), "alone vs anchor": alone,
                 "stays (2.9: counted on %d or more, alone vs anchor)" % keep_rule: stays,
                 "kept where the anchor has no valid candidate": dict(no_anchor), "per_board": per}
            tsum = {n: round(sum(float((D[n].get(i) or {}).get("time_s") or 0) for i in ids), 1) for n in order}
            anc = D[order[0]]

            def trig(i):
                r0 = anc.get(i) or {}
                ds = r0.get("detail_stats") or {}
                t1 = int(ds.get("nets_open") or 0) > 0 or int(ds.get("conflict_nets_after_negotiation") or 0) > 0 or repair(r0)
                try:
                    t3 = float(ds.get("seconds_work")) < 3.0
                except (TypeError, ValueError):
                    t3 = False
                return t1 or t3
            tr = [i for i in ids if trig(i)]
            extra_tr = sum(float((D[n].get(i) or {}).get("time_s") or 0) for n in order[1:] for i in tr)
            r["time"] = {"label": a.time_label or None, "time_s sum per arm": tsum, "all boards: whole list / anchor": round(sum(tsum.values()) / tsum[order[0]], 3) if tsum[order[0]] else None,
                         "boards triggered by 2.9 triggers 1 and 3 (anchor's row)": len(tr),
                         "triggered boards only: (anchor + others on triggered) / anchor": round((tsum[order[0]] + extra_tr) / tsum[order[0]], 3) if tsum[order[0]] else None}
            lines = ["", "### %s" % title, "", "| result | F kept | counted (2.9) | alone vs %s: kept | counted | stays |" % order[0], "|---|---|---|---|---|---|"]
            for n in order:
                lines.append("| %s | %d | %d | %s | %s | %s |" % (n, kept.get(n, 0), counted.get(n, 0), alone.get(n, {}).get("kept", "-"),
                                                             alone.get(n, {}).get("counted", "-"), stays.get(n, "anchor")))
            lines += ["", "Not kept by F (no valid candidate): %d. Kept where the anchor has no valid candidate: %s." % (
                kept.get(None, 0), json.dumps(dict(no_anchor))),
                      "Time%s: %s" % (" (%s; c5 and the compute cap read from it are provisional)" % a.time_label if a.time_label else "",
                                      json.dumps(r["time"]))]
            return r, lines
        gs, lines = generator(S, names, G["keep_rule"], "Seeds as a generator (2.9)")
        out["seeds_generator"] = gs
        md += lines
        # 4. best of three seeds by F (reported, not used)
        best = {c: sum(V(S[gs["per_board"][i]["kept"]].get(i))[c] for i in ids if gs["per_board"][i]["kept"]) for c in ("a", "b")}
        out["best of three seeds by F (reported, not used)"] = best
        md += ["", "Reported, not used: best of three seeds by F: (a) %d, (b) %d (seed 0: (a) %d, (b) %d)." % (
            best["a"], best["b"], out["counts"][names[0]]["a"], out["counts"][names[0]]["b"])]
        results = {n: (lambda i, n=n: S[n].get(i)) for n in names[1:]}
        results["F's pick (seeds)"] = lambda i: S[gs["per_board"][i]["kept"]].get(i) if gs["per_board"][i]["kept"] else None
        if G["price"]:
            Pn = list(G["price"])
            P = {k: cache.setdefault(s, load(s)) for k, s in G["price"].items()}
            gp, lines = generator(P, Pn, G["keep_rule"], "Price (2.5 / 2.6): which of 50 / 25 / 100 mm F keeps")
            out["price_generator"] = gp
            md += lines
            pc = {n: sum(V(P[n].get(i))["a"] for i in ids) for n in Pn}
            out["price (a) counts against the band (2.6)"] = {
                n: {"a": pc[n], "net vs 50 mm": pc[n] - pc[Pn[0]], "inside band (|net| <= %.2f)" % band: abs(pc[n] - pc[Pn[0]]) <= band}
                for n in Pn[1:]}
            out["2.6"] = "pass (both inside the band)" if all(list(v.values())[2] for v in out["price (a) counts against the band (2.6)"].values()) else "kill (a run outside the band)"
            md += ["", "2.6: (a) 50 mm %d; %s -> %s" % (pc[Pn[0]], json.dumps(out["price (a) counts against the band (2.6)"]), out["2.6"])]
            for n in Pn[1:]:
                results[n] = (lambda i, n=n: P[n].get(i))
            results["F's pick (price)"] = lambda i: P[gp["per_board"][i]["kept"]].get(i) if gp["per_board"][i]["kept"] else None
        # 5. win-back against L0 NEW
        wb = {}
        for rn, get in results.items():
            d = {}
            for c in ("c3s", "a", "b"):
                won, lost = [], []
                for i in ids:
                    r = get(i)
                    if r is None:
                        continue
                    v = V(r)
                    if v[c] and not Vb[i][c]:
                        won.append(i)
                    elif Vb[i][c] and not v[c]:
                        lost.append(i)
                rep = {i for i in won + lost if repair(L["NEW"].get(i)) or repair(get(i))}
                d[c] = {"won": len(won), "won_repair": len([i for i in won if i in rep]), "lost": len(lost),
                        "lost_repair": len([i for i in lost if i in rep]), "won_ids": won, "lost_ids": lost}
                if c == "c3s":
                    for k in leak:
                        d[c]["won in " + k] = len(set(won) & set(leak[k]))
                        d[c]["won in " + k + " (WL only there)"] = len(set(won) & set(wl_only[k]))
            for c in ("c1", "c2"):
                ls = []
                for i in ids:
                    r = get(i)
                    if r is not None and Vb[i][c] and not V(r)[c]:
                        ls.append({"id": i, "repair (L0 NEW / result)": [repair(L["NEW"].get(i)), repair(r)], "backstop_or_crash": bad(r)})
                d[c + " lost"] = ls
            wb[rn] = d
        out["win_back vs L0 NEW"] = wb
        md += ["", "### Win-back against L0 NEW (c3 counted only where c1 and c2 hold; (+n) = of them on S6-repair boards)", "",
               "| result | c3* won / lost | in c3 leak OLD->NEW (WL only) | in c3 leak OLD->NEW-N (WL only) | (a) won / lost | (b) won / lost | c1 lost | c2 lost |",
               "|---|---|---|---|---|---|---|---|"]
        for rn, d in wb.items():
            f = lambda c: "%d (+%d) / %d (+%d)" % (d[c]["won"], d[c]["won_repair"], d[c]["lost"], d[c]["lost_repair"])   # noqa: E731
            md.append("| %s | %s | %d (%d) | %d (%d) | %s | %s | %d | %d |" % (
                rn, f("c3s"), d["c3s"]["won in c3 leak OLD->NEW"], d["c3s"]["won in c3 leak OLD->NEW (WL only there)"],
                d["c3s"]["won in c3 leak OLD->NEW-N"], d["c3s"]["won in c3 leak OLD->NEW-N (WL only there)"], f("a"), f("b"),
                len(d["c1 lost"]), len(d["c2 lost"])))
        md += ["", "Every c1 / c2 loser (id: repair in L0 NEW / in the result; BACKSTOP or crash row):"]
        for rn, d in wb.items():
            for c in ("c1", "c2"):
                if d[c + " lost"]:
                    md.append("- %s, %s: %s" % (rn, c, "; ".join("%s %s%s" % (x["id"][:4], "/".join("y" if v else "n" for v in x["repair (L0 NEW / result)"]),
                                                                          " BACKSTOP/crash" if x["backstop_or_crash"] else "") for x in d[c + " lost"])))
        res["groups"][g] = out
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
    with open(a.md, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
