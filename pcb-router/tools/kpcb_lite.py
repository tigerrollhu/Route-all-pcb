"""Plain Python reader of a KiCad 6-9 .kicad_pcb (no pcbnew): nets, copper layers, footprints with pads, vias, copper
zones, and pad geometry (point-to-copper distance in nm). Used by the judge-side via-in-pad measurements
(lk_vip_kpcb.py); never by a router process.

Conventions (KiCad file format): lengths in mm -> nm (int); a footprint (at X Y A) places a pad (at x y a) at
(X, Y) + rot(x, y; A); the pad's own angle a is absolute (it already includes A); rot(v; t) = (vx cos t + vy sin t,
-vx sin t + vy cos t) in KiCad's y-down frame. Shapes: circle, rect, roundrect (corner = rratio * min(w, h)), oval,
trapezoid (rect_delta), chamfered rect (as rect: a slight over-reach at the chamfered corners), custom (anchor rect /
circle plus gr_poly / gr_line / gr_circle / gr_rect / gr_arc primitives in the pad's frame)."""
import math
import re

TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
# lists never read here (zone fills, tracks, board graphics): skipped while parsing, so a routed board with large
# zone fills stays small in memory
SKIP = frozenset(("filled_polygon", "fill_segments", "segment", "gr_line", "gr_arc", "gr_text", "gr_poly",
                  "gr_rect", "gr_circle", "dimension", "image", "embedded_files", "group", "generated"))


def parse(text):
    stack, cur = [], []
    skip = 0  # > 0: inside a skipped list, its paren depth
    fresh = False  # the previous token was "(" (the next one names the list)
    for m in TOK.finditer(text):
        t = m.group(0)
        if skip:
            if t == "(":
                skip += 1
            elif t == ")":
                skip -= 1
            continue
        if t == "(":
            stack.append(cur)
            cur = []
            fresh = True
            continue
        if fresh and t in SKIP and len(stack) >= 1 and not (t.startswith("gr_") and len(stack) > 2):
            # a skipped list: drop the list just opened (board-level gr_* only; pad primitives are kept)
            cur = stack.pop()
            skip = 1
            fresh = False
            continue
        fresh = False
        if t == ")":
            done = cur
            cur = stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1].replace('\\"', '"') if t[0] == '"' else t)
    return cur[0]


def kids(node, name):
    return [x for x in node[1:] if isinstance(x, list) and x and x[0] == name]


def kid(node, name):
    for x in node[1:]:
        if isinstance(x, list) and x and x[0] == name:
            return x
    return None


def val(node, name, i=1, default=None):
    k = kid(node, name)
    return k[i] if k is not None and len(k) > i else default


def nm(v):
    return int(round(float(v) * 1e6))


def rot(x, y, deg):
    if not deg:
        return x, y
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return x * c + y * s, -x * s + y * c


def unrot(x, y, deg):
    return rot(x, y, -deg)


def seg_d(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def in_poly(px, py, pts):
    c = False
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            c = not c
    return c


def poly_d(px, py, pts):
    if len(pts) >= 3 and in_poly(px, py, pts):
        return 0.0
    n = len(pts)
    return min(seg_d(px, py, *pts[i], *pts[(i + 1) % n]) for i in range(n)) if n > 1 else math.hypot(px - pts[0][0], py - pts[0][1])


def rect_d(x, y, hw, hh):
    return math.hypot(max(abs(x) - hw, 0.0), max(abs(y) - hh, 0.0))


def pts_of(node):
    out = []
    p = kid(node, "pts")
    if p is None:
        return out
    for q in p[1:]:
        if isinstance(q, list) and q[0] == "xy":
            out.append((nm(q[1]), nm(q[2])))
        elif isinstance(q, list) and q[0] == "arc":
            a, m_, e = kid(q, "start"), kid(q, "mid"), kid(q, "end")
            out += arc_pts((nm(a[1]), nm(a[2])), (nm(m_[1]), nm(m_[2])), (nm(e[1]), nm(e[2])))
    return out


def arc_pts(a, m, e, n=12):
    ax, ay = a
    bx, by = m
    cx, cy = e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return [a, m, e]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, t1, t2 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, e))

    def norm(t):
        return (t - t0) % (2 * math.pi)
    sweep = norm(t2)
    if norm(t1) > sweep:
        sweep -= 2 * math.pi
    return [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n)) for i in range(n + 1)]


class Pad:
    __slots__ = ("num", "kind", "shape", "x", "y", "a", "w", "h", "layers", "net", "netname", "rratio", "delta",
                 "anchor", "prims", "paste_margin", "paste_ratio", "zone_connect", "props", "fp", "uuid", "ox", "oy",
                 "clearance")

    def dist(self, px, py):
        """Distance (nm) from board point (px, py) to the pad's copper (0 inside). The copper is centred on the shape
        position (KiCad PAD::ShapePos: the anchor x, y plus the (drill (offset ..)) rotated by the pad angle)."""
        x, y = unrot(px - self.x - self.ox, py - self.y - self.oy, self.a)
        return self.local_d(x, y)

    def sx(self):
        """Shape centre x (anchor + rotated offset)."""
        return self.x + self.ox

    def sy(self):
        return self.y + self.oy

    def local_d(self, x, y):
        s, hw, hh = self.shape, self.w / 2, self.h / 2
        if s == "circle":
            return max(math.hypot(x, y) - hw, 0.0)
        if s in ("rect", "chamfered"):
            return rect_d(x, y, hw, hh)
        if s == "roundrect":
            rr = self.rratio * min(self.w, self.h)
            return max(rect_d(x, y, hw - rr, hh - rr) - rr, 0.0)
        if s == "oval":
            if self.w >= self.h:
                return max(seg_d(x, y, -(hw - hh), 0, hw - hh, 0) - hh, 0.0)
            return max(seg_d(x, y, 0, -(hh - hw), 0, hh - hw) - hw, 0.0)
        if s == "trapezoid":
            dx, dy = self.delta
            pts = [(-hw - dy / 2, hh + dx / 2), (hw + dy / 2, hh - dx / 2), (hw - dy / 2, -hh + dx / 2),
                   (-hw + dy / 2, -hh - dx / 2)]
            return poly_d(x, y, pts)
        if s == "custom":
            if self.anchor == "circle":
                d = max(math.hypot(x, y) - hw, 0.0)
            else:
                d = rect_d(x, y, hw, hh)
            for kind, geo, wd in self.prims:
                if kind == "poly":
                    e = max(poly_d(x, y, geo) - wd / 2, 0.0)
                elif kind == "line":
                    e = max(seg_d(x, y, *geo) - wd / 2, 0.0)
                elif kind == "circle":
                    cx, cy, r, filled = geo
                    dd = math.hypot(x - cx, y - cy)
                    e = max(dd - r - wd / 2, 0.0) if filled else max(abs(dd - r) - wd / 2, 0.0)
                else:
                    e = float("inf")
                d = min(d, e)
            return d
        return rect_d(x, y, hw, hh)

    def area(self):
        s = self.shape
        if s == "circle":
            return math.pi * (self.w / 2) ** 2
        if s == "oval":
            r = min(self.w, self.h) / 2
            return (max(self.w, self.h) - 2 * r) * 2 * r + math.pi * r * r
        if s == "custom":
            a = self.w * self.h
            for kind, geo, wd in self.prims:
                if kind == "poly" and len(geo) >= 3:
                    a = max(a, abs(sum(geo[i][0] * geo[(i + 1) % len(geo)][1] - geo[(i + 1) % len(geo)][0] * geo[i][1]
                                       for i in range(len(geo)))) / 2)
            return a
        return self.w * self.h


class Board:
    def __init__(self, path):
        root = parse(open(path, encoding="utf-8", errors="replace").read())
        self.nets = {}
        for n in kids(root, "net"):
            if len(n) > 2:
                self.nets[int(n[1])] = n[2]
        cu = []
        ly = kid(root, "layers")
        for l in (ly[1:] if ly else []):
            if isinstance(l, list) and len(l) > 1 and str(l[1]).endswith(".Cu"):
                cu.append(l[1])

        def order(name):
            if name == "F.Cu":
                return -1
            if name == "B.Cu":
                return 10 ** 6
            m = re.match(r"In(\d+)\.Cu", name)
            return int(m.group(1)) if m else 10 ** 5
        self.cu = sorted(cu, key=order)
        setup = kid(root, "setup")
        s_txt = repr(setup) if setup is not None else ""
        # KiCad 9 board-setup via protection (IPC-4761): (filling yes) and (capping yes) in the setup block
        self.setup_filled_capped = bool(re.search(r"'filling', '(yes|true)'", s_txt)) and bool(
            re.search(r"'capping', '(yes|true)'", s_txt))
        self.fps, self.pads, self.vias, self.zones = [], [], [], []
        for f in kids(root, "footprint") + kids(root, "module"):
            self._fp(f)
        for v in kids(root, "via"):
            at = kid(v, "at")
            lays = [x for x in (kid(v, "layers") or [None])[1:]]
            netv = kid(v, "net")
            self.vias.append({"x": nm(at[1]), "y": nm(at[2]), "dia": nm(val(v, "size")), "drill": nm(val(v, "drill")),
                              "layers": lays, "net": int(netv[1]) if netv else 0,
                              "type": v[1] if len(v) > 1 and isinstance(v[1], str) else "through",
                              "remove_unused": val(v, "remove_unused_layers") in ("yes", None) and kid(v, "remove_unused_layers") is not None,
                              "keep_end": val(v, "keep_end_layers") in ("yes", None) and kid(v, "keep_end_layers") is not None})
        for z in kids(root, "zone"):
            netz = kid(z, "net")
            lays = []
            if kid(z, "layer") is not None:
                lays = [val(z, "layer")]
            elif kid(z, "layers") is not None:
                lays = list(kid(z, "layers")[1:])
            cp = kid(z, "connect_pads")
            mode = "thermal"
            if cp is not None and len(cp) > 1 and isinstance(cp[1], str):
                mode = cp[1]
            if kid(z, "keepout") is not None:
                continue
            polys = [pts_of(p) for p in kids(z, "polygon")]
            self.zones.append({"net": int(netz[1]) if netz else 0, "name": val(z, "net_name", default=""),
                               "layers": lays, "mode": mode, "outlines": [p for p in polys if len(p) >= 3]})
        self.grid = {}
        for p in self.pads:
            r = max(p.w, p.h) / 2 + 10 ** 6  # + 1 mm: any via land up to 2 mm across that reaches the pad
            for kind, geo, wd in p.prims:
                xs = [g[0] for g in geo] if kind == "poly" else ([geo[0], geo[2]] if kind == "line" else [geo[0] - geo[2], geo[0] + geo[2]])
                ys = [g[1] for g in geo] if kind == "poly" else ([geo[1], geo[3]] if kind == "line" else [geo[1] - geo[2], geo[1] + geo[2]])
                if xs and ys:
                    r = max(r, max(abs(v) for v in xs + ys) * 1.42 + wd + 10 ** 6)
            for cx in range(int((p.sx() - r) // 10 ** 6), int((p.sx() + r) // 10 ** 6) + 1):
                for cy in range(int((p.sy() - r) // 10 ** 6), int((p.sy() + r) // 10 ** 6) + 1):
                    self.grid.setdefault((cx, cy), []).append(p)

    def _fp(self, f):
        at = kid(f, "at")
        fx, fy = nm(at[1]), nm(at[2])
        fa = float(at[3]) if len(at) > 3 else 0.0
        ref = None
        props = {}
        for p in kids(f, "property"):
            if len(p) > 2 and isinstance(p[1], str) and isinstance(p[2], str):
                props[p[1]] = p[2]
            if len(p) > 2 and p[1] == "Reference":
                ref = p[2]
        if ref is None:
            for t in kids(f, "fp_text"):
                if len(t) > 2 and t[1] == "reference":
                    ref = t[2]
        attr = kid(f, "attr")
        fp = {"lib": f[1] if len(f) > 1 and isinstance(f[1], str) else "", "ref": ref or "?", "layer": val(f, "layer"),
              "paste_margin": nm(val(f, "solder_paste_margin")) if val(f, "solder_paste_margin") else None,
              "paste_ratio": float(val(f, "solder_paste_margin_ratio")) if val(f, "solder_paste_margin_ratio") else None,
              "zone_connect": int(val(f, "zone_connect")) if val(f, "zone_connect") else None,
              # the footprint's local clearance override, (clearance x) in the footprint itself (None: not set)
              "clearance": nm(val(f, "clearance")) if val(f, "clearance") is not None else None,
              "attr": list(attr[1:]) if attr else [], "pads": [], "paste_items": [], "props": props}
        for g in kids(f, "fp_poly") + kids(f, "fp_rect") + kids(f, "fp_circle"):
            lay = val(g, "layer")
            if lay and lay.endswith(".Paste"):
                if g[0] == "fp_poly":
                    pts = pts_of(g)
                    c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else None
                elif g[0] == "fp_rect":
                    s, e = kid(g, "start"), kid(g, "end")
                    c = ((nm(s[1]) + nm(e[1])) / 2, (nm(s[2]) + nm(e[2])) / 2)
                else:
                    s = kid(g, "center")
                    c = (nm(s[1]), nm(s[2]))
                if c:
                    bx, by = rot(c[0], c[1], fa)
                    fp["paste_items"].append((lay, fx + bx, fy + by))
        for p in kids(f, "pad"):
            pad = Pad()
            pad.num = p[1] if len(p) > 1 else ""
            pad.kind = p[2] if len(p) > 2 else ""
            pad.shape = p[3] if len(p) > 3 else "rect"
            pat = kid(p, "at")
            lx, ly_ = nm(pat[1]), nm(pat[2])
            pad.a = float(pat[3]) if len(pat) > 3 else 0.0
            bx, by = rot(lx, ly_, fa)
            pad.x, pad.y = fx + bx, fy + by
            # (drill (offset dx dy)): the copper sits at the anchor + the offset rotated by the pad angle (A 11-15:
            # missing before, which misplaced the copper of offset pads, e.g. the "_Handsoldering" footprints)
            dr = kid(p, "drill")
            off = kid(dr, "offset") if dr is not None else None
            pad.ox, pad.oy = (rot(nm(off[1]), nm(off[2]), pad.a) if off is not None and len(off) > 2 else (0.0, 0.0))
            sz = kid(p, "size")
            pad.w, pad.h = nm(sz[1]), nm(sz[2]) if len(sz) > 2 else nm(sz[1])
            pad.layers = list((kid(p, "layers") or ["layers"])[1:])
            netp = kid(p, "net")
            pad.net = int(netp[1]) if netp else 0
            pad.netname = netp[2] if netp is not None and len(netp) > 2 else self.nets.get(pad.net, "")
            pad.rratio = float(val(p, "roundrect_rratio", default=0.25))
            rd = kid(p, "rect_delta")
            pad.delta = (nm(rd[1]), nm(rd[2])) if rd else (0, 0)
            if pad.shape == "rect" and kid(p, "chamfer") is not None:
                pad.shape = "chamfered"
            opt = kid(p, "options")
            pad.anchor = val(opt, "anchor", default="rect") if opt is not None else "rect"
            pad.prims = []
            pr = kid(p, "primitives")
            if pr is not None:
                for g in pr[1:]:
                    if not isinstance(g, list):
                        continue
                    wd = nm(val(g, "width", default="0"))
                    if g[0] == "gr_poly":
                        pad.prims.append(("poly", pts_of(g), wd))
                    elif g[0] == "gr_line":
                        s, e = kid(g, "start"), kid(g, "end")
                        pad.prims.append(("line", (nm(s[1]), nm(s[2]), nm(e[1]), nm(e[2])), wd))
                    elif g[0] == "gr_rect":
                        s, e = kid(g, "start"), kid(g, "end")
                        x0, y0, x1, y1 = nm(s[1]), nm(s[2]), nm(e[1]), nm(e[2])
                        pad.prims.append(("poly", [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], wd))
                    elif g[0] == "gr_circle":
                        c, e = kid(g, "center"), kid(g, "end")
                        r = math.hypot(nm(e[1]) - nm(c[1]), nm(e[2]) - nm(c[2]))
                        filled = val(g, "fill") in ("yes", "solid")
                        pad.prims.append(("circle", (nm(c[1]), nm(c[2]), r, filled), wd))
                    elif g[0] == "gr_arc":
                        s, m_, e = kid(g, "start"), kid(g, "mid"), kid(g, "end")
                        if m_ is not None:
                            pts = arc_pts((nm(s[1]), nm(s[2])), (nm(m_[1]), nm(m_[2])), (nm(e[1]), nm(e[2])))
                            for i in range(len(pts) - 1):
                                pad.prims.append(("line", (*pts[i], *pts[i + 1]), wd))
            pad.paste_margin = nm(val(p, "solder_paste_margin")) if val(p, "solder_paste_margin") else None
            pad.paste_ratio = float(val(p, "solder_paste_margin_ratio")) if val(p, "solder_paste_margin_ratio") else None
            pad.zone_connect = int(val(p, "zone_connect")) if val(p, "zone_connect") else None
            # the pad's local clearance override, (clearance x) in the pad itself (None: not set)
            pad.clearance = nm(val(p, "clearance")) if val(p, "clearance") is not None else None
            pad.props = [x[1] for x in kids(p, "property") if len(x) > 1]
            pad.fp = fp
            pad.uuid = val(p, "uuid") or val(p, "tstamp")
            fp["pads"].append(pad)
            self.pads.append(pad)
        self.fps.append(fp)

    def pads_near(self, x, y):
        seen = set()
        for p in self.grid.get((int(x // 10 ** 6), int(y // 10 ** 6)), ()):
            if id(p) not in seen:
                seen.add(id(p))
                yield p

    def span(self, v):
        """The copper layers a via spans (by its two end layers in the stack order)."""
        lays = [l for l in v["layers"] if l in self.cu]
        if len(lays) < 2 or v["type"] == "through":
            if v["type"] == "through":
                return list(self.cu)
        idx = sorted(self.cu.index(l) for l in lays) if lays else [0, len(self.cu) - 1]
        return self.cu[idx[0]:idx[-1] + 1]
