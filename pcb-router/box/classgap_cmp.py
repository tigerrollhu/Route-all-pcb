"""B's class-gap S0 boards: ON (PCBR_PAIR_CLASSGAP=1) against OFF, per board (owner G; coordinator 11-15).

  python classgap_cmp.py <on root> <off root> <out dir>

Each root is an `ingest.py batch-ht` root (boards/<id>/ router side, judge/<id>/ judge side). Per board:
- `implicit:class_dp` lines in the router-side board.pcbr (ON, OFF) and the ON report's pair_classgap_rows;
- router-side board.pcbr ON against OFF. Expected: the only difference is the added CRULE `implicit:class_dp <class>`
  lines (with their CTERM lines, the new rule's terms), appended after the DRU rows with the CRULE ids of the other
  rows unchanged. After those lines are taken out of ON, every line must equal OFF's, a FILL line counting as equal
  under the 2 nm rule (same first 3 tokens, every integer within 2; H40 is expected to jitter); anything else is
  reported by record kind with one example each side;
- the same comparison for board_neck.pcbr (router side) and for the judge side's board.pcbr (reported).
Writes <out>/CLASSGAP_CMP.md / .json.
"""
import collections
import json
import os
import sys


def fill_equal(a, b):
    ta, tb = a.split(), b.split()
    if len(ta) != len(tb) or ta[:3] != tb[:3]:
        return False
    for x, y in zip(ta[3:], tb[3:]):
        if x != y:
            try:
                if abs(int(x) - int(y)) > 2:
                    return False
            except ValueError:
                return False
    return True


def lines(p):
    try:
        return open(p, "rb").read().decode("ascii", "replace").split("\n")
    except OSError:
        return None


def find_key(x, k):
    if isinstance(x, dict):
        if k in x:
            return x[k]
        for v in x.values():
            r = find_key(v, k)
            if r is not None:
                return r
    elif isinstance(x, list):
        for v in x:
            r = find_key(v, k)
            if r is not None:
                return r
    return None


def cmp_pcbr(pa, pb):
    """OFF file pa, ON file pb."""
    A, B = lines(pa), lines(pb)
    if A is None or B is None:
        return {"verdict": "missing", "off": A is not None, "on": B is not None}
    imp_ids = {ln.split()[1] for ln in B if ln.startswith("CRULE ") and "implicit:class_dp" in ln}
    is_add = [(ln.startswith("CRULE ") and "implicit:class_dp" in ln) or
              (ln.startswith("CTERM ") and len(ln.split()) > 1 and ln.split()[1] in imp_ids) for ln in B]
    added = [ln for ln, f in zip(B, is_add) if f]
    rest = [ln for ln, f in zip(B, is_add) if not f]
    crule_idx = [i for i, ln in enumerate(B) if ln.startswith("CRULE ")]
    imp_idx = [i for i in crule_idx if is_add[i]]
    oth_idx = [i for i in crule_idx if not is_add[i]]
    oth_ids = [int(B[i].split()[1]) for i in oth_idx]
    imp_id_n = sorted(int(x) for x in imp_ids)
    res = {"implicit_crule_on": len(imp_idx), "implicit_lines_off": sum(1 for ln in A if "implicit:class_dp" in ln),
           "added_lines": len(added), "added_cterm": len(added) - len(imp_idx),
           "appended_after_dru_rows": (not imp_idx) or (not oth_idx) or min(imp_idx) > max(oth_idx),
           "implicit_ids_after_others": (not imp_id_n) or (not oth_ids) or min(imp_id_n) > max(oth_ids),
           "added_examples": [ln[:200] for ln in added[:3]]}
    if rest == A:
        res["verdict"] = "only the implicit rows" if added else "identical"
        return res
    if len(rest) == len(A):
        diff = [(a, b) for a, b in zip(A, rest) if a != b]
        if all(a.split()[:1] == ["FILL"] and fill_equal(a, b) for a, b in diff):
            res["verdict"] = "only the implicit rows; FILL within 2 nm on %d rows" % len(diff)
            res["fill_relaxed"] = len(diff)
            return res
    ca, cb = collections.Counter(A), collections.Counter(rest)
    kinds = {}
    for side, o in (("off", ca - cb), ("on", cb - ca)):
        for ln, n in o.items():
            t = (ln.split() or ["(blank)"])[0]
            r = kinds.setdefault(t, {"off": 0, "on": 0, "ex_off": None, "ex_on": None})
            r[side] += n
            r["ex_" + side] = r["ex_" + side] or ln[:200]
    # FILL lines that differ only within 2 nm are not counted as a difference of kind FILL
    if "FILL" in kinds:
        fa = sorted(ln for ln in (ca - cb).elements() if ln.startswith("FILL"))
        fb = sorted(ln for ln in (cb - ca).elements() if ln.startswith("FILL"))
        if len(fa) == len(fb) and all(fill_equal(a, b) for a, b in zip(fa, fb)):
            res["fill_relaxed"] = len(fa)
            del kinds["FILL"]
    res["verdict"] = "OTHER DIFFERENCES" if kinds else "only the implicit rows; FILL within 2 nm (reordered)"
    res["other_by_kind"] = kinds
    return res


def main(argv):
    on, off, out = argv[1], argv[2], argv[3]
    ids = sorted(set(os.listdir(os.path.join(on, "boards"))) | set(os.listdir(os.path.join(off, "boards"))))
    res = {"on": on, "off": off, "boards": {}}
    md = ["# Class-gap S0 boards: PCBR_PAIR_CLASSGAP=1 (ON) against unset (OFF)", "", "ON %s, OFF %s" % (on, off), "",
          "| board | implicit:class_dp in board.pcbr ON / OFF | pair_classgap_rows (ON report) | router board.pcbr | board_neck.pcbr | judge board.pcbr |",
          "|---|---|---|---|---|---|"]
    for bid in ids:
        e = {}
        for k, sub, fn in (("router", "boards", "board.pcbr"), ("neck", "boards", "board_neck.pcbr"), ("judge", "judge", "board.pcbr")):
            e[k] = cmp_pcbr(os.path.join(off, sub, bid, fn), os.path.join(on, sub, bid, fn))
        for side, root in (("on", on), ("off", off)):
            try:
                rep = json.load(open(os.path.join(root, "boards", bid, "ingest_report.json"), encoding="utf-8"))
                e["pair_classgap_rows_" + side] = find_key(rep, "pair_classgap_rows")
            except (OSError, ValueError):
                e["pair_classgap_rows_" + side] = "no report"
        res["boards"][bid] = e
        r = e["router"]
        rows = e["pair_classgap_rows_on"]
        md.append("| %s | %s / %s | %s | %s | %s | %s |" % (
            bid, r.get("implicit_crule_on"), r.get("implicit_lines_off"),
            len(rows) if isinstance(rows, list) else rows, r["verdict"] + ("" if r.get("appended_after_dru_rows", True) and r.get("implicit_ids_after_others", True) else " (NOT appended after the DRU rows)"),
            e["neck"]["verdict"], e["judge"]["verdict"]))
    md += ["", "Other differences (record kind: OFF -n, ON +n; one example each):"]
    for bid, e in res["boards"].items():
        for k in ("router", "neck", "judge"):
            for t, r in (e[k].get("other_by_kind") or {}).items():
                md.append("- %s %s %s: -%d +%d; off `%s`; on `%s`" % (bid, k, t, r["off"], r["on"], r["ex_off"], r["ex_on"]))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "CLASSGAP_CMP.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out, "CLASSGAP_CMP.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
