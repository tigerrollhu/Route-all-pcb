"""M0a calibration: our checker against KiCad DRC on the human routing (ARCH §5.2 M0a). Owner: B.

Modes (KiCad python = C:\\Users\\notin\\pcb-route-data\\KiCad9\\bin\\python.exe, venv = pcb-route-data\\venv):
  export  <list.json> <outdir> [--ids a,b] [--limit N]   KiCad py: board -> board.pcbr + human.routes + items.json
  check   <outdir>                                        venv: pcbr check on every human.routes -> agreement.json
  plan    <outdir> [--boards N] [--per 50]                venv: mutations per board, packed into far-apart copies
  apply   <outdir>                                        KiCad py: write mutated board copies (mut_<k>.kicad_pcb)
  drc     <outdir>                                        venv: kicad-cli DRC on every copy, one at a time
  compare <outdir> [--table results\\M0a.md]              venv: mutated .routes, pcbr check, compare with KiCad

The converter here is a minimal S0 for PCBWorld boards (no zones, no custom rules) written against FORMAT.md;
py\\ingest.py (agent A) is the production S0.
"""
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(ROUTER), "harness")
PCBR = os.path.join(ROUTER, "rs", "target", "release", "pcbr.exe")
KICAD_BIN = r"C:\Users\notin\pcb-route-data\KiCad9\bin"
KICAD_CLI = os.path.join(KICAD_BIN, "kicad-cli.exe")
MAXERR = 1000  # nm, ERROR_OUTSIDE polygonisation (ARCH §1.2)
SAG = 1000     # nm, max chord sagitta for arcs


# ----------------------------------------------------------------------------- common helpers

def enc(s):
    if s == "":
        return "%"
    out = []
    for c in s.encode("utf-8"):
        if 0x21 <= c <= 0x7E and c != 0x25:
            out.append(chr(c))
        else:
            out.append("%%%02X" % c)
    return "".join(out)


def dec(t):
    if t == "%":
        return ""
    b = bytearray()
    i = 0
    while i < len(t):
        if t[i] == "%" and i + 2 < len(t):
            try:
                b.append(int(t[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        b.extend(t[i].encode("utf-8"))
        i += 1
    return b.decode("utf-8", "replace")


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


def arc_points(sx, sy, mx, my, ex, ey):
    """Chord polyline through start, mid, end with sagitta <= SAG; returns (points, extra radius)."""
    ax, ay, bx, by, cx, cy = map(float, (sx, sy, mx, my, ex, ey))
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return [(sx, sy), (ex, ey)], 0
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
    s1 = norm(a1 - a0)
    s2 = norm(a2 - a0)
    sweep = s2 if s1 <= s2 else s2 - 2 * math.pi
    if abs(sweep) < 1e-12:
        sweep = 2 * math.pi
    # chord count for sagitta R(1 - cos(phi/2)) <= SAG
    phi_max = 2 * math.acos(max(-1.0, 1 - SAG / R)) if R > SAG else math.pi
    n = max(1, int(math.ceil(abs(sweep) / phi_max)))
    pts = []
    for i in range(n + 1):
        a = a0 + sweep * i / n
        pts.append((int(round(ux + R * math.cos(a))), int(round(uy + R * math.sin(a)))))
    pts[0] = (int(sx), int(sy))
    pts[-1] = (int(ex), int(ey))
    sag = R * (1 - math.cos(abs(sweep) / n / 2))
    return pts, int(math.ceil(sag)) + 1


# ----------------------------------------------------------------------------- export (KiCad python)

def export_board(pcb_path, outdir):
    sys.path.insert(0, HARNESS)
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew

    b = pcbnew.LoadBoard(pcb_path)
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    cu = list(b.GetEnabledLayers().CuStack())
    lidx = {int(l): i for i, l in enumerate(cu)}
    nl = len(cu)
    F, B = cu[0], cu[-1]
    lines = []
    W = lines.append
    W("PCBR 1")
    W("BOARD " + enc(os.path.basename(os.path.dirname(pcb_path))))
    W("SOURCE " + enc(pcb_path))

    eps_k = int(ds.GetDRCEpsilon())
    tracks = []
    vias = []
    for it in b.GetTracks():
        c = it.GetClass()
        it = it.Cast() if hasattr(it, "Cast") else it
        if c == "PCB_VIA":
            vias.append(it)
        else:
            tracks.append((c, it))
    human_wl = 0.0
    for c, t in tracks:
        if c == "PCB_ARC":
            human_wl += float(t.GetLength())
        else:
            human_wl += math.hypot(t.GetEnd().x - t.GetStart().x, t.GetEnd().y - t.GetStart().y)

    rules = [
        ("min_clearance", ds.m_MinClearance), ("min_track_width", ds.m_TrackMinWidth),
        ("min_via_diameter", ds.m_ViasMinSize), ("min_through_drill", ds.m_MinThroughDrill),
        ("min_uvia_diameter", ds.m_MicroViasMinSize), ("min_uvia_drill", ds.m_MicroViasMinDrill),
        ("min_annular", getattr(ds, "m_ViasMinAnnularWidth", 0)),
        ("copper_edge_clearance", ds.m_CopperEdgeClearance), ("hole_clearance", ds.m_HoleClearance),
        ("hole_to_hole", ds.m_HoleToHoleMin),
        ("mask_to_copper", getattr(ds, "m_SolderMaskToCopperClearance", 0)),
        ("via_mask_margin", -1),
        ("eps", min(eps_k // 5, 100)), ("kicad_eps", eps_k),
        ("human_vias", len(vias)), ("human_wl", int(round(human_wl))),
    ]
    for k, v in rules:
        W("RULE %s %d" % (k, int(v)))
    # DRC severities from the project file (FORMAT.md Change 2026-11-14): 2 error, 1 warning, 0 ignore
    pro = os.path.splitext(pcb_path)[0] + ".kicad_pro"
    if os.path.exists(pro):
        try:
            with open(pro, encoding="utf-8") as f:
                sev = json.load(f).get("board", {}).get("design_settings", {}).get("rule_severities", {})
            for k in ("clearance", "hole_clearance", "hole_to_hole", "copper_edge_clearance", "solder_mask_bridge", "track_width",
                      "via_diameter", "drill_out_of_range", "annular_width", "items_not_allowed", "shorting_items", "tracks_crossing"):
                if k in sev:
                    W("RULE sev_%s %d" % (k, {"error": 2, "warning": 1, "ignore": 0}.get(sev[k], 2)))
        except Exception as e:
            print("severities not read:", e, file=sys.stderr)

    ltype = {0: "signal", 1: "power", 2: "mixed", 3: "jumper"}
    for i, l in enumerate(cu):
        try:
            t = ltype.get(int(b.GetLayerType(l)), "signal")
        except Exception:
            t = "signal"
        W("LAYER %d %d %s %s %s" % (i, int(l), enc(b.GetLayerName(l)), t, "S"))

    # spans: through + whatever the human used
    spans = [(0, nl - 1, "through")]
    for v in vias:
        vt = v.GetViaType()
        if vt == pcbnew.VIATYPE_THROUGH:
            continue
        top, bot = sorted((lidx[int(v.TopLayer())], lidx[int(v.BottomLayer())]))
        kind = "micro" if vt == pcbnew.VIATYPE_MICROVIA else ("blind" if top == 0 or bot == nl - 1 else "buried")
        if (top, bot, kind) not in spans:
            spans.append((top, bot, kind))
    for i, (t_, b_, k) in enumerate(spans):
        W("SPAN %d %d %d %s" % (i, t_, b_, k))

    # nets and classes
    nets = [(0, "")]
    code2nid = {0: 0}
    for code, net in sorted(b.GetNetInfo().NetsByNetcode().items()):
        if code <= 0:
            continue
        code2nid[int(code)] = len(nets)
        nets.append((int(code), str(net.GetNetname())))
    cls_names = ["Default"]
    cls_of_net = [0] * len(nets)
    nc_obj = {}
    rep_net = {}
    for nid, (code, name) in enumerate(nets):
        if nid == 0:
            continue
        nc = ns.GetEffectiveNetClass(name)
        cname = str(nc.GetName())
        if cname not in cls_names:
            cls_names.append(cname)
        ci = cls_names.index(cname)
        cls_of_net[nid] = ci
        nc_obj.setdefault(ci, nc)
        rep_net.setdefault(ci, code)
    if 0 not in nc_obj:
        nc_obj[0] = ns.GetDefaultNetclass() if hasattr(ns, "GetDefaultNetclass") else list(nc_obj.values())[0]

    ni = b.GetNetInfo()
    centre = b.GetBoardEdgesBoundingBox().GetCenter()

    def synth_track_own(code, L):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(centre)
        t.SetEnd(centre + pcbnew.VECTOR2I(1000, 0))
        t.SetLayer(L)
        t.SetWidth(200000)
        if code:
            t.SetNet(ni.GetNetItem(code))
        b.Add(t)
        v = int(t.GetOwnClearance(L))
        b.Remove(t)
        return v

    def synth_via_own(code):
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(centre)
        if code:
            v.SetNet(ni.GetNetItem(code))
        b.Add(v)
        r = int(v.GetOwnClearance(F))
        b.Remove(v)
        return r

    hclr = int(ds.m_HoleClearance)
    eclr = int(ds.m_CopperEdgeClearance)
    h2h = int(ds.m_HoleToHoleMin)
    tmin = int(ds.m_TrackMinWidth)
    for ci, cname in enumerate(cls_names):
        W("CLASS %d %s" % (ci, enc(cname)))
    rows = []
    for ci in range(len(cls_names)):
        nc = nc_obj.get(ci, nc_obj[0])
        code = rep_net.get(ci, 0)
        w_opt = max(even_up(nc.GetTrackWidth()), even_up(tmin))
        per_layer = [synth_track_own(code, L) for L in cu]
        rows.append((ci, w_opt, per_layer))
    pid = 0
    prof_lines = []
    tr_lines = []
    for ci, w_opt, per_layer in rows:
        for clr in sorted(set(per_layer)):
            ls = [str(i) for i, c in enumerate(per_layer) if c == clr]
            lset = "*" if len(ls) == nl else ",".join(ls)
            prof_lines.append("PROFILE %d %d %d %d" % (pid, ci, w_opt, clr))
            # router window [opt, opt]; appended DRC window [board min, unbounded]
            tr_lines.append("TRACKRULE %d %s 0 %d %d %d %d %d %d -1 %d %d" % (ci, lset, w_opt, w_opt, clr, hclr, eclr, pid, tmin, 1 << 40))
            pid += 1
    lines.extend(prof_lines)
    lines.extend(tr_lines)
    for ci in range(len(cls_names)):
        nc = nc_obj.get(ci, nc_obj[0])
        vclr = synth_via_own(rep_net.get(ci, 0))
        for si, (t_, b_, k) in enumerate(spans):
            if k == "micro":
                dia, drl = even_up(nc.GetuViaDiameter()), int(nc.GetuViaDrill())
            else:
                dia, drl = even_up(nc.GetViaDiameter()), int(nc.GetViaDrill())
            W("VIARULE %d %d 0 %d %d %d %d %d %d" % (ci, si, dia, drl, vclr, hclr, h2h, eclr))
    W("REGION 0 I * board")

    zone_nets = set()
    for z in b.Zones():
        if not z.GetIsRuleArea():
            zone_nets.add(int(z.GetNetCode()))
    for nid, (code, name) in enumerate(nets):
        if nid == 0:
            W("NET 0 % 0 0 X")
        else:
            W("NET %d %s %d %d %s" % (nid, enc(name), cls_of_net[nid], 0 if not vias else -1, "Z" if code in zone_nets else "S"))

    # footprints, pads
    fps = list(b.GetFootprints())
    pad_list = []
    vip = [0] * len(fps)
    for fi, fp in enumerate(fps):
        for p in fp.Pads():
            pad_list.append((fi, p))
    for v in vias:
        pos = v.GetPosition()
        for fi, p in pad_list:
            if p.GetNetCode() == v.GetNetCode() and p.GetNetCode() > 0 and p.HitTest(pos):
                vip[fi] = 1
    for fi, fp in enumerate(fps):
        W("FP %d %s %d %d %d %s %d" % (fi, enc(str(fp.GetReference())), fp.GetPosition().x, fp.GetPosition().y,
                                       int(round(fp.GetOrientation().AsDegrees() * 1000)), "B" if fp.IsFlipped() else "F", vip[fi]))
    attr_name = {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_CONN: "conn", pcbnew.PAD_ATTRIB_NPTH: "npth"}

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

    def ps_shapes(ps, r=0):
        out = []
        for i in range(ps.OutlineCount()):
            ol = ps.Outline(i)
            ring = [(ol.CPoint(j).x, ol.CPoint(j).y) for j in range(ol.PointCount())]
            holes = []
            for h in range(ps.HoleCount(i)):
                hl = ps.Hole(i, h)
                holes.append([(hl.CPoint(j).x, hl.CPoint(j).y) for j in range(hl.PointCount())])
            if len(ring) < 3:
                continue
            if holes:
                toks = ["G", str(r), str(1 + len(holes))]
                for rg in [ring] + holes:
                    toks.append(str(len(rg)))
                    for x, y in rg:
                        toks += [str(x), str(y)]
                out.append(" ".join(toks))
            else:
                toks = ["P", str(r), str(len(ring))]
                for x, y in ring:
                    toks += [str(x), str(y)]
                out.append(" ".join(toks))
        return out

    def pad_shapes(p, L, grow=0):
        """Exact primitives of pad p on copper layer L, grown by `grow` (mask margin)."""
        shp = p.GetShape(L)
        sz = p.GetSize(L)
        off = p.GetOffset(L)
        deg = p.GetOrientation().AsDegrees()
        card = abs(deg - round(deg / 90.0) * 90) < 1e-9
        ox, oy = rot(off.x, off.y, deg)
        cx, cy = p.GetPosition().x + ox, p.GetPosition().y + oy
        bump = 0 if card else 1
        if shp == pcbnew.PAD_SHAPE_CIRCLE:
            return ["C %d %d %d" % (round(cx), round(cy), ceil_half(sz.x) + grow + bump)]
        if shp == pcbnew.PAD_SHAPE_OVAL:
            w, h = sz.x, sz.y
            if w == h:
                return ["C %d %d %d" % (round(cx), round(cy), ceil_half(w) + grow + bump)]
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
        p.TransformShapeToPolygon(ps, L, 0, MAXERR, pcbnew.ERROR_OUTSIDE)
        ps.Simplify()
        return ps_shapes(ps, grow + 1)

    nets_code = {code: nid for code, nid in code2nid.items()}
    hole_lines = []
    cu_lines = []
    mask_lines = []
    pad_lines = []
    for pi, (fi, p) in enumerate(pad_list):
        attr = p.GetAttribute()
        nid = nets_code.get(int(p.GetNetCode()), 0)
        flashed = []
        ds_ = p.GetDrillSize()
        for L in cu:
            if not p.IsOnLayer(L):
                continue
            if attr in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH) and not p.FlashLayer(L):
                continue
            if attr == pcbnew.PAD_ATTRIB_NPTH:
                sz = p.GetSize(L)
                if max(sz.x, sz.y) <= max(ds_.x, ds_.y):
                    continue
            flashed.append(L)
        lset = ",".join(str(lidx[int(L)]) for L in flashed) if flashed else "-"
        pad_lines.append("PAD %d %d %s %d %d %d %s %s" % (pi, fi, enc(str(p.GetNumber())), nid, p.GetPosition().x, p.GetPosition().y,
                                                          attr_name.get(attr, "smd"), lset))
        for L in flashed:
            own = int(p.GetOwnClearance(L))
            for s in pad_shapes(p, L):
                cu_lines.append("CU P %d %d %d %d %d %s" % (pi, lidx[int(L)], nid, own, hclr, s))
        for L, M in ((F, pcbnew.F_Mask), (B, pcbnew.B_Mask)):
            if p.IsOnLayer(M) and L in flashed:
                try:
                    m = int(p.GetSolderMaskExpansion(L))
                except Exception:
                    m = 0
                try:
                    for s in pad_shapes(p, L, max(m, 0)):
                        mask_lines.append("MASK %d %d %s" % (pi, lidx[int(L)], s))
                except Exception:
                    pass
        if attr in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH) and ds_.x > 0:
            x0, y0 = p.GetPosition().x, p.GetPosition().y
            if p.GetDrillShape() == pcbnew.PAD_DRILL_SHAPE_CIRCLE or ds_.x == ds_.y:
                hs = "C %d %d %d" % (x0, y0, ceil_half(max(ds_.x, ds_.y)))
            else:
                deg = p.GetOrientation().AsDegrees()
                if ds_.x > ds_.y:
                    hx, hy, r = (ds_.x - ds_.y) / 2.0, 0.0, ceil_half(ds_.y)
                else:
                    hx, hy, r = 0.0, (ds_.y - ds_.x) / 2.0, ceil_half(ds_.x)
                ax, ay = rot(-hx, -hy, deg)
                bx, by = rot(hx, hy, deg)
                hs = "K %d %d %d %d %d" % (round(x0 + ax), round(y0 + ay), round(x0 + bx), round(y0 + by), r + 1)
            hole_lines.append("HOLE %d %d %d %d 0 %d %d %d %s" % (len(hole_lines), pi, nid, 1 if attr == pcbnew.PAD_ATTRIB_PTH else 0,
                                                                  nl - 1, hclr, h2h, hs))
    lines.extend(pad_lines)
    lines.extend(cu_lines)

    # copper graphics and texts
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
    n_gr = 0
    edge_lines = []
    for owner, g in graphic_items():
        try:
            gl = g.GetLayer()
        except Exception:
            continue
        if int(gl) in lidx:
            try:
                if hasattr(g, "IsVisible") and g.GetClass() in ("PCB_FIELD", "FP_TEXT") and not g.IsVisible():
                    continue
                ps = pcbnew.SHAPE_POLY_SET()
                g.TransformShapeToPolygon(ps, gl, 0, MAXERR, pcbnew.ERROR_OUTSIDE)
                ps.Simplify()
                code = int(g.GetNetCode()) if hasattr(g, "GetNetCode") else 0
                try:
                    own = int(g.GetOwnClearance(gl))
                except Exception:
                    own = 0
                for s in ps_shapes(ps, 1):
                    cu_lines_g = "CU G %d %d %d %d %d %s" % (owner, lidx[int(gl)], nets_code.get(code, 0), own, hclr, s)
                    lines.append(cu_lines_g)
                    n_gr += 1
            except Exception as e:
                print("graphic skipped:", e, file=sys.stderr)
        elif int(gl) == int(pcbnew.Edge_Cuts) and g.GetClass() == "PCB_SHAPE":
            edge_lines.extend(edge_shapes(g, pcbnew))
    lines.extend(mask_lines)
    lines.extend(hole_lines)

    ol = pcbnew.SHAPE_POLY_SET()
    b.GetBoardPolygonOutlines(ol)
    for i in range(ol.OutlineCount()):
        o = ol.Outline(i)
        rings = [[(o.CPoint(j).x, o.CPoint(j).y) for j in range(o.PointCount())]]
        for h in range(ol.HoleCount(i)):
            hl = ol.Hole(i, h)
            rings.append([(hl.CPoint(j).x, hl.CPoint(j).y) for j in range(hl.PointCount())])
        toks = ["OUTLINE", str(len(rings))]
        for rg in rings:
            toks.append(str(len(rg)))
            for x, y in rg:
                toks += [str(x), str(y)]
        lines.append(" ".join(toks))
    for i, e in enumerate(edge_lines):
        lines.append("EDGE %d %s" % (i, e))

    # keepouts (rule areas)
    kid = 0
    zones = list(b.Zones())
    for fp in fps:
        try:
            zones.extend(list(fp.Zones()))
        except Exception:
            pass
    for z in zones:
        if not z.GetIsRuleArea():
            continue
        flags = ""
        flags += "T" if z.GetDoNotAllowTracks() else ""
        flags += "V" if z.GetDoNotAllowVias() else ""
        flags += "P" if z.GetDoNotAllowPads() else ""
        flags += "Z" if z.GetDoNotAllowZoneFills() else ""
        flags += "F" if z.GetDoNotAllowFootprints() else ""
        zl = [str(lidx[int(l)]) for l in z.GetLayerSet().Seq() if int(l) in lidx]
        if not zl:
            continue
        ps = z.Outline()
        for i in range(ps.OutlineCount()):
            o = ps.Outline(i)
            rings = [[(o.CPoint(j).x, o.CPoint(j).y) for j in range(o.PointCount())]]
            for h in range(ps.HoleCount(i)):
                hl = ps.Hole(i, h)
                rings.append([(hl.CPoint(j).x, hl.CPoint(j).y) for j in range(hl.PointCount())])
            toks = ["KEEPOUT", str(kid), flags or "-", "*" if len(zl) == nl else ",".join(zl), str(len(rings))]
            for rg in rings:
                toks.append(str(len(rg)))
                for x, y in rg:
                    toks += [str(x), str(y)]
            lines.append(" ".join(toks))
            kid += 1
    lines.append("END")
    text = "\n".join(lines) + "\n"
    os.makedirs(outdir, exist_ok=True)
    data = text.encode("ascii")
    with open(os.path.join(outdir, "board.pcbr"), "wb") as f:
        f.write(data)
    h = fnv1a64(data)

    # human routing
    rl = ["PCBR-ROUTES 1", "SOURCE " + h, "STAGE human"]
    items = {"T": [], "Tkind": [], "V": []}
    skipped = 0
    for c, t in tracks:
        L = t.GetLayer()
        if int(L) not in lidx:
            continue
        nid = nets_code.get(int(t.GetNetCode()), 0)
        w = int(t.GetWidth())
        uid = t.m_Uuid.AsString()
        if c == "PCB_ARC":
            pts, _extra = arc_points(t.GetStart().x, t.GetStart().y, t.GetMid().x, t.GetMid().y, t.GetEnd().x, t.GetEnd().y)
            segs = list(zip(pts[:-1], pts[1:]))
            kind = "arc"
        else:
            segs = [((t.GetStart().x, t.GetStart().y), (t.GetEnd().x, t.GetEnd().y))]
            kind = "seg"
        for a, bb in segs:
            if a == bb:
                skipped += 1
                continue
            rl.append("T %d %d -1 %d H %d %d %d %d" % (nid, lidx[int(L)], w, a[0], a[1], bb[0], bb[1]))
            items["T"].append(uid)
            items["Tkind"].append(kind)
    span_id = {}
    for i, sp in enumerate(spans):
        span_id[(sp[0], sp[1])] = i
    for v in vias:
        nid = nets_code.get(int(v.GetNetCode()), 0)
        if v.GetViaType() == pcbnew.VIATYPE_THROUGH:
            si = 0
        else:
            top, bot = sorted((lidx[int(v.TopLayer())], lidx[int(v.BottomLayer())]))
            si = span_id.get((top, bot), 0)
        try:
            dia = int(v.GetWidth(F))
        except Exception:
            dia = int(v.GetWidth())
        rl.append("V %d %d %d %d %d %d H" % (nid, si, v.GetPosition().x, v.GetPosition().y, dia, int(v.GetDrillValue())))
        items["V"].append(v.m_Uuid.AsString())
    rl.append("STAT human_wl_nm %d" % int(round(human_wl)))
    rl.append("END")
    with open(os.path.join(outdir, "human.routes"), "wb") as f:
        f.write(("\n".join(rl) + "\n").encode("ascii"))
    items.update({"pcb": pcb_path, "hash": h, "zero_len_skipped": skipped, "graphics": n_gr, "edges": len(edge_lines),
                  "pads": len(pad_list), "kicad_eps": eps_k, "layers": [b.GetLayerName(l) for l in cu]})
    with open(os.path.join(outdir, "items.json"), "w", encoding="utf-8") as f:
        json.dump(items, f)
    return items


def edge_shapes(g, pcbnew):
    """Edge.Cuts item -> zero-width K primitives (KiCad tests edge clearance against the centreline)."""
    out = []
    st = g.GetShape()
    S = pcbnew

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
        pts, extra = arc_points(g.GetStart().x, g.GetStart().y, g.GetArcMid().x, g.GetArcMid().y, g.GetEnd().x, g.GetEnd().y)
        for a, b_ in zip(pts[:-1], pts[1:]):
            seg(a, b_, extra)
    elif st == S.SHAPE_T_CIRCLE:
        c = g.GetCenter()
        R = float(g.GetRadius())
        n = max(8, int(math.ceil(2 * math.pi / (2 * math.acos(max(-1.0, 1 - SAG / R)))))) if R > SAG else 8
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
    else:  # bezier and others: polyline from KiCad's own approximation
        try:
            g.RebuildBezierToSegmentsPointsList(MAXERR)
            pts = [(p.x, p.y) for p in g.GetBezierPoints()]
            for a, b_ in zip(pts[:-1], pts[1:]):
                seg(a, b_, 1)
        except Exception:
            print("edge shape skipped", st, file=sys.stderr)
    return out


def mode_export(argv):
    lst, outdir = argv[0], argv[1]
    ids = None
    limit = None
    if "--ids" in argv:
        ids = set(argv[argv.index("--ids") + 1].split(","))
    if "--limit" in argv:
        limit = int(argv[argv.index("--limit") + 1])
    with open(lst, encoding="utf-8") as f:
        boards = json.load(f)
    boards = [x for x in boards if x.get("layers", 2) == 2]
    if ids:
        boards = [x for x in boards if x["id"] in ids]
    if limit:
        boards = boards[:limit]
    done = 0
    for x in boards:
        d = os.path.join(outdir, x["id"])
        try:
            it = export_board(x["pcb"], d)
            print("ok", x["id"], "T", len(it["T"]), "V", len(it["V"]), flush=True)
            done += 1
        except Exception as e:
            import traceback
            traceback.print_exc()
            print("FAIL", x["id"], e, flush=True)
    print("exported", done, "of", len(boards))


# ----------------------------------------------------------------------------- check (venv)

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


def mode_check(argv):
    outdir = argv[0]
    tot_items = 0
    bad_items = 0
    per_board = []
    rel_count = {}
    details = []
    for bid in sorted(os.listdir(outdir)):
        d = os.path.join(outdir, bid)
        if not os.path.isfile(os.path.join(d, "human.routes")):
            continue
        with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
            items = json.load(f)
        rc, so, se = run_pcbr(["check", os.path.join(d, "board.pcbr"), os.path.join(d, "human.routes"), "--report", os.path.join(d, "check_human.txt")])
        if rc not in (0, 1):
            per_board.append({"id": bid, "error": se.strip()[:300]})
            print("ERR", bid, se.strip()[:200])
            continue
        with open(os.path.join(d, "check_human.txt"), encoding="utf-8") as f:
            viol = parse_viol(f.read())
        uu = set(items["T"]) | set(items["V"])

        def uid(lbl):
            if lbl.startswith("T") and lbl[1:].isdigit():
                return items["T"][int(lbl[1:])]
            if lbl.startswith("V") and lbl[1:].isdigit():
                return items["V"][int(lbl[1:])]
            return None
        bad = set()
        for v in viol:
            for lbl in (v["a"], v["b"]):
                u = uid(lbl)
                if u:
                    bad.add(u)
            rel_count[v["rel"]] = rel_count.get(v["rel"], 0) + 1
            details.append(dict(v, board=bid))
        tot_items += len(uu)
        bad_items += len(bad)
        per_board.append({"id": bid, "items": len(uu), "bad_items": len(bad), "viol": len(viol)})
    res = {"boards": len(per_board), "items": tot_items, "bad_items": bad_items,
           "agreement": 1 - bad_items / max(1, tot_items), "rel_count": rel_count, "per_board": per_board, "details": details}
    with open(os.path.join(outdir, "agreement.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: res[k] for k in ("boards", "items", "bad_items", "agreement", "rel_count")}))


# ----------------------------------------------------------------------------- python model of board.pcbr (venv, shapely)

class Model:
    def __init__(self, d):
        from shapely.geometry import LineString, Point, Polygon
        self.LineString, self.Point, self.Polygon = LineString, Point, Polygon
        self.rules = {}
        self.layers = 0
        self.net_cls = {}
        self.trackrule = {}
        self.viarule = {}
        self.objs = []  # dict(cat, layers(set or None=all), net, clr, hclr, h2h, core, r, pad)
        self.pad_net = {}
        self.pad_fp = {}
        self.fp_vip = {}
        with open(os.path.join(d, "board.pcbr"), encoding="ascii") as f:
            for line in f:
                t = line.split()
                if not t or t[0].startswith("#"):
                    continue
                k = t[0]
                if k == "RULE":
                    self.rules[t[1]] = int(t[2])
                elif k == "LAYER":
                    self.layers += 1
                elif k == "NET":
                    self.net_cls[int(t[1])] = int(t[3])
                elif k == "TRACKRULE":
                    self.trackrule[int(t[1])] = dict(clr=int(t[6]), hclr=int(t[7]), eclr=int(t[8]), dwmin=int(t[11]) if len(t) > 11 else self.rules.get("min_track_width", 0))
                elif k == "VIARULE":
                    self.viarule[(int(t[1]), int(t[2]))] = dict(dia=int(t[4]), drill=int(t[5]), clr=int(t[6]), hclr=int(t[7]), h2h=int(t[8]), eclr=int(t[9]))
                elif k == "FP":
                    self.fp_vip[int(t[1])] = int(t[7])
                elif k == "PAD":
                    self.pad_net[int(t[1])] = int(t[4])
                    self.pad_fp[int(t[1])] = int(t[2])
                elif k == "CU":
                    core, r = self.shape(t[7:])
                    self.objs.append(dict(cat="cu", layers={int(t[3])}, net=int(t[4]), clr=int(t[5]), core=core, r=r,
                                          pad=int(t[2]) if t[1] == "P" else None))
                elif k == "MASK":
                    core, r = self.shape(t[3:])
                    self.objs.append(dict(cat="mask", layers={int(t[2])}, net=self.pad_net[int(t[1])], clr=0, core=core, r=r, pad=int(t[1])))
                elif k == "HOLE":
                    core, r = self.shape(t[9:])
                    self.objs.append(dict(cat="hole", layers=None, net=int(t[3]), clr=int(t[7]), h2h=int(t[8]), core=core, r=r, pad=None))
                elif k == "EDGE":
                    core, r = self.shape(t[2:])
                    self.objs.append(dict(cat="edge", layers=None, net=0, clr=0, core=core, r=r, pad=None))

    def shape(self, t):
        k = t[0]
        if k == "C":
            return self.Point(int(t[1]), int(t[2])), int(t[3])
        if k == "K":
            a, b = (int(t[1]), int(t[2])), (int(t[3]), int(t[4]))
            return (self.LineString([a, b]) if a != b else self.Point(*a)), int(t[5])
        if k == "P":
            r, n = int(t[1]), int(t[2])
            pts = [(int(t[3 + 2 * i]), int(t[4 + 2 * i])) for i in range(n)]
            return self.Polygon(pts), r
        if k == "G":
            r, nr = int(t[1]), int(t[2])
            i = 3
            rings = []
            for _ in range(nr):
                n = int(t[i])
                i += 1
                rings.append([(int(t[i + 2 * j]), int(t[i + 1 + 2 * j])) for j in range(n)])
                i += 2 * n
            return self.Polygon(rings[0], rings[1:]), r
        raise ValueError(k)


def read_routes(path):
    T, V, other = [], [], []
    with open(path, encoding="ascii") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "T":
                T.append([int(t[1]), int(t[2]), int(t[3]), int(t[4]), t[5], int(t[6]), int(t[7]), int(t[8]), int(t[9])])
            elif t[0] == "V":
                V.append([int(t[1]), int(t[2]), int(t[3]), int(t[4]), int(t[5]), int(t[6]), t[7] if len(t) > 7 else "-"])
            elif t[0] in ("PCBR-ROUTES", "SOURCE", "STAGE"):
                other.append(line.rstrip("\n"))
    return other, T, V


def write_routes(path, header, T, V):
    rl = list(header)
    for x in T:
        rl.append("T %d %d %d %d %s %d %d %d %d" % tuple(x))
    for x in V:
        rl.append("V %d %d %d %d %d %d %s" % tuple(x))
    rl.append("END")
    with open(path, "wb") as f:
        f.write(("\n".join(rl) + "\n").encode("ascii"))


# ----------------------------------------------------------------------------- plan (venv)

FAMILIES = (["half"] * 16) + (["minus"] * 10) + (["plus"] * 10) + (["wminus"] * 4) + (["wexact"] * 2) + (["vminus"] * 4) + (["vplus"] * 4)


def mode_plan(argv):
    import random
    from shapely.ops import nearest_points
    from shapely.strtree import STRtree
    outdir = argv[0]
    nboards = int(argv[argv.index("--boards") + 1]) if "--boards" in argv else 20
    per = int(argv[argv.index("--per") + 1]) if "--per" in argv else 50
    rnd = random.Random(1113)
    cands = []
    for bid in sorted(os.listdir(outdir)):
        d = os.path.join(outdir, bid)
        if not os.path.isfile(os.path.join(d, "items.json")):
            continue
        with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
            it = json.load(f)
        nseg = sum(1 for k in it["Tkind"] if k == "seg")
        cands.append((nseg, bid))
    cands.sort(reverse=True)
    chosen = [bid for _, bid in cands[:nboards]]
    allplans = {}
    for bid in chosen:
        d = os.path.join(outdir, bid)
        m = Model(d)
        hdr, T, V = read_routes(os.path.join(d, "human.routes"))
        with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
            items = json.load(f)
        # foreign objects: statics + human tracks/vias
        objs = list(m.objs)
        for i, x in enumerate(T):
            net, L, _, w = x[0], x[1], x[2], x[3]
            a, b_ = (x[5], x[6]), (x[7], x[8])
            objs.append(dict(cat="cu", layers={L}, net=net, clr=m.trackrule.get(m.net_cls.get(net, 0), {}).get("clr", 0),
                             core=m.LineString([a, b_]), r=ceil_half(w), pad=None, tidx=i))
        for i, x in enumerate(V):
            net = x[0]
            vr = m.viarule.get((m.net_cls.get(net, 0), x[1]), {})
            objs.append(dict(cat="cu", layers=None, net=net, clr=vr.get("clr", 0), core=m.Point(x[2], x[3]), r=ceil_half(x[4]), pad=None, vidx=i))
            objs.append(dict(cat="hole", layers=None, net=net, clr=vr.get("hclr", 0), h2h=vr.get("h2h", 0), core=m.Point(x[2], x[3]), r=ceil_half(x[5]), pad=None, vidx=i))
        tree = STRtree([o["core"] for o in objs])

        def foreign(o, net, L):
            if o["layers"] is not None and L not in o["layers"]:
                return False
            if o["cat"] == "edge":
                return True
            return not (o["net"] == net and net != 0)

        def required(o, own, hclr, eclr):
            if o["cat"] == "cu":
                return max(own, o["clr"])
            if o["cat"] == "hole":
                return max(hclr, o["clr"])
            if o["cat"] == "edge":
                return eclr
            return m.rules.get("mask_to_copper", 0)

        def nearest(core, r, net, L, own, hclr, eclr, cats=("cu", "hole", "edge", "mask"), skip_t=None):
            best = None
            for rad in (2_000_000, 8_000_000, 40_000_000):
                idx = tree.query(core.buffer(rad + r, 4))
                for j in idx:
                    o = objs[j]
                    if o["cat"] not in cats or not foreign(o, net, L) or o.get("tidx") == skip_t:
                        continue
                    gap = core.distance(o["core"]) - r - o["r"]
                    req = required(o, own, hclr, eclr)
                    slack = gap - req
                    if best is None or slack < best[0]:
                        best = (slack, gap, req, j)
                if best is not None:
                    return best
            return best

        # mutate only toward relations that are DRC errors on this board (PCBWorld: copper only)
        sevr = m.rules
        shift_cats = ["cu"]
        if sevr.get("sev_hole_clearance", 2) >= 2:
            shift_cats.append("hole")
        if sevr.get("sev_copper_edge_clearance", 2) >= 2:
            shift_cats.append("edge")
        if sevr.get("sev_solder_mask_bridge", 2) >= 2:
            shift_cats.append("mask")
        shift_cats = tuple(shift_cats)
        segs = [i for i, k in enumerate(items["Tkind"]) if k == "seg"]
        rnd.shuffle(segs)
        fams = list(FAMILIES[:per]) if per <= len(FAMILIES) else (FAMILIES * (per // len(FAMILIES) + 1))[:per]
        muts = []
        si = 0
        attempts = 0
        dvia = m.rules.get("min_via_diameter", 400000)
        for fam in fams:
            placed = False
            while not placed and attempts < 20 * per:
                attempts += 1
                i = segs[si % len(segs)]
                si += 1
                x = T[i]
                net, L, w = x[0], x[1], x[3]
                cls = m.net_cls.get(net, 0)
                tr = m.trackrule.get(cls, {"clr": 0, "hclr": 0, "eclr": 0, "dwmin": 0})
                a = (x[5], x[6])
                b_ = (x[7], x[8])
                core = m.LineString([a, b_])
                r = ceil_half(w)
                if fam in ("wminus", "wexact"):
                    nw = tr["dwmin"] - 2000 if fam == "wminus" else tr["dwmin"]
                    if nw <= 0 or nw == w:
                        continue
                    muts.append(dict(fam=fam, t=i, uuid=items["T"][i], a=a, b=b_, w=nw, bbox=core.bounds))
                    placed = True
                    continue
                if fam in ("vminus", "vplus"):
                    vr = m.viarule.get((cls, 0))
                    if not vr:
                        continue
                    # padstack inside the board's via windows, so the mutation tests clearance only
                    vr = dict(vr)
                    vr["drill"] = max(vr["drill"], m.rules.get("min_through_drill", 0))
                    vr["dia"] = even_up(max(vr["dia"], m.rules.get("min_via_diameter", 0), vr["drill"] + 2 * m.rules.get("min_annular", 0)))
                    vr_r = ceil_half(vr["dia"])
                    mid = core.interpolate(0.5, normalized=True)
                    best = nearest(mid, vr_r, net, L, vr["clr"], vr["hclr"], vr["eclr"], cats=("cu",))
                    if best is None:
                        continue
                    slack, gap, req, j = best
                    target = req - 2000 if fam == "vminus" else req + 2000
                    s = gap - target
                    p1, p2 = nearest_points(mid, objs[j]["core"])
                    dx, dy = p2.x - p1.x, p2.y - p1.y
                    dn = math.hypot(dx, dy)
                    if dn < 1 or s <= 0 or s > 3_000_000:
                        continue
                    vx, vy = int(round(mid.x + dx / dn * s)), int(round(mid.y + dy / dn * s))
                    vpt = m.Point(vx, vy)
                    # no via-in-pad on its own net, inside the board, not on a hole of any net
                    bad = False
                    for j2 in tree.query(vpt.buffer(vr_r + 3 * vr["h2h"] + 2_000_000, 4)):
                        o = objs[j2]
                        if o["cat"] == "cu" and o["net"] == net and o.get("pad") is not None and o["core"].distance(vpt) <= vr_r + o["r"]:
                            bad = True
                    if bad:
                        continue
                    nb = nearest(vpt, vr_r, net, L, vr["clr"], vr["hclr"], vr["eclr"], cats=("hole", "edge"))
                    if nb is not None and nb[0] < 0 and fam == "vplus":
                        continue  # a plus-mutation must only test the copper boundary
                    muts.append(dict(fam=fam, t=i, net=net, uuid=None, p=(vx, vy), dia=vr["dia"], drill=vr["drill"],
                                     target_uuid=None, req=req, bbox=vpt.buffer(vr_r).bounds))
                    placed = True
                    continue
                best = nearest(core, r, net, L, max(tr["clr"], 0), tr["hclr"], tr["eclr"], cats=shift_cats, skip_t=i)
                if best is None:
                    continue
                slack, gap, req, j = best
                if fam == "half":
                    s = (req if req > 0 else 2 * r) / 2.0
                elif fam == "minus":
                    s = gap - (req - 2000)
                else:
                    s = gap - (req + 2000)
                if s <= 0 or s > 3_000_000:
                    continue
                p1, p2 = nearest_points(core, objs[j]["core"])
                dx, dy = p2.x - p1.x, p2.y - p1.y
                dn = math.hypot(dx, dy)
                if dn < 1:
                    continue
                ox, oy = int(round(dx / dn * s)), int(round(dy / dn * s))
                na = (a[0] + ox, a[1] + oy)
                nb_ = (b_[0] + ox, b_[1] + oy)
                moved = m.LineString([na, nb_])
                muts.append(dict(fam=fam, t=i, uuid=items["T"][i], a=na, b=nb_, w=w, req=req, gap0=gap, cat=objs[j]["cat"],
                                 bbox=core.union(moved).bounds))
                placed = True
        # pack into copies: inflated bboxes disjoint, one mutation per track per copy
        copies = []
        for mu in muts:
            x0, y0, x1, y1 = mu["bbox"]
            bb = (x0 - 1_500_000, y0 - 1_500_000, x1 + 1_500_000, y1 + 1_500_000)
            mu["zone"] = bb
            for c in copies:
                ok = all(bb[2] < z[0] or z[2] < bb[0] or bb[3] < z[1] or z[3] < bb[1] for z in (o["zone"] for o in c)) and \
                    all(o["t"] != mu["t"] for o in c)
                if ok:
                    c.append(mu)
                    break
            else:
                copies.append([mu])
        allplans[bid] = len(copies)
        with open(os.path.join(d, "mutations.json"), "w", encoding="utf-8") as f:
            json.dump({"copies": copies}, f)
        print(bid, "mutations", len(muts), "copies", len(copies), flush=True)
    with open(os.path.join(outdir, "plan.json"), "w", encoding="utf-8") as f:
        json.dump({"boards": chosen, "copies": allplans}, f, indent=1)


# ----------------------------------------------------------------------------- apply (KiCad python)

def mode_apply(argv):
    sys.path.insert(0, HARNESS)
    import kquiet  # noqa: F401
    import pcbnew
    import shutil
    outdir = argv[0]
    with open(os.path.join(outdir, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    for bid in plan["boards"]:
        d = os.path.join(outdir, bid)
        with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
            items = json.load(f)
        with open(os.path.join(d, "mutations.json"), encoding="utf-8") as f:
            mp = json.load(f)
        src = items["pcb"]
        pro = os.path.splitext(src)[0] + ".kicad_pro"
        dru = os.path.splitext(src)[0] + ".kicad_dru"
        for k, copy in enumerate(mp["copies"]):
            b = pcbnew.LoadBoard(src)
            byid = {t.m_Uuid.AsString(): t for t in b.GetTracks()}
            for mu in copy:
                if mu["fam"] in ("vminus", "vplus"):
                    v = pcbnew.PCB_VIA(b)
                    v.SetPosition(pcbnew.VECTOR2I(int(mu["p"][0]), int(mu["p"][1])))
                    v.SetViaType(pcbnew.VIATYPE_THROUGH)
                    try:
                        v.SetWidth(int(mu["dia"]))
                    except Exception:
                        v.SetWidth(pcbnew.F_Cu, int(mu["dia"]))
                    v.SetDrill(int(mu["drill"]))
                    src_t = byid[items["T"][mu["t"]]]
                    v.SetNet(src_t.GetNet())
                    b.Add(v)
                    mu["uuid"] = v.m_Uuid.AsString()
                else:
                    t = byid[mu["uuid"]]
                    t.SetStart(pcbnew.VECTOR2I(int(mu["a"][0]), int(mu["a"][1])))
                    t.SetEnd(pcbnew.VECTOR2I(int(mu["b"][0]), int(mu["b"][1])))
                    t.SetWidth(int(mu["w"]))
            out = os.path.join(d, "mut_%d.kicad_pcb" % k)
            pcbnew.SaveBoard(out, b)
            for s_, ext in ((pro, ".kicad_pro"), (dru, ".kicad_dru")):
                tgt = os.path.splitext(out)[0] + ext
                if os.path.exists(s_):
                    shutil.copyfile(s_, tgt)
            # KiCad propagates pad nets onto unconnected items it touches: record the net KiCad stored
            b2 = pcbnew.LoadBoard(out)
            nets2 = {t.m_Uuid.AsString(): str(t.GetNetname()) for t in b2.GetTracks()}
            for mu in copy:
                mu["kicad_net"] = nets2.get(mu["uuid"])
        with open(os.path.join(d, "mutations.json"), "w", encoding="utf-8") as f:
            json.dump(mp, f)
        print("applied", bid, len(mp["copies"]), flush=True)


# ----------------------------------------------------------------------------- drc (venv)

def mode_drc(argv):
    outdir = argv[0]
    sys.path.insert(0, HARNESS)
    from kicad_env import kicad_env
    with open(os.path.join(outdir, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    env = kicad_env()
    for bid in plan["boards"]:
        d = os.path.join(outdir, bid)
        k = 0
        while os.path.exists(os.path.join(d, "mut_%d.kicad_pcb" % k)):
            out = os.path.join(d, "mut_%d.drc.json" % k)
            if not os.path.exists(out):
                subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--all-track-errors",
                                "-o", out, os.path.join(d, "mut_%d.kicad_pcb" % k)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env)
            k += 1
        print("drc", bid, k, flush=True)


# ----------------------------------------------------------------------------- compare (venv)

def mode_compare(argv):
    outdir = argv[0]
    table = argv[argv.index("--table") + 1] if "--table" in argv else None
    with open(os.path.join(outdir, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    rows = []
    background = 0
    for bid in plan["boards"]:
        d = os.path.join(outdir, bid)
        with open(os.path.join(d, "mutations.json"), encoding="utf-8") as f:
            mp = json.load(f)
        hdr, T0, V0 = read_routes(os.path.join(d, "human.routes"))
        name2nid = {}
        with open(os.path.join(d, "board.pcbr"), encoding="ascii") as f:
            for line in f:
                if line.startswith("NET "):
                    t_ = line.split()
                    name2nid[dec(t_[2])] = int(t_[1])
        renet = 0
        for k, copy in enumerate(mp["copies"]):
            drcf = os.path.join(d, "mut_%d.drc.json" % k)
            if not os.path.exists(drcf):
                continue
            with open(drcf, encoding="utf-8") as f:
                rep = json.load(f)
            T = [list(x) for x in T0]
            V = [list(x) for x in V0]
            vlabel = {}
            for mu in copy:
                kn = mu.get("kicad_net")
                knid = name2nid.get(kn) if kn is not None else None
                if mu["fam"] in ("vminus", "vplus"):
                    vlabel[mu["uuid"]] = "V%d" % len(V)
                    net = knid if knid is not None else mu["net"]
                    mu["renet"] = net != mu["net"]
                    V.append([net, 0, mu["p"][0], mu["p"][1], mu["dia"], mu["drill"], "H"])
                else:
                    x = T[mu["t"]]
                    if knid is not None:
                        mu["renet"] = knid != x[0]
                        x[0] = knid
                    x[3] = mu["w"]
                    x[5], x[6], x[7], x[8] = mu["a"][0], mu["a"][1], mu["b"][0], mu["b"][1]
                renet += 1 if mu.get("renet") else 0
            rf = os.path.join(d, "mut_%d.routes" % k)
            write_routes(rf, hdr, T, V)
            rc, so, se = run_pcbr(["check", os.path.join(d, "board.pcbr"), rf, "--report", os.path.join(d, "mut_%d.check.txt" % k)])
            with open(os.path.join(d, "mut_%d.check.txt" % k), encoding="utf-8") as f:
                ours = parse_viol(f.read())
            mut_uuids = set()
            for mu in copy:
                mut_uuids.add(mu["uuid"])
            for v in rep.get("violations", []):
                if v.get("severity") != "error":
                    continue
                if not any(it.get("uuid") in mut_uuids for it in v.get("items", [])):
                    background += 1
            for mu in copy:
                u = mu["uuid"]
                ktypes = sorted({v.get("type") for v in rep.get("violations", []) if v.get("severity") == "error"
                                 and any(it.get("uuid") == u for it in v.get("items", []))})
                lbl = vlabel.get(u) if mu["fam"] in ("vminus", "vplus") else "T%d" % mu["t"]
                orels = sorted({o["rel"] for o in ours if o["a"] == lbl or o["b"] == lbl})
                rows.append(dict(board=bid, copy=k, fam=mu["fam"], cat=mu.get("cat"), kicad=bool(ktypes), ours=bool(orels),
                                 ktypes=ktypes, orels=orels, req=mu.get("req"), gap0=mu.get("gap0"), renet=bool(mu.get("renet"))))
    n = len(rows)
    fa = [r for r in rows if r["kicad"] and not r["ours"]]
    oo = [r for r in rows if r["ours"] and not r["kicad"]]
    both = sum(1 for r in rows if r["kicad"] and r["ours"])
    fams = {}
    for r in rows:
        f_ = fams.setdefault(r["fam"], [0, 0, 0, 0, 0])
        f_[0] += 1
        f_[1] += r["kicad"] and r["ours"]
        f_[2] += (not r["kicad"]) and (not r["ours"])
        f_[3] += r["kicad"] and not r["ours"]
        f_[4] += r["ours"] and not r["kicad"]
    res = {"mutations": n, "both_flag": both, "false_accepts": len(fa), "ours_only": len(oo), "background_kicad_errors": background,
           "renetted_by_kicad": sum(1 for r in rows if r["renet"]),
           "by_family": fams, "false_accept_rows": fa, "ours_only_rows": oo}
    with open(os.path.join(outdir, "mutations_result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(outdir, "mutation_rows.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f)
    print(json.dumps({k: res[k] for k in ("mutations", "both_flag", "false_accepts", "ours_only", "background_kicad_errors",
                                          "renetted_by_kicad", "by_family")}))


def main():
    mode = sys.argv[1]
    argv = sys.argv[2:]
    {"export": mode_export, "check": mode_check, "plan": mode_plan, "apply": mode_apply, "drc": mode_drc, "compare": mode_compare}[mode](argv)


if __name__ == "__main__":
    main()
