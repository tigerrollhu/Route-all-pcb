"""Grid router for single missing connections on a KiCad board (KiCad python + numpy; imported by
tools\\human_unconnected_k.py). It answers "can this connection be routed?" constructively: it finds a path
and adds it as tracks / through vias; the caller then refills the zones and runs KiCad's DRC, which is the
judge of whether the path is legal and whether it closes the connection.

Connectivity of one net (`clusters`): KiCad's own item graph for pads, tracks, arcs and vias
(CONNECTIVITY_DATA GetConnectedTracks / GetConnectedPads, same net), plus zone fill islands, which the python
API cannot address one by one: an island joins a track whose end point (anchor) lies in it, a via whose centre
lies in it or whose copper on that layer overlaps it (thermal spokes), a pad whose copper on that layer overlaps
it, and another same-net island on the layer that overlaps it. The caller compares the cluster count with
KiCad's unconnected count for the net (cluster_check).

Search (`route`): a square grid (pitch r) over a window around the two clusters' nearest pieces, every copper
layer, 8-neighbour moves (no corner cutting) and through vias. A track cell is blocked by other-net copper
within (clearance + w/2), by holes of other nets within (hole clearance + w/2), outside the board outline less
(edge clearance + w/2), inside keepouts that forbid tracks, and on the outer layers by other-net mask openings
within w/2; each with a small margin for the grid (grid_margin: about 4 um at r = 25 um, w = 0.1 mm; a straight
step between two free cell centres cannot dip closer than that margin allows). A via cell is blocked the same way on every layer with the
via radius, and by every hole within (hole-to-hole + drill / 2). Other-net zone fills are not obstacles (the
refill gives way to new copper) but cost 3x. Clearances: max(own clearance of our net's item, the other item's
own clearance (KiCad's GetOwnClearance: the item's rules without a second item), the largest custom clearance
rule of the board's .kicad_dru whose condition can hold for the two nets (A/B.NetName and A/B.NetClass terms are
evaluated both ways round, a composite class 'POE,GND,Default' equals each part; any other term counts as
true)). A via also keeps the hole clearance between its hole and other nets' copper. Where the two clusters'
copper already overlaps without an anchor (KiCad joins items only through track ends, pads and vias), the path
is a two-cell stub.

Impossibility (`enclosed`, after a failed search): the same rasters with the board's minimum track and via sizes,
every blocked radius shrunk by half a cell diagonal (so no legal continuous path is lost to the grid) and corner
cutting allowed; a cluster from which this search cannot reach the window border is enclosed: no legal track or
via leaves it.
"""
import heapq
import math
import os
import re

import numpy as np
import pcbnew

MAXERR = 1000
ROUND = pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS


def bbox_of(item_or_ps):
    b = item_or_ps.BBox() if isinstance(item_or_ps, pcbnew.SHAPE_POLY_SET) else item_or_ps.GetBoundingBox()
    return (b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom())


def item_poly(it, layer, inflate=0):
    ps = pcbnew.SHAPE_POLY_SET()
    it.TransformShapeToPolygon(ps, layer, int(max(0, inflate)), MAXERR, pcbnew.ERROR_OUTSIDE)
    return ps


def inflated(ps, d):
    c = pcbnew.SHAPE_POLY_SET(ps)
    if d > 0:
        c.Inflate(int(d), ROUND, MAXERR)
    return c


def rings_of(ps):
    out = []
    for i in range(ps.OutlineCount()):
        o = ps.Outline(i)
        out.append(np.array([(o.CPoint(j).x, o.CPoint(j).y) for j in range(o.PointCount())], dtype=np.float64))
        for h in range(ps.HoleCount(i)):
            hl = ps.Hole(i, h)
            out.append(np.array([(hl.CPoint(j).x, hl.CPoint(j).y) for j in range(hl.PointCount())], dtype=np.float64))
    return [r for r in out if len(r) >= 3]


class Grid:
    def __init__(self, x0, y0, x1, y1, r):
        self.r = float(r)
        self.x0, self.y0 = float(x0), float(y0)
        self.nx = max(2, int(math.ceil((x1 - x0) / r)))
        self.ny = max(2, int(math.ceil((y1 - y0) / r)))
        self.xc = self.x0 + (np.arange(self.nx) + 0.5) * self.r
        self.yc = self.y0 + (np.arange(self.ny) + 0.5) * self.r

    def rect(self, pad=0):
        return (self.x0 - pad, self.y0 - pad, self.x0 + self.nx * self.r + pad, self.y0 + self.ny * self.r + pad)

    def span(self, lo, hi, axis):
        c = self.xc if axis == 0 else self.yc
        return int(np.searchsorted(c, lo, "left")), int(np.searchsorted(c, hi, "right"))

    def pt(self, ix, iy):
        return (int(round(self.xc[ix])), int(round(self.yc[iy])))

    def zeros(self):
        return np.zeros((self.ny, self.nx), dtype=bool)


def raster_poly(mask, g, ps):
    """mask |= cells whose centre is inside ps (even-odd over its rings)."""
    rings = rings_of(ps)
    if not rings:
        return
    x1 = np.concatenate([r[:, 0] for r in rings])
    y1 = np.concatenate([r[:, 1] for r in rings])
    x2 = np.concatenate([np.roll(r[:, 0], -1) for r in rings])
    y2 = np.concatenate([np.roll(r[:, 1], -1) for r in rings])
    j0, j1 = g.span(min(y1.min(), y2.min()), max(y1.max(), y2.max()), 1)
    if j0 >= j1:
        return
    lo = np.minimum(y1, y2)
    hi = np.maximum(y1, y2)
    for j in range(j0, j1):
        y = g.yc[j]
        sel = (lo <= y) & (hi > y)
        if not sel.any():
            continue
        xa, ya, xb, yb = x1[sel], y1[sel], x2[sel], y2[sel]
        xs = np.sort(xa + (y - ya) * (xb - xa) / (yb - ya))
        for k in range(0, len(xs) - 1, 2):
            a = int(np.searchsorted(g.xc, xs[k], "left"))
            b = int(np.searchsorted(g.xc, xs[k + 1], "left"))
            if b > a:
                mask[j, a:b] = True


def raster_capsule(mask, g, a, b, rad):
    ax, ay = float(a[0]), float(a[1])
    bx, by = float(b[0]), float(b[1])
    i0, i1 = g.span(min(ax, bx) - rad, max(ax, bx) + rad, 0)
    j0, j1 = g.span(min(ay, by) - rad, max(ay, by) + rad, 1)
    if i0 >= i1 or j0 >= j1:
        return
    X = g.xc[i0:i1][None, :]
    Y = g.yc[j0:j1][:, None]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 <= 0:
        d2 = (X - ax) ** 2 + (Y - ay) ** 2
    else:
        t = np.clip(((X - ax) * dx + (Y - ay) * dy) / L2, 0.0, 1.0)
        d2 = (X - (ax + t * dx)) ** 2 + (Y - (ay + t * dy)) ** 2
    mask[j0:j1, i0:i1] |= d2 <= rad * rad


def overlaps(bb, rect):
    return not (bb[2] < rect[0] or bb[0] > rect[2] or bb[3] < rect[1] or bb[1] > rect[3])


def rect_poly(rect):
    ps = pcbnew.SHAPE_POLY_SET()
    ps.NewOutline()
    for x, y in ((rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])):
        ps.Append(int(x), int(y))
    return ps


def clipped(ps, rect):
    c = pcbnew.SHAPE_POLY_SET(ps)
    try:
        c.BooleanIntersection(rect_poly(rect))
    except TypeError:
        c.BooleanIntersection(rect_poly(rect), pcbnew.SHAPE_POLY_SET.PM_FAST)
    return c


def intersects(a, b2):
    c = pcbnew.SHAPE_POLY_SET(a)
    try:
        c.BooleanIntersection(b2)
    except TypeError:
        c.BooleanIntersection(b2, pcbnew.SHAPE_POLY_SET.PM_FAST)
    return c.OutlineCount() > 0


def kicad_match(value, pattern):
    """KiCad's string == in rule conditions: case-insensitive, with * and ? wildcards."""
    rx = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return re.match(rx, value, re.I) is not None


def cond_true(cond, a, b):
    """Evaluate a rule condition for A = (netname, netclass), B = (netname, netclass). Terms other than
    A/B.NetName and A/B.NetClass compared with == / != to a literal make the result True (rule may apply)."""
    if not cond.strip():
        return True

    def term(m):
        who = a if m.group(1) == "A" else b
        if m.group(2) == "NetName":
            eq = kicad_match(who[0], m.group(4))
        else:  # a composite class ('POE,GND,Default') equals each of its constituents
            if who[1] == "?":
                return " True "
            eq = any(kicad_match(c.strip(), m.group(4)) for c in who[1].split(","))
        return " True " if (eq == (m.group(3) == "==")) else " False "

    e = re.sub(r"([AB])\.(NetName|NetClass)\s*(==|!=)\s*'([^']*)'", term, cond)
    e = e.replace("&&", " and ").replace("||", " or ")
    e = re.sub(r"!(?!=)", " not ", e)
    if re.fullmatch(r"[\s()]*(?:(?:True|False|and|or|not)[\s()]*)+", e) is None:
        return True
    try:
        return bool(eval(e, {"__builtins__": {}}, {}))  # noqa: S307  (only True/False/and/or/not/parentheses)
    except Exception:  # noqa: BLE001
        return True


def ident(it):
    """An item's identity: its C++ address (some files repeat a uuid on several items, e.g. H14 has one track
    uuid on 12 tracks of 4 nets, so a uuid is not a key)."""
    try:
        return int(it.this)
    except Exception:  # noqa: BLE001
        return it.m_Uuid.AsString()


class Board:
    """Per-board data the router needs (built once)."""

    def __init__(self, b):
        self.b = b
        self.ds = b.GetDesignSettings()
        self.cu = list(b.GetEnabledLayers().CuStack())
        self.outer = (self.cu[0], self.cu[-1])
        self.conn = b.GetConnectivity()
        self.outline = pcbnew.SHAPE_POLY_SET()
        b.GetBoardPolygonOutlines(self.outline)
        self.hole_clr = int(self.ds.m_HoleClearance)
        self.h2h = int(self.ds.m_HoleToHoleMin)
        self.edge_clr = int(self.ds.m_CopperEdgeClearance)
        # constraint types of the board's custom rules (.kicad_dru next to the board): the impossibility check
        # only runs when no custom rule can change the clearances it relies on
        self.rule_types = set()
        self.clr_rules = []  # custom clearance rules: (min nm, condition text)
        try:
            dru = open(b.GetFileName()[:-len(".kicad_pcb")] + ".kicad_dru", encoding="utf-8", errors="replace").read()
            self.rule_types = set(re.findall(r"\(constraint\s+([a-z_]+)", dru))
            for blk in re.split(r"\n\s*\(rule\s", dru)[1:]:
                m = re.search(r"\(constraint\s+clearance\s+\(min\s+([-\d.]+)\s*mm\)", blk)
                if not m:
                    continue
                c = re.search(r'\(condition\s+"((?:[^"\\]|\\.)*)"\)', blk)
                self.clr_rules.append((int(round(float(m.group(1)) * 1e6)), c.group(1) if c else ""))
        except Exception:  # noqa: BLE001
            self.rule_types = {"unknown"}
        if os.environ.get("GR_NO_RULE_CLEARANCE") == "1":  # human_unconnected --relaxed: net-class clearances only
            self.clr_rules = []
            self.rule_types |= {"relaxed"}
        self._pair_clr = {}
        self.refresh()

    def net_class(self, code):
        if code <= 0:
            return "", "Default"
        n = self.b.FindNet(code)
        if n is None:
            return "", "Default"
        try:  # KiCad 9: the effective class of a net in several classes is named 'POE,GND,Default'
            return n.GetNetname(), n.GetNetClassName()
        except Exception:  # noqa: BLE001
            return n.GetNetname(), "?"

    def rule_clearance(self, our, other):
        """The largest custom clearance rule that can apply between nets `our` and `other` (conditions on
        A/B.NetName and A/B.NetClass are evaluated, both ways round; a rule with any other term counts as applying).
        0 when none. Conservative: KiCad takes the last matching rule, which may be lower."""
        key = (our, other)
        if key in self._pair_clr:
            return self._pair_clr[key]
        best = 0
        if self.clr_rules:
            na, ca = self.net_class(our)
            nb, cb = self.net_class(other)
            for val, cond in self.clr_rules:
                if val > best and (cond_true(cond, (na, ca), (nb, cb)) or cond_true(cond, (nb, cb), (na, ca))):
                    best = val
        self._pair_clr[key] = best
        return best

    def refresh(self):
        """(Re)collect the board's items (after tracks were added)."""
        b = self.b
        self.tracks = list(b.GetTracks())
        self.pads = [p for fp in b.GetFootprints() for p in fp.Pads()]
        self.zones = [z for z in b.Zones() if not z.GetIsRuleArea()]
        self.rule_areas = [z for z in b.Zones() if z.GetIsRuleArea()]
        self.graphics = []
        for d in b.GetDrawings():
            if d.GetClass() in ("PCB_SHAPE", "PCB_TEXT", "PCB_TEXTBOX") and d.IsOnCopperLayer():
                self.graphics.append(d)
        for fp in b.GetFootprints():
            for d in fp.GraphicalItems():
                if d.GetClass() in ("PCB_SHAPE", "PCB_TEXT", "PCB_TEXTBOX") and d.IsOnCopperLayer():
                    self.graphics.append(d)
            for t in (fp.Reference(), fp.Value()):
                if t.IsOnCopperLayer() and t.IsVisible():
                    self.graphics.append(t)
        self.bb_tracks = [bbox_of(t) for t in self.tracks]
        self.bb_pads = [bbox_of(p) for p in self.pads]
        self.bb_graphics = [bbox_of(g) for g in self.graphics]

    # -- connectivity --------------------------------------------------------------------------------
    def clusters(self, net):
        """Pieces of `net` and their clusters. A piece: {"kind", "item", "layers", "bbox", ("zone", "layer",
        "poly")}. Returns (pieces, cluster id per piece)."""
        b = self.b
        pieces = []
        idx = {}
        for t in self.tracks:
            if t.GetNetCode() == net:
                idx[ident(t)] = len(pieces)
                pieces.append({"kind": {"PCB_VIA": "via"}.get(t.GetClass(), "track"), "item": t,
                               "layers": [l for l in self.cu if t.IsOnLayer(l)], "bbox": bbox_of(t)})
        for p in self.pads:
            if p.GetNetCode() == net:
                idx[ident(p)] = len(pieces)
                pieces.append({"kind": "pad", "item": p, "layers": [l for l in self.cu if p.IsOnLayer(l)],
                               "bbox": bbox_of(p)})
        n_items = len(pieces)
        for z in self.zones:
            if z.GetNetCode() != net:
                continue
            for l in self.cu:
                if not z.IsOnLayer(l):
                    continue
                fill = z.GetFilledPolysList(l)
                for i in range(fill.OutlineCount()):
                    isl = fill.UnitSet(i)
                    pieces.append({"kind": "island", "item": z, "zone": z, "layer": l, "layers": [l], "poly": isl,
                                   "bbox": bbox_of(isl)})
        par = list(range(len(pieces)))

        def find(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a

        def union(a, c):
            ra, rc = find(a), find(c)
            if ra != rc:
                par[ra] = rc

        for i in range(n_items):  # KiCad's own item graph
            it = pieces[i]["item"]
            for nb in list(self.conn.GetConnectedTracks(it)) + list(self.conn.GetConnectedPads(it)):
                j = idx.get(ident(nb))
                if j is not None:
                    union(i, j)
        isl = [k for k in range(n_items, len(pieces))]
        for k in isl:
            P = pieces[k]
            l, poly, bb = P["layer"], P["poly"], P["bbox"]
            for i in range(n_items):
                Q = pieces[i]
                if l not in Q["layers"] or not overlaps(Q["bbox"], bb):
                    continue
                it = Q["item"]
                hit = False
                if Q["kind"] == "track":
                    for a in (it.GetStart(), it.GetEnd()):
                        if poly.Contains(a):
                            hit = True
                elif Q["kind"] == "via":  # a thermal relief leaves the via centre outside the fill
                    hit = poly.Contains(it.GetPosition()) or (it.FlashLayer(l) and intersects(item_poly(it, l), poly))
                else:
                    hit = intersects(item_poly(it, l), poly)
                if hit:
                    union(k, i)
            for k2 in isl:
                if k2 <= k or pieces[k2]["layer"] != l or not overlaps(pieces[k2]["bbox"], bb):
                    continue
                if intersects(poly, pieces[k2]["poly"]):
                    union(k, k2)
        roots = {}
        cid = [roots.setdefault(find(i), len(roots)) for i in range(len(pieces))]
        return pieces, cid

    # -- rasters ---------------------------------------------------------------------------------------
    def rasters(self, g, net, our_clr, w, via_d, via_drill, s, want_via):
        """Per layer: blocked cells for a track of width w (bool), cost-x3 cells (other-net fills); and if
        want_via, cells where a through via (via_d, via_drill) is blocked."""
        rect = g.rect(pad=max(w, via_d) + 2 * our_clr + 2 * self.hole_clr + self.h2h + 1000000)
        nl = len(self.cu)
        blk = [g.zeros() for _ in range(nl)]
        fill = [g.zeros() for _ in range(nl)]
        vblk = g.zeros() if want_via else None
        rv = via_d / 2.0
        rt = w / 2.0
        for li, l in enumerate(self.cu):
            for t, bb in zip(self.tracks, self.bb_tracks):
                if not overlaps(bb, rect) or not t.IsOnLayer(l):
                    continue
                if t.GetNetCode() == net:
                    continue
                gap = max(our_clr, t.GetOwnClearance(l), self.rule_clearance(net, t.GetNetCode()))
                vgap = max(gap + rv, self.hole_clr + via_drill / 2.0)  # our via: its land, and its hole
                if t.GetClass() == "PCB_VIA":
                    if not t.FlashLayer(l):
                        continue
                    r0 = t.GetWidth(l) / 2.0
                    raster_capsule(blk[li], g, t.GetPosition(), t.GetPosition(), r0 + gap + rt + s)
                    if want_via:
                        raster_capsule(vblk, g, t.GetPosition(), t.GetPosition(), r0 + vgap + s)
                elif t.GetClass() == "PCB_TRACK":
                    r0 = t.GetWidth() / 2.0
                    raster_capsule(blk[li], g, t.GetStart(), t.GetEnd(), r0 + gap + rt + s)
                    if want_via:
                        raster_capsule(vblk, g, t.GetStart(), t.GetEnd(), r0 + vgap + s)
                else:  # arc
                    raster_poly(blk[li], g, item_poly(t, l, gap + rt + s))
                    if want_via:
                        raster_poly(vblk, g, item_poly(t, l, vgap + s))
            for p, bb in zip(self.pads, self.bb_pads):
                if not overlaps(bb, rect) or not p.IsOnLayer(l) or p.GetNetCode() == net:
                    continue
                if not p.FlashLayer(l):
                    continue
                gap = max(our_clr, p.GetOwnClearance(l), self.rule_clearance(net, p.GetNetCode()))
                raster_poly(blk[li], g, item_poly(p, l, gap + rt + s))
                if want_via:
                    raster_poly(vblk, g, item_poly(p, l, max(gap + rv, self.hole_clr + via_drill / 2.0) + s))
            for d, bb in zip(self.graphics, self.bb_graphics):
                if not overlaps(bb, rect) or not d.IsOnLayer(l):
                    continue
                if hasattr(d, "GetNetCode") and d.GetNetCode() == net and net > 0:
                    continue
                gap = max(our_clr, self.rule_clearance(net, d.GetNetCode() if hasattr(d, "GetNetCode") else 0))
                raster_poly(blk[li], g, item_poly(d, l, gap + rt + s))
                if want_via:
                    raster_poly(vblk, g, item_poly(d, l, gap + rv + s))
            for z in self.zones:
                if z.GetNetCode() == net or not z.IsOnLayer(l):
                    continue
                f = z.GetFilledPolysList(l)
                if f.OutlineCount() == 0 or not overlaps(bbox_of(f), rect):
                    continue
                raster_poly(fill[li], g, clipped(f, g.rect(pad=1000)))
            for z in self.rule_areas:
                if not z.IsOnLayer(l) or not overlaps(bbox_of(z), rect):
                    continue
                zo = clipped(z.Outline(), rect)
                if z.GetDoNotAllowTracks():
                    raster_poly(blk[li], g, inflated(zo, rt + s))
                if want_via and z.GetDoNotAllowVias():
                    raster_poly(vblk, g, inflated(zo, rv + s))
            if l in self.outer:  # other nets' mask openings (solder_mask_bridge)
                ml = pcbnew.F_Mask if l == self.cu[0] else pcbnew.B_Mask
                for p, bb in zip(self.pads, self.bb_pads):
                    if p.GetNetCode() == net or not p.IsOnLayer(ml) or not overlaps(bb, rect):
                        continue
                    raster_poly(blk[li], g, item_poly(p, ml, rt + s))
        # holes (all layers): other nets -> hole clearance; every hole -> hole-to-hole for vias
        hb = g.zeros()
        hv = g.zeros() if want_via else None
        for t, bb in zip(self.tracks, self.bb_tracks):
            if t.GetClass() != "PCB_VIA" or not overlaps(bb, rect):
                continue
            r0 = t.GetDrillValue() / 2.0
            if t.GetNetCode() != net:
                raster_capsule(hb, g, t.GetPosition(), t.GetPosition(), r0 + self.hole_clr + rt + s)
                if want_via:
                    raster_capsule(hv, g, t.GetPosition(), t.GetPosition(), r0 + self.hole_clr + rv + s)
            if want_via:
                raster_capsule(hv, g, t.GetPosition(), t.GetPosition(), r0 + self.h2h + via_drill / 2.0 + s)
        for p, bb in zip(self.pads, self.bb_pads):
            if not p.HasHole() or not overlaps(bb, rect):
                continue
            if p.GetNetCode() != net or p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                ps = pcbnew.SHAPE_POLY_SET()
                p.TransformHoleToPolygon(ps, int(self.hole_clr + rt + s), MAXERR, pcbnew.ERROR_OUTSIDE)
                raster_poly(hb, g, ps)
                if want_via:
                    ps = pcbnew.SHAPE_POLY_SET()
                    p.TransformHoleToPolygon(ps, int(self.hole_clr + rv + s), MAXERR, pcbnew.ERROR_OUTSIDE)
                    raster_poly(hv, g, ps)
            if want_via:
                ps = pcbnew.SHAPE_POLY_SET()
                p.TransformHoleToPolygon(ps, int(self.h2h + via_drill / 2.0 + s), MAXERR, pcbnew.ERROR_OUTSIDE)
                raster_poly(hv, g, ps)
        inside_t = g.zeros()
        o = clipped(self.outline, g.rect(pad=self.edge_clr + via_d + 2000000))
        o.Deflate(int(self.edge_clr + rt + s), ROUND, MAXERR)
        raster_poly(inside_t, g, o)
        for li in range(nl):
            blk[li] |= hb
            blk[li] |= ~inside_t
        if want_via:
            inside_v = g.zeros()
            o = clipped(self.outline, g.rect(pad=self.edge_clr + via_d + 2000000))
            o.Deflate(int(self.edge_clr + rv + s), ROUND, MAXERR)
            raster_poly(inside_v, g, o)
            vblk |= hv
            vblk |= ~inside_v
        return blk, fill, vblk

    def piece_mask(self, g, P, li):
        """Cells inside piece P on layer index li (where an end point of a new track connects to it)."""
        m = g.zeros()
        l = self.cu[li]
        if l not in P["layers"]:
            return m
        it = P["item"]
        if P["kind"] == "island":
            raster_poly(m, g, clipped(P["poly"], g.rect(pad=1000)))
        elif P["kind"] == "track" and it.GetClass() == "PCB_TRACK":
            raster_capsule(m, g, it.GetStart(), it.GetEnd(), max(1.0, it.GetWidth() / 2.0 - 2000))
        elif P["kind"] == "via":
            if it.FlashLayer(l):
                raster_capsule(m, g, it.GetPosition(), it.GetPosition(), max(1.0, it.GetWidth(l) / 2.0 - 2000))
        elif P["kind"] == "pad":
            if it.FlashLayer(l):
                raster_poly(m, g, item_poly(it, l))
        else:
            raster_poly(m, g, item_poly(it, l))
        return m


def astar(free, fillc, vok, start, goal, via_cost, max_exp=3000000, corner_cut=False, info=None):
    """free[l] (ny, nx) bool, fillc[l] bool (cost x3), vok (ny, nx) bool or None; start/goal: lists of
    (ny, nx) bool masks per layer. Returns [(l, iy, ix)] or None. corner_cut: a diagonal step may pass two blocked
    orthogonal neighbours. info (dict): gets "border" = whether any cell reached from the start lies on the
    window's border (False after an exhausted search: the start is enclosed inside the window)."""
    nl = len(free)
    ny, nx = free[0].shape
    if info is not None:
        info["border"] = False
    N = ny * nx
    g = np.full(nl * N, np.inf, dtype=np.float32)
    came = np.full(nl * N, -1, dtype=np.int64)
    goal_flat = np.concatenate([goal[l].ravel() & free[l].ravel() for l in range(nl)])
    gy, gx = [], []
    for l in range(nl):
        yy, xx = np.nonzero(goal[l] & free[l])
        gy.append(yy)
        gx.append(xx)
    gy = np.concatenate(gy)
    gx = np.concatenate(gx)
    if len(gy) == 0:
        return None, "goal has no free cell"
    gxa, gxb, gya, gyb = gx.min(), gx.max(), gy.min(), gy.max()

    def h(iy, ix):
        dx = max(gxa - ix, 0, ix - gxb)
        dy = max(gya - iy, 0, iy - gyb)
        return max(dx, dy) + 0.41421356 * min(dx, dy)

    heap = []
    for l in range(nl):
        st = start[l] & free[l]
        if not st.any():
            continue
        # every start cell costs 0; only the region's boundary cells (a free non-start neighbour) and, for via
        # sites, a sample of interior cells are pushed: a shortest path leaves the region at its boundary
        inner = st.copy()
        pad = np.pad(st, 1, constant_values=False)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx or dy:
                    inner &= pad[1 + dy:1 + dy + ny, 1 + dx:1 + dx + nx]
        bnd = st & ~inner
        g.reshape(nl, ny, nx)[l][st] = 0.0
        yy, xx = np.nonzero(bnd)
        cand = list(zip(yy.tolist(), xx.tolist()))
        if vok is not None:
            yy, xx = np.nonzero(inner & vok)
            step = max(1, len(yy) // 4000) if not corner_cut else 1
            cand += list(zip(yy[::step].tolist(), xx[::step].tolist()))
        for iy, ix in cand:
            heapq.heappush(heap, (h(iy, ix), 0.0, l * N + iy * nx + ix))
    if not heap:
        return None, "start has no free cell"
    freef = [f.ravel() for f in free]
    fillf = [f.ravel() for f in fillc]
    vokf = vok.ravel() if vok is not None else None
    moves = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
             (1, 1, 1.41421356), (1, -1, 1.41421356), (-1, 1, 1.41421356), (-1, -1, 1.41421356)]
    exp = 0
    while heap:
        f, gc, s = heapq.heappop(heap)
        if gc > g[s]:
            continue
        if goal_flat[s]:
            path = [s]
            while came[path[-1]] >= 0:
                path.append(int(came[path[-1]]))
            path.reverse()
            return [(q // N, (q % N) // nx, q % nx) for q in path], "found (%d expansions)" % exp
        exp += 1
        if exp > max_exp:
            if info is not None:
                info["border"] = True  # unknown: treat as not enclosed
            return None, "search limit (%d expansions)" % max_exp
        l, c = divmod(s, N)
        iy, ix = divmod(c, nx)
        if info is not None and (ix == 0 or iy == 0 or ix == nx - 1 or iy == ny - 1):
            info["border"] = True
        fr = freef[l]
        for dx, dy, cost in moves:
            jx, jy = ix + dx, iy + dy
            if jx < 0 or jy < 0 or jx >= nx or jy >= ny:
                continue
            cc = jy * nx + jx
            if not fr[cc]:
                continue
            if dx and dy and not corner_cut and (not fr[iy * nx + jx] or not fr[jy * nx + ix]):
                continue
            step = cost * (3.0 if fillf[l][cc] else 1.0)
            t = l * N + cc
            ng = gc + step
            if ng < g[t]:
                g[t] = ng
                came[t] = s
                heapq.heappush(heap, (ng + h(jy, jx), ng, t))
        if vokf is not None and vokf[c]:
            for l2 in range(nl):
                if l2 == l or not freef[l2][c]:
                    continue
                t = l2 * N + c
                ng = gc + via_cost
                if ng < g[t]:
                    g[t] = ng
                    came[t] = s
                    heapq.heappush(heap, (ng + h(iy, ix), ng, t))
    return None, "no path in the window (%d expansions)" % exp


def path_parts(g, cu, path):
    """Grid path -> [{"kind": "track", "layer", "a", "b"}, {"kind": "via", "at"}] (collinear steps merged)."""
    parts = []
    runs = []
    cur = [path[0]]
    for q in path[1:]:
        if q[0] != cur[-1][0]:
            runs.append(cur)
            parts_via = (q[1], q[2])
            runs.append(("via", parts_via))
            cur = [q]
        else:
            cur.append(q)
    runs.append(cur)
    for r in runs:
        if isinstance(r, tuple):
            parts.append({"kind": "via", "at": g.pt(r[1][1], r[1][0])})
            continue
        if len(r) < 2:
            continue
        pts = [r[0]]
        for k in range(1, len(r) - 1):
            a, m, c = r[k - 1], r[k], r[k + 1]
            if (m[1] - a[1], m[2] - a[2]) != (c[1] - m[1], c[2] - m[2]):
                pts.append(m)
        pts.append(r[-1])
        for a, c in zip(pts[:-1], pts[1:]):
            parts.append({"kind": "track", "layer": cu[a[0]], "a": g.pt(a[2], a[1]), "b": g.pt(c[2], c[1])})
    return parts


def nearest_on(ps, px, py):
    """(nearest point on the outlines / holes of ps to (px, py), distance), numpy over all segments."""
    rings = rings_of(ps)
    if not rings:
        return None, None
    a = np.concatenate(rings)
    b2 = np.concatenate([np.roll(r, -1, axis=0) for r in rings])
    d = b2 - a
    L2 = (d ** 2).sum(axis=1)
    t = np.where(L2 > 0, ((px - a[:, 0]) * d[:, 0] + (py - a[:, 1]) * d[:, 1]) / np.where(L2 > 0, L2, 1), 0.0)
    t = np.clip(t, 0.0, 1.0)
    q = a + t[:, None] * d
    dd = np.hypot(q[:, 0] - px, q[:, 1] - py)
    k = int(np.argmin(dd))
    return (int(round(q[k, 0])), int(round(q[k, 1]))), float(dd[k])


def piece_shape(bd, P):
    if P["kind"] == "island":
        return P["poly"]
    ps = pcbnew.SHAPE_POLY_SET()
    for l in P["layers"][:1] + P["layers"][-1:]:
        ps.Append(item_poly(P["item"], l))
    return ps


def nearest_pieces(bd, pieces, ca, cb, top=8):
    """(small piece, point on it, point on the other piece, distance): the closest pair of pieces between
    sets ca and cb (bounding-box gap first, then the true distance from the smaller piece's centre)."""
    A = np.array([pieces[i]["bbox"] for i in ca], dtype=np.float64)
    B = np.array([pieces[j]["bbox"] for j in cb], dtype=np.float64)
    cands = []
    for k in range(len(A)):
        dx = np.maximum(0, np.maximum(B[:, 0] - A[k, 2], A[k, 0] - B[:, 2]))
        dy = np.maximum(0, np.maximum(B[:, 1] - A[k, 3], A[k, 1] - B[:, 3]))
        d = np.hypot(dx, dy)
        for j in np.argsort(d)[:top].tolist():
            cands.append((float(d[j]), ca[k], cb[j]))
    cands.sort()
    best = None
    for _, i, j in cands[:top * 4]:
        bi, bj = pieces[i]["bbox"], pieces[j]["bbox"]
        ai = (bi[2] - bi[0]) * (bi[3] - bi[1])
        aj = (bj[2] - bj[0]) * (bj[3] - bj[1])
        sm, bg = (i, j) if ai <= aj else (j, i)
        bs = pieces[sm]["bbox"]
        c = pcbnew.VECTOR2I(int((bs[0] + bs[2]) / 2), int((bs[1] + bs[3]) / 2))
        # nearest point by numpy (KiCad 9's SquaredDistanceToPolygon leaves aNearest unset when the first
        # segment is the nearest one)
        try:
            shp = piece_shape(bd, pieces[bg])
            if shp.Contains(c):
                qq, d = (c.x, c.y), 0.0
            else:
                qq, d = nearest_on(shp, c.x, c.y)
        except Exception:  # noqa: BLE001
            qq, d = None, None
        if qq is None:
            bb = pieces[bg]["bbox"]
            qq = (min(max(c.x, bb[0]), bb[2]), min(max(c.y, bb[1]), bb[3]))
            d = math.hypot(qq[0] - c.x, qq[1] - c.y)
        if best is None or d < best[3]:
            best = (sm, (c.x, c.y), qq, d)
    return best


def grid_margin(rr, w):
    """Distance added to every blocked radius. A path is a polyline through free cell centres (steps rr or
    rr*sqrt2 long); a step whose two ends are at least R + s from an obstacle whose inflated shape has corner radius
    >= R comes no closer than R + s - L^2 / (8 R) to it, with L = rr*sqrt2. The smallest such R is w/2 (keepouts,
    mask openings); so s = L^2 / (8 * w/2) * 1.25, at least 2 um (polygons are approximated outside by <= 1 um)."""
    L2 = 2.0 * rr * rr
    return max(2000.0, 1.25 * L2 / (8.0 * max(w / 2.0, 1.0)))


def route(bd, net, pieces, ca, cb, w, via_d, via_drill, our_clr, r=25000, margins=(1000000, 3000000),
          max_cells=1200000, via_cost=60.0):
    """Route from piece set ca to piece set cb of `net`. Returns (parts, note)."""
    sm, c, q, dist = nearest_pieces(bd, pieces, ca, cb)
    notes = ["nearest pieces %.3f mm apart" % (dist / 1e6)]
    for m in margins:
        bs = pieces[sm]["bbox"]
        x0 = min(bs[0], c[0], q[0]) - m
        y0 = min(bs[1], c[1], q[1]) - m
        x1 = max(bs[2], c[0], q[0]) + m
        y1 = max(bs[3], c[1], q[1]) + m
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        half = 15000000  # at most 30 x 30 mm
        x0, x1 = max(x0, cx - half), min(x1, cx + half)
        y0, y1 = max(y0, cy - half), min(y1, cy + half)
        rr = r
        while (x1 - x0) / rr * (y1 - y0) / rr > max_cells:
            rr *= 1.5
        # cell centres on absolute multiples of rr (BGA pitches 0.5 / 0.65 / 0.8 / 1.0 mm and the channels midway
        # between their vias then fall on grid lines)
        x0 = math.floor((x0 + rr / 2.0) / rr) * rr - rr / 2.0
        y0 = math.floor((y0 + rr / 2.0) / rr) * rr - rr / 2.0
        g = Grid(x0, y0, x1, y1, rr)
        s = grid_margin(rr, w)
        blk, fillc, vblk = bd.rasters(g, net, our_clr, w, via_d, via_drill, s, want_via=True)
        nl = len(bd.cu)
        free = [~blk[l] for l in range(nl)]
        win = g.rect()
        sa = [g.zeros() for _ in range(nl)]
        sb = [g.zeros() for _ in range(nl)]
        for k in ca:
            if overlaps(pieces[k]["bbox"], win):
                for li in range(nl):
                    sa[li] |= bd.piece_mask(g, pieces[k], li)
        for k in cb:
            if overlaps(pieces[k]["bbox"], win):
                for li in range(nl):
                    sb[li] |= bd.piece_mask(g, pieces[k], li)
        vok = ~vblk
        path, why = astar(free, fillc, vok, sa, sb, via_cost)
        notes.append("window %.1f x %.1f mm at %.0f um: %s" % ((x1 - x0) / 1e6, (y1 - y0) / 1e6, rr / 1000.0, why))
        if path:
            parts = path_parts(g, bd.cu, path)
            if not parts:
                # the two clusters' copper already overlaps here, but KiCad joins items only where an anchor (track
                # end, pad, via) lies in the other's copper: a two-cell stub with one end in the overlap does that
                l, iy, ix = path[-1]
                for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    jy, jx = iy + dy, ix + dx
                    if 0 <= jy < g.ny and 0 <= jx < g.nx and free[l][jy, jx] and (sa[l][jy, jx] or sb[l][jy, jx]):
                        parts = [{"kind": "track", "layer": bd.cu[l], "a": g.pt(ix, iy), "b": g.pt(jx, jy)}]
                        notes.append("copper overlaps without an anchor: stub track")
                        break
            if parts:
                return parts, "; ".join(notes)
    enc = enclosed(bd, net, pieces, ca, cb, our_clr)
    if enc:
        notes.append(enc)
    return None, "; ".join(notes)


LAST_ENC = {}  # diagnostics of the last enclosure search


def dilate(m, n=1):
    for _ in range(n):
        p = np.pad(m, 1, constant_values=False)
        o = m.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                o |= p[1 + dy:1 + dy + m.shape[0], 1 + dx:1 + dx + m.shape[1]]
        m = o
    return m


def enclosed(bd, net, pieces, ca, cb, our_clr, r=25000, margin=2000000):
    """Impossibility check after a failed search: take the cluster of the two whose pieces fit in a window
    (its bbox + margin, at most 30 mm), use the board's minimum track width and smallest legal through via, shrink
    every blocked radius by the half cell diagonal (+ 1.5 um for the polygon approximation) so that every cell a
    legal continuous track or via passes through stays free, allow corner cutting, and search from that cluster.
    If the search exhausts without reaching the window's border or the other cluster, no legal path exists under
    the model's rules (net-class clearance, hole clearance, edge clearance, keepouts, mask openings), whatever the
    grid. Not run when the board's custom rules set any clearance type (they could lower one). Returns a note,
    or None."""
    if bd.rule_types & {"clearance", "hole_clearance", "edge_clearance", "hole_to_hole", "physical_clearance",
                        "physical_hole_clearance", "unknown", "relaxed"}:
        return None
    ds = bd.ds
    try:
        w = int(ds.m_TrackMinWidth)
        via_drill = int(ds.m_MinThroughDrill)
        via_d = max(int(ds.m_ViasMinSize), via_drill + 2 * int(ds.m_ViasMinAnnularWidth))
    except Exception:  # noqa: BLE001
        return None
    if w <= 0 or via_drill <= 0:
        return None
    for side, other in ((ca, cb), (cb, ca)):
        bb = np.array([pieces[k]["bbox"] for k in side], dtype=float)
        x0, y0 = bb[:, 0].min() - margin, bb[:, 1].min() - margin
        x1, y1 = bb[:, 2].max() + margin, bb[:, 3].max() + margin
        if x1 - x0 > 30e6 or y1 - y0 > 30e6:
            continue
        rr = r
        while (x1 - x0) / rr * (y1 - y0) / rr > 1500000:
            rr *= 1.5
        g = Grid(x0, y0, x1, y1, rr)
        s = -(rr * 0.70711 + 1500.0)
        blk, fillc, vblk = bd.rasters(g, net, our_clr, w, via_d, via_drill, s, want_via=True)
        nl = len(bd.cu)
        win = g.rect()
        st = [g.zeros() for _ in range(nl)]
        gl = [g.zeros() for _ in range(nl)]
        for k in side:
            for li in range(nl):
                st[li] |= bd.piece_mask(g, pieces[k], li)
        for k in other:
            if overlaps(pieces[k]["bbox"], win):
                for li in range(nl):
                    gl[li] |= bd.piece_mask(g, pieces[k], li)
        st = [dilate(m, 2) for m in st]
        gl = [dilate(m, 2) for m in gl]
        if any(m[0, :].any() or m[-1, :].any() or m[:, 0].any() or m[:, -1].any() for m in st):
            continue
        info = {}
        path, why = astar([~x for x in blk], fillc, ~vblk, st, gl, 60.0, max_exp=4000000, corner_cut=True, info=info)
        LAST_ENC.clear()
        LAST_ENC.update({"side": "first" if side is ca else "second", "window_mm": [(x1 - x0) / 1e6, (y1 - y0) / 1e6],
                         "r": rr, "s": s, "w": w, "via": [via_d, via_drill], "why": why, "border": info.get("border"),
                         "path": len(path) if path else 0})
        if path is None and not info.get("border") and "no path" in why:
            return ("enclosed: the %s cluster (%d pieces) cannot be left on any layer by a %.3f mm track or a "
                    "%.3f/%.3f mm via, even with every blocked radius %.1f um smaller and corner cutting (%s)" % (
                        "first" if side is ca else "second", len(side), w / 1e6, via_d / 1e6, via_drill / 1e6,
                        -s / 1000.0, why))
        return None
    return None
