"""A17 measurement (data only, never a router input): how much of a formerly-plane layer our escape copper cuts
inside each array box, against the human's copper.

Formerly-plane layers: ingest_report.json layer_role_changes (S0 made a P layer role S). Per array (find_arrays) and
such layer, the plane area is the union of that layer's zone outlines clipped to the array box (board_box). A copper
item cuts the plane of every zone net but its own: a track by width / 2 + c around its centre line, a via whose span
covers the layer by dia / 2 + c around its centre, with c = the board's min clearance for both sides (a zone's own
clearance can be 2 mm, H05 In6 / In9, and would cut the whole box for both; it is reported as zone_clr_um). Pads
are left out (the same for both). Reported for the human's copper (human.routes,
every track and via in the box) and ours (an escape.routes): the largest connected uncut region and the total
uncut area, each as a fraction of the plane area.

usage: plane_cut.py <boards dir> <runs dir with <Hxx>/escape.routes> <out.json> [Hxx,Hxx,...]"""
import json
import os
import shutil
import sys
import tempfile
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbr_io  # noqa: E402
import plan_escape as pe  # noqa: E402
from shapely.geometry import LineString, Point, Polygon, box  # noqa: E402
from shapely.ops import unary_union  # noqa: E402


def zone_areas(b, layer, bx):
    """{net: plane area of the net's zones on layer, clipped to bx}, clearance of those zones"""
    by_net, clr = defaultdict(list), 0
    for z in b["zones"]:
        if layer not in z["layers"] or z["net"] <= 0:
            continue
        clr = max(clr, z["clr"])
        for poly in z["outline"]:
            g = Polygon(poly[0], poly[1:])
            if not g.is_valid:
                g = g.buffer(0)
            g = g.intersection(bx)
            if not g.is_empty:
                by_net[z["net"]].append(g)
    return {n: unary_union(gs) for n, gs in by_net.items()}, clr


def cut_items(b, routes, layer, bx, c):
    """[(net, cut geometry)] of the tracks on layer and the vias through it that reach into bx"""
    x0, y0, x1, y1 = bx.bounds
    m = 2_000_000
    out = []
    for t in routes["tracks"]:
        if t["layer"] != layer or t["a"] == t["b"]:
            continue
        (ax, ay), (bx_, by_) = t["a"], t["b"]
        if max(ax, bx_) < x0 - m or min(ax, bx_) > x1 + m or max(ay, by_) < y0 - m or min(ay, by_) > y1 + m:
            continue
        out.append((t["net"], LineString([t["a"], t["b"]]).buffer(t["width"] / 2.0 + c, 8)))
    for v in routes["vias"]:
        sp = b["spans"][v["sid"]]
        if not sp["top"] <= layer <= sp["bot"]:
            continue
        if not (x0 - m <= v["x"] <= x1 + m and y0 - m <= v["y"] <= y1 + m):
            continue
        out.append((v["net"], Point(v["x"], v["y"]).buffer(v["dia"] / 2.0 + c, 8)))
    return out


def uncut(planes, items):
    """(largest uncut region, total uncut) as fractions of the plane area"""
    area = sum(g.area for g in planes.values())
    if area <= 0:
        return None, None
    left = []
    for n, g in planes.items():
        cuts = [geom for (net, geom) in items if net != n and geom.intersects(g)]
        left.append(g.difference(unary_union(cuts)) if cuts else g)
    u = unary_union(left)
    parts = list(u.geoms) if hasattr(u, "geoms") else [u]
    return max((p.area for p in parts), default=0.0) / area, u.area / area


def main():
    boards_dir, runs_dir, out_json = sys.argv[1], sys.argv[2], sys.argv[3]
    want = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else None
    rows = []
    for d in sorted(os.listdir(boards_dir)):
        h = d[:3]
        if want and h not in want:
            continue
        ir = os.path.join(boards_dir, d, "ingest_report.json")
        ours_p = os.path.join(runs_dir, h, "escape.routes")
        if not os.path.exists(ir) or not os.path.exists(ours_p):
            continue
        rc = {c["layer"]: c["name"] for c in json.load(open(ir, encoding="utf-8")).get("layer_role_changes", [])}
        if not rc:
            continue
        cache = tempfile.mkdtemp(prefix="plane_cut_")
        try:
            B = pe.BoardData(os.path.join(boards_dir, d), cache, human=True)
            ours = pcbr_io.read_routes(ours_p)
            b = B.b
            cmin = int(b["rules"].get("min_clearance", 0) or 0)
            for aid, a in enumerate(pe.find_arrays(b)):
                ctx = pe.Ctx(B, a)
                bx = box(*ctx.board_box())
                for l, name in sorted(rc.items()):
                    planes, zclr = zone_areas(b, l, bx)
                    if not planes:
                        continue
                    c = cmin
                    hi, oi = cut_items(b, B.r, l, bx, c), cut_items(b, ours, l, bx, c)
                    hl, ht = uncut(planes, hi)
                    ol, ot = uncut(planes, oi)
                    row = {"board": h, "array": ctx.fp["ref"], "aid": aid, "layer": l, "name": name,
                           "plane_mm2": round(sum(g.area for g in planes.values()) / 1e12, 2), "clr_um": c / 1000.0,
                           "zone_clr_um": zclr / 1000.0,
                           "human_largest": round(hl, 4), "human_uncut": round(ht, 4),
                           "ours_largest": round(ol, 4), "ours_uncut": round(ot, 4)}
                    rows.append(row)
                    print("%s %-12s %-14s plane %8.2f mm2 | human largest %.3f uncut %.3f | ours largest %.3f "
                          "uncut %.3f" % (h, row["array"], name, row["plane_mm2"], hl, ht, ol, ot), flush=True)
        finally:
            shutil.rmtree(cache, ignore_errors=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)


if __name__ == "__main__":
    main()
