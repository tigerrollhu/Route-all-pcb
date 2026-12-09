#!/usr/bin/env python3
"""t2r_ro.py (G, 11-16): the full T2R's read-out (FABFLOOR_LEAKWL_FABLE.md T2R lines; coordinator 11-16). Read-only on
the run; writes only the files it is given.

  verdicts --code <code dir> --tools <judge tools dir> --set <set dir> --out <json>
      one process per judge tree (the tag's bench for v7, L0's for v2: never two bench modules in one process).
      Per board (rows.jsonl, the last row of an id winning, as bench.load_rows / l0_table.rows): the verdicts as
      p5_credit.py reads them (l0_table: c1 / c2 / c3 / c5 / all4 by bench.evaluate_row of --code; (a) = all four and
      no backstop / crash row; (b) = (a) and vias < human and WL < human, strictly), kept_gen, the row's own numbers,
      cands[0] (its own numbers, and the whole entry for the stricter compare), error / crash / backstop flags.
  filter --rows <rows.jsonl> --drop <id> ... --out <rows.jsonl>
      the rows, last row of an id winning, without the dropped boards (for gen_readout.py's admission read-out).
  report --pool-done ... --v7 Q OFF ON ... --v2 Q OFF ON ... --gen SET TXT ... --md --json [...]
      the lines, fixed before the run (FABFLOOR_LEAKWL_FABLE.md / the coordinator, 11-16):
        own go on v7:  PW-679 (a) W - L >= 2 sqrt(W + L)  and  PW-M (a) net W - L >= 0
        kill:          PW-679 (a) W <= L,  or  PW-M (a) net <= -5
        between:       anything else
        BAND2 flips only with the own go AND the pooled v2 line: T2R's paired PW-679 (a) W / L under L0's v2 pack
        plus T2's W 6 L 1 (--t2-prior), W - L >= 2 sqrt(W + L).
      W = boards where on has (a) and off has not; L = the reverse; boards dropped by the error rule are out of both
      arms. Admission as in T2 (gen_readout.py per arm, the dropped boards out) with cands[0] equal in both arms
      (cands[0]'s own numbers: opens, errors, vias exactly, WL within 1e-6, p5_credit.py's keys and tolerance).
"""
import argparse
import collections
import hashlib
import json
import math
import os
import sys

CRIT = ("c1", "c3", "a", "b")
OWN_KEYS = ("opens", "errors", "vias")
WALL_KEYS = ("time_s",)   # cands.*.time_s: the wall field the identity check leaves out


def sha(p):
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def last_rows(path):
    out, order = {}, []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                if r["id"] not in out:
                    order.append(r["id"])
                out[r["id"]] = r
    return out, order


def own(r):
    """p5_credit.own: the row's own numbers"""
    w = r.get("wl_exact_mm") if r.get("wl_exact_mm") is not None else r.get("wl_mm")
    e = r.get("drc_route_errors")
    if e is None:
        e = sum((r.get("drc_route_by_type") or {}).values())
    return {"opens": r.get("unconnected"), "errors": int(e or 0), "vias": int(r.get("vias") or 0), "wl": None if w is None else float(w)}


def strip_wall(x):
    if isinstance(x, dict):
        return {k: strip_wall(v) for k, v in x.items() if k not in WALL_KEYS}
    if isinstance(x, list):
        return [strip_wall(v) for v in x]
    return x


def cmd_verdicts(a):
    for p in (os.path.join(a.code, "harness"), os.path.join(a.code, "router", "py"), os.path.abspath(a.tools)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import bench
    import l0_table
    l0_table.BENCH = bench
    path = "l0_table.rows"
    try:
        R = l0_table.rows(a.set)
        eval_err = {}
    except Exception as ex:   # an error row evaluate_row cannot read: the same expression per row, each guarded
        path = "per row (l0_table.rows raised %r)" % (ex,)
        R, _ = last_rows(os.path.join(a.set, "rows.jsonl"))
        eval_err = {}
        for i, r in R.items():
            try:
                r["_e"] = bench.evaluate_row(r, human=bench.human_stats(os.path.join(a.set, "boards", i)) or {})
            except Exception as ex2:
                eval_err[i] = repr(ex2)[:300]
    _, order = last_rows(os.path.join(a.set, "rows.jsonl"))
    per = {}
    for i in order:
        r = R[i]
        c = r.get("cands") or []
        ff = r.get("fab_floor") if isinstance(r.get("fab_floor"), dict) else {}
        v = {"error": (str(r.get("error"))[:300] if r.get("error") else None), "crash": bool(r.get("crash")),
             "backstop": l0_table.bs_stages(r), "kept_gen": r.get("kept_gen") or "base", "ffv": ff.get("fab_floor_version"),
             "rejudge_skip": r.get("rejudge_skip"), "own": own(r),
             "cand0_own": (c[0].get("own") if c and isinstance(c[0], dict) else None),
             "cand0": (strip_wall(c[0]) if c else None), "n_cands": len(c), "eval_error": eval_err.get(i)}
        if i in eval_err:
            v.update({k: None for k in ("c1", "c2", "c3", "c5", "all4", "a", "b")})
        else:
            v.update({k: l0_table.crit(r, k) for k in ("c1", "c2", "c3", "c5", "all4")})
            v["a"], v["b"] = l0_table.ok(r), l0_table.beats(r)
        per[i] = v
    pkg = {}
    try:
        with open(os.path.join(a.code, "PACKAGE.json"), encoding="utf-8") as f:
            pkg = json.load(f)
    except (OSError, ValueError):
        pass
    out = {"set": os.path.abspath(a.set), "code": os.path.abspath(a.code), "judge_git": pkg.get("judge_git"),
           "commit": pkg.get("commit"), "bench": bench.__file__, "bench_sha256": sha(bench.__file__),
           "l0_table": l0_table.__file__, "l0_table_sha256": sha(l0_table.__file__), "path": path, "rows": len(per),
           "boards": per}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print("verdicts %s: %d rows, judge %s, %s, eval errors %d" % (a.set, len(per), pkg.get("judge_git"), path, len(eval_err)))
    return 0


def cmd_filter(a):
    R, order = last_rows(a.rows)
    drop = set(a.drop or [])
    n = 0
    with open(a.out, "w", encoding="utf-8") as f:
        for i in order:
            if i not in drop:
                f.write(json.dumps(R[i]) + "\n")
                n += 1
    print("filter %s: %d rows kept, %d dropped %s" % (a.rows, n, len(order) - n, sorted(drop & set(order))))
    return 0


def stat_fields(p):
    """a route file's STAT backstop / time_cut / seconds_work (the last of each; time_cut absent = not printed)"""
    out = {}
    with open(p, encoding="ascii", errors="replace") as f:
        for ln in f:
            if ln.startswith("STAT "):
                t = ln.split()
                if len(t) >= 3 and t[1] in ("backstop", "time_cut", "seconds_work"):
                    out[t[1]] = t[2]
    return out


def nz(v):
    """a STAT flag value set: absent / "0" / 0.0 = not set; anything else (a non-number too) = set"""
    if v is None:
        return False
    try:
        return float(v) != 0.0
    except ValueError:
        return True


def cmd_flags(a):
    """The jobs' own flags after the run (director 11-16): per board of each set, the final attempt's rc / error /
    recorded from the pool's ledger; the row's backstop column, s3_backstop / s5_backstop, crash, a timeout (row error
    or bench_timed_out); every route file under boards/<id> (STAT backstop, time_cut). The set-aside first attempts
    (boards/<id>.err<n>) are listed apart. Plain file reads, no judge import."""
    led = {}
    for ln in open(a.ledger, encoding="utf-8"):
        if ln.strip():
            e = json.loads(ln)
            if e.get("event") == "end":
                k = (e.get("q"), e.get("arm"), e.get("id"))
                if k not in led or int(e.get("attempt") or 0) >= int(led[k].get("attempt") or 0):
                    led[k] = e
    res = {"sets": [], "hits": []}
    for q, arm, d in a.set:
        R, order = last_rows(os.path.join(d, "rows.jsonl"))
        cnt = collections.Counter()
        for i in order:
            r = R[i]
            e = led.get((q, arm, i)) or {}
            b0 = r.get("backstop")
            b0 = [str(x) for x in b0] if isinstance(b0, (list, tuple)) else ([str(b0)] if b0 else [])
            bs = sorted(set(b0) | ({"S3"} if r.get("s3_backstop") else set()) | ({"S5"} if r.get("s5_backstop") else set()))
            err = str(r.get("error") or "")
            to = ("timeout" in err.lower()) or bool(r.get("bench_timed_out")) or bool(r.get("timed_out"))
            rf = []
            for root, _, files in os.walk(os.path.join(d, "boards", i)):
                for fn in files:
                    if fn.endswith(".routes"):
                        p = os.path.join(root, fn)
                        s = stat_fields(p)
                        if nz(s.get("backstop")) or nz(s.get("time_cut")):
                            rf.append((os.path.relpath(p, os.path.join(d, "boards", i)), s.get("backstop"), s.get("time_cut")))
                        cnt["route_files"] += 1
            rc = e.get("rc")
            hit = {"backstop_row": bs, "timeout": to, "crash": bool(r.get("crash")), "error": err[:200] or None,
                   "route_flags": rf, "rc": rc, "recorded": e.get("recorded"), "ledger_error": e.get("error"),
                   "attempt": e.get("attempt")}
            cnt["boards"] += 1
            cnt["backstop_row"] += bool(bs)
            cnt["timeout"] += to
            cnt["crash"] += hit["crash"]
            cnt["route_flag_boards"] += bool(rf)
            cnt["rc_nonzero"] += (rc not in (0, None))
            cnt["no_ledger_end"] += (not e)
            if bs or to or hit["crash"] or rf or rc not in (0, None) or not e or err:
                res["hits"].append(dict(hit, q=q, arm=arm, id=i))
        aside = sorted(x for x in os.listdir(os.path.join(d, "boards")) if ".err" in x) if os.path.isdir(os.path.join(d, "boards")) else []
        res["sets"].append({"q": q, "arm": arm, "set": d, "counts": dict(cnt), "set_aside": aside})
        print("flags %s %s: %s; set aside %s" % (q, arm, json.dumps(dict(cnt), sort_keys=True), aside))
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("T2R_FLAGS hits=%d" % len(res["hits"]))
    return 0


def jl(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def readtxt(p, n=None):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            t = f.read().splitlines()
        return t if n is None else t[:n]
    except OSError:
        return ["(missing %s)" % p]


def line_pass(w, l):
    return (w - l) >= 2.0 * math.sqrt(w + l)


def pair(V_off, V_on, dropped):
    """won / lost per criterion of on against off, over the boards in both arms and not dropped"""
    A, B = V_off["boards"], V_on["boards"]
    ids = sorted((set(A) & set(B)) - set(dropped))
    only = sorted((set(A) ^ set(B)) - set(dropped))
    won, lost, tot, none_v = collections.defaultdict(list), collections.defaultdict(list), {k: [0, 0] for k in CRIT}, []
    for i in ids:
        b, r = A[i], B[i]
        if any(b[k] is None or r[k] is None for k in CRIT):
            none_v.append(i)
            continue
        for k in CRIT:
            tot[k][0] += bool(b[k])
            tot[k][1] += bool(r[k])
            if r[k] and not b[k]:
                won[k].append(i)
            elif b[k] and not r[k]:
                lost[k].append(i)
    return {"ids": ids, "only_one_arm": only, "no_verdict": none_v, "won": dict(won), "lost": dict(lost), "tot": tot}


def admission_c0(V_off, V_on, ids):
    """cands[0] equal in both arms: own numbers (p5_credit's keys, WL within 1e-6); also the whole entry minus time_s"""
    A, B = V_off["boards"], V_on["boards"]
    bad, strict, nocand = [], [], []
    for i in ids:
        x, y = A[i].get("cand0_own"), B[i].get("cand0_own")
        if not x or not y:
            nocand.append(i)
            continue
        d = [k for k in OWN_KEYS if x.get(k) != y.get(k)]
        wx, wy = x.get("wl"), y.get("wl")
        if (wx is None) != (wy is None) or (wx is not None and abs(float(wx) - float(wy)) > 1e-6):
            d.append("wl")
        if d:
            bad.append((i, d, {k: x.get(k) for k in d}, {k: y.get(k) for k in d}))
        if A[i].get("cand0") != B[i].get("cand0"):
            ks = sorted(k for k in set(A[i]["cand0"] or {}) | set(B[i]["cand0"] or {})
                        if (A[i]["cand0"] or {}).get(k) != (B[i]["cand0"] or {}).get(k))
            strict.append((i, ks))
    return {"n": len(ids), "equal": len(ids) - len(bad) - len(nocand), "differ": bad, "no_cand0": nocand, "strict_differ": strict}


def gen_lines(txt):
    """gen_readout.py's lines for the admission read-out: totals, caps, flags and the admission block"""
    out, inadm = [], False
    for ln in readtxt(txt):
        if ln.startswith("per board"):
            break
        if ln.startswith("admission"):
            inadm = True
            out.append(ln)
            continue
        if inadm and ln.startswith("  "):
            out.append(ln)
            continue
        inadm = False
        if ln.startswith(("boards with a ledger", "whole list", "boards over", "rows with a backstop")):
            out.append(ln)
    return out


def cmd_report(a):
    P = jl(a.pool_done)
    dropped = collections.defaultdict(list)
    for d in P.get("dropped") or []:
        dropped[d["q"]].append(d["id"])
    V7 = {q: (jl(off), jl(on)) for q, off, on in a.v7}
    V2 = {q: (jl(off), jl(on)) for q, off, on in (a.v2 or [])}
    res = {"labels": {"rows": a.label, "v2": a.label2}, "pool": {k: P.get(k) for k in ("errors_per_arm", "imbalance_flags",
           "reruns", "dropped", "n_dropped", "void", "error_rows")}, "v7": {}, "v2": {}, "admission": {}}
    for q, (o, n) in V7.items():
        res["v7"][q] = pair(o, n, dropped[q])
        res["admission"][q] = admission_c0(o, n, res["v7"][q]["ids"])
        res["admission"][q]["kept_by"] = {
            "off": dict(collections.Counter(o["boards"][i]["kept_gen"] for i in res["v7"][q]["ids"])),
            "on": dict(collections.Counter(n["boards"][i]["kept_gen"] for i in res["v7"][q]["ids"]))}
        res["v7"][q]["judge"] = {"off": [o["judge_git"], o["bench_sha256"]], "on": [n["judge_git"], n["bench_sha256"]]}
    for q, (o, n) in V2.items():
        res["v2"][q] = pair(o, n, dropped[q])
        res["v2"][q]["judge"] = {"off": [o["judge_git"], o["bench_sha256"]], "on": [n["judge_git"], n["bench_sha256"]]}
        res["v2"][q]["rejudge_skip"] = {"off": sorted(i for i, v in o["boards"].items() if v.get("rejudge_skip")),
                                        "on": sorted(i for i, v in n["boards"].items() if v.get("rejudge_skip"))}
    p6 = res["v7"].get("pw679")
    pm = res["v7"].get("pwm36")
    W, L = len(p6["won"].get("a", [])), len(p6["lost"].get("a", []))
    Wm, Lm = len(pm["won"].get("a", [])), len(pm["lost"].get("a", []))
    net = Wm - Lm
    go = line_pass(W, L) and net >= 0
    kill = W <= L or net <= -5
    void = bool(P.get("void"))
    if void:
        own_v = "VOID (more than 5 boards dropped by the error rule)"
    elif go and kill:
        own_v = "AMBIGUOUS (W = L = 0 on PW-679: the go inequality holds only as 0 >= 0, and W <= L)"
    elif kill:
        own_v = "KILL"
    elif go:
        own_v = "GO"
    else:
        own_v = "BETWEEN"
    pooled = None
    if "pw679" in res["v2"]:
        W2, L2 = len(res["v2"]["pw679"]["won"].get("a", [])), len(res["v2"]["pw679"]["lost"].get("a", []))
        PW, PL = W2 + a.t2_prior[0], L2 + a.t2_prior[1]
        pooled = {"t2r_v2_W": W2, "t2r_v2_L": L2, "t2_W": a.t2_prior[0], "t2_L": a.t2_prior[1], "W": PW, "L": PL,
                  "W_minus_L": PW - PL, "two_sqrt": round(2.0 * math.sqrt(PW + PL), 3), "pass": line_pass(PW, PL)}
    flip = (own_v == "GO") and bool(pooled and pooled["pass"])
    res["lines"] = {"pw679_a_W": W, "pw679_a_L": L, "pw679_W_minus_L": W - L, "pw679_two_sqrt": round(2.0 * math.sqrt(W + L), 3),
                    "pw679_go_ineq": line_pass(W, L), "pwm_a_W": Wm, "pwm_a_L": Lm, "pwm_net": net, "own": own_v,
                    "pooled_v2": pooled, "band2_flips": flip}
    # ---- the md
    md = ["# T2R read-out: %s" % a.label, "",
          "T2R = T2's two arms on a newer router, with a new seed (router 9c73490, judge 839caa6, fab_floor v7; PCBR_SEED0=1 "
          "both arms; PCBR_F_BAND2=1 only on the on arm). The v2 copy (every row rejudged under L0's pack, judge 7c86795) is "
          "labelled \"%s\"." % a.label2, ""]
    md += ["## Lines (fixed before the run)", "",
           "- PW-679 (a), on vs off, v7: W %d, L %d; W - L = %d against 2 sqrt(W + L) = %.3f: %s." % (
               W, L, W - L, 2.0 * math.sqrt(W + L), "holds" if line_pass(W, L) else "does not hold"),
           "- PW-M (a), on vs off, v7: W %d, L %d; net %+d." % (Wm, Lm, net),
           "- **Own line on v7: %s** (go: PW-679 W - L >= 2 sqrt(W + L) and PW-M net >= 0; kill: PW-679 W <= L or PW-M net <= -5; "
           "between: anything else)." % own_v]
    if pooled:
        md.append("- Pooled v2 line (%s): T2R's PW-679 (a) under L0's v2 pack W %d, L %d, plus T2's W %d L %d = W %d, L %d; "
                  "W - L = %d against 2 sqrt(W + L) = %.3f: %s." % (a.label2, pooled["t2r_v2_W"], pooled["t2r_v2_L"],
                  pooled["t2_W"], pooled["t2_L"], pooled["W"], pooled["L"], pooled["W_minus_L"], pooled["two_sqrt"],
                  "PASS" if pooled["pass"] else "FAIL"))
    md += ["- **BAND2 flips: %s** (only with the own go on v7 and the pooled v2 line passing)." % ("YES" if flip else "NO"), ""]
    md += ["## Error rule", ""]
    for k, v in (P.get("errors_per_arm") or {}).items():
        md.append("- %s: error rows before the reruns %d, after %d." % (k, v["before"], v["after"]))
    md.append("- Imbalance flags (one arm >= 3 and the other lower): %s." % ("; ".join(P.get("imbalance_flags") or []) or "none"))
    md.append("- Reruns alone (at most 2 per board): %d %s." % (len(P.get("reruns") or []),
              ["%s %s %s #%s" % (x["q"], x["arm"], x["id"][:4], x["attempt"]) for x in P.get("reruns") or []]))
    md.append("- Dropped from both arms: %d %s%s." % (P.get("n_dropped", 0), ["%s %s" % (d["q"], d["id"]) for d in P.get("dropped") or []],
              " -> VOID" if void else " (VOID only above 5)"))
    for e in P.get("error_rows") or []:
        md.append("  - error row: %s %s %s attempt %s slot %s %s -> %s rc %s peak %s GB: %s" % (
            e["q"], e["arm"], e["id"], e["attempt"], e["slot"], e["start"], e["end"], e["rc"], e["peak_gb"], str(e["error"])[:200]))
    md.append("")
    if a.flags:
        F = jl(a.flags)
        md += ["## The jobs' own flags (backstop, time_cut, timeout, rc; director 11-16)", ""]
        for s in F["sets"]:
            md.append("- %s %s: %s; set-aside attempts %s." % (s["q"], s["arm"], json.dumps(s["counts"], sort_keys=True), s["set_aside"]))
        lim, cand_only = [], []
        for h in F["hits"]:
            top = [x for x in h["route_flags"] if not x[0].replace("\\", "/").startswith("cand/")]
            cf = [x for x in h["route_flags"] if x not in top]
            if h["backstop_row"] or h["timeout"] or top or h["rc"] not in (0, None) or h["crash"] or h["error"] or h["recorded"] is False:
                lim.append(h)
            elif cf:
                cand_only.append(h)
        res["flags"] = {"limit_or_error_boards": [(h["q"], h["arm"], h["id"]) for h in lim],
                        "candidate_only": [(h["q"], h["arm"], h["id"]) for h in cand_only]}
        md.append("- **Boards with a limit hit or an error on the final attempt: %d**%s" % (
            len(lim), " -> nothing is rerun for this." if not lim else " -> each rerun alone under the error rule (at most 2), then dropped from both arms if it still hits."))
        for h in lim[:40]:
            md.append("  - %s %s %s attempt %s: backstop %s, timeout %s, crash %s, rc %s, recorded %s, route flags %s, error %s" % (
                h["q"], h["arm"], h["id"], h["attempt"], h["backstop_row"], h["timeout"], h["crash"], h["rc"], h["recorded"],
                h["route_flags"][:4], (h["error"] or h["ledger_error"] or "")[:160]))
        md.append("- Flags only inside a generator candidate's route files (cand/<gen>/; the kept row clean; gen_readout's "
                  "bad count): %d %s." % (len(cand_only), [("%s %s %s" % (h["q"], h["arm"], h["id"][:4]), h["route_flags"][:2]) for h in cand_only][:20]))
        md.append("")
    md += ["## Admission (as in T2, with cands[0] equal in both arms)", ""]
    for q, ad in res["admission"].items():
        md.append("- %s: cands[0] own numbers equal in both arms on %d of %d boards%s%s; whole cands[0] (time_s out) differs on %d %s." % (
            q, ad["equal"], ad["n"], "; differ: %s" % [(x[0][:4], x[1]) for x in ad["differ"]][:20] if ad["differ"] else "",
            "; no cands[0]: %s" % ad["no_cand0"][:20] if ad["no_cand0"] else "", len(ad["strict_differ"]),
            [(x[0][:4], x[1]) for x in ad["strict_differ"]][:12]))
        md.append("  - kept by, off: %s; on: %s." % (json.dumps(ad["kept_by"]["off"], sort_keys=True), json.dumps(ad["kept_by"]["on"], sort_keys=True)))
    for s, txt in a.gen or []:
        md += ["", "gen_readout.py (dropped boards out), %s:" % s, "```"] + gen_lines(txt) + ["```"]
    md.append("")
    md += ["## On vs off per criterion (boards in both arms, dropped out)", ""]
    for tag, D in (("v7 (%s)" % a.label, res["v7"]), ("v2 (%s)" % a.label2, res["v2"])):
        for q, x in D.items():
            md.append("- %s %s, %d boards (judge off %s / on %s; one arm only: %s; no verdict: %s): %s." % (
                tag, q, len(x["ids"]), (x["judge"]["off"][0] or "?")[:7], (x["judge"]["on"][0] or "?")[:7], x["only_one_arm"][:10],
                x["no_verdict"][:10], "; ".join("%s %d -> %d (won %d, lost %d)" % (k, x["tot"][k][0], x["tot"][k][1],
                len(x["won"].get(k, [])), len(x["lost"].get(k, []))) for k in CRIT)))
            if x.get("rejudge_skip") and (x["rejudge_skip"]["off"] or x["rejudge_skip"]["on"]):
                md.append("  - rejudge skipped (crash / no orig / no opt.routes): off %s, on %s." % (x["rejudge_skip"]["off"][:10], x["rejudge_skip"]["on"][:10]))
    md.append("")
    md += ["## (a) boards that changed, v7", "", "| queue | board | on vs off | kept off | kept on | off open / vias / WL | on open / vias / WL |",
           "|---|---|---|---|---|---|---|"]
    for q, (o, n) in V7.items():
        x = res["v7"][q]
        for side, L_ in (("won", x["won"].get("a", [])), ("lost", x["lost"].get("a", []))):
            for i in L_:
                bo, bn = o["boards"][i], n["boards"][i]
                md.append("| %s | %s | %s | %s | %s | %s / %s / %s | %s / %s / %s |" % (
                    q, i[:44], side, bo["kept_gen"], bn["kept_gen"], bo["own"]["opens"], bo["own"]["vias"],
                    "%.1f" % bo["own"]["wl"] if bo["own"]["wl"] is not None else "-", bn["own"]["opens"], bn["own"]["vias"],
                    "%.1f" % bn["own"]["wl"] if bn["own"]["wl"] is not None else "-"))
    if "pw679" in V2:
        md += ["", "(a) boards that changed, v2 (%s), PW-679: won %s; lost %s." % (
            a.label2, [i[:4] for i in res["v2"]["pw679"]["won"].get("a", [])], [i[:4] for i in res["v2"]["pw679"]["lost"].get("a", [])])]
    md += ["", "## Validity, pairing, run", ""]
    for p in a.valid_txt or []:
        t = readtxt(p)
        md.append("- %s: %s" % (os.path.basename(p), t[-1] if t else "(empty)"))
        md += ["  - " + ln.strip() for ln in t if ln.startswith("== ") or "problem" in ln][:24]
    for p in a.pair_md or []:
        md += ["- %s:" % os.path.basename(p)] + ["  - " + ln for ln in readtxt(p, 8) if ln.strip() and not ln.startswith("#")]
    for p in a.credit_md or []:   # p5_credit.py on vs off as the run wrote it (a read-out aid: dropped boards still in)
        md += ["- %s (p5_credit.py, dropped boards in):" % os.path.basename(p)] + [
            "  - " + ln for ln in readtxt(p) if ln.startswith(("totals base", "baseline candidate", "kept by"))]
    if a.load_log:
        mx_l, mx_c, n_l = 0.0, 0.0, 0
        for ln in readtxt(a.load_log):
            f = ln.split()
            try:
                mx_l = max(mx_l, float(f[f.index("load") + 1]))
                mx_c = max(mx_c, float(f[f.index("cgroup") + 1]))
                n_l += 1
            except (ValueError, IndexError):
                pass
        md.append("- load.log: %d samples; max load %.1f; max cgroup %.1f GB." % (n_l, mx_l, mx_c))
        res["load"] = {"samples": n_l, "max_load": mx_l, "max_cgroup_gb": mx_c}
    if a.ledger:
        led = []
        for ln in readtxt(a.ledger):
            try:
                led.append(json.loads(ln))
            except ValueError:
                pass
        st = [e for e in led if e.get("event") == "start"]
        en = [e for e in led if e.get("event") == "end"]
        pk = sorted(((float(e.get("peak_gb") or 0), "%s %s %s #%s" % (e.get("q"), e.get("arm"), str(e.get("id"))[:4], e.get("attempt")))
                     for e in en), reverse=True)
        ws = sorted(float(e.get("wall_s") or 0) for e in en)
        md.append("- ledger: %d starts, %d ends (%s to %s); job wall median %s s, max %s s; job peak memory max %s." % (
            len(st), len(en), st[0].get("t") if st else "-", en[-1].get("t") if en else "-",
            "%.0f" % ws[len(ws) // 2] if ws else "-", "%.0f" % ws[-1] if ws else "-", ["%.2f GB %s" % x for x in pk[:3]]))
        res["ledger"] = {"starts": len(st), "ends": len(en), "peak_gb_top": pk[:10], "wall_s_max": ws[-1] if ws else None}
    if a.marker:
        md.append("- marker: %s" % " ".join(readtxt(a.marker)))
    if a.prestate:
        md += ["- prestate (%s):" % os.path.basename(a.prestate)] + ["  - " + ln for ln in readtxt(a.prestate, 5)]
    if a.notes:
        md += ["", "## Notes", ""] + readtxt(a.notes)
    if a.env_txt:
        md += ["", "## ENV.txt", "", "```"] + [ln[:400] for ln in readtxt(a.env_txt)] + ["```"]
    txt = "\n".join(md) + "\n"
    with open(a.md, "w", encoding="utf-8") as f:
        f.write(txt)
    with open(a.json, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("T2R_RO own=%s pw679_a W=%d L=%d pwm_net=%+d pooled_v2=%s band2_flips=%s dropped=%s void=%s" % (
        own_v.split(" ")[0], W, L, net, None if not pooled else "W%d_L%d_%s" % (pooled["W"], pooled["L"], "PASS" if pooled["pass"] else "FAIL"),
        "YES" if flip else "NO", P.get("n_dropped"), void))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="mode", required=True)
    v = sp.add_parser("verdicts")
    v.add_argument("--code", required=True)
    v.add_argument("--tools", required=True)
    v.add_argument("--set", required=True)
    v.add_argument("--out", required=True)
    g = sp.add_parser("flags")
    g.add_argument("--ledger", required=True)
    g.add_argument("--set", nargs=3, action="append", required=True, metavar=("Q", "ARM", "SET_DIR"))
    g.add_argument("--out", required=True)
    f = sp.add_parser("filter")
    f.add_argument("--rows", required=True)
    f.add_argument("--drop", nargs="*", default=[])
    f.add_argument("--out", required=True)
    r = sp.add_parser("report")
    r.add_argument("--pool-done", required=True)
    r.add_argument("--v7", nargs=3, action="append", required=True, metavar=("Q", "OFF_JSON", "ON_JSON"))
    r.add_argument("--v2", nargs=3, action="append", metavar=("Q", "OFF_JSON", "ON_JSON"))
    r.add_argument("--gen", nargs=2, action="append", metavar=("SET", "TXT"))
    r.add_argument("--t2-prior", nargs=2, type=int, default=[6, 1], metavar=("W", "L"))
    r.add_argument("--label", default="T2R, seed 1, fab_floor v7 full (judge 839caa6)")
    r.add_argument("--label2", default="v2, pooled line only")
    r.add_argument("--valid-txt", nargs="*")
    r.add_argument("--pair-md", nargs="*")
    r.add_argument("--credit-md", nargs="*")
    r.add_argument("--load-log")
    r.add_argument("--ledger")
    r.add_argument("--flags")
    r.add_argument("--marker")
    r.add_argument("--prestate")
    r.add_argument("--notes")
    r.add_argument("--env-txt")
    r.add_argument("--md", required=True)
    r.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.mode == "verdicts":
        return cmd_verdicts(a)
    if a.mode == "filter":
        return cmd_filter(a)
    if a.mode == "flags":
        return cmd_flags(a)
    return cmd_report(a)


if __name__ == "__main__":
    raise SystemExit(main())
