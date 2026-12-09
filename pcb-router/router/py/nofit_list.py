"""Router side of design\\VIP_NOFIT_RULE_20261120.md (sections 1-4 with amendments A1-A7; section 6 is the
switch PCBR_VIP=nofit): the no-fit list S0 computes itself, from the stripped board and the rules S0 compiled
(PCBR_S0_OWNRULES, A1), never from routed or human copper and never from the judge's code.

Pure Python (no KiCad, no shapely): ingest.py (`one`, KiCad's python) builds the plain inputs from the board it
loaded and calls `compute`; the tests call it on synthetic inputs.

Reading of the rule text, item by item (the hand-over lists them):
  candidates  the BGA packages of S0's fab_bga_regions (section 1), one footprint each (A6)
  pads        the footprint's SMD pads with copper on its ball layer, real shapes (circle, rect, roundrect, oval
              exact in integer nm at a rotation that is a multiple of 90 degrees; any other angle or shape by the
              model's copper records, in floating point)
  grid        each pad centre (its position) in the footprint frame takes the nearest index of the pitch grid whose
              origin is the smallest coordinate (no tolerance); of two pads on one index the first (pad order) keeps
              it; a cell is four present indices (i, j) .. (i+1, j+1), its site the mean of the four centres
  vias        every through padstack of the classes of the ball nets (Default when no ball has a net): the VIARULE
              rows of region 0 and of the rule regions holding the ball-box centre; the board-minimum padstack
              (board setup through the fab gate, always a candidate, A3); per class, the minimum padstack with the
              DRU via_diameter / hole_size / annular_width mins that apply at the ball-box centre (and every value of
              an unclear rule that is not plainly excluded, combined, A5), through the gate
  c           per pair (via of a ball net's class, pad of another ball net; two no-net balls are distinct nets):
              the pad's local clearance override, as KiCad has it (its own clearance, which KiCad floors at the board
              minimum; ahead of classes and rules, A4); else the last matching DRU clearance rule that sets a min;
              else the larger own clearance of the two (KiCad's net-class clearances); an unmakeable value
              (designer_unset) becomes FAB_FLOOR_BGA_NM; c = the smallest over the pairs (A3); an unclear clearance
              rule that is not plainly excluded counts when, after the gate, it is smaller (A5)
  h           the same pairs for hole_clearance: the pad's override (KiCad's own hole clearance of the pad), else
              the last matching DRU hole_clearance rule, else the board's hole clearance; 0 is no constraint
  regions     a rule region (DRU area / courtyard condition) holds an item when its polygon holds the ball-box
              centre (section 2's plain exclusion; the same test for a rule that makes the fit harder)
  test        exact: a candidate (D, d) fits at site S when dist(S, P) - D/2 - c >= 0 and, h > 0, dist(S, P) - d/2
              - h >= 0 for every pad P; margin = max over candidates and cells of the smallest of these, floored to
              integer nm (A7); no-fit = no cell where any candidate fits; no cell: never listed
"""
import math

NOFIT_LABEL_SOURCES = ("class padstack", "board minimum", "DRU", "HDI-only dropped")
VIA_TYPES = ("via_diameter", "hole_size", "annular_width")


# ---------------------------------------------------------------------------------------------- geometry

def rot(x, y, deg):
    """ingest.rot: local -> board for KiCad's orientation `deg` (exact at multiples of 90 degrees)."""
    d = deg % 360.0
    if abs(d) < 1e-9 or abs(d - 360.0) < 1e-9:
        return x, y
    if abs(d - 90.0) < 1e-9:
        return y, -x
    if abs(d - 180.0) < 1e-9:
        return -x, -y
    if abs(d - 270.0) < 1e-9:
        return -y, x
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def right_angle(deg):
    d = deg % 90.0
    return abs(d) < 1e-9 or abs(d - 90.0) < 1e-9


def pad_core(g):
    """A pad geometry {shape, cx, cy, w, h, rr, deg} -> (half extents X4, Y4 of the core box in the pad frame,
    scaled by 4; radius scaled by 4), all integers. shape: circle | rect | roundrect | oval."""
    w, h, sh = int(g["w"]), int(g["h"]), g["shape"]
    if sh == "circle" or (sh == "oval" and w == h):
        return 0, 0, 2 * w
    if sh == "oval":
        if w > h:
            return 2 * (w - h), 0, 2 * h
        return 0, 2 * (h - w), 2 * w
    if sh == "rect":
        return 2 * w, 2 * h, 0
    if sh == "roundrect":
        rr = max(0, min(int(g.get("rr") or 0), min(w, h) // 2))
        return 2 * (w - 2 * rr), 2 * (h - 2 * rr), 4 * rr
    raise ValueError(sh)


def pad_dist(g, S4):
    """Distance from the point S4 / 4 (S4: board coordinates scaled by 4, integers) to the copper of pad g, 0
    inside. -> ("x", Q, R4): dist = max(0, (sqrt(Q) - R4) / 4), exact; or ("f", dist) in floating point (a pad
    rotated off the right angle, or a shape given only by copper records: g["prims"] = [(core_dist, radius)
    callables])."""
    if g["shape"] in ("circle", "rect", "roundrect", "oval") and right_angle(g["deg"]) \
            and float(g["cx"]).is_integer() and float(g["cy"]).is_integer():
        X4, Y4, R4 = pad_core(g)
        lx, ly = rot(S4[0] - 4 * int(g["cx"]), S4[1] - 4 * int(g["cy"]), -g["deg"])
        dx = max(abs(int(lx)) - X4, 0)
        dy = max(abs(int(ly)) - Y4, 0)
        return ("x", dx * dx + dy * dy, R4)
    if g["shape"] in ("circle", "rect", "roundrect", "oval"):
        X4, Y4, R4 = pad_core(g)
        lx, ly = rot(S4[0] - 4.0 * g["cx"], S4[1] - 4.0 * g["cy"], -g["deg"])
        dx = max(abs(lx) - X4, 0.0)
        dy = max(abs(ly) - Y4, 0.0)
        return ("f", max(0.0, (math.hypot(dx, dy) - R4) / 4.0))
    x, y = S4[0] / 4.0, S4[1] / 4.0
    return ("f", max(0.0, min(fn(x, y) - r for fn, r in g["prims"])))


def dist_float(dd):
    if dd[0] == "x":
        return max(0.0, (math.sqrt(dd[1]) - dd[2]) / 4.0)
    return dd[1]


def margin_floor(dd, need4):
    """floor(dist - need4 / 4) in integer nm, exact for an "x" distance (A7)."""
    if dd[0] == "x":
        Q, R4 = dd[1], dd[2]
        if Q > R4 * R4:   # outside the pad: floor((sqrt(Q) - R4 - need4) / 4) = floor((isqrt(Q) - R4 - need4) / 4)
            return (math.isqrt(Q) - R4 - need4) // 4
        return (-need4) // 4
    return int(math.floor(dd[1] - need4 / 4.0 + 1e-9))


def fits(dd, need4):
    """dist - need4 / 4 >= 0, exact for an "x" distance (a margin of exactly 0 fits)."""
    if dd[0] == "x":
        Q, R4 = dd[1], dd[2]
        t = R4 + need4
        return t <= 0 or Q >= t * t
    return dd[1] * 4.0 - need4 >= -1e-6


def point_in_ring(x, y, ring):
    inside = False
    n = len(ring)
    for k in range(n):
        x1, y1 = ring[k]
        x2, y2 = ring[(k + 1) % n]
        if (y1 > y) != (y2 > y):
            t = (y - y1) * (x2 - x1) / float(y2 - y1) + x1
            if x < t:
                inside = not inside
    return inside


def point_in_polys(x, y, polys):
    """polys: [[outer ring, hole ring, ...], ...] (FORMAT.md <poly>)."""
    for poly in polys:
        if poly and point_in_ring(x, y, poly[0]) and not any(point_in_ring(x, y, h) for h in poly[1:]):
            return True
    return False


# ---------------------------------------------------------------------------------------------- rules

def _lits_hold(lits, item):
    if lits == "*":
        return True
    for l in lits:
        neg = l.startswith("!")
        body = l[1:] if neg else l
        if body[0] == "R":
            v = int(body[1:]) in item["regions"]
        else:
            k = body[1:]
            if k in ("smd", "pth", "npth"):
                v = item["kind"] == "pad" and item.get("padattr") == k
            else:
                v = item["kind"] == k
        if v == neg:
            return False
    return True


def _term_holds(term, a, b):
    a_cls, a_lits, b_cls, b_lits = term
    if a_cls != "*" and a["cls"] not in a_cls:
        return False
    if not _lits_hold(a_lits, a):
        return False
    if b is None:
        return b_cls == "*" and b_lits == "*"
    if b_cls != "*" and b["cls"] not in b_cls:
        return False
    return _lits_hold(b_lits, b)


def rule_matches(rec, a, b, layer=None):
    """oracle.rule_matches (the checker's semantics), on the compiled record."""
    if not rec.get("ok", True):
        return False
    if layer is not None and rec.get("layers") is not None and layer not in rec["layers"]:
        return False
    for t in rec.get("terms") or ():
        if _term_holds(t, a, b) or (b is not None and _term_holds(t, b, a)):
            return True
    return False


def single_mins(crules, a):
    """The last matching rule per via type that sets a min: {type: (value, rule name)}."""
    out = {}
    for r in crules:
        if r["type"] in VIA_TYPES and r.get("min") is not None and rule_matches(r, a, None, None):
            out[r["type"]] = (int(r["min"]), r["rule"])
    return out


# ---------------------------------------------------------------------------------------------- the list

def _grid(pk, pads):
    """{(i, j): pid} of the package's pads (see the module docstring, "grid")."""
    fx, fy = pk["fp_xy"]
    loc = {}
    for pid in pk["pads"]:
        p = pads[pid]
        loc[pid] = rot(p["x"] - fx, p["y"] - fy, -pk["fp_deg"])
    if not loc:
        return {}
    u0 = min(v[0] for v in loc.values())
    v0 = min(v[1] for v in loc.values())
    px, py = float(pk["px"]), float(pk["py"])
    grid = {}
    for pid in sorted(loc):
        u, v = loc[pid]
        key = (int(math.floor((u - u0) / px + 0.5)), int(math.floor((v - v0) / py + 0.5)))
        if key not in grid:
            grid[key] = pid
    return grid


def _cells(grid, pads):
    out = []
    for (i, j) in sorted(grid):
        q = ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1))
        if all(k in grid for k in q):
            out.append(((i, j), (sum(int(pads[grid[k]]["x"]) for k in q), sum(int(pads[grid[k]]["y"]) for k in q))))
    return out


def _centre(ring):
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0


def centre_regions(ctx, pt, layer):
    """Rule regions (ids >= first_rule_rid) whose polygons hold the point: (for a via: any layer of the region;
    for a pad on `layer`: regions on that layer)."""
    via, pad = set(), set()
    regs = ctx.get("regions") or []
    for rid in range(int(ctx.get("first_rule_rid") or len(regs)), len(regs)):
        rg = regs[rid]
        if not point_in_polys(pt[0], pt[1], rg.get("polys") or []):
            continue
        via.add(rid)
        lays = rg.get("layers")
        if lays in (None, "*") or layer in lays:
            pad.add(rid)
    return via, pad


def _pair_value(ctx, typ, layer, a, b, own_a, own_b):
    """The checker's pair resolution (plan_escape.pair_value; FORMAT.md Change 2026-11-14b item 10): the last
    matching CRULE of the type that sets a min, else (a match without a min) the implicit value, else
    max(own(a), own(b)). -> (value, rule name or None)."""
    best, name, any_match = None, None, False
    for r in ctx.get("crules") or ():
        if r["type"] != typ or not rule_matches(r, a, b, layer):
            continue
        any_match = True
        name = r["rule"]
        if r.get("min") is not None:
            best = int(r["min"])
    if any_match and best is not None:
        return best, name
    if any_match:
        if typ == "clearance":
            ncs = ctx.get("nc_clr") or []
            va = ncs[a["cls"]] if a["cls"] < len(ncs) and ncs[a["cls"]] is not None else 0
            vb = ncs[b["cls"]] if b["cls"] < len(ncs) and ncs[b["cls"]] is not None else 0
            return max(va, vb, int(ctx["board"].get("min_clearance") or 0)), name
        return int(ctx["board"].get("hole_clearance") or 0), name
    return max(own_a, own_b), None


def _fmt_mm(v):
    s = "%.3f" % (v / 1e6)
    s = s.rstrip("0")
    if s.endswith("."):
        s += "0"
    if len(s.split(".")[1]) < 2:
        s += "0"
    return s


def _fmt_um(v):
    a = abs(v) / 1000.0
    return ("%d" % int(round(a))) if abs(a - round(a)) < 0.05 else ("%.1f" % a)


def compute(pkgs, pads, ctx):
    """The no-fit list. pkgs: [{ref, fid, layer, px, py, fp_xy, fp_deg, ball_box, pads: [pid]}] (S0's BGA
    packages); pads: {pid: {num, net, x, y, geom, clr, hclr, local}}; ctx: see ingest.vip_nofit_inputs.
    -> {"nofit": [record], "fits": [record], "not_computed": None | why, "list": [refs]}"""
    via_min = ctx["via_min_padstack"]
    unset = ctx["designer_unset"]
    floor_bga = int(ctx["floor_bga_nm"])
    impl = bool(ctx.get("implausible"))
    board = ctx["board"]
    net_cls = ctx["net_cls"]
    names = ctx["class_names"]
    sid_t = ctx.get("sid_t")
    nofit, fitrec = [], []
    refs = ctx.get("fp_refs") or []
    for pk in pkgs:
        L0 = pk["layer"]
        rec = {"ref": pk["ref"], "pitch_nm": [int(pk["px"]), int(pk["py"])]}
        mine = [pid for pid in pk["pads"]]
        grid = _grid(pk, pads)
        cells = _cells(grid, pads)
        rec["cells"] = len(cells)
        rec["pads"] = len(mine)
        cx, cy = _centre(pk["ball_box"])
        rv, rp = centre_regions(ctx, (cx, cy), L0)
        nets = sorted({pads[q]["net"] for q in mine})
        classes = sorted({net_cls[n] for n in nets if n}) or [0]
        # -- c and h over the pairs (via of a ball net, pad of another net) -----------------------------
        c_best = h_best = None
        c_src = h_src = None
        via_nets = [n for n in nets if n] or [0]
        for na in via_nets:
            ca = net_cls[na] if na else 0
            own_v, hown_v = ctx["via_own"].get(ca, ctx["via_own"].get(0, (0, 0)))
            A = {"cls": ca, "kind": "via", "regions": rv}
            for q in mine:
                p = pads[q]
                if p["net"] and p["net"] == na:
                    continue
                cb = net_cls[p["net"]] if p["net"] else 0
                B = {"cls": cb, "kind": "pad", "padattr": "smd", "regions": rp}
                if p.get("local"):
                    v, src = int(p["clr"]), "local override %s" % p["num"]
                    hv, hsrc = int(p["hclr"]), "local override %s" % p["num"]
                else:
                    v, rn = _pair_value(ctx, "clearance", L0, A, B, int(own_v), int(p["clr"]))
                    src = ("DRU %s" % rn) if rn else "net class"
                    hv, hrn = _pair_value(ctx, "hole_clearance", L0, A, B, int(hown_v), int(p["hclr"]))
                    hsrc = ("DRU %s" % hrn) if hrn else "board setup"
                if unset(v, impl):
                    v, src = floor_bga, src + " (unmakeable: FAB_FLOOR_BGA_NM)"
                if c_best is None or v < c_best:
                    c_best, c_src = v, src
                if h_best is None or hv < h_best:
                    h_best, h_src = hv, hsrc
        if c_best is None:   # one net only (or no pad): no pair of distinct nets
            c_best, c_src = 0, "no pair of distinct nets"
            h_best, h_src = 0, "no pair of distinct nets"
        for u in ctx.get("unclear") or ():   # A5: an unclear rule eases the fit only after the gate
            if u["type"] not in ("clearance", "hole_clearance") or u.get("min") is None:
                continue
            if not any(not u["excluded"](ca, cb, rv, rp) for ca in classes for cb in
                       sorted({net_cls[pads[q]["net"]] if pads[q]["net"] else 0 for q in mine})):
                continue
            v = int(u["min"])
            if u["type"] == "clearance":
                if unset(v, impl):
                    v = floor_bga
                if v < c_best:
                    c_best, c_src = v, "DRU %s (unclear, eases the fit)" % u["rule"]
            elif v < h_best:
                h_best, h_src = v, "DRU %s (unclear, eases the fit)" % u["rule"]
        rec.update(clearance_nm=int(c_best), hole_clearance_nm=int(h_best), clearance_src=c_src,
                   hole_clearance_src=h_src)
        # -- floor via candidates ----------------------------------------------------------------------
        cands = {}
        hdi = []

        def add(ps, src):
            if ps not in cands:
                cands[ps] = src

        for ca in classes:
            for r in ctx.get("vrows") or ():
                if r["cls"] == ca and r["sid"] == sid_t and (r["rid"] == 0 or r["rid"] in rv):
                    add((int(r["dia"]), int(r["drill"])), "class padstack %s" % names[ca])
        bd = via_min(board.get("min_through_drill"), board.get("min_via_diameter"), board.get("min_annular"))
        if bd[0] is None:
            hdi.append("board minimum: " + "; ".join(bd[2]))
        else:
            add((bd[0], bd[1]), "board minimum")
        for ca in classes:
            A = {"cls": ca, "kind": "via", "regions": rv}
            sm = single_mins(ctx.get("crules") or (), A)
            vals = {"hole_size": {(board.get("min_through_drill"), None)},
                    "via_diameter": {(board.get("min_via_diameter"), None)},
                    "annular_width": {(board.get("min_annular"), None)}}
            for t, (v, rn) in sm.items():
                vals[t] = {(v, rn)}
            for u in ctx.get("unclear") or ():
                if u["type"] in VIA_TYPES and u.get("min") is not None and not u["excluded"](ca, None, rv, rp):
                    vals[u["type"]].add((int(u["min"]), u["rule"] + " (unclear)"))
            if not sm and len(vals["hole_size"]) == len(vals["via_diameter"]) == len(vals["annular_width"]) == 1:
                continue   # no DRU via minimum: the board minimum above
            for hv, hn in sorted(vals["hole_size"], key=lambda t: (t[0] or 0, t[1] or "")):
                for dv, dn in sorted(vals["via_diameter"], key=lambda t: (t[0] or 0, t[1] or "")):
                    for av, an in sorted(vals["annular_width"], key=lambda t: (t[0] or 0, t[1] or "")):
                        m = via_min(hv, dv, av)
                        rules = sorted({x for x in (hn, dn, an) if x})
                        if m[0] is None:
                            hdi.append("DRU %s: %s" % (",".join(rules), "; ".join(m[2])))
                            continue
                        add((m[0], m[1]), ("DRU %s" % ",".join(rules)) if rules else "board minimum")
        rec["candidates"] = [[d, dr, s] for (d, dr), s in sorted(cands.items())]
        if hdi:
            rec["hdi_dropped"] = hdi
        if not cells:
            rec.update(nofit=False, margin_nm=None, side=None, via=None,
                       reason="no cell (fewer than two rows or two columns of balls): never listed")
            fitrec.append(rec)
            continue
        if not cands:
            rec.update(nofit=True, margin_nm=None, side=None, via=None, via_src="HDI-only dropped",
                       reason="no floor via candidate (HDI-only minimum dropped, no class padstack)")
            nofit.append(rec)
            continue
        # -- the test ----------------------------------------------------------------------------------
        hh = int(h_best)

        def need4(ps):
            D, d = ps
            n = 2 * D + 4 * int(c_best)
            if hh > 0:
                n = max(n, 2 * d + 4 * hh)
            return n

        # best candidate: the smallest need (c and h are one value per array, so the margin at a site is the
        # distance to the nearest pad minus the candidate's need); ties: smaller dia, drill, as sorted
        best_ps = min(sorted(cands), key=lambda ps: (need4(ps), ps))
        n4 = need4(best_ps)
        side = "copper" if (hh <= 0 or 2 * best_ps[0] + 4 * int(c_best) >= 2 * best_ps[1] + 4 * hh) else "hole"
        best = None   # (floored margin, float margin, cell index, site4, pid)
        ok_any = False
        span = 2.5 * max(int(pk["px"]), int(pk["py"]))
        for ci_, ((i, j), S4) in enumerate(cells):
            sx, sy = S4[0] / 4.0, S4[1] / 4.0
            near = []
            for q in mine:
                g = pads[q]["geom"]
                if abs(g["cx"] - sx) > span + g["w"] or abs(g["cy"] - sy) > span + g["h"]:
                    continue
                dd = pad_dist(g, S4)
                near.append((dist_float(dd), q, dd))
            if not near:
                near = [(dist_float(pad_dist(pads[q]["geom"], S4)), q, pad_dist(pads[q]["geom"], S4)) for q in mine]
            near.sort(key=lambda t: (t[0], t[1]))
            dmin = near[0][0]
            cand = [t for t in near if t[0] <= dmin + 1e-3]
            mf = min(margin_floor(t[2], n4) for t in cand)
            q0 = min(cand, key=lambda t: (margin_floor(t[2], n4), t[1]))[1]
            fit = all(fits(t[2], n4) for t in near)
            ok_any = ok_any or fit
            key = (mf, dmin)
            if best is None or key > (best[0], best[1]):
                best = (mf, dmin, (i, j), S4, q0)
        mf, _dm, cij, S4, q0 = best
        g0 = pads[q0]["geom"]
        rec.update(nofit=not ok_any, margin_nm=int(mf), side=side, via=[best_ps[0], best_ps[1]],
                   via_src=cands[best_ps], site=[S4[0] / 4.0, S4[1] / 4.0], cell=list(cij),
                   pad={"num": pads[q0]["num"], "shape": g0["shape"], "size": [int(g0["w"]), int(g0["h"])],
                        "rr": int(g0.get("rr") or 0) if g0["shape"] == "roundrect" else None})
        pitch = ("%s mm" % _fmt_mm(pk["px"])) if pk["px"] == pk["py"] else ("%s x %s mm" % (_fmt_mm(pk["px"]),
                                                                                         _fmt_mm(pk["py"])))
        padtxt = "%s mm pads" % _fmt_mm(min(int(g0["w"]), int(g0["h"])))
        vtxt = "%d/%d" % (best_ps[0] // 1000, best_ps[1] // 1000) if best_ps[0] % 1000 == 0 and best_ps[1] % 1000 == 0 \
            else "%s/%s" % (_fmt_um(best_ps[0]), _fmt_um(best_ps[1]))
        ctxt = ("c %s um" % _fmt_um(c_best)) if side == "copper" else ("h %s um" % _fmt_um(hh))
        if not ok_any:
            rec["reason"] = "%s pitch, %s: the best via %s misses by %s um %s (%s)" % (
                pitch, padtxt, vtxt, _fmt_um(-mf if mf < 0 else 0), side, ctxt)
            nofit.append(rec)
        else:
            rec["reason"] = "%s pitch, %s: the via %s fits with %s um %s (%s)" % (
                pitch, padtxt, vtxt, _fmt_um(mf), side, ctxt)
            fitrec.append(rec)
    out = {"nofit": nofit, "fits": fitrec, "not_computed": None, "list": [r["ref"] for r in nofit]}
    dup = sorted({r for r in out["list"] if sum(1 for x in refs if x == r) != 1})
    if dup:   # A6: a listed reference held by more than one footprint
        out["not_computed"] = "listed reference held by more than one footprint: %s" % ", ".join(dup)
    return out


# ---------------------------------------------------------------------------------------------- the in-pad via

def inpad_padstacks(pk, classes, ctx, fab_via):
    """Requirement 3 of the 11-22 brief: the via in a listed ball is the smallest padstack the board's own rules
    allow there: section 2's minimum padstack through the fab gate, with the DRU via minimums that apply at the
    ball-box centre (a rule applies when it matches there; none of the A5 leniency: a placed via must be legal),
    per class of the array's ball nets. It must also pass the judge's via_below_class inside the BGA fan-out box
    (FORMAT.md Change 2026-11-15a: a through padstack of the class, or at least the class's fab_via minimum).
    -> {class id: {"via": [dia, drill], "src", "judge_ok", "why"}}"""
    via_min = ctx["via_min_padstack"]
    board = ctx["board"]
    names = ctx["class_names"]
    cx, cy = _centre(pk["ball_box"])
    rv, _rp = centre_regions(ctx, (cx, cy), pk["layer"])
    out = {}
    for ca in classes:
        A = {"cls": ca, "kind": "via", "regions": rv}
        sm = single_mins(ctx.get("crules") or (), A)
        hv = sm.get("hole_size", (board.get("min_through_drill"), None))
        dv = sm.get("via_diameter", (board.get("min_via_diameter"), None))
        av = sm.get("annular_width", (board.get("min_annular"), None))
        m = via_min(hv[0], dv[0], av[0])
        rules = sorted({x for x in (hv[1], dv[1], av[1]) if x})
        src = ("DRU %s" % ",".join(rules)) if rules else "board minimum"
        rows = sorted({(int(r["dia"]), int(r["drill"])) for r in ctx.get("vrows") or ()
                       if r["cls"] == ca and r["sid"] == ctx.get("sid_t") and (r["rid"] == 0 or r["rid"] in rv)})
        if m[0] is None:
            if not rows:
                out[ca] = {"via": None, "src": "none", "judge_ok": False, "why": "HDI-only minimum, no class padstack"}
                continue
            ps, src = rows[0], "class padstack %s (minimum HDI-only: %s)" % (names[ca], "; ".join(m[2]))
        else:
            ps = (m[0], m[1])
        fv = (fab_via or {}).get(names[ca]) or {}
        rp = {tuple(int(v) for v in x) for x in fv.get("rule_padstacks") or ()}
        mn = fv.get("min")
        ok = tuple(ps) in rp or (mn is not None and ps[0] >= int(mn[0]) and ps[1] >= int(mn[1]))
        why = None if ok else ("below the judge's BGA-box minimum %s of class %s (fab_via.min, via_below_class)"
                               % (mn, names[ca]))
        out[ca] = {"via": [int(ps[0]), int(ps[1])], "src": src, "judge_ok": bool(ok), "why": why}
    return out


# ---------------------------------------------------------------------------------------------- read-out by geometry

CENTRE_NM = 2000    # rs board.rs VIPIN_CENTRE_NM: the grant's centring window


def _shape_bbox(s):
    """bounding box of a pcbr_io copper shape (C / K / P / G, grown by its radius), as the checker's Shape::bbox"""
    k = s[0]
    if k == "C":
        return (s[1] - s[3], s[2] - s[3], s[1] + s[3], s[2] + s[3])
    if k == "K":
        r = s[5]
        return (min(s[1], s[3]) - r, min(s[2], s[4]) - r, max(s[1], s[3]) + r, max(s[2], s[4]) + r)
    if k == "P":
        xs, ys = [p[0] for p in s[2]], [p[1] for p in s[2]]
        return (min(xs) - s[1], min(ys) - s[1], max(xs) + s[1], max(ys) + s[1])
    if k == "G":
        xs = [p[0] for ring in s[2] for p in ring]
        ys = [p[1] for ring in s[2] for p in ring]
        return (min(xs) - s[1], min(ys) - s[1], max(xs) + s[1], max(ys) + s[1])
    raise ValueError(k)


def centred_vias(b, vias, fids=None):
    """VIPNOFIT read-out, by geometry only (section 6 of H_VIPNOFIT_ROUTER_FABLE.md): the indices of `vias`
    (pcbr_io.read_routes via dicts) whose centre lies within CENTRE_NM of the centre of an outer-layer copper of a
    same-net pad of a footprint with a VIPIN record (b = pcbr_io.read_board; fids: only these footprints). These are
    the vias the checker's grant lets stand in a pad. [] on a board without VIPIN records."""
    listed = {r["fid"] for r in (b.get("vipin") or ())}
    if fids is not None:
        listed &= set(fids)
    if not listed or not vias:
        return []
    nl = len(b["layers"])
    outer = {0, nl - 1}
    cell = 10 * CENTRE_NM
    grid = {}
    for p in b["pads"]:
        if p["fp"] not in listed or not p["net"]:
            continue
        for cu in p["cu"]:
            if cu["layer"] not in outer:
                continue
            x0, y0, x1, y1 = _shape_bbox(cu["shape"])
            c2 = (x0 + x1, y0 + y1)      # doubled centre (exact)
            grid.setdefault((p["net"], c2[0] // (2 * cell), c2[1] // (2 * cell)), []).append(c2)
    w2 = (2 * CENTRE_NM) ** 2
    out = []
    for i, v in enumerate(vias):
        gx, gy = v["x"] // cell, v["y"] // cell
        hit = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for (cx, cy) in grid.get((v["net"], gx + dx, gy + dy), ()):
                    ex, ey = 2 * v["x"] - cx, 2 * v["y"] - cy
                    if ex * ex + ey * ey <= w2:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            out.append(i)
    return out


def listed_ball_centres(board_path):
    """{net: [doubled centre (2x, 2y)]} of the outer-layer copper of the pads of footprints with a VIPIN record, by a
    line scan of a board.pcbr (VIPIN records precede the FP / PAD records, FORMAT.md Change 2026-11-22: the scan
    stops at the first PAD when there is none). {} without VIPIN records."""
    import pcbr_io
    vip_fps, nl, pad_net, out = set(), 0, {}, {}
    with open(board_path, encoding="ascii", errors="replace") as f:
        for ln, raw in enumerate(f, 1):
            t = raw.split()
            if not t:
                continue
            k = t[0]
            if k == "LAYER":
                nl += 1
            elif k == "VIPIN":
                vip_fps.add(int(t[1]))
            elif k == "PAD":
                if not vip_fps:
                    return {}
                if int(t[2]) in vip_fps and int(t[4]):
                    pad_net[int(t[1])] = int(t[4])
            elif k == "CU" and len(t) > 7 and t[1] == "P":
                pid = int(t[2])
                if pid in pad_net and int(t[3]) in (0, nl - 1):
                    c = pcbr_io._Cur(t, ln)
                    c.i = 7
                    x0, y0, x1, y1 = _shape_bbox(c.shape())
                    out.setdefault(pad_net[pid], []).append((x0 + x1, y0 + y1))
    return out


def count_centred(centres, routes_path):
    """VIPNOFIT read-out on a routes file: {"vias": n, "padstacks": {"dia/drill": n}} of its V records centred (within
    CENTRE_NM) on a same-net ball of `centres` (listed_ball_centres). None when the file is missing."""
    import os
    if not os.path.exists(routes_path):
        return None
    w2 = (2 * CENTRE_NM) ** 2
    n, ps = 0, {}
    with open(routes_path, encoding="ascii", errors="replace") as f:
        for raw in f:
            if not raw.startswith("V "):
                continue
            t = raw.split()
            net, x, y = int(t[1]), int(t[3]), int(t[4])
            for (cx, cy) in centres.get(net, ()):
                ex, ey = 2 * x - cx, 2 * y - cy
                if ex * ex + ey * ey <= w2:
                    n += 1
                    k = "%s/%s" % (t[5], t[6])
                    ps[k] = ps.get(k, 0) + 1
                    break
    return {"vias": n, "padstacks": dict(sorted(ps.items()))}


def centred_list(centres, vias):
    """the indices of `vias` (dicts with net, x, y) centred (within CENTRE_NM) on a same-net ball of `centres`
    (listed_ball_centres)"""
    w2 = (2 * CENTRE_NM) ** 2
    out = []
    for i, v in enumerate(vias):
        for (cx, cy) in centres.get(v["net"], ()):
            ex, ey = 2 * v["x"] - cx, 2 * v["y"] - cy
            if ex * ex + ey * ey <= w2:
                out.append(i)
                break
    return out
