"""Compare two benchmark runs board by board (Windows vs box, or before vs after a change). Owner: G.

  python equiv_compare.py <run_root_A> <run_root_B> [--ids a,b | --queue q.json] [--out EQUIV_RESULT.md]
                          [--label-a windows] [--label-b box]

A run root holds rows.jsonl and boards/<id>/ (pipeline.py batch, run_set.py, or a pulled box set).
Per board:
  1. judge side: S0 output (sha256 of board.pcbr and human.routes without SOURCE lines) and the human
     numbers in the row (human DRC per type, human vias / WL / unconnected, connections).
  2. router output: detail.routes and opt.routes without their STAT lines (copper, OPEN records).
  3. the scored numbers (the pass rule, coordinator 11-14): completion, vias, WL (wl_mm) and the
     DRC excess per uncapped type must be identical. Other sign-off fields are listed when they differ.
DRC types a side reports >= CAP (199) times are "capped": kicad-cli's per-type limit is checked by its
DRC threads, so the reported subset (and the count, 199-203) varies between two runs on one machine.
They are listed apart and never compared (judge side included).
Causes given for a differing board: STAT backstop=1 (S3's wall backstop, C), STAT switched_at (M2's
via price uses f64::exp: glibc vs Windows libm may differ by 1 ulp, C), a time-limited stage
(seconds >= 90 % of --time-limit, OPEN ... time), else UNEXPLAINED; same copper with different
numbers is SIGNOFF DIFF. PASS = every board's scored numbers identical. Times are reported only.
"""
import argparse
import hashlib
import json
import os
import sys

JUDGE_KEYS = ("connections", "h_vias", "h_wl_mm", "h_wl_trim_mm", "h_wl_center_mm", "h_unconnected",
              "h_drc_by_type", "h_drc_route_by_type", "ref_drc_by_type", "ref_drc_route_by_type", "ref_unconnected",
              "vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "pads", "layers", "min_width_ref_mm")
SCORED = ("completion", "vias", "wl_mm")      # + excess_by_type on uncapped types
SIGN_KEYS = ("unconnected", "wl_exact_mm", "drc_by_type", "drc_route_by_type", "excess_drc", "c1_complete",
             "c2_drc_clean", "c3_vias_wl", "all4", "error")
BYTYPE = ("h_drc_by_type", "h_drc_route_by_type", "ref_drc_by_type", "ref_drc_route_by_type", "drc_by_type",
          "drc_route_by_type", "excess_by_type")
CAP = 199
S0_FILES = ("board.pcbr", "human.routes")


def split_capped(da, db):
    """(uncapped part of a, uncapped part of b, {capped type: [a, b]}) of two per-type count dicts"""
    da, db = da or {}, db or {}
    if not isinstance(da, dict) or not isinstance(db, dict):
        return da, db, {}
    cap = {k for k in set(da) | set(db) if max(da.get(k, 0) or 0, db.get(k, 0) or 0) >= CAP}
    return ({k: v for k, v in da.items() if k not in cap}, {k: v for k, v in db.items() if k not in cap},
            {k: [da.get(k, 0), db.get(k, 0)] for k in sorted(cap)})


def _t(k):
    return str(k).split(":", 1)[-1]


def cap_sets(a, b):
    """capped type names per DRC side: human board (h_), reference (ref_), routed board"""
    out = {}
    for side, key in (("h", "h_drc_by_type"), ("ref", "ref_drc_by_type"), ("routed", "drc_by_type")):
        out[side] = {_t(k): v for k, v in split_capped(a.get(key), b.get(key))[2].items()}
    return out


def side_of(key):
    return "h" if key.startswith("h_") else "ref" if key.startswith("ref_") else "routed"


def uncapped(d, names):
    return {k: v for k, v in (d or {}).items() if _t(k) not in names} if isinstance(d, dict) else d


def load_rows(root):
    rows = {}
    p = os.path.join(root, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        r = json.loads(line)
                        rows[r["id"]] = r
                    except Exception:  # noqa: BLE001
                        pass
    return rows


def fsha(path):
    """sha of a board / routes file without its SOURCE line (board.pcbr: the original's path, which
    differs between machines; routes: the FNV hash of board.pcbr, which follows from it)."""
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for line in f:
            if not line.startswith(b"SOURCE "):
                h.update(line.rstrip(b"\r\n") + b"\n")
    return h.hexdigest()[:16]


def routes_sig(path):
    """sha of a routes file without STAT lines (copper + OPEN + hand-over records), and its STATs."""
    if not os.path.exists(path):
        return None, {}
    h = hashlib.sha256()
    st = {}
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith("STAT "):
                t = line.split(None, 2)
                if len(t) == 3:
                    st[t[1]] = t[2].strip()
                continue
            if line.startswith("SOURCE "):
                continue
            h.update(line.rstrip("\r\n").encode())
            h.update(b"\n")
    return h.hexdigest()[:16], st


S5_GATE = 0.3   # pcbr opt's wall-time gates: Work::late(frac) of --time-limit, frac 0.3 .. 0.9 (opt/*.rs)


def time_limited(wd):
    """Stages whose output can depend on wall time:
    S3 (detail): seconds >= 90 % of its --time-limit, or OPEN records with reason 'time' (before
    7034e77; with STAT clock=work only S3's backstop counts, see compare);
    S5 (opt): seconds >= 30 % of its --time-limit, the earliest Work::late() gate (11-14: opt with
    --time-limit 1000 gives byte-identical routes on the PC and the box, 0571)."""
    out = []
    work_clock = False
    p = os.path.join(wd, "detail.routes")
    if os.path.exists(p):
        with open(p, encoding="ascii", errors="replace") as f:
            work_clock = any(line.startswith("STAT clock work") for line in f)
    pj = None
    try:
        with open(os.path.join(wd, "pipeline.json"), encoding="utf-8") as f:
            pj = json.load(f)
    except (OSError, ValueError):
        pass
    for ent in (pj or {}).get("log", []):
        cmd = ent.get("cmd") or []
        if len(cmd) < 2 or cmd[1] not in ("detail", "opt") or "--time-limit" not in cmd:
            continue
        lim = float(cmd[cmd.index("--time-limit") + 1])
        res = ent.get("result") or ""
        secs = None
        for kv in res.split():
            if kv.startswith("seconds="):
                try:
                    secs = float(kv.split("=", 1)[1])
                except ValueError:
                    pass
        if secs is None:
            secs = float(ent.get("s") or 0)
        if cmd[1] == "detail" and not work_clock and secs >= 0.9 * lim:
            out.append("S3 wall %.0f/%.0f s" % (secs, lim))
        elif cmd[1] == "opt" and secs >= S5_GATE * lim:
            out.append("S5 wall gates %.1f/%.0f s" % (secs, lim))
    for name in ("detail.routes", "detail_strict.routes"):
        p = os.path.join(wd, name)
        if os.path.exists(p):
            with open(p, encoding="ascii", errors="replace") as f:
                if any(line.startswith("OPEN ") and line.rstrip().endswith(" time") for line in f):
                    out.append("S3 OPEN time")
    return out


def neq(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) > 1e-9
        except (TypeError, ValueError):
            return a != b
    return a != b


def compare(ra, rb, ids, la, lb):
    A, B = load_rows(ra), load_rows(rb)
    res = []
    for bid in ids:
        a, b = A.get(bid), B.get(bid)
        e = {"id": bid, "judge": [], "routes": None, "scored": [], "sign": [], "cause": [], "capped": {},
             "verdict": None, "t": ((a or {}).get("time_s"), (b or {}).get("time_s"))}
        if a is None or b is None:
            e["verdict"] = "MISSING (%s)" % ", ".join(x for x, r in ((la, a), (lb, b)) if r is None)
            res.append(e)
            continue
        caps = cap_sets(a, b)
        e["capped"] = {"%s %s" % (s, t): v for s, d in caps.items() for t, v in d.items()}
        wa, wb = os.path.join(ra, "boards", bid), os.path.join(rb, "boards", bid)
        for fn in S0_FILES:
            ha, hb = fsha(os.path.join(wa, fn)), fsha(os.path.join(wb, fn))
            if ha and hb and ha != hb:
                e["judge"].append("%s sha %s / %s" % (fn, ha, hb))
            elif not (ha and hb):
                e["judge"].append("%s missing (%s / %s)" % (fn, ha, hb))
        for k in JUDGE_KEYS:
            va, vb = a.get(k), b.get(k)
            if k in BYTYPE:
                va, vb = uncapped(va, caps[side_of(k)]), uncapped(vb, caps[side_of(k)])
            if neq(va, vb):
                e["judge"].append("%s: %s / %s" % (k, json.dumps(va), json.dumps(vb)))
        same_routes = True
        stats = {}
        for fn in ("detail.routes", "opt.routes"):
            sa, sta = routes_sig(os.path.join(wa, fn))
            sb, stb = routes_sig(os.path.join(wb, fn))
            if fn == "detail.routes":
                stats = (sta, stb)
            if sa != sb:
                same_routes = False
                e.setdefault("routes_diff", []).append(fn)
        e["routes"] = "identical" if same_routes else "differ (%s)" % ", ".join(e["routes_diff"])
        for k in SCORED:
            if neq(a.get(k), b.get(k)):
                e["scored"].append("%s: %s / %s" % (k, json.dumps(a.get(k)), json.dumps(b.get(k))))
        xa, xb = uncapped(a.get("excess_by_type"), caps["routed"]), uncapped(b.get("excess_by_type"), caps["routed"])
        if neq(xa, xb):
            e["scored"].append("excess_by_type (uncapped): %s / %s" % (json.dumps(xa), json.dumps(xb)))
        for k in SIGN_KEYS:
            va, vb = a.get(k), b.get(k)
            if k in BYTYPE:
                va, vb = uncapped(va, caps["routed"]), uncapped(vb, caps["routed"])
            if neq(va, vb):
                e["sign"].append("%s: %s / %s" % (k, json.dumps(va), json.dumps(vb)))
        if not same_routes:
            sta, stb = stats if stats else ({}, {})
            for lab, st in ((la, sta), (lb, stb)):
                if "backstop=1" in " ".join("%s=%s" % kv for kv in st.items()) or st.get("backstop") == "1":
                    e["cause"].append("%s: S3 backstop=1" % lab)
            if "switched_at" in sta or "switched_at" in stb:
                e["cause"].append("M2 (switched_at): f64::exp via price, libm 1-ulp")
            e["cause"] += ["%s: %s" % (la, x) for x in time_limited(wa)] + ["%s: %s" % (lb, x) for x in time_limited(wb)]
        if e["judge"]:
            e["verdict"] = "JUDGE DIFF"
        elif not e["scored"]:
            e["verdict"] = "identical" if same_routes else "same scores, routes differ"
        elif same_routes:
            e["verdict"] = "SIGNOFF DIFF"
        else:
            e["verdict"] = "DIFF (%s)" % ("; ".join(e["cause"]) if e["cause"] else "UNEXPLAINED")
        res.append(e)
    return res


def code_parts(root):
    """Distinct python-code hashes of a run's rows: box rows carry `code_parts` (run_set), PC batch rows
    `code_dir` (router/py of codecopy's frozen copy; CODE.json two levels up has `parts`)."""
    seen = []
    for r in load_rows(root).values():
        p = r.get("code_parts")
        if p is None and r.get("code_dir"):
            cj = os.path.join(os.path.dirname(os.path.dirname(r["code_dir"])), "CODE.json")
            try:
                with open(cj, encoding="utf-8") as f:
                    p = json.load(f).get("parts")
            except (OSError, ValueError):
                p = None
        if p is not None and p not in seen:
            seen.append(p)
    return seen


def report(res, la, lb, ra, rb):
    L = ["# Run comparison: %s vs %s" % (la, lb), "",
         "%s: `%s`  " % (la, ra), "%s: `%s`" % (lb, rb), ""]
    pa, pb = code_parts(ra), code_parts(rb)
    if pa or pb:
        if len(pa) == 1 and pa == pb:
            L.append("Python code: the same on both sides (%s)." % ", ".join("%s %s" % (k, v[:8]) for k, v in sorted(pa[0].items())))
        else:
            diff = sorted({k for x in pa + pb for k in x if len({json.dumps(y.get(k)) for y in pa + pb}) > 1})
            L.append("Python code: DIFFERS (%s: %d versions, %s: %d; parts that differ: %s)." % (
                la, len(pa), lb, len(pb), ", ".join(diff) or "none recorded on one side"))
        L.append("")
    n = len(res)
    cnt = {}
    for e in res:
        cnt[e["verdict"]] = cnt.get(e["verdict"], 0) + 1
    bad = sum(v for k, v in cnt.items() if k not in ("identical", "same scores, routes differ"))
    ta = sum(float(e["t"][0] or 0) for e in res)
    tb = sum(float(e["t"][1] or 0) for e in res)
    L.append("**%s**: %d boards; %s. Board time sum %s %.0f s, %s %.0f s." % (
        "PASS" if bad == 0 else "FAIL", n, ", ".join("%s %d" % kv for kv in sorted(cnt.items())), la, ta, lb, tb))
    L.append("")
    L.append("| board | verdict | routes | scored differences (%s / %s) | other sign-off differences | capped types, not compared (%s / %s) | time s %s / %s | judge differences |"
             % (la, lb, la, lb, la, lb))
    L.append("|---|---|---|---|---|---|---|---|")
    for e in res:
        L.append("| %s | %s | %s | %s | %s | %s | %s / %s | %s |" % (
            e["id"], e["verdict"], e["routes"] or "", "; ".join(e["scored"])[:500].replace("|", "/"),
            "; ".join(e["sign"])[:400].replace("|", "/"),
            ", ".join("%s %s/%s" % (k, v[0], v[1]) for k, v in e["capped"].items()) or "-",
            e["t"][0], e["t"][1], "; ".join(e["judge"])[:400].replace("|", "/")))
    return "\n".join(L) + "\n", bad == 0


def main(argv):
    ap = argparse.ArgumentParser(prog="equiv_compare.py")
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--ids")
    ap.add_argument("--queue")
    ap.add_argument("--out")
    ap.add_argument("--label-a", default="A")
    ap.add_argument("--label-b", default="B")
    a = ap.parse_args(argv)
    if a.ids:
        ids = a.ids.split(",")
    elif a.queue:
        with open(a.queue, encoding="utf-8") as f:
            ids = [b["id"] for b in json.load(f)]
    else:
        ids = sorted(set(load_rows(a.a)) | set(load_rows(a.b)))
    res = compare(a.a, a.b, ids, a.label_a, a.label_b)
    md, ok = report(res, a.label_a, a.label_b, a.a, a.b)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(md)
    print(md)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
