"""Compare h_dev experiment rows against a baseline (agent H). Owner: H.

  venv python h_cmp.py <base_dir> <exp_dir> [<exp_dir> ...] [--md]

Per experiment, over the boards in both: ok / C3 / C3-vias gained and lost against the base, the sum of vias over the
human's, OPEN and violations added, and the per-board list of changes. --md prints a markdown summary table.
"""
import json
import os
import sys


def load(d):
    out = {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                out[r["id"]] = r
    return out


def has(r):
    return r is not None and "vias" in r


def cmp(base, exp):
    ids = [i for i in exp if i in base and has(base[i])]
    s = {"boards": len(ids), "rows": 0, "skipped": 0, "error": 0, "ok+": [], "ok-": [], "c3+": [], "c3-": [], "cv+": [], "cv-": [],
         "over_base": 0, "over_exp": 0, "open+": 0, "viol+": 0, "vias_down": 0, "vias_up": 0, "wl_ratio": [], "changes": []}
    for i in ids:
        b, e = base[i], exp[i]
        if e.get("skipped"):
            s["skipped"] += 1
            e = b
        elif not has(e):
            s["error"] += 1
            e = b
        else:
            s["rows"] += 1
        for k, key in (("ok", "ok"), ("c3", "c3"), ("cv", "c3_vias")):
            if e.get(key) and not b.get(key):
                s[k + "+"].append(i[:4])
            if b.get(key) and not e.get(key):
                s[k + "-"].append(i[:4])
        s["over_base"] += max(0, b["vias"] - b["vias_h"])
        s["over_exp"] += max(0, e["vias"] - e["vias_h"])
        s["open+"] += max(0, e["open"] - b["open"])
        s["viol+"] += max(0, (e["viol"] or 0) - (b["viol"] or 0))
        s["vias_down"] += e["vias"] < b["vias"]
        s["vias_up"] += e["vias"] > b["vias"]
        if b["wl_mm"]:
            s["wl_ratio"].append(e["wl_mm"] / b["wl_mm"])
        if e is not b and (e["vias"] != b["vias"] or e["open"] != b["open"] or e.get("ok") != b.get("ok")):
            s["changes"].append("%s v %d->%d/%d wl %.0f->%.0f/%.0f open %d->%d viol %s->%s%s" % (
                i[:4], b["vias"], e["vias"], e["vias_h"], b["wl_mm"], e["wl_mm"], e["wl_h_trim_mm"], b["open"], e["open"],
                b["viol"], e["viol"], " OK" if e.get("ok") else ""))
    w = sorted(s["wl_ratio"])
    s["wl_ratio_median"] = round(w[len(w) // 2], 4) if w else None
    del s["wl_ratio"]
    return s


def main(argv):
    md = "--md" in argv
    argv = [a for a in argv if a != "--md"]
    base = load(argv[0])
    res = {os.path.basename(os.path.normpath(d)): cmp(base, load(d)) for d in argv[1:]}
    if md:
        print("| exp | boards (rows / skipped / error) | ok gained | ok lost | C3 gained | C3 lost | C3-vias gained | C3-vias lost | vias over human (base -> exp) | boards vias down / up | OPEN added | viol added | WL ratio median |")
        print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for n, s in res.items():
            f = lambda xs: "%d %s" % (len(xs), " ".join(xs)) if xs else "0"  # noqa: E731
            print("| %s | %d (%d / %d / %d) | %s | %s | %s | %s | %s | %s | %d -> %d | %d / %d | %d | %d | %s |" % (
                n, s["boards"], s["rows"], s["skipped"], s["error"], f(s["ok+"]), f(s["ok-"]), f(s["c3+"]), f(s["c3-"]),
                f(s["cv+"]), f(s["cv-"]), s["over_base"], s["over_exp"], s["vias_down"], s["vias_up"], s["open+"], s["viol+"],
                s["wl_ratio_median"]))
    else:
        print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
