"""Per-board A/B of two box sets (owner: G). Any python >= 3.8.

  python ab_rows.py <set A dir> <set B dir> [--label-a A] [--label-b B] [--ids FILE|id,id,...] [--md OUT]

Reads rows.jsonl of both sets (last row per id), keeps the boards both have (or --ids, matched by
id prefix), and lists per board: all four (A -> B), open connections (unconnected), vias, S5 WL against
the human's (wl_mm / h_wl_mm), DRC excess, time_s and wall (bench_wall_s), and the backstop stages.
Summary: all-four counts, boards gained / lost, boards with identical results (completion, open,
vias, wl_mm, excess), the pass rule "no board loses all four", and backstop rows (not reproducible,
counted as failed). TABLE / CENSUS of each set stay in its own dir.
"""
import argparse
import json
import os
import sys


def load_rows(d):
    p = os.path.join(d, "rows.jsonl")
    rows = {}
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                r = json.loads(ln)
                rows[r["id"]] = r
    return rows


def all4(r):
    return bool(r.get("all4")) and not r.get("backstop")


def fmt(v, nd=1):
    if v is None:
        return "-"
    if isinstance(v, float):
        return ("%%.%df" % nd) % v
    return str(v)


def same(a, b):
    keys = ("completion", "unconnected", "vias", "wl_mm", "excess_drc")
    return all(a.get(k) == b.get(k) for k in keys)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--label-a", default="A")
    ap.add_argument("--label-b", default="B")
    ap.add_argument("--ids", help="a file with one id (or id prefix) per line, or a comma list")
    ap.add_argument("--md")
    a = ap.parse_args(argv)
    ra, rb = load_rows(a.a), load_rows(a.b)
    ids = sorted(set(ra) & set(rb))
    only_a, only_b = sorted(set(ra) - set(rb)), sorted(set(rb) - set(ra))
    if a.ids:
        if os.path.isfile(a.ids):
            with open(a.ids, encoding="utf-8-sig") as f:
                want = [x.strip() for x in f if x.strip()]
        else:
            want = [x.strip() for x in a.ids.split(",") if x.strip()]
        ids = [i for i in ids if any(i == w or i.startswith(w + "_") or i.startswith(w) for w in want)]
        missing = [w for w in want if not any(i == w or i.startswith(w) for i in ids)]
    else:
        missing = []
    A, B = a.label_a, a.label_b
    gained, lost, ident, bs = [], [], [], []
    strict = any("c2_strict_verdict" in ra[i] or "c2_strict_verdict" in rb[i] for i in ids)   # rejudged rows (A's extras)
    lines = []
    lines.append("| board | all four %s -> %s | open | vias (human) | S5 WL mm (human) | WL / human | excess DRC | time_s | wall s | backstop |%s" % (
        A, B, " strict C2 |" if strict else ""))
    lines.append("|---|---|---|---|---|---|---|---|---|---|%s" % ("---|" if strict else ""))
    for i in ids:
        x, y = ra[i], rb[i]
        fa, fb = all4(x), all4(y)
        if fa and not fb:
            lost.append(i)
        if fb and not fa:
            gained.append(i)
        if same(x, y):
            ident.append(i)
        bsx, bsy = x.get("backstop") or [], y.get("backstop") or []
        if bsx or bsy:
            bs.append(i)
        hw = y.get("h_wl_mm") or x.get("h_wl_mm")
        ratio = lambda r: (r.get("wl_mm") / hw) if (hw and r.get("wl_mm") is not None) else None
        mark = "" if fa == fb else (" **gained**" if fb else " **LOST**")
        lines.append("| %s | %s -> %s%s | %s -> %s | %s -> %s (%s) | %s -> %s (%s) | %s -> %s | %s -> %s | %s -> %s | %s -> %s | %s / %s |" % (
            i[:40], "yes" if fa else "no", "yes" if fb else "no", mark,
            fmt(x.get("unconnected")), fmt(y.get("unconnected")),
            fmt(x.get("vias")), fmt(y.get("vias")), fmt(y.get("h_vias", x.get("h_vias"))),
            fmt(x.get("wl_mm")), fmt(y.get("wl_mm")), fmt(hw),
            fmt(ratio(x), 3), fmt(ratio(y), 3),
            fmt(x.get("excess_drc")), fmt(y.get("excess_drc")),
            fmt(x.get("time_s")), fmt(y.get("time_s")),
            fmt(x.get("bench_wall_s")), fmt(y.get("bench_wall_s")),
            ",".join(bsx) or "-", ",".join(bsy) or "-")
            + ((" %s -> %s |" % (x.get("c2_strict_verdict", "-"), y.get("c2_strict_verdict", "-"))) if strict else ""))
    na = sum(all4(ra[i]) for i in ids)
    nb = sum(all4(rb[i]) for i in ids)
    oa = sum((ra[i].get("unconnected") or 0) for i in ids)
    ob = sum((rb[i].get("unconnected") or 0) for i in ids)
    head = ["# A/B: %s = %s, %s = %s" % (A, a.a, B, a.b), "",
            "Boards compared: %d%s. All four (backstop rows counted as failed): %s %d, %s %d. Open connections in all: %s %d, %s %d." % (
                len(ids), (" (asked for but missing in a set: %s)" % ", ".join(missing)) if missing else "", A, na, B, nb, A, oa, B, ob),
            "Gained (%d): %s" % (len(gained), ", ".join(g[:4] for g in gained) or "none"),
            "Lost (%d): %s" % (len(lost), ", ".join(g[:4] for g in lost) or "none"),
            "Pass rule (no board loses all four): %s" % ("PASS" if not lost else "FAIL"),
            "Identical results (completion, open, vias, WL, excess): %d of %d" % (len(ident), len(ids)),
            "Backstop rows (not reproducible): %s" % (", ".join(g[:4] for g in bs) or "none")]
    if strict:
        sa = sum(1 for i in ids if all4(ra[i]) and ra[i].get("c2_strict_verdict") != "fail")
        sb = sum(1 for i in ids if all4(rb[i]) and rb[i].get("c2_strict_verdict") != "fail")
        head.append("All four with strict C2 (rejudge extras): %s %d, %s %d" % (A, sa, B, sb))
    if not a.ids and (only_a or only_b):
        head.append("Only in %s: %d; only in %s: %d" % (A, len(only_a), B, len(only_b)))
    out = "\n".join(head + [""] + lines) + "\n"
    if a.md:
        with open(a.md, "w", encoding="utf-8", newline="\n") as f:
            f.write(out)
    sys.stdout.write("\n".join(head) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
