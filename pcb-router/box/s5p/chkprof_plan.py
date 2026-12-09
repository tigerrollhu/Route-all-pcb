"""chkprof_plan.py (s5prof builder, 11-16): profile P's plan rule, design/S5_ROUTE_A_FABLE.md 3.5 (PV1-PV5) and 3.6
(the plan rule), fixed before P runs. Label: "S5 profile: diagnostic; not a gate row".

  python3 -I chkprof_plan.py reduce --p <P.json> --out <dir>       P's files -> <dir>/REDUCED.json
  python3 -I chkprof_plan.py plan --in <REDUCED.json> --out <dir>  -> <dir>/PLAN.json, <dir>/PLAN.md, the S5F_PLAN line
  python3 -I chkprof_plan.py all --p <P.json> --out <dir>          both

reduce (P.json from s5p_run.py; each profiled job names its profile JSON, chkprof/1, written by the `chkprof` exe):
  Timer: an interval's seconds = (t - r x cost_ticks) / hz, where t is its raw ticks, r the timer reads it holds (its
    own end read and every read inside it) and cost_ticks the median cost of one read (10^6 reads at the start).
  W, a cell's S5 wall: the profiled run's STAT seconds (the wall U1 reports and r is taken from; S5_ROUTE_A_FABLE 2.1).
  rep, loc: E4's time of every call of that class (seg + via) / W.
  far, clear, poly, rule: from the sampled calls of class `new`, scaled to all `new` calls by time: x (E2 seconds of
    all `new` calls) / (E2 seconds of the sampled `new` calls). (The scale by count, `new` calls / sampled `new`
    calls, is reported beside it with the plan it gives; the rule reads the time scale.)
    far   = the routed loop's time on `far` candidates + rquery's time x the share of bucket entries whose box misses
            the query box (taken per call, rq_miss)
    clear = the distance tests on `clear` pairs in the static loop and the routed loop (tests inside `far`
            candidates and nested mask_exempt tests left out: they are in `far` or in no class)
    poly  = the distance tests on pairs with a shape of more than 64 vertices (65+), `clear` pairs left out, same loops
    rule  = rule lookups on all but `far` candidates; an interval that holds an exact region test is left out whole
            (counted as `region`)
  w: the plain run's STAT seconds_work / its --time-limit. Only B-X and B-M enter the rule.
  PV facts: PV1 `same` and STAT backstop of plain B-I, profiled B-I and the four profiled breadth cells; PV2 per H15
    cell the sampled calls' phases / their time and their mean time / the others' mean (both after the timer cost);
    PV3 profiled / plain STAT seconds on B-I, seconds_work on B-X and B-M; PV4 profiled B-I's E3 units by call type
    (static + routed candidates + vertex units + region units); PV5 plain B-X's and B-M's STAT backstop.
plan (3.5, 3.6):
  PV1 every listed run `same` with backstop 0; PV2 |phases - 1| <= 0.05 and |mean - 1| <= 0.10 on B-I, B-X, B-M;
  PV3 B-I wall ratio <= 1.15, B-X and B-M work ratio >= 0.87; PV4 seg = 5,535,165,922 and via = 4,744,388,296 (U1,
  U.md line 707: the one place a U1 number appears); PV5 plain B-X and B-M backstop 1. A failed line: `S5F_PLAN VOID
  <lines>`, PLAN.json without `parts`, exit 1. PV3 failed: rerun P at one call in 256 (s5p.sh P256), as written.
  The rule: shares rounded to 4 places first, then exact (fractions). Gains R 0.8 (far + clear), G 0.8 poly, K 0.8 rule,
  M 0.9 rep, L 0.9 loc; the memo is M + L when L's gain is >= 0.03 on B-X or on B-M, else M. need = 1 - w / 1.125 +
  0.10. Loop: GO when the summed gains meet the need (>=) on both cells; else the cell with the larger shortfall (B-X
  on a tie) takes the candidate with the largest gain on it (gains within 0.01 of the largest are equal; then the order
  R, G, K, memo); a gain under 0.03, or no candidate left: STOP.
  Lines: `S5F_PLAN GO parts=<R,G,K,M,L order>`, `S5F_PLAN STOP parts=<set> gain_BX=x need_BX=x gain_BM=x need_BM=x`
  (3 places, half up), `S5F_PLAN VOID <line>`. GO and STOP exit 0.
"""
import argparse
import hashlib
import json
import os
import sys
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from fractions import Fraction

LABEL = "S5 profile: diagnostic; not a gate row"
U1_UNITS_SEG = 5535165922  # PV4 only (U.md line 707)
U1_UNITS_VIA = 4744388296  # PV4 only (U.md line 707)
U1_BI_WALL_S = 587.1  # reported beside plain B-I's wall only
H15_CELLS = ("BI", "BX", "BM")
BREADTH = ("H17", "H37", "H06", "H13")
RULE_CELLS = ("BX", "BM")
CLASSES = ("rep", "loc", "new")
TYPES = ("seg", "via")
PHASES = ("pre", "squery", "sloop", "rquery", "rloop", "post")
SHARES = ("rep", "loc", "far", "clear", "poly", "rule")
ORDER = ("R", "G", "K", "memo")


def jl(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fnum(x):
    try:
        return float(str(x).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def g(d, *ks):
    """d[k0][k1]... or {} when a key is missing."""
    for k in ks:
        if not isinstance(d, dict) or k not in d:
            return {}
        d = d[k]
    return d


# ------------------------------------------------------------------ reduce

class Cell:
    """One profile JSON (chkprof/1) and its run's STAT seconds."""

    def __init__(self, prof, wall_s):
        self.p = prof
        tm = prof.get("timer") or {}
        self.c = float(tm.get("cost_ticks") or 0.0)
        self.hz = float(tm.get("hz") or 0.0)
        self.W = wall_s

    def sec(self, d):
        if not d or not self.hz:
            return 0.0
        return (float(d.get("t", 0)) - float(d.get("r", 0)) * self.c) / self.hz

    def sec_nc(self, d):
        """non-clear part of a tests entry"""
        if not d or not self.hz:
            return 0.0
        return ((float(d.get("t", 0)) - float(d.get("ct", 0))) - (float(d.get("r", 0)) - float(d.get("cr", 0))) * self.c) / self.hz

    def sec_c(self, d):
        """clear part of a tests entry"""
        if not d or not self.hz:
            return 0.0
        return (float(d.get("ct", 0)) - float(d.get("cr", 0)) * self.c) / self.hz

    def shares(self):
        p, W = self.p, self.W
        out = {"rep": 0.0, "loc": 0.0}
        for cl in ("rep", "loc"):
            out[cl] = sum(self.sec(g(p, "class", cl, t)) for t in TYPES) / W if W else 0.0
        e2_new = sum(self.sec(g(p, "class", "new", t)) for t in TYPES)
        n_new = sum(int(g(p, "class", "new", t).get("n", 0) or 0) for t in TYPES)
        s_new = sum(self.sec(g(p, "sampled", "new", t, "call")) for t in TYPES)
        ns_new = sum(int(g(p, "sampled", "new", t).get("n", 0) or 0) for t in TYPES)
        far = clear = poly = rule = 0.0
        for t in TYPES:
            s = g(p, "sampled", "new", t)
            far += self.sec(g(s, "rloop", "far")) + self.sec(g(s, "rq_miss"))
            for ctx in ("static", "routed"):
                for pair, d in (g(s, "tests", ctx) or {}).items():
                    clear += self.sec_c(d)
                    if pair.endswith(":65+"):
                        poly += self.sec_nc(d)
            rule += self.sec(g(s, "rule"))
        raw = {"far": far, "clear": clear, "poly": poly, "rule": rule}
        scale_t = (e2_new / s_new) if s_new > 0 else 0.0
        scale_n = (n_new / ns_new) if ns_new > 0 else 0.0
        by_t, by_n = dict(out), dict(out)
        for k, v in raw.items():
            by_t[k] = v * scale_t / W if W else 0.0
            by_n[k] = v * scale_n / W if W else 0.0
        return by_t, by_n, {"e2_new_s": e2_new, "n_new": n_new, "sampled_new_s": s_new, "n_sampled_new": ns_new,
                            "scale_time": scale_t, "scale_count": scale_n, "sampled_new_class_s": raw}

    def checker_s(self):
        return sum(self.sec(g(self.p, "calls", t)) for t in TYPES)

    def pv2(self):
        p = self.p
        ph = call = 0.0
        n_s = 0
        for cl in CLASSES:
            for t in TYPES:
                s = g(p, "sampled", cl, t)
                call += self.sec(g(s, "call"))
                ph += sum(self.sec(g(s, "phase", x)) for x in PHASES)
                n_s += int(s.get("n", 0) or 0)
        n_all = sum(int(g(p, "calls", t).get("n", 0) or 0) for t in TYPES)
        all_s = self.checker_s()
        mean_s = call / n_s if n_s else None
        mean_o = (all_s - call) / (n_all - n_s) if n_all > n_s else None
        per_type = {}
        for t in TYPES:
            ns = sum(int(g(p, "sampled", cl, t).get("n", 0) or 0) for cl in CLASSES)
            cs = sum(self.sec(g(p, "sampled", cl, t, "call")) for cl in CLASSES)
            na = int(g(p, "calls", t).get("n", 0) or 0)
            alls = self.sec(g(p, "calls", t))
            per_type[t] = {"sampled": ns, "mean_ratio": ((cs / ns) / ((alls - cs) / (na - ns))) if ns and na > ns and alls > cs else None}
        return {"phase_ratio": (ph / call) if call else None,
                "mean_ratio": (mean_s / mean_o) if (mean_s is not None and mean_o) else None,
                "sampled_calls": n_s, "calls": n_all, "per_type_reported": per_type}

    def units(self, t):
        u = g(self.p, "units", t)
        return sum(int(u.get(k, 0) or 0) for k in ("static", "routed", "vertex", "region"))


def bs(st):
    v = (st or {}).get("backstop")
    return None if v is None else str(v).strip()


def reduce_(pj_path, outdir):
    P = jl(pj_path)
    base = os.path.dirname(os.path.abspath(pj_path))
    cells = P.get("cells") or {}
    probs = list(P.get("problems") or [])
    red = {"schema": "s5p_reduced/1", "label": LABEL, "inputs": {"P": os.path.abspath(pj_path), "P_sha256": sha(pj_path), "prof": {}},
           "sample_every": P.get("sample_every"), "problems": probs, "cells": {}, "rule_cells": {}, "pv": {}, "report": {}}
    loaded = {}
    for k, c in cells.items():
        pr = (c or {}).get("prof") or {}
        pjf = pr.get("prof_json")
        if not pjf:
            continue
        path = pjf if os.path.isabs(pjf) else os.path.join(base, pjf)
        if not os.path.exists(path):
            probs.append("%s: no profile JSON %s" % (k, path))
            continue
        prof = jl(path)
        if prof.get("schema") != "chkprof/1":
            probs.append("%s: profile JSON schema %r" % (k, prof.get("schema")))
        W = fnum(g(pr, "stat").get("seconds"))
        if not W:
            probs.append("%s: profiled run has no STAT seconds" % k)
            W = 0.0
        red["inputs"]["prof"][k] = {"path": path, "sha256": sha(path)}
        loaded[k] = Cell(prof, W)
    for k, cell in loaded.items():
        by_t, by_n, sc = cell.shares()
        chk = cell.checker_s()
        red["cells"][k] = {"wall_s": cell.W, "checker_s": chk, "outside_s": cell.W - chk, "shares": by_t,
                           "shares_count_scaled": by_n, "scale": sc, "pv2": cell.pv2(),
                           "units": {t: g(cell.p, "units", t) for t in TYPES},
                           "calls": {t: g(cell.p, "calls", t).get("n") for t in TYPES},
                           "class_calls": {cl: {t: g(cell.p, "class", cl, t).get("n") for t in TYPES} for cl in CLASSES},
                           "new_seen": g(cell.p, "class", "new_seen"), "loc_fp_mismatch": g(cell.p, "class").get("loc_fp_mismatch"),
                           "timer": cell.p.get("timer"), "s5": cell.p.get("s5"), "cell": cell.p.get("cell")}
        red["report"][k] = {"outside_s": cell.W - chk, "checker_s": chk}
    for k in RULE_CELLS:
        c = cells.get(k) or {}
        tl = fnum(c.get("time_limit"))
        wk = fnum(g(c, "plain", "stat").get("seconds_work"))
        if k not in loaded or tl is None or wk is None or not tl:
            probs.append("%s: no profile, --time-limit or plain seconds_work" % k)
            continue
        red["rule_cells"][k] = {"w": wk / tl, "shares": red["cells"][k]["shares"],
                                "shares_count_scaled": red["cells"][k]["shares_count_scaled"]}
    pv1 = {}
    for name, cell, role in [("BI_plain", "BI", "plain"), ("BI_prof", "BI", "prof")] + [("%s_prof" % b, b, "prof") for b in BREADTH]:
        j = g(cells, cell, role)
        if j:
            pv1[name] = {"same": j.get("same"), "backstop": bs(j.get("stat"))}
    pv2 = {k: {x: red["cells"][k]["pv2"][x] for x in ("phase_ratio", "mean_ratio")} for k in H15_CELLS if k in red["cells"]}

    def ratio(cell, key):
        a, b = fnum(g(cells, cell, "prof", "stat").get(key)), fnum(g(cells, cell, "plain", "stat").get(key))
        return (a / b) if (a is not None and b) else None

    pv3 = {"BI_wall_ratio": ratio("BI", "seconds"), "BX_work_ratio": ratio("BX", "seconds_work"), "BM_work_ratio": ratio("BM", "seconds_work")}
    pv4 = {t: loaded["BI"].units(t) for t in TYPES} if "BI" in loaded else {}
    pv5 = {"BX_plain_backstop": bs(g(cells, "BX", "plain", "stat")), "BM_plain_backstop": bs(g(cells, "BM", "plain", "stat"))}
    red["pv"] = {"PV1": pv1, "PV2": pv2, "PV3": pv3, "PV4": pv4, "PV5": pv5}
    red["report"]["BI_plain_wall_s"] = fnum(g(cells, "BI", "plain", "stat").get("seconds"))
    red["report"]["U1_BI_wall_s"] = U1_BI_WALL_S
    red["report"]["breadth_units_reported"] = {b: {t: loaded[b].units(t) for t in TYPES} for b in BREADTH if b in loaded}
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "REDUCED.json"), "w", encoding="utf-8") as f:
        json.dump(red, f, indent=1)
    return red


# ------------------------------------------------------------------ plan

def pv_lines(pv):
    """[(line, ok, why)] for PV1..PV5."""
    out = []
    p1 = pv.get("PV1") or {}
    need1 = ["BI_plain", "BI_prof"] + ["%s_prof" % b for b in BREADTH]
    bad1 = [k for k in need1 if not (isinstance(p1.get(k), dict) and p1[k].get("same") is True and str(p1[k].get("backstop")).strip() in ("0", "0.0"))]
    out.append(("PV1", not bad1, "not same or backstop != 0 (or missing): %s" % ", ".join(bad1) if bad1 else "all same, backstop 0"))
    p2 = pv.get("PV2") or {}
    bad2 = []
    for k in H15_CELLS:
        d = p2.get(k) or {}
        ph, mn = d.get("phase_ratio"), d.get("mean_ratio")
        if ph is None or mn is None or abs(ph - 1.0) > 0.05 or abs(mn - 1.0) > 0.10:
            bad2.append("%s phases %s mean %s" % (k, ph, mn))
    out.append(("PV2", not bad2, "; ".join(bad2) if bad2 else "phases within 5 %, means within 10 %"))
    p3 = pv.get("PV3") or {}
    wr, bx, bm = p3.get("BI_wall_ratio"), p3.get("BX_work_ratio"), p3.get("BM_work_ratio")
    ok3 = wr is not None and bx is not None and bm is not None and wr <= 1.15 and bx >= 0.87 and bm >= 0.87
    out.append(("PV3", ok3, "B-I wall ratio %s (<= 1.15), B-X work ratio %s, B-M %s (>= 0.87)" % (wr, bx, bm)))
    p4 = pv.get("PV4") or {}
    ok4 = p4.get("seg") == U1_UNITS_SEG and p4.get("via") == U1_UNITS_VIA
    out.append(("PV4", ok4, "B-I units seg %s via %s (U1: %d / %d)" % (p4.get("seg"), p4.get("via"), U1_UNITS_SEG, U1_UNITS_VIA)))
    p5 = pv.get("PV5") or {}
    ok5 = str(p5.get("BX_plain_backstop")).strip() == "1" and str(p5.get("BM_plain_backstop")).strip() == "1"
    out.append(("PV5", ok5, "plain B-X backstop %s, B-M %s (U1: 1, 1)" % (p5.get("BX_plain_backstop"), p5.get("BM_plain_backstop"))))
    return out


def q4(x):
    return Fraction(Decimal(repr(float(x))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN))


def fx(x):
    return Fraction(Decimal(repr(float(x))))


def d3(fr):
    return str((Decimal(fr.numerator) / Decimal(fr.denominator)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def d4(fr):
    return str((Decimal(fr.numerator) / Decimal(fr.denominator)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def rule(rc):
    """3.6 on {cell: {"w", "shares"}} -> (verdict, parts, table)."""
    sh = {k: {s: q4((rc[k].get("shares") or {}).get(s, 0.0) or 0.0) for s in SHARES} for k in RULE_CELLS}
    need = {k: 1 - fx(rc[k]["w"]) / Fraction(9, 8) + Fraction(1, 10) for k in RULE_CELLS}
    f8, f9 = Fraction(8, 10), Fraction(9, 10)
    gain = {k: {"R": f8 * (sh[k]["far"] + sh[k]["clear"]), "G": f8 * sh[k]["poly"], "K": f8 * sh[k]["rule"],
                "M": f9 * sh[k]["rep"], "L": f9 * sh[k]["loc"]} for k in RULE_CELLS}
    with_l = any(gain[k]["L"] >= Fraction(3, 100) for k in RULE_CELLS)
    for k in RULE_CELLS:
        gain[k]["memo"] = gain[k]["M"] + (gain[k]["L"] if with_l else 0)
    taken, steps = [], []
    total = {k: Fraction(0) for k in RULE_CELLS}
    while True:
        if all(total[k] >= need[k] for k in RULE_CELLS):
            verdict = "GO"
            break
        short = {k: need[k] - total[k] for k in RULE_CELLS}
        lead = "BX" if short["BX"] >= short["BM"] else "BM"
        left = [c for c in ORDER if c not in taken]
        if not left:
            verdict = "STOP"
            steps.append({"lead": lead, "short": d4(short[lead]), "pick": None, "why": "no candidate left"})
            break
        best = max(gain[lead][c] for c in left)
        pick = next(c for c in left if gain[lead][c] >= best - Fraction(1, 100))
        if gain[lead][pick] < Fraction(3, 100):
            verdict = "STOP"
            steps.append({"lead": lead, "short": d4(short[lead]), "pick": pick, "gain": d4(gain[lead][pick]), "why": "gain under 0.03"})
            break
        taken.append(pick)
        for k in RULE_CELLS:
            total[k] += gain[k][pick]
        steps.append({"lead": lead, "short": d4(short[lead]), "pick": pick, "gain": d4(gain[lead][pick]),
                      "sum": {k: d4(total[k]) for k in RULE_CELLS}})
    parts = []
    for c in ("R", "G", "K"):
        if c in taken:
            parts.append(c)
    if "memo" in taken:
        parts += ["M", "L"] if with_l else ["M"]
    if verdict == "GO":
        line = "S5F_PLAN GO parts=%s" % ",".join(parts)
    else:
        line = "S5F_PLAN STOP parts=%s gain_BX=%s need_BX=%s gain_BM=%s need_BM=%s" % (
            ",".join(parts), d3(total["BX"]), d3(need["BX"]), d3(total["BM"]), d3(need["BM"]))
    table = {"shares_rounded": {k: {s: d4(v) for s, v in sh[k].items()} for k in RULE_CELLS},
             "w": {k: rc[k]["w"] for k in RULE_CELLS}, "need": {k: d4(need[k]) for k in RULE_CELLS},
             "gains": {k: {c: d4(v) for c, v in gain[k].items()} for k in RULE_CELLS}, "memo_with_L": with_l,
             "steps": steps, "taken": taken, "sum": {k: d4(total[k]) for k in RULE_CELLS}}
    return verdict, parts, line, table


def plan(red, outdir, red_path=None):
    os.makedirs(outdir, exist_ok=True)
    pvs = pv_lines(red.get("pv") or {})
    if red.get("problems"):
        pvs.append(("input", False, "; ".join(red["problems"])))
    failed = [x for x, ok, _ in pvs if not ok]
    res = {"schema": "s5p_plan/1", "label": LABEL, "reduced": red_path, "pv": [{"line": x, "ok": ok, "why": w} for x, ok, w in pvs]}
    md = ["# Profile P: the plan rule (%s)" % LABEL, ""]
    rc = red.get("rule_cells") or {}
    if failed:
        line = "S5F_PLAN VOID %s" % ",".join(failed)
        res.update(verdict="VOID", line=line)
    elif not all(k in rc for k in RULE_CELLS):
        line = "S5F_PLAN VOID input"
        failed = ["input"]
        res.update(verdict="VOID", line=line, why="no rule input for %s" % ", ".join(k for k in RULE_CELLS if k not in rc))
    else:
        verdict, parts, line, table = rule(rc)
        res.update(verdict=verdict, line=line, parts=parts, table=table)
        if all("shares_count_scaled" in rc[k] for k in RULE_CELLS):
            alt = {k: {"w": rc[k]["w"], "shares": rc[k]["shares_count_scaled"]} for k in RULE_CELLS}
            res["count_scaled_reported"] = {"line": rule(alt)[2], "note": "reported only: the rule reads the time-scaled shares"}
    md += ["    " + line, ""]
    md += ["## Validity lines (3.5)", "", "| line | ok | facts |", "|---|---|---|"]
    md += ["| %s | %s | %s |" % (x, "yes" if ok else "NO", w) for x, ok, w in pvs] + [""]
    if "table" in res:
        t = res["table"]
        md += ["## The rule's table (3.6)", "", "| cell | w | need | " + " | ".join(SHARES) + " | R | G | K | M | L | memo |",
               "|---" * (3 + len(SHARES) + 6) + "|"]
        for k in RULE_CELLS:
            md.append("| %s | %.4f | %s | %s | %s |" % (k, t["w"][k], t["need"][k], " | ".join(t["shares_rounded"][k][s] for s in SHARES),
                                                       " | ".join(t["gains"][k][c] for c in ("R", "G", "K", "M", "L", "memo"))))
        md += ["", "Memo = M + L: %s (L's gain >= 0.03 on B-X or on B-M)." % ("yes" if t["memo_with_L"] else "no"), "",
               "| step | leading cell | its shortfall | pick | gain there | sums after (B-X / B-M) |", "|---|---|---|---|---|---|"]
        for i, s in enumerate(t["steps"], 1):
            md.append("| %d | %s | %s | %s | %s | %s |" % (i, s["lead"], s["short"], s.get("pick"), s.get("gain", "-"),
                                                          " / ".join((s.get("sum") or {}).get(k, "-") for k in RULE_CELLS) if s.get("sum") else s.get("why", "")))
        md.append("")
        if "count_scaled_reported" in res:
            md += ["Reported only: the same rule on shares scaled by count instead of time gives `%s`." % res["count_scaled_reported"]["line"], ""]
    rep = red.get("report") or {}
    md += ["## Reported beside it", "", "- Plain B-I's wall: %s s (U1: %s s)." % (rep.get("BI_plain_wall_s"), rep.get("U1_BI_wall_s"))]
    for k, c in sorted((red.get("cells") or {}).items()):
        md.append("- %s: S5 wall %.2f s, inside the two wrappers %.2f s, outside %.2f s." % (k, c.get("wall_s") or 0, c.get("checker_s") or 0, c.get("outside_s") or 0))
    md.append("")
    cells = red.get("cells") or {}
    if cells:
        md += ["## Shares by cell (profiled runs; the breadth cells take no part in the rule)", "",
               "| cell | " + " | ".join(SHARES) + " | calls seg / via | rep / loc / new (seg) | rep / loc / new (via) |", "|---" * (len(SHARES) + 4) + "|"]
        for k in list(H15_CELLS) + list(BREADTH):
            if k not in cells:
                continue
            c = cells[k]
            cc = c.get("class_calls") or {}
            md.append("| %s | %s | %s / %s | %s | %s |" % (
                k, " | ".join("%.4f" % (c["shares"].get(s) or 0) for s in SHARES), (c.get("calls") or {}).get("seg"), (c.get("calls") or {}).get("via"),
                " / ".join(str((cc.get(cl) or {}).get("seg")) for cl in CLASSES), " / ".join(str((cc.get(cl) or {}).get("via")) for cl in CLASSES)))
        md.append("")
    if rep.get("breadth_units_reported"):
        md += ["Breadth cells' E3 units (reported): " + "; ".join("%s seg %s via %s" % (b, u.get("seg"), u.get("via")) for b, u in rep["breadth_units_reported"].items()), ""]
    with open(os.path.join(outdir, "PLAN.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(outdir, "PLAN.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[2:]))
    print(line)
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("reduce")
    a.add_argument("--p", required=True)
    a.add_argument("--out", required=True)
    b = sub.add_parser("plan")
    b.add_argument("--in", dest="inp", required=True)
    b.add_argument("--out", required=True)
    c = sub.add_parser("all")
    c.add_argument("--p", required=True)
    c.add_argument("--out", required=True)
    x = ap.parse_args()
    if x.cmd == "reduce":
        red = reduce_(x.p, x.out)
        print("reduced: %s problems" % len(red["problems"]))
        return 0
    if x.cmd == "plan":
        return plan(jl(x.inp), x.out, os.path.abspath(x.inp))
    red = reduce_(x.p, x.out)
    return plan(red, x.out, os.path.join(os.path.abspath(x.out), "REDUCED.json"))


if __name__ == "__main__":
    sys.exit(main())
