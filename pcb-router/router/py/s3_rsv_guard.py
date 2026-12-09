"""Pour guard of S3R RESERVE (PCBR_S3R_RESERVE=1; s3_rounds.reserve_round imports this module only after the round
passed every other test; off: never imported). The layer rule's P7 condition (design\\unified\\LAYERS_MERGED.md 1.5
"Pours", P7), on the opened plane's zone nets: every pad and via of a zone net with a fill on the plane that was joined
to its zone before the round is still joined after it.

The fill model is the router's own, plan_planes.plan's verify() (ARCH 4.2 / 1.6, "as KiCad's refill will see it"),
re-hosted here for a before / after pair (verify() is a closure of plan(); plan_planes is imported for its shape helpers
and constants, read only):
- per zone net n and copper layer L, n's bare fill (the FILL records S0 wrote) loses the knockouts of our copper of
  other nets: a via land + max(zone clearance, the via row's clearance), or its hole + hole clearance, whichever is
  larger; a track + max(zone clearance, the class's track clearance on L); + plan_planes.KO_MARGIN; then the zone's
  min-width pruning (opening by min_width / 2);
- THERMAL records (plan_planes.THERMAL_EXACT, default on): a pad whose every available spoke meets a foreign knockout,
  and that no same-net track leaves, is off that fill on that layer;
- per zone net a union-find over its pads (copper per layer), our copper of the net (tracks, vias on every span layer)
  and the fill pieces, on every layer; joined = in the cluster of the root piece: the piece with the largest overlap
  with n's largest bare fill polygon on a plane layer (any layer when n has none on a plane).

Only the zone nets whose bare fill a new knockout of the round reaches are computed (removed copper only gives fill
back). Their knockouts: the frozen copper (the same in both states) once, plus the listed nets' copper before (the old
items) or after (the round's new items). guard() -> record: nets (zone nets with a fill on the plane), touched,
checked, cut_pads, cut_vias, cut_nets ({net: count}), ok, s."""
import time

import numpy as np
import shapely
from shapely.geometry import LineString, Point

import plan_planes as PP

BOX_MARGIN = 1e6   # items farther than this outside a fill's bounding box are not tested against it (verify(): MM)


def _geoms_of(g):
    return [] if g is None or g.is_empty else list(getattr(g, "geoms", [g]))


class Model:
    """The board's part of the fill model for the zone nets with a fill on `layer`."""

    def __init__(self, board, layer):
        b = board
        self.b = b
        self.layer = layer
        self.spans = b["spans"]
        self.nets = b["nets"]
        self.hclr = float(b["rules"].get("hole_clearance", 0))
        self.plane_layers = {i for i, la in enumerate(b["layers"]) if la["role"] == "P"}
        fills, zpar = {}, {}
        for z in b["zones"]:
            n = z["net"]
            if n <= 0:
                continue
            for L in z["layers"]:
                c0, w0 = zpar.get((n, L), (0, 0))
                zpar[(n, L)] = (max(c0, z["clr"]), max(w0, z["min_width"]))
            for (L, poly) in z["fills"]:
                g = PP.ring_poly(poly)
                if g is not None and not g.is_empty:
                    fills.setdefault((n, L), []).append(g)
        self.zone_nets = sorted({n for (n, L) in fills if L == layer})
        zs = set(self.zone_nets)
        self.fills = {k: shapely.union_all(v) for k, v in sorted(fills.items()) if k[0] in zs}
        self.zpar = zpar
        self.th = {}
        for t in b.get("thermals", []):
            self.th.setdefault((t["pid"], t["layer"]), t)
        self.vrules = {}
        for v in b["viarules"]:
            self.vrules.setdefault((v["cls"], v["sid"]), []).append(v)
        self.trule = {}
        for t in b["trackrules"]:
            if t["rid"] == 0 and t["pid_opt"] >= 0:
                prof = b["profiles"][t["pid_opt"]]
                for L in t["layers"]:
                    self.trule[(t["cls"], L)] = max(prof["clr"], t["clr"])
        self.regions = b["regions"]
        self._reg_geom = {}
        self._pad_geo = {}

    # ---- rules (plan_planes.plan: via_row, trule)
    def _reg(self, rid):
        if rid not in self._reg_geom:
            rg = self.regions[rid] if rid < len(self.regions) else None
            gs = [PP.ring_poly(pp) for pp in (rg["polys"] if rg else [])]
            gs = [g for g in gs if g is not None]
            self._reg_geom[rid] = shapely.union_all(gs) if gs else None
        return self._reg_geom[rid]

    def via_clr(self, net, sid, x, y, rv):
        best = None
        for v in self.vrules.get((self.nets[net]["cls"], sid), []):
            rid = v["rid"]
            if rid == 0:
                ok = True
            else:
                g = self._reg(rid)
                if g is None:
                    ok = False
                elif self.regions[rid]["mode"] == "I":
                    ok = g.distance(Point(x, y)) <= rv
                else:
                    ok = g.contains(Point(x, y).buffer(rv))
            if ok and (best is None or rid > best["rid"]):
                best = v
        return float(best["clr"]) if best else 0.0

    def pad_geo(self, i, L):
        k = (i, L)
        if k not in self._pad_geo:
            gs = []
            for c in self.b["pads"][i]["cu"]:
                if c["layer"] == L:
                    g, r = PP.core_of(c["shape"])
                    gs.append(g.buffer(r) if r > 0 else g)
            self._pad_geo[k] = shapely.union_all(gs) if gs else None
        return self._pad_geo[k]

    # ---- items and knockouts
    def items(self, tracks, vias):
        """Per layer: [(geometry, r, hole r, item clearance, net, kind)] of routes items."""
        per = {}
        for v in vias:
            s = self.spans[v["sid"]]
            r = v["dia"] / 2.0
            row = (Point(v["x"], v["y"]), r, v["drill"] / 2.0, self.via_clr(v["net"], v["sid"], v["x"], v["y"], r),
                   v["net"], "V")
            for L in range(min(s["top"], s["bot"]), max(s["top"], s["bot"]) + 1):
                per.setdefault(L, []).append(row)
        for t in tracks:
            cls = self.nets[t["net"]]["cls"]
            per.setdefault(t["layer"], []).append((LineString([t["a"], t["b"]]), t["width"] / 2.0, 0.0,
                                                   float(self.trule.get((cls, t["layer"]), 0)), t["net"], "T"))
        return per

    def knockouts(self, rows, n, L):
        """The knockouts of the rows (items of nets other than n) near n's fill on L: a list of geometries."""
        bare = self.fills[(n, L)]
        zc = self.zpar.get((n, L), (0, 0))[0]
        bx = bare.bounds
        gs, rads = [], []
        for (g, r, rd, iclr, n2, kind) in rows:
            if n2 == n:
                continue
            x0, y0, x1, y1 = g.bounds
            if x1 < bx[0] - BOX_MARGIN or x0 > bx[2] + BOX_MARGIN or y1 < bx[1] - BOX_MARGIN or y0 > bx[3] + BOX_MARGIN:
                continue
            gs.append(g)
            rads.append((max(r + max(zc, iclr), rd + self.hclr) if kind == "V" else r + max(zc, iclr)) + PP.KO_MARGIN)
        if not gs:
            return []
        return list(shapely.buffer(np.array(gs, dtype=object), np.array(rads, dtype=float)))

    def pieces(self, n, L, ko_u):
        """n's fill pieces on L after the knockout union `ko_u` (None: none) and the min-width pruning."""
        bare = self.fills[(n, L)]
        if ko_u is None or ko_u.is_empty or not ko_u.intersects(bare):
            return _geoms_of(bare)
        new = bare.difference(ko_u)
        mw = self.zpar.get((n, L), (0, 0))[1]
        if mw > 0:
            new = new.buffer(-mw / 2.0 + 1).buffer(mw / 2.0 - 1)
        return _geoms_of(new)

    def root(self, n):
        """n's largest bare fill polygon on a plane layer (any layer when n has none there): (layer, polygon) or None."""
        best = None
        for (n2, L), g in self.fills.items():
            if n2 != n:
                continue
            pl = L in self.plane_layers
            for P in _geoms_of(g):
                k = (pl, P.area, -L)
                if best is None or k > best[0]:
                    best = (k, L, P)
        return (best[1], best[2]) if best else None

    def joined(self, n, pieces, ko_trees, own_t, own_v):
        """The pads and vias of n in its root cluster. pieces: {L: [piece]}; ko_trees: {L: STRtree of the knockouts on
        L} (the THERMAL test); own_t / own_v: n's tracks / vias. -> set of ("pad", id) / ("via", x, y, sid, k)"""
        pads = self.b["pads"]
        zpads = [i for i, p in enumerate(pads) if p["net"] == n and p["attr"] != "npth"]
        dead = set()
        if PP.THERMAL_EXACT:
            tl_by = {}
            for t in own_t:
                tl_by.setdefault(t["layer"], []).append(t)
            for i in zpads:
                for L in pads[i]["layers"]:
                    rec = self.th.get((i, L))
                    if rec is None or (n, L) not in self.fills:
                        continue
                    av = [LineString([s["m"], s["t"]]).buffer(rec["spoke_w"] / 2.0) for s in rec["spokes"] if s["avail"]]
                    if not av:
                        continue
                    tree = ko_trees.get(L)
                    alive = sum(1 for cg in av if tree is None or not len(tree.query(cg, predicate="intersects")))
                    pg = self.pad_geo(i, L)
                    if pg is not None:
                        for t in tl_by.get(L, []):
                            if pg.intersects(Point(t["a"])) != pg.intersects(Point(t["b"])):
                                alive += 1
                    if alive == 0:
                        dead.add((i, L))
        nodes, by_L = [], {}
        for i in zpads:
            k = len(nodes)
            nodes.append(("pad", i))
            for L in pads[i]["layers"]:
                g = self.pad_geo(i, L)
                if g is not None and (i, L) not in dead:
                    by_L.setdefault(L, []).append((g, k))
        for t in own_t:
            k = len(nodes)
            nodes.append(("T",))
            by_L.setdefault(t["layer"], []).append((LineString([t["a"], t["b"]]).buffer(t["width"] / 2.0), k))
        seen = {}
        for v in own_v:
            key = (v["x"], v["y"], v["sid"])
            seen[key] = seen.get(key, -1) + 1
            k = len(nodes)
            nodes.append(("via",) + key + (seen[key],))
            s = self.spans[v["sid"]]
            for L in range(min(s["top"], s["bot"]), max(s["top"], s["bot"]) + 1):
                by_L.setdefault(L, []).append((Point(v["x"], v["y"]).buffer(v["dia"] / 2.0), k))
        for L, qs in sorted(pieces.items()):
            for q in qs:
                k = len(nodes)
                nodes.append(("F", L, q))
                by_L.setdefault(L, []).append((q, k))
        par = list(range(len(nodes)))

        def find(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        for L, lst in by_L.items():
            gs = np.array([g for g, _ in lst], dtype=object)
            tr = shapely.STRtree(gs)
            a_, b_ = tr.query(gs, predicate="intersects")
            for x, y in zip(a_.tolist(), b_.tolist()):
                if x < y:
                    rx, ry = find(lst[x][1]), find(lst[y][1])
                    if rx != ry:
                        par[rx] = ry
        rt = self.root(n)
        if rt is None:
            return set()
        rL, rP = rt
        best, rc = 0.0, None
        for k, nd in enumerate(nodes):
            if nd[0] == "F" and nd[1] == rL and nd[2].intersects(rP):
                ov = nd[2].intersection(rP).area
                if ov > best:
                    best, rc = ov, find(k)
        if rc is None:
            return set()
        return {nd for k, nd in enumerate(nodes) if nd[0] in ("pad", "via") and find(k) == rc}


def _union(gs):
    return shapely.union_all(gs) if gs else None


def guard(board, layer, frozen, old, new):
    """frozen / old / new: (tracks, vias): the items both states share, the listed nets' items before the round, the
    round's new items. -> record (see the module docstring)"""
    t0 = time.time()
    m = Model(board, layer)
    rec = {"nets": len(m.zone_nets), "touched": [], "checked": 0, "cut_pads": 0, "cut_vias": 0, "cut_nets": {},
           "ok": True}
    new_rows = m.items(*new) if m.zone_nets else {}
    touched = []
    for n in m.zone_nets:
        for (n2, L), bare in m.fills.items():
            if n2 != n or L not in new_rows:
                continue
            ko = m.knockouts(new_rows[L], n, L)
            if ko and _union(ko).intersects(bare):
                touched.append(n)
                break
    rec["touched"] = touched
    if touched:
        fro_rows, old_rows = m.items(*frozen), m.items(*old)
    for n in touched:
        own_t = [t for t in frozen[0] if t["net"] == n]
        own_v = [v for v in frozen[1] if v["net"] == n]
        pb, pa, tb, ta = {}, {}, {}, {}
        for (n2, L) in m.fills:
            if n2 != n:
                continue
            base = m.knockouts(fro_rows.get(L, []), n, L)
            ob = m.knockouts(old_rows.get(L, []), n, L)
            na = m.knockouts(new_rows.get(L, []), n, L)
            base_u = _union(base)
            pb[L] = m.pieces(n, L, _union(([base_u] if base_u is not None else []) + ob))
            pa[L] = pb[L] if not ob and not na else m.pieces(n, L, _union(([base_u] if base_u is not None else []) + na))
            tb[L] = shapely.STRtree(base + ob) if base or ob else None
            ta[L] = shapely.STRtree(base + na) if base or na else None
        jb = m.joined(n, pb, tb, own_t, own_v)
        ja = m.joined(n, pa, ta, own_t, own_v)
        cut = jb - ja
        rec["checked"] += 1
        if cut:
            rec["cut_nets"][n] = len(cut)
            rec["cut_pads"] += sum(1 for x in cut if x[0] == "pad")
            rec["cut_vias"] += sum(1 for x in cut if x[0] == "via")
    rec["ok"] = not rec["cut_nets"]
    rec["s"] = round(time.time() - t0, 3)
    return rec
