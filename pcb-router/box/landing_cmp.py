"""Landing test of PCBR_ROLES=merged against L0's NEW arm, S0 half (LAYERS_MERGED.md 1.8 item 3; owner: G).

  python3 landing_cmp.py <L0 NEW set dir> <merged S0 dir> <out.json>
  python3 landing_cmp.py <L0 NEW set dir> <dir A> <dir B> <out.json>     (A against B; boards from L0 NEW's rows)

Every PW-679 board without an inner copper layer (row field layers <= 2 in L0 NEW's row): board.pcbr byte-identical,
raw, no normalisation. <merged S0 dir>/<id>/board.pcbr (ingest.py batch layout) or <merged S0 dir>/boards/<id>/board.pcbr.
A difference is listed with the first differing line and its record. A missing file on either side is "missing",
never a pass. The PW-M half (S3 / S5 route files) is box/route_gate.py.
"""
import json
import os
import sys


def find(d, bid, name):
    for p in (os.path.join(d, bid, name), os.path.join(d, "boards", bid, name)):
        if os.path.exists(p):
            return p
    return None


def rows(d):
    out = {}
    with open(os.path.join(d, "rows.jsonl"), encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return out


def cmp_file(pa, pb):
    if not pa or not pb:
        return {"verdict": "missing", "ref": pa, "merged": pb}
    with open(pa, "rb") as f:
        A = f.read()
    with open(pb, "rb") as f:
        B = f.read()
    if A == B:
        return {"verdict": "identical", "bytes": len(A)}
    la, lb = A.split(b"\n"), B.split(b"\n")
    k = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
    a = la[k].decode("ascii", "replace") if k < len(la) else "(end)"
    b = lb[k].decode("ascii", "replace") if k < len(lb) else "(end)"
    rec = (a.split() or ["?"])[0] if a != "(end)" else (b.split() or ["?"])[0]
    return {"verdict": "differs", "line": k + 1, "record": rec, "ref": a[:200], "merged": b[:200], "lines": [len(la), len(lb)]}


def main(argv):
    # landing_cmp.py <L0 NEW set> <merged S0 dir> <out.json>             : merged against L0 NEW
    # landing_cmp.py <L0 NEW set> <dir A> <dir B> <out.json>             : A against B, boards picked from L0 NEW's rows
    if len(argv) == 5:
        sel, ref, new, out = argv[1:5]
    else:
        sel, new, out = argv[1:4]
        ref = sel
    R = rows(sel)
    ids = sorted(i for i, r in R.items() if r.get("layers") is not None and int(r["layers"]) <= 2)
    res = {"ids_from": sel, "ref": ref, "merged": new, "rule": "board.pcbr raw byte-identical, boards with layers <= 2 in the L0 NEW rows",
           "boards": {i: cmp_file(find(ref, i, "board.pcbr"), find(new, i, "board.pcbr")) for i in ids}}
    res["count"] = {k: sum(v["verdict"] == k for v in res["boards"].values()) for k in ("identical", "differs", "missing")}
    res["pass"] = res["count"]["differs"] == 0 and res["count"]["missing"] == 0 and res["count"]["identical"] > 0
    res["differs"] = {i: v for i, v in res["boards"].items() if v["verdict"] != "identical"}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("boards", len(ids), res["count"], "PASS" if res["pass"] else "FAIL")
    for i, v in sorted(res["differs"].items())[:20]:
        print(" ", i, json.dumps(v)[:300])
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
