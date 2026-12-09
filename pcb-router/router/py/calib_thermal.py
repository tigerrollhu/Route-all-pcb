"""M0b relation 8 (thermal spokes), KiCad 9 geometry. Owner: B.

  KiCad py:  calib_thermal.py export <ref.kicad_pcb> <calib_hard export dir>
      thermals.json in the export dir: every (pad, zone, layer) KiCad 9 gives thermal spokes
      (ZONE_FILLER::buildThermalSpokes geometry), per spoke: centre c, test point t (box edge), crossing m of the
      spoke axis with the pad outline grown by gap/2 (where DRC counts spokes), and whether the fill holds the spoke
      at m: as saved, after a refill of the human board (`refill`), after a refill with every track and via removed
      (`bare`, = availability for the router).
  venv:      calib_thermal.py patch <export dir>     THERMAL records -> board.part (then calib_hard finalize --reuse)
  venv:      calib_thermal.py compare <export dir> <kicad drc.json> [refill drc.json]
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROUTER = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(ROUTER), "harness")


def rot(x, y, deg):
    """KiCad RotatePoint (y down): x' = x cos + y sin, y' = -x sin + y cos."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    q = round(deg / 90.0)
    if abs(deg - q * 90.0) < 1e-9:
        c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][q % 4]
    return x * c + y * s, -x * s + y * c


def spokes_from_origin(hx, hy, angle_deg, half_w):
    """ZONE_FILLER buildSpokesFromOrigin on a box centred at 0 with half sizes hx, hy: [(side+, side-, test point)]."""
    out = []
    for k in range(4):
        dx, dy = rot(1.0, 0.0, 90.0 * k + angle_deg)
        if abs(dx) < 1e-12:
            ix, iy = 0.0, math.copysign(hy, dy)
        elif abs(dy) < 1e-12:
            ix, iy = math.copysign(hx, dx), 0.0
        else:
            tx = min(hx / abs(dx), hy / abs(dy))
            ix, iy = dx * tx, dy * tx
        out.append((dx, dy, ix, iy))
    return out


def seg_poly_cross(c, t, rings):
    """First crossing of segment c->t with any ring edge, from c (parameter u in [0, 1])."""
    best = None
    (x1, y1), (x2, y2) = c, t
    for ring in rings:
        n = len(ring)
        for i in range(n):
            (x3, y3), (x4, y4) = ring[i], ring[(i + 1) % n]
            d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
            if d == 0:
                continue
            u = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / d
            v = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / d
            if 0 <= u <= 1 and 0 <= v <= 1 and (best is None or u < best):
                best = u
    if best is None:
        return None
    return (x1 + best * (x2 - x1), y1 + best * (y2 - y1))


def ps_rings(ps):
    out = []
    for i in range(ps.OutlineCount()):
        ol = ps.Outline(i)
        out.append([(ol.CPoint(j).x, ol.CPoint(j).y) for j in range(ol.PointCount())])
    return out


def mode_export(argv):
    pcb, outdir = argv[0], argv[1]
    sys.path.insert(0, HARNESS)
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    import kboard
    with open(os.path.join(outdir, "items.json"), encoding="utf-8") as f:
        items = json.load(f)
    pid_of = {u: i for i, u in enumerate(items["PAD"])}
    zid_of = {u: i for i, u in enumerate(items["ZONE"])}
    b = pcbnew.LoadBoard(pcb)
    ds = b.GetDesignSettings()
    max_err = int(ds.m_MaxError)
    cu = list(b.GetEnabledLayers().CuStack())
    lidx = {int(l): i for i, l in enumerate(cu)}
    INH = int(getattr(pcbnew, "ZONE_CONNECTION_INHERITED", -1))
    THERM = int(pcbnew.ZONE_CONNECTION_THERMAL)
    THT = int(getattr(pcbnew, "ZONE_CONNECTION_THT_THERMAL", 3))
    recs, skipped = [], {"custom": 0, "narrow_spoke": 0, "no_cross": 0}
    pads = [p for fp in b.Footprints() for p in fp.Pads()]
    for z in b.Zones():
        if z.GetIsRuleArea() or z.GetNetCode() <= 0:
            continue
        zu = z.m_Uuid.AsString()
        if zu not in zid_of:
            continue
        zbb = z.GetBoundingBox()
        zmin = int(z.GetMinThickness())
        for L in z.GetLayerSet().CuStack():
            if int(L) not in lidx:
                continue
            for p in pads:
                if p.GetNetCode() != z.GetNetCode() or not p.IsOnLayer(L) or not p.FlashLayer(L):
                    continue
                conn = int(p.GetLocalZoneConnection())
                if conn == INH:
                    fp = p.GetParentFootprint()
                    conn = int(fp.GetLocalZoneConnection()) if fp is not None else INH
                if conn == INH:
                    conn = int(z.GetPadConnection())
                if conn == THT:
                    conn = THERM if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else -2
                if conn != THERM:
                    continue
                gap = p.GetLocalThermalGapOverride()
                gap = int(z.GetThermalReliefGap()) if gap is None else int(gap)
                sw = p.GetLocalThermalSpokeWidthOverride()
                sw = int(z.GetThermalReliefSpokeWidth()) if sw is None else int(sw)
                sz = p.GetSize(L)
                sw = min(sw, int(min(sz.x, sz.y)))
                if sw < zmin:
                    skipped["narrow_spoke"] += 1
                    continue
                bb = p.GetBoundingBox()
                bb.Inflate(gap + max_err)
                if not bb.Intersects(zbb):
                    continue
                shp = p.GetShape(L)
                if shp == pcbnew.PAD_SHAPE_CUSTOM:
                    skipped["custom"] += 1
                    continue
                infl = gap + max_err + zmin // 2
                hx, hy = sz.x / 2.0 + infl, sz.y / 2.0 + infl
                ang = p.GetThermalSpokeAngle().AsDegrees()
                deg = p.GetOrientation().AsDegrees()
                circ = shp == pcbnew.PAD_SHAPE_CIRCLE or (shp == pcbnew.PAD_SHAPE_OVAL and sz.x == sz.y)
                sp = p.ShapePos(L)
                hw = sw // 2
                outline = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(outline, L, gap // 2, max_err, pcbnew.ERROR_OUTSIDE)
                orings = ps_rings(outline)
                spokes = []
                for dx, dy, ix, iy in spokes_from_origin(hx, hy, 0.0 if circ else ang, hw):
                    # absolute: (circle: rotate by the spoke angle) rotate by the pad orientation, move to ShapePos
                    def tr(x, y):
                        if circ:
                            x, y = rot(x, y, ang)
                        x, y = rot(x, y, deg)
                        return (sp.x + x, sp.y + y)
                    c = tr(0.0, 0.0)
                    t = tr(ix, iy)
                    m = seg_poly_cross(c, t, orings)
                    if m is None:
                        skipped["no_cross"] += 1
                        m = c
                    # unit vectors of the spoke axis and its side
                    ax, ay = t[0] - c[0], t[1] - c[1]
                    ln = math.hypot(ax, ay) or 1.0
                    ux, uy = ax / ln, ay / ln
                    spokes.append({"c": [round(c[0]), round(c[1])], "t": [round(t[0]), round(t[1])], "m": [round(m[0]), round(m[1])],
                                   "side": [-uy, ux]})
                recs.append({"pad": p.m_Uuid.AsString(), "pid": pid_of.get(p.m_Uuid.AsString(), -1), "zone": zu, "zid": zid_of[zu],
                             "layer": lidx[int(L)], "kl": int(L), "gap": gap, "sw": sw, "zmin": zmin,
                             "label": "%s-%s" % (p.GetParentFootprint().GetReference(), p.GetNumber()), "spokes": spokes})

    def fill_has(state):
        cache = {}
        for r in recs:
            key = (r["zone"], r["kl"])
            if key not in cache:
                z = next(z for z in b.Zones() if z.m_Uuid.AsString() == r["zone"])
                cache[key] = z.GetFilledPolysList(r["kl"])
            fl = cache[key]
            for s in r["spokes"]:
                hit = False
                if fl is not None and fl.OutlineCount():
                    for f in (-0.4, -0.2, 0.0, 0.2, 0.4):
                        x = s["m"][0] + f * r["sw"] * s["side"][0]
                        y = s["m"][1] + f * r["sw"] * s["side"][1]
                        if fl.Contains(pcbnew.VECTOR2I(int(round(x)), int(round(y)))):
                            hit = True
                            break
                s[state] = hit

    fill_has("saved")
    kboard.refill(b)
    fill_has("refill")
    keep = []
    for t in list(b.GetTracks()):
        b.Remove(t)
        keep.append(t)
    kboard.refill(b)
    fill_has("bare")
    with open(os.path.join(outdir, "thermals.json"), "w", encoding="utf-8") as f:
        json.dump({"board": pcb, "max_err": max_err, "records": recs, "skipped": skipped}, f)
    n = sum(len(r["spokes"]) for r in recs)
    print("thermal ok: %d (pad, zone, layer) records, %d spokes; saved %d refill %d bare %d; skipped %r" % (
        len(recs), n, sum(s["saved"] for r in recs for s in r["spokes"]), sum(s["refill"] for r in recs for s in r["spokes"]),
        sum(s["bare"] for r in recs for s in r["spokes"]), skipped), flush=True)


def mode_patch(argv):
    """THERMAL <pid> <zid> <layer> <gap> <spoke_w> <min_spokes> <n> (<cx> <cy> <mx> <my> <tx> <ty> <avail>)*n"""
    d = argv[0]
    with open(os.path.join(d, "thermals.json"), encoding="utf-8") as f:
        th = json.load(f)
    p = os.path.join(d, "board.part")
    with open(p, encoding="ascii") as f:
        lines = [x for x in f.read().split("\n") if not x.startswith("THERMAL ")]
    while lines and lines[-1] == "":
        lines.pop()
    new = []
    for r in th["records"]:
        if r["pid"] < 0:
            continue
        toks = ["THERMAL", str(r["pid"]), str(r["zid"]), str(r["layer"]), str(r["gap"]), str(r["sw"]), "2", str(len(r["spokes"]))]
        for s in r["spokes"]:
            toks += [str(s["c"][0]), str(s["c"][1]), str(s["m"][0]), str(s["m"][1]), str(s["t"][0]), str(s["t"][1]), "1" if s["bare"] else "0"]
        new.append(" ".join(toks))
    with open(p, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines + new) + "\n")
    print("patched %d THERMAL records" % len(new))


def starved(recs, state):
    """KiCad DRC count per record from the fill state: 1 <= spokes < 2 -> starved (0 spokes is not reported)."""
    out = set()
    for r in recs:
        n = sum(1 for s in r["spokes"] if s[state])
        if 1 <= n < 2:
            out.add((r["pad"], r["zone"]))
    return out


def kicad_starved(path):
    rep = json.load(open(path, encoding="utf-8"))
    out = set()
    for v in rep.get("violations", []):
        if v["type"] == "starved_thermal" and v.get("severity") == "error":
            us = [it["uuid"] for it in v["items"]]
            out.add(tuple(us))
    return out


def mode_compare(argv):
    d, drc = argv[0], argv[1]
    th = json.load(open(os.path.join(d, "thermals.json"), encoding="utf-8"))
    recs = th["records"]
    zone_of = {r["zone"] for r in recs}
    res = {}
    for name, path, state in (("saved", drc, "saved"), ("refill", argv[2] if len(argv) > 2 else None, "refill")):
        if not path:
            continue
        k = kicad_starved(path)
        kp = set()
        for us in k:
            z = [u for u in us if u in zone_of]
            pads = [u for u in us if u not in zone_of]
            if z and pads:
                kp.add((pads[0], z[0]))
        ours = starved(recs, state)
        res[name] = {"kicad": len(k), "kicad_mapped": len(kp), "ours_from_fill": len(ours), "both": len(kp & ours),
                     "kicad_only": sorted(kp - ours)[:20], "ours_only": sorted(ours - kp)[:20]}
    lbl = {(r["pad"], r["zone"]): r["label"] for r in recs}
    for v in res.values():
        v["kicad_only"] = [lbl.get(tuple(x), x) for x in v["kicad_only"]]
        v["ours_only"] = [lbl.get(tuple(x), x) for x in v["ours_only"]]
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    {"export": mode_export, "patch": mode_patch, "compare": mode_compare}[sys.argv[1]](sys.argv[2:])
