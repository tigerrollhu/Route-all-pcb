"""t2r_ident.py (G, 11-16): the identity check of the T2R pool driver (director, 11-16: on the same 4 boards, seeds and
arms, every row the new driver writes must equal the smoke row; time fields are the only exception; changing the driver
must not change any result).

  python3 t2r_ident.py --pair SMOKE_SET TEST_SET [--pair ...] [--v2pair SMOKE_V2_DIR TEST_V2_DIR ...] --out DIR

Per pair: the ids must be the same; per id the last row of each side (bench.load_rows) is compared field by field,
nested dicts and lists included, values exactly (JSON as read), after one normalisation and one exclusion:
  - normalisation (fields differing by construction, still compared): in every string, the side's own set dir -> <SET>
    and, for v2 rows, the side's own rejudge out dir -> <V2>. This covers the work / judge dir paths (board,
    pipeline.S0j.judge_dir, rejudge.set) and nothing else;
  - excluded (EXCLUDED_ARM below; for v2 rows EXCLUDED_V2): the wall-clock time fields and the rejudge UTC stamp,
    written here before the test ran. A `*` matches any one key or list index.
Not in any row, so not compared: the worker slot, config dir, PID and the ledger's / box_meta's UTC stamps (they live
in LEDGER.jsonl, box_meta.jsonl and box_done_<run>.jsonl).
Compared although their names hold "s" / "time": the work-clock fields, deterministic by design and the 600 det-s cap's
measure (t_det_s, t_det_inherited_s3, pipeline.*.t_det_s, cands.*.t_det_s, gens.*.t_det_s, gens.*.bound_det_s,
detail_stats.seconds_work, opt_stats.seconds_work, detail_stats.attempt_* work_s=), and the verdict c5_time.
Verdict: IDENTICAL; WORKCLOCK_ONLY (every mismatch is in a work-clock field and everything else matches: not VOID,
stopped and reported field by field, the director decides; coordinator 11-16); else DIFFERS.
Writes <out>/IDENT.json and IDENT.md; last stdout line "T2R_IDENT <verdict>"; exit 0 only when IDENTICAL.
"""
import argparse
import json
import os
import sys

EXCLUDED_ARM = [
    ("time_s",), ("time_s_base",), ("time_s_cands",), ("bench_wall_s",), ("lock_wait_s",), ("judge_x_s",),
    ("t_apply_s",), ("t_drc_s",), ("t_ref_judge_s",), ("t_signoff_s",),
    ("stage_s", "*"),
    ("pipeline", "*", "s"), ("pipeline", "*", "lock_wait_s"),
    ("detail_stats", "seconds"), ("detail_stats", "seconds_negotiation"), ("detail_stats", "seconds_ph_commit"),
    ("detail_stats", "seconds_ph_par_busy"), ("detail_stats", "seconds_ph_par_slots"), ("detail_stats", "seconds_ph_par_wall"),
    ("detail_stats", "seconds_ph_s2"), ("detail_stats", "seconds_ph_scan"), ("detail_stats", "seconds_ph_seq_plan"),
    ("detail_stats", "seconds_search"), ("detail_stats", "seconds_setup"),
    ("opt_stats", "seconds"),
    ("cands", "*", "time_s"), ("gens", "*", "time_s"),
]
EXCLUDED_V2 = EXCLUDED_ARM + [("rejudge", "t")]
# the work-clock fields (compared): if they are the only mismatches, the verdict is WORKCLOCK_ONLY, not VOID; it is
# reported with the field-by-field differences and the director decides (coordinator 11-16)
WORK_CLOCK = [("t_det_s",), ("t_det_inherited_s3",), ("pipeline", "*", "t_det_s"), ("cands", "*", "t_det_s"),
              ("gens", "*", "t_det_s"), ("gens", "*", "bound_det_s"), ("detail_stats", "seconds_work"),
              ("opt_stats", "seconds_work"), ("detail_stats", "attempt_*")]


def is_work_clock(path):
    for p in WORK_CLOCK:
        if len(p) == len(path) and all(x == "*" or x == str(y) or (x.endswith("*") and str(y).startswith(x[:-1]))
                                       for x, y in zip(p, path)):
            return True
    return False


def load_rows(d):
    out, order = {}, []
    with open(os.path.join(d, "rows.jsonl"), encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                if r["id"] not in out:
                    order.append(r["id"])
                out[r["id"]] = r
    return out, order


def excluded(path, pats):
    for p in pats:
        if len(p) == len(path) and all(x == "*" or x == str(y) for x, y in zip(p, path)):
            return True
    return False


def norm(x, subs):
    if isinstance(x, str):
        for a, b in subs:
            x = x.replace(a, b)
        return x
    if isinstance(x, dict):
        return {k: norm(v, subs) for k, v in x.items()}
    if isinstance(x, list):
        return [norm(v, subs) for v in x]
    return x


def diff(a, b, pats, path=()):
    """List of (path, a, b) where a and b differ, excluded paths skipped."""
    if excluded(path, pats):
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            p = path + (k,)
            if excluded(p, pats):
                continue
            if k not in a or k not in b:
                out.append((p, a.get(k, "<absent>"), b.get(k, "<absent>")))
            else:
                out += diff(a[k], b[k], pats, p)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [(path, "list of %d" % len(a), "list of %d" % len(b))]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, pats, path + (i,))
        return out
    if type(a) is not type(b) or a != b:
        return [(path, a, b)]
    return []


def walk_paths(x, path=(), out=None):
    out = set() if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            walk_paths(v, path + (k,), out)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            walk_paths(v, path + (i,), out)
    else:
        out.add(path)
    return out


def compare(sa, sb, pats, subs_a, subs_b, kind):
    A, oa = load_rows(sa)
    B, ob = load_rows(sb)
    res = {"kind": kind, "smoke": sa, "test": sb, "ids_smoke": len(A), "ids_test": len(B),
           "only_smoke": sorted(set(A) - set(B)), "only_test": sorted(set(B) - set(A)), "boards": {}}
    n_cmp = n_exc = 0
    for bid in sorted(set(A) & set(B)):
        ra, rb = norm(A[bid], subs_a), norm(B[bid], subs_b)
        d = diff(ra, rb, pats)
        leaves = walk_paths(ra) | walk_paths(rb)
        ex = sum(1 for p in leaves if any(excluded(p[:k], pats) for k in range(1, len(p) + 1)))
        n_cmp += len(leaves) - ex
        n_exc += ex
        res["boards"][bid] = {"identical": not d, "work_clock_only": bool(d) and all(is_work_clock(p) for p, _, _ in d),
                              "fields_compared": len(leaves) - ex, "fields_excluded": ex,
                              "diffs": [{"path": ".".join(str(x) for x in p), "smoke": va, "test": vb} for p, va, vb in d[:50]],
                              "n_diffs": len(d), "kept_gen": [A[bid].get("kept_gen"), B[bid].get("kept_gen")],
                              "f": [A[bid].get("f"), B[bid].get("f")]}
    res["identical"] = (not res["only_smoke"] and not res["only_test"] and len(A) > 0
                        and all(v["identical"] for v in res["boards"].values()))
    res["fields_compared"], res["fields_excluded"] = n_cmp, n_exc
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", nargs=2, action="append", default=[])
    ap.add_argument("--v2pair", nargs=2, action="append", default=[])
    ap.add_argument("--set-of", nargs=2, action="append", default=[],
                    help="V2_DIR SET_DIR: the set a v2 dir rejudged (for its <SET> normalisation)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    set_of = {os.path.abspath(v): os.path.abspath(s) for v, s in a.set_of}
    out = {"excluded_arm": [".".join(p) for p in EXCLUDED_ARM], "excluded_v2": [".".join(p) for p in EXCLUDED_V2],
           "pairs": []}
    for sa, sb in a.pair:
        sa, sb = os.path.abspath(sa), os.path.abspath(sb)
        out["pairs"].append(compare(sa, sb, EXCLUDED_ARM, [(sa, "<SET>")], [(sb, "<SET>")], "arm rows"))
    for va, vb in a.v2pair:
        va, vb = os.path.abspath(va), os.path.abspath(vb)
        sub_a = [(va, "<V2>")] + ([(set_of[va], "<SET>")] if va in set_of else [])
        sub_b = [(vb, "<V2>")] + ([(set_of[vb], "<SET>")] if vb in set_of else [])
        out["pairs"].append(compare(va, vb, EXCLUDED_V2, sub_a, sub_b, "v2 rejudge rows"))
    out["identical"] = bool(out["pairs"]) and all(p["identical"] for p in out["pairs"])
    bad = [v for p in out["pairs"] for v in p["boards"].values() if not v["identical"]]
    struct = any(p["only_smoke"] or p["only_test"] or not p["boards"] for p in out["pairs"])
    out["verdict"] = ("IDENTICAL" if out["identical"] else
                      "WORKCLOCK_ONLY" if (bad and not struct and all(v["work_clock_only"] for v in bad)) else "DIFFERS")
    md = ["# T2R pool identity check: %s" % out["verdict"], "",
          "(WORKCLOCK_ONLY: the only mismatches are work-clock fields; not VOID, reported field by field for the director.)"
          if out["verdict"] == "WORKCLOCK_ONLY" else "",
          "Excluded, arm rows (wall-clock time fields): " + ", ".join(out["excluded_arm"]) + ".",
          "Excluded, v2 rows: the same plus rejudge.t (UTC stamp).",
          "Normalised, then compared: each side's own set dir -> <SET>, rejudge out dir -> <V2>, in every string.", "",
          "| kind | smoke | test | ids | boards identical | fields compared | excluded | diffs |", "|---|---|---|---|---|---|---|---|"]
    for p in out["pairs"]:
        md.append("| %s | %s | %s | %d / %d | %d / %d | %d | %d | %d |" % (
            p["kind"], os.path.basename(p["smoke"]), os.path.basename(p["test"]), p["ids_smoke"], p["ids_test"],
            sum(1 for v in p["boards"].values() if v["identical"]), len(p["boards"]), p["fields_compared"],
            p["fields_excluded"], sum(v["n_diffs"] for v in p["boards"].values())))
    for p in out["pairs"]:
        for bid, v in sorted(p["boards"].items()):
            if not v["identical"]:
                md += ["", "## %s %s %s: %d diffs" % (p["kind"], os.path.basename(p["test"]), bid, v["n_diffs"])]
                md += ["- %s: smoke %s | test %s" % (d["path"], json.dumps(d["smoke"])[:200], json.dumps(d["test"])[:200]) for d in v["diffs"]]
        if p["only_smoke"] or p["only_test"]:
            md.append("- ids only in smoke %s, only in test %s" % (p["only_smoke"], p["only_test"]))
    with open(os.path.join(a.out, "IDENT.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    with open(os.path.join(a.out, "IDENT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:20]))
    print("T2R_IDENT " + out["verdict"])
    return 0 if out["identical"] else 1


if __name__ == "__main__":
    sys.exit(main())
