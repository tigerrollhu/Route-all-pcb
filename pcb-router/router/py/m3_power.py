"""M3 power-only run (ARCH §5.2 M3) over a board set: plan_planes.py (P-MILP + maze for misses, `pcbr check`)
then signoff.py --power (apply on the bare board, judge_hard refill + DRC, zone-net pad clusters).
Owner: D.

  venv python m3_power.py [--boards H24,H22,...] [--jobs 3] [--pcbr pcbr.exe] [--out results\\M3] [--skip-plan]

One process per board (plan, then sign-off); KiCad steps are serialised by pipeline.kicad_lock.
Writes <out>\\rows.jsonl and <out>\\TABLE.md; per-board files in runs\\pcbr_m3\\<Hnn>\\.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plat  # noqa: E402

PY = sys.executable
ING = plat.data("runs", "pcbr_ht", "boards")
RUN = plat.data("runs", "pcbr_m3")
HT10 = ["H24", "H22", "H21", "H20", "H18", "H13", "H15", "H07", "H02", "H01"]
import codecopy  # noqa: E402  (a run executes from a frozen copy of the code, py\codecopy.py)

OUT = os.path.join(codecopy.src_root(HERE), "results", "M3")
DISK_MIN_GB = float(os.environ.get("PCBR_DISK_MIN_GB", "5"))  # coordinator 11-14: no PC write > 200 MB under 5 GB free


def disk_free_gb(path):
    import shutil
    return shutil.disk_usage(path).free / 1e9


def disk_ok(path):
    return disk_free_gb(path) >= DISK_MIN_GB


def slug_dir(h):
    for d in os.listdir(ING):
        if d.startswith(h + "_"):
            return d
    raise SystemExit("no ingest dir for " + h)


def table(rows, path):
    def f(x, nd=2):
        return "-" if x is None else (("%." + str(nd) + "f") % x if isinstance(x, float) else str(x))
    L = ["| board | zone pads outside arrays | unconnected outside: ours / human | in array bbox: ours / human | "
         "plane vias outside: ours / human (A) = ratio (vs B) | zone track mm: ours / human = ratio | DRC excess | "
         "starved thermal ours / human | time s (fill + plan + refill + DRC) | pass 1-5 |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "error" in r:
            L.append("| %s | error: %s |||||||||" % (r["board"], r["error"][:120]))
            continue
        t = r["times_s"]
        ex = ", ".join("%s %d" % kv for kv in sorted(r["excess_by_type"].items())) or "0"
        flags = "".join("Y" if r[k] else "n" for k in ("t1_connected", "t2_vias", "t3_track", "t4_drc", "t5_time"))
        L.append("| %s | %d | %d / %d | %d / %d | %d / %d = %s (%s) | %s / %s = %s | %s | %d / %d | %s (%s + %s + %s + %s) | %s |" % (
            r["board"], r["zone_pads_outside"], r["unconnected_outside"], r["human_unconnected_outside"],
            r["unconnected_inside_bbox"], r["human_unconnected_inside_bbox"],
            r["vias_outside"], r["human_vias_A"], f(r["ratio_vias_A"]), f(r["ratio_vias_B"]),
            f(r["track_mm"], 0), f(r["human_track_mm"], 0), f(r["ratio_track"]), ex,
            r["starved_thermal"][0], r["starved_thermal"][1], f(r["time_m3_s"], 0), f(t["bare_fill"], 0), f(t["plan"], 0),
            f(t["judge_detail"]["kicad_side"].get("refill_save_s"), 0), f(t["judge_detail"]["drc_s"], 0), flags))
    with open(path, "w", encoding="utf-8") as fo:
        fo.write("\n".join(L) + "\n")


S3_GUARD = os.environ.get("PCBR_M3_S3_GUARD", "1") != "0"   # on by default since M3 run 20 (run 15: H02 18 -> 10)


def s3_guard(board_p, pre_p, fin_p, only_p):
    """Plane-split guard on the residual S3 copper: S3 does not see the zone fills, so a residual net's track can cut
    another zone net's fill in two (run 14, H02: a +1V8 track 14.6 mm across the +1V0 L9 fill, 9 +1V0 pads off).
    Per zone net Z reached by S3's copper of other nets: on each of Z's layers the bare fill minus the knockouts of
    the pre copper (planes.routes) of other nets, min-width pruned; then the number of groups of Z's pads over all
    layers (union-find over pads, Z's pre tracks and vias and the fill pieces; a via or THT pad joins its layers);
    then the same with one S3 net's copper added on the layers it reaches. A net whose copper raises that count
    loses all its S3 copper (its pads stay as the planner left them) when the pads it cuts off the largest groups,
    summed over the Z it splits, exceed the pads its residual connections join. Knockout radius: copper + max(zone
    clearance, the class's track clearance on L). Differential, so the approximations (no hole clearance, no
    THERMAL records) cut the same way in both counts."""
    import collections
    import shapely
    from shapely.geometry import LineString, Point
    sys.path.insert(0, HERE)
    import pcbr_io
    from plan_planes import core_of, ring_poly
    t0 = time.time()
    b = pcbr_io.read_board(board_p)
    pre, fin = pcbr_io.read_routes(pre_p), pcbr_io.read_routes(fin_p)
    kt = lambda t: (t["layer"], t["net"], tuple(t["a"]), tuple(t["b"]), t["width"])
    kv = lambda v: (v["sid"], v["net"], v["x"], v["y"], v["dia"])
    old_t, old_v = collections.Counter(kt(t) for t in pre["tracks"]), collections.Counter(kv(v) for v in pre["vias"])
    new_ti, new_vi = [], []
    for j, t in enumerate(fin["tracks"]):
        if old_t[kt(t)] > 0:
            old_t[kt(t)] -= 1
        else:
            new_ti.append(j)
    for j, v in enumerate(fin["vias"]):
        if old_v[kv(v)] > 0:
            old_v[kv(v)] -= 1
        else:
            new_vi.append(j)
    new_t, new_v = set(new_ti), set(new_vi)
    spans, nets = b["spans"], b["nets"]
    tclr = {}
    for tr in b["trackrules"]:
        if tr["rid"] == 0:
            for L in tr["layers"]:
                tclr[(tr["cls"], L)] = max(tclr.get((tr["cls"], L), 0), tr["clr"])
    fills, zpar = collections.defaultdict(list), {}
    for z in b["zones"]:
        if z["net"] <= 0:
            continue
        for (L, poly) in z["fills"]:
            g = ring_poly(poly)
            if g is not None and not g.is_empty:
                fills[(z["net"], L)].append(g)
        for L in z["layers"]:
            c0, w0 = zpar.get((z["net"], L), (0, 0))
            zpar[(z["net"], L)] = (max(c0, z["clr"]), max(w0, z["min_width"]))
    per_layer = collections.defaultdict(list)   # L -> (geometry, radius, net, is_s3)
    for j, t in enumerate(fin["tracks"]):
        per_layer[t["layer"]].append((LineString([t["a"], t["b"]]), t["width"] / 2.0, t["net"], j in new_t, ("T", j)))
    for j, v in enumerate(fin["vias"]):
        s = spans[v["sid"]]
        for L in range(s["top"], s["bot"] + 1):
            per_layer[L].append((Point(v["x"], v["y"]), v["dia"] / 2.0, v["net"], j in new_v, ("V", j)))
    pad_cu = collections.defaultdict(list)   # (net, L) -> [(pad index, copper)]
    for i, p in enumerate(b["pads"]):
        if p["net"] <= 0:
            continue
        for c in p["cu"]:
            g, rr = core_of(c["shape"])
            pad_cu[(p["net"], c["layer"])].append((i, g.buffer(rr) if rr > 0 else g))
    geoms = lambda x: [] if x.is_empty else list(getattr(x, "geoms", [x]))

    def layer_edges(L, pieces, own):
        """contacts on layer L between the own-net copper (key, geometry) and the fill pieces / each other"""
        items = [g for (k, g) in own] + pieces
        keys = [k for (k, g) in own] + [("F", L, q) for q in range(len(pieces))]
        tree = shapely.STRtree(items)
        return [(keys[a], keys[int(q)]) for a, g in enumerate(items) for q in tree.query(g, predicate="intersects") if int(q) != a]

    def pad_groups(Z, edges_by_layer):
        """groups of Z's pads over all its layers (vias and THT pads carry a group across layers by their key)"""
        par = {}

        def find(a):
            par.setdefault(a, a)
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        for es in edges_by_layer.values():
            for (a, c) in es:
                ra, rc = find(a), find(c)
                if ra != rc:
                    par[ra] = rc
        pk = {("P", i) for L_ in layers_of[Z] for (i, g) in pad_cu.get((Z, L_), [])}
        size = collections.Counter(find(k) for k in pk)
        return len(size), len(pk) - max(size.values())   # groups, pads outside the largest group

    layers_of = collections.defaultdict(set)
    for (n, L) in list(fills) + list(pad_cu):
        layers_of[n].add(L)
    drop, checked, kept = {}, [], []
    lost, why = collections.Counter(), collections.defaultdict(list)
    zone_nets = sorted({Z for (Z, L) in fills})
    for Z in zone_nets:
        base, raw_by, near_by, touch = {}, {}, {}, collections.defaultdict(set)
        for L in sorted(layers_of[Z]):
            own = [(it, g.buffer(max(r, 5000.0))) for (g, r, n, s3, it) in per_layer.get(L, []) if n == Z and not s3]
            own += [(("P", i), g.buffer(5000.0)) for (i, g) in pad_cu.get((Z, L), [])]
            if (Z, L) not in fills:
                base[L] = layer_edges(L, [], own)
                continue
            bare = shapely.union_all(fills[(Z, L)])
            zc, mw = zpar.get((Z, L), (0, 0))
            bb = bare.bounds
            near = []
            for (g, r, n, s3, it) in per_layer.get(L, []):
                if n == Z:
                    continue
                R = r + max(zc, tclr.get((nets[n]["cls"], L), 0))
                x0, y0, x1, y1 = g.bounds
                if x1 < bb[0] - R or x0 > bb[2] + R or y1 < bb[1] - R or y0 > bb[3] + R:
                    continue
                near.append((g, R, n, s3))
                if s3 and g.distance(bare) < R:
                    touch[n].add(L)
            pre_ko = [g.buffer(R) for (g, R, n, s3) in near if not s3]
            raw = bare.difference(shapely.union_all(pre_ko)) if pre_ko else bare
            prune = (lambda x, mw=mw: x.buffer(-mw / 2.0 + 1).buffer(mw / 2.0 - 1)) if mw > 0 else (lambda x: x)
            raw_by[L], near_by[L] = (raw, prune, own), near
            base[L] = layer_edges(L, geoms(prune(raw)), own)
        if not touch:
            continue
        g0, o0 = pad_groups(Z, base)
        for N in sorted(touch):
            eb = dict(base)
            for L in touch[N]:
                raw, prune, own = raw_by[L]
                ko = [g.buffer(R) for (g, R, n, s3) in near_by[L] if s3 and n == N]
                eb[L] = layer_edges(L, geoms(prune(raw.difference(shapely.union_all(ko)))), own)
            g1, o1 = pad_groups(Z, eb)
            checked.append((nets[Z]["name"], nets[N]["name"], sorted(touch[N]), g0, g1))
            if g1 > g0:
                lost[N] += max(o1 - o0, 1)
                why[N].append("%s %d -> %d pad groups, %d -> %d pads off the largest (layers %s)" % (
                    nets[Z]["name"], g0, g1, o0, o1, sorted(touch[N])))
    # drop a net's S3 copper only when it costs other zone nets more pads than it joins (its residual pads - 1 per
    # connection; ties keep the S3 copper)
    gain = collections.Counter()
    for ln in open(only_p, encoding="utf-8") if os.path.exists(only_p) else []:
        t = ln.split()
        if len(t) >= 3:
            gain[int(t[1])] += len(t) - 3
    for N in lost:
        if lost[N] > gain[N]:
            drop[N] = why[N] + ["lost %d > joined %d" % (lost[N], gain[N])]
        else:
            kept.append((nets[N]["name"], why[N] + ["lost %d <= joined %d" % (lost[N], gain[N])]))
    out = {"s3_tracks": len(new_t), "s3_vias": len(new_v), "checked": len(checked),
           "dropped": {nets[N]["name"]: w for N, w in drop.items()}, "kept_splitters": dict(kept)}
    if drop:
        keep_t = [j for j, t in enumerate(fin["tracks"]) if not (j in new_t and t["net"] in drop)]
        remap = {j: k for k, j in enumerate(keep_t)}
        arcs = []
        for a in fin.get("arcs", []):
            ch = [remap.get(j) for j in range(a["t0"], a["t0"] + a["n"])]
            if all(c is not None for c in ch):
                arcs.append(dict(a, t0=ch[0]))
        fin2 = dict(fin, tracks=[fin["tracks"][j] for j in keep_t], arcs=arcs,
                    vias=[v for j, v in enumerate(fin["vias"]) if not (j in new_v and v["net"] in drop)])
        fin2["open"] = list(fin["open"]) + [(N, "s3_guard") for N in drop]
        out["removed_tracks"] = len(fin["tracks"]) - len(keep_t)
        out["removed_vias"] = len(fin["vias"]) - len(fin2["vias"])
        pcbr_io.write_routes(fin_p, fin2, fin["source"])
    out["seconds"] = round(time.time() - t0, 2)
    return out


S3_PRUNE = os.environ.get("PCBR_M3_S3_PRUNE", "1") != "0"   # on by default since M3 run 20 (run 18c: H02 DRC 0)


def s3_prune(board_p, pre_p, fin_p):
    """Dangling residual S3 copper. S3 leaves the partial copper of a net it did not finish (OPEN <net> time /
    blocked) in its output, and no S5 follows the residual step, so a free end of it is KiCad's track_dangling
    (run 17, H02 +3V3 OPEN time: two B.Cu tracks with a 1.6 mm gap between them). S3-new tracks of the OPEN nets
    with a free end are taken out, repeatedly; an end is attached when another track of the net ends there or
    covers it, a via of the net covers it, pad copper of the net covers it on a layer KiCad connects the pad on
    (PTH: all its layers; SMD / connector / NPTH: the first one, as opt::topo::conn_layers), or the net's bare fill
    on that layer contains it (an upper bound of the refilled copper, so a doubtful end is kept). S3-new vias of
    those nets joined to fewer than two items (KiCad's via_dangling; run 18: the +3V3 via left with one L0 track)
    go in the same loop."""
    import collections
    import shapely
    from shapely.geometry import LineString, Point
    sys.path.insert(0, HERE)
    import pcbr_io
    from plan_planes import core_of, ring_poly
    t0 = time.time()
    b = pcbr_io.read_board(board_p)
    pre, fin = pcbr_io.read_routes(pre_p), pcbr_io.read_routes(fin_p)
    opn = {n for (n, _) in fin["open"]}
    kt = lambda t: (t["layer"], t["net"], tuple(t["a"]), tuple(t["b"]), t["width"])
    kv = lambda v: (v["sid"], v["net"], v["x"], v["y"], v["dia"])
    old_t, old_v = collections.Counter(kt(t) for t in pre["tracks"]), collections.Counter(kv(v) for v in pre["vias"])
    new_t, new_v = set(), set()
    for j, t in enumerate(fin["tracks"]):
        if old_t[kt(t)] > 0:
            old_t[kt(t)] -= 1
        else:
            new_t.add(j)
    for j, v in enumerate(fin["vias"]):
        if old_v[kv(v)] > 0:
            old_v[kv(v)] -= 1
        else:
            new_v.add(j)
    cand = {j for j in new_t if fin["tracks"][j]["net"] in opn}
    out = {"open_nets": len(opn), "candidates": len(cand), "removed_tracks": 0, "removed_vias": 0}
    if not cand:
        out["seconds"] = round(time.time() - t0, 2)
        return out
    spans = b["spans"]
    pad_cu = collections.defaultdict(list)   # (net, L) -> pad copper on the layers KiCad connects it on
    for p in b["pads"]:
        if p["net"] not in opn:
            continue
        cl = set(p["layers"]) if p["attr"] == "pth" else ({min(p["layers"])} if p["layers"] else set())
        for c in p["cu"]:
            if c["layer"] in cl:
                g, rr = core_of(c["shape"])
                pad_cu[(p["net"], c["layer"])].append(g.buffer(rr) if rr > 0 else g)
    fill = {}
    for z in b["zones"]:
        if z["net"] in opn:
            for (L, poly) in z["fills"]:
                g = ring_poly(poly)
                if g is not None and not g.is_empty:
                    fill.setdefault((z["net"], L), []).append(g)
    fill = {k: shapely.union_all(v) for k, v in fill.items()}
    alive = [True] * len(fin["tracks"])
    v_alive = [True] * len(fin["vias"])
    cand_v = {j for j in new_v if fin["vias"][j]["net"] in opn}

    def via_links(j):
        """items a via is joined to (KiCad's via_dangling: fewer than two): tracks of its net ending in it on its
        layers, plus one per layer where pad copper or the bare fill of its net covers its centre"""
        v = fin["vias"][j]
        s_ = spans[v["sid"]]
        r2 = (v["dia"] / 2.0) ** 2
        P = Point(v["x"], v["y"])
        k = 0
        for L in range(s_["top"], s_["bot"] + 1):
            for t_ in by[(v["net"], L)]:
                t = fin["tracks"][t_]
                if any((q[0] - v["x"]) ** 2 + (q[1] - v["y"]) ** 2 <= r2 for q in (t["a"], t["b"])):
                    k += 1
            if any(g.distance(P) <= 1.0 for g in pad_cu.get((v["net"], L), [])) or \
                    ((v["net"], L) in fill and fill[(v["net"], L)].distance(P) <= 1.0):
                k += 1
        return k
    while True:
        ends, by = collections.Counter(), collections.defaultdict(list)
        for j, t in enumerate(fin["tracks"]):
            if alive[j] and t["net"] in opn:
                by[(t["net"], t["layer"])].append(j)
                for p_ in (tuple(t["a"]), tuple(t["b"])):
                    ends[(t["net"], t["layer"], p_)] += 1
        vxy = collections.defaultdict(list)
        for j, v in enumerate(fin["vias"]):
            if v_alive[j] and v["net"] in opn:
                s_ = spans[v["sid"]]
                for L in range(s_["top"], s_["bot"] + 1):
                    vxy[(v["net"], L)].append((v["x"], v["y"], v["dia"] / 2.0))
        bad_v = [j for j in sorted(cand_v) if v_alive[j] and via_links(j) < 2]
        bad = []
        for j in sorted(cand):
            if not alive[j]:
                continue
            t = fin["tracks"][j]
            n, L = t["net"], t["layer"]
            for p_ in (tuple(t["a"]), tuple(t["b"])):
                if ends[(n, L, p_)] > 1:
                    continue
                P = Point(p_)
                if any((x - p_[0]) ** 2 + (y - p_[1]) ** 2 <= r_ * r_ for (x, y, r_) in vxy[(n, L)]):
                    continue
                if any(j2 != j and LineString([fin["tracks"][j2]["a"], fin["tracks"][j2]["b"]]).distance(P) <= fin["tracks"][j2]["width"] / 2.0
                       for j2 in by[(n, L)]):
                    continue
                if any(g.distance(P) <= 1.0 for g in pad_cu.get((n, L), [])):
                    continue
                if (n, L) in fill and fill[(n, L)].distance(P) <= 1.0:
                    continue
                bad.append(j)
                break
        if not bad and not bad_v:
            break
        for j in bad:
            alive[j] = False
        for j in bad_v:
            v_alive[j] = False
    gone_t = {j for j in cand if not alive[j]}
    gone_v = {j for j in cand_v if not v_alive[j]}
    if gone_t or gone_v:
        keep_t = [j for j in range(len(fin["tracks"])) if j not in gone_t]
        remap = {j: k for k, j in enumerate(keep_t)}
        arcs = []
        for a in fin.get("arcs", []):
            ch = [remap.get(j) for j in range(a["t0"], a["t0"] + a["n"])]
            if all(c is not None for c in ch):
                arcs.append(dict(a, t0=ch[0]))
        fin2 = dict(fin, tracks=[fin["tracks"][j] for j in keep_t], arcs=arcs,
                    vias=[v for j, v in enumerate(fin["vias"]) if j not in gone_v])
        pcbr_io.write_routes(fin_p, fin2, fin["source"])
    out["removed_tracks"], out["removed_vias"] = len(gone_t), len(gone_v)
    out["by_net"] = dict(collections.Counter(b["nets"][fin["tracks"][j]["net"]]["name"] for j in gone_t))
    out["seconds"] = round(time.time() - t0, 2)
    return out


def residual(wd, od, pcbr, threads=4, time_limit=120.0):
    """S3 for the residual connections (plan_planes `planes.only.txt`: far zone-net pads to their anchor pad):
    `PCBR_ONLY=planes.only.txt pcbr detail --pre planes.routes` (C 90dd4f1; the --only flag waits on B);
    writes final.routes (pre copper + S3's) and planes_final.json (planes.json with `ours` recounted on
    final.routes, its S3 time added to the plan time)."""
    import shutil
    sys.path.insert(0, HERE)
    import pcbr_io
    pr, pj_p, only = os.path.join(od, "planes.routes"), os.path.join(od, "planes.json"), os.path.join(od, "planes.only.txt")
    fin = os.path.join(od, "final.routes")
    with open(pj_p, encoding="utf-8") as f:
        pj = json.load(f)
    lines = [ln for ln in open(only, encoding="utf-8")] if os.path.exists(only) else []
    res = {"connections": len(lines), "pads": sum(len(ln.split()) - 2 for ln in lines), "seconds": 0.0}
    if lines:
        t = time.time()
        p = subprocess.run([pcbr, "detail", os.path.join(wd, "board.pcbr"), fin, "--pre", pr,
                            "--threads", str(threads), "--time-limit", str(time_limit)], capture_output=True, text=True,
                           env=dict(os.environ, PCBR_ONLY=only))
        res["seconds"] = round(time.time() - t, 2)
        res["rc"] = p.returncode
        res["result"] = ([ln for ln in p.stdout.splitlines() if ln.startswith("RESULT")] or [p.stderr[-300:]])[-1]
        if p.returncode not in (0, 1) or not os.path.exists(fin):
            shutil.copy(pr, fin)
            res["fallback"] = "planes.routes (detail failed)"
    else:
        shutil.copy(pr, fin)
    if lines and S3_GUARD and "fallback" not in res:
        res["guard"] = s3_guard(os.path.join(wd, "board.pcbr"), pr, fin, only)
    if lines and S3_PRUNE and "fallback" not in res:
        res["prune"] = s3_prune(os.path.join(wd, "board.pcbr"), pr, fin)
    r = pcbr_io.read_routes(fin)
    boxes = [a["bbox"] for a in pj.get("arrays", []) if not a.get("module")]

    def in_arr(x, y):
        return any(x0 <= x <= x1 and y0 <= y <= y1 for (x0, y0, x1, y1) in boxes)
    ours = dict(pj["ours"])
    ours["via_objects"] = len(r["vias"])
    ours["via_objects_outside_arrays"] = sum(1 for v in r["vias"] if not in_arr(v["x"], v["y"]))
    ours["track_mm"] = round(sum(((t["a"][0] - t["b"][0]) ** 2 + (t["a"][1] - t["b"][1]) ** 2) ** 0.5 for t in r["tracks"]) / 1e6, 1)
    res["open"] = len(r.get("open", []))
    pj["ours_plan"] = pj["ours"]
    pj["ours"] = ours
    pj["residual_s3"] = res
    pj["times_s"] = dict(pj["times_s"])
    pj["times_s"]["plan_only_s"] = pj["times_s"]["total_s"]
    pj["times_s"]["total_s"] = round(pj["times_s"]["total_s"] + res["seconds"], 2)
    with open(os.path.join(od, "planes_final.json"), "w", encoding="utf-8") as f:
        json.dump(pj, f, indent=1)
    print(json.dumps({"board": pj["board"], "residual_s3": res}))


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--residual-step":
        # internal: m3_power.py --residual-step <wd> <od> <pcbr>
        residual(sys.argv[2], sys.argv[3], sys.argv[4])
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("--boards", default=",".join(HT10))
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--pcbr", default=os.path.join(RUN, "target", "release", "pcbr" + plat.EXE))
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--skip-plan", action="store_true")
    ap.add_argument("--residual", action="store_true", help="S3 routes the far zone-net pads (planes.only.txt) before sign-off")
    ap.add_argument("--pcbr-s3", default=None, help="pcbr for the residual S3 step (default --pcbr; needs PCBR_ONLY, C 90dd4f1)")
    ap.add_argument("--keep-boards", action="store_true", help="keep the per-board sign-off .kicad_pcb files")
    a = ap.parse_args()
    if not codecopy.is_frozen(HERE):
        # never from the live working tree: copy the code next to --pcbr and run from the copy
        argv = [x for x in sys.argv[1:]] + ["--out", os.path.abspath(a.out), "--pcbr", os.path.abspath(a.pcbr)]
        sys.exit(codecopy.relaunch("m3_power.py", argv, a.pcbr))
    code = codecopy.info(HERE)
    os.makedirs(a.out, exist_ok=True)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    todo = a.boards.split(",")
    run = []
    started = {}
    while todo or run:
        while todo and len(run) < a.jobs:
            h = todo.pop(0)
            wd = os.path.join(ING, slug_dir(h))
            od = os.path.join(RUN, h)
            os.makedirs(od, exist_ok=True)
            steps = []
            if not a.skip_plan:
                steps.append([PY, os.path.join(HERE, "plan_planes.py"), wd, "--out", os.path.join(od, "planes.routes"),
                              "--json", os.path.join(od, "planes.json"), "--pcbr", a.pcbr])
            if a.residual:
                steps.append([PY, os.path.abspath(__file__), "--residual-step", wd, od, a.pcbr_s3 or a.pcbr])
                steps.append([PY, os.path.join(HERE, "signoff.py"), "--power", wd, os.path.join(od, "final.routes"),
                              os.path.join(od, "planes_final.json"), os.path.join(od, "sign")])
            else:
                steps.append([PY, os.path.join(HERE, "signoff.py"), "--power", wd, os.path.join(od, "planes.routes"),
                              os.path.join(od, "planes.json"), os.path.join(od, "sign")])
            lg = open(os.path.join(od, "m3.log"), "w", encoding="utf-8")
            run.append({"h": h, "od": od, "steps": steps, "p": None, "lg": lg, "t0": time.time()})
            started[h] = time.time()
        for r in list(run):
            if r["p"] is None or r["p"].poll() is not None:
                if r["p"] is not None and r["p"].returncode != 0:
                    r["steps"] = []
                    r["failed"] = True
                if r["steps"]:
                    # a sign-off writes up to ~200 MB of boards: start it only with >= DISK_MIN_GB free (coordinator 11-14)
                    if "signoff.py" in r["steps"][0][1] and not disk_ok(RUN):
                        if time.time() - r.get("disk_note", 0) > 60:
                            print("%s waits: %.2f GB free on the run disk (< %.1f)" % (r["h"], disk_free_gb(RUN), DISK_MIN_GB), flush=True)
                            r["disk_note"] = time.time()
                        continue
                    r["p"] = subprocess.Popen(r["steps"].pop(0), stdout=r["lg"], stderr=subprocess.STDOUT, env=env)
                else:
                    r["lg"].close()
                    print(r["h"], "failed" if r.get("failed") else "done", "%.0f s" % (time.time() - r["t0"]), flush=True)
                    run.remove(r)
        time.sleep(2)
    rows = []
    for h in a.boards.split(","):
        p = os.path.join(RUN, h, "sign", "m3_row.json")
        if os.path.exists(p) and os.path.getmtime(p) >= started.get(h, 0):
            with open(p, encoding="utf-8") as f:
                rows.append(json.load(f))
        else:
            tail = open(os.path.join(RUN, h, "m3.log"), encoding="utf-8", errors="replace").read()[-300:]
            rows.append({"board": h, "error": tail.replace("\n", " ")})
    for r in rows:
        r["code_git"], r["code_dirty"] = code.get("git"), code.get("dirty")
        r["code_hash"], r["code_dir"] = (code.get("hash") or "")[:12], code.get("py_dir")
    with open(os.path.join(a.out, "rows.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    table(rows, os.path.join(a.out, "TABLE.md"))
    print(open(os.path.join(a.out, "TABLE.md"), encoding="utf-8").read())
    if not a.keep_boards:
        # scratch rule (coordinator 11-14): the per-board KiCad boards go once the rows and TABLE are written
        freed = 0
        for h in a.boards.split(","):
            for dp, _, fn in os.walk(os.path.join(RUN, h, "sign")):
                for f in fn:
                    if f.endswith(".kicad_pcb"):
                        p = os.path.join(dp, f)
                        freed += os.path.getsize(p)
                        os.remove(p)
        print("removed the per-board .kicad_pcb files: %.0f MB" % (freed / 1e6))


if __name__ == "__main__":
    main()
