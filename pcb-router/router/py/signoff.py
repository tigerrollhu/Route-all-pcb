"""S6 sign-off (ARCH §1.1, M1 scope: no repair loop). Owner: D.

  venv python signoff.py <workdir> --orig <orig.kicad_pcb> [--routes opt.routes] [--time-s T] [--out row.json]
                         [--judge-dir DIR]

Work dir (written by ingest.py, FORMAT/API.md): board.pcbr, bare.kicad_pcb; by pipeline.py: opt.routes (or
--routes). Judge dir (--judge-dir, default the work dir; leak-free S0 puts it at ingest.judge_dir_for(wd)):
human.routes, human_stats.json, human_trim.routes (`pcbr opt` in human mode: the human copper with the same
in-pad trim as ours, for the like-for-like WL of criterion 3), the reference in ref\\.

Steps: routes -> apply JSON (pcbr_io.routes_to_apply_json) -> apply onto the bare board, refill zones (pcbnew
ZONE_FILLER), save out.kicad_pcb; bare.* and out.* project files are written fresh on every row through the one
project-file function (harness\\kpro.py; pcb-family\\judge_freeze\\MERGED.md Q1 1.2-1.5) -> kicad-cli DRC ->
harness\\evaluate.py score -> criterion 2's DRC part by evaluate.excess_by_type (JUDGE_MERGED X1.7), criterion 3
like-for-like (X2). One KiCad process at a time. The sign-off writes its own verdicts as all4_pipeline /
c2_drc_clean_pipeline (X15.2); the row's all4 / c2_drc_clean are bench.set_verdict_fields'.

The human reference (ref_stats.json: stats + DRC of the original board) is judge-side, in <judge dir>\\ref. In a
scored run it is the pin's (JUDGE_MERGED 1.1, 1.8): the bench copies the board's pinned files and the seal PIN.json
into the judge dir, and the sign-off reads them after checking each sha256 against the seal, and computes nothing.
Without a seal (the pin job, the confirmation job, a dev run) it is computed once and cached there (MERGED.md Q1 1.3
for a cache on a board with exclusions); its time is not part of the board's time.

Internal mode, run under KiCad's python:
  python signoff.py --kicad-apply <bare.kicad_pcb> <apply.json> <out.kicad_pcb> <stats.json>

Every KiCad python run here (the sign-off's --kicad-apply; the M3 path's --kicad-apply-nofill and --kicad-zone-export)
is a KiCad step of kicad_step.py (crash-retry phase A, judge repo design\\CRASH_RETRY_FABLE.md 1.1-1.12 with the
director's rulings; records as pcb-family\\judge_freeze\\JUDGE_MERGED.md 2): at most 3 attempts whatever the cause, the
checks and the 10 s wait between them. The row records the sign-off's step records (kicad_steps, kicad_retried,
t_signoff_failed_s); every exception signoff() raises carries them (.kicad_steps) and its `where` (.signoff_where).
"""
import argparse
import json
import os
import shutil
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

# The KiCad python runs this file starts are steps of kicad_step.py, whose retry rule is v2 3.4 (judge repo; JUDGE_MERGED 2.4).


def copy_project(orig, dst_dir, stem, judge_dir=None):
    """<dst_dir>\\<stem>.kicad_pro and .kicad_dru from the board's own, through the one project-file function
    (pcb-family\\judge_freeze\\MERGED.md Q1 1.2-1.5, harness\\kpro.py): the .kicad_pro with
    board.design_settings.drc_exclusions emptied (a byte copy when the list is empty or absent), the .kicad_dru byte
    for byte, and a stale one removed when the board has none. Written fresh on every call. The board's own .kicad_pro
    is the original's; a board with none takes <judge_dir>\\own.kicad_pro, the one KiCad 9.0.8 wrote on its first load
    of the original, pinned (RULES_GAPS.md 11-16 16:5x, reading (iii); kpro.own_project); neither: kpro.NoOwnProject.
    -> {"exclusions_emptied": n, "pro_sha256", "dru": bool, "project_source": path}."""
    import kpro
    return kpro.write_board_files(os.path.splitext(orig)[0], dst_dir, stem, judge_dir=judge_dir)


# ---- the pin (pcb-family\judge_freeze\JUDGE_MERGED.md 1.1, 1.8). The bench seeds a scored run's judge dir with the
# board's pinned files and the seal PIN.json (judge repo box\pinseed.py: {pin_id, manifest_sha256, board, files
# {relpath: sha256}}); the sign-off and the pipeline read the reference only from there and never compute it.
PIN_SEAL = "PIN.json"


class PinError(RuntimeError):
    """A pinned judge dir whose files do not match the seal, or a pinned reference that is missing (1.8: the job
    stops, and the set fails validity, 5.5)."""


def _sha256(path):
    import hashlib
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def pin_check(jd):
    """-> (seal or None, problems): no PIN.json in `jd`, (None, []); else every file the seal lists, checked by its
    sha256 against the seal (a seal that cannot be read, or lists no file, is a problem too)."""
    p = os.path.join(jd, PIN_SEAL)
    if not os.path.exists(p):
        return None, []
    try:
        with open(p, encoding="utf-8") as f:
            seal = json.load(f)
    except (OSError, ValueError) as e:
        return {"unreadable": repr(e)}, ["%s unreadable: %r" % (p, e)]
    probs = []
    files = seal.get("files") if isinstance(seal, dict) else None
    if not files:
        probs.append("%s lists no file" % p)
    for rel, want in sorted((files or {}).items()):
        got = _sha256(os.path.join(jd, *rel.split("/")))
        if got is None:
            probs.append("pinned file %s missing" % rel)
        elif got != want:
            probs.append("pinned file %s sha256 %s, sealed %s" % (rel, got, want))
    return seal, probs


def ref_stats(orig, cache_dir):
    """The human reference: stats + DRC of the original board. Returns (dict, seconds spent).
    Pinned (JUDGE_MERGED 1.1, 1.8): when the judge dir (cache_dir's parent) holds the seal, the pinned ref_stats.json
    is read after its sha256 is checked against the seal; nothing is computed, and a missing, unsealed or changed file
    raises PinError. Not pinned (the pin job, the confirmation job, a dev run): the cache is reused, except on a board
    whose own .kicad_pro holds at least one DRC exclusion when the cache has no record of the project file its DRC used
    or another one than the function's (MERGED.md Q1 1.3); otherwise it is computed on a copy of the original beside
    the function's project file (ref.kicad_pro, ref.kicad_dru), and it records that file's sha256 (ref_project_sha256),
    the treatment and the number of exclusions emptied. The Freerouting cache (runs\\fr_pcbworld) is never read (1.1)."""
    import evaluate
    import kpro
    t0 = time.time()
    path = os.path.join(cache_dir, "ref_stats.json")
    jd = os.path.dirname(os.path.abspath(cache_dir))
    seal, _ = pin_check(jd)
    if seal is not None:
        rel = os.path.relpath(os.path.abspath(path), jd).replace(os.sep, "/")
        want = (seal.get("files") or {}).get(rel)
        got = _sha256(path)
        if not want or got != want:
            raise PinError("pinned reference %s: sha256 %s, sealed %s (JUDGE_MERGED 1.8; the reference is never "
                           "computed in a pinned judge dir)" % (path, got, want))
        with open(path, encoding="utf-8") as f:
            return json.load(f), 0.0
    os.makedirs(cache_dir, exist_ok=True)
    pro = os.path.splitext(orig)[0] + ".kicad_pro"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            ref = json.load(f)
        if not kpro.exclusions(pro) or ref.get("ref_project_sha256") == kpro.function_sha256(pro):
            return ref, 0.0
    local = os.path.join(cache_dir, "ref.kicad_pcb")
    shutil.copyfile(orig, local)
    proj = copy_project(orig, cache_dir, "ref", judge_dir=jd)
    ref = evaluate.board_stats(local, workdir=cache_dir, step="ref_stats")
    d = os.path.join(cache_dir, "refdrc")
    os.makedirs(d, exist_ok=True)
    drc = evaluate.run_drc(local, workdir=d, step="ref_drc")
    ref["drc_errors"] = drc["drc_errors"]
    ref["drc_unconnected"] = drc["unconnected"]
    ref["drc_by_type"] = drc["by_type"]
    ref["drc_route_by_type"] = drc["route_by_type"]
    ref["drc_capped_types"] = drc["capped_types"]
    ref["ref_project_sha256"] = proj["pro_sha256"]
    ref["ref_project_treatment"] = kpro.TREATMENT
    ref["drc_exclusions_emptied"] = proj["exclusions_emptied"]
    ref.pop("net_wl_mm", None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ref, f, indent=1)
    return ref, time.time() - t0


TRIM_SOURCES = ("pcbr-opt-human", "empty")   # JUDGE_MERGED X2.1, X2.4: the only sources of wl_ref_trim_mm


def ref_fields(ref, jd):
    """The row's reference fields (the judged values of JUDGE_MERGED 1.2, named as the row names them) from the
    reference's ref_stats and the judge dir's human_trim.routes: vias_ref, wl_ref_mm (raw, reported only), wl_ref_trim_mm
    with wl_ref_trim_src, ref_unconnected, ref_drc_by_type, ref_drc_route_by_type (None when missing: never read as
    empty), ref_drc_capped_types. X2: the trimmed length is `STAT wl_nm` of human_trim.routes (pcbr opt in human mode),
    to 4 decimals; a human board with no copper has 0 with source "empty"; no other source (no python estimate, no
    raw length): without it wl_ref_trim_mm is None and C3 is not checked (X2.3). The pin tool fills a pin's judged values
    with this function, so a pinned row's fields are the manifest's."""
    hst = routes_stats(os.path.join(jd, "human_trim.routes"))
    wl_ref = ref.get("wirelength_mm")
    if wl_ref is not None and float(wl_ref) == 0.0:
        trim, src = 0.0, "empty"
    elif "wl_nm" in hst:
        trim, src = round(int(hst["wl_nm"]) * 1e-6, 4), "pcbr-opt-human"
    else:
        trim, src = None, None
    return {"vias_ref": ref.get("vias"), "wl_ref_mm": None if wl_ref is None else round(wl_ref, 1),
            "wl_ref_trim_mm": trim, "wl_ref_trim_src": src,
            "ref_unconnected": ref.get("drc_unconnected", ref.get("unconnected")),
            "ref_drc_by_type": ref.get("drc_by_type"), "ref_drc_route_by_type": ref.get("drc_route_by_type"),
            "ref_drc_capped_types": ref.get("drc_capped_types")}


def routes_stats(path):
    st = {}
    if path and os.path.exists(path):
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if len(t) >= 3 and t[0] == "STAT":
                    st[t[1]] = t[2]
    return st


REF_STEPS = ("ref_stats", "ref_drc")   # the reference's KiCad steps: their seconds are in ref_s, not in t_signoff_s


def signoff_failed_s(steps):
    """t_signoff_failed_s (JUDGE_MERGED 2.6, 2.7): the failed seconds of the sign-off's own steps, without the
    reference's (REF_STEPS) and the hard-tier judge's records (kicad_step.JUDGE_SIDE_WHERES, told by `where`: its `drc`
    is the sign-off's own name too)"""
    import kicad_step
    return round(sum(r["failed_s"] for r in steps
                     if r["step"] not in REF_STEPS and r.get("where") not in kicad_step.JUDGE_SIDE_WHERES), 2)


def signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """`judge_dir`: where the judge-side files live (human_trim.routes, human_stats.json, the reference in <judge
    dir>\\ref). Leak-free S0 (A's guard, ingest.py 063864e) writes them to ingest.judge_dir_for(wd), outside the
    router's work dir; default wd (PCBR_HUMAN_REF=1 layout). A judge dir with the pin's seal is read only from its
    pinned files (JUDGE_MERGED 1.8; a file that does not match the seal raises PinError); no ref_cache / ref_from
    argument (1.1). `where`: this sign-off's label in its KiCad step records (pipeline.py: S6,
    S6 repair <k>, cand <generator>, cand <generator> repair <k>); the records' log is <wd>\\kicad_steps.jsonl. Every exception raised here carries the step
    records made so far (.kicad_steps) and `where` (.signoff_where)."""
    import kicad_step
    with kicad_step.context(where, log=os.path.join(wd, "kicad_steps.jsonl")) as steps:
        try:
            return _signoff(wd, orig, routes_path, time_s, out, judge_dir, steps)
        except Exception as e:
            try:
                e.kicad_steps = list(steps)
                e.signoff_where = where
            except Exception:  # noqa: BLE001  (an exception type without attributes keeps its own)
                pass
            raise


def _signoff(wd, orig, routes_path, time_s, out, judge_dir, steps):
    import evaluate
    import kicad_step
    import pcbr_io
    from kicad_env import KICAD_PY
    jd = judge_dir or wd
    seal, probs = pin_check(jd)
    if probs:
        raise PinError("pin check of %s: %s (JUDGE_MERGED 1.8)" % (jd, "; ".join(probs)))
    t0 = time.time()
    routes_path = routes_path or os.path.join(wd, "opt.routes")
    board_pcbr = os.path.join(wd, "board.pcbr")
    # JUDGE_MERGED 5.7: the sha256 of the routes file and the board file this sign-off reads (the checker compares
    # them with the copper the run kept)
    routes_sha, board_sha = _sha256(routes_path), _sha256(board_pcbr)
    board = pcbr_io.read_board(board_pcbr)
    routes = pcbr_io.read_routes(routes_path)
    apply_json = os.path.join(wd, "apply.json")
    with open(apply_json, "w", encoding="utf-8") as f:
        json.dump(pcbr_io.routes_to_apply_json(routes, board), f)
    bare = os.path.join(wd, "bare.kicad_pcb")
    # the bare board loads with the original rules (zone refill uses them): bare.kicad_pro through the one function and
    # bare.kicad_dru as a byte copy, written fresh on every row, replacing what the work dir holds (MERGED.md Q1 1.4,
    # 1.5); a board with no .kicad_pro: from the judge dir's pinned own.kicad_pro (RULES_GAPS 11-16 16:5x (iii))
    copy_project(orig, wd, os.path.splitext(os.path.basename(bare))[0], judge_dir=jd)
    out_pcb = os.path.join(wd, "out.kicad_pcb")
    stats_json = os.path.join(wd, "out_stats.json")
    for p in (out_pcb, stats_json):
        if os.path.exists(p):
            os.remove(p)
    kicad_step.run("apply", [KICAD_PY, os.path.abspath(__file__), "--kicad-apply", bare, apply_json, out_pcb, stats_json],
                   reports=(out_pcb, stats_json), watch=(wd,), timeout=600)
    proj = copy_project(orig, wd, "out", judge_dir=jd)   # the C2 DRC's project file (MERGED.md Q1 1.3; RULES_GAPS (iii))
    with open(stats_json, encoding="utf-8") as f:
        st = json.load(f)
    t_apply = time.time() - t0

    ref, ref_s = ref_stats(orig, os.path.join(jd, "ref"))
    rf = ref_fields(ref, jd)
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
    # the reference fields from the one function (the pin's judged values under a pin, JUDGE_MERGED 1.8); vias_ref and
    # wl_ref_mm replace evaluate.score's copies of the same values
    row.update({k: rf[k] for k in ("vias_ref", "wl_ref_mm")})
    # C2's DRC part through the one function, harness\evaluate.py excess_by_type (JUDGE_MERGED X1.7): a missing
    # routing split on either side leaves it not checked (excess_drc None; never read as 0), capped types by X1.5
    # M50 / X1.5: with the rules beside our board at its DRC (score's drc_rule_severity)
    x = evaluate.excess_by_type({"by_type": row.get("drc_by_type"), "route_by_type": row.get("drc_route_by_type"),
                                 "rule_severity": row.get("drc_rule_severity")},
                                {"by_type": rf["ref_drc_by_type"], "route_by_type": rf["ref_drc_route_by_type"]})
    row["excess_by_type"] = x["excess_by_type"]
    row["excess_drc"] = None if x["split_missing"] else x["excess"]
    row["excess_not_comparable"] = x["not_comparable"]
    row["excess_split_missing"] = x["split_missing"]
    # X15.2: the sign-off's own C2 (DRC part) and all4 are written under the _pipeline names; the row's c2_drc_clean
    # and all4 are bench.set_verdict_fields' only
    row["c2_drc_clean_pipeline"] = bool(x["c2"])
    row["drc_errors_raw"] = row.get("drc_errors")
    row["ref_drc_errors"] = ref.get("drc_errors")
    for k in ("ref_drc_by_type", "ref_drc_route_by_type", "ref_drc_capped_types", "ref_unconnected"):
        row[k] = rf[k]
    row["drc_exclusions_emptied"] = proj["exclusions_emptied"]   # MERGED.md Q1 1.8: reported, never judged
    row["signoff_routes_sha256"] = routes_sha
    row["signoff_board_pcbr_sha256"] = board_sha
    row["ref_pin"] = ({"pin_id": seal.get("pin_id"), "manifest_sha256": seal.get("manifest_sha256")}
                      if seal is not None else None)
    row["layers"] = ref.get("copper_layers")
    row["pads"] = ref.get("pads")
    row["apply_missing_nets"] = st.get("apply_missing_nets")
    row["kicad_steps"] = list(steps)   # this sign-off's KiCad steps in run order, the reference's included (design 1.9)
    row["kicad_retried"] = any(len(r["tries"]) > 1 for r in steps)

    # criterion 3, like-for-like (Amendment A5 / CAMPAIGN D7): our trimmed copper against the human
    # copper trimmed by the same rule; raw and centre-terminated numbers reported next to it
    # (X2: the pinned human_trim.routes is the one source, through ref_fields; no fallback chain)
    ost = routes_stats(routes_path)
    wl_ref = ref["wirelength_mm"]
    row["wl_ref_trim_src"] = rf["wl_ref_trim_src"]
    row["wl_ref_trim_mm"] = rf["wl_ref_trim_mm"]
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
    row["c3_vias"] = rf["vias_ref"] is not None and st["vias"] <= rf["vias_ref"]
    # X2.2: the two lengths compared as the row prints them (4 decimals each); 1e-6 mm is a float guard only. No
    # trimmed human length: not checked (None), and C3 does not hold (X2.3)
    row["c3_wl"] = (None if row["wl_ref_trim_mm"] is None
                    else row["wl_exact_mm"] <= row["wl_ref_trim_mm"] + 1e-6)
    row["c3_vias_wl"] = bool(row["c3_vias"] and row["c3_wl"])
    row["c3_raw"] = row["c3_vias"] and wl <= wl_ref + 1e-6
    wl_ref_c = row.get("wl_ref_center_mm") or wl_ref
    row["c3_center"] = row["c3_vias"] and ("wl_center_mm" in row) and row["wl_center_mm"] <= wl_ref_c + 1e-6
    row["opt_stats"] = {k: v for k, v in ost.items() if not k.startswith("log")}
    row["t_signoff_s"] = round(time.time() - t0 - ref_s, 2)
    row["t_apply_s"] = round(t_apply, 2)
    row["t_drc_s"] = round(t_drc, 2)
    row["t_ref_judge_s"] = round(ref_s, 2)
    # ruling 1: the failed attempts, checks and waits stay in t_apply_s / t_drc_s / t_signoff_s and so in time_s, as
    # before; their seconds are recorded here too (the reference's are inside t_ref_judge_s)
    row["t_signoff_failed_s"] = signoff_failed_s(steps)
    if time_s is not None:
        row["time_s"] = round(time_s + row["t_signoff_s"], 2)
    row["c5_time"] = row.get("time_s") is not None and row["time_s"] <= 3600
    row["c5_m1"] = row.get("time_s") is not None and row["time_s"] <= 60
    row["c1_complete"] = row["unconnected"] == 0
    row["all4_pipeline"] = bool(row["c1_complete"] and row["c2_drc_clean_pipeline"] and row["c3_vias_wl"] and row["c5_time"])
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(row, f, indent=1)
    return row


TOOLS = os.path.normpath(os.path.join(HERE, "..", "..", "tools"))
M3_CACHE = os.path.join(plat.DATA, "runs", "pcbr_m3", "human_zoneconn")


def zoneconn(board_path, spec, out_json, lock=None):
    """zone-net pad clusters of a KiCad board (kicad_zoneconn in KiCad's python; the export is the KiCad step
    zone_export)"""
    import kicad_step
    from kicad_env import KICAD_PY
    spec_json = out_json + ".spec.json"
    exp_json = out_json + ".copper.json"
    with open(spec_json, "w", encoding="utf-8") as f:
        json.dump(spec, f)
    t0 = time.time()
    if lock is not None:
        with lock():
            kicad_step.run("zone_export", [KICAD_PY, os.path.abspath(__file__), "--kicad-zone-export", board_path, spec_json, exp_json], reports=(exp_json,), timeout=1800)
    else:
        kicad_step.run("zone_export", [KICAD_PY, os.path.abspath(__file__), "--kicad-zone-export", board_path, spec_json, exp_json], reports=(exp_json,), timeout=1800)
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
    the refilled board and on the human's ref_refill (cached) -> the four M3 numbers. Crash retry (RULES_GAPS 11-16
    17:10; coordinator 17:48): all of it runs inside kicad_step.context(judge_hard.KICAD_STEP_NAMES["m3"]), so its own
    KiCad steps (apply_nofill, zone_export) carry where "M3" and the hard-tier judge's keep the judge's own; the label
    comes from the judge's constant only, so a judge_hard without it (no crash-retry patch 05) stops here, before any
    KiCad step."""
    import kicad_step
    sys.path.insert(0, TOOLS)
    import judge_hard
    with kicad_step.context(judge_hard.KICAD_STEP_NAMES["m3"]):
        return _power_signoff(wd, routes_path, planes_json, outdir, slug=slug, plan_s=plan_s, lock=lock, log=log)


def _power_signoff(wd, routes_path, planes_json, outdir, slug=None, plan_s=None, lock=None, log=print):
    """power_signoff's work, inside its M3 context"""
    import pcbr_io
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

    import kicad_step
    from kicad_env import KICAD_PY
    kicad(lambda: kicad_step.run("apply_nofill", [KICAD_PY, os.path.abspath(__file__), "--kicad-apply-nofill", bare, apply_json, out_pcb, stats_json], reports=(out_pcb, stats_json), watch=(outdir,), timeout=1800))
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
    ap.add_argument("--time-s", type=float)
    ap.add_argument("--out")
    ap.add_argument("--judge-dir", help="judge-side files (human_trim.routes, human_stats.json, ref\\); default the work dir")
    a = ap.parse_args(argv[1:])
    row = signoff(os.path.abspath(a.workdir), os.path.abspath(a.orig), a.routes, a.time_s,
                  a.out or os.path.join(a.workdir, "row.json"), judge_dir=a.judge_dir)
    print(json.dumps({k: row.get(k) for k in ("completion", "unconnected", "excess_drc", "vias", "vias_ref",
                                             "wl_mm", "wl_ref_mm", "wl_ref_trim_mm", "c3_vias_wl", "all4_pipeline")}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
