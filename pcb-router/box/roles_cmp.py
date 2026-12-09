"""roles_cmp.py: the PCBR_ROLES=merged flip's gate (owner G; coordinator 11-15). L1's NEW arm (router 05a3269, interim
layer roles) against NEW at a tag on 4d75aec (default merged), PW-679 and PW-M, same env and layout.

  python3 roles_cmp.py <ref set> <new set> <out dir> --label X [--pwm]

Per board: inner copper layers (LAYER records of board.pcbr beyond 2); board.pcbr raw identity, and the record types
that changed (lines as multisets, by first token, with one example each side); every router route file after
route_gate.py's `same` filter (S3 = detail*.routes, S5 = opt*.routes); the row after dropping every time field and the
set paths (rows identical); BACKSTOP on either side.
Expected (coordinator): boards without an inner copper layer: board.pcbr byte-identical; PW-M (--pwm): S3 and S5 route
files identical and rows identical, board.pcbr gains the merged records (records changed, listed per board). Anything
else is listed as UNEXPECTED (a reader of the new records). PW-679 boards with inner layers: listed with what changed.
Writes <out>/ROLES_<label>.json / .md.
"""
import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import route_gate as G  # noqa: E402

TIME_KEY = re.compile(r"(^t_|_s$|^s$|^time|seconds|wall|^lock_wait|^run_id$|^t$|^rejudge$|^bench_wall)")
TAG_PATH = re.compile(r"/root/pcbr/(code|bin)/[^/\s\"']+")   # the two code tags' own paths
# r2 (11-15, after the 4d75aec gate): the code-identity fields differ between any two tags, and pipeline.<stage>.s is
# a stage's seconds; the first version kept both, so every row read "differs" (roles_4d75aec/ROLES_*: all UNEXPECTED)
IDENT_KEY = {"code_git", "code_parts", "code_py_hash", "code_tag", "judge_git", "pcbr_sha256"}


def strip_row(x, subs):
    if isinstance(x, dict):
        return {k: strip_row(v, subs) for k, v in x.items() if not TIME_KEY.search(k) and k not in IDENT_KEY}
    if isinstance(x, list):
        return [strip_row(v, subs) for v in x]
    if isinstance(x, str):
        for a, b in subs:
            x = x.replace(a, b)
        return TAG_PATH.sub(r"/root/pcbr/\1/<TAG>", x)
    return x


def zones(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return sum(1 for ln in f if ln.startswith("ZONE "))
    except OSError:
        return None


def layers(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return sum(1 for ln in f if ln.startswith("LAYER "))
    except OSError:
        return None


def rec_changes(pa, pb):
    try:
        A = open(pa, "rb").read().decode("ascii", "replace").split("\n")
        B = open(pb, "rb").read().decode("ascii", "replace").split("\n")
    except OSError:
        return None
    if A == B:
        return {}
    ca, cb = collections.Counter(A), collections.Counter(B)
    rec = {}
    for side, o in (("ref", ca - cb), ("new", cb - ca)):
        for ln, n in o.items():
            t = (ln.split() or ["(blank)"])[0]
            r = rec.setdefault(t, {"ref": 0, "new": 0, "ex_ref": None, "ex_new": None})
            r[side] += n
            r["ex_" + side] = r["ex_" + side] or ln[:160]
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("ref")
    ap.add_argument("new")
    ap.add_argument("out")
    ap.add_argument("--label", required=True)
    ap.add_argument("--pwm", action="store_true")
    ap.add_argument("--ids", help="only these boards (one id per line): a rerun set against the full ref set")
    a = ap.parse_args(argv)
    ref, new = os.path.abspath(a.ref), os.path.abspath(a.new)
    subs = [(ref, "<SET>"), (new, "<SET>")]
    RA, RB = G.rows(ref), G.rows(new)
    want = None
    if a.ids:
        with open(a.ids, encoding="utf-8") as f:
            want = {x.strip() for x in f if x.strip()}
    per, cats = {}, collections.defaultdict(list)
    for bid in sorted(i for i in set(RA) | set(RB) if want is None or i in want):
        wa, wb = os.path.join(ref, "boards", bid), os.path.join(new, "boards", bid)
        ra, rb = RA.get(bid), RB.get(bid)
        nl = layers(os.path.join(wa, "board.pcbr")) or (ra or rb or {}).get("layers")   # LAYER records, else the row's count
        inner = nl is not None and nl > 2
        nz = [zones(os.path.join(wa, "board.pcbr")), zones(os.path.join(wb, "board.pcbr"))]   # ZONE records (ref, new)
        rc = rec_changes(os.path.join(wa, "board.pcbr"), os.path.join(wb, "board.pcbr"))
        fa, fb = G.route_files(wa), G.route_files(wb)
        rdiff = []
        for n in sorted(set(fa) | set(fb)):
            if n not in fa or n not in fb:
                rdiff.append({"file": n, "missing_on": "ref" if n not in fa else "new"})
                continue
            la, lb = G.norm_routes(os.path.join(wa, n), subs), G.norm_routes(os.path.join(wb, n), subs)
            if la != lb:
                k = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
                rdiff.append({"file": n, "line_after_filter": k + 1, "ref": (la[k] if k < len(la) else "(end)")[:200],
                              "new": (lb[k] if k < len(lb) else "(end)")[:200]})
        bsa, bsb = G.backstop(ra, wa), G.backstop(rb, wb)
        row_same = None
        row_diff = []
        if ra and rb:
            xa, xb = strip_row(ra, subs), strip_row(rb, subs)
            row_same = xa == xb
            if not row_same:
                row_diff = sorted(k for k in set(xa) | set(xb) if xa.get(k) != xb.get(k))
        e = {"layers": nl, "inner": inner, "zones": nz, "board_pcbr_identical": rc == {} if rc is not None else None,
             "board_pcbr_records_changed": rc, "route_diffs": rdiff, "row_identical": row_same, "row_fields_differ": row_diff,
             "backstop": {"ref": bsa, "new": bsb}}
        why = []
        if ra is None or rb is None:
            why.append("row missing")
        if bsa or bsb:
            why.append("BACKSTOP")
        if not inner and rc not in ({}, None):
            why.append("board.pcbr differs on a board without an inner layer")
        if a.pwm and rdiff:
            why.append("route files differ (PW-M)")
        if a.pwm and row_same is False:
            why.append("row differs (PW-M)")
        if not inner and (rdiff or row_same is False):
            why.append("routes / row differ on a board without an inner layer")
        # LAYERS_MERGED 1.8 (coordinator 11-15): no routing decision changes on a board without zones, so an inner-layer
        # board whose stripped board file (board.pcbr) holds no ZONE record must keep its S3 / S5 routes and its row
        if inner and not a.pwm and not nz[0] and (rdiff or row_same is False):
            why.append("routes / row differ on an inner-layer board without zones")
        e["unexpected"] = why
        per[bid] = e
        if why:
            cats["UNEXPECTED"].append(bid)
        elif inner and not a.pwm and nz[0]:
            cats["inner with zones (listed, not a stop): routes %s, row %s" % ("same" if not rdiff else "differ", "same" if row_same else "differs")].append(bid)
        elif inner:
            cats["inner%s: routes %s, row %s" % ("" if a.pwm else " without zones", "same" if not rdiff else "differ", "same" if row_same else "differs")].append(bid)
        else:
            cats["no inner layer: all identical"].append(bid)
    rec_by = collections.Counter(t for e in per.values() for t in (e["board_pcbr_records_changed"] or {}))
    res = {"label": a.label, "ref": ref, "new": new, "boards": len(per), "categories": {k: v for k, v in sorted(cats.items())},
           "inner_boards": sum(e["inner"] for e in per.values()),
           "board_pcbr_changed_boards_by_record_type": dict(sorted(rec_by.items())), "per_board": per}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "ROLES_%s.json" % a.label), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    md = ["# PCBR_ROLES flip gate %s" % a.label, "", "ref: %s" % ref, "new: %s" % new, "",
          "Boards %d; with an inner copper layer %d. Routes after route_gate.py's same filter; rows without time fields "
          "and set paths." % (len(per), res["inner_boards"]), "",
          "| category | boards |", "|---|---|"]
    md += ["| %s | %d |" % (k, len(v)) for k, v in sorted(cats.items())]
    md += ["", "board.pcbr: boards with each changed record type: %s" % json.dumps(res["board_pcbr_changed_boards_by_record_type"]), ""]
    for bid in cats.get("UNEXPECTED", []):
        e = per[bid]
        md.append("- UNEXPECTED %s (layers %s): %s; routes %s; row fields %s; board.pcbr records %s" % (
            bid, e["layers"], "; ".join(e["unexpected"]), json.dumps(e["route_diffs"][:2]), e["row_fields_differ"][:12],
            json.dumps({t: [r["ref"], r["new"]] for t, r in (e["board_pcbr_records_changed"] or {}).items()})))
    md += ["", "Per board with an inner layer (board.pcbr records changed: type -ref +new; routes; row):"]
    for bid, e in per.items():
        if e["inner"]:
            md.append("- %s (layers %d, ZONE records %s): %s; routes %s; row %s" % (
                bid[:40], e["layers"], e["zones"][0], ", ".join("%s -%d +%d" % (t, r["ref"], r["new"]) for t, r in sorted((e["board_pcbr_records_changed"] or {}).items())) or "identical",
                "same" if not e["route_diffs"] else "differ (%s)" % ", ".join(d["file"] for d in e["route_diffs"]),
                "same" if e["row_identical"] else "differs (%s)" % ", ".join(e["row_fields_differ"][:8])))
    with open(os.path.join(a.out, "ROLES_%s.md" % a.label), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:16]))
    return 1 if cats.get("UNEXPECTED") else 0


if __name__ == "__main__":
    raise SystemExit(main())
