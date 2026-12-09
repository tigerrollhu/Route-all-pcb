"""Markdown table for via_census.py output (agent H).

  venv python via_census_md.py <census.json> <run_root>   -> prints the table rows
"""
import json
import os
import sys

LABEL = {
    "bus": "single-layer human bus vs our layer bridges",
    "single-layer bridge": "single-layer human net vs our layer bridge (not a bus)",
    "negotiation": "layer changes from congestion negotiation",
    "S5 miss": "S5 viaelim missing removable vias",
    "pad layer": "pad-layer effects (human changes layer at THT pads)",
}


def s3_info(wd):
    st, op = {}, 0
    p = os.path.join(wd, "detail.routes")
    if os.path.exists(p):
        for line in open(p, encoding="ascii", errors="replace"):
            t = line.split()
            if len(t) >= 3 and t[0] == "STAT":
                st[t[1]] = t[2]
            elif t and t[0] == "OPEN":
                op += 1
    return st, op


def primary(r, s3open):
    v3, v5, vh = r["vias_S3"], r["vias_S5"], r["vias_H"]
    if v5 <= vh:
        return "WL", None
    if s3open and v3 <= vh < v5:
        return "other: S3 left nets open, S5 completion adds vias", None
    cv = r.get("cause_vias") or {}
    if not cv:
        return "other", None
    c = max(cv.items(), key=lambda kv: kv[1])[0]
    return LABEL.get(c, c), c


def main():
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    root = sys.argv[2]
    print("| board | layers | vias S3 / S5 / human | WL ratio | S3 open, attempts | primary cause | excess vias by net cause | evidence |")
    print("|---|---|---|---|---|---|---|---|")
    for r in d:
        wd = os.path.join(root, "boards", r["id"])
        st, op = s3_info(wd)
        wr = (r["wl_mm"] or 0) / (r["wl_ref_trim_mm"] or 1)
        cause, key = primary(r, op)
        cv = ", ".join("%s %d" % (k, v) for k, v in sorted((r.get("cause_vias") or {}).items(), key=lambda kv: -kv[1]))
        ev = []
        for k, bt in (r.get("bus_tp") or {}).items():
            if bt["h_vias"] == 0 and len(bt["h_layers"]) == 1:
                ev.append("bus %s (%d nets): human 0 vias on L%d, ours %d; human bus copper vs our other copper: %d conflicts" % (k, bt["nets"], bt["h_layers"][0], bt["ours_vias"], bt["vs_ours"]))
        nb = [e for e in r["excess"] if e.get("bound_bridge")]
        if nb:
            ev.append("%d excess nets are one-layer SMD nets the human keeps on their pad layer" % len(nb))
        s5m = [e for e in r["excess"] if e.get("cause") == "S5 miss"]
        if s5m:
            ev.append("%d nets: human copper fits our context (%s)" % (len(s5m), ", ".join(e["name"] for e in s5m)))
        ex = r["excess"]
        if ex:
            tp = sorted(e["tp"]["vs_ours"] for e in ex)
            ev.append("single-net transplant conflicts with our other nets: median %d over %d excess nets" % (tp[len(tp) // 2], len(ex)))
        print("| %s | %d | %d / %d / %d | %.3f | %d, %s | %s | %s | %s |" % (
            r["id"][:40], r["layers"], r["vias_S3"], r["vias_S5"], r["vias_H"], wr, op, st.get("attempts", "-"), cause, cv or "-", "; ".join(ev) or "-"))


if __name__ == "__main__":
    main()
