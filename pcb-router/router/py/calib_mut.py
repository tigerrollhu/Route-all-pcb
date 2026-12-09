"""M0b mutation test on the hard boards (target 2). Owner: B.

Two KiCad DRC runs per board. `deep`: every planned stub / via at 10 µm from its feature F, so KiCad prints the value it
requires for the pair. `mut`: the same items at KiCad's value -δ or +δ (δ = 0.6 or 2 µm, alternating) plus the
families without a printed value (width, via size, mask). Compared per item with `pcbr check` on the same copper.

Modes (venv unless noted; <dir> = runs\\m0b\\mut_<board>, holding the calib_hard export of the board in <dir>\\base):
  plan    <dir> [--seed 5] [--n 170]          candidate pairs -> deep.json
  apply   <dir> <stage>                       KiCad py: <stage>.kicad_pcb (+ .kicad_pro/.kicad_dru), uuids, KiCad nets
  drc     <dir> <stage>                       kicad-cli DRC -> <stage>_drc.json
  plan2   <dir>                               deep DRC values -> mut.json
  compare <dir> <stage>                       pcbr check on base routes + items -> <stage>_result.json
"""
import json
import math
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import calib_hard as ch  # noqa: E402

DEEP = 10000
ISO = 30000  # nm, isolation margin beyond the largest requirement
LEN = 40000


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


# ----------------------------------------------------------------------------- board model (shapely)

class Board:
    def __init__(self, d):
        from shapely.geometry import LineString, Point, Polygon
        self.P, self.LS, self.PG = Point, LineString, Polygon
        self.rules, self.nets, self.net_cls, self.cls_names = {}, {}, {}, {}
        self.nl = 0
        self.feats = []   # dict(cat, sub, layers(set), net, core, r, label, pad, attr)
        self.regions = {}  # rid -> (name, [Polygon])
        self.cterm_cls = set()
        self.profile_w = {}
        self.pads = {}
        self.outline = []
        mode_region = None
        with open(os.path.join(d, "board.pcbr"), encoding="ascii") as f:
            for line in f:
                t = line.split()
                if not t:
                    continue
                k = t[0]
                if k == "RULE":
                    self.rules[t[1]] = int(t[2])
                elif k == "LAYER":
                    self.nl += 1
                elif k == "CLASS":
                    self.cls_names[int(t[1])] = dec(t[2])
                elif k == "PROFILE":
                    self.profile_w.setdefault(int(t[2]), int(t[3]))
                elif k == "NET":
                    self.nets[int(t[1])] = dec(t[2])
                    self.net_cls[int(t[1])] = int(t[3])
                elif k == "REGION":
                    self.regions[int(t[1])] = (dec(t[4]), [])
                elif k == "RPOLY":
                    self.regions[int(t[1])][1].append(self.poly(t[2:])[0])
                elif k == "CTERM":
                    for c in (t[2], t[4]):
                        if c != "*":
                            self.cterm_cls |= {int(x) for x in c.split(",")}
                elif k == "PAD":
                    self.pads[int(t[1])] = dict(net=int(t[4]), attr=t[7], x=int(t[5]), y=int(t[6]))
                elif k == "CU":
                    core, r = self.shape(t[7:])
                    lab = {"P": "PAD", "G": "GR", "Z": "ZONE"}[t[1]] + t[2]
                    self.feats.append(dict(cat="cu", sub={"P": "pad", "G": "graphic", "Z": "zone"}[t[1]], layers={int(t[3])}, net=int(t[4]),
                                           clr=int(t[5]), core=core, r=r, label=lab, pad=int(t[2]) if t[1] == "P" else None))
                elif k == "MASK":
                    core, r = self.shape(t[3:])
                    p = int(t[1])
                    self.feats.append(dict(cat="mask", sub="mask", layers={int(t[2])}, net=self.pads[p]["net"], core=core, r=r, label="MASK%d" % p, pad=p))
                elif k == "HOLE":
                    core, r = self.shape(t[9:])
                    self.feats.append(dict(cat="hole", sub="padhole", layers=set(range(int(t[5]), int(t[6]) + 1)), net=int(t[3]), core=core, r=r,
                                           label="HOLE" + t[1], pad=int(t[2])))
                elif k == "EDGE":
                    core, r = self.shape(t[2:])
                    self.feats.append(dict(cat="edge", sub="edge", layers=None, net=0, core=core, r=r, label="EDGE" + t[1], pad=None))
                elif k == "OUTLINE":
                    self.outline.append(self.poly(t[1:])[0])
                elif k == "SPAN":
                    pass
        self.spans = []
        with open(os.path.join(d, "board.pcbr"), encoding="ascii") as f:
            for line in f:
                if line.startswith("SPAN "):
                    t = line.split()
                    self.spans.append((int(t[2]), int(t[3])))
        self.T, self.V, self.vflash = [], [], {}
        with open(os.path.join(d, "human.routes"), encoding="ascii") as f:
            for line in f:
                t = line.split()
                if not t:
                    continue
                if t[0] == "T":
                    a, b = (int(t[6]), int(t[7])), (int(t[8]), int(t[9]))
                    self.T.append((int(t[1]), int(t[2]), int(t[4]), a, b))
                elif t[0] == "V":
                    self.V.append((int(t[1]), int(t[2]), (int(t[3]), int(t[4])), int(t[5]), int(t[6])))
                elif t[0] == "VFLASH":
                    self.vflash[int(t[1])] = set() if t[2] == "-" else {int(x) for x in t[2].split(",")}
        for i, (net, L, w, a, b) in enumerate(self.T):
            self.feats.append(dict(cat="cu", sub="track", layers={L}, net=net, core=self.LS([a, b]), r=(w + 1) // 2, label="T%d" % i, pad=None))
        for j, (net, sp, p, dia, drill) in enumerate(self.V):
            top, bot = self.spans[sp]
            lay = set(range(top, bot + 1))
            fl = self.vflash.get(j, lay)
            self.feats.append(dict(cat="cu", sub="via", layers=fl, net=net, core=self.P(p), r=(dia + 1) // 2, label="V%d" % j, pad=None))
            self.feats.append(dict(cat="hole", sub="viahole", layers=lay, net=net, core=self.P(p), r=(drill + 1) // 2, label="V%d" % j, pad=None,
                                   unflashed=lay - fl))
        from shapely import STRtree, box
        self.by_layer = {}
        for L in range(self.nl):
            fs = [f for f in self.feats if f["layers"] is None or L in f["layers"]]
            envs = []
            for f in fs:
                x0, y0, x1, y1 = f["core"].bounds
                r = f["r"]
                envs.append(box(x0 - r, y0 - r, x1 + r, y1 + r))
            self.by_layer[L] = (fs, STRtree(envs))
        # worst-case requirement per relation (copper, hole, edge, hole-to-hole) for the isolation test
        self.cu_max = max([self.rules.get("min_clearance", 0)] + [f.get("clr", 0) for f in self.feats if f["cat"] == "cu"] + [1])
        # worst case without the per-feature CU clearances (classes, rule rows, custom rules): a pair with feature g
        # needs at most max(cu_base, g.clr)
        self.cu_base = max(self.rules.get("min_clearance", 0), 1)
        self.crule_min = {}  # custom rule type -> largest min (via size families inside rule areas)
        self.hole_max = self.rules.get("hole_clearance", 0)
        self.edge_max = self.rules.get("copper_edge_clearance", 0)
        self.h2h_max = self.rules.get("hole_to_hole", 0)
        with open(os.path.join(d, "board.pcbr"), encoding="ascii") as f:
            for line in f:
                t = line.split()
                if not t:
                    continue
                vals = []
                if t[0] == "CRULE":
                    vals = [int(v) for v in t[4:6] if v != "-"]
                    typ = t[2]
                elif t[0] == "CLASS" and len(t) > 3:
                    vals, typ = [int(t[3])], "clearance"
                elif t[0] == "TRACKRULE":
                    vals, typ = [int(t[6])], "clearance"
                    self.hole_max = max(self.hole_max, int(t[7]))
                    self.edge_max = max(self.edge_max, int(t[8]))
                elif t[0] == "VIARULE":
                    vals, typ = [int(t[6])], "clearance"
                    self.hole_max = max(self.hole_max, int(t[7]))
                    self.h2h_max = max(self.h2h_max, int(t[8]))
                    self.edge_max = max(self.edge_max, int(t[9]))
                if t[0] == "CRULE" and t[4] != "-":
                    self.crule_min[typ] = max(self.crule_min.get(typ, 0), int(t[4]))
                for v in vals:
                    if typ == "clearance":
                        self.cu_max = max(self.cu_max, v)
                        self.cu_base = max(self.cu_base, v)
                    elif typ == "hole_clearance":
                        self.hole_max = max(self.hole_max, v)
                    elif typ == "edge_clearance":
                        self.edge_max = max(self.edge_max, v)
                    elif typ == "hole_to_hole":
                        self.h2h_max = max(self.h2h_max, v)
        self.cmax = max(self.cu_max, self.hole_max, self.edge_max, self.h2h_max)

    def bound(self, cat, f=None):
        if cat == "cu" and f is not None:
            return max(self.cu_base, f.get("clr", 0))
        return {"cu": self.cu_max, "hole": self.hole_max, "edge": self.edge_max, "mask": 0, "h2h": self.h2h_max}[cat]

    def poly(self, t):
        nr = int(t[0])
        i = 1
        rings = []
        for _ in range(nr):
            n = int(t[i])
            i += 1
            rings.append([(int(t[i + 2 * j]), int(t[i + 1 + 2 * j])) for j in range(n)])
            i += 2 * n
        return self.PG(rings[0], rings[1:]), i

    def shape(self, t):
        k = t[0]
        if k == "C":
            return self.P(int(t[1]), int(t[2])), int(t[3])
        if k == "K":
            a, b = (int(t[1]), int(t[2])), (int(t[3]), int(t[4]))
            return (self.LS([a, b]) if a != b else self.P(*a)), int(t[5])
        if k == "P":
            r, n = int(t[1]), int(t[2])
            return self.PG([(int(t[3 + 2 * i]), int(t[4 + 2 * i])) for i in range(n)]), r
        if k == "G":
            p, _ = self.poly(t[2:])
            return p, int(t[1])
        raise ValueError(k)

    def near(self, L, geom, dist):
        from shapely import box
        fs, tree = self.by_layer[L]
        x0, y0, x1, y1 = geom.bounds
        return [fs[i] for i in tree.query(box(x0 - dist, y0 - dist, x1 + dist, y1 + dist))]


def sdist(f, core, r):
    return f["core"].distance(core) - f["r"] - r


def fam_cat(fam):
    if fam == "h2h" or fam.startswith("hole:"):
        return "hole"
    if fam.startswith("edge:"):
        return "edge"
    if fam == "mask":
        return "mask"
    return "cu"


def fdist(B, label, cat, L, core, r):
    """Distance from an item to feature `label` (all its pieces on layer L, e.g. a zone's cells or a pad's primitives)."""
    best = None
    lays = range(B.nl) if L is None else [L]
    for Ly in lays:
        for g in B.near(Ly, core, r + 1000000):
            if g["label"] == label and g["cat"] == cat:
                dd = sdist(g, core, r)
                best = dd if best is None else min(best, dd)
    return best


# ----------------------------------------------------------------------------- placement

def boundary_point(core, rng):
    """Random point on the core's boundary and an outward unit normal."""
    gt = core.geom_type
    if gt == "Point":
        a = rng.uniform(0, 2 * math.pi)
        return (core.x, core.y), (math.cos(a), math.sin(a))
    if gt == "LineString":
        (ax, ay), (bx, by) = core.coords[0], core.coords[-1]
        t = rng.uniform(0.1, 0.9)
        px, py = ax + t * (bx - ax), ay + t * (by - ay)
        dx, dy = bx - ax, by - ay
        n = math.hypot(dx, dy)
        s = rng.choice((-1, 1))
        return (px, py), (-dy / n * s, dx / n * s)
    ext = core.exterior
    s = rng.uniform(0, ext.length)
    p = ext.interpolate(s)
    q = ext.interpolate(min(ext.length, s + 1.0))
    q0 = ext.interpolate(max(0.0, s - 1.0))
    dx, dy = q.x - q0.x, q.y - q0.y
    n = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / n, dx / n
    from shapely.geometry import Point
    if core.contains(Point(p.x + nx * 50, p.y + ny * 50)):
        nx, ny = -nx, -ny
    return (p.x, p.y), (nx, ny)


def place_stub(B, f, rS, D, rng, length=LEN):
    p0, (ux, uy) = boundary_point(f["core"], rng)
    off = f["r"] + D + rS
    tx, ty = -uy, ux
    for _ in range(6):
        cx, cy = p0[0] + ux * off, p0[1] + uy * off
        a = (int(round(cx - tx * length / 2)), int(round(cy - ty * length / 2)))
        b = (int(round(cx + tx * length / 2)), int(round(cy + ty * length / 2)))
        seg = B.LS([a, b])
        d = sdist(f, seg, rS)
        if abs(d - D) <= 1.0:
            return a, b, d
        off += D - d
    return None


def place_via(B, f, rH, D, rng):
    """Via centre whose hole is at distance D from f's surface (f = hole feature)."""
    p0, (ux, uy) = boundary_point(f["core"], rng)
    off = f["r"] + D + rH
    for _ in range(6):
        c = (int(round(p0[0] + ux * off)), int(round(p0[1] + uy * off)))
        d = sdist(f, B.P(c), rH)
        if abs(d - D) <= 1.0:
            return c, d
        off += D - d
    return None


def isolated(B, L, core, r, net, skip_labels, layers=None, hole_r=None, own_zone_ok=False, same_net_ok=False):
    """Every other feature keeps its relation's worst case + ISO; same-net copper kept ISO away
    (own_zone_ok: same-net zone fill may touch, e.g. a via standing in its own plane; same_net_ok: any same-net
    copper may touch, e.g. a human via that is resized in place)."""
    lays = layers if layers is not None else [L]
    for Ly in lays:
        for g in B.near(Ly, core, r + B.cmax + ISO):
            if g["label"] in skip_labels:
                continue
            d = sdist(g, core, r)
            if g["cat"] == "cu":
                if g["net"] == net and (same_net_ok or (own_zone_ok and g["sub"] == "zone")):
                    continue
                if hole_r is not None and g["net"] != net and sdist(g, core, hole_r) < B.hole_max + ISO:
                    return False
                need = ISO if g["net"] == net else B.bound("cu", g) + ISO
            elif g["cat"] == "hole":
                need = B.hole_max + ISO
            elif g["cat"] == "edge":
                need = B.edge_max + ISO
            else:  # mask aperture of a foreign pad (outer layers)
                need = ISO if g["net"] != net else -1e18
            if d < need:
                return False
            if hole_r is not None and g["cat"] in ("hole",) and sdist(g, core, hole_r) < B.h2h_max + ISO:
                return False
    if B.outline and not any(o.contains(core) for o in B.outline):
        return False
    return True


def pick_net(B, rng, avoid, prefer_rule):
    cands = [n for n in B.nets if n and n != avoid and not B.nets[n].startswith("unconnected-")]
    if prefer_rule:
        rc = [n for n in cands if B.net_cls.get(n) in B.cterm_cls]
        if rc and rng.random() < 0.7:
            return rng.choice(rc)
    return rng.choice(cands)


# ----------------------------------------------------------------------------- plan (deep)

QUOTA = [("cu:track", 30), ("cu:via", 22), ("cu:pad", 30), ("cu:zone", 22), ("hole:viahole", 10), ("hole:padhole", 10),
         ("edge:edge", 15), ("region", 25), ("npth", 8), ("h2h", 10)]


def in_region_band(B, core):
    for rid, (name, polys) in B.regions.items():
        for pg in polys:
            if pg.exterior.distance(core) < 500000:
                return name
    return None


def region_feats(B):
    """Copper features within 0.5 mm of a region boundary (STRtree per layer, exact distance after)."""
    out = {}
    for rid, (name, polys) in B.regions.items():
        for pg in polys:
            ext = pg.exterior
            band = ext.buffer(500000)
            for L in range(B.nl):
                fs, tree = B.by_layer[L]
                for i in tree.query(band, predicate="intersects"):
                    g = fs[i]
                    if g["cat"] == "cu" and g["sub"] in ("track", "via", "pad", "zone") and id(g) not in out and ext.distance(g["core"]) < 500000:
                        out[id(g)] = g
    return list(out.values())


def mode_plan(argv):
    d = argv[0]
    seed = int(argv[argv.index("--seed") + 1]) if "--seed" in argv else 5
    rng = random.Random(seed)
    B = Board(os.path.join(d, "base"))
    pad_aux = {}
    for f in B.feats:
        if f["cat"] in ("mask", "hole") and f.get("pad") is not None:
            pad_aux.setdefault(f["pad"], set()).add(f["label"])
    sev = {k[4:]: v for k, v in B.rules.items() if k.startswith("sev_")}
    err = lambda k: sev.get(k, 2) >= 2  # noqa: E731
    items = []
    placed = []

    def far(c):
        return all(math.hypot(c[0] - q[0], c[1] - q[1]) > 1500000 for q in placed)

    def add_stub(fam, f, L, D, prefer_rule=False, net=None):
        n = net if net is not None else pick_net(B, rng, f["net"], prefer_rule)
        w = max(B.profile_w.get(B.net_cls.get(n, 0), B.rules.get("min_track_width", 100000)), B.rules.get("min_track_width", 0))
        w += w & 1
        rS = w // 2
        r = place_stub(B, f, rS, D, rng)
        if not r:
            return False
        a, b, dd = r
        c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if not far(c):
            return False
        seg = B.LS([a, b])
        # the whole feature (all zone cells / pad primitives on L) must be exactly D away: rejects cell cut lines
        dd = fdist(B, f["label"], f["cat"], L, seg, rS)
        if dd is None or abs(dd - D) > 1.0:
            return False
        skip = {f["label"]}
        if f.get("pad") is not None:
            # a pad's own mask aperture and hole sit next to its copper: both relations are compared as other flags
            skip |= pad_aux.get(f["pad"], set())
        if not isolated(B, L, seg, rS, n, skip):
            return False
        # the mut stage moves the stub out to KiCad's value + 2 µm (<= cmax + 2 µm): isolated there too
        from shapely.ops import nearest_points
        pf, ps = nearest_points(f["core"], seg)
        ux, uy = ps.x - pf.x, ps.y - pf.y
        nn = math.hypot(ux, uy) or 1.0
        sh = B.bound(f["cat"], f) + 2000 - D
        seg2 = B.LS([(a[0] + ux / nn * sh, a[1] + uy / nn * sh), (b[0] + ux / nn * sh, b[1] + uy / nn * sh)])
        if not isolated(B, L, seg2, rS, n, skip):
            return False
        placed.append(c)
        items.append(dict(fam=fam, kind="T", net=n, netname=B.nets[n], layer=L, w=w, a=a, b=b, D=D, d=dd, F=f["label"], Fsub=f["sub"],
                          Fnet=f["net"], region=in_region_band(B, seg)))
        return True

    by_sub = {}
    for f in B.feats:
        by_sub.setdefault(f["cat"] + ":" + f["sub"], []).append(f)
    region_pool = None
    tries = 0
    for fam, quota in QUOTA:
        got = 0
        tries = 0
        while got < quota and tries < quota * 400:
            tries += 1
            if fam.startswith("cu:"):
                if not err("clearance"):
                    break
                pool = by_sub.get(fam, [])
                if not pool:
                    break
                f = rng.choice(pool)
                L = rng.choice(sorted(f["layers"]))
                got += add_stub(fam, f, L, DEEP, prefer_rule=rng.random() < 0.4)
            elif fam == "hole:viahole":
                if not err("hole_clearance"):
                    break
                pool = [f for f in by_sub.get("hole:viahole", []) if f.get("unflashed")]
                if not pool:
                    break
                f = rng.choice(pool)
                got += add_stub(fam, f, rng.choice(sorted(f["unflashed"])), DEEP)
            elif fam == "hole:padhole":
                if not err("hole_clearance"):
                    break
                pool = by_sub.get("hole:padhole", [])
                if not pool:
                    break
                f = rng.choice(pool)
                # a layer where the pad has no copper
                pad = B.pads.get(f["pad"])
                lays = [L for L in range(B.nl) if not any(g["cat"] == "cu" and g.get("pad") == f["pad"] and L in g["layers"]
                                                         for g in B.near(L, f["core"], f["r"] + 10))]
                if not lays:
                    continue
                got += add_stub(fam, f, rng.choice(lays), DEEP)
            elif fam == "edge:edge":
                if not err("copper_edge_clearance"):
                    break
                pool = by_sub.get("edge:edge", [])
                if not pool:
                    break
                f = rng.choice(pool)
                # stub on the board side of the edge: placement picks a side at random, isolation rejects the outside
                L = rng.randrange(B.nl)
                n = pick_net(B, rng, 0, False)
                w = max(B.profile_w.get(B.net_cls.get(n, 0), 0), B.rules.get("min_track_width", 100000))
                w += w & 1
                r = place_stub(B, f, w // 2, DEEP, rng)
                if not r:
                    continue
                a, b, dd = r
                seg = B.LS([a, b])
                c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                if not far(c) or not any(o.contains(seg) for o in B.outline):
                    continue
                from shapely.ops import nearest_points
                pf, ps = nearest_points(f["core"], seg)
                ux, uy = ps.x - pf.x, ps.y - pf.y
                nn = math.hypot(ux, uy) or 1.0
                sh = B.edge_max + 2000 - DEEP
                seg2 = B.LS([(a[0] + ux / nn * sh, a[1] + uy / nn * sh), (b[0] + ux / nn * sh, b[1] + uy / nn * sh)])
                ok = True
                for sg in (seg, seg2):
                    for g in B.near(L, sg, w // 2 + B.cmax + ISO):
                        if g["label"] == f["label"]:
                            continue
                        if sdist(g, sg, w // 2) < (B.bound(g["cat"], g) + ISO if not (g["cat"] == "cu" and g["net"] == n) else ISO):
                            ok = False
                            break
                    if not ok:
                        break
                if not ok or fdist(B, f["label"], "edge", None, seg, w // 2) < DEEP - 1:
                    continue
                placed.append(c)
                items.append(dict(fam=fam, kind="T", net=n, netname=B.nets[n], layer=L, w=w, a=a, b=b, D=DEEP, d=dd, F=f["label"], Fsub="edge",
                                  Fnet=0, region=None))
                got += 1
            elif fam == "region":
                if not err("clearance") or len(B.regions) <= 1:
                    break
                if region_pool is None:
                    region_pool = region_feats(B)
                pool = region_pool
                if not pool:
                    break
                f = rng.choice(pool)
                L = rng.choice(sorted(f["layers"]))
                got += add_stub("region:" + f["sub"], f, L, DEEP, prefer_rule=True)
            elif fam == "npth":
                pool = [f for f in by_sub.get("cu:pad", []) if B.pads[f["pad"]]["attr"] == "npth"]
                if not pool or not err("clearance"):
                    break
                f = rng.choice(pool)
                got += add_stub("npth", f, rng.choice(sorted(f["layers"])), DEEP)
            elif fam == "h2h":
                if not err("hole_to_hole"):
                    break
                pool = by_sub.get("hole:viahole", []) + by_sub.get("hole:padhole", [])
                f = rng.choice(pool)
                if f["net"] == 0:
                    continue
                dia = B.rules.get("min_via_diameter", 400000)
                drill = B.rules.get("min_through_drill", 200000)
                dia = max(dia, drill + 2 * B.rules.get("min_annular", 0) + 2)
                dia += dia & 1
                drill += drill & 1
                r = place_via(B, f, drill // 2, DEEP, rng)
                if not r:
                    continue
                c, dd = r
                if not far(c):
                    continue
                from shapely.ops import nearest_points
                pf, _ = nearest_points(f["core"], B.P(c))
                ux, uy = c[0] - pf.x, c[1] - pf.y
                nn = math.hypot(ux, uy) or 1.0
                sh = B.h2h_max + 2000 - DEEP
                c2 = (c[0] + ux / nn * sh, c[1] + uy / nn * sh)
                ok = True
                for land in (B.P(c), B.P(c2)):
                  for L in range(B.nl):
                    for g in B.near(L, land, dia // 2 + B.cmax + ISO):
                        if g["label"] == f["label"]:
                            continue
                        same = g["net"] == f["net"]
                        if g["cat"] == "cu":
                            need = -1e18 if same else B.bound("cu", g) + ISO
                            dd2 = sdist(g, land, dia // 2)
                        elif g["cat"] == "hole":
                            need = B.h2h_max + ISO
                            dd2 = sdist(g, land, drill // 2)
                        elif g["cat"] == "edge":
                            need, dd2 = B.edge_max + ISO, sdist(g, land, dia // 2)
                        else:
                            need, dd2 = (ISO if not same else -1e18), sdist(g, land, dia // 2)
                        if dd2 < need:
                            ok = False
                            break
                    if not ok:
                        break
                  if not ok:
                    break
                if not ok:
                    continue
                placed.append(c)
                items.append(dict(fam="h2h", kind="V", net=f["net"], netname=B.nets[f["net"]], p=c, dia=dia, drill=drill, D=DEEP, d=dd, F=f["label"],
                                  Fsub=f["sub"], Fnet=f["net"], region=None))
                got += 1
        print("plan", fam, got, "tries", tries, flush=True)
    for i, it in enumerate(items):
        it["id"] = i
    with open(os.path.join(d, "deep.json"), "w", encoding="utf-8") as f:
        json.dump({"items": items, "seed": seed}, f)
    print("deep items", len(items))


# ----------------------------------------------------------------------------- apply (KiCad python)

def mode_apply(argv):
    sys.path.insert(0, ch.HARNESS)
    import kquiet  # noqa: F401
    import pcbnew
    import shutil
    d, stage = argv[0], argv[1]
    with open(os.path.join(d, "%s.json" % stage), encoding="utf-8") as f:
        spec = json.load(f)
    with open(os.path.join(d, "base", "items.json"), encoding="utf-8") as f:
        bitems = json.load(f)
    src = bitems["pcb"]
    stem = os.path.splitext(src)[0]
    b = pcbnew.LoadBoard(src)
    ni = b.GetNetInfo()
    netmap = {str(n.GetNetname()): n for _, n in ni.NetsByNetcode().items()}
    cu = list(b.GetEnabledLayers().CuStack())
    keep = []
    with open(os.path.join(d, "base", "items.json"), encoding="utf-8") as f:
        base_v = json.load(f)["V"]
    by_uuid = {}
    if any(it["kind"] == "VM" for it in spec["items"]):
        for t in b.GetTracks():
            if t.GetClass() == "PCB_VIA":
                by_uuid[t.m_Uuid.AsString()] = t.Cast() if hasattr(t, "Cast") else t
    for it in spec["items"]:
        if it["kind"] == "VM":
            # resize a human via in place (keeps its uuid, span, flashing and connections)
            u = base_v[it["vidx"]]
            v = by_uuid[u]
            try:
                v.SetWidth(int(it["dia"]))
            except Exception:
                v.SetWidth(int(it["dia"]), cu[0])
            v.SetDrill(int(it["drill"]))
            it["uuid"] = u
            continue
        if it["kind"] == "T":
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pcbnew.VECTOR2I(int(it["a"][0]), int(it["a"][1])))
            t.SetEnd(pcbnew.VECTOR2I(int(it["b"][0]), int(it["b"][1])))
            t.SetWidth(int(it["w"]))
            t.SetLayer(cu[it["layer"]])
            t.SetNet(netmap[it["netname"]])
            b.Add(t)
            keep.append(t)
            it["uuid"] = t.m_Uuid.AsString()
        else:
            v = pcbnew.PCB_VIA(b)
            v.SetPosition(pcbnew.VECTOR2I(int(it["p"][0]), int(it["p"][1])))
            v.SetViaType(pcbnew.VIATYPE_THROUGH)
            v.SetLayerPair(cu[0], cu[-1])
            try:
                v.SetWidth(int(it["dia"]))
            except Exception:
                v.SetWidth(cu[0], int(it["dia"]))
            v.SetDrill(int(it["drill"]))
            v.SetNet(netmap[it["netname"]])
            b.Add(v)
            keep.append(v)
            it["uuid"] = v.m_Uuid.AsString()
    out = os.path.join(d, "%s.kicad_pcb" % stage)
    pcbnew.SaveBoard(out, b)
    for ext in (".kicad_pro", ".kicad_dru"):
        if os.path.exists(stem + ext):
            shutil.copyfile(stem + ext, os.path.join(d, stage + ext))
    b2 = pcbnew.LoadBoard(out)
    nets2 = {t.m_Uuid.AsString(): str(t.GetNetname()) for t in b2.GetTracks()}
    for it in spec["items"]:
        it["kicad_net"] = nets2.get(it["uuid"])
    with open(os.path.join(d, "%s.json" % stage), "w", encoding="utf-8") as f:
        json.dump(spec, f)
    print("applied", stage, len(spec["items"]), "renet", sum(1 for it in spec["items"] if it["kicad_net"] != it["netname"]))


# ----------------------------------------------------------------------------- drc (venv)

def mode_drc(argv):
    import time
    d, stage = argv[0], argv[1]
    sys.path.insert(0, ch.HARNESS)
    from kicad_env import KICAD_CLI, kicad_env
    t0 = time.time()
    out = os.path.join(d, "%s_drc.json" % stage)
    p = subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--all-track-errors", "-o", out,
                        os.path.join(d, "%s.kicad_pcb" % stage)], capture_output=True, text=True, encoding="utf-8", errors="replace", env=kicad_env())
    print("drc", stage, "rc", p.returncode, "%.1fs" % (time.time() - t0))


# ----------------------------------------------------------------------------- plan2 (venv)

NUM = re.compile(r"(-?\d+\.\d+)\s*mm")


def kicad_pairs(rep, uuid_set):
    """uuid -> list of (type, other uuid, required nm or None, actual nm or None, severity, description)."""
    out = {}
    for v in rep.get("violations", []):
        us = [it.get("uuid") for it in v.get("items", [])]
        nums = [float(x) for x in NUM.findall(v.get("description", ""))]
        req = int(round(nums[0] * 1e6)) if nums else None
        act = int(round(nums[-1] * 1e6)) if len(nums) > 1 else None
        for i, u in enumerate(us):
            if u in uuid_set:
                other = us[1 - i] if len(us) == 2 else None
                out.setdefault(u, []).append((v["type"], other, req, act, v.get("severity"), v.get("description")))
    return out


REL_OF = {"cu": "clearance", "hole": "hole_clearance", "edge": "copper_edge_clearance"}


def want_type(it):
    if it["fam"] == "width":
        return "track_width"
    if it["fam"].startswith("via:"):
        return "via_size"
    if it["fam"] == "mask":
        return "solder_mask_bridge"
    if it["fam"] == "h2h":
        return "hole_to_hole"
    if it["fam"].startswith("hole:"):
        return "hole_clearance"
    if it["fam"].startswith("edge:"):
        return "copper_edge_clearance"
    return "clearance"


def mode_plan2(argv):
    d = argv[0]
    rng = random.Random(11)
    with open(os.path.join(d, "deep.json"), encoding="utf-8") as f:
        deep = json.load(f)
    with open(os.path.join(d, "deep_drc.json"), encoding="utf-8") as f:
        rep = json.load(f)
    with open(os.path.join(d, "base", "items.json"), encoding="utf-8") as f:
        bitems = json.load(f)
    B = Board(os.path.join(d, "base"))
    kp = kicad_pairs(rep, {it["uuid"] for it in deep["items"]})
    fuuid = lambda lbl: ch.label_uuid(bitems, lbl)  # noqa: E731
    out = []
    nreq = 0
    deltas = (600, 2000)
    for it in deep["items"]:
        fu = fuuid(it["F"])
        hits = [h for h in kp.get(it["uuid"], []) if h[1] == fu and h[0] == want_type(it) and h[2] is not None]
        it["kicad_req"] = hits[0][2] if hits else None
        it["kicad_rule"] = hits[0][5] if hits else None
        if not hits:
            continue
        nreq += 1
        req = hits[0][2]
        sign = -1 if len(out) % 2 == 0 else 1
        dl = deltas[(len(out) // 2) % 2]
        D = req + sign * dl
        if D <= 0:
            continue
        m = dict(it)
        m.pop("uuid", None)
        m.pop("kicad_net", None)
        m.update(D=D, sign=sign, delta=dl, kicad_req=req)
        cat = fam_cat(it["fam"])
        Lf = it.get("layer") if it["kind"] == "T" and cat != "edge" else None
        cands = [g for g in B.feats if g["label"] == it["F"] and g["cat"] == cat and (Lf is None or g["layers"] is None or Lf in g["layers"])]
        if not cands:
            continue
        if it["kind"] == "T":
            # same direction: move the deep stub away from F along the perpendicular
            a, b = it["a"], it["b"]
            for _ in range(8):
                seg = B.LS([a, b])
                f = min(cands, key=lambda g: sdist(g, seg, it["w"] // 2))
                dd = sdist(f, seg, it["w"] // 2)
                if abs(dd - D) <= 1.0:
                    break
                # perpendicular direction from F to the stub midpoint
                from shapely.ops import nearest_points
                pf, ps = nearest_points(f["core"], seg)
                ux, uy = ps.x - pf.x, ps.y - pf.y
                n = math.hypot(ux, uy) or 1.0
                ux, uy = ux / n, uy / n
                a = (int(round(a[0] + ux * (D - dd))), int(round(a[1] + uy * (D - dd))))
                b = (int(round(b[0] + ux * (D - dd))), int(round(b[1] + uy * (D - dd))))
            m.update(a=a, b=b, d=sdist(f, B.LS([a, b]), it["w"] // 2))
        else:
            c = it["p"]
            f = cands[0]
            for _ in range(8):
                dd = sdist(f, B.P(c), it["drill"] // 2)
                if abs(dd - D) <= 1.0:
                    break
                from shapely.ops import nearest_points
                pf, ps = nearest_points(f["core"], B.P(c))
                ux, uy = ps.x - pf.x, ps.y - pf.y
                n = math.hypot(ux, uy) or 1.0
                c = (int(round(c[0] + ux / n * (D - dd))), int(round(c[1] + uy / n * (D - dd))))
            m.update(p=c, d=sdist(f, B.P(c), it["drill"] // 2))
        out.append(m)
    # families without a printed value: width, via size, mask
    out.extend(extra_items(B, rng, deep["items"]))
    for i, m in enumerate(out):
        m["id"] = i
    with open(os.path.join(d, "mut.json"), "w", encoding="utf-8") as f:
        json.dump({"items": out}, f)
    with open(os.path.join(d, "deep.json"), "w", encoding="utf-8") as f:
        json.dump(deep, f)
    print("deep items with a KiCad value: %d of %d; mut items %d" % (nreq, len(deep["items"]), len(out)))



def free_spot(B, rng, L, r, net, inside=None, tries=400, own_zone_ok=False):
    """Random isolated spot (centre) on layer L (None: every layer, i.e. a through via) for an item of radius r."""
    bx = [o.bounds for o in B.outline]
    if not bx:
        return None
    x0, y0, x1, y1 = min(b[0] for b in bx), min(b[1] for b in bx), max(b[2] for b in bx), max(b[3] for b in bx)
    for _ in range(tries):
        if inside:
            pg = rng.choice(inside)
            a0, b0, a1, b1 = pg.bounds
            c = (int(rng.uniform(a0, a1)), int(rng.uniform(b0, b1)))
            if not pg.contains(B.P(c)):
                continue
        else:
            c = (int(rng.uniform(x0, x1)), int(rng.uniform(y0, y1)))
        lays = list(range(B.nl)) if L is None else [L]
        if isolated(B, lays[0], B.P(c), r, net, set(), layers=lays, own_zone_ok=own_zone_ok):
            return c
    return None


def extra_items(B, rng, deep_items):
    sev = {k[4:]: v for k, v in B.rules.items() if k.startswith("sev_")}
    err = lambda k: sev.get(k, 2) >= 2  # noqa: E731
    out = []
    used = [((it["a"][0] + it["b"][0]) / 2, (it["a"][1] + it["b"][1]) / 2) if it["kind"] == "T" else tuple(it["p"]) for it in deep_items]

    def far(c):
        return all(math.hypot(c[0] - q[0], c[1] - q[1]) > 1500000 for q in used)
    tmin = B.rules.get("min_track_width", 100000)
    k = 0
    # width: free stubs at the board minimum -+ delta
    if err("track_width"):
        n_ok = 0
        for _ in range(400):
            if n_ok >= 16:
                break
            L = rng.randrange(B.nl)
            net = pick_net(B, rng, 0, True)
            sign = -1 if k % 2 == 0 else 1
            dl = (600, 2000)[(k // 2) % 2]
            w = tmin + sign * dl
            c = free_spot(B, rng, L, w // 2 + LEN, net, tries=20)
            if not c or not far(c):
                continue
            a, b = (c[0] - LEN // 2, c[1]), (c[0] + LEN // 2, c[1])
            used.append(c)
            out.append(dict(fam="width", kind="T", net=net, netname=B.nets[net], layer=L, w=w, a=a, b=b, D=w, d=None, F="-", Fsub="-", Fnet=0,
                            region=in_region_band(B, B.LS([a, b])), sign=sign, delta=dl, kicad_req=tmin))
            k += 1
            n_ok += 1
    # via size: drill and diameter around the minimums, inside and outside rule areas
    if err("drill_out_of_range") or err("via_diameter") or err("annular_width"):
        mind, mindr, mina = B.rules.get("min_via_diameter", 400000), B.rules.get("min_through_drill", 200000), B.rules.get("min_annular", 0)
        areas = [pg for rid, (nm, pgs) in B.regions.items() if nm.startswith("area:") for pg in pgs]
        # human vias resized in place (dense boards have no free spot for a new through via); a share inside rule areas
        cand_all = [j for j, v in enumerate(B.V) if v[0]]
        in_area = [j for j in cand_all if areas and any(pg.contains(B.P(B.V[j][2])) for pg in areas)]
        n_ok = 0
        for j in range(3000):
            if n_ok >= 20 or not cand_all:
                break
            var = ("drill", "dia", "annular")[n_ok % 3]
            sign = -1 if n_ok % 2 == 0 else 1
            dl = (600, 2000)[(n_ok // 2) % 2]
            want_area = bool(in_area) and n_ok % 4 >= 2
            vj = rng.choice(in_area if want_area else cand_all)
            net, vsp, vp, dia0, drill0 = B.V[vj]
            # inside a rule area the area's via rules are the edge under test (WREN: hole 0.2 / diameter 0.4 mm)
            md = max(mind, B.crule_min.get("via_diameter", 0)) if want_area else mind
            mdr = B.crule_min.get("hole_size", mindr) if want_area else mindr
            # the quantity under test sits at its limit -+ delta, the others stay legal where the limits allow it
            # (when min diameter < min drill + 2 min annular, a diameter test is also an annular test: "mixed")
            if var == "drill":
                drill = mdr + sign * dl
                dia = dia0 if dia0 >= drill + 2 * mina + 20000 or rng.random() < 0.5 else max(dia0, drill + 2 * mina + 20000, md + 20000)
            elif var == "dia":
                dia = md + sign * dl
                drill = min(drill0, max(dia - 2 * mina - 20000, mdr + 20000), dia - 2)
            else:
                if mina <= 0:
                    continue
                drill = drill0
                dia = drill + 2 * mina + sign * 2 * dl
            if drill <= 0 or dia <= drill:
                continue
            c = tuple(vp)
            if not far(c):
                continue
            top, bot = B.spans[vsp]
            # a via that only shrinks keeps every relation of the (clean) human via; growth beyond 2.5 µm must be
            # isolated (smaller growth may add flags; they are compared as other flags)
            if (dia > dia0 + 5000 or drill > drill0 + 5000) and not isolated(B, top, B.P(c), dia // 2, net, {"V%d" % vj}, layers=list(range(top, bot + 1)),
                                                              hole_r=drill // 2, same_net_ok=True):
                continue
            used.append(c)
            out.append(dict(fam="via:" + var + (":area" if want_area else ""), kind="VM", vidx=vj, net=net, netname=B.nets[net], p=c, dia=dia,
                            drill=drill, D=None, d=None, F="-", Fsub="-", Fnet=0, region=None, sign=sign, delta=dl, kicad_req=None))
            n_ok += 1
    # mask: stub on an outer layer crossing into / staying out of a foreign pad's mask aperture
    if err("solder_mask_bridge"):
        pool = [f for f in B.feats if f["cat"] == "mask"]
        n_ok = 0
        for _ in range(4000):
            if n_ok >= 16 or not pool:
                break
            f = rng.choice(pool)
            L = sorted(f["layers"])[0]
            sign = -1 if n_ok % 2 == 0 else 1
            dl = (600, 2000)[(n_ok // 2) % 2]
            net = pick_net(B, rng, f["net"], False)
            w = max(B.profile_w.get(B.net_cls.get(net, 0), tmin), tmin)
            w += w & 1
            r = place_stub(B, f, w // 2, sign * dl, rng)
            if not r:
                continue
            a, b, dd = r
            seg = B.LS([a, b])
            c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not far(c):
                continue
            dd = fdist(B, f["label"], "mask", L, seg, w // 2)
            if dd is None or abs(dd - sign * dl) > 1.0:
                continue
            pid = f["pad"]
            skip = {f["label"], "PAD%d" % pid} | {g["label"] for g in B.feats if g["cat"] == "hole" and g.get("pad") == pid}
            if not isolated(B, L, seg, w // 2, net, skip):
                continue
            used.append(c)
            out.append(dict(fam="mask", kind="T", net=net, netname=B.nets[net], layer=L, w=w, a=a, b=b, D=sign * dl, d=dd, F=f["label"], Fsub="mask",
                            Fnet=f["net"], region=None, sign=sign, delta=dl, kicad_req=0))
            n_ok += 1
    print("extra items", len(out), {fam: sum(1 for o in out if o["fam"].split(":")[0] == fam) for fam in ("width", "via", "mask")})
    return out

# ----------------------------------------------------------------------------- compare (venv)

def mode_compare(argv):
    d, stage = argv[0], argv[1]
    with open(os.path.join(d, "%s.json" % stage), encoding="utf-8") as f:
        spec = json.load(f)
    with open(os.path.join(d, "%s_drc.json" % stage), encoding="utf-8") as f:
        rep = json.load(f)
    base = os.path.join(d, "base")
    with open(os.path.join(base, "items.json"), encoding="utf-8") as f:
        bitems = json.load(f)
    name2nid = {}
    with open(os.path.join(base, "board.pcbr"), encoding="ascii") as f:
        for line in f:
            if line.startswith("NET "):
                t = line.split()
                name2nid[dec(t[2])] = int(t[1])
    with open(os.path.join(base, "human.routes"), encoding="ascii") as f:
        lines = [ln.rstrip("\n") for ln in f]
    end = lines.index("END")
    nT = sum(1 for ln in lines if ln.startswith("T "))
    nV = sum(1 for ln in lines if ln.startswith("V "))
    new_t, new_v = [], []
    lab = {}
    vpos = [i for i, ln in enumerate(lines) if ln.startswith("V ")]
    for it in spec["items"]:
        net = name2nid.get(it.get("kicad_net") or it["netname"], it["net"])
        if it["kind"] == "VM":
            i = vpos[it["vidx"]]
            t = lines[i].split()
            t[5], t[6] = str(it["dia"]), str(it["drill"])
            lines[i] = " ".join(t)
            lab[it["uuid"]] = "V%d" % it["vidx"]
            continue
        if it["kind"] == "T":
            lab[it["uuid"]] = "T%d" % (nT + len(new_t))
            new_t.append("T %d %d -1 %d H %d %d %d %d" % (net, it["layer"], it["w"], it["a"][0], it["a"][1], it["b"][0], it["b"][1]))
        else:
            lab[it["uuid"]] = "V%d" % (nV + len(new_v))
            new_v.append("V %d 0 %d %d %d %d H" % (net, it["p"][0], it["p"][1], it["dia"], it["drill"]))
    # T records before V records keep the base labels valid
    tl = [ln for ln in lines[:end] if not ln.startswith("V ") and not ln.startswith("VFLASH ")]
    vl = [ln for ln in lines[:end] if ln.startswith("V ") or ln.startswith("VFLASH ")]
    rf = os.path.join(d, "%s.routes" % stage)
    with open(rf, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(tl + new_t + vl + new_v + ["END"]) + "\n")
    rc, so, se = ch.run_pcbr(["check", os.path.join(base, "board.pcbr"), rf, "--report", os.path.join(d, "%s_check.txt" % stage)])
    if rc not in (0, 1):
        print("pcbr failed", se[-400:])
        return
    with open(os.path.join(d, "%s_check.txt" % stage), encoding="utf-8") as f:
        ours = ch.parse_viol(f.read())
    items_all = dict(bitems)
    items_all["T"] = list(bitems["T"]) + [it["uuid"] for it in spec["items"] if it["kind"] == "T"]
    items_all["V"] = list(bitems["V"]) + [it["uuid"] for it in spec["items"] if it["kind"] == "V"]
    uu = {it["uuid"] for it in spec["items"]}
    mine = {}
    for v in ours:
        ua, ub = ch.label_uuid(items_all, v["a"]), ch.label_uuid(items_all, v["b"])
        for x, y in ((ua, ub), (ub, ua)):
            if x in uu:
                mine.setdefault(x, set()).add((v["rel"], y))
    kp = kicad_pairs(rep, uu)
    typemap = {"track_width": "track_width", "via_diameter": "via_size", "drill_out_of_range": "via_size", "annular_width": "via_size",
               "hole_clearance": "hole_clearance", "clearance": "clearance", "copper_edge_clearance": "copper_edge_clearance",
               "hole_to_hole": "hole_to_hole", "solder_mask_bridge": "solder_mask_bridge", "items_not_allowed": "keepout"}
    rows = []
    for it in spec["items"]:
        u = it["uuid"]
        fu = ch.label_uuid(bitems, it["F"])
        ks = {(typemap[h[0]], h[1] if h[0] not in ("track_width", "via_diameter", "drill_out_of_range", "annular_width") else None)
              for h in kp.get(u, []) if h[4] == "error" and h[0] in typemap}
        os_ = {(r, (o if r not in ("track_width", "via_size") else None)) for (r, o) in mine.get(u, set())}
        wt = want_type(it)
        rows.append(dict(id=it["id"], fam=it["fam"], Fsub=it["Fsub"], sign=it.get("sign"), delta=it.get("delta"), D=it["D"], d=it.get("d"),
                         req=it.get("kicad_req"), rule=it.get("kicad_rule"), region=it.get("region"), kicad_F=(wt, fu) in ks, ours_F=(wt, fu) in os_,
                         k_other=sorted(map(str, ks - {(wt, fu)})), o_other=sorted(map(str, os_ - {(wt, fu)})), renet=it.get("kicad_net") != it["netname"]))
    n = len(rows)
    agreeF = sum(1 for r in rows if r["kicad_F"] == r["ours_F"])
    fa = [r for r in rows if r["kicad_F"] and not r["ours_F"]]
    oo = [r for r in rows if r["ours_F"] and not r["kicad_F"]]
    other_diff = [r for r in rows if r["k_other"] != r["o_other"]]
    fa_other = [r for r in other_diff if set(r["k_other"]) - set(r["o_other"])]
    fams = {}
    for r in rows:
        x = fams.setdefault(r["fam"], [0, 0, 0, 0])
        x[0] += 1
        x[1] += r["kicad_F"] == r["ours_F"]
        x[2] += r["kicad_F"] and not r["ours_F"]
        x[3] += r["ours_F"] and not r["kicad_F"]
    res = dict(stage=stage, items=n, agree=agreeF, false_accepts=len(fa), ours_only=len(oo), other_diff=len(other_diff),
               other_false_accepts=len(fa_other), by_family=fams, fa_rows=fa, oo_rows=oo, other_rows=other_diff[:60],
               flagged_kicad=sum(r["kicad_F"] for r in rows))
    with open(os.path.join(d, "%s_result.json" % stage), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(d, "%s_rows.json" % stage), "w", encoding="utf-8") as f:
        json.dump(rows, f)
    print(json.dumps({k: res[k] for k in ("stage", "items", "flagged_kicad", "agree", "false_accepts", "ours_only", "other_diff", "other_false_accepts", "by_family")}))


def main():
    mode, argv = sys.argv[1], sys.argv[2:]
    {"plan": mode_plan, "apply": mode_apply, "drc": mode_drc, "plan2": mode_plan2, "compare": mode_compare}[mode](argv)


if __name__ == "__main__":
    main()
