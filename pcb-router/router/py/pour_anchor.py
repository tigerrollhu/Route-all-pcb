"""PCBR_POUR_ANCHOR (director 11-25): S6's step after the snap. A through via of the zone's own net goes into a dead
zone piece (KiCad's isolated_copper) where live copper of that net lies under the piece on another layer: KiCad then
counts the piece as connected. Nothing else changes: no zone, keepout or rule is touched.

  KiCad python:  python pour_anchor.py --kicad-plan <out.kicad_pcb> <drc.json> <board.pcbr> <routes> <plan.json>
                                       [--deadline-s S]
                 (pipeline._pour_anchor starts it as the KiCad step "anchor_plan" through kicad_step.run)
  router side:   apply_vias_routes(routes text, vias) -> the edited routes text; pairs_added(board, text, vias)
                 (pipeline._pour_anchor; no numpy, no KiCad)

Dead pieces. The plan loads our own signed out.kicad_pcb (never the original board) and refills every zone with
ZONE_FILLER, as the sign-off does: the fill sets KiCad's own island flags (ZONE::IsIsland), which a loaded board does
not carry. drc.json's isolated_copper items name their zone by uuid, and a zone is acted on only when DRC names it.
Its dead pieces are:
  - "kicad_flag": the fill outlines KiCad flags as islands, when their count equals DRC's count for that zone;
  - "geometry", otherwise: the outlines that no pad-holding cluster of the net holds. The clusters are s6_local's
    island-aware ones (KiCad's connectivity and fill containment). KiCad calls an island isolated when its
    connectivity cluster has no pad (FindIsolatedCopperIslands reads CN_CLUSTER::IsOrphaned). This path is used only
    when its count equals DRC's;
  - otherwise the zone is skipped ("count mismatch").
Live copper of the net: on the kicad_flag path, the net's fill outlines KiCad does not flag; on the geometry path, the
fills and tracks of the net's pad-holding clusters.

Spots. Pieces go largest first. A piece's via is the net's VIARULE padstack on the through span (region 0, as
STITCH's). It is placed on s6_local's grid at a node where:
  - the via is legal (s6_local Job.via_free): the land keeps the clearance and the hole keeps the hole clearance from
    other-net copper on every layer; the hole keeps the hole-to-hole distance from every hole, own net included; the
    land overlaps no own-net SMD pad; the node is outside no-via rule areas and inside the outline by the edge
    clearance;
  - the via's centre lies inside the piece by half the zone's minimum width (s6_local's via contact rule);
  - the centre lies inside live copper of the net on another layer, by the same rule;
  - the via's knockout splits no other net's pour (s6_local split_test). A refused node is blocked and the next one
    is tried, at most s6_local.NOSPLIT_TRIES times.
The node picked is the most interior node of the allowed set: repeated 4-neighbour erosion, then the node nearest the
last set's centroid, with ties broken by row and then column, so the pick is deterministic. The net's vcap counts the
vias it has in the routes plus the plan's own. A placed via is an obstacle and a knockout for the later pieces. At most
ANCHOR_MAX_VIAS vias are planned.

Output: <plan.json> is deterministic (no timing; the seconds go to <plan>_t.json). It holds the vias (net id, span,
centre, padstack, and the piece's zone / layer / area), a record of what was found per zone and per piece, and the
counts.
"""
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))   # kquiet (as signoff.py / s6_local.py)
for _p in (HARNESS, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

ISO = "isolated_copper"
ANCHOR_MAX_VIAS = 32       # vias one plan may place
EPS_PAIR_NM = 500          # the pairs counter's co-location distance (KiCad's DRC epsilon, 0.0005 mm)


# ---------------------------------------------------------------- counts (router side)
def iso_count(row):
    """KiCad's isolated_copper items of a sign-off, any severity (drc_by_type keys '<severity>:isolated_copper')"""
    t = row.get("drc_by_type")
    if not isinstance(t, dict):
        return 0
    return sum(int(v or 0) for k, v in t.items() if k.split(":")[-1] == ISO)


def drc_iso_zones(drc_json):
    """drc.json's isolated_copper violations (any severity) per zone uuid (the violation's first item)"""
    with open(drc_json, encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for v in d.get("violations") or []:
        if v.get("type") != ISO:
            continue
        its = v.get("items") or []
        u = its[0].get("uuid") if its else None
        if u:
            out[u] = out.get(u, 0) + 1
    return out


# ---------------------------------------------------------------- the routes edit (router side, no KiCad)
def apply_vias_routes(text, vias):
    """text: a routes file; vias: plan vias ({net, sid, x, y, dia, drill}). The V records go after the file's last
    copper record (flag '-'; the existing T / V indices, ARC and VFLASH references unchanged) and STAT
    pouranchor_vias <n> before END (appended when the file has no END). -> the new text"""
    lines = text.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    last = -1
    for n, line in enumerate(lines):
        t = line.split()
        if t and t[0] in ("T", "V", "VFLASH", "ARC", "PCBR-ROUTES", "SOURCE", "STAGE"):
            last = n
    new = ["V %d %d %d %d %d %d -" % (int(v["net"]), int(v["sid"]), int(v["x"]), int(v["y"]), int(v["dia"]), int(v["drill"]))
           for v in vias]
    out = lines[:last + 1] + new + lines[last + 1:]
    stat = ["STAT pouranchor_vias %d" % len(vias)]
    end = max((i for i, ln in enumerate(out) if ln.strip() == "END"), default=None)
    if end is None:
        out = out + stat
    else:
        out = out[:end] + stat + out[end:]
    return "\n".join(out) + "\n"


def pairs_added(board, text, vias, eps=EPS_PAIR_NM):
    """co-located hole pairs the vias would add (the ladder's pairs counter: centres closer than eps): a new via within
    eps of a via of the routes, of a round hole of the board (HOLE records: every drilled pad) or of an earlier new via"""
    pts = []
    for line in text.split("\n"):
        t = line.split()
        if t and t[0] == "V" and len(t) >= 5:
            pts.append((int(t[3]), int(t[4])))
    for h in board.get("holes") or []:
        s = h.get("shape")
        if s and s[0] == "C":
            pts.append((int(s[1]), int(s[2])))
    n = 0
    for v in vias:
        x, y = int(v["x"]), int(v["y"])
        if any(math.hypot(x - a, y - b) < eps for a, b in pts):
            n += 1
        pts.append((x, y))
    return n


# ---------------------------------------------------------------- spot finding (numpy; KiCad python or a test scene)
def interior_pick(ok):
    """the most interior True node of a bool grid: 4-neighbour erosion (the grid border outside) until the next one
    would be empty; of what is left, the node nearest its centroid, ties by row then column -> (j, i) or None"""
    import numpy as np
    m = np.asarray(ok, dtype=bool).copy()
    if not m.any():
        return None
    while True:
        e = m.copy()
        e[1:, :] &= m[:-1, :]
        e[:-1, :] &= m[1:, :]
        e[:, 1:] &= m[:, :-1]
        e[:, :-1] &= m[:, 1:]
        e[0, :] = False
        e[-1, :] = False
        e[:, 0] = False
        e[:, -1] = False
        if not e.any():
            break
        m = e
    js, is_ = np.nonzero(m)
    cj, ci = float(js.mean()), float(is_.mean())
    best = min(range(len(js)), key=lambda n: (round((float(js[n]) - cj) ** 2 + (float(is_[n]) - ci) ** 2, 6), int(js[n]), int(is_[n])))
    return int(js[best]), int(is_[best])


def piece_area(sc, i):
    """a fill outline's area (nm^2): KiCad's own for a pcbnew scene, else the shoelace sum of its rings"""
    objs = getattr(sc, "objs", None)
    if objs is not None and i < len(objs) and objs[i] is not None and hasattr(objs[i], "Area"):
        try:
            return float(objs[i].Area())
        except Exception:  # noqa: BLE001
            pass
    it = sc.items[i]
    E = sc.edges(i, it.zl, None)
    if not len(E):
        return 0.0
    return abs(float((E[:, 0] * E[:, 3] - E[:, 2] * E[:, 1]).sum())) / 2.0


def _bb_meet(a, b):
    return a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]


def solve_piece(ctx, i, code, live):
    """one dead piece (scene item i of net code): the via, or None, and the piece's record"""
    import s6_local as L6
    sc, R = ctx.scene, ctx.rules
    it = sc.items[i]
    name = sc.net_name(code)
    rec = {"zone": it.uuid, "layer": R.layers[it.zl]["name"] if it.zl is not None and it.zl < R.n else None,
           "net": name, "area_mm2": round(piece_area(sc, i) / 1e12, 4), "bbox_mm": [round(v / 1e6, 3) for v in it.bb]}

    def refuse(why, **kw):
        rec.update(result="refused", why=why, **kw)
        return None, rec
    nid = R.byname.get(name)
    if nid is None:
        return refuse("net not in board.pcbr")
    vr = R.via(nid)
    if vr is None:
        return refuse("no via rule")
    cap = R.vcap(nid)
    if cap >= 0 and ctx.via_count.get(nid, 0) >= cap:
        return refuse("vcap")
    edge = {"code": code, "cls": [[i]], "ci": 0, "cj": 0, "pa": (it.bb[0], it.bb[1]), "pb": (it.bb[2], it.bb[3])}
    job = L6.Job(ctx, edge)
    g = job.grid
    rec["grid_um"] = g.g // 1000
    inp = job.via_contact([i], it.zl)
    rec["nodes"] = int(inp.sum())
    if not inp.any():
        return refuse("no node inside the piece by half its minimum width")
    lv = g.zeros()
    near_live = [j for j in live if _bb_meet(sc.items[j].bb, g.box)]
    for L in range(R.n):
        if L != it.zl:
            lv |= job.via_contact(near_live, L)
    if not (inp & lv).any():
        return refuse("no live copper of the net under the piece")
    leg = inp & job.via_free()
    rec["legal"] = int(leg.sum())
    ok = leg & lv
    rec["over_live"] = int(ok.sum())
    if not leg.any():
        return refuse("no legal via node in the piece")
    if not ok.any():
        return refuse("no legal via node over live copper")
    blocked = g.zeros()
    tries = 0
    while True:
        pick = interior_pick(ok & ~blocked)
        if pick is None:
            return refuse("no-split", tries=tries)
        j, k = pick
        x, y = g.xy(j, k)
        x, y = int(x), int(y)
        sp = job.split({"tracks": [], "vias": [(x, y)]})
        if not sp:
            break
        tries += 1
        rec["cut"] = sp[2]
        if tries >= L6.NOSPLIT_TRIES:
            return refuse("no-split", tries=tries)
        blocked |= L6.within(g, ("disk", x, y, 0.0), vr["D"] / 2.0 + g.g, "near")
    via = {"net": nid, "sid": R.through, "x": x, "y": y, "dia": vr["D"], "drill": vr["d"], "zone": it.uuid,
           "layer": rec["layer"], "area_mm2": rec["area_mm2"]}
    ctx.knocks.append((code, ("via", None, (x, y), None, vr["D"] / 2.0, vr["clr"], vr["d"] / 2.0)))
    r = vr["D"] / 2.0
    sc.add(L6.It(kind="via", code=code, layers=list(range(R.n)), x=x, y=y, r=r, bb=(x - r, y - r, x + r, y + r),
                 clr=vr["clr"], hole=(x, y, vr["d"] / 2.0), uuid=None, ref="anchor", new=True))
    ctx.via_count[nid] = ctx.via_count.get(nid, 0) + 1
    rec.update(result="anchored", x=x, y=y, tries=tries)
    return via, rec


def plan_on_scene(scene, rules, drc_zones, via_count, flag_of=None, deadline_s=None, t0=None):
    """the plan on a scene (module docstring) -> result dict (deterministic). flag_of(item) -> KiCad's island flag of a
    fill outline (None: no flags, the geometry path only)"""
    import s6_local as L6
    t0 = t0 or time.time()
    L6.DEADLINE[0] = None if deadline_s is None else t0 + deadline_s
    try:
        return _plan(scene, rules, drc_zones, via_count, flag_of, L6)
    finally:
        L6.DEADLINE[0] = None


def _plan(scene, rules, drc_zones, via_count, flag_of, L6):
    ctx = L6.Ctx(scene, rules, via_count)
    zones, pieces, wall_bound = [], [], False
    clus = {}

    def pad_clusters(code):
        if code not in clus:
            cls, _orph = scene.clusters(code)
            clus[code] = [m for m in cls if any(scene.items[j].kind == "pad" for j in m)]
        return clus[code]

    net_islands = {}
    for i, it in enumerate(scene.items):
        if it.kind == "island":
            net_islands.setdefault(it.code, []).append(i)
    live_of = {}
    try:
        for uuid in sorted(drc_zones):
            L6.check_deadline()
            zr = {"zone": uuid, "drc": int(drc_zones[uuid])}
            zones.append(zr)
            idxs = list(scene.zone_ids.get(uuid) or [])
            zr["outlines"] = len(idxs)
            if not idxs:
                zr["why"] = "zone not on the board"
                continue
            code = scene.items[idxs[0]].code
            zr["net"] = scene.net_name(code)
            flags = None
            if flag_of is not None:
                try:
                    flags = [i for i in idxs if flag_of(i)]
                except Exception as e:  # noqa: BLE001  (an API without the flag: the geometry path)
                    zr["flag_error"] = ("%s: %s" % (type(e).__name__, e))[:200]
            zr["flagged"] = None if flags is None else len(flags)
            dead = src = None
            if flags is not None and len(flags) == zr["drc"]:
                dead, src = flags, "kicad_flag"
            else:
                live_set = set(j for m in pad_clusters(code) for j in m)
                geo = [i for i in idxs if i not in live_set]
                zr["geometry"] = len(geo)
                if len(geo) == zr["drc"]:
                    dead, src = geo, "geometry"
            if dead is None:
                zr["why"] = "count mismatch"
                continue
            zr["source"] = src
            if (code, src) not in live_of:
                if src == "kicad_flag":
                    live_of[(code, src)] = [j for j in net_islands.get(code, []) if not flag_of(j)]
                else:
                    live_of[(code, src)] = sorted(set(j for m in pad_clusters(code) for j in m
                                                      if scene.items[j].kind in ("island", "track")))
            for i in dead:
                pieces.append((uuid, code, i, src))
    except L6.Deadline:
        wall_bound = True
    areas = {i: piece_area(scene, i) for _u, _c, i, _s in pieces}
    pieces.sort(key=lambda t: (-round(areas[t[2]]), t[0], t[2]))
    recs, vias = [], []
    for n, (uuid, code, i, src) in enumerate(pieces):
        if wall_bound:
            recs.append({"zone": uuid, "net": scene.net_name(code), "area_mm2": round(areas[i] / 1e12, 4),
                         "result": "refused", "why": "wall-bound"})
            continue
        if len(vias) >= ANCHOR_MAX_VIAS:
            recs.append({"zone": uuid, "net": scene.net_name(code), "area_mm2": round(areas[i] / 1e12, 4),
                         "result": "refused", "why": "via cap"})
            continue
        try:
            via, rec = solve_piece(ctx, i, code, live_of[(code, src)])
        except L6.Deadline:
            wall_bound = True
            recs.append({"zone": uuid, "net": scene.net_name(code), "area_mm2": round(areas[i] / 1e12, 4),
                         "result": "refused", "why": "wall-bound"})
            continue
        except Exception as e:  # noqa: BLE001  (one piece's failure is that piece's record)
            via, rec = None, {"zone": uuid, "net": scene.net_name(code), "area_mm2": round(areas[i] / 1e12, 4),
                              "result": "refused", "why": "error", "error": ("%s: %s" % (type(e).__name__, e))[:200]}
        rec["source"] = src
        recs.append(rec)
        if via is not None:
            via["piece"] = len(recs) - 1
            vias.append(via)
    refused = {}
    for r in recs:
        if r.get("result") == "refused":
            refused[r["why"]] = refused.get(r["why"], 0) + 1
    return {"version": 1, "zones": zones, "pieces": len(pieces), "spots_tried": sum(int(r.get("nodes") or 0) for r in recs),
            "vias": vias, "items": recs, "refused": dict(sorted(refused.items())), "wall_bound": wall_bound}


# ---------------------------------------------------------------- the plan (KiCad python only)
def kicad_plan(pcb, drc_json, board_file, routes_path, deadline_s=None):
    """-> (plan result, timings) for our own signed board (module docstring)"""
    import pcbr_io
    import s6_local as L6
    t0 = time.time()
    rules = L6.Rules(pcbr_io.read_board(board_file))
    dz = drc_iso_zones(drc_json)
    tim = {}
    if not dz:
        tim["total_s"] = round(time.time() - t0, 2)
        return {"version": 1, "zones": [], "pieces": 0, "spots_tried": 0, "vias": [], "items": [], "refused": {},
                "wall_bound": False, "why": "no isolated_copper in drc.json"}, tim
    try:
        import kquiet  # noqa: F401  (must precede pcbnew; absent on a layout without the harness)
    except ImportError:
        pass
    import pcbnew
    b = pcbnew.LoadBoard(pcb)
    tim["load_s"] = round(time.time() - t0, 2)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())   # the sign-off's refill: it sets KiCad's island flags
    tim["fill_s"] = round(time.time() - t0 - tim["load_s"], 2)
    real = pcbnew.LoadBoard
    pcbnew.LoadBoard = lambda _path: b      # s6_local.KScene on the refilled board (its own loader reads the path)
    try:
        scene = L6.KScene(pcb, rules)
    finally:
        pcbnew.LoadBoard = real

    def flag_of(i):
        z, Lk, k = scene.items[i].ext
        return bool(z.IsIsland(Lk, k))
    res = plan_on_scene(scene, rules, dz, L6.routes_via_count(routes_path), flag_of, deadline_s, t0)
    tim["total_s"] = round(time.time() - t0, 2)
    return res, tim


def main(argv):
    if len(argv) >= 7 and argv[1] == "--kicad-plan":
        dl = float(argv[argv.index("--deadline-s") + 1]) if "--deadline-s" in argv else None
        res, tim = kicad_plan(argv[2], argv[3], argv[4], argv[5], dl)
        out = argv[6]
        with open(os.path.splitext(out)[0] + "_t.json", "w", encoding="utf-8") as f:
            json.dump(tim, f)
        tmp = out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, sort_keys=True)
        os.replace(tmp, out)
        print("RESULT anchor_plan zones=%d pieces=%d vias=%d wall_bound=%d s=%.1f" % (
            len(res["zones"]), res["pieces"], len(res["vias"]), int(res["wall_bound"]), tim.get("total_s", 0.0)))
        return 0
    sys.stderr.write("usage: pour_anchor.py --kicad-plan <out.kicad_pcb> <drc.json> <board.pcbr> <routes> <plan.json> "
                     "[--deadline-s S]\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
