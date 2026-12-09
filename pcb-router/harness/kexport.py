"""Export a (bare) board to router JSON, and write router output back. KiCad 9 Python.

  python kexport.py export <bare.kicad_pcb> <out.json>
  python kexport.py apply  <bare.kicad_pcb> <routes.json> <out.kicad_pcb> [--refill]

Units in JSON: nanometres (KiCad internal integers). Polygons are lists of [x, y].

routes.json format:
  {"tracks": [{"net": "GND", "layer": "F.Cu", "width": 200000, "pts": [[x,y],[x,y],...]}, ...],
   "vias":   [{"net": "GND", "x": .., "y": .., "dia": 600000, "drill": 300000,
               "type": "through"|"blind"|"micro", "top": "F.Cu", "bot": "B.Cu"}, ...]}
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kquiet  # noqa: E402,F401  (must precede pcbnew: no modal wx dialogs)
import pcbnew  # noqa: E402


def poly_to_list(ps):
    """SHAPE_POLY_SET -> list of polygons, each {"outline": [[x,y],...], "holes": [...]}."""
    out = []
    for i in range(ps.OutlineCount()):
        ol = ps.Outline(i)
        pts = [[ol.CPoint(j).x, ol.CPoint(j).y] for j in range(ol.PointCount())]
        holes = []
        for h in range(ps.HoleCount(i)):
            hl = ps.Hole(i, h)
            holes.append([[hl.CPoint(j).x, hl.CPoint(j).y] for j in range(hl.PointCount())])
        out.append({"outline": pts, "holes": holes})
    return out


def item_poly(item, layer, max_err=5000):
    ps = pcbnew.SHAPE_POLY_SET()
    item.TransformShapeToPolygon(ps, layer, 0, max_err, pcbnew.ERROR_INSIDE)
    ps.Simplify()
    return poly_to_list(ps)


def netclass_info(nc):
    d = {"name": str(nc.GetName())}
    for key, getter in (("clearance", "GetClearance"), ("track_width", "GetTrackWidth"),
                        ("via_diameter", "GetViaDiameter"), ("via_drill", "GetViaDrill"),
                        ("uvia_diameter", "GetuViaDiameter"), ("uvia_drill", "GetuViaDrill"),
                        ("diff_pair_width", "GetDiffPairWidth"), ("diff_pair_gap", "GetDiffPairGap")):
        try:
            d[key] = int(getattr(nc, getter)())
        except Exception:
            pass
    return d


def export(board):
    cu = list(board.GetEnabledLayers().CuStack())
    layers = [{"id": int(l), "name": board.GetLayerName(l)} for l in cu]
    ds = board.GetDesignSettings()

    nets = {}
    netclasses = {}
    ns = ds.m_NetSettings
    for code, net in board.GetNetInfo().NetsByNetcode().items():
        if code <= 0:
            continue
        # KiCad 9: NETINFO_ITEM.GetNetClass() is an unwrapped pointer; use the effective class
        nc = ns.GetEffectiveNetClass(net.GetNetname())
        ncname = str(nc.GetName())
        if ncname not in netclasses:
            netclasses[ncname] = netclass_info(nc)
        nets[str(net.GetNetname())] = {"code": int(code), "netclass": ncname}

    pads = []
    for fp in board.GetFootprints():
        ref = str(fp.GetReference())
        for p in fp.Pads():
            attr = p.GetAttribute()
            entry = {
                "ref": ref, "num": str(p.GetNumber()), "net": str(p.GetNetname()),
                "x": p.GetPosition().x, "y": p.GetPosition().y,
                "attr": {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd",
                         pcbnew.PAD_ATTRIB_CONN: "conn", pcbnew.PAD_ATTRIB_NPTH: "npth"}.get(attr, str(attr)),
                "layers": {},
            }
            try:
                lc = p.GetLocalClearance()
                entry["local_clearance"] = int(lc) if lc is not None else None
            except Exception:
                pass
            if attr in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
                ds_ = p.GetDrillSize()
                entry["drill"] = [ds_.x, ds_.y]
            for l in cu:
                if p.IsOnLayer(l) and (attr != pcbnew.PAD_ATTRIB_PTH or p.FlashLayer(l)):
                    entry["layers"][board.GetLayerName(l)] = item_poly(p, l)
            pads.append(entry)

    # copper graphics (board level and inside footprints), treated as fixed obstacles/net copper
    graphics = []
    def add_graphic(g, owner):
        l = g.GetLayer()
        if l in cu:
            graphics.append({"owner": owner, "net": str(g.GetNetname()) if hasattr(g, "GetNetname") else "",
                             "layer": board.GetLayerName(l), "poly": item_poly(g, l)})
    for g in board.GetDrawings():
        add_graphic(g, "board")
    for fp in board.GetFootprints():
        for g in fp.GraphicalItems():
            add_graphic(g, str(fp.GetReference()))

    zones = []
    for z in board.Zones():
        zl = [board.GetLayerName(l) for l in z.GetLayerSet().Seq() if l in cu]
        e = {"layers": zl, "net": str(z.GetNetname()), "rule_area": bool(z.GetIsRuleArea()),
             "outline": poly_to_list(z.Outline())}
        if z.GetIsRuleArea():
            e.update({"no_tracks": bool(z.GetDoNotAllowTracks()), "no_vias": bool(z.GetDoNotAllowVias()),
                      "no_pads": bool(z.GetDoNotAllowPads()), "no_pour": bool(z.GetDoNotAllowZoneFills())})
        else:
            e.update({"priority": int(z.GetAssignedPriority()), "min_width": int(z.GetMinThickness()),
                      "clearance": int(z.GetLocalClearance()) if z.GetLocalClearance() is not None else None})
        zones.append(e)

    outline = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(outline)

    out = {
        "layers": layers,
        "rules": {
            "min_clearance": int(ds.m_MinClearance), "min_track_width": int(ds.m_TrackMinWidth),
            "min_via_diameter": int(ds.m_ViasMinSize), "min_through_hole": int(ds.m_MinThroughDrill),
            "min_uvia_diameter": int(ds.m_MicroViasMinSize), "min_uvia_drill": int(ds.m_MicroViasMinDrill),
            "copper_edge_clearance": int(ds.m_CopperEdgeClearance),
            "hole_clearance": int(ds.m_HoleClearance), "hole_to_hole": int(ds.m_HoleToHoleMin),
            "min_annular": int(ds.m_MinViaAnnulus) if hasattr(ds, "m_MinViaAnnulus") else None,
            "blind_buried_allowed": True,
        },
        "netclasses": netclasses,
        "nets": nets,
        "pads": pads,
        "graphics": graphics,
        "zones": zones,
        "outline": poly_to_list(outline),
    }
    return out


def apply(board, routes):
    name2id = {board.GetLayerName(l): l for l in board.GetEnabledLayers().CuStack()}
    nets = board.GetNetInfo()
    def net_of(n):
        ni = nets.GetNetItem(n)
        return ni
    for t in routes.get("tracks", []):
        pts = t["pts"]
        ni = net_of(t["net"])
        for a, b in zip(pts[:-1], pts[1:]):
            if a == b:
                continue
            s = pcbnew.PCB_TRACK(board)
            s.SetStart(pcbnew.VECTOR2I(int(a[0]), int(a[1])))
            s.SetEnd(pcbnew.VECTOR2I(int(b[0]), int(b[1])))
            s.SetWidth(int(t["width"]))
            s.SetLayer(name2id[t["layer"]])
            if ni is not None:
                s.SetNet(ni)
            board.Add(s)
    for v in routes.get("vias", []):
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(pcbnew.VECTOR2I(int(v["x"]), int(v["y"])))
        vt = v.get("type", "through")
        via.SetViaType({"through": pcbnew.VIATYPE_THROUGH, "blind": pcbnew.VIATYPE_BLIND_BURIED,
                        "micro": pcbnew.VIATYPE_MICROVIA}[vt])
        via.SetWidth(int(v["dia"]))
        via.SetDrill(int(v["drill"]))
        if vt != "through":
            via.SetLayerPair(name2id[v["top"]], name2id[v["bot"]])
        ni = net_of(v["net"])
        if ni is not None:
            via.SetNet(ni)
        board.Add(via)


def main(argv):
    if argv[1] == "export":
        b = pcbnew.LoadBoard(argv[2])
        with open(argv[3], "w", encoding="utf-8") as f:
            json.dump(export(b), f)
    elif argv[1] == "apply":
        b = pcbnew.LoadBoard(argv[2])
        with open(argv[3], encoding="utf-8") as f:
            routes = json.load(f)
        apply(b, routes)
        if "--refill" in argv:
            # kboard.refill: dedupes zone UUIDs (KiCad-5 "(tstamp 0)" zones deadlock the
            # filler) and arms a hard watchdog; see notes/DSN_EXPORT_FIX.md
            from kboard import refill as kb_refill
            kb_refill(b)
        pcbnew.SaveBoard(argv[4], b)
    else:
        raise SystemExit("unknown command")


if __name__ == "__main__":
    main(sys.argv)
