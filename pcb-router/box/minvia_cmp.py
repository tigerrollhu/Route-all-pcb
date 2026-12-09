"""B's min-via S0 boards (PCBR_BGA_MINVIA=1) against the class-gap OFF boards, per board (owner G; coordinator 11-15).

  python minvia_cmp.py <minvia root> <classgap_boards_off root> <out dir>

Both roots are `ingest.py batch-ht` roots at the same tag (fc51a6a) with the OFF arm's env; the only difference is
PCBR_BGA_MINVIA=1. Per board:
- router-side board.pcbr MINVIA against OFF by record kind (line multisets; a FILL line counts as equal under the 2 nm
  rule: FILL lines that differ are paired in sorted order and each pair must have the same first 3 tokens and every
  integer within 2 nm); every kind that changes, with counts and one example per side. Expected: VIAMIN rows (and the
  BGA package REGION / RPOLY rows the switch writes) only;
- VIAMIN <cid> <sid> <rid> <dia> <drill> rows: count, and per row the BGA region it sits in (REGION <rid> line of the
  MINVIA board: its name, e.g. array:U14), the class (CLASS <cid> line) and the padstack against the class VIARULE;
- the router-side ingest_report.json's bga_minvia (MINVIA side) and the per-class fab_via usable flags;
- board_neck.pcbr (router side) and the judge side's board.pcbr, the same comparison (reported).
Writes <out>/MINVIA_CMP.md / .json.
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


def cmp_pcbr(pa, pb):
    """OFF file pa, MINVIA file pb: changed record kinds (FILL under the 2 nm rule)."""
    A, B = lines(pa), lines(pb)
    if A is None or B is None:
        return {"verdict": "missing", "off": A is not None, "minvia": B is not None}
    if A == B:
        return {"verdict": "identical", "kinds": {}}
    ca, cb = collections.Counter(A), collections.Counter(B)
    oa, ob = ca - cb, cb - ca
    kinds = {}
    for side, o in (("off", oa), ("minvia", ob)):
        for ln, n in o.items():
            t = (ln.split() or ["(blank)"])[0]
            r = kinds.setdefault(t, {"off": 0, "minvia": 0, "ex_off": None, "ex_minvia": None})
            r[side] += n
            r["ex_" + side] = r["ex_" + side] or ln[:200]
    res = {}
    if "FILL" in kinds:
        fa = sorted(ln for ln in oa.elements() if ln.startswith("FILL"))
        fb = sorted(ln for ln in ob.elements() if ln.startswith("FILL"))
        if len(fa) == len(fb) and all(fill_equal(a, b) for a, b in zip(fa, fb)):
            res["fill_relaxed"] = len(fa)
            del kinds["FILL"]
    res["kinds"] = kinds
    res["verdict"] = ("changed: " + ", ".join("%s -%d +%d" % (t, r["off"], r["minvia"]) for t, r in sorted(kinds.items()))
                      if kinds else "identical apart from FILL within 2 nm")
    if res.get("fill_relaxed"):
        res["verdict"] += " (FILL within 2 nm on %d lines)" % res["fill_relaxed"]
    return res


def viamin_rows(p):
    L = lines(p) or []
    reg = {}
    cls = {}
    vrule = collections.defaultdict(list)
    out = []
    for ln in L:
        t = ln.split()
        if not t:
            continue
        if t[0] == "REGION" and len(t) >= 5:
            reg[t[1]] = " ".join(t[2:])
        elif t[0] == "CLASS" and len(t) >= 3:
            cls[t[1]] = t[2]
        elif t[0] == "VIARULE" and len(t) >= 2:
            vrule[t[1]].append(" ".join(t[1:]))
    for ln in L:
        t = ln.split()
        if t[:1] == ["VIAMIN"] and len(t) >= 6:
            cid, sid, rid, dia, drill = t[1:6]
            out.append({"cid": cid, "class": cls.get(cid), "sid": sid, "rid": rid, "region": reg.get(rid, "(no REGION %s)" % rid),
                        "dia_nm": int(dia), "drill_nm": int(drill), "viarule": vrule.get(cid, [])[:3]})
    return out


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


def main(argv):
    mv, off, out = argv[1], argv[2], argv[3]
    ids = sorted(set(os.listdir(os.path.join(mv, "boards"))) | set(os.listdir(os.path.join(off, "boards"))))
    res = {"minvia": mv, "off": off, "boards": {}}
    md = ["# Min-via S0 boards: PCBR_BGA_MINVIA=1 against classgap_boards_off (same tag, same env otherwise)", "",
          "MINVIA %s, OFF %s" % (mv, off), "",
          "| board | VIAMIN rows | BGA regions holding them (rows) | router board.pcbr MINVIA vs OFF | board_neck.pcbr | judge board.pcbr |",
          "|---|---|---|---|---|---|"]
    for bid in ids:
        e = {}
        for k, sub, fn in (("router", "boards", "board.pcbr"), ("neck", "boards", "board_neck.pcbr"), ("judge", "judge", "board.pcbr")):
            e[k] = cmp_pcbr(os.path.join(off, sub, bid, fn), os.path.join(mv, sub, bid, fn))
        vm = viamin_rows(os.path.join(mv, "boards", bid, "board.pcbr"))
        e["viamin"] = vm
        e["viamin_off"] = len(viamin_rows(os.path.join(off, "boards", bid, "board.pcbr")))
        by_reg = collections.Counter("%s %s" % (r["rid"], r["region"]) for r in vm)
        e["viamin_by_region"] = dict(by_reg)
        try:
            rep = json.load(open(os.path.join(mv, "boards", bid, "ingest_report.json"), encoding="utf-8"))
            e["bga_minvia"] = find_key(rep, "bga_minvia")
            fv = find_key(rep, "fab_via")
            e["fab_via_usable"] = ({c: (v.get("usable") if isinstance(v, dict) else v) for c, v in fv.items()}
                                   if isinstance(fv, dict) else fv)
        except (OSError, ValueError):
            e["bga_minvia"] = "no report"
        res["boards"][bid] = e
        md.append("| %s | %d (OFF %d) | %s | %s | %s | %s |" % (
            bid, len(vm), e["viamin_off"], "; ".join("%s (%d)" % (k, n) for k, n in sorted(by_reg.items())) or "none",
            e["router"]["verdict"], e["neck"]["verdict"], e["judge"]["verdict"]))
    md += ["", "VIAMIN rows (class, span, region, padstack dia / drill nm; the class VIARULE rows):"]
    for bid, e in res["boards"].items():
        for r in e["viamin"]:
            md.append("- %s: class %s (%s) span %s region %s `%s`: %d / %d; VIARULE %s" % (
                bid[:3], r["cid"], r["class"], r["sid"], r["rid"], r["region"], r["dia_nm"], r["drill_nm"], r["viarule"]))
    md += ["", "Changed record kinds (OFF -n, MINVIA +n; one example each):"]
    for bid, e in res["boards"].items():
        for k in ("router", "neck", "judge"):
            for t, r in sorted((e[k].get("kinds") or {}).items()):
                md.append("- %s %s %s: -%d +%d; off `%s`; minvia `%s`" % (bid[:3], k, t, r["off"], r["minvia"], r["ex_off"], r["ex_minvia"]))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "MINVIA_CMP.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out, "MINVIA_CMP.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
