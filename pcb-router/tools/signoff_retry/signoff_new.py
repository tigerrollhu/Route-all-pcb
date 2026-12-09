"""S6 sign-off (ARCH §1.1, M1 scope: no repair loop). Owner: D.

  venv python signoff.py <workdir> --orig <orig.kicad_pcb> [--routes opt.routes] [--ref-cache DIR]
                         [--ref-from DIR] [--time-s T] [--out row.json] [--judge-dir DIR]

Work dir (written by ingest.py, FORMAT/API.md): board.pcbr, bare.kicad_pcb; by pipeline.py: opt.routes (or
--routes). Judge dir (--judge-dir, default the work dir; leak-free S0 puts it at ingest.judge_dir_for(wd)):
human.routes, human_stats.json, human_trim.routes (`pcbr opt` in human mode: the human copper with the same
in-pad trim as ours, for the like-for-like WL of criterion 3), the ref cache.

Steps: routes -> apply JSON (pcbr_io.routes_to_apply_json) -> apply onto the bare board, refill
zones (pcbnew ZONE_FILLER), save out.kicad_pcb with the original .kicad_pro/.kicad_dru -> kicad-cli
DRC -> harness\\evaluate.py score -> criterion 2 as routing-attributable excess per error type over the
human board, criterion 3 like-for-like. One KiCad process at a time.

The human reference (ref_stats.json: stats + DRC of the original board) is judge-side and cached
per board under --ref-cache (or copied from --ref-from, a Freerouting baseline run dir of the same
board computed by the same harness code); its time is not part of the board's time.

Internal mode, run under KiCad's python:
  python signoff.py --kicad-apply <bare.kicad_pcb> <apply.json> <out.kicad_pcb> <stats.json>

The sign-off's --kicad-apply run is retried when it dies by a signal (_kpy_apply, APPLY_TRIES); the row records
apply_tries and apply_rcs (apply_attempts too when it ran more than once).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))
sys.path.insert(0, HERE)
sys.path.insert(0, HARNESS)
import plat  # noqa: E402  (Windows / Linux layer, G)


# ------------------------------------------------------------------------------------------------
# KiCad side (KiCad python only)

def kicad_zone_export(board_path, spec_json, out_json):
    """M3: the copper of the zone nets after refill, for zone_clusters (KiCad 9's python does not wrap
    the connectivity clusters: GetConnectedItems needs a std::vector<KICAD_T>, GetConnectedPads gives
    direct neighbours only). Pads per copper layer (flashed: pad polygon; unflashed: the hole), tracks,
    arcs (polygon), vias (land where flashed, else the hole), every zone fill island per layer."""
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    t0 = time.time()
    with open(spec_json, encoding="utf-8") as f:
        spec = json.load(f)
    znets = set(spec["zone_nets"])
    b = pcbnew.LoadBoard(board_path)
    cu = list(b.GetEnabledLayers().CuStack())
    lidx = {int(L): k for k, L in enumerate(cu)}
    maxerr = b.GetDesignSettings().m_MaxError

    def rings(ps):
        out = []
        for i in range(ps.OutlineCount()):
            ol = ps.Outline(i)
            r = [[ol.CPoint(j).x, ol.CPoint(j).y] for j in range(ol.PointCount())]
            if len(r) < 3:
                continue
            poly = [r]
            for h in range(ps.HoleCount(i)):
                hl = ps.Hole(i, h)
                hr = [[hl.CPoint(j).x, hl.CPoint(j).y] for j in range(hl.PointCount())]
                if len(hr) >= 3:
                    poly.append(hr)
            out.append(poly)
        return out

    res = {"layers": len(cu), "pads": [], "tracks": [], "vias": [], "polys": [], "islands": []}
    for p in b.GetPads():
        if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            continue
        n = p.GetNetname()
        if n not in znets:
            continue
        per, holes = {}, {}
        dr = p.GetDrillSize()
        for L in cu:
            if not p.IsOnLayer(L):
                continue
            if p.FlashLayer(L):
                ps = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(ps, L, 0, maxerr, pcbnew.ERROR_INSIDE)
                per[lidx[int(L)]] = rings(ps)
            elif dr.x > 0:
                holes[lidx[int(L)]] = min(dr.x, dr.y) // 2
        q = p.GetPosition()
        res["pads"].append({"net": n, "ref": p.GetParentFootprint().GetReference(), "num": p.GetNumber(),
                            "x": q.x, "y": q.y, "cu": per, "hole": holes})
    for t in b.GetTracks():
        n = t.GetNetname()
        if n not in znets:
            continue
        c = t.GetClass()
        if c == "PCB_VIA":
            q = t.GetPosition()
            top, bot = lidx.get(int(t.TopLayer())), lidx.get(int(t.BottomLayer()))
            if top is None or bot is None:
                continue
            lay = {}
            for k in range(min(top, bot), max(top, bot) + 1):
                L = cu[k]
                try:
                    w = t.GetWidth(L)
                except TypeError:
                    w = t.GetWidth()
                lay[k] = w // 2 if t.FlashLayer(L) else t.GetDrillValue() // 2
            res["vias"].append({"net": n, "x": q.x, "y": q.y, "r": lay})
        elif c == "PCB_ARC":
            ps = pcbnew.SHAPE_POLY_SET()
            t.TransformShapeToPolygon(ps, t.GetLayer(), 0, maxerr, pcbnew.ERROR_INSIDE)
            if int(t.GetLayer()) in lidx:
                res["polys"].append({"net": n, "layer": lidx[int(t.GetLayer())], "polys": rings(ps)})
        else:
            a, e = t.GetStart(), t.GetEnd()
            if int(t.GetLayer()) in lidx:
                res["tracks"].append({"net": n, "layer": lidx[int(t.GetLayer())], "a": [a.x, a.y], "b": [e.x, e.y],
                                      "w": t.GetWidth()})
    for z in b.Zones():
        if z.GetIsRuleArea():
            continue
        n = z.GetNetname()
        if n not in znets:
            continue
        for L in cu:
            if z.IsOnLayer(L):
                for poly in rings(z.GetFilledPolysList(L)):
                    res["islands"].append({"net": n, "layer": lidx[int(L)], "poly": poly})
    res["seconds"] = round(time.time() - t0, 2)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f)


def zone_clusters(exp, spec):
    """union-find over the exported zone-net copper (shapely intersects per layer); per net the non-ball
    pads are clustered, a pad outside the cluster with the most non-ball pads is unconnected."""
    import numpy as np
    import shapely
    from shapely.geometry import LineString, Point, Polygon
    balls = set(spec.get("balls", []))
    boxes = spec.get("boxes", [])

    def inside(x, y):
        return any(x0 <= x <= x1 and y0 <= y <= y1 for (x0, y0, x1, y1) in boxes)

    def pg(poly):
        g = Polygon(poly[0], poly[1:])
        return g if g.is_valid else g.buffer(0)

    nodes = {}   # net -> list of node kinds; geoms: net -> layer -> [(geom, node)]
    geoms = {}
    padnode = {}

    def node(n, kind):
        lst = nodes.setdefault(n, [])
        lst.append(kind)
        return len(lst) - 1

    for i, p in enumerate(exp["pads"]):
        n = p["net"]
        k = node(n, ("pad", i))
        padnode[i] = k
        for L, polys in p["cu"].items():
            for poly in polys:
                geoms.setdefault(n, {}).setdefault(int(L), []).append((pg(poly), k))
        for L, r in p["hole"].items():
            geoms.setdefault(n, {}).setdefault(int(L), []).append((Point(p["x"], p["y"]).buffer(r), k))
    for t in exp["tracks"]:
        k = node(t["net"], ("track",))
        g = LineString([t["a"], t["b"]]).buffer(t["w"] / 2.0) if t["a"] != t["b"] else Point(t["a"]).buffer(t["w"] / 2.0)
        geoms.setdefault(t["net"], {}).setdefault(t["layer"], []).append((g, k))
    for t in exp["polys"]:
        k = node(t["net"], ("arc",))
        for poly in t["polys"]:
            geoms.setdefault(t["net"], {}).setdefault(t["layer"], []).append((pg(poly), k))
    for v in exp["vias"]:
        k = node(v["net"], ("via",))
        for L, r in v["r"].items():
            geoms.setdefault(v["net"], {}).setdefault(int(L), []).append((Point(v["x"], v["y"]).buffer(r), k))
    for z in exp["islands"]:
        k = node(z["net"], ("island",))
        geoms.setdefault(z["net"], {}).setdefault(z["layer"], []).append((pg(z["poly"]), k))
    res = {"nets": {}, "unconnected_outside": 0, "unconnected_inside": 0, "pads_outside": 0, "pads_inside": 0, "examples": []}
    for n in sorted(nodes):
        par = list(range(len(nodes[n])))

        def find(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        for L, lst in geoms.get(n, {}).items():
            gs = np.array([g for g, _ in lst], dtype=object)
            ks = [k for _, k in lst]
            tree = shapely.STRtree(gs)
            a_, b_ = tree.query(gs, predicate="intersects")
            for x, y in zip(a_.tolist(), b_.tolist()):
                if x < y:
                    rx, ry = find(ks[x]), find(ks[y])
                    if rx != ry:
                        par[rx] = ry
        pads_n = [i for i, p in enumerate(exp["pads"]) if p["net"] == n and "%s\t%s" % (p["ref"], p["num"]) not in balls]
        if not pads_n:
            continue
        size = {}
        for i in pads_n:
            c = find(padnode[i])
            size[c] = size.get(c, 0) + 1
        main_c = max(size, key=lambda c: size[c])
        uo = ui = po = pi = 0
        for i in pads_n:
            p = exp["pads"][i]
            ins = inside(p["x"], p["y"])
            po += 0 if ins else 1
            pi += 1 if ins else 0
            if find(padnode[i]) != main_c:
                uo += 0 if ins else 1
                ui += 1 if ins else 0
                if len(res["examples"]) < 60:
                    res["examples"].append("%s %s.%s%s" % (n, p["ref"], p["num"], " (in array bbox)" if ins else ""))
        res["nets"][n] = {"pads": len(pads_n), "clusters": len(size), "unconnected_outside": uo, "unconnected_inside": ui}
        res["unconnected_outside"] += uo
        res["unconnected_inside"] += ui
        res["pads_outside"] += po
        res["pads_inside"] += pi
    return res



TEST_SEGV_ENV = "PCBR_TEST_APPLY_SEGV"


def _test_segv_once():
    """Test hook of the sign-off apply retry (judge repo tools/signoff_retry; nothing else sets it). With
    PCBR_TEST_APPLY_SEGV=<marker file> set, the --kicad-apply run that finds no marker file writes it and kills itself
    with SIGSEGV just before the zone fill, where KiCad's own crash happens; a run that finds the marker goes on.
    Unset or empty (every production run): returns at once and does nothing else."""
    marker = os.environ.get(TEST_SEGV_ENV)
    if not marker or os.path.exists(marker):
        return
    import signal
    with open(marker, "w", encoding="utf-8") as f:
        f.write("pid %d\n" % os.getpid())
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))   # no core file from the forced crash
    except Exception:  # noqa: BLE001  (Windows has no resource module)
        pass
    os.kill(os.getpid(), signal.SIGSEGV)


def kicad_apply(bare, apply_json, out_pcb, stats_out, fill=True):
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    import kexport
    import kboard
    t0 = time.time()
    b = pcbnew.LoadBoard(bare)
    b.BuildConnectivity()
    try:
        bare_unc = b.GetConnectivity().GetUnconnectedCount(False)
    except Exception:
        bare_unc = b.GetConnectivity().GetUnconnectedCount()
    with open(apply_json, encoding="utf-8") as f:
        routes = json.load(f)
    # nets the apply JSON names but the board lacks would be added as no-net copper: refuse
    missing = sorted(set(t["net"] for t in routes.get("tracks", []) + routes.get("vias", []))
                     - set(str(n) for n in b.GetNetInfo().NetsByName().keys()))
    kexport.apply(b, routes)
    if fill:
        _test_segv_once()
    zones = [z for z in b.Zones() if not z.GetIsRuleArea()]
    if zones and fill:
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(out_pcb, b)
    st = kboard.stats(b)
    st["bare_unconnected"] = bare_unc
    st["apply_missing_nets"] = missing
    st["apply_s"] = round(time.time() - t0, 3)
    with open(stats_out, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


# ------------------------------------------------------------------------------------------------
# orchestration side (venv python)

APPLY_TRIES = 3  # 11-16: KiCad 9.0.8 segfaults (rc=-11) at random in ZONE_FILLER.Fill of --kicad-apply (box HT-35
# diagnostic, router 9c73490: byte-identical inputs crashed 4 of 16 runs); at most 3 runs in all, retried on rc < 0
# only. The same bound as ingest.FILL_TRIES (S0's fill pass 2, `ingest.py fill`) and pipeline.PASS1_TRIES (S0's pass 1,
# `one` / `ref`); those two retry any ingest._crash_rc, rc 75 (KiCad's zone fill raised) included


def _kpy_run(args, timeout=600):
    """One KiCad python run: (rc, stdout, stderr). subprocess.TimeoutExpired propagates."""
    from kicad_env import KICAD_PY, kicad_env
    p = subprocess.run([KICAD_PY] + args, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=kicad_env(), timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def _kpy_error(args, rc, out, err, tries=None):
    """RuntimeError of a failed KiCad python run; .rc and .tries (the apply's runs, else None) hold the rc and the
    runs as data. The message is 9c73490's byte for byte (it reaches the row's "error" through pipeline.py's
    "signoff failed: %r"), unless the apply ran more than once: then the rc and the runs' rcs follow the script name."""
    name = os.path.basename(args[0])
    if tries is not None and len(tries) > 1:
        msg = "KiCad python %s failed (rc=%s; try %d of at most %d, rcs %s): %s %s" % (
            name, rc, len(tries), APPLY_TRIES, [t["rc"] for t in tries], out[-1500:], err[-1500:])
    else:
        msg = "KiCad python %s failed: %s %s" % (name, out[-1500:], err[-1500:])
    e = RuntimeError(msg)
    e.rc = rc
    e.tries = tries
    return e


def _kpy(args, timeout=600):
    rc, out, err = _kpy_run(args, timeout)
    if rc != 0:
        raise _kpy_error(args, rc, out, err)
    return out


def _kpy_apply(args, outs=(), timeout=600):
    """The sign-off's `--kicad-apply` run with a bounded retry. A run killed by a signal (rc < 0; KiCad's random
    segfault in the zone fill is rc=-11) runs again, at most APPLY_TRIES runs in all; its partial `outs` are removed
    first, as before the first run. Not retried, exactly as before: any other non-zero rc (a Python exception in KiCad's
    python is rc 1; a Windows fault is a positive rc too), and a timeout (TimeoutExpired propagates). Each retry is one
    line on stderr (try, rc, seconds). Returns the runs [{"try": k, "rc": rc, "s": seconds}], the last one rc 0. The
    apply only reads bare.kicad_pcb and apply.json, so a rerun sees the same inputs. A crashed run's seconds stay in
    the sign-off's t_apply_s / t_signoff_s and so in the board's time_s."""
    tries = []
    for k in range(1, APPLY_TRIES + 1):
        t0 = time.time()
        rc, out, err = _kpy_run(args, timeout)
        tries.append({"try": k, "rc": rc, "s": round(time.time() - t0, 2)})
        if rc == 0:
            return tries
        if rc > 0 or k == APPLY_TRIES:
            raise _kpy_error(args, rc, out, err, tries)
        sys.stderr.write("signoff: kicad-apply try %d of at most %d died by signal %d (rc=%d) after %.2f s; running it "
                         "again. stderr tail: %s\n" % (k, APPLY_TRIES, -rc, rc, tries[-1]["s"], err[-300:].strip()))
        sys.stderr.flush()
        for p in outs:
            if os.path.exists(p):
                os.remove(p)
    raise AssertionError("unreachable")


def copy_project(orig, dst_dir, stem):
    """The original's .kicad_pro (rules, net classes) and .kicad_dru (custom rules) next to `stem`."""
    base = os.path.splitext(orig)[0]
    for ext in (".kicad_pro", ".kicad_dru"):
        src = base + ext
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(dst_dir, stem + ext))


def ref_stats(orig, cache_dir, ref_from=None):
    """Stats + DRC of the human board (cached). Returns (dict, seconds spent)."""
    import evaluate
    t0 = time.time()
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, "ref_stats.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f), 0.0
    if ref_from:
        src = os.path.join(ref_from, "ref_stats.json")
        if os.path.exists(src):
            with open(src, encoding="utf-8") as f:
                ref = json.load(f)
            ref["_source"] = src
            ref.setdefault("drc_route_by_type", None)
            if ref.get("drc_route_by_type") is None:
                # older baseline rows lack the routing split: recompute only the DRC part
                rpcb = os.path.join(ref_from, "ref.kicad_pcb")
                if os.path.exists(rpcb):
                    d = os.path.join(cache_dir, "refdrc")
                    os.makedirs(d, exist_ok=True)
                    local = os.path.join(d, "ref.kicad_pcb")
                    shutil.copyfile(rpcb, local)
                    copy_project(orig, d, "ref")
                    drc = evaluate.run_drc(local, workdir=d)
                    ref["drc_route_by_type"] = drc["route_by_type"]
                    ref["drc_by_type"] = drc["by_type"]
                    ref["drc_errors"] = drc["drc_errors"]
            with open(path, "w", encoding="utf-8") as f:
                json.dump(ref, f, indent=1)
            return ref, time.time() - t0
    local = os.path.join(cache_dir, "ref.kicad_pcb")
    shutil.copyfile(orig, local)
    copy_project(orig, cache_dir, "ref")
    ref = evaluate.board_stats(local, workdir=cache_dir)
    d = os.path.join(cache_dir, "refdrc")
    os.makedirs(d, exist_ok=True)
    drc = evaluate.run_drc(local, workdir=d)
    ref["drc_errors"] = drc["drc_errors"]
    ref["drc_unconnected"] = drc["unconnected"]
    ref["drc_by_type"] = drc["by_type"]
    ref["drc_route_by_type"] = drc["route_by_type"]
    ref["drc_capped_types"] = drc["capped_types"]
    ref.pop("net_wl_mm", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ref, f, indent=1)
    return ref, time.time() - t0


def excess_by_type(row, ref):
    """Criterion 2 (CAMPAIGN 11-13, summarize_rows.excess): per error type, routing-attributable
    items beyond the human board's routing-attributable items, plus non-routing items beyond the
    human's non-routing items."""
    route = row.get("drc_route_by_type") or {}
    ref_all = ref.get("drc_by_type") or {}
    ref_route = ref.get("drc_route_by_type") or {}
    out = {}
    for k, v in (row.get("drc_by_type") or {}).items():
        sev = k.split(":", 1)[0]
        if sev != "error":
            continue
        r = route.get(k, 0)
        R = ref_route.get(k, 0)
        ex = max(0, r - R) + max(0, (v - r) - (ref_all.get(k, 0) - R))
        if ex:
            out[k] = ex
    return out


def routes_stats(path):
    st = {}
    if path and os.path.exists(path):
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if len(t) >= 3 and t[0] == "STAT":
                    st[t[1]] = t[2]
    return st


def signoff(wd, orig, routes_path=None, ref_cache=None, ref_from=None, time_s=None, out=None, judge_dir=None):
    """`judge_dir`: where the judge-side files live (human_trim.routes, human_stats.json, the ref cache). Leak-free S0
    (A's guard, ingest.py 063864e) writes them to ingest.judge_dir_for(wd), outside the router's work dir; default wd
    (PCBR_HUMAN_REF=1 layout)."""
    import evaluate
    import pcbr_io
    jd = judge_dir or wd
    t0 = time.time()
    routes_path = routes_path or os.path.join(wd, "opt.routes")
    board = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    routes = pcbr_io.read_routes(routes_path)
    apply_json = os.path.join(wd, "apply.json")
    with open(apply_json, "w", encoding="utf-8") as f:
        json.dump(pcbr_io.routes_to_apply_json(routes, board), f)
    bare = os.path.join(wd, "bare.kicad_pcb")
    # the bare board must load with the original rules (zone refill uses them)
    stem = os.path.splitext(bare)[0]
    if not os.path.exists(stem + ".kicad_pro"):
        copy_project(orig, wd, "bare")
    out_pcb = os.path.join(wd, "out.kicad_pcb")
    stats_json = os.path.join(wd, "out_stats.json")
    for p in (out_pcb, stats_json):
        if os.path.exists(p):
            os.remove(p)
    tries = _kpy_apply([os.path.abspath(__file__), "--kicad-apply", bare, apply_json, out_pcb, stats_json],
                       outs=(out_pcb, stats_json))
    copy_project(orig, wd, "out")
    with open(stats_json, encoding="utf-8") as f:
        st = json.load(f)
    t_apply = time.time() - t0

    ref, ref_s = ref_stats(orig, ref_cache or os.path.join(jd, "ref"), ref_from)
    bare_st = {"unconnected": st["bare_unconnected"]}
    drcdir = os.path.join(wd, "drc")
    os.makedirs(drcdir, exist_ok=True)
    real_stats = evaluate.board_stats
    evaluate.board_stats = lambda routed, workdir=None: st  # stats already taken in the apply process
    try:
        t1 = time.time()
        row = evaluate.score(out_pcb, ref, bare_st, refill=True, time_s=None, workdir=drcdir)
        t_drc = time.time() - t1
    finally:
        evaluate.board_stats = real_stats
    ex = excess_by_type(row, ref)
    row["excess_by_type"] = ex
    row["excess_drc"] = sum(ex.values())
    row["c2_drc_clean"] = row["excess_drc"] == 0
    row["drc_errors_raw"] = row.get("drc_errors")
    row["ref_drc_errors"] = ref.get("drc_errors")
    row["ref_drc_by_type"] = ref.get("drc_by_type")
    row["ref_drc_route_by_type"] = ref.get("drc_route_by_type")
    row["ref_unconnected"] = ref.get("drc_unconnected", ref.get("unconnected"))
    row["layers"] = ref.get("copper_layers")
    row["pads"] = ref.get("pads")
    row["apply_missing_nets"] = st.get("apply_missing_nets")
    row["apply_tries"] = len(tries)                 # 1 when the apply did not crash
    row["apply_rcs"] = [t["rc"] for t in tries]     # [0] when it did not crash, e.g. [-11, 0] after one crash
    if len(tries) > 1:
        row["apply_attempts"] = tries               # per run: try, rc, seconds

    # criterion 3, like-for-like (Amendment A5 / CAMPAIGN D7): our trimmed copper against the human
    # copper trimmed by the same rule; raw and centre-terminated numbers reported next to it
    ost = routes_stats(routes_path)
    hst = routes_stats(os.path.join(jd, "human_trim.routes"))
    wl_ref = ref["wirelength_mm"]
    wl_ref_trim = None
    if "wl_nm" in hst:
        wl_ref_trim = int(hst["wl_nm"]) * 1e-6
        row["wl_ref_trim_src"] = "pcbr-opt-human"
    else:
        hs = os.path.join(jd, "human_stats.json")
        if os.path.exists(hs):
            with open(hs, encoding="utf-8") as f:
                h = json.load(f)
            for k in ("wl_trim_mm", "wl_trim"):
                if k in h:
                    v = float(h[k])
                    wl_ref_trim = v * 1e-6 if v > 1e5 else v
                    row["wl_ref_trim_src"] = "human_stats." + k
                    break
    if wl_ref_trim is None:
        wl_ref_trim = wl_ref
        row["wl_ref_trim_src"] = "untrimmed"
    row["wl_ref_trim_mm"] = round(wl_ref_trim, 3)
    wl = st["wirelength_mm"]
    row["wl_exact_mm"] = round(wl, 4)
    # centre-terminated WL: every track end inside a same-net pad extended to the pad position
    # (pcbr_io.wl_metrics, the same function ingest uses for the human's wl_center_mm)
    try:
        row["wl_center_mm"] = round(pcbr_io.routes_wl_metrics(board, routes)["wl_center"] * 1e-6, 3)
    except Exception as e:  # noqa: BLE001
        row["wl_center_err"] = repr(e)
    try:
        with open(os.path.join(jd, "human_stats.json"), encoding="utf-8") as f:
            hs_ = json.load(f)
        row["wl_ref_center_mm"] = hs_.get("wl_center_mm")
        row["wl_ref_trim_py_mm"] = hs_.get("wl_trim_mm")
    except Exception:
        pass
    row["c3_vias"] = st["vias"] <= ref["vias"]
    row["c3_wl"] = wl <= wl_ref_trim + 1e-6
    row["c3_vias_wl"] = row["c3_vias"] and row["c3_wl"]
    row["c3_raw"] = row["c3_vias"] and wl <= wl_ref + 1e-6
    wl_ref_c = row.get("wl_ref_center_mm") or wl_ref
    row["c3_center"] = row["c3_vias"] and ("wl_center_mm" in row) and row["wl_center_mm"] <= wl_ref_c + 1e-6
    row["opt_stats"] = {k: v for k, v in ost.items() if not k.startswith("log")}
    row["t_signoff_s"] = round(time.time() - t0 - ref_s, 2)
    row["t_apply_s"] = round(t_apply, 2)
    row["t_drc_s"] = round(t_drc, 2)
    row["t_ref_judge_s"] = round(ref_s, 2)
    if time_s is not None:
        row["time_s"] = round(time_s + row["t_signoff_s"], 2)
    row["c5_time"] = row.get("time_s") is not None and row["time_s"] <= 3600
    row["c5_m1"] = row.get("time_s") is not None and row["time_s"] <= 60
    row["c1_complete"] = row["unconnected"] == 0
    row["all4"] = bool(row["c1_complete"] and row["c2_drc_clean"] and row["c3_vias_wl"] and row["c5_time"])
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(row, f, indent=1)
    return row


TOOLS = os.path.normpath(os.path.join(HERE, "..", "..", "tools"))
M3_CACHE = os.path.join(plat.DATA, "runs", "pcbr_m3", "human_zoneconn")


def zoneconn(board_path, spec, out_json, lock=None):
    """zone-net pad clusters of a KiCad board (kicad_zoneconn in KiCad's python)"""
    spec_json = out_json + ".spec.json"
    exp_json = out_json + ".copper.json"
    with open(spec_json, "w", encoding="utf-8") as f:
        json.dump(spec, f)
    t0 = time.time()
    if lock is not None:
        with lock():
            _kpy([os.path.abspath(__file__), "--kicad-zone-export", board_path, spec_json, exp_json], timeout=1800)
    else:
        _kpy([os.path.abspath(__file__), "--kicad-zone-export", board_path, spec_json, exp_json], timeout=1800)
    with open(exp_json, encoding="utf-8") as f:
        exp = json.load(f)
    t1 = time.time()
    res = zone_clusters(exp, spec)
    res["seconds"] = {"export": round(t1 - t0, 1), "clusters": round(time.time() - t1, 1)}
    os.remove(exp_json)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    return res


def power_human(wd, outdir):
    """The M3 row's counts against the human board (judge side, MERGED.md P1). Leak-free plan_planes opens no human
    file (planes.json `human` None); the judge runs plan_planes.plan(judge_dir=JD) on the human copper in JD =
    ingest.judge_dir_for(wd), or wd itself for an ingest dir of the pre-guard layout (human.routes beside board.pcbr)
    -> <outdir>\\planes_human.json, its `human`."""
    import plan_planes
    try:
        from ingest import judge_dir_for
        jd = judge_dir_for(wd)
    except ImportError:
        jd = None
    if not (jd and os.path.exists(os.path.join(jd, "human.routes"))):
        jd = wd
    return plan_planes.plan(wd, None, os.path.join(outdir, "planes_human.json"), judge_dir=jd)["human"]


def power_signoff(wd, routes_path, planes_json, outdir, slug=None, plan_s=None, lock=None, log=print):
    """M3 power-only run (ARCH §5.2 M3): planes.routes on the bare board -> judge_hard (refill under
    hard.kicad_dru, KiCad DRC, routing-attributable excess per type) -> zone-net pad connectivity on
    the refilled board and on the human's ref_refill (cached) -> the four M3 numbers."""
    import pcbr_io
    sys.path.insert(0, TOOLS)
    import judge_hard
    t0 = time.time()
    os.makedirs(outdir, exist_ok=True)
    slug = judge_hard.resolve_slug(slug or os.path.basename(wd))
    board = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    routes = pcbr_io.read_routes(routes_path)
    with open(planes_json, encoding="utf-8") as f:
        pj = json.load(f)
    apply_json = os.path.join(outdir, "apply.json")
    with open(apply_json, "w", encoding="utf-8") as f:
        json.dump(pcbr_io.routes_to_apply_json(routes, board), f)
    bare = os.path.join(wd, "bare.kicad_pcb")
    out_pcb = os.path.join(outdir, "power.kicad_pcb")
    stats_json = os.path.join(outdir, "power_stats.json")
    for p in (out_pcb, stats_json):
        if os.path.exists(p):
            os.remove(p)

    def kicad(fn):
        if lock is None:
            return fn()
        with lock():
            return fn()

    kicad(lambda: _kpy([os.path.abspath(__file__), "--kicad-apply-nofill", bare, apply_json, out_pcb, stats_json], timeout=1800))
    t_apply = time.time() - t0
    t1 = time.time()
    jdir = os.path.join(outdir, "judge")
    jr = kicad(lambda: judge_hard.judge(out_pcb, slug, jdir, time_s=None, refill=True, log=log))
    t_judge = time.time() - t1
    spec = {"zone_nets": sorted({board["nets"][z["net"]]["name"] for z in board["zones"] if z["net"] > 0}),
            "balls": pj.get("balls", []),
            "boxes": [a["bbox"] for a in pj.get("arrays", []) if not a.get("module")]}
    t2 = time.time()
    ours_zc = zoneconn(os.path.join(jdir, "judge.kicad_pcb"), spec, os.path.join(outdir, "zoneconn.json"), lock)
    os.makedirs(os.path.join(M3_CACHE, slug), exist_ok=True)
    hzc_path = os.path.join(M3_CACHE, slug, "zoneconn.json")
    ref = os.path.join(judge_hard.K9, slug, "ref_refill.kicad_pcb")
    hkey = ["zc2"] + judge_hard.stamp([ref]) + [len(spec["balls"]), spec["boxes"]]
    hzc = None
    if os.path.exists(hzc_path):
        with open(hzc_path, encoding="utf-8") as f:
            hzc = json.load(f)
        if hzc.get("key") != json.loads(json.dumps(hkey)):
            hzc = None
    if hzc is None:
        hzc = zoneconn(ref, spec, hzc_path, lock)
        hzc["key"] = hkey
        with open(hzc_path, "w", encoding="utf-8") as f:
            json.dump(hzc, f, indent=1)
    t_zc = time.time() - t2
    drc_o, drc_h = jr["drc"]["ours_by_type"], jr["drc"]["human_by_type"]
    starved_o = sum(v for k, v in drc_o.items() if k.endswith(":starved_thermal"))
    starved_h = sum(v for k, v in drc_h.items() if k.endswith(":starved_thermal"))
    ex = dict(jr["c2_detail"]["excess_by_type"])
    if starved_o > starved_h:
        ex["starved_thermal(all items)"] = starved_o - starved_h
    ours, hum = pj["ours"], pj.get("human") or power_human(wd, outdir)
    bare_fill_s = None
    try:
        with open(os.path.join(wd, "ingest_report.json"), encoding="utf-8") as f:
            ir = json.load(f)
        def find(d):
            if isinstance(d, dict):
                for k, v in d.items():
                    if k == "fill_s" and isinstance(v, (int, float)):
                        return v
                    r = find(v)
                    if r is not None:
                        return r
            return None
        bare_fill_s = find(ir)
    except Exception:  # noqa: BLE001
        pass
    row = {
        "board": pj["board"], "slug": slug,
        "zone_pads_outside": ours_zc["pads_outside"],
        "unconnected_outside": ours_zc["unconnected_outside"], "human_unconnected_outside": hzc["unconnected_outside"],
        "unconnected_inside_bbox": ours_zc["unconnected_inside"], "human_unconnected_inside_bbox": hzc["unconnected_inside"],
        "t1_connected": ours_zc["unconnected_outside"] <= hzc["unconnected_outside"],
        "vias_outside": ours["via_objects_outside_arrays"], "human_vias_A": hum["zone_vias_outside_arrays"],
        "human_vias_B": hum["zone_vias_outside_arrays_not_ball"],
        "ratio_vias_A": round(ours["via_objects_outside_arrays"] / max(1, hum["zone_vias_outside_arrays"]), 3),
        "ratio_vias_B": round(ours["via_objects_outside_arrays"] / max(1, hum["zone_vias_outside_arrays_not_ball"]), 3),
        "t2_vias": ours["via_objects_outside_arrays"] <= 0.85 * hum["zone_vias_outside_arrays"],
        "track_mm": ours["track_mm"], "human_track_mm": hum["zone_track_mm"],
        "ratio_track": round(ours["track_mm"] / hum["zone_track_mm"], 3) if hum["zone_track_mm"] else None,
        "t3_track": ours["track_mm"] <= 1.25 * hum["zone_track_mm"] + 1e-6,
        "excess_by_type": ex, "capped_types": jr["c2_detail"]["capped_types"],
        "starved_thermal": [starved_o, starved_h],
        "t4_drc": not ex,
        "misses": ours["misses"], "miss_units_outside_arrays": ours["miss_units_outside_arrays"],
        "maze": pj.get("maze"),
        "times_s": {"bare_fill": bare_fill_s, "plan": plan_s if plan_s is not None else pj["times_s"]["total_s"],
                    "apply": round(t_apply, 1), "judge_refill_drc": round(t_judge, 1),
                    "judge_detail": jr["times"], "zoneconn": round(t_zc, 1)},
        "examples_unconnected": ours_zc["examples"][:20],
        "human_examples_unconnected": hzc["examples"][:10],
    }
    tt = (bare_fill_s or 0) + row["times_s"]["plan"] + jr["times"]["kicad_side"].get("refill_save_s", 0) + jr["times"]["drc_s"]
    row["time_m3_s"] = round(tt, 1)
    row["t5_time"] = tt <= 600
    row["all5"] = bool(row["t1_connected"] and row["t2_vias"] and row["t3_track"] and row["t4_drc"] and row["t5_time"])
    row["t_signoff_s"] = round(time.time() - t0, 1)
    with open(os.path.join(outdir, "m3_row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    return row


def main(argv):
    if len(argv) >= 2 and argv[1] == "--kicad-apply":
        kicad_apply(argv[2], argv[3], argv[4], argv[5])
        return 0
    if len(argv) >= 2 and argv[1] == "--kicad-apply-nofill":
        kicad_apply(argv[2], argv[3], argv[4], argv[5], fill=False)
        return 0
    if len(argv) >= 2 and argv[1] == "--kicad-zone-export":
        kicad_zone_export(argv[2], argv[3], argv[4])
        return 0
    if len(argv) >= 2 and argv[1] == "--power":
        # signoff.py --power <ingest workdir> <planes.routes> <planes.json> <outdir>
        sys.path.insert(0, HERE)
        from pipeline import kicad_lock
        row = power_signoff(os.path.abspath(argv[2]), argv[3], argv[4], argv[5], lock=kicad_lock)
        print(json.dumps({k: row[k] for k in ("board", "unconnected_outside", "human_unconnected_outside", "ratio_vias_A",
                                              "ratio_track", "excess_by_type", "time_m3_s", "all5")}))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--orig", required=True)
    ap.add_argument("--routes")
    ap.add_argument("--ref-cache")
    ap.add_argument("--ref-from")
    ap.add_argument("--time-s", type=float)
    ap.add_argument("--out")
    ap.add_argument("--judge-dir", help="judge-side files (human_trim.routes, human_stats.json); default the work dir")
    a = ap.parse_args(argv[1:])
    row = signoff(os.path.abspath(a.workdir), os.path.abspath(a.orig), a.routes, a.ref_cache, a.ref_from,
                  a.time_s, a.out or os.path.join(a.workdir, "row.json"), judge_dir=a.judge_dir)
    print(json.dumps({k: row.get(k) for k in ("completion", "unconnected", "excess_drc", "vias", "vias_ref",
                                             "wl_mm", "wl_ref_mm", "wl_ref_trim_mm", "c3_vias_wl", "all4")}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
