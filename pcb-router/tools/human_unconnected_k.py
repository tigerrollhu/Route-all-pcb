"""KiCad python: the human board's own unconnected items, one by one (criterion 1 context).

  KiCad9 python human_unconnected_k.py <human.kicad_pcb> <drc_refill.json> <drc_saved.json> <cand.kicad_pcb> <out.json>

<human.kicad_pcb> = the judge's human copy (ref_refill + its .kicad_pro + hard.kicad_dru), <drc_refill.json> its
KiCad DRC, <drc_saved.json> KiCad's DRC of the same board with the fill as saved in the source file. For each
unconnected item pair: the two items (kind, net, layers, footprint/pad, via span, zone), whether the source fill
already left it open, what blocks it, and ONE candidate connection between the two ends of KiCad's ratsnest edge
for that pair (positions from the board's connectivity; for a zone, the island's anchor): a straight track on a
common copper layer; or, when the items share no layer, a through via at one end (an existing blind/micro via is
turned into a through via instead) plus a straight track on the other item's layer when the ends differ. All
candidates are added to <cand.kicad_pcb>, its zones refilled, and saved; the caller runs KiCad DRC on it: a
candidate with no error of its own that removes its pair from the unconnected list proves the pair routable.
"""
import collections
import json
import math
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\harness")
import kquiet  # noqa: E402,F401
import pcbnew  # noqa: E402
import kboard  # noqa: E402

src, drc_r, drc_s, cand_path, out_path = sys.argv[1:6]
ROUTE = "--route" in sys.argv[6:]  # candidates from tools\gridroute_k.py (a routed path) instead of a straight line
b = pcbnew.LoadBoard(src)
lname = b.GetLayerName
cu = list(b.GetEnabledLayers().CuStack())
outer = (cu[0], cu[-1])
by_uuid = {}
all_by_uuid = collections.defaultdict(list)  # a file may repeat a uuid on several items (H14: 12 tracks, 4 nets)
for t in b.GetTracks():
    by_uuid[t.m_Uuid.AsString()] = t
    all_by_uuid[t.m_Uuid.AsString()].append(t)
for fp in b.GetFootprints():
    for p in fp.Pads():
        by_uuid[p.m_Uuid.AsString()] = p
        all_by_uuid[p.m_Uuid.AsString()].append(p)
for z in b.Zones():
    by_uuid[z.m_Uuid.AsString()] = z
    all_by_uuid[z.m_Uuid.AsString()].append(z)


def ident(it):
    try:
        return int(it.this)
    except Exception:  # noqa: BLE001
        return it.m_Uuid.AsString()
outline = pcbnew.SHAPE_POLY_SET()
b.GetBoardPolygonOutlines(outline)
rule_areas = [z for z in b.Zones() if z.GetIsRuleArea()]
notes = []


def inside(x, y):
    try:
        return bool(outline.Contains(pcbnew.VECTOR2I(int(x), int(y))))
    except Exception:  # noqa: BLE001
        return None


def kind(it):
    c = it.GetClass()
    return {"PCB_TRACK": "track", "PCB_ARC": "track", "PCB_VIA": "via", "PAD": "pad", "ZONE": "zone"}.get(c, c)


def layers_of(it):
    return [l for l in cu if it.IsOnLayer(l)]


def keepouts_at(x, y, lays):
    hits = []
    for z in rule_areas:
        try:
            if not z.Outline().Contains(pcbnew.VECTOR2I(int(x), int(y))):
                continue
        except Exception:  # noqa: BLE001
            continue
        on = [l for l in lays if z.IsOnLayer(l)]
        if on:
            hits.append({"tracks": bool(z.GetDoNotAllowTracks()), "vias": bool(z.GetDoNotAllowVias()),
                         "layers": [lname(l) for l in on], "name": str(z.GetZoneName())})
    return hits


def describe(it):
    k = kind(it)
    d = {"kind": k, "net": it.GetNetname(), "netcode": it.GetNetCode(), "layers": [lname(l) for l in layers_of(it)]}
    if k == "pad":
        fp = it.GetParentFootprint()
        p = it.GetPosition()
        d.update({"name": "%s pad %s" % (fp.GetReference(), it.GetNumber()), "x": p.x, "y": p.y,
                  "attr": int(it.GetAttribute()), "net_tie": bool(fp.IsNetTie())})
        for key, fn in (("zone_connection", lambda: it.GetLocalZoneConnection()),
                        ("fp_zone_connection", lambda: fp.GetLocalZoneConnection())):
            try:
                d[key] = int(fn())
            except Exception:  # noqa: BLE001
                pass
    elif k == "via":
        p = it.GetPosition()
        d.update({"name": "via %s (%s-%s)" % (it.GetNetname(), lname(it.TopLayer()), lname(it.BottomLayer())),
                  "x": p.x, "y": p.y, "via_type": int(it.GetViaType())})
    elif k == "track":
        s, e = it.GetStart(), it.GetEnd()
        d.update({"name": "track %s on %s" % (it.GetNetname(), lname(it.GetLayer())), "a": [s.x, s.y], "b": [e.x, e.y],
                  "x": s.x, "y": s.y, "width": it.GetWidth()})
    elif k == "zone":
        d.update({"name": "zone %s on %s (priority %d)" % (it.GetNetname(), ",".join(d["layers"]), it.GetAssignedPriority())})
    return d


def anchor(it, toward):
    """Fallback end point of item `it`: pad / via position, the track end nearer `toward`."""
    k = kind(it)
    if k in ("pad", "via"):
        p = it.GetPosition()
        return (p.x, p.y)
    if k == "track":
        s, e = it.GetStart(), it.GetEnd()
        if toward is None:
            return (s.x, s.y)
        return min(((s.x, s.y), (e.x, e.y)), key=lambda q: math.hypot(q[0] - toward[0], q[1] - toward[1]))
    return None


def zone_layers_at(z, p):
    out = []
    for l in layers_of(z):
        try:
            if z.GetFilledPolysList(l).Contains(pcbnew.VECTOR2I(int(p[0]), int(p[1]))):
                out.append(l)
        except Exception:  # noqa: BLE001
            pass
    return out


def netclass_sizes(it):
    try:
        nc = it.GetEffectiveNetClass()
        return int(nc.GetTrackWidth()), int(nc.GetViaDiameter()), int(nc.GetViaDrill())
    except Exception:  # noqa: BLE001
        ds = b.GetDesignSettings()
        return int(ds.GetCurrentTrackWidth()), int(ds.GetCurrentViaSize()), int(ds.GetCurrentViaDrill())


# ratsnest edges of the board's connectivity: (uuid a, uuid b) -> [(pos a, pos b)]
edges = collections.defaultdict(list)
try:
    conn = b.GetConnectivity()
    try:
        conn.RecalculateRatsnest()
    except Exception:  # noqa: BLE001
        pass
    for code in range(1, b.GetNetCount()):
        try:
            rn = conn.GetRatsnestForNet(code)
        except Exception:  # noqa: BLE001
            continue
        if rn is None:
            continue
        for e in rn.GetEdges():
            try:
                sa, ta = e.GetSourceNode(), e.GetTargetNode()
                ua, ub = sa.Parent().m_Uuid.AsString(), ta.Parent().m_Uuid.AsString()
                pa, pb = e.GetSourcePos(), e.GetTargetPos()
            except Exception as ex:  # noqa: BLE001
                notes.append("edge read failed: %r" % (ex,))
                break
            edges[tuple(sorted((ua, ub)))].append(((pa.x, pa.y), (pb.x, pb.y)) if ua <= ub else ((pb.x, pb.y), (pa.x, pa.y)))
    notes.append("ratsnest edges read: %d pairs" % len(edges))
except Exception as ex:  # noqa: BLE001
    notes.append("ratsnest not readable: %r" % (ex,))


def pair_key(u):
    return tuple(sorted(it.get("uuid", "") for it in u.get("items", [])))


saved = collections.Counter(pair_key(u) for u in json.load(open(drc_s, encoding="utf-8")).get("unconnected_items", []))
used_edges = collections.Counter()
rows = []
for idx, u in enumerate(json.load(open(drc_r, encoding="utf-8")).get("unconnected_items", [])):
    uu = [it.get("uuid") for it in u.get("items", [])]
    its = [by_uuid.get(x) for x in uu]
    key = pair_key(u)
    row = {"i": idx, "uuids": uu, "key": list(key), "in_saved_fill": saved[key] > 0}
    if len(its) != 2 or any(x is None for x in its):
        row["error"] = "items not found by uuid"
        rows.append(row)
        continue
    # a uuid the file repeats: KiCad's report (description, position) names whichever item its lookup finds, not
    # necessarily the unconnected one. The unconnected item carries the other item's net: keep the items with that
    # uuid and net (all of them go to the router; the straight candidate takes the one nearest the other item).
    alts = [[it] for it in its]
    for j in (0, 1):
        same = all_by_uuid.get(uu[j], [])
        if len(same) > 1:
            other = its[1 - j] if len(all_by_uuid.get(uu[1 - j], [])) == 1 else None
            cand_j = [x for x in same if other is None or x.GetNetCode() == other.GetNetCode()] or same
            row.setdefault("duplicate_uuid", []).append(
                {"uuid": uu[j], "items_with_it": len(same), "nets": sorted(set(x.GetNetname() for x in same)),
                 "kept": len(cand_j), "report_says": u["items"][j].get("description")})
            if other is not None:
                op = other.GetPosition()
                cand_j.sort(key=lambda x: math.hypot(x.GetPosition().x - op.x, x.GetPosition().y - op.y))
            alts[j] = cand_j
            its[j] = cand_j[0]
    A, B = its
    row["items"] = [describe(A), describe(B)]
    reasons = []
    for d in row["items"]:
        if d.get("net_tie"):
            reasons.append("net-tie footprint (%s)" % d["name"])
        if "x" in d and inside(d["x"], d["y"]) is False:
            reasons.append("%s outside the board outline" % d["name"])
    if A.GetNetCode() != B.GetNetCode():
        reasons.append("the two items carry different nets (%s, %s)" % (A.GetNetname(), B.GetNetname()))
    ka, kb = kind(A), kind(B)
    la, lb = layers_of(A), layers_of(B)
    # end points: KiCad's ratsnest edge for this pair (k-th edge for the k-th repeat of the same item pair)
    ek = tuple(sorted((uu[0], uu[1])))
    el = edges.get(ek, [])
    j = used_edges[ek]
    used_edges[ek] += 1
    if j < len(el):
        p0, p1 = el[j]
        pa, pb = (p0, p1) if uu[0] <= uu[1] else (p1, p0)
        row["ends_from"] = "ratsnest"
    else:
        pa = anchor(A, anchor(B, None)) or (u["items"][0]["pos"]["x"] * 1e6, u["items"][0]["pos"]["y"] * 1e6)
        pb = anchor(B, pa) or (u["items"][1]["pos"]["x"] * 1e6, u["items"][1]["pos"]["y"] * 1e6)
        row["ends_from"] = "item anchors"
    row["ends_mm"] = [[round(pa[0] * 1e-6, 4), round(pa[1] * 1e-6, 4)], [round(pb[0] * 1e-6, 4), round(pb[1] * 1e-6, 4)]]
    row["gap_mm"] = round(math.hypot(pa[0] - pb[0], pa[1] - pb[1]) * 1e-6, 4)
    # layers each end is actually on (a zone end: the layers whose fill holds the point)
    ea = zone_layers_at(A, pa) if ka == "zone" else la
    eb = zone_layers_at(B, pb) if kb == "zone" else lb
    common = [l for l in ea if l in eb]
    w, vd, vdr = netclass_sizes(A if ka != "zone" else B)
    znone = int(getattr(pcbnew, "ZONE_CONNECTION_NONE", 0))
    for d, it in ((row["items"][0], A), (row["items"][1], B)):
        if d["kind"] == "pad" and znone in (d.get("zone_connection"), d.get("fp_zone_connection")) and "zone" in (ka, kb):
            reasons.append("%s has zone connection 'none'" % d["name"])
    vias = [x for x in (A, B) if kind(x) == "via" and x.GetViaType() != pcbnew.VIATYPE_THROUGH]
    if not common and vias:
        v = vias[0]
        reasons.append("via span %s-%s does not reach the other item's layers" % (lname(v.TopLayer()), lname(v.BottomLayer())))
    cand = None
    if A.GetNetCode() == B.GetNetCode():
        net = A.GetNetCode()
        if common:
            lay = next((l for l in common if l in outer), common[0])
            cand = {"parts": [{"kind": "track", "layer": lay, "a": pa, "b": pb}]}
        elif vias:
            v = vias[0]
            vp = (v.GetPosition().x, v.GetPosition().y)
            other_end = pb if v is A else pa
            other_layers = eb if v is A else ea
            parts = [{"kind": "via_to_through", "uuid": v.m_Uuid.AsString()}]
            if vp != other_end and other_layers:
                lay = next((l for l in other_layers if l in outer), other_layers[0])
                parts.append({"kind": "track", "layer": lay, "a": vp, "b": other_end})
            cand = {"parts": parts}
        elif ea and eb:
            lay = next((l for l in eb if l in outer), eb[0])
            parts = [{"kind": "via", "at": pa}]
            if pa != pb:
                parts.append({"kind": "track", "layer": lay, "a": pa, "b": pb})
            cand = {"parts": parts}
        else:
            reasons.append("no copper layer found at the ratsnest end points")
        if cand:
            cand.update({"net": net, "width": w, "dia": vd, "drill": vdr})
    for d in row["items"]:
        if "x" in d:
            k = keepouts_at(d["x"], d["y"], [l for l in cu if lname(l) in d["layers"]])
            if k:
                row.setdefault("keepouts", []).append({d["name"]: k})
    row["reasons"] = reasons
    if ROUTE:
        row["_net"] = A.GetNetCode() if A.GetNetCode() == B.GetNetCode() else None
        row["_items"] = (A, B)
        row["_alts"] = alts
        row["candidate"] = None
        rows.append(row)
        continue
    if cand:
        made = []
        for prt in cand["parts"]:
            if prt["kind"] == "track":
                if tuple(prt["a"]) == tuple(prt["b"]):
                    continue
                t = pcbnew.PCB_TRACK(b)
                t.SetStart(pcbnew.VECTOR2I(int(prt["a"][0]), int(prt["a"][1])))
                t.SetEnd(pcbnew.VECTOR2I(int(prt["b"][0]), int(prt["b"][1])))
                t.SetWidth(cand["width"])
                t.SetLayer(prt["layer"])
                t.SetNetCode(cand["net"])
                b.Add(t)
                made.append({"kind": "track", "uuid": t.m_Uuid.AsString(), "layer": lname(prt["layer"]),
                             "len_mm": round(t.GetLength() * 1e-6, 4)})
            elif prt["kind"] == "via":
                v = pcbnew.PCB_VIA(b)
                v.SetPosition(pcbnew.VECTOR2I(int(prt["at"][0]), int(prt["at"][1])))
                v.SetViaType(pcbnew.VIATYPE_THROUGH)
                v.SetLayerPair(cu[0], cu[-1])
                v.SetDrill(cand["drill"])
                try:
                    v.SetWidth(cand["dia"])
                except TypeError:
                    v.SetWidth(cand["dia"], cu[0])
                v.SetNetCode(cand["net"])
                b.Add(v)
                made.append({"kind": "via", "uuid": v.m_Uuid.AsString()})
            else:  # an existing blind / micro via becomes a through via
                v = by_uuid[prt["uuid"]]
                made.append({"kind": "via_to_through", "uuid": prt["uuid"],
                             "was": "%s-%s type %d" % (lname(v.TopLayer()), lname(v.BottomLayer()), int(v.GetViaType()))})
                v.SetViaType(pcbnew.VIATYPE_THROUGH)
                v.SetLayerPair(cu[0], cu[-1])
        cand = {"parts": made, "net": cand["net"]} if made else None
    row["candidate"] = cand
    rows.append(row)
net_info = {}
if ROUTE:
    import statistics
    import time
    import numpy as np
    sys.path.insert(0, r"D:\fuether\pcb-route\tools")
    import gridroute_k as GR

    bd = GR.Board(b)
    ds = b.GetDesignSettings()
    nets = []
    for r in rows:
        n = r.get("_net")
        if n and n > 0 and n not in nets and not any("outside the board outline" in x or "net-tie" in x
                                                    for x in r.get("reasons", [])):
            nets.append(n)

    def make_parts(parts, net, w, vd, vdr):
        made, pcs = [], []
        for prt in parts:
            if prt["kind"] == "track":
                if tuple(prt["a"]) == tuple(prt["b"]):
                    continue
                t = pcbnew.PCB_TRACK(b)
                t.SetStart(pcbnew.VECTOR2I(int(prt["a"][0]), int(prt["a"][1])))
                t.SetEnd(pcbnew.VECTOR2I(int(prt["b"][0]), int(prt["b"][1])))
                t.SetWidth(int(w))
                t.SetLayer(prt["layer"])
                t.SetNetCode(net)
                b.Add(t)
                made.append({"kind": "track", "uuid": t.m_Uuid.AsString(), "layer": lname(prt["layer"]),
                             "len_mm": round(t.GetLength() * 1e-6, 4)})
                pcs.append({"kind": "track", "item": t, "layers": [prt["layer"]], "bbox": GR.bbox_of(t)})
            else:
                v = pcbnew.PCB_VIA(b)
                v.SetPosition(pcbnew.VECTOR2I(int(prt["at"][0]), int(prt["at"][1])))
                v.SetViaType(pcbnew.VIATYPE_THROUGH)
                v.SetLayerPair(cu[0], cu[-1])
                v.SetDrill(int(vdr))
                try:
                    v.SetWidth(int(vd))
                except TypeError:
                    v.SetWidth(int(vd), cu[0])
                v.SetNetCode(net)
                b.Add(v)
                made.append({"kind": "via", "uuid": v.m_Uuid.AsString(), "at_mm": [round(prt["at"][0] * 1e-6, 4),
                                                                                    round(prt["at"][1] * 1e-6, 4)]})
                pcs.append({"kind": "via", "item": v, "layers": list(cu), "bbox": GR.bbox_of(v)})
        return made, pcs

    for net in nets:
        t0 = time.time()
        pieces, cid = bd.clusters(net)
        cl = collections.defaultdict(list)
        for k, c in enumerate(cid):
            cl[c].append(k)
        # zone islands with no pad, track or via are isolated copper (KiCad's isolated_copper warning), not
        # part of the ratsnest
        iso = [c for c, ks in cl.items() if all(pieces[k]["kind"] == "island" for k in ks)]
        for c in iso:
            del cl[c]
        rws = [r for r in rows if r.get("_net") == net]
        info = {"net": b.FindNet(net).GetNetname() if b.FindNet(net) else str(net), "clusters": len(cl),
                "isolated_islands": len(iso), "kicad_unconnected": len(rws), "cluster_check": len(cl) - 1 == len(rws),
                "connections": []}
        # sizes: the human's own tracks / vias of this net, else its net class
        hw = [t.GetWidth() for t in bd.tracks if t.GetNetCode() == net and t.GetClass() == "PCB_TRACK"]
        hv = [(t.GetWidth(cu[0]), t.GetDrillValue()) for t in bd.tracks if t.GetNetCode() == net and t.GetClass() == "PCB_VIA"
              and t.GetViaType() == pcbnew.VIATYPE_THROUGH]
        item0 = pieces[0]["item"] if pieces else None
        try:
            nc = item0.GetEffectiveNetClass()
            ncw, ncd, ncr = int(nc.GetTrackWidth()), int(nc.GetViaDiameter()), int(nc.GetViaDrill())
        except Exception:  # noqa: BLE001
            ncw, ncd, ncr = int(ds.GetCurrentTrackWidth()), int(ds.GetCurrentViaSize()), int(ds.GetCurrentViaDrill())
        # "can it be routed at all": the narrowest width the human uses on this net (else on the board), not
        # below the board minimum; KiCad's DRC then checks it against the width rules
        all_w = [t.GetWidth() for t in bd.tracks if t.GetClass() == "PCB_TRACK"]
        w = min(hw) if hw else (min(all_w) if all_w else ncw)
        w = max(int(w), int(ds.m_TrackMinWidth))
        all_v = [(t.GetWidth(cu[0]), t.GetDrillValue()) for t in bd.tracks if t.GetClass() == "PCB_VIA"
                 and t.GetViaType() == pcbnew.VIATYPE_THROUGH]
        vd, vdr = (max(hv, key=hv.count) if hv else (min(all_v) if all_v else (ncd, ncr)))
        try:  # not below the board's via minima (drill, diameter, annular ring)
            vdr = max(int(vdr), int(ds.m_MinThroughDrill))
            vd = max(int(vd), int(ds.m_ViasMinSize), vdr + 2 * int(ds.m_ViasMinAnnularWidth))
        except Exception:  # noqa: BLE001
            pass
        clr = max([item0.GetOwnClearance(l) for l in cu] if item0 is not None else [int(ds.m_MinClearance)])
        info.update({"width": w, "via": [vd, vdr], "clearance": clr})
        # KiCad decides which connections are missing: each unconnected pair (A, B) is routed between A's cluster
        # and B's cluster in this model (a zone item: the clusters of its islands; the nearest such pair).
        # Clusters merge as routes are added, so a later pair of the same net can use earlier routes.
        uu = {}
        for k, P in enumerate(pieces):
            uu.setdefault(ident(P["item"]), set()).add(cid[k])
        par = {c: c for c in cl}
        members = {c: list(ks) for c, ks in cl.items()}

        def root(c):
            while par[c] != c:
                c = par[c]
            return c

        def bbox_gap(ca, cb):
            A_ = np.array([pieces[k]["bbox"] for k in members[ca]], dtype=float)
            B_ = np.array([pieces[k]["bbox"] for k in members[cb]], dtype=float)
            a0, a1 = A_[:, :2].min(axis=0), A_[:, 2:].max(axis=0)
            b0, b1 = B_[:, :2].min(axis=0), B_[:, 2:].max(axis=0)
            return float(np.hypot(max(0, b0[0] - a1[0], a0[0] - b1[0]), max(0, b0[1] - a1[1], a0[1] - b1[1])))

        for r in rws:
            alA, alB = r["_alts"]
            CA = set(root(c) for x in alA for c in uu.get(ident(x), set()) if c in par)
            CB = set(root(c) for x in alB for c in uu.get(ident(x), set()) if c in par)
            combos = [(ca, cb) for ca in CA for cb in CB if ca != cb]
            rec = {"pair": r["i"], "clusters_a": len(CA), "clusters_b": len(CB), "routed": False, "parts": []}
            if not combos:
                rec["note"] = ("model: %s" % ("no cluster for an item" if not CA or not CB else
                                              "both items in one cluster (this model joins what KiCad does not)"))
            else:
                combos.sort(key=lambda t: bbox_gap(*t))
                ca, cb = combos[0]
                rec["cluster_kinds"] = dict(collections.Counter(pieces[k]["kind"] for k in members[ca]))
                ww = w
                try:
                    parts, note = GR.route(bd, net, pieces, members[ca], members[cb], w, vd, vdr, clr)
                    wmin = int(ds.m_TrackMinWidth)
                    if not parts and "enclosed:" not in note and 0 < wmin < w:  # again at the board's minimum width
                        ww = wmin
                        parts, note2 = GR.route(bd, net, pieces, members[ca], members[cb], ww, vd, vdr, clr)
                        note += "; at the board minimum width %.4f mm: %s" % (ww / 1e6, note2)
                except Exception as ex:  # noqa: BLE001
                    parts, note = None, "router error: %r" % (ex,)
                rec["note"] = note
                if parts:
                    made, pcs = make_parts(parts, net, ww, vd, vdr)
                    base = len(pieces)
                    pieces.extend(pcs)
                    members[cb] += members[ca] + list(range(base, base + len(pcs)))
                    par[ca] = cb
                    bd.refresh()
                    rec.update(routed=bool(made), parts=made)
            info["connections"].append(rec)
            r["candidate"] = ({"parts": rec["parts"], "net": net, "group": r["i"], "route_note": rec.get("note")}
                              if rec["parts"] else None)
            if not rec["parts"]:
                r.setdefault("reasons", []).append("router: " + rec.get("note", ""))
        info["s"] = round(time.time() - t0, 1)
        net_info[info["net"]] = info
for r in rows:
    r.pop("_items", None)
    r.pop("_alts", None)
    r.pop("_net", None)
ok, _ = kboard.refill(b)
pcbnew.SaveBoard(cand_path, b)
json.dump({"rows": rows, "refill_ok": bool(ok), "notes": notes, "route": ROUTE, "nets": net_info},
          open(out_path, "w", encoding="utf-8"), indent=1, default=str)
print("ok", len(rows), "pairs", sum(1 for r in rows if r.get("candidate")), "candidates;", "; ".join(notes))
