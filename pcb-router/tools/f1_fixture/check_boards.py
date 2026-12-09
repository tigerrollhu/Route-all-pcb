"""F1 judge fixture: plain-Python check of the synthetic boards (no KiCad, no pcbnew). Judge fixture; not a reading of
any arm.

  venv python -I check_boards.py [<fixture dir>]           (default: this file's folder) -> <fixture>/CHECK.txt

Per case (cases.json):
  - the files' sha256 equal cases.json's;
  - tools\\kpcb_lite.py (the repo's plain-Python reader) parses the board: its nets, pads (shape, size, net) and vias
    are the ones make_boards.py placed;
  - an independent full s-expression read of the file (segments, vias, pads, outline) gives every copper item, and
    the edge-to-edge gap of every pair of items of different nets is recomputed from the file's own mm decimals in
    exact rational arithmetic (square roots to 40 digits): the smallest gap must be the near pair's, equal to
    cases.json gap_exact_nm within 1e-9 nm; the next smallest must be >= max(class clearance, bound) + 7 um, so no
    second pair can fall under any clearance the judge DRC or the KiCad probe of f1_run.py uses;
  - connectivity: every track end lies on a pad or via centre of its net or on another track end of its net, and every
    pad and via has a track of its net (no dangling copper, the board is complete);
  - the copper lies inside Edge.Cuts with >= 0.5 mm to spare (min_copper_edge_clearance);
  - the .kicad_pro: Default class clearance = the case's value, board min clearance 0, no other class.
Exit 0 when every case passes, else 1.
"""
import hashlib
import json
import os
import sys
from decimal import Decimal, getcontext
from fractions import Fraction

getcontext().prec = 40
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # tools\ (kpcb_lite)
import kpcb_lite  # noqa: E402


def sexp(text):
    """Full s-expression read (kpcb_lite's tokenizer, nothing skipped)."""
    stack, cur = [], []
    for m in kpcb_lite.TOK.finditer(text):
        t = m.group(0)
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            done = cur
            cur = stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1].replace('\\"', '"') if t[0] == '"' else t)
    assert not stack, "unbalanced parentheses"
    assert len(cur) == 1, "more than one top-level list"
    return cur[0]


def nm_exact(s):
    """An mm decimal string -> nm as an exact integer (raises if the value is not a whole nm)."""
    d = Decimal(s) * 1000000
    assert d == d.to_integral_value(), "not a whole nm: %s" % s
    return int(d)


def kid(n, name):
    return kpcb_lite.kid(n, name)


def kids(n, name):
    return kpcb_lite.kids(n, name)


def items_of(root):
    """-> segments, vias, pads (absolute), outline lines; each with net, uuid."""
    segs, vias, pads, edges = [], [], [], []
    for s in kids(root, "segment"):
        a, b = kid(s, "start"), kid(s, "end")
        segs.append({"kind": "seg", "a": (nm_exact(a[1]), nm_exact(a[2])), "b": (nm_exact(b[1]), nm_exact(b[2])),
                     "r2": nm_exact(kid(s, "width")[1]), "layer": kid(s, "layer")[1], "net": int(kid(s, "net")[1]),
                     "uuid": kid(s, "uuid")[1]})
    for v in kids(root, "via"):
        at = kid(v, "at")
        vias.append({"kind": "via", "c": (nm_exact(at[1]), nm_exact(at[2])), "r2": nm_exact(kid(v, "size")[1]),
                     "drill": nm_exact(kid(v, "drill")[1]), "layers": kid(v, "layers")[1:],
                     "net": int(kid(v, "net")[1]), "uuid": kid(v, "uuid")[1]})
    for f in kids(root, "footprint"):
        at = kid(f, "at")
        assert len(at) == 3, "footprint rotated"
        fx, fy = nm_exact(at[1]), nm_exact(at[2])
        ref = [p[2] for p in kids(f, "property") if p[1] == "Reference"][0]
        for p in kids(f, "pad"):
            pat, sz = kid(p, "at"), kid(p, "size")
            assert len(pat) == 3 and p[2] == "smd" and p[3] == "rect", "pad not an unrotated SMD rect"
            cx, cy = fx + nm_exact(pat[1]), fy + nm_exact(pat[2])
            w, h = nm_exact(sz[1]), nm_exact(sz[2])
            assert w % 2 == 0 and h % 2 == 0
            pads.append({"kind": "pad", "ref": ref, "c": (cx, cy), "box": (cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2),
                         "layers": kid(p, "layers")[1:], "net": int(kid(p, "net")[1]), "uuid": kid(p, "uuid")[1]})
    for g in kids(root, "gr_line"):
        if kid(g, "layer")[1] == "Edge.Cuts":
            a, b = kid(g, "start"), kid(g, "end")
            edges.append(((nm_exact(a[1]), nm_exact(a[2])), (nm_exact(b[1]), nm_exact(b[2]))))
    return segs, vias, pads, edges


# ------------------------------------------------------------------------------------------------ exact distances

def ps2(p, a, b):
    """Squared distance point p to segment ab, exact (Fraction)."""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L = dx * dx + dy * dy
    t = Fraction(0) if L == 0 else min(Fraction(1), max(Fraction(0), Fraction((p[0] - ax) * dx + (p[1] - ay) * dy, L)))
    ex, ey = p[0] - (ax + t * dx), p[1] - (ay + t * dy)
    return ex * ex + ey * ey


def orient(p, q, r):
    v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (v > 0) - (v < 0)


def seg_cross(a, b, c, d):
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if o1 * o2 < 0 and o3 * o4 < 0:
        return True
    return any(o == 0 and ps2(p, *s) == 0 for o, p, s in ((o1, c, (a, b)), (o2, d, (a, b)), (o3, a, (c, d)), (o4, b, (c, d))))


def ss2(a, b, c, d):
    if seg_cross(a, b, c, d):
        return Fraction(0)
    return min(ps2(a, c, d), ps2(b, c, d), ps2(c, a, b), ps2(d, a, b))


def box_edges(bx):
    x0, y0, x1, y1 = bx
    return [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]


def in_box(p, bx):
    return bx[0] <= p[0] <= bx[2] and bx[1] <= p[1] <= bx[3]


def core(it):
    """-> (type, geometry, radius)."""
    if it["kind"] == "seg":
        return "s", (it["a"], it["b"]), Fraction(it["r2"], 2)
    if it["kind"] == "via":
        return "p", it["c"], Fraction(it["r2"], 2)
    return "b", it["box"], Fraction(0)


def core_d2(x, y):
    (tx, gx, _), (ty, gy, _) = x, y
    if tx > ty:
        (tx, gx), (ty, gy) = (ty, gy), (tx, gx)
    if tx == "b" and ty == "b":
        dx = max(0, gy[0] - gx[2], gx[0] - gy[2])
        dy = max(0, gy[1] - gx[3], gx[1] - gy[3])
        return Fraction(dx * dx + dy * dy)
    if tx == "b" and ty == "p":
        dx = max(0, gx[0] - gy[0], gy[0] - gx[2])
        dy = max(0, gx[1] - gy[1], gy[1] - gx[3])
        return Fraction(dx * dx + dy * dy)
    if tx == "b" and ty == "s":
        if in_box(gy[0], gx) or in_box(gy[1], gx):
            return Fraction(0)
        return min(ss2(gy[0], gy[1], c, d) for c, d in box_edges(gx))
    if tx == "p" and ty == "p":
        return Fraction((gx[0] - gy[0]) ** 2 + (gx[1] - gy[1]) ** 2)
    if tx == "p" and ty == "s":
        return ps2(gx, *gy)
    return ss2(gx[0], gx[1], gy[0], gy[1])  # s, s


def fsqrt(f):
    return (Decimal(f.numerator) / Decimal(f.denominator)).sqrt() if f else Decimal(0)


def gap(x, y):
    cx, cy = core(x), core(y)
    r = cx[2] + cy[2]
    return fsqrt(core_d2(cx, cy)) - Decimal(r.numerator) / Decimal(r.denominator)


def on_cu(it, layer="F.Cu"):
    if it["kind"] == "seg":
        return it["layer"] == layer
    return layer in it["layers"] or "*.Cu" in it["layers"]


# ------------------------------------------------------------------------------------------------ the check

def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def check_case(fx, c):
    bad, info = [], {}
    pcb, pro = os.path.join(fx, c["pcb"]), os.path.join(fx, c["pro"])
    if sha(pcb) != c["pcb_sha256"] or sha(pro) != c["pro_sha256"]:
        bad.append("sha256 differs from cases.json")
    text = open(pcb, encoding="utf-8").read()
    if "\r" in text:
        bad.append("CR in the board file")
    root = sexp(text)
    assert root[0] == "kicad_pcb" and kid(root, "version")[1] == "20241229"
    kb = kpcb_lite.Board(pcb)  # the repo's reader
    segs, vias, pads, edges = items_of(root)
    kp = sorted((p.fp["ref"], p.shape, p.w, p.h, p.net, int(round(p.x)), int(round(p.y))) for p in kb.pads)
    mp = sorted((p["ref"], "rect", p["box"][2] - p["box"][0], p["box"][3] - p["box"][1], p["net"], p["c"][0], p["c"][1])
                for p in pads)
    if kp != mp:
        bad.append("kpcb_lite pads differ: %s vs %s" % (kp, mp))
    if sorted((v["x"], v["y"], v["dia"], v["net"]) for v in kb.vias) != sorted(v["c"] + (v["r2"], v["net"]) for v in vias):
        bad.append("kpcb_lite vias differ")
    if kb.nets != {0: "", 1: "F1_A", 2: "F1_B"} or kb.cu != ["F.Cu", "B.Cu"]:
        bad.append("kpcb_lite nets / layers: %s %s" % (kb.nets, kb.cu))
    uu = [x["uuid"] for x in segs + vias + pads]
    if len(set(uu)) != len(uu):
        bad.append("duplicate uuids")
    # every pair of copper items of different nets on F.Cu (all copper here is F.Cu; the via spans F.Cu and B.Cu)
    allit = [x for x in segs + vias + pads if on_cu(x)]
    pairs = []
    for i in range(len(allit)):
        for j in range(i + 1, len(allit)):
            x, y = allit[i], allit[j]
            if x["net"] != y["net"]:
                pairs.append((gap(x, y), x["uuid"], y["uuid"]))
    pairs.sort()
    g0, u0, u1 = pairs[0]
    want = Decimal(c["gap_exact_nm"])
    info["min_gap_nm"] = str(g0.quantize(Decimal("1e-12")))
    info["min_pair_is_near_pair"] = {u0, u1} == set(c["near_pair_uuids"])
    info["second_gap_nm"] = str(pairs[1][0].quantize(Decimal("1e-3"))) if len(pairs) > 1 else None
    if not info["min_pair_is_near_pair"]:
        bad.append("the closest pair is not the near pair")
    if abs(g0 - want) > Decimal("1e-9"):
        bad.append("min gap %s != cases.json %s" % (g0, want))
    if g0 - Decimal(c["intended_gap_nm"]) < 0 or g0 - Decimal(c["intended_gap_nm"]) > Decimal("1e-5"):
        bad.append("residual outside [0, 1e-5) nm")
    lim = max(c["class_clearance_nm"], c["bound_nm"]) + 7000
    if len(pairs) > 1 and pairs[1][0] < lim:
        bad.append("second pair at %s nm < %d nm" % (pairs[1][0], lim))
    # connectivity: track ends on a same-net pad / via centre or another same-net track end; every pad / via used
    ends = {}
    for s in segs:
        for p in (s["a"], s["b"]):
            ends.setdefault((s["net"], p), []).append(s["uuid"])
    anchors = {(p["net"], p["c"]) for p in pads} | {(v["net"], v["c"]) for v in vias}
    for (net, p), us in ends.items():
        if (net, p) not in anchors and len(us) < 2:
            bad.append("dangling track end at %s (net %d)" % (p, net))
    for a in anchors:
        if a not in ends:
            bad.append("pad / via without a track at %s (net %d)" % (a[1], a[0]))
    # outline and edge margin
    xs = [e[0][0] for e in edges] + [e[1][0] for e in edges]
    ys = [e[0][1] for e in edges] + [e[1][1] for e in edges]
    ox0, ox1, oy0, oy1 = min(xs), max(xs), min(ys), max(ys)
    margin = 500000
    for x in segs:
        r = x["r2"] // 2
        for p in (x["a"], x["b"]):
            if not (ox0 + margin + r <= p[0] <= ox1 - margin - r and oy0 + margin + r <= p[1] <= oy1 - margin - r):
                bad.append("track near the edge")
    for v in vias:
        r = v["r2"] // 2
        if not (ox0 + margin + r <= v["c"][0] <= ox1 - margin - r and oy0 + margin + r <= v["c"][1] <= oy1 - margin - r):
            bad.append("via near the edge")
    for p in pads:
        b = p["box"]
        if not (ox0 + margin <= b[0] and b[2] <= ox1 - margin and oy0 + margin <= b[1] and b[3] <= oy1 - margin):
            bad.append("pad near the edge")
    if len(edges) != 4:
        bad.append("outline is not 4 lines")
    # project
    pj = json.load(open(pro, encoding="utf-8"))
    cl = pj["net_settings"]["classes"]
    if len(cl) != 1 or cl[0]["name"] != "Default" or int(round(cl[0]["clearance"] * 1e6)) != c["class_clearance_nm"]:
        bad.append("project class clearance")
    if pj["board"]["design_settings"]["rules"]["min_clearance"] != 0.0:
        bad.append("board min clearance not 0")
    if pj["meta"]["filename"] != c["case"] + ".kicad_pro":
        bad.append("project meta filename")
    info["items"] = {"segments": len(segs), "vias": len(vias), "pads": len(pads)}
    return bad, info


def main(argv):
    fx = os.path.abspath(argv[1]) if len(argv) > 1 else HERE
    meta = json.load(open(os.path.join(fx, "cases.json"), encoding="utf-8"))
    out, nbad = [], 0
    out.append("F1 judge fixture: plain-Python board check (%s). kpcb_lite + an exact recomputation from the files." % meta["label"])
    out.append("%-18s %-9s %-14s %-24s %-8s %-14s %s" % ("case", "line", "intended_nm", "min gap from file (nm)",
                                                       "pair ok", "second (nm)", "result"))
    for c in meta["cases"]:
        try:
            bad, info = check_case(fx, c)
        except Exception as ex:  # noqa: BLE001
            bad, info = ["exception %r" % (ex,)], {}
        nbad += bool(bad)
        out.append("%-18s %-9s %-14d %-24s %-8s %-14s %s" % (c["case"], c["line"], c["intended_gap_nm"],
                                                            info.get("min_gap_nm"), info.get("min_pair_is_near_pair"),
                                                            info.get("second_gap_nm"), "ok" if not bad else "BAD: " + "; ".join(bad)))
    out.append("")
    out.append("RESULT: %s (%d of %d cases bad)" % ("ALL OK" if not nbad else "BAD", nbad, len(meta["cases"])))
    with open(os.path.join(fx, "CHECK.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out))
    return 0 if not nbad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
