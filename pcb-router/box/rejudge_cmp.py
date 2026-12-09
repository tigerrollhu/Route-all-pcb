"""Judge noise floor read-out (owner: G; coordinator 11-15): two fresh rejudges (box/rejudge_l0.py) of one finished set,
against each other and against the set's own stored judge rows.

  python3 rejudge_cmp.py <set dir> <rejudge 1 dir> <rejudge 2 dir> --code <code dir> --label X --out <dir>

Per board, three judgements of the same stored copper: L0 (the set's own row), R1, R2. Verdicts by the judge's
bench.evaluate_row (as tools/l0_table.py: (a) = all4 and no backstop / crash row; (b) = (a) and vias < human and
WL < human, strictly; c1 / c2 / c3 / c5). Compared, R1 vs R2 (the noise floor) and each against L0:
  - verdict flips: (a), (b), c1, c2, c3, c5, with the check that moved and its numbers;
  - DRC: drc_by_type, excess_by_type, fab_floor_by_type, unconnected (DRC) and out_stats unconnected (pcbnew), the human
    ref's drc_by_type, vias, wl_exact_mm;
  - FILL, exactly: out.kicad_pcb's filled_polygon records per zone (the zone fill of the sign-off's apply; zone = its
    masked text without fill): identical, else the kind of difference (record order only; record / vertex counts; or
    coordinates, with the max offset and whether it is within 2 nm);
  - the rest of out.kicad_pcb as a set: its top-level items (tracks, vias, zones without fill, footprints, ...) with
    uuid / tstamp values masked, compared as a multiset (KiCad writes the tracks in a different order on each sign-off);
    identical, or the counts of items on one side only with one example each.
A board with no row or a failed rejudge on a side is listed (missing), never counted as agreeing.
Writes <out>/RJCMP_<label>.json and .md.
"""
import argparse
import json
import os
import re
import sys

XY = re.compile(rb"\(xy ([-0-9.eE]+) ([-0-9.eE]+)\)")
LAYER = re.compile(rb'\(layer "?([^")\s]+)"?')
MASK = re.compile(rb'\((uuid|tstamp) "?[^")\s]*"?\)')
FILLBLK = re.compile(rb'\(filled_polygon\s*\(layer "([^"]*)"\)\s*(?:\(island\)\s*)?\(pts\s*((?:\(xy [-0-9.eE]+ [-0-9.eE]+\)\s*)*)\)\s*\)')
TOK = re.compile(rb'[()"\\]')
TOL_MM = 2e-6


def rows(d):
    out = {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    out[r["id"]] = r
    return out


def bs(r):
    s = set(r.get("backstop") or [])
    if r.get("s3_backstop"):
        s.add("S3")
    if r.get("s5_backstop"):
        s.add("S5")
    return sorted(s)


def verdict(B, r, wd):
    if not r or r.get("rejudge_skip"):
        return None
    e = B.evaluate_row(r, human=B.human_stats(wd) or {})
    a = bool(e["all4"]) and not bs(r) and not r.get("crash")
    v, vh, w, wh = r.get("vias"), e.get("vias_ref"), e.get("wl"), e.get("wl_ref_ll")
    b = a and None not in (v, vh, w, wh) and v < vh and w < wh
    return {"a": a, "b": b, "c1": bool(e["c1"]), "c2": bool(e["c2"]), "c3": bool(e["c3"]), "c5": bool(e["c5"]),
            "unconnected": e.get("unconnected"), "excess": e.get("excess"), "excess_by_type": e.get("excess_by_type"),
            "vias": v, "vias_ref": vh, "wl": w, "wl_ref_ll": wh, "time_s": e.get("time_s")}


def out_unc(wd):
    try:
        with open(os.path.join(wd, "out_stats.json"), encoding="utf-8") as f:
            return json.load(f).get("unconnected")
    except (OSError, ValueError):
        return None


def top_items(t):
    """the children of (kicad_pcb ...) as byte strings, in file order (quoted strings and \\-escapes respected)"""
    items, depth, instr, skip, start = [], 0, False, -1, None
    for m in TOK.finditer(t):
        p = m.start()
        if p == skip:
            continue
        c = t[p]
        if instr:
            if c == 0x5C:
                skip = p + 1
            elif c == 0x22:
                instr = False
            continue
        if c == 0x22:
            instr = True
        elif c == 0x28:
            depth += 1
            if depth == 2:
                start = p
        elif c == 0x29:
            if depth == 2 and start is not None:
                items.append(t[start:p + 1])
                start = None
            depth -= 1
    return items


def parse_pcb(path):
    """({zone key: [(layer, ((x, y) ...)) per filled_polygon, file order]}, Counter of the other top-level items and the
    zones without their fill, uuid / tstamp masked, [their file order]). Zone key = the zone's masked text without its
    fill, with its occurrence number."""
    import collections
    try:
        with open(path, "rb") as f:
            t = f.read()
    except OSError:
        return None
    n_fp = t.count(b"(filled_polygon")
    fills, order = {}, []
    seen = collections.Counter()
    blocks = []

    def take(m):
        blocks.append((m.start(), m.group(1).decode(), tuple((float(x), float(y)) for x, y in XY.findall(m.group(2)))))
        return b"\x00FP\x00"
    rest = FILLBLK.sub(take, t)
    if len(blocks) != n_fp:
        raise RuntimeError("%s: %d filled_polygon records, %d parsed" % (path, n_fp, len(blocks)))
    bi = iter(blocks)
    for it in top_items(rest):
        k = it.count(b"\x00FP\x00")
        head = MASK.sub(rb"(\1 X)", it.replace(b"\x00FP\x00", b""))
        if k or it.startswith(b"(zone"):
            seen[head] += 1
            fills[(head, seen[head])] = [next(bi)[1:] for _ in range(k)]
        order.append(head)
    return fills, collections.Counter(order), order


def cmp_fill(pa, pb, cache):
    for p in (pa, pb):
        if p not in cache:
            cache[p] = parse_pcb(p)
    A, B = cache[pa], cache[pb]
    if A is None or B is None:
        return {"fill": "missing", "rest": "missing"}
    (fa, ca, oa), (fb, cb, ob) = A, B
    res = {"records": [sum(len(v) for v in fa.values()), sum(len(v) for v in fb.values())],
           "vertices": [sum(len(p) for v in fa.values() for _, p in v), sum(len(p) for v in fb.values() for _, p in v)]}
    if fa == fb:
        res["fill"] = "identical"
    elif set(fa) != set(fb):
        res["fill"] = "differs (zones)"
        res["zones_only"] = [len(set(fa) - set(fb)), len(set(fb) - set(fa))]
    elif all(sorted(fa[z]) == sorted(fb[z]) for z in fa):
        res["fill"] = "identical records, order differs"
    elif any(len(fa[z]) != len(fb[z]) or any(la != lb or len(p) != len(q) for (la, p), (lb, q) in zip(fa[z], fb[z])) for z in fa):
        res["fill"] = "differs (record / vertex count)"
        res["zones_differing"] = sum(1 for z in fa if fa[z] != fb[z])
    else:
        d = max(max(abs(x - u), abs(y - v)) for z in fa for (_, p), (_, q) in zip(fa[z], fb[z]) for (x, y), (u, v) in zip(p, q))
        res["max_offset_nm"] = round(d * 1e6, 3)
        res["fill"] = "within 2 nm" if d <= TOL_MM + 1e-12 else "differs (coordinates)"
    if ca == cb:
        res["rest"] = "identical (items as a multiset, uuid / tstamp masked)" + ("" if oa == ob else ", order differs")
    else:
        xa, xb = ca - cb, cb - ca
        res["rest"] = "differs"
        res["rest_first"] = {"items_only_a": sum(xa.values()), "items_only_b": sum(xb.values()),
                             "a": (next(iter(xa), b"") or b"").decode("ascii", "replace")[:200],
                             "b": (next(iter(xb), b"") or b"").decode("ascii", "replace")[:200]}
    return res


def drc_items(path):
    """kicad-cli DRC report as a multiset: (section, severity, type, description, items (description, x, y) sorted),
    uuids dropped"""
    import collections
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    c = collections.Counter()
    for sec in ("violations", "unconnected_items", "schematic_parity"):
        for v in d.get(sec) or []:
            its = tuple(sorted((str(it.get("description")), round(float((it.get("pos") or {}).get("x", 0)), 6),
                                round(float((it.get("pos") or {}).get("y", 0)), 6)) for it in v.get("items") or []))
            c[(sec, v.get("severity"), v.get("type"), v.get("description"), its)] += 1
    return c


def cmp_drc(pa, pb):
    A, B = drc_items(pa), drc_items(pb)
    if A is None or B is None:
        return {"verdict": "missing", "sides": [A is not None, B is not None]}
    if A == B:
        return {"verdict": "identical (as a set)", "items": sum(A.values())}
    xa, xb = A - B, B - A
    ex = lambda x: next(iter(x), None)   # noqa: E731
    return {"verdict": "differs", "items": [sum(A.values()), sum(B.values())], "only_a": sum(xa.values()), "only_b": sum(xb.values()),
            "ex_a": str(ex(xa))[:240] if xa else None, "ex_b": str(ex(xb))[:240] if xb else None}


def dict_delta(x, y):
    x, y = x or {}, y or {}
    return {k: [x.get(k, 0), y.get(k, 0)] for k in sorted(set(x) | set(y)) if x.get(k, 0) != y.get(k, 0)}


def compare(B, sides, bid):
    """sides: {name: (row, wd)}; pairs R1-R2, L0-R1, L0-R2"""
    V = {n: verdict(B, r, wd) for n, (r, wd) in sides.items()}
    out = {"verdicts": V, "pairs": {}}
    cache = {}
    for p, q in (("R1", "R2"), ("L0", "R1"), ("L0", "R2")):
        (rp, wp), (rq, wq) = sides[p], sides[q]
        if V[p] is None or V[q] is None:
            out["pairs"][p + "-" + q] = {"missing": [n for n in (p, q) if V[n] is None]}
            continue
        flips = [k for k in ("a", "b", "c1", "c2", "c3", "c5") if V[p][k] != V[q][k]]
        d = {"flips": flips}
        for k in ("drc_by_type", "excess_by_type", "fab_floor_by_type", "ref_drc_by_type", "drc_route_by_type"):
            dd = dict_delta(rp.get(k), rq.get(k))
            if dd:
                d[k] = dd
        for k in ("unconnected", "vias", "wl_exact_mm", "fab_floor_error", "judge_x_error"):
            if rp.get(k) != rq.get(k):
                d[k] = [rp.get(k), rq.get(k)]
        up, uq = out_unc(wp), out_unc(wq)
        if up != uq:
            d["out_stats_unconnected"] = [up, uq]
        d["drc_set"] = cmp_drc(os.path.join(wp, "drc", "drc.json"), os.path.join(wq, "drc", "drc.json"))
        jp, jq = (os.path.join(os.path.dirname(os.path.dirname(w)), "judge", bid, "fab_floor", "fab_drc", "drc.json") for w in (wp, wq))
        d["fab_drc_set"] = cmp_drc(jp, jq)
        try:
            d.update(cmp_fill(os.path.join(wp, "out.kicad_pcb"), os.path.join(wq, "out.kicad_pcb"), cache))
        except RuntimeError as e:
            d.update({"fill": "parse error", "rest": "parse error", "error": str(e)[:300]})
        out["pairs"][p + "-" + q] = d
    return out


_G = None   # (bench, L0 rows, R1 rows, R2 rows, args) for the worker processes (fork)


def _work(i):
    B, L, R1, R2, a = _G
    return i, compare(B, {"L0": (L.get(i), os.path.join(a.set, "boards", i)),
                          "R1": (R1.get(i), os.path.join(a.r1, "boards", i)),
                          "R2": (R2.get(i), os.path.join(a.r2, "boards", i))}, i)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("set")
    ap.add_argument("r1")
    ap.add_argument("r2")
    ap.add_argument("--code", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench as B
    L, R1, R2 = rows(a.set), rows(a.r1), rows(a.r2)
    ids = sorted(L)
    runs = {}
    for n, d in (("R1", a.r1), ("R2", a.r2)):
        runs[n] = {}
        p = os.path.join(d, "runs.jsonl")
        if os.path.exists(p):
            for ln in open(p, encoding="utf-8"):
                if ln.strip():
                    x = json.loads(ln)
                    runs[n][x["id"]] = x
    global _G
    _G = (B, L, R1, R2, a)
    if a.jobs > 1:
        import multiprocessing
        with multiprocessing.get_context("fork").Pool(a.jobs) as pool:
            per = dict(pool.imap_unordered(_work, ids, chunksize=2))
    else:
        per = dict(map(_work, ids))
    per = {i: per[i] for i in ids}
    S = {"label": a.label, "set": a.set, "r1": a.r1, "r2": a.r2, "code": a.code, "boards": len(ids),
         "rejudge_rc_not_0": {n: sorted(i for i, x in runs[n].items() if x.get("rc") != 0) for n in runs},
         "pairs": {}}
    for pr in ("R1-R2", "L0-R1", "L0-R2"):
        P = {i: v["pairs"][pr] for i, v in per.items()}
        s = {"missing": sorted(i for i, x in P.items() if "missing" in x)}
        ok = {i: x for i, x in P.items() if "missing" not in x}
        s["compared"] = len(ok)
        s["verdict_flips"] = {i: {"flips": x["flips"], **{n: {k: per[i]["verdicts"][n][k] for k in (
            "a", "b", "c1", "c2", "c3", "c5", "unconnected", "excess", "excess_by_type", "vias", "vias_ref", "wl", "wl_ref_ll", "time_s")}
            for n in pr.split("-")}} for i, x in ok.items() if x["flips"]}
        s["verdict_flips_without_c5"] = sorted(i for i, x in ok.items() if set(x["flips"]) - {"c5"})
        for k in ("drc_by_type", "excess_by_type", "fab_floor_by_type", "ref_drc_by_type", "drc_route_by_type", "unconnected",
                  "out_stats_unconnected", "vias", "wl_exact_mm", "fab_floor_error", "judge_x_error"):
            s["differs_" + k] = {i: x[k] for i, x in ok.items() if k in x}
        s["fill"] = {}
        for i, x in ok.items():
            s["fill"].setdefault(x.get("fill"), []).append(i)
        s["fill_counts"] = {k: len(v) for k, v in s["fill"].items()}
        s["fill_differs"] = {i: {k: x.get(k) for k in ("fill", "records", "vertices", "zones_only", "zones_differing", "max_offset_nm", "error")}
                             for i, x in ok.items() if x.get("fill") != "identical"}
        s["fill_within_2nm"] = {i: x.get("max_offset_nm") for i, x in ok.items() if x.get("fill") == "within 2 nm"}
        s["rest"] = {}
        for i, x in ok.items():
            s["rest"].setdefault(x.get("rest"), []).append(i)
        s["rest_counts"] = {k: len(v) for k, v in s["rest"].items()}
        s["rest_differs"] = {i: x.get("rest_first") for i, x in ok.items() if x.get("rest") == "differs"}
        for k in ("drc_set", "fab_drc_set"):
            s[k + "_counts"] = {}
            for i, x in ok.items():
                v = x[k]["verdict"]
                s[k + "_counts"][v] = s[k + "_counts"].get(v, 0) + 1
            s[k + "_differs"] = {i: x[k] for i, x in ok.items() if x[k]["verdict"] != "identical (as a set)"}
        S["pairs"][pr] = s
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "RJCMP_%s.json" % a.label), "w", encoding="utf-8") as f:
        json.dump({"summary": S, "boards": per}, f, indent=1)
    md = ["# Judge noise floor, %s" % a.label, "", "set %s; R1 %s; R2 %s; code %s; boards %d" % (a.set, a.r1, a.r2, a.code, len(ids)),
          "", "rejudge rc != 0: %s" % json.dumps(S["rejudge_rc_not_0"]), ""]
    for pr, s in S["pairs"].items():
        md += ["## %s" % pr, "", "compared %d, missing %d %s" % (s["compared"], len(s["missing"]), " ".join(x[:4] for x in s["missing"][:40])),
               "- verdict flips: %d %s" % (len(s["verdict_flips"]), "; ".join("%s (%s)" % (i[:4], ",".join(v["flips"])) for i, v in sorted(s["verdict_flips"].items()))),
               "- verdict flips other than c5 (time): %d %s" % (len(s["verdict_flips_without_c5"]), " ".join(i[:4] for i in s["verdict_flips_without_c5"]))]
        for k in ("drc_by_type", "excess_by_type", "fab_floor_by_type", "ref_drc_by_type", "drc_route_by_type", "unconnected",
                  "out_stats_unconnected", "vias", "wl_exact_mm", "fab_floor_error", "judge_x_error"):
            v = s["differs_" + k]
            md.append("- %s differs: %d %s" % (k, len(v), "; ".join("%s %s" % (i[:4], json.dumps(x)[:160]) for i, x in sorted(v.items())[:30])))
        md.append("- FILL (out.kicad_pcb filled_polygon): %s" % json.dumps(s["fill_counts"]))
        if s["fill_within_2nm"]:
            md.append("  - within 2 nm: %s" % "; ".join("%s %s nm" % (i[:4], x) for i, x in sorted(s["fill_within_2nm"].items())))
        if s["fill_differs"]:
            md.append("  - differs: %s" % "; ".join("%s %s" % (i[:4], json.dumps(x)) for i, x in sorted(s["fill_differs"].items())[:40]))
        for k, nm in (("drc_set", "sign-off DRC report (drc/drc.json) as a set"), ("fab_drc_set", "fab floor DRC report as a set")):
            md.append("- %s: %s" % (nm, json.dumps(s[k + "_counts"])))
            if s[k + "_differs"]:
                md.append("  - not identical: %s" % "; ".join("%s %s" % (i[:4], json.dumps(x)[:200]) for i, x in sorted(s[k + "_differs"].items())[:30]))
        md.append("- out.kicad_pcb without fill, uuid / tstamp masked: %s" % json.dumps(s["rest_counts"]))
        if s["rest_differs"]:
            md.append("  - differs: %s" % "; ".join("%s (%s / %s items only on one side)" % (i[:4], (x or {}).get("items_only_a"), (x or {}).get("items_only_b"))
                                                    for i, x in sorted(s["rest_differs"].items())[:40]))
        md.append("")
    with open(os.path.join(a.out, "RJCMP_%s.md" % a.label), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
