"""M0b calibration on the hard boards (ARCH §5.2 M0b, A8). Owner: B.

Calibration boards are built here, not by S0 (agent A's ingest.py is the production S0): a copy of the
board without its .kicad_dru gives KiCad's implicit own clearances, the .kicad_dru is compiled by
druc.py into CRULE/CTERM records, zone fills as saved become `CU Z` copper (FORMAT.md Change 2026-11-14b).

Modes (KiCad python = C:\\Users\\notin\\pcb-route-data\\KiCad9\\bin\\python.exe, venv = pcb-route-data\\venv):
  export   <board.kicad_pcb> <outdir> [--dru path]   KiCad py: board.part, routes.part, fills.json, items.json
  finalize <outdir> [--cell 2000000]                 venv: zone fills clipped to cells -> board.pcbr, human.routes
  check    <outdir>                                  venv: pcbr check -> check_human.txt
  k0       <outdir> <k0_board_dir>                   venv: per-stub agreement with K0's mut DRC (pairs_result.json)
"""
import fnmatch
import json
import math
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import druc  # noqa: E402

ROUTER = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(ROUTER), "harness")
PCBR = os.path.join(ROUTER, "rs", "target", "release", "pcbr.exe")
MAXERR = 1000   # nm, ERROR_OUTSIDE polygonisation
BOARD_MAXERR = [5000]  # the board's m_MaxError (set by export_hard): KiCad's own polygonisation of chamfered pads
FINE_ERR = 50          # nm, custom pads (exact primitives in KiCad's DRC)
SAG_TRACK = 100  # nm, chord sagitta for human arcs
SAG_EDGE = 1000


def enc(s):
    if s == "":
        return "%"
    out = []
    for c in s.encode("utf-8"):
        out.append(chr(c) if 0x21 <= c <= 0x7E and c != 0x25 else "%%%02X" % c)
    return "".join(out)


def fnv1a64(data):
    h = 0xcbf29ce484222325
    for c in data:
        h ^= c
        h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % h


def even_up(x):
    x = int(x)
    return x + (x & 1)


def ceil_half(d):
    return (int(d) + 1) // 2


def arc_points(sx, sy, mx, my, ex, ey, sag):
    ax, ay, bx, by, cx, cy = map(float, (sx, sy, mx, my, ex, ey))
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return [(int(sx), int(sy)), (int(ex), int(ey))], 0
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    R = math.hypot(ax - ux, ay - uy)
    a0 = math.atan2(ay - uy, ax - ux)
    a1 = math.atan2(by - uy, bx - ux)
    a2 = math.atan2(cy - uy, cx - ux)

    def norm(a):
        while a < 0:
            a += 2 * math.pi
        while a >= 2 * math.pi:
            a -= 2 * math.pi
        return a
    s1, s2 = norm(a1 - a0), norm(a2 - a0)
    sweep = s2 if s1 <= s2 else s2 - 2 * math.pi
    if abs(sweep) < 1e-12:
        sweep = 2 * math.pi
    phi_max = 2 * math.acos(max(-1.0, 1 - sag / R)) if R > sag else math.pi
    n = max(1, int(math.ceil(abs(sweep) / phi_max)))
    pts = [(int(round(ux + R * math.cos(a0 + sweep * i / n))), int(round(uy + R * math.sin(a0 + sweep * i / n)))) for i in range(n + 1)]
    pts[0], pts[-1] = (int(sx), int(sy)), (int(ex), int(ey))
    return pts, int(math.ceil(R * (1 - math.cos(abs(sweep) / n / 2)))) + 1


def rot(x, y, deg):
    if deg % 360 == 0:
        return x, y
    if deg % 360 == 90:
        return y, -x
    if deg % 360 == 180:
        return -x, -y
    if deg % 360 == 270:
        return -y, x
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def ps_rings(ps):
    """SHAPE_POLY_SET -> [[outer, hole, ...], ...]."""
    out = []
    for i in range(ps.OutlineCount()):
        ol = ps.Outline(i)
        rings = [[(ol.CPoint(j).x, ol.CPoint(j).y) for j in range(ol.PointCount())]]
        for h in range(ps.HoleCount(i)):
            hl = ps.Hole(i, h)
            rings.append([(hl.CPoint(j).x, hl.CPoint(j).y) for j in range(hl.PointCount())])
        if len(rings[0]) >= 3:
            out.append([r for r in rings if len(r) >= 3])
    return out


def poly_tok(rings):
    toks = [str(len(rings))]
    for rg in rings:
        toks.append(str(len(rg)))
        for x, y in rg:
            toks += [str(int(x)), str(int(y))]
    return " ".join(toks)


def shape_tok_rings(rings, r):
    if len(rings) == 1:
        toks = ["P", str(r), str(len(rings[0]))]
        for x, y in rings[0]:
            toks += [str(x), str(y)]
        return " ".join(toks)
    return "G %d %s" % (r, poly_tok(rings))


def pad_shapes(p, L, grow, pcbnew):
    shp = p.GetShape(L)
    sz = p.GetSize(L)
    off = p.GetOffset(L)
    deg = p.GetOrientation().AsDegrees()
    card = abs(deg - round(deg / 90.0) * 90) < 1e-9
    ox, oy = rot(off.x, off.y, deg)
    cx, cy = p.GetPosition().x + ox, p.GetPosition().y + oy
    bump = 0 if card else 1
    if shp == pcbnew.PAD_SHAPE_CIRCLE or (shp == pcbnew.PAD_SHAPE_OVAL and sz.x == sz.y):
        return ["C %d %d %d" % (round(cx), round(cy), ceil_half(sz.x) + grow + bump)]
    if shp == pcbnew.PAD_SHAPE_OVAL:
        w, h = sz.x, sz.y
        if w > h:
            hx, hy, r = (w - h) / 2.0, 0.0, ceil_half(h)
        else:
            hx, hy, r = 0.0, (h - w) / 2.0, ceil_half(w)
        ax, ay = rot(-hx, -hy, deg)
        bx, by = rot(hx, hy, deg)
        return ["K %d %d %d %d %d" % (round(cx + ax), round(cy + ay), round(cx + bx), round(cy + by), r + grow + bump)]
    if shp in (pcbnew.PAD_SHAPE_RECTANGLE, pcbnew.PAD_SHAPE_ROUNDRECT):
        rr = int(p.GetRoundRectCornerRadius(L)) if shp == pcbnew.PAD_SHAPE_ROUNDRECT else 0
        hx, hy = sz.x / 2.0 - rr, sz.y / 2.0 - rr
        if hx < 0 or hy < 0:
            rr = int(min(sz.x, sz.y) // 2)
            hx, hy = max(0.0, sz.x / 2.0 - rr), max(0.0, sz.y / 2.0 - rr)
        half_odd = (sz.x % 2) or (sz.y % 2)
        pts = []
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = rot(sx * hx, sy * hy, deg)
            pts.append((round(cx + x), round(cy + y)))
        extra = bump + (1 if half_odd else 0)
        if hx == 0 and hy == 0:
            return ["C %d %d %d" % (pts[0][0], pts[0][1], rr + grow + extra)]
        if hx == 0 or hy == 0:
            return ["K %d %d %d %d %d" % (pts[0][0], pts[0][1], pts[2][0], pts[2][1], rr + grow + extra)]
        toks = ["P", str(rr + grow + extra), "4"]
        for x, y in pts:
            toks += [str(x), str(y)]
        return [" ".join(toks)]
    ps = pcbnew.SHAPE_POLY_SET()
    if shp == pcbnew.PAD_SHAPE_CUSTOM:
        # KiCad's DRC shape of a custom pad = its anchor and primitives as EXACT shapes (PAD::buildEffectiveShape,
        # PCB_SHAPE::MakeEffectiveShapes). TransformShapeToPolygon merges the primitives at the board's maxError (5 µm
        # OSM-L: 6 µm too big with ERROR_OUTSIDE; OrangeCrab U9-19 rect + circle: 0.7 µm too small with ERROR_INSIDE),
        # so the board's maxError is lowered to FINE_ERR here: the polygon is <= 2 x FINE_ERR outside the exact shape.
        ds_ = p.GetBoard().GetDesignSettings()
        old = ds_.m_MaxError
        ds_.m_MaxError = FINE_ERR
        try:
            p.TransformShapeToPolygon(ps, L, 0, FINE_ERR, pcbnew.ERROR_OUTSIDE)
        finally:
            ds_.m_MaxError = old
    elif shp == pcbnew.PAD_SHAPE_CHAMFERED_RECT:
        # KiCad's DRC shape of a chamfered rect IS this polygon (TransformRoundChamferedRectToPolygon, ERROR_INSIDE at
        # the board's maxError: OSM-L U5-9). Round rects stay exact (KiCad: rect + 4 segments of width 2r).
        p.TransformShapeToPolygon(ps, L, 0, BOARD_MAXERR[0], pcbnew.ERROR_INSIDE)
    else:
        p.TransformShapeToPolygon(ps, L, 0, MAXERR, pcbnew.ERROR_OUTSIDE)
    ps.Simplify()
    return [shape_tok_rings(rg, grow + 1) for rg in ps_rings(ps)]


def edge_shapes(g, pcbnew):
    out = []
    S = pcbnew
    st = g.GetShape()

    def seg(a, b_, r=0):
        if a != b_:
            out.append("K %d %d %d %d %d" % (a[0], a[1], b_[0], b_[1], r))
    if st == S.SHAPE_T_SEGMENT:
        seg((g.GetStart().x, g.GetStart().y), (g.GetEnd().x, g.GetEnd().y))
    elif st == S.SHAPE_T_RECTANGLE:
        try:
            cs = [(c.x, c.y) for c in g.GetRectCorners()]
        except Exception:
            s_, e_ = g.GetStart(), g.GetEnd()
            cs = [(s_.x, s_.y), (e_.x, s_.y), (e_.x, e_.y), (s_.x, e_.y)]
        for i in range(4):
            seg(cs[i], cs[(i + 1) % 4])
    elif st == S.SHAPE_T_ARC:
        pts, extra = arc_points(g.GetStart().x, g.GetStart().y, g.GetArcMid().x, g.GetArcMid().y, g.GetEnd().x, g.GetEnd().y, SAG_EDGE)
        for a, b_ in zip(pts[:-1], pts[1:]):
            seg(a, b_, extra)
    elif st == S.SHAPE_T_CIRCLE:
        c = g.GetCenter()
        R = float(g.GetRadius())
        n = max(8, int(math.ceil(2 * math.pi / (2 * math.acos(max(-1.0, 1 - SAG_EDGE / R)))))) if R > SAG_EDGE else 8
        pts = [(int(round(c.x + R * math.cos(2 * math.pi * i / n))), int(round(c.y + R * math.sin(2 * math.pi * i / n)))) for i in range(n)]
        extra = int(math.ceil(R * (1 - math.cos(math.pi / n)))) + 1
        for i in range(n):
            seg(pts[i], pts[(i + 1) % n], extra)
    elif st == S.SHAPE_T_POLY:
        ps = g.GetPolyShape()
        for i in range(ps.OutlineCount()):
            o = ps.Outline(i)
            pts = [(o.CPoint(j).x, o.CPoint(j).y) for j in range(o.PointCount())]
            for j in range(len(pts)):
                seg(pts[j], pts[(j + 1) % len(pts)])
    else:
        try:
            g.RebuildBezierToSegmentsPointsList(MAXERR)
            pts = [(p.x, p.y) for p in g.GetBezierPoints()]
            for a, b_ in zip(pts[:-1], pts[1:]):
                seg(a, b_, 1)
        except Exception:
            print("edge shape skipped", st, file=sys.stderr)
    return out


# ----------------------------------------------------------------------------- export (KiCad python)

def stackup_items(pcb_path):
    """[(layer name, [sublayer thickness nm])] of the file's `(stackup ...)` in order (dielectrics: name 'dielectric N')."""
    import re
    with open(pcb_path, encoding="utf-8", errors="replace") as f:
        txt = f.read()
    i = txt.find("(stackup")
    if i < 0:
        return []
    depth, j = 0, i
    while j < len(txt):
        c = txt[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                break
        elif c == '"':
            j = txt.index('"', j + 1)
        j += 1
    toks = re.findall(r'\(|\)|"[^"]*"|[^\s()]+', txt[i:j + 1])

    def parse(k):
        out = []
        k += 1
        while toks[k] != ")":
            if toks[k] == "(":
                sub, k = parse(k)
                out.append(sub)
            else:
                out.append(toks[k].strip('"'))
                k += 1
        return out, k + 1
    tree, _ = parse(0)
    res = []
    for e in tree[1:]:
        if not isinstance(e, list) or not e or e[0] != "layer":
            continue
        subs = []
        cur = None
        for x in e[2:]:
            if isinstance(x, list) and x and x[0] == "thickness":
                cur = int(round(float(x[1]) * 1e6))
                subs.append(cur)
            elif isinstance(x, list) and x and x[0] == "addsublayer":
                for y in x[1:]:
                    if isinstance(y, list) and y and y[0] == "thickness":
                        subs.append(int(round(float(y[1]) * 1e6)))
        if not subs:
            subs = [0]
        res.append((e[1], subs))
    return res


def pad_cu_clearance(p, Ly, pcbnew, keep):
    """KiCad's copper clearance of a pad. PAD::GetOwnClearance answers the HOLE clearance for an NPTH pad, but the
    copper DRC tests NPTH pad copper with the CLEARANCE constraint (agent A, H02 J18, API.md 11-14; this was M0b §1's
    open J18 case): ask a PTH twin of the pad (kept alive, swig)."""
    if p.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH:
        return int(p.GetOwnClearance(Ly))
    try:
        tw = p.Duplicate(False)
    except TypeError:
        tw = p.Duplicate()
    if hasattr(tw, "Cast"):
        tw = tw.Cast()
    tw.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    keep.append(tw)
    return int(tw.GetOwnClearance(Ly))


def length_rules(b, cu):
    """FORMAT.md Change 2026-11-14b item 16: KiCad 9 matched-length via heights (m_UseHeightForLengthCalcs and
    BOARD_STACKUP::GetLayerDistance between every pair of copper layers, our layer indices)."""
    ds = b.GetDesignSettings()
    out = []
    try:
        use_h = int(bool(ds.m_UseHeightForLengthCalcs))
    except AttributeError:
        use_h = -1
    out.append("RULE len_use_height %d" % use_h)
    try:
        import pcbnew
        # the stack-up is not in the python API (SwigPyObject): parse `(setup (stackup ...))` of the file
        items = []
        for name, subs in stackup_items(b.GetFileName()):
            if name.startswith("dielectric"):
                items.append((int(pcbnew.UNDEFINED_LAYER), subs))
                continue
            lid = int(b.GetLayerID(name))
            if lid < 0 or not pcbnew.IsCopperLayer(lid):
                continue
            items.append((lid, subs))
        if not items:
            raise ValueError("board has no stack-up")

        def dist(a, z):
            # BOARD_STACKUP::GetLayerDistance (KiCad 9.0; GetLayerDistance itself is not in the python API)
            a, z = int(a), int(z)
            if a == z:
                return 0
            if z != int(pcbnew.B_Cu) and (z < a or a == int(pcbnew.B_Cu)):
                a, z = z, a
            total, start, half = 0, False, False
            for lid, subs in items:
                if not start and lid != int(pcbnew.UNDEFINED_LAYER) and lid == a:
                    start, half = True, True
                elif not start:
                    continue
                if start and lid != int(pcbnew.UNDEFINED_LAYER) and lid == z:
                    half = True
                for t in subs:
                    total += t // 2 if half else t
                half = False
                if lid != int(pcbnew.UNDEFINED_LAYER) and lid == z:
                    break
            return total
        for i in range(len(cu)):
            for j in range(i + 1, len(cu)):
                out.append("RULE len_d_%d_%d %d" % (i, j, dist(cu[i], cu[j])))
        for i in range(len(cu)):
            # GetLayerDistance(cu[i], non-copper layer): the stop layer is never met, the sum runs to the stack's end
            total, start = 0, False
            for lid, subs in items:
                if not start and lid == int(cu[i]):
                    start = True
                    total += sum(t // 2 for t in subs)
                    continue
                if start:
                    total += sum(subs)
            out.append("RULE len_tail_%d %d" % (i, total))
    except Exception as e:  # noqa: BLE001
        print("length_rules: no stack-up distances:", e, file=sys.stderr)
    ptd = sum(1 for p in b.GetPads() if p.GetPadToDieLength() != 0)
    out.append("RULE len_pad_to_die_pads %d" % ptd)
    return out


def mode_patch_len(argv):
    """KiCad py: add the item-16 RULE lines to an existing export's board.part (then run finalize again)."""
    pcb, outdir = argv[0], argv[1]
    sys.path.insert(0, HARNESS)
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    b = pcbnew.LoadBoard(pcb)
    cu = list(b.GetEnabledLayers().CuStack())
    new = length_rules(b, cu)
    p = os.path.join(outdir, "board.part")
    with open(p, encoding="ascii") as f:
        lines = [x for x in f.read().split("\n") if not x.startswith("RULE len_")]
    last = max(i for i, x in enumerate(lines) if x.startswith("RULE "))
    lines[last + 1:last + 1] = new
    with open(p, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines))
    print("patched", len(new), "lines;", new[0], new[1] if len(new) > 1 else "", new[-1])


def dec(tok):
    if tok == "%":
        return ""
    b = bytearray()
    i = 0
    while i < len(tok):
        if tok[i] == "%" and i + 3 <= len(tok):
            b.append(int(tok[i + 1:i + 3], 16))
            i += 3
        else:
            b.append(ord(tok[i]))
            i += 1
    return b.decode("utf-8", errors="replace")


def lrule_lines(part_lines, dru_text):
    """LRULE records (FORMAT.md Change 2026-11-14d item 20) from a board.part (LAYER / CLASS / NET records) and the
    .kicad_dru text; net-level literals are evaluated per net as calib_hard export does for CRULE classes."""
    import re
    lnames, cls_name, nets = [], {}, []
    for x in part_lines:
        t = x.split()
        if not t:
            continue
        if t[0] == "LAYER":
            lnames.append(dec(t[3]))
        elif t[0] == "CLASS":
            cls_name[int(t[1])] = dec(t[2])
        elif t[0] == "NET":
            nets.append((int(t[1]), dec(t[2]), int(t[3])))
    nl = len(lnames)
    names = {nm for _, nm, _ in nets}
    rules, unsupported = druc.compile_len_rules(dru_text)
    out = []
    for r in rules:
        ls = druc.layer_set(r["layer"], lnames, nl)
        lstr = "*" if len(ls) == nl else (",".join(str(i) for i in ls) or "-")
        for lits, ft in r["terms"]:
            sel = []
            for nid, name, cid in nets:
                if nid == 0:
                    continue
                cname = re.sub(r":[01]+$", "", cls_name.get(cid, "Default"))
                cons = [x.strip() for x in cname.split(",")]
                m = druc.match_dp_suffix(name)
                dpi = (m[1], m[2] in names) if m else None
                if all(druc.eval_net_atom(k, a, name, cons, dpi) != n for (k, a, n) in lits):
                    sel.append(nid)
            dash = lambda v: "-" if v is None else str(int(v))  # noqa: E731
            out.append("LRULE %d %s %s %s %s %s %s %s %s %d%s" % (
                r["k"], r["type"], lstr, dash(r["min"]), dash(r["max"]), dash(r["opt"]), enc(r["rule"]),
                enc(ft[0]) if ft else "-", enc(ft[1]) if ft else "-", len(sel), "".join(" %d" % n for n in sel)))
    return out, unsupported


def mode_patch_lrule(argv):
    """venv: add LRULE records to an export's board.part (then finalize --reuse)."""
    outdir, dru = argv[0], argv[1]
    p = os.path.join(outdir, "board.part")
    with open(p, encoding="ascii") as f:
        lines = [x for x in f.read().split("\n") if not x.startswith("LRULE ")]
    while lines and lines[-1] == "":
        lines.pop()
    new, uns = lrule_lines(lines, open(dru, encoding="utf-8").read())
    with open(p, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines + new) + "\n")
    print("patched %d LRULE lines; unsupported %r" % (len(new), uns))
    for x in new:
        print("  ", " ".join(x.split()[:10]))


def export_hard(pcb_src, outdir, dru_src=None):
    sys.path.insert(0, HARNESS)
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    import time
    t0 = time.time()
    stem = os.path.splitext(pcb_src)[0]
    dru_path = dru_src or stem + ".kicad_dru"
    dru_text = open(dru_path, encoding="utf-8").read() if os.path.exists(dru_path) else ""
    os.makedirs(outdir, exist_ok=True)
    nd = os.path.join(outdir, "nodru")
    os.makedirs(nd, exist_ok=True)
    shutil.copyfile(pcb_src, os.path.join(nd, "b.kicad_pcb"))
    if os.path.exists(stem + ".kicad_pro"):
        shutil.copyfile(stem + ".kicad_pro", os.path.join(nd, "b.kicad_pro"))
    if os.path.exists(os.path.join(nd, "b.kicad_dru")):
        os.remove(os.path.join(nd, "b.kicad_dru"))
    b = pcbnew.LoadBoard(os.path.join(nd, "b.kicad_pcb"))
    t_load = time.time() - t0
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    BOARD_MAXERR[0] = int(getattr(ds, "m_MaxError", 5000))
    cu = list(b.GetEnabledLayers().CuStack())
    lidx = {int(l): i for i, l in enumerate(cu)}
    nl = len(cu)
    F, B = cu[0], cu[-1]
    lnames = [str(b.GetLayerName(l)) for l in cu]
    L = []
    W = L.append
    W("PCBR 1")
    W("BOARD " + enc(os.path.basename(os.path.dirname(pcb_src)) or "board"))
    W("SOURCE " + enc(pcb_src))
    eps_k = int(ds.GetDRCEpsilon())
    tracks, vias = [], []
    for it in b.GetTracks():
        c = it.GetClass()
        it = it.Cast() if hasattr(it, "Cast") else it
        (vias.append(it) if c == "PCB_VIA" else tracks.append((c, it)))
    rules = [
        ("min_clearance", ds.m_MinClearance), ("min_track_width", ds.m_TrackMinWidth),
        ("min_via_diameter", ds.m_ViasMinSize), ("min_through_drill", ds.m_MinThroughDrill),
        ("min_uvia_diameter", ds.m_MicroViasMinSize), ("min_uvia_drill", ds.m_MicroViasMinDrill),
        ("min_annular", getattr(ds, "m_ViasMinAnnularWidth", 0)),
        ("copper_edge_clearance", ds.m_CopperEdgeClearance), ("hole_clearance", ds.m_HoleClearance),
        ("hole_to_hole", ds.m_HoleToHoleMin), ("mask_to_copper", getattr(ds, "m_SolderMaskToCopperClearance", 0)),
        ("via_mask_margin", -1), ("eps", min(eps_k // 5, 100)), ("kicad_eps", eps_k), ("human_vias", len(vias)),
    ]
    for k, v in rules:
        W("RULE %s %d" % (k, int(v)))
    for line in length_rules(b, cu):
        W(line)
    pro = stem + ".kicad_pro"
    sev = {}
    if os.path.exists(pro):
        with open(pro, encoding="utf-8") as f:
            sev = json.load(f).get("board", {}).get("design_settings", {}).get("rule_severities", {})
    for k in ("clearance", "hole_clearance", "hole_to_hole", "copper_edge_clearance", "solder_mask_bridge", "track_width",
              "via_diameter", "drill_out_of_range", "annular_width", "items_not_allowed", "shorting_items", "tracks_crossing",
              "starved_thermal"):
        if k in sev:
            W("RULE sev_%s %d" % (k, {"error": 2, "warning": 1, "ignore": 0}.get(sev[k], 2)))
    ltype = {0: "signal", 1: "power", 2: "mixed", 3: "jumper"}
    for i, l in enumerate(cu):
        try:
            t = ltype.get(int(b.GetLayerType(l)), "signal")
        except Exception:
            t = "signal"
        W("LAYER %d %d %s %s S" % (i, int(l), enc(lnames[i]), t))
    spans = [(0, nl - 1, "through")]
    for v in vias:
        vt = v.GetViaType()
        if vt == pcbnew.VIATYPE_THROUGH:
            continue
        top, bot = sorted((lidx[int(v.TopLayer())], lidx[int(v.BottomLayer())]))
        kind = "micro" if vt == pcbnew.VIATYPE_MICROVIA else ("blind" if top == 0 or bot == nl - 1 else "buried")
        if not any(s[0] == top and s[1] == bot for s in spans):
            spans.append((top, bot, kind))
    for i, (t_, b_, k) in enumerate(spans):
        W("SPAN %d %d %d %s" % (i, t_, b_, k))

    # ---- custom rules, net atoms, rule classes
    crules, unsupported = druc.compile_dru(dru_text)
    atoms = sorted({(k, a) for r in crules for t in r["dnf"] for side in ("A", "B") for (k, a, n) in t[side] if k in druc.NET_KINDS})
    nets = [(0, "")]
    for code, net in sorted(b.GetNetInfo().NetsByNetcode().items()):
        if code > 0:
            nets.append((int(code), str(net.GetNetname())))
    code2nid = {code: i for i, (code, _) in enumerate(nets)}
    names = {nm for _, nm in nets}
    sig_cls = {}
    cls_sig = []
    cls_of_net = []
    nc_of_cls = []
    rep_net = []
    for nid, (code, name) in enumerate(nets):
        nc = ns.GetEffectiveNetClass(name)
        cname = str(nc.GetName()) if nid else "Default"
        cons = [x.strip() for x in cname.split(",")]
        m = druc.match_dp_suffix(name) if name else None
        dpi = (m[1], m[2] in names) if m else None
        vals = tuple(druc.eval_net_atom(k, a, name, cons, dpi) for (k, a) in atoms)
        sig = (cname, vals)
        if sig not in sig_cls:
            sig_cls[sig] = len(cls_sig)
            cls_sig.append(sig)
            nc_of_cls.append(nc)
            rep_net.append(code)
        cls_of_net.append(sig_cls[sig])
    by_name = {}
    for s in cls_sig:
        by_name[s[0]] = by_name.get(s[0], 0) + 1
    cls_names = [s[0] if by_name[s[0]] == 1 else s[0] + ":" + "".join("1" if v else "0" for v in s[1]) for s in cls_sig]
    ni = b.GetNetInfo()
    centre = b.GetBoardEdgesBoundingBox().GetCenter()
    keep = []  # synthetic items stay referenced (swig GC pitfall, API.md 2026-11-14 A)

    def synth_track_own(code, Ly):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(centre)
        t.SetEnd(centre + pcbnew.VECTOR2I(1000, 0))
        t.SetLayer(Ly)
        t.SetWidth(200000)
        if code:
            t.SetNet(ni.GetNetItem(code))
        b.Add(t)
        v = int(t.GetOwnClearance(Ly))
        b.Remove(t)
        keep.append(t)
        return v

    def synth_via_own(code):
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(centre)
        if code:
            v.SetNet(ni.GetNetItem(code))
        b.Add(v)
        r = int(v.GetOwnClearance(F))
        b.Remove(v)
        keep.append(v)
        return r

    hclr, eclr, h2h, tmin = int(ds.m_HoleClearance), int(ds.m_CopperEdgeClearance), int(ds.m_HoleToHoleMin), int(ds.m_TrackMinWidth)
    for ci, cname in enumerate(cls_names):
        W("CLASS %d %s %d" % (ci, enc(cname), int(nc_of_cls[ci].GetClearance())))
    pid = 0
    prof, trl = [], []
    for ci in range(len(cls_names)):
        nc = nc_of_cls[ci]
        w_opt = max(even_up(nc.GetTrackWidth()), even_up(tmin))
        per_layer = [synth_track_own(rep_net[ci], Ly) for Ly in cu]
        for clr in sorted(set(per_layer)):
            ls = [str(i) for i, c_ in enumerate(per_layer) if c_ == clr]
            prof.append("PROFILE %d %d %d %d" % (pid, ci, w_opt, clr))
            trl.append("TRACKRULE %d %s 0 %d %d %d %d %d %d -1 %d %d" % (ci, "*" if len(ls) == nl else ",".join(ls), w_opt, w_opt, clr, hclr, eclr, pid, tmin, 1 << 40))
            pid += 1
    L.extend(prof)
    L.extend(trl)
    for ci in range(len(cls_names)):
        nc = nc_of_cls[ci]
        vclr = synth_via_own(rep_net[ci])
        for si, (t_, b_, k) in enumerate(spans):
            dia, drl = (even_up(nc.GetuViaDiameter()), int(nc.GetuViaDrill())) if k == "micro" else (even_up(nc.GetViaDiameter()), int(nc.GetViaDrill()))
            W("VIARULE %d %d 0 %d %d %d %d %d %d" % (ci, si, dia, drl, vclr, hclr, h2h, eclr))

    # ---- regions requested by the conditions
    fps = list(b.GetFootprints())
    all_zones = list(b.Zones())
    for fp in fps:
        all_zones.extend(list(fp.Zones()))
    regions = []
    reg_id = {}

    def region_for(kind, arg):
        key = (kind, arg)
        if key in reg_id:
            return reg_id[key]
        polys, lset = [], "*"
        if kind == "cy":
            for fp in fps:
                if fnmatch.fnmatchcase(str(fp.GetReference()), arg):
                    try:
                        fp.BuildCourtyardCaches()
                    except Exception:
                        pass
                    for cl in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
                        polys.extend(ps_rings(fp.GetCourtyard(cl)))
            mode = "I"
        else:
            lay = set()
            for z in all_zones:
                if z.GetIsRuleArea() and fnmatch.fnmatchcase(str(z.GetZoneName()), arg):
                    polys.extend(ps_rings(z.Outline()))
                    lay |= {lidx[int(x)] for x in z.GetLayerSet().Seq() if int(x) in lidx}
            lset = "*" if len(lay) == nl else (",".join(str(i) for i in sorted(lay)) or "-")
            mode = "E" if kind == "earea" else "I"
        rid = len(regions) + 1
        regions.append((mode, lset, "%s:%s" % (kind, arg), polys))
        reg_id[key] = rid
        return rid

    cr_lines = []
    k_out = 0
    for r in crules:
        lay = druc.layer_set(r["layer"], lnames, nl)
        lset = "*" if len(lay) == nl else (",".join(str(i) for i in lay) or "-")
        terms = []
        for t in r["dnf"]:
            parts, ok = [], True
            for side in ("A", "B"):
                netl = [(k, a, n) for (k, a, n) in t[side] if k in druc.NET_KINDS]
                other = [(k, a, n) for (k, a, n) in t[side] if k not in druc.NET_KINDS]
                if netl:
                    cl = [ci for ci, s in enumerate(cls_sig) if all(s[1][atoms.index((k, a))] != n for (k, a, n) in netl)]
                    if not cl:
                        ok = False
                    ctok = ",".join(str(c) for c in cl)
                else:
                    ctok = "*"
                lits = []
                for (k, a, n) in other:
                    lits.append(("!" if n else "") + ("K" + a if k == "kind" else "R%d" % region_for(k, a)))
                parts.append((ctok, ",".join(lits) or "*"))
            if ok:
                terms.append(parts)
        merged = {}
        for (a_c, a_l), (b_c, b_l) in terms:
            key = (a_l, b_c, b_l)
            if key in merged:
                prev = merged[key]
                merged[key] = "*" if "*" in (prev, a_c) else ",".join(sorted(set(prev.split(",")) | set(a_c.split(",")), key=int))
            else:
                merged[key] = a_c
        if not merged:
            unsupported.append((r["rule"], r["type"], "condition never holds on this board"))
            continue
        f = lambda v: "-" if v is None else str(int(v))  # noqa: E731
        cr_lines.append("CRULE %d %s %s %s %s %s %s" % (k_out, r["type"], lset, f(r["min"]), f(r["opt"]), f(r["max"]), enc(r["rule"])))
        for (a_l, b_c, b_l), a_c in merged.items():
            cr_lines.append("CTERM %d %s %s %s %s" % (k_out, a_c, a_l, b_c, b_l))
        k_out += 1
    W("REGION 0 I * board")
    for i, (mode, lset, name, polys) in enumerate(regions):
        W("REGION %d %s %s %s" % (i + 1, mode, lset, enc(name)))
        for rg in polys:
            W("RPOLY %d %s" % (i + 1, poly_tok(rg)))
    L.extend(cr_lines)

    zone_nets = {int(z.GetNetCode()) for z in all_zones if not z.GetIsRuleArea()}
    for nid, (code, name) in enumerate(nets):
        W("NET 0 % 0 0 X" if nid == 0 else "NET %d %s %d -1 %s" % (nid, enc(name), cls_of_net[nid], "Z" if code in zone_nets else "S"))

    # ---- footprints, pads
    pad_list = [(fi, p) for fi, fp in enumerate(fps) for p in fp.Pads()]
    vip = [0] * len(fps)
    for v in vias:
        pos = v.GetPosition()
        for fi, p in pad_list:
            if p.GetNetCode() == v.GetNetCode() and p.GetNetCode() > 0 and p.HitTest(pos):
                vip[fi] = 1
    for fi, fp in enumerate(fps):
        try:
            nt = 1 if fp.IsNetTie() else 0
        except Exception:
            nt = 0
        W("FP %d %s %d %d %d %s %d %d" % (fi, enc(str(fp.GetReference())), fp.GetPosition().x, fp.GetPosition().y,
                                          int(round(fp.GetOrientation().AsDegrees() * 1000)), "B" if fp.IsFlipped() else "F", vip[fi], nt))
    attr_name = {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_CONN: "conn", pcbnew.PAD_ATTRIB_NPTH: "npth"}
    hole_lines, cu_lines, mask_lines, pad_lines = [], [], [], []
    npth_edges = []
    items = {"T": [], "Tkind": [], "V": [], "PAD": [], "HOLE": [], "EDGE": [], "ZONE": [], "GR": []}
    for pi, (fi, p) in enumerate(pad_list):
        attr = p.GetAttribute()
        nid = code2nid.get(int(p.GetNetCode()), 0)
        dsz = p.GetDrillSize()
        flashed = []
        for Ly in cu:
            if not p.IsOnLayer(Ly):
                continue
            if attr in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH) and not p.FlashLayer(Ly):
                continue
            if attr == pcbnew.PAD_ATTRIB_NPTH:
                sz = p.GetSize(Ly)
                if max(sz.x, sz.y) <= max(dsz.x, dsz.y):
                    continue
            flashed.append(Ly)
        pad_lines.append("PAD %d %d %s %d %d %d %s %s" % (pi, fi, enc(str(p.GetNumber())), nid, p.GetPosition().x, p.GetPosition().y,
                                                          attr_name.get(attr, "smd"), ",".join(str(lidx[int(x)]) for x in flashed) or "-"))
        items["PAD"].append(p.m_Uuid.AsString())
        for Ly in flashed:
            own = pad_cu_clearance(p, Ly, pcbnew, keep)
            for s in pad_shapes(p, Ly, 0, pcbnew):
                cu_lines.append("CU P %d %d %d %d %d %s" % (pi, lidx[int(Ly)], nid, own, hclr, s))
        for Ly, M in ((F, pcbnew.F_Mask), (B, pcbnew.B_Mask)):
            if p.IsOnLayer(M) and Ly in flashed:
                try:
                    m = int(p.GetSolderMaskExpansion(Ly))
                except Exception:
                    m = 0
                for s in pad_shapes(p, Ly, max(m, 0), pcbnew):
                    mask_lines.append("MASK %d %d %s" % (pi, lidx[int(Ly)], s))
        if attr in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH) and dsz.x > 0:
            x0, y0 = p.GetPosition().x, p.GetPosition().y
            if p.GetDrillShape() == pcbnew.PAD_DRILL_SHAPE_CIRCLE or dsz.x == dsz.y:
                hs = "C %d %d %d" % (x0, y0, ceil_half(max(dsz.x, dsz.y)))
            else:
                deg = p.GetOrientation().AsDegrees()
                hx, hy, r = ((dsz.x - dsz.y) / 2.0, 0.0, ceil_half(dsz.y)) if dsz.x > dsz.y else (0.0, (dsz.y - dsz.x) / 2.0, ceil_half(dsz.x))
                ax, ay = rot(-hx, -hy, deg)
                bx, by = rot(hx, hy, deg)
                hs = "K %d %d %d %d %d" % (round(x0 + ax), round(y0 + ay), round(x0 + bx), round(y0 + by), r + 1)
            hole_lines.append("HOLE %d %d %d %d 0 %d %d %d %s" % (len(hole_lines), pi, nid, 1 if attr == pcbnew.PAD_ATTRIB_PTH else 0, nl - 1, hclr, h2h, hs))
            items["HOLE"].append(p.m_Uuid.AsString())
            if attr == pcbnew.PAD_ATTRIB_NPTH and dsz.x != dsz.y:
                # KiCad 9 edge clearance: slotted NPTH holes are board edges (DRC_TEST_PROVIDER_EDGE_CLEARANCE; round
                # NPTH holes are not); measured on TinyFPGA J3 (5 tracks / vias at 0.199-0.378 mm, edge clearance 0.5 mm)
                npth_edges.append((hs, p.m_Uuid.AsString()))
    L.extend(pad_lines)
    L.extend(cu_lines)

    def graphic_items():
        for g in b.GetDrawings():
            yield -1, g
        for fi, fp in enumerate(fps):
            for g in fp.GraphicalItems():
                yield fi, g
            try:
                for fld in fp.GetFields():
                    yield fi, fld
            except Exception:
                pass
    edge_lines = []
    for owner, g in graphic_items():
        try:
            gl = g.GetLayer()
        except Exception:
            continue
        if int(gl) in lidx:
            try:
                if g.GetClass() in ("PCB_FIELD", "FP_TEXT") and hasattr(g, "IsVisible") and not g.IsVisible():
                    continue
                ps = pcbnew.SHAPE_POLY_SET()
                knock = hasattr(g, "IsKnockout") and g.IsKnockout()
                if g.GetClass() in ("PCB_TEXT", "PCB_FIELD", "FP_TEXT") and hasattr(g, "TransformTextToPolySet") and not knock:
                    # copper text: KiCad's DRC shape is the glyph strokes (GetEffectiveTextShape), not the text box
                    # TransformShapeToPolygon gives (OrangeCrab "^_^" on In2.Cu: a GND via in the box, clear of the strokes)
                    g.TransformTextToPolySet(ps, 0, MAXERR, pcbnew.ERROR_OUTSIDE)
                else:
                    g.TransformShapeToPolygon(ps, gl, 0, MAXERR, pcbnew.ERROR_OUTSIDE)
                ps.Simplify()
                code = int(g.GetNetCode()) if hasattr(g, "GetNetCode") else 0
                try:
                    own = int(g.GetOwnClearance(gl))
                except Exception:
                    own = 0
                for rg in ps_rings(ps):
                    L.append("CU G %d %d %d %d %d %s" % (owner, lidx[int(gl)], code2nid.get(code, 0), own, hclr, shape_tok_rings(rg, 1)))
                    items["GR"].append(g.m_Uuid.AsString())
            except Exception as e:
                print("graphic skipped:", e, file=sys.stderr)
        elif int(gl) == int(pcbnew.Edge_Cuts) and g.GetClass() == "PCB_SHAPE":
            for e in edge_shapes(g, pcbnew):
                edge_lines.append(e)
                items["EDGE"].append(g.m_Uuid.AsString())
    for hs, u in npth_edges:
        edge_lines.append(hs)
        items["EDGE"].append(u)
    L.extend(mask_lines)
    L.extend(hole_lines)
    ol = pcbnew.SHAPE_POLY_SET()
    b.GetBoardPolygonOutlines(ol)
    for rg in ps_rings(ol):
        W("OUTLINE " + poly_tok(rg))
    for i, e in enumerate(edge_lines):
        W("EDGE %d %s" % (i, e))
    kid = 0
    for z in all_zones:
        if not z.GetIsRuleArea():
            continue
        def ga(*names):
            for nm in names:
                if hasattr(z, nm):
                    return bool(getattr(z, nm)())
            return False
        flags = ("T" if ga("GetDoNotAllowTracks") else "") + ("V" if ga("GetDoNotAllowVias") else "") + ("P" if ga("GetDoNotAllowPads") else "") + \
                ("Z" if ga("GetDoNotAllowZoneFills", "GetDoNotAllowCopperPour") else "") + ("F" if ga("GetDoNotAllowFootprints") else "")
        zl = [str(lidx[int(x)]) for x in z.GetLayerSet().Seq() if int(x) in lidx]
        if not zl:
            continue
        for rg in ps_rings(z.Outline()):
            W("KEEPOUT %d %s %s %s" % (kid, flags or "-", "*" if len(zl) == nl else ",".join(zl), poly_tok(rg)))
            kid += 1

    # ---- copper zones: ZONE records here, fill pieces in finalize
    conn = {}
    for nm in ("ZONE_CONNECTION_FULL", "ZONE_CONNECTION_THERMAL", "ZONE_CONNECTION_THT_THERMAL", "ZONE_CONNECTION_NONE"):
        if hasattr(pcbnew, nm):
            conn[int(getattr(pcbnew, nm))] = {"ZONE_CONNECTION_FULL": "solid", "ZONE_CONNECTION_THERMAL": "thermal",
                                               "ZONE_CONNECTION_THT_THERMAL": "tht", "ZONE_CONNECTION_NONE": "none"}[nm]
    fills = []
    zone_lines = []
    for z in all_zones:
        if z.GetIsRuleArea():
            continue
        zid = len(fills)
        zl = [x for x in z.GetLayerSet().CuStack() if int(x) in lidx]
        if not zl:
            continue
        nid = code2nid.get(int(z.GetNetCode()), 0)
        own = {lidx[int(x)]: int(z.GetOwnClearance(x)) for x in zl}
        zone_lines.append("ZONE %d %d %s %d %d %d %s %d %d 2" % (
            zid, nid, "*" if len(zl) == nl else ",".join(str(lidx[int(x)]) for x in zl), int(z.GetAssignedPriority()),
            max(own.values()), int(z.GetMinThickness()), conn.get(int(z.GetPadConnection()), "thermal"),
            int(z.GetThermalReliefGap()), int(z.GetThermalReliefSpokeWidth())))
        for rg in ps_rings(z.Outline()):
            zone_lines.append("ZPOLY %d %s" % (zid, poly_tok(rg)))
        per = {}
        for x in zl:
            fl = z.GetFilledPolysList(x)
            if fl is not None and fl.OutlineCount():
                per[lidx[int(x)]] = ps_rings(fl)
        fills.append({"zid": zid, "net": nid, "clr": own, "fills": per})
        items["ZONE"].append(z.m_Uuid.AsString())
    lr_lines, lr_uns = lrule_lines(L, dru_text)
    if lr_uns:
        print("LRULE not written:", lr_uns, file=sys.stderr)
    with open(os.path.join(outdir, "board.part"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L + zone_lines + lr_lines) + "\n")
    with open(os.path.join(outdir, "fills.json"), "w", encoding="utf-8") as f:
        json.dump({"hclr": hclr, "zones": fills}, f)

    # ---- human routing (SOURCE written by finalize)
    rl = ["STAGE human"]
    skipped = 0
    arc_lines = []
    for c, t in tracks:
        Ly = t.GetLayer()
        if int(Ly) not in lidx:
            continue
        nid = code2nid.get(int(t.GetNetCode()), 0)
        w = int(t.GetWidth())
        uid = t.m_Uuid.AsString()
        if c == "PCB_ARC":
            pts, _ = arc_points(t.GetStart().x, t.GetStart().y, t.GetMid().x, t.GetMid().y, t.GetEnd().x, t.GetEnd().y, SAG_TRACK)
            segs, kind = list(zip(pts[:-1], pts[1:])), "arc"
        else:
            segs, kind = [((t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y))], "seg"
        t_first = len(items["T"])
        for a, bb in segs:
            if a == bb:
                skipped += 1
                continue
            rl.append("T %d %d -1 %d H %d %d %d %d" % (nid, lidx[int(Ly)], w, a[0], a[1], bb[0], bb[1]))
            items["T"].append(uid)
            items["Tkind"].append(kind)
        if kind == "arc" and len(items["T"]) > t_first:
            arc_lines.append("ARC %d %d %d %d" % (t_first, len(items["T"]) - t_first, t.GetMid().x, t.GetMid().y))
    vfl = []
    multi_dia = 0
    for vi, v in enumerate(vias):
        nid = code2nid.get(int(v.GetNetCode()), 0)
        top, bot = sorted((lidx[int(v.TopLayer())], lidx[int(v.BottomLayer())]))
        si = 0 if v.GetViaType() == pcbnew.VIATYPE_THROUGH else next(i for i, s in enumerate(spans) if s[0] == top and s[1] == bot)
        span_layers = [cu[i] for i in range(spans[si][0], spans[si][1] + 1)]
        dias = set()
        for x in span_layers:
            try:
                dias.add(int(v.GetWidth(x)))
            except Exception:
                dias.add(int(v.GetWidth()))
        multi_dia += len(dias) > 1
        fl = [lidx[int(x)] for x in span_layers if v.FlashLayer(x)]
        rl.append("V %d %d %d %d %d %d H" % (nid, si, v.GetPosition().x, v.GetPosition().y, max(dias), int(v.GetDrillValue())))
        if len(fl) != len(span_layers):
            vfl.append("VFLASH %d %s" % (vi, ",".join(str(i) for i in fl) or "-"))
        items["V"].append(v.m_Uuid.AsString())
    rl.extend(arc_lines)
    rl.extend(vfl)
    rl.append("END")
    with open(os.path.join(outdir, "routes.part"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(rl) + "\n")
    items.update({"pcb": pcb_src, "dru": dru_path if dru_text else None, "zero_len_skipped": skipped, "kicad_eps": eps_k, "layers": lnames,
                  "classes": cls_names, "crules": k_out, "regions": [r[2] for r in regions], "unsupported": unsupported,
                  "vias_multi_dia": multi_dia, "vias_unflashed": len(vfl), "load_s": round(t_load, 1), "export_s": round(time.time() - t0, 1)})
    with open(os.path.join(outdir, "items.json"), "w", encoding="utf-8") as f:
        json.dump(items, f)
    print("export ok T %d V %d pads %d zones %d crules %d regions %d unsupported %d classes %d  %.1fs" % (
        len(items["T"]), len(items["V"]), len(pad_list), len(fills), k_out, len(regions), len(unsupported), len(cls_names), time.time() - t0))


# ----------------------------------------------------------------------------- finalize (venv, shapely)

def mode_finalize(argv):
    from shapely import clip_by_rect
    from shapely.geometry import Polygon
    from shapely.validation import make_valid
    outdir = argv[0]
    cell = int(argv[argv.index("--cell") + 1]) if "--cell" in argv else 2000000
    if "--reuse" in argv and os.path.exists(os.path.join(outdir, "board.pcbr")):
        # board.part changed (e.g. patch_len): keep the CU Z pieces of the existing board.pcbr
        with open(os.path.join(outdir, "board.pcbr"), encoding="ascii") as f:
            old = f.read().split("\n")
        zl = [x for x in old if x.startswith("CU Z ")]
        with open(os.path.join(outdir, "board.part"), encoding="ascii") as f:
            base = f.read()
        data = (base + "\n".join(zl) + ("\n" if zl else "") + "END\n").encode("ascii")
        with open(os.path.join(outdir, "board.pcbr"), "wb") as f:
            f.write(data)
        h = fnv1a64(data)
        with open(os.path.join(outdir, "routes.part"), encoding="ascii") as f:
            rp = f.read()
        with open(os.path.join(outdir, "human.routes"), "wb") as f:
            f.write(("PCBR-ROUTES 1\nSOURCE %s\n" % h + rp).encode("ascii"))
        print("finalize --reuse ok: %d zone pieces kept" % len(zl))
        return
    with open(os.path.join(outdir, "fills.json"), encoding="utf-8") as f:
        fz = json.load(f)
    hclr = fz["hclr"]
    out = []
    pieces = 0
    for z in fz["zones"]:
        for ly, polys in z["fills"].items():
            clr = z["clr"][ly]
            for rings in polys:
                try:
                    P = Polygon(rings[0], rings[1:])
                    if not P.is_valid:
                        P = make_valid(P)
                except Exception:
                    continue
                x0, y0, x1, y1 = P.bounds
                for ix in range(int(x0 // cell), int(x1 // cell) + 1):
                    for iy in range(int(y0 // cell), int(y1 // cell) + 1):
                        g = clip_by_rect(P, ix * cell, iy * cell, (ix + 1) * cell, (iy + 1) * cell)
                        if g.is_empty:
                            continue
                        geoms = list(getattr(g, "geoms", [g]))
                        for q in geoms:
                            if q.geom_type != "Polygon" or q.area <= 0:
                                continue
                            rr = []
                            for ring in [q.exterior] + list(q.interiors):
                                pts = []
                                for (x, y) in list(ring.coords)[:-1]:
                                    p_ = (int(round(x)), int(round(y)))
                                    if not pts or pts[-1] != p_:
                                        pts.append(p_)
                                if len(pts) > 1 and pts[0] == pts[-1]:
                                    pts.pop()
                                if len(pts) >= 3:
                                    rr.append(pts)
                            if not rr or len(q.exterior.coords) < 4:
                                continue
                            out.append("CU Z %d %s %d %d %d G 0 %s" % (z["zid"], ly, z["net"], clr, hclr, poly_tok(rr)))
                            pieces += 1
    with open(os.path.join(outdir, "board.part"), encoding="ascii") as f:
        base = f.read()
    data = (base + "\n".join(out) + ("\n" if out else "") + "END\n").encode("ascii")
    with open(os.path.join(outdir, "board.pcbr"), "wb") as f:
        f.write(data)
    h = fnv1a64(data)
    with open(os.path.join(outdir, "routes.part"), encoding="ascii") as f:
        rp = f.read()
    with open(os.path.join(outdir, "human.routes"), "wb") as f:
        f.write(("PCBR-ROUTES 1\nSOURCE %s\n" % h + rp).encode("ascii"))
    print("finalize ok: %d zone pieces, board.pcbr %.1f MB" % (pieces, len(data) / 1e6))


# ----------------------------------------------------------------------------- check / k0 (venv)

def run_pcbr(args):
    p = subprocess.run([PCBR] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout, p.stderr


def parse_viol(text):
    out = []
    for line in text.splitlines():
        if line.startswith("VIOL "):
            t = line.split()
            out.append({"rel": t[1], "a": t[2], "b": t[3], "layer": int(t[4])})
    return out


def label_uuid(items, lbl):
    """VIOL label -> KiCad uuid of the item (T<i>, V<j>, PAD<p>, HOLE<h>, EDGE<e>, ZONE<z>:<sid>, GR..)."""
    import re
    m = re.match(r"^(T|V|PAD|HOLE|EDGE|ZONE|MASK)(\d+)", lbl)
    if not m:
        return None
    k, i = m.group(1), int(m.group(2))
    if k == "MASK":
        k = "PAD"
    arr = items.get(k)
    return arr[i] if arr is not None and i < len(arr) else None


def mode_check(argv):
    d = argv[0]
    import time
    t0 = time.time()
    rc, so, se = run_pcbr(["check", os.path.join(d, "board.pcbr"), os.path.join(d, "human.routes"), "--report", os.path.join(d, "check_human.txt")])
    print(so.strip()[-400:], se.strip()[-400:], "%.1fs" % (time.time() - t0))


def mode_k0(argv):
    d, kd = argv[0], argv[1]
    with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
        items = json.load(f)
    rc, so, se = run_pcbr(["check", os.path.join(d, "board.pcbr"), os.path.join(d, "human.routes"), "--report", os.path.join(d, "check_human.txt")])
    if rc not in (0, 1):
        print("pcbr failed", rc, se[-500:])
        return
    with open(os.path.join(d, "check_human.txt"), encoding="utf-8") as f:
        viol = parse_viol(f.read())
    by_uuid = {}
    for v in viol:
        ua, ub = label_uuid(items, v["a"]), label_uuid(items, v["b"])
        for x, y in ((ua, ub), (ub, ua)):
            if x:
                by_uuid.setdefault(x, []).append((v["rel"], y, v))
    with open(os.path.join(kd, "pairs_result.json"), encoding="utf-8") as f:
        P = json.load(f)
    relmap = {"cu": "clearance", "hole": "hole_clearance", "edge": "copper_edge_clearance"}
    rows = []
    for r in P:
        mine = by_uuid.get(r["stub_uuid"], [])
        want = relmap.get(r["kind"], "clearance")
        ours_f = any(rel == want and other == r["F_uuid"] for rel, other, _ in mine)
        ours_other = sorted({(rel, other) for rel, other, _ in mine if not (rel == want and other == r["F_uuid"])})
        rows.append({"idx": r["idx"], "stratum": r["stratum"], "kind": r["kind"], "fcls": r.get("fcls"), "layer": r["layer"], "sign": r["sign"],
                     "pred": r["pred"], "kicad_req": r.get("kicad_req_nm"), "kicad": bool(r.get("flagged")), "ours": ours_f,
                     "ours_other": ours_other, "kicad_rule": r.get("kicad_rule")})
    agree = sum(1 for x in rows if x["kicad"] == x["ours"])
    fa = [x for x in rows if x["kicad"] and not x["ours"]]
    oo = [x for x in rows if x["ours"] and not x["kicad"]]
    other = [x for x in rows if x["ours_other"]]
    res = {"pairs": len(rows), "agree": agree, "false_accepts": len(fa), "ours_only": len(oo), "stub_other_flags": len(other),
           "fa_rows": fa, "oo_rows": oo, "other_rows": other[:40], "human_viol": len(viol)}
    with open(os.path.join(d, "k0_agreement.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: res[k] for k in ("pairs", "agree", "false_accepts", "ours_only", "stub_other_flags", "human_viol")}))


def main():
    mode, argv = sys.argv[1], sys.argv[2:]
    if mode == "export":
        dru = argv[argv.index("--dru") + 1] if "--dru" in argv else None
        export_hard(argv[0], argv[1], dru)
    elif mode == "patch_len":
        mode_patch_len(argv)
    elif mode == "patch_lrule":
        mode_patch_lrule(argv)
    else:
        {"finalize": mode_finalize, "check": mode_check, "k0": mode_k0}[mode](argv)


if __name__ == "__main__":
    main()
