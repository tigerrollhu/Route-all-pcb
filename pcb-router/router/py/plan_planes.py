"""S1 plane connections: the P-MILP of ARCH §4.2 (capacitated facility location, HiGHS). Owner: D.

  venv python plan_planes.py <workdir> [--out planes.routes] [--pcbr pcbr.exe] [--json planes.json]
  venv python plan_planes.py <workdir> --judge-dir JD [--json planes_human.json]   (judge side, signoff --power)

Workdir = S0's ingest output (board.pcbr with the bare-board FILL polygons). Writes `planes.routes` (STAGE
planes: plane via stacks and octilinear stubs, flag F = fixed pre-route) and `planes.json` (units, misses,
sharing limits, MILP statistics, times; the array balls and array bboxes for the sign-off). Leak-free
(default, MERGED.md P1): the planner opens no human file and planes.json's `human` is None; the counts
against the human board (`human`: zone vias outside the arrays, ball / pad / track kinds, zone track mm)
are the judge's own call, `--judge-dir JD` on the human copper in JD (signoff.power_signoff runs it).
PCBR_HUMAN_REF=1: human.routes / human_stats.json from the work dir, as before (measurement only).

Model (ARCH §4.2; K3 = design\\K3.md is the same model with straight stubs):
- demand units: per zone net, union-find over its pads and bare-fill polygons (pad joins a fill on a
  layer where the copper intersects; THT pads on every layer); root = the component with the largest
  fill area on plane layers; every other component with a pad is a unit, need 1 (one pad) or
  ceil(pads/4) (island). Array balls (pads of footprints whose pads form a grid of >= 16; M4) are
  excluded.
- facilities: via stacks at sites around each pad (8 octilinear rays x 2 distances: the first distance
  where the land clears the same-net mask apertures and the stack passes the via test, and one 0.1 mm
  pitch further), the pad centre (via-in-pad footprints), the midpoint of two same-net needy pads, and
  every site of another unit of the net within R_n; a stack must reach a layer where the site lies in
  the root fill eroded by 0.2 mm. Free: stub to a root pad of the net on the pad layer, stub to the
  nearest point of the eroded root fill on the pad layer. Stubs are octilinear (one segment, or
  diagonal + straight in either order) at the class's routing profile, legal against every static.
  Units without any facility at R_n are searched again at 3 R_n (capped at 7.5 mm).
- MILP per component (shared sites / conflicts): need rows with a penalised miss, x <= y, sum x <= K_n y,
  via-via / stub-stub / stub-via conflicts, objective lambda_v kappa + beta + stub length; HiGHS
  (scipy.optimize.milp) gap 0, node limit 2000 per component (a wall backstop at 10x 10 s / 30 s above 400
  binaries).
- validation: `pcbr check` (B's checker, every relation) on the result; facilities whose items are
  reported are banned and the MILP is solved again (at most 3 rounds); what is still reported is
  dropped (the unit becomes a miss).
- K_n = 2, R_n = 1.5 mm (D5) and lambda_v = 50 mm, or PCBR_LAMBDA_NM (leak-free default, interim). With
  PCBR_HUMAN_REF=1 (measurement only): K_n = clamp(human p95 pads per pad-serving via, 2, 4), R_n =
  clamp(human p90 pad-to-via track length, 1.0, 2.5) mm, per rule class with >= 20 such vias, else
  board-wide, else 2 / 1.5 mm (D5); lambda_v = clamp(WL_h / V_h, 1, 50) mm (§4.3).
"""
import argparse
import heapq
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np
import shapely
import shapely.ops
from shapely.geometry import LineString, Point, Polygon
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import dijkstra as cs_dijkstra

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402

MM = 1e6
ERODE = 0.2 * MM
FILL_PEN = float(os.environ.get("PCBR_PP_FILL_PEN", "3.0"))   # maze: extra cost factor over other zone nets' fill
RESID_NOROOT = os.environ.get("PCBR_PP_RESID_NOROOT", "1") != "0"   # residual S3 also joins zone nets with no root plane
SPOKE_STUBS = os.environ.get("PCBR_PP_SPOKE_STUBS", "1") != "0"   # same-net stubs on starved_thermal pads (THERMAL records)
KO_MARGIN = float(os.environ.get("PCBR_PP_KO_M", "0"))   # nm added to verify()'s knockouts (KiCad's outward arc approximation)
THERMAL_EXACT = os.environ.get("PCBR_PP_THERMAL_EXACT", "1") != "0"   # verify(): THERMAL spokes decide a pad's cut
NETTIE = os.environ.get("PCBR_PP_NETTIE", "1") != "0"   # net-tie copper exempt from copper clearance to its pads' nets
ISLAND_JOIN = os.environ.get("PCBR_PP_ISLAND_JOIN", "0") != "0"   # pad-less same-net pours joined to the root by a via (default off until measured)
GMASK_KO = os.environ.get("PCBR_PP_GMASK", "0") != "0"   # solder-mask graphic apertures closed to other nets' copper (default off until measured)
# FAR 0: also the unconnected pads that sit over their root plane (distance 0, no legal via: H02 NTxx, H20 C116.1,
# H22 U7.2) go to S3; before, `min(d) <= 0` kept them with the planner. RESID_D0, DANGLE and NECK are on by default
# since M3 run 20 (HT-10, all five M3 switches on, vs run 12: all five passes 5 -> 6, no board worse); =0 for the old
RESID_D0 = os.environ.get("PCBR_PP_RESID_D0", "1") != "0"
DANGLE_TRIM = os.environ.get("PCBR_PP_DANGLE", "1") != "0"   # maze tails with a free end taken out (run 16)
NECK = os.environ.get("PCBR_PP_NECK", "1") != "0"   # neck-down stubs for units with no facility (run 17)
NECK_LEN = float(os.environ.get("PCBR_PP_NECK_MM", "1.0")) * 1e6
# Leak-free by default (coordinator 11-14): no planning decision reads the human board. K_n, R_n are the fixed D5
# values and lambda_v the pipeline's 50 mm; the planner opens no human file (MERGED.md P1: the counts against the
# human board are plan(judge_dir=JD), the judge's call). PCBR_HUMAN_REF=1: the old K_n, R_n from the human's pads per
# via and pad-to-via length, lambda_v = clamp(WL_h / V_h, 1, 50) mm (measurement only).
HUMAN_REF = os.environ.get("PCBR_HUMAN_REF", "").strip() == "1"
# ---- interim, leak-free baseline (coordinator 11-14): fixed, board-independent values (D5's 2 pads per via,
# 1.5 mm; pipeline.py LAMBDA_FREE_MM); the real replacements come from the merged Fable direction
K_FREE, R_FREE_MM, LAMBDA_FREE_MM = 2, 1.5, 50.0
# MILP stopping rule (determinism, 11-14): a HiGHS node limit of MILP_NODES per component, gap 0; the wall limits
# tl / tl_big (10 / 30 s) are kept only as a backstop at MILP_BACKSTOP x and counted (planes.json milp_all[].backstops).
# The old rule stopped on the wall limit, so a component near it depended on machine load: leak-free H02's big
# component (1950-1961 binaries) needs 520-948 nodes and took 22-33 s per round on the PC (det_c1 / det_c2 / det_c3),
# around the 30 s limit; with the node limit every solve ends optimal, as on an idle machine, and both runs give the
# same planes.routes under different load and PYTHONHASHSEED. PCBR_PP_MILP_NODES=0: the old wall rule;
# PCBR_PP_MILP_TL: one wall limit for every component (measurements)
_MN = int(os.environ.get("PCBR_PP_MILP_NODES", "2000") or "0")
MILP_NODES = _MN if _MN > 0 else None
MILP_BACKSTOP = 10.0
TL_OVER = float(os.environ["PCBR_PP_MILP_TL"]) if os.environ.get("PCBR_PP_MILP_TL") else None
# PCBR_S1P_VIAMIN=1 (stripped; default off; 12-07): a via of this planner whose land lies wholly inside a BGA region with a
# VIAMIN row for its class and span (S0's PCBR_BGA_MINVIA=1) takes that padstack in via_row (sites and placed vias), as
# S1e's escapes do. EFRMD 12-07: 1,136 of S3's 1,983 dead pin groups have S1p copper within 0.6 mm, its BGA fanout vias
# being the class's (0.6 mm on H22 / H31 / H12, 0.8 on H19). Off: via_row as before.
S1P_VIAMIN = os.environ.get("PCBR_S1P_VIAMIN", "").strip() == "1"
# PCBR_S1P_ARRCAP=s3 (12-07; default off): the zone pads inside a non-module array box that are not its balls (the
# decoupling capacitors under a BGA) get no unit here, as the balls get none: their stub + via stacks took the via sites
# and channels the escapes need. Lane planner replay, EFRMD's 18 failing arrays: S1e sigma 608 with S1p's copper in
# the box, 357 without it, 496 without only the ball fanouts (H02 U1: 119 of 209 box groups touch no ball). The pads
# go to S3 (s1_chain.build_only parts 3 / 4: not joined, listed with an anchor) and S3 joins them to the plane
# (PLANETGT) in one negotiation with the escapes. Off: units as before.
# s3c (12-07): s3 + the zone pads of every two-pad footprint (decoupling caps anywhere: VM's S3 dead pin groups outside
# the arrays have zone copper near in 378 of 609); s3x: s3 + every zone pad (S1p plans no fanout at all).
ARRCAP = os.environ.get("PCBR_S1P_ARRCAP", "").strip()
ARRCAP_S3 = ARRCAP in ("s3", "s3c", "s3x")
# PCBR_S1P_WALLAWARE=<rounds> (12-07; default off; plan() after the check loop): S3's wall flood decides which of our vias
# and stubs wall signal pins in. WA_NEAR: an item of ours within this of a walled pad's copper is banned; WA_BUDGET_S: no
# wall round starts past this many seconds of the planner (S1P_LIMIT_S is 600); WA_CAP: the flood's pops per group.
WA_NEAR = float(os.environ.get("PCBR_S1P_WA_NEAR_MM", "0.6")) * MM
WA_BUDGET_S = float(os.environ.get("PCBR_S1P_WA_BUDGET_S", "330"))
WA_CAP = int(os.environ.get("PCBR_S1P_WA_CAP", "20000"))
WA_THREADS = int(os.environ.get("PCBR_S1P_WA_THREADS", "4"))
WA_MILP = os.environ.get("PCBR_S1P_WA_MILP", "1").strip() != "0"   # the MILP rounds (bans + re-solve); 0: maze only
WA_MAZE = os.environ.get("PCBR_S1P_WA_MAZE", "").strip() in ("1", "2")   # run_maze drops routes that wall pins in
WA_REROUTE = os.environ.get("PCBR_S1P_WA_MAZE", "").strip() == "2"       # ... and routes them again around a halo
WA_HALO = float(os.environ.get("PCBR_S1P_WA_HALO_MM", "0.35")) * MM     # the walled pad's copper grown by this


def wall_dead(pcbr, wd, pre):
    """S3's wall flood (`pcbr detail` with PCBR_S3_WALLONLY, the planner's env otherwise) on wd's board with the
    routes `pre` as fixed copper (None: the bare board) -> the set of dead (net, pad) groups, None on a failed run."""
    out = os.path.join(wd, "planes_wall.routes")
    if os.path.exists(out):
        os.remove(out)
    env = dict(os.environ, PCBR_S3_WALLONLY=str(WA_CAP), PCBR_S3_WALL="1")
    cmd = [pcbr, "detail", os.path.join(wd, "board.pcbr"), out, "--threads", str(WA_THREADS), "--time-limit", "120"]
    if pre:
        cmd += ["--pre", pre]
    try:
        subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=240)
    except subprocess.TimeoutExpired:
        return None
    if not os.path.exists(out):
        return None
    dead, ok = set(), False
    with open(out, encoding="ascii", errors="replace") as fh:
        for ln in fh:
            if ln.startswith("STAT wallonly_cap "):
                ok = True
            elif ln.startswith("STAT wall_") and "," in ln:
                f = ln.split(None, 2)[2].strip().split(",")
                if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
                    dead.add((int(f[0]), int(f[1])))
    os.remove(out)   # our own scratch file: no later stage reads it
    return dead if ok else None


def wall_bans(walled, pads, pad_core, routes, owner_t, owner_v):
    """Our items of another net within WA_NEAR of a walled group's pad copper -> (facilities, sites) to ban."""
    add_f, add_s = set(), set()
    if not walled:
        return add_f, add_s
    geo = []
    for (net, pid) in walled:
        if not (0 <= pid < len(pads)):
            continue
        gs = [g.buffer(r) if r > 0 else g for L in pads[pid]["layers"] for (g, r) in pad_core.get((pid, L), [])]
        if not gs:
            gs = [Point(pads[pid]["x"], pads[pid]["y"])]
        geo.append((net, shapely.ops.unary_union(gs)))
    for (net, g) in geo:
        for k, v in enumerate(routes["vias"]):
            o = owner_v[k]
            if v["net"] == net or isinstance(o, tuple):
                continue
            if g.distance(Point(v["x"], v["y"])) - v["dia"] / 2.0 <= WA_NEAR:
                add_s.add(o)
        for k, t in enumerate(routes["tracks"]):
            if t["net"] == net:
                continue
            if g.distance(LineString([t["a"], t["b"]])) - t["width"] / 2.0 <= WA_NEAR:
                add_f.add(owner_t[k])
    return add_f, add_s
# beyond this from plane copper (outside the arrays) an unconnected pad is S3's (residual connection). 0 =
# every one (M3 run 12, 11-14: H07 3 -> 0 unconnected outside the arrays, the other 7 of HT-10 unchanged, vs 25)
FAR = float(os.environ.get("PCBR_PP_FAR_MM", "0")) * MM
PITCH = 0.1 * MM
STEP = 25000
DEBUG = os.environ.get("PCBR_PP_DEBUG", "")   # "REF:PAD": trace the site search of that pad
PCBR_DEFAULT = os.path.join(os.path.dirname(HERE), "rs", "target", "release", "pcbr.exe")


def ring_poly(rings):
    if not rings or len(rings[0]) < 3:
        return None
    p = Polygon(rings[0], [r for r in rings[1:] if len(r) >= 3])
    if not p.is_valid:
        p = p.buffer(0)
    return p


def core_of(sh):
    """(core geometry, radius) of a FORMAT.md shape; distances between cores are exact."""
    k = sh[0]
    if k == "C":
        return Point(sh[1], sh[2]), float(sh[3])
    if k == "K":
        ax, ay, bx, by, r = sh[1:]
        if (ax, ay) == (bx, by):
            return Point(ax, ay), float(r)
        return LineString([(ax, ay), (bx, by)]), float(r)
    if k == "P":
        return Polygon(sh[2]), float(sh[1])
    if k == "G":
        return ring_poly(sh[2]), float(sh[1])
    raise ValueError(k)


def read_crules(path):
    """clearance CRULEs of board.pcbr (FORMAT.md item 10): [(k, layerset or None, min, [terms])], term =
    ((a_cls, a_lits), (b_cls, b_lits)) with cls None (= *) or a set of class ids and lits None or a list"""
    rules, terms = {}, {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("CRULE "):
                t = ln.split()
                if t[2] == "clearance" and t[4] != "-":
                    rules[int(t[1])] = (None if t[3] == "*" else {int(x) for x in t[3].split(",")}, int(t[4]))
            elif ln.startswith("CTERM "):
                t = ln.split()

                def side(c, lits):
                    return (None if c == "*" else {int(x) for x in c.split(",")}, None if lits == "*" else lits.split(","))
                terms.setdefault(int(t[1]), []).append((side(t[2], t[3]), side(t[4], t[5])))
    return [(k, ls, mn, terms.get(k, [])) for k, (ls, mn) in sorted(rules.items())]


def side_holds(spec, cls, kinds):
    """a CTERM side for an item of class cls and kinds (set of K literals); R literals are taken as true either way
    (conservative: a clearance rule that may match counts)"""
    c, lits = spec
    if c is not None and cls not in c:
        return False
    for lit in lits or []:
        neg = lit.startswith("!")
        body = lit[1:] if neg else lit
        if body.startswith("K") and ((body[1:] in kinds) == neg):
            return False
    return True


class Layer:
    """Static copper of one layer: cores, radii, nets, own clearances, owning pad; STRtree."""

    def __init__(self):
        self.g, self.r, self.net, self.clr, self.hclr, self.pad, self.tie = [], [], [], [], [], [], []

    def add(self, g, r, net, clr, pad, hclr=0, tie=None):
        """tie: the nets a net-tie footprint's copper graphic needs no copper clearance to (FORMAT.md item 14;
        hole clearance still applies)"""
        if g is None or g.is_empty:
            return
        self.g.append(g)
        self.r.append(r)
        self.net.append(net)
        self.clr.append(clr)
        self.hclr.append(hclr)
        self.pad.append(pad)
        self.tie.append(tie)

    def build(self):
        self.g = np.array(self.g, dtype=object)
        self.r = np.array(self.r, dtype=float)
        self.net = np.array(self.net, dtype=int)
        self.clr = np.array(self.clr, dtype=float)
        self.hclr = np.array(self.hclr, dtype=float)
        self.pad = np.array(self.pad, dtype=int)
        self.has_tie = NETTIE and any(t for t in self.tie)
        tie = np.empty(len(self.tie), dtype=object)
        tie[:] = self.tie
        self.tie = tie
        self.tree = shapely.STRtree(self.g) if len(self.g) else None
        self.rmax = float(self.r.max()) if len(self.r) else 0.0
        self.cmax = float(max(self.clr.max(), self.hclr.max())) if len(self.clr) else 0.0

    def append_built(self, g, r, net, clr, pad, hclr=0, tie=None):
        """add one item after build() (island-join vias); the tree is rebuilt"""
        one = np.empty(1, dtype=object)
        one[0] = g
        self.g = np.concatenate([self.g, one]) if len(self.g) else one
        self.r = np.append(self.r, float(r))
        self.net = np.append(self.net, int(net)).astype(int)
        self.clr = np.append(self.clr, float(clr))
        self.hclr = np.append(self.hclr, float(hclr))
        self.pad = np.append(self.pad, int(pad)).astype(int)
        t1 = np.empty(1, dtype=object)
        t1[0] = tie
        self.tie = np.concatenate([self.tie, t1]) if len(self.tie) else t1
        self.tree = shapely.STRtree(self.g)
        self.rmax = float(self.r.max())
        self.cmax = float(max(self.clr.max(), self.hclr.max()))

    def tied(self, idx, net):
        """mask over idx: net-tie copper that net `net` may touch"""
        if not self.has_tie or len(idx) == 0:
            return np.zeros(len(idx), dtype=bool)
        return np.array([bool(t) and net in t for t in self.tie[idx]], dtype=bool)

    def conflicts(self, q, rq, cq, net, same_net_ok=True, hole=None, floor=None):
        """statics closer to q (radius rq, clearance cq) than their clearance; hole = (drill radius,
        hole clearance) also tests the drill against the copper (KiCad hole_clearance, other nets); floor = per-item
        clearance floor from custom rules (crule_floor)"""
        if self.tree is None:
            return []
        fmax = float(floor.max()) if floor is not None and len(floor) else 0.0
        d = max(cq, self.cmax, fmax, hole[1] if hole else 0) + rq + self.rmax
        idx = self.tree.query(q, predicate="dwithin", distance=d)
        if len(idx) == 0:
            return []
        if same_net_ok:
            idx = idx[(self.net[idx] != net) | (self.net[idx] == 0)]
            if len(idx) == 0:
                return []
        cl_ = np.maximum(self.clr[idx], cq) if floor is None else np.maximum(np.maximum(self.clr[idx], cq), floor[idx])
        need = cl_ + rq + self.r[idx]
        tm = self.tied(idx, net) if same_net_ok else None
        if tm is not None and tm.any():
            need = np.where(tm, -np.inf, need)
        if hole is not None:
            need = np.maximum(need, np.maximum(self.hclr[idx], hole[1]) + hole[0] + self.r[idx])
        dist = shapely.distance(self.g[idx], q)
        return idx[dist < need - 1.0]


def percentile(v, p):
    if not v:
        return None
    return float(np.percentile(np.array(v, dtype=float), p))


def raster_hit(parts, pts, shape):
    """grid cells (points pts, reshaped to shape) inside any of the geometries: bulk STRtree query, no union"""
    hit = np.zeros(len(pts), dtype=bool)
    if parts:
        idx = shapely.STRtree(parts).query(pts, predicate="intersects")
        hit[idx[0]] = True
    return hit.reshape(shape)


def oct_paths(a, b):
    """octilinear paths a -> b: one segment, or diagonal-then-straight / straight-then-diagonal."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 or dy == 0 or abs(dx) == abs(dy):
        return [[a, b]]
    d = min(abs(dx), abs(dy))
    sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
    m1 = (a[0] + sx * d, a[1] + sy * d)
    m2 = (b[0] - sx * d, b[1] - sy * d)
    return [[a, m1, b], [a, m2, b]]


def plan(wd, out_routes, out_json, pcbr=None, log=print, tl=10.0, tl_big=30.0, rounds=3, judge_dir=None):
    """`judge_dir` set: the judge's own call (MERGED.md P1). It reads the human copper there, writes planes.json's
    counts against the human board (`human`) to `out_json` and returns before any planning; no routes are written.
    Leak-free router call (default): no human file is opened and `human` is None. PCBR_HUMAN_REF=1: the human copper
    and stats from wd, as before the leak fix (measurement only)."""
    T0 = time.time()
    tm = {}
    b = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    hd = judge_dir if judge_dir else (wd if HUMAN_REF else None)
    if hd:
        hr = pcbr_io.read_routes(os.path.join(hd, "human.routes"))
        hs = json.load(open(os.path.join(hd, "human_stats.json"), encoding="utf-8"))
    else:
        hr, hs = {"vias": [], "tracks": []}, None
    tm["read_s"] = time.time() - T0
    nl = len(b["layers"])
    role = [L["role"] for L in b["layers"]]
    plane_layers = [i for i in range(nl) if role[i] == "P"]
    nets = b["nets"]
    zone_net = {z["net"] for z in b["zones"] if z["net"] > 0}
    pads = b["pads"]
    fps = b["fps"]
    out = {"board": b["name"], "layers": nl, "plane_layers": plane_layers, "zone_nets": len(zone_net)}
    HCLR = float(b["rules"].get("hole_clearance", 0))

    # ---------- arrays ----------
    by_fp = {}
    for i, p in enumerate(pads):
        if p["attr"] in ("smd", "conn"):
            by_fp.setdefault(p["fp"], []).append(i)
    arrays = []
    ball = np.zeros(len(pads), dtype=bool)
    for fid, ids in by_fp.items():
        if len(ids) < 16:
            continue
        rot = -math.radians(fps[fid]["rot_mdeg"] / 1000.0)
        cx, cy = fps[fid]["x"], fps[fid]["y"]
        xs, ys = [], []
        for i in ids:
            dx, dy = pads[i]["x"] - cx, pads[i]["y"] - cy
            xs.append(round((dx * math.cos(rot) - dy * math.sin(rot)) / 10000.0))
            ys.append(round((dx * math.sin(rot) + dy * math.cos(rot)) / 10000.0))
        ncol, nrow = len(set(xs)), len(set(ys))
        if ncol >= 4 and nrow >= 4 and len(ids) >= 0.5 * ncol * nrow:
            gs = [core_of(c["shape"]) for i in ids for c in pads[i]["cu"]]
            bb = shapely.bounds(shapely.buffer(np.array([g for g, _ in gs], dtype=object), np.array([r for _, r in gs])))
            box = (float(bb[:, 0].min()), float(bb[:, 1].min()), float(bb[:, 2].max()), float(bb[:, 3].max()))
            arrays.append({"ref": fps[fid]["ref"], "fid": fid, "pads": len(ids), "grid": [ncol, nrow], "bbox": box})
            for i in ids:
                ball[i] = True

    # ---------- statics ----------
    lay = [Layer() for _ in range(nl)]
    pad_core = {}
    for i, p in enumerate(pads):
        for c in p["cu"]:
            g, r = core_of(c["shape"])
            lay[c["layer"]].add(g, r, c["net"], c["clr"], i, c["hclr"])
            pad_core.setdefault((i, c["layer"]), []).append((g, r))
    # net-tie footprints (FORMAT.md item 14): their copper graphics need no copper clearance to the nets of their
    # pads (H02's NTxx sense ties: the 0.127 mm tie copper touches both pads, so as net-0 copper it shut every via
    # and stub out of them)
    tie_nets = {}
    for i, p in enumerate(pads):
        if b["fps"][p["fp"]].get("nettie"):
            tie_nets.setdefault(p["fp"], set()).add(p["net"])
    for c in b["graphics"]:
        g, r = core_of(c["shape"])
        tn = tie_nets.get(c.get("oid"))
        lay[c["layer"]].add(g, r, c["net"], c["clr"], -1, c["hclr"], tie=frozenset(tn) if tn else None)
    # solder-mask apertures drawn as graphics (GMASK, FORMAT.md item 26): our copper of another net than the
    # aperture's owner (the lowest net of the static copper within mask_to_copper of it) bridges in KiCad's mask
    # test (H02: a 33.5 mm +3V3 maze track under the 'Kintex 410T devboard' / 'Rev. 1.1.2' / REF1 openings). The
    # aperture goes in as static copper of the owner's net (-2 = no owner: closed to every net), clearance
    # mask_to_copper.
    n_gm = 0
    if GMASK_KO and b.get("gmasks"):
        m2c = float(b["rules"].get("mask_to_copper", 0))
        stat_by_L = {}
        for (i, L), lst in pad_core.items():
            for (g, r) in lst:
                stat_by_L.setdefault(L, []).append((g.buffer(r) if r > 0 else g, pads[i]["net"]))
        for c in b["graphics"]:
            if c["net"] > 0:
                g, r = core_of(c["shape"])
                stat_by_L.setdefault(c["layer"], []).append((g.buffer(r) if r > 0 else g, c["net"]))
        trees = {L: shapely.STRtree([g for g, _ in v]) for L, v in stat_by_L.items() if v}
        for gm in b["gmasks"]:
            L = gm["layer"]
            g, r = core_of(gm["shape"])
            if g is None or g.is_empty:
                continue
            ap = g.buffer(r) if r > 0 else g
            owner = -2
            if L in trees:
                hits = trees[L].query(ap, predicate="dwithin", distance=m2c + 1)
                ns = sorted({stat_by_L[L][h][1] for h in hits.tolist() if stat_by_L[L][h][1] > 0})
                if ns:
                    owner = ns[0]
            lay[L].add(g, r, owner, m2c, -1, 0)
            n_gm += 1
    for L in lay:
        L.build()
    holes = Layer()
    for h in b["holes"]:
        g, r = core_of(h["shape"])
        holes.add(g, r, h["net"], h["h2h"], h["pid"])
    holes.build()
    hole_hclr = np.array([h["hclr"] for h in b["holes"]], dtype=float) if b["holes"] else np.zeros(0)
    edges = Layer()
    for e in b["edges"]:
        g, r = core_of(e)
        edges.add(g, r, 0, 0, -1)
    edges.build()
    # custom clearance rules (CRULE, FORMAT.md item 10): per static item a floor for our track / via of a class
    # (H13: `pad_clearance` 127 um to SMD pads against their 90 um own clearance; 46 maze routes were dropped by
    # `pcbr check`). Conservative: every clearance rule that may match the pair counts, the largest min wins.
    crules = read_crules(os.path.join(wd, "board.pcbr"))
    crule_cache = {}

    def crule_floor(L, kind, cls):
        key = (L, kind, cls)
        if key in crule_cache:
            return crule_cache[key]
        Ly = lay[L]
        fl = np.zeros(len(Ly.g))
        rl = [(mn, tms) for (k, ls, mn, tms) in crules if ls is None or L in ls]
        if rl and len(Ly.g):
            me = (cls, {kind})
            memo = {}
            for j in range(len(Ly.g)):
                p = int(Ly.pad[j])
                if p >= 0:
                    a = pads[p]["attr"]
                    kinds = frozenset({"pad", a} | ({"smd"} if a == "conn" else set()))
                    icls = nets[pads[p]["net"]]["cls"]
                else:
                    kinds, icls = frozenset(), nets[int(Ly.net[j])]["cls"] if int(Ly.net[j]) >= 0 else 0
                mk = (kinds, icls)
                if mk not in memo:
                    v = 0.0
                    for mn, tms in rl:
                        hit = not tms or any((side_holds(ta, icls, kinds) and side_holds(tb, me[0], me[1])) or
                                             (side_holds(ta, me[0], me[1]) and side_holds(tb, icls, kinds)) for ta, tb in tms)
                        if hit:
                            v = max(v, float(mn))
                    memo[mk] = v
                fl[j] = memo[mk]
        crule_cache[key] = fl
        return fl

    outline = shapely.union_all([ring_poly(p) for p in b["outline"] if ring_poly(p) is not None])
    shapely.prepare(outline)
    for ar in arrays:
        x0, y0, x1, y1 = ar["bbox"]
        ar["module"] = (x1 - x0) * (y1 - y0) > 0.25 * outline.area

    def in_array(x, y):
        for ar in arrays:
            if ar["module"]:
                continue
            x0, y0, x1, y1 = ar["bbox"]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return True
        return False

    out["arrays"] = [{"ref": x["ref"], "pads": x["pads"], "grid": x["grid"], "module": x["module"],
                      "bbox": [int(c) for c in x["bbox"]]} for x in arrays]
    # the pads this planner serves no unit for: the balls, and with PCBR_S1P_ARRCAP=s3 every other pad inside a
    # non-module array box
    skip = ball.copy()
    if ARRCAP_S3:
        nfp = {}
        for p in pads:
            nfp[p["fp"]] = nfp.get(p["fp"], 0) + 1
        for i, p in enumerate(pads):
            if not ball[i] and (in_array(p["x"], p["y"]) or ARRCAP == "s3x"
                                or (ARRCAP == "s3c" and nfp.get(p["fp"], 0) <= 2)):
                skip[i] = True
        out["arrcap_s3"] = int(skip.sum() - ball.sum())
    keep_v = [(set(k["layers"]), ring_poly(k["poly"])) for k in b["keepouts"] if "V" in k["flags"]]
    keep_t = [(set(k["layers"]), ring_poly(k["poly"])) for k in b["keepouts"] if "T" in k["flags"]]
    masks = {}
    for i, p in enumerate(pads):
        for m in p["mask"]:
            g, r = core_of(m["shape"])
            masks.setdefault(i, []).append((m["layer"], g, r))
    court = [ring_poly(pp) for rg in b["regions"] if rg["name"] == "courtyard" for pp in rg["polys"]]
    court = [c for c in court if c is not None]
    court_tree = shapely.STRtree(np.array(court, dtype=object)) if court else None
    regions = b["regions"]
    reg_geom = [shapely.union_all([ring_poly(pp) for pp in rg["polys"] if ring_poly(pp) is not None]) if rg["polys"] else None
                for rg in regions]
    tm["statics_s"] = time.time() - T0 - tm["read_s"]

    # ---------- rules ----------
    spans = b["spans"]
    vrules = {}
    for v in b["viarules"]:
        vrules.setdefault((v["cls"], v["sid"]), []).append(v)
    vmins = {}   # PCBR_S1P_VIAMIN: S0's VIAMIN rows by (class, span) (none unless S0 ran with PCBR_BGA_MINVIA=1)
    for m in b.get("viamin") or []:
        vmins.setdefault((m["cls"], m["sid"]), []).append(m)
    trule = {}
    for t in b["trackrules"]:
        if t["rid"] == 0 and t["pid_opt"] >= 0:
            prof = b["profiles"][t["pid_opt"]]
            for L in t["layers"]:
                trule[(t["cls"], L)] = (prof["width"], max(prof["clr"], t["clr"]), max(t["hclr"], HCLR), t["eclr"], t["pid_opt"])
    # neck-down width per (class, layer): KiCad's DRC minimum of the region-0 row (TRACKRULE appended dw_min, else the
    # board minimum), when it is below the routing width; profile = the row's neck profile, else its own
    tneck = {}
    wmin_b = float(b["rules"].get("min_track_width", 0))
    for t in b["trackrules"]:
        if t["rid"] == 0 and t["pid_opt"] >= 0:
            wn = max(float(t.get("drc_wmin", t["w_min"])), wmin_b)
            for L in t["layers"]:
                if (t["cls"], L) in trule and wn < trule[(t["cls"], L)][0]:
                    tneck[(t["cls"], L)] = (wn, t["pid_neck"] if t["pid_neck"] >= 0 else t["pid_opt"])

    def via_row(cls, sid, x, y, rv_guess):
        rows = vrules.get((cls, sid))
        if not rows:
            return None
        best = None
        for v in rows:
            rid = v["rid"]
            if rid == 0:
                ok = True
            else:
                g = reg_geom[rid] if rid < len(reg_geom) else None
                if g is None:
                    ok = False
                elif regions[rid]["mode"] == "I":
                    ok = g.distance(Point(x, y)) <= rv_guess
                else:
                    ok = g.contains(Point(x, y).buffer(rv_guess))
            if ok and (best is None or rid > best["rid"]):
                best = v
        if best is not None and S1P_VIAMIN:
            # PCBR_S1P_VIAMIN=1: inside a BGA region with a VIAMIN row for (class, span), a via whose land lies wholly
            # inside it takes that padstack (clearances stay the row's), as S1e's escapes and S3 (PCBR_S3_VIAMIN) do
            for m in vmins.get((cls, sid), ()):
                if m["dia"] >= best["dia"] and m["drill"] >= best["drill"]:
                    continue
                g = reg_geom[m["rid"]] if 0 < m["rid"] < len(reg_geom) else None
                if g is not None and g.contains(Point(x, y).buffer(m["dia"] / 2.0)):
                    return dict(best, dia=min(m["dia"], best["dia"]), drill=min(m["drill"], best["drill"]))
        return best

    stack_cache = {}

    def stacks_from(Lp):
        if Lp in stack_cache:
            return stack_cache[Lp]
        res = []
        for sid, s in enumerate(spans):
            if not (s["top"] == Lp if Lp == 0 else s["bot"] == Lp):
                continue
            chain = [sid]
            lays = set(range(s["top"], s["bot"] + 1))
            res.append((tuple(chain), frozenset(lays)))
            if s["kind"] == "through":
                continue
            far = s["bot"] if Lp == 0 else s["top"]
            for _ in range(2):
                nxt = [sid2 for sid2, s2 in enumerate(spans) if s2["kind"] != "through"
                       and (s2["top"] == far if Lp == 0 else s2["bot"] == far) and sid2 not in chain]
                if not nxt:
                    break
                s2 = spans[nxt[0]]
                chain = chain + [nxt[0]]
                lays = lays | set(range(s2["top"], s2["bot"] + 1))
                res.append((tuple(chain), frozenset(lays)))
                far = s2["bot"] if Lp == 0 else s2["top"]
        stack_cache[Lp] = res
        return res

    # ---------- demand units ----------
    fill_items = []
    for z in b["zones"]:
        if z["net"] <= 0:
            continue
        for (L, poly) in z["fills"]:
            g = ring_poly(poly)
            if g is not None and not g.is_empty:
                fill_items.append((z["net"], L, g))
    par = {}

    def find(k):
        while par[k] != k:
            par[k] = par[par[k]]
            k = par[k]
        return k

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            par[rx] = ry

    zpads = {}
    for i, p in enumerate(pads):
        if p["net"] in zone_net and p["attr"] != "npth":
            zpads.setdefault(p["net"], []).append(i)
            par[("p", i)] = ("p", i)
    for k in range(len(fill_items)):
        par[("f", k)] = ("f", k)
    fill_by = {}
    for k, (n, L, g) in enumerate(fill_items):
        fill_by.setdefault((n, L), []).append(k)
    for n, ids in zpads.items():
        for i in ids:
            for L in pads[i]["layers"]:
                fks = fill_by.get((n, L))
                if not fks:
                    continue
                for (g, r) in pad_core.get((i, L), []):
                    pg = g.buffer(r) if r > 0 else g
                    for fk in fks:
                        if fill_items[fk][2].intersects(pg):
                            union(("p", i), ("f", fk))
    # same-net fill pieces that touch on a layer are one copper (overlapping zones of a net; H20 +5V: a 152 mm2
    # piece that shares no pad with the 490 mm2 root was its own component, so its pads had no root target)
    fill_merges = {}
    for (n, L), fks in fill_by.items():
        if len(fks) < 2:
            continue
        gs_ = [fill_items[fk][2] for fk in fks]
        tr_ = shapely.STRtree(gs_)
        a_, b_ = tr_.query(gs_, predicate="intersects")
        for x, y in zip(a_.tolist(), b_.tolist()):
            if x < y and find(("f", fks[x])) != find(("f", fks[y])):
                union(("f", fks[x]), ("f", fks[y]))
                fill_merges[nets[n]["name"]] = fill_merges.get(nets[n]["name"], 0) + 1
    out["fill_merges"] = fill_merges
    comps = {}
    for k in par:
        comps.setdefault(find(k), []).append(k)
    root_of = {}
    for rt, items in comps.items():
        fks = [k[1] for k in items if k[0] == "f"]
        ps = [k[1] for k in items if k[0] == "p"]
        n = fill_items[fks[0]][0] if fks else pads[ps[0]]["net"]
        key = (sum(fill_items[f][2].area for f in fks if fill_items[f][1] in plane_layers),
               sum(fill_items[f][2].area for f in fks))
        if n not in root_of or key > root_of[n][0]:
            root_of[n] = (key, rt)
    root_comp = {n: v[1] for n, v in root_of.items() if v[0][1] > 0}
    root_fill = {}
    root_bare = {}
    for n, rt in root_comp.items():
        per = {}
        for k in comps[rt]:
            if k[0] == "f":
                _, L, g = fill_items[k[1]]
                per.setdefault(L, []).append(g)
        for L, gs in per.items():
            root_bare[(n, L)] = shapely.union_all(gs)
            e = root_bare[(n, L)].buffer(-ERODE)
            if not e.is_empty:
                shapely.prepare(e)
                root_fill[(n, L)] = e
    units = []
    in_root = np.zeros(len(pads), dtype=bool)
    no_root = []
    for rt, items in comps.items():
        ps = [k[1] for k in items if k[0] == "p"]
        if not ps:
            continue
        n = pads[ps[0]]["net"]
        if root_comp.get(n) == rt:
            for i in ps:
                in_root[i] = True
            continue
        ps = [i for i in ps if not skip[i]]
        if not ps:
            continue
        if n not in root_comp:
            no_root.extend(ps)
            continue
        island = len(ps) > 1 or any(k[0] == "f" for k in items)
        need = int(math.ceil(len(ps) / 4.0)) if island else 1
        units.append({"net": n, "pads": ps, "need": need, "island": island})
    out.update({"units": len(units), "unit_pads": sum(len(u["pads"]) for u in units),
                "islands": sum(1 for u in units if u["island"]), "need_total": sum(u["need"] for u in units),
                "pads_no_root_net": len(no_root)})
    tm["units_s"] = time.time() - T0 - tm["read_s"] - tm["statics_s"]

    # ---------- human statistics ----------
    t_h = time.time()
    hv = hr["vias"]
    seg_by_net, via_by_net = {}, {}
    for t in hr["tracks"]:
        if t["net"] in zone_net:
            seg_by_net.setdefault(t["net"], []).append(t)
    for vi, v in enumerate(hv):
        if v["net"] in zone_net:
            via_by_net.setdefault(v["net"], []).append(vi)
    pads_per_via, pad_dist, via_kind = {}, {}, {}
    for n in zone_net:
        vs = via_by_net.get(n, [])
        if not vs:
            continue
        segs = seg_by_net.get(n, [])
        cls = nets[n]["cls"]
        node, adj = {}, {}

        def nid(key):
            if key not in node:
                node[key] = len(node)
                adj[node[key]] = []
            return node[key]

        def edge(u, v, w):
            adj[u].append((v, w))
            adj[v].append((u, w))

        ends = []
        for t in segs:
            ua = nid(("e", t["layer"], t["a"]))
            ub = nid(("e", t["layer"], t["b"]))
            edge(ua, ub, math.hypot(t["a"][0] - t["b"][0], t["a"][1] - t["b"][1]))
            ends.append((t["layer"], t["a"], ua))
            ends.append((t["layer"], t["b"], ub))
        if segs:
            tree = shapely.STRtree([LineString([t["a"], t["b"]]) if t["a"] != t["b"] else Point(t["a"]) for t in segs])
            for (L, pt, u) in ends:
                for j in tree.query(Point(pt), predicate="dwithin", distance=1000):
                    t = segs[j]
                    if t["layer"] == L and pt != t["a"] and pt != t["b"]:
                        edge(u, node[("e", L, t["a"])], math.hypot(pt[0] - t["a"][0], pt[1] - t["a"][1]))
                        edge(u, node[("e", L, t["b"])], math.hypot(pt[0] - t["b"][0], pt[1] - t["b"][1]))
        etree = shapely.STRtree([Point(e[1]) for e in ends]) if ends else None
        vnode = {}
        for vi in vs:
            v = hv[vi]
            u = nid(("v", vi))
            vnode[u] = vi
            if etree is not None:
                for j in etree.query(Point(v["x"], v["y"]), predicate="dwithin", distance=v["dia"] / 2.0):
                    edge(u, ends[j][2], 0.0)
        vtree = shapely.STRtree([Point(hv[vi]["x"], hv[vi]["y"]) for vi in vs])
        pnode = {}
        for i in zpads.get(n, []):
            if pads[i]["attr"] != "smd":
                continue
            u = nid(("p", i))
            pnode[u] = i
            for L in pads[i]["layers"]:
                for (g, r) in pad_core.get((i, L), []):
                    pg = g.buffer(r + 1) if r > 0 else g.buffer(1)
                    if etree is not None:
                        for j in etree.query(pg, predicate="intersects"):
                            if ends[j][0] == L:
                                edge(u, ends[j][2], 0.0)
                    for j in vtree.query(pg, predicate="contains"):
                        edge(u, node[("v", vs[j])], 0.0)
        dist, src, h = {}, {}, []
        for u, vi in vnode.items():
            dist[u] = 0.0
            src[u] = vi
            heapq.heappush(h, (0.0, u))
        while h:
            d, u = heapq.heappop(h)
            if d > dist.get(u, 1e30):
                continue
            for v, w in adj[u]:
                if d + w < dist.get(v, 1e30):
                    dist[v] = d + w
                    src[v] = src[u]
                    heapq.heappush(h, (d + w, v))
        comp_id = {}
        for u0 in adj:
            if u0 in comp_id:
                continue
            stack = [u0]
            comp_id[u0] = u0
            while stack:
                x_ = stack.pop()
                for y_, _ in adj[x_]:
                    if y_ not in comp_id:
                        comp_id[y_] = u0
                        stack.append(y_)
        ball_comp = {comp_id[u] for u, i in pnode.items() if ball[i]}
        pad_comp = {comp_id[u] for u in pnode}
        for u, vi in vnode.items():
            if comp_id[u] in ball_comp:
                via_kind[vi] = "ball"
            elif not adj[u]:
                via_kind[vi] = "stitch"
            else:
                via_kind[vi] = "pad" if comp_id[u] in pad_comp else "track"
        cnt = {}
        for u, i in pnode.items():
            if u in dist and not ball[i]:
                vi = src[u]
                if via_kind.get(vi) == "ball" or in_array(hv[vi]["x"], hv[vi]["y"]):
                    continue
                cnt[vi] = cnt.get(vi, 0) + 1
                pad_dist.setdefault(cls, []).append(dist[u] / MM)
        for vi, c in cnt.items():
            pads_per_via.setdefault(cls, []).append(c)
    zv = [vi for vi, v in enumerate(hv) if v["net"] in zone_net]
    kinds = {}
    for vi in zv:
        if not in_array(hv[vi]["x"], hv[vi]["y"]):
            kinds[via_kind.get(vi, "?")] = kinds.get(via_kind.get(vi, "?"), 0) + 1
    out["human"] = {
        "vias": len(hv), "zone_vias": len(zv),
        "zone_vias_outside_arrays": sum(1 for vi in zv if not in_array(hv[vi]["x"], hv[vi]["y"])),
        "zone_vias_outside_arrays_not_ball": sum(1 for vi in zv if not in_array(hv[vi]["x"], hv[vi]["y"]) and via_kind.get(vi) != "ball"),
        "zone_vias_outside_arrays_by_kind": kinds,
        "zone_track_mm": round(sum(math.hypot(t["a"][0] - t["b"][0], t["a"][1] - t["b"][1]) for ts in seg_by_net.values() for t in ts) / MM, 1),
    }
    allv = [c for v in pads_per_via.values() for c in v]
    alld = [d for v in pad_dist.values() for d in v]
    out["human"]["pad_serving_vias"] = len(allv)
    out["human"]["pads_per_via"] = {"p50": percentile(allv, 50), "p95": percentile(allv, 95), "p99": percentile(allv, 99),
                                    "max": max(allv) if allv else None}
    out["human"]["pad_to_via_mm"] = {"p50": percentile(alld, 50), "p90": percentile(alld, 90)}

    def kr(cls):
        if not HUMAN_REF:
            return K_FREE, R_FREE_MM * MM, "fixed"
        v, d = pads_per_via.get(cls, []), pad_dist.get(cls, [])
        src_ = "class"
        if len(v) < 20:
            v, d, src_ = allv, alld, "board"
        if len(v) < 20:
            return 2, 1.5 * MM, "fixed"
        K = int(min(4, max(2, math.ceil(percentile(v, 95)))))
        R = min(2.5, max(1.0, percentile(d, 90))) * MM
        return K, R, src_

    lam_env = os.environ.get("PCBR_LAMBDA_NM")
    if lam_env:
        lam = float(lam_env)
    elif HUMAN_REF:
        lam = min(50.0, max(1.0, hs["wirelength_mm"] / max(1, hs["vias"]))) * MM
    else:
        lam = LAMBDA_FREE_MM * MM
    out["lambda_v_mm"] = lam / MM
    out["human_ref"] = HUMAN_REF
    tm["human_s"] = time.time() - t_h
    if judge_dir:
        tm["total_s"] = time.time() - T0
        res = {"board": out["board"], "judge_dir": judge_dir, "human": out["human"], "times_s": {k: round(v, 2) for k, v in tm.items()}}
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        return res
    if not hd:
        out["human"] = None   # leak-free: the judge's counts come from `plan_planes.py <wd> --judge-dir JD` (signoff --power)

    # ---------- legality ----------
    vcache = {}

    def via_ok(x, y, n, chain):
        key = (x, y, n, chain)
        if key in vcache:
            return vcache[key]
        res = (False, 0.0)
        cls = nets[n]["cls"]
        P = Point(x, y)
        if outline.contains(P):
            rvmax = 0.0
            ok = True
            for sid in chain:
                s = spans[sid]
                v = via_row(cls, sid, x, y, 300000)
                if v is None:
                    ok = False
                    break
                rv, rd = v["dia"] / 2.0, v["drill"] / 2.0
                rvmax = max(rvmax, rv)
                span_l = sorted(range(s["top"], s["bot"] + 1), key=lambda L: -len(lay[L].g))
                for L in span_l:
                    if len(lay[L].conflicts(P, rv, v["clr"], n, hole=(rd, max(v["hclr"], HCLR)), floor=crule_floor(L, "via", nets[n]["cls"]))) or any(L in ls and kp is not None and kp.distance(P) < rv for (ls, kp) in keep_v):
                        ok = False
                        break
                if not ok:
                    break
                if holes.tree is not None:
                    idx = holes.tree.query(P, predicate="dwithin", distance=max(v["h2h"], holes.cmax) + rd + holes.rmax + rv + 400000)
                    if len(idx):
                        dd = shapely.distance(holes.g[idx], P)
                        if np.any(dd < np.maximum(holes.clr[idx], v["h2h"]) + rd + holes.r[idx] - 1):
                            ok = False
                            break
                        other = (holes.net[idx] != n) | (holes.net[idx] == 0)
                        if np.any(other & (dd < np.maximum(hole_hclr[idx], v["hclr"]) + rv + holes.r[idx] - 1)):
                            ok = False
                            break
                if len(edges.conflicts(P, rv, v["eclr"], -7, same_net_ok=False)):
                    ok = False
                    break
            if ok:
                res = (True, rvmax)
        vcache[key] = res
        return res

    def why_via(x, y, n, chain):
        """debug (PCBR_PP_DEBUG): the first via test that fails"""
        P = Point(x, y)
        if not outline.contains(P):
            return "outline"
        for sid in chain:
            s = spans[sid]
            v = via_row(nets[n]["cls"], sid, x, y, 300000)
            if v is None:
                return "no_viarule"
            rv, rd = v["dia"] / 2.0, v["drill"] / 2.0
            for L in range(s["top"], s["bot"] + 1):
                c = lay[L].conflicts(P, rv, v["clr"], n, hole=(rd, max(v["hclr"], HCLR)), floor=crule_floor(L, "via", nets[n]["cls"]))
                if len(c):
                    j = c[0]
                    pi = lay[L].pad[j]
                    return "cu L%d %s" % (L, ("%s.%s" % (fps[pads[pi]["fp"]]["ref"], pads[pi]["num"])) if pi >= 0 else "graphic")
                if any(L in ls and kp is not None and kp.distance(P) < rv for (ls, kp) in keep_v):
                    return "keepout L%d" % L
            if holes.tree is not None:
                idx = holes.tree.query(P, predicate="dwithin", distance=max(v["h2h"], holes.cmax) + rd + holes.rmax + rv + 400000)
                if len(idx):
                    dd = shapely.distance(holes.g[idx], P)
                    if np.any(dd < np.maximum(holes.clr[idx], v["h2h"]) + rd + holes.r[idx] - 1):
                        return "h2h"
                    other = (holes.net[idx] != n) | (holes.net[idx] == 0)
                    if np.any(other & (dd < np.maximum(hole_hclr[idx], v["hclr"]) + rv + holes.r[idx] - 1)):
                        return "land-hole"
            if len(edges.conflicts(P, rv, v["eclr"], -7, same_net_ok=False)):
                return "edge"
        return "ok"

    def mask_clear(x, y, rv, n, own_pad):
        P = Point(x, y)
        for L in (0, nl - 1):
            if lay[L].tree is None:
                continue
            for j in lay[L].tree.query(P, predicate="dwithin", distance=rv + lay[L].rmax + 200000):
                pi = lay[L].pad[j]
                if pi < 0 or lay[L].net[j] != n:
                    continue
                if fps[pads[pi]["fp"]]["vip"] and pi != own_pad:
                    continue
                mk = [(ml, g, r) for (ml, g, r) in masks.get(pi, []) if ml == L]
                if mk:
                    if any(g.distance(P) < rv + r for (ml, g, r) in mk):
                        return False
                elif lay[L].g[j].distance(P) < rv + lay[L].r[j]:
                    return False
        return True

    def mask_clear_many(xs, ys, rv, n, own_pad):
        """mask_clear for many points at once: one STRtree query per outer layer for all of them, the plain pad
        distances vectorised (the same GEOS distances and comparisons as mask_clear, point by point)"""
        ok = np.ones(len(xs), dtype=bool)
        if not len(xs):
            return ok
        P = shapely.points(np.asarray(xs, dtype=float), np.asarray(ys, dtype=float))
        for L in (0, nl - 1):
            if lay[L].tree is None:
                continue
            pq, jq = lay[L].tree.query(P, predicate="dwithin", distance=rv + lay[L].rmax + 200000)
            if not len(jq):
                continue
            pij = lay[L].pad[jq]
            sel = (pij >= 0) & (lay[L].net[jq] == n)
            if not sel.any():
                continue
            pq, jq, pij = pq[sel], jq[sel], pij[sel]
            keep = np.array([not (fps[pads[pi]["fp"]]["vip"] and pi != own_pad) for pi in pij], dtype=bool)
            pq, jq, pij = pq[keep], jq[keep], pij[keep]
            if not len(jq):
                continue
            mk_of = {pi: [(g, r) for (ml, g, r) in masks.get(pi, []) if ml == L] for pi in set(pij.tolist())}
            plain = np.array([not mk_of[pi] for pi in pij], dtype=bool)
            if plain.any():
                d = shapely.distance(lay[L].g[jq[plain]], P[pq[plain]])
                ok[pq[plain][d < rv + lay[L].r[jq[plain]]]] = False
            for p_, pi in zip(pq[~plain], pij[~plain]):
                if ok[p_] and any(g.distance(P[p_]) < rv + r for (g, r) in mk_of[pi]):
                    ok[p_] = False
        return ok

    def reaches_root(x, y, n, lays, Lp):
        P = Point(x, y)
        for L in lays:
            if L != Lp:
                e = root_fill.get((n, L))
                if e is not None and e.contains(P):
                    return True
        return False

    def path_ok(L, pts, n, w_over=None):
        cls = nets[n]["cls"]
        w, clr, hclr, eclr, _ = trule.get((cls, L), (100000, 125000, 150000, 500000, -1))
        if w_over is not None:
            w = w_over
        g = LineString(pts)
        if len(lay[L].conflicts(g, w / 2.0, clr, n, floor=crule_floor(L, "track", nets[n]["cls"]))):
            return False
        if holes.tree is not None:
            idx = holes.tree.query(g, predicate="dwithin", distance=hclr + w / 2.0 + holes.rmax + 400000)
            if len(idx):
                idx = idx[(holes.net[idx] != n) | (holes.net[idx] == 0)]
                if len(idx) and np.any(shapely.distance(holes.g[idx], g) < np.maximum(hole_hclr[idx], hclr) + w / 2.0 + holes.r[idx] - 1):
                    return False
        if len(edges.conflicts(g, w / 2.0, eclr, -7, same_net_ok=False)):
            return False
        if not outline.contains(g):
            return False
        return not any(L in ls and kp is not None and kp.distance(g) < w / 2.0 for (ls, kp) in keep_t)

    def stub(L, a_, b_, n, w_over=None):
        """first legal octilinear path a_ -> b_ on L: (length, pts) or None"""
        if a_ == b_:
            return 0.0, [a_]
        for pts in oct_paths(a_, b_):
            if path_ok(L, pts, n, w_over):
                return LineString(pts).length, pts
        return None

    def beta(x, y, lays, pad_i):
        P = Point(x, y)
        for L in pads[pad_i]["layers"]:
            for (g, r) in pad_core.get((pad_i, L), []):
                if g.distance(P) <= r:
                    return 0.0
        if court_tree is not None:
            pp = Point(pads[pad_i]["x"], pads[pad_i]["y"])
            for j in court_tree.query(P, predicate="intersects"):
                if court[j].contains(P) and court[j].contains(pp):
                    return 0.0
        return 0.3 * MM * sum(1 for L in range(min(lays), max(lays) + 1) if role[L] == "S")

    def pad_layer(i):
        ls = pads[i]["layers"]
        return 0 if 0 in ls else (nl - 1 if (nl - 1) in ls else ls[0])

    # ---------- island joins ----------
    # A zone net's pad-less fill (no pad of the net touches it) that overlaps the root's fill in xy on another layer
    # joins the root through one via in the overlap; it is then root copper (a target for the pads' vias). The human
    # bridges with such pours: H01 5VREG's L9 pour runs 80 mm from the L7 root to IC31 (4 vias in the overlap, the
    # IC31 pads drop into it); without it those pads had no root within 71-81 mm.
    T_isl = time.time()
    joins = []
    if ISLAND_JOIN:
        isl_by_net = {}
        for rt, items in comps.items():
            if any(k[0] == "p" for k in items):
                continue
            fks = [k[1] for k in items if k[0] == "f"]
            if not fks:
                continue
            n = fill_items[fks[0]][0]
            if n in root_comp and root_comp[n] != rt:
                isl_by_net.setdefault(n, []).append(fks)
        for n, pending in sorted(isl_by_net.items()):
            cls = nets[n]["cls"]
            progress = True
            while pending and progress:
                progress = False
                for fks in list(pending):
                    hit = None
                    for fk in fks:
                        _, La, gA = fill_items[fk]
                        for (n2, Lr), gR in sorted(root_bare.items(), key=lambda kv: kv[0][1]):
                            if n2 != n or Lr == La or not gA.intersects(gR):
                                continue
                            O = gA.intersection(gR)
                            if O.is_empty or O.area < 0.05 * MM * MM:
                                continue
                            lo, hi = min(La, Lr), max(La, Lr)
                            for sid in sorted(range(len(spans)), key=lambda s_: spans[s_]["bot"] - spans[s_]["top"]):
                                if not (spans[sid]["top"] <= lo and spans[sid]["bot"] >= hi):
                                    continue
                                c_ = O.representative_point()
                                v0 = via_row(cls, sid, int(c_.x), int(c_.y), 300000)
                                if v0 is None:
                                    continue
                                core = O.buffer(-(v0["dia"] / 2.0 + 50000))
                                if core.is_empty:
                                    continue
                                x0, y0, x1, y1 = core.bounds
                                pitch = max(200000.0, math.sqrt(max(core.area, 1.0) / 400.0))
                                cand = [core.representative_point()]
                                xs = np.arange(x0, x1 + 1, pitch)
                                ys = np.arange(y0, y1 + 1, pitch)
                                if len(xs) * len(ys) <= 40000:
                                    gx, gy = np.meshgrid(xs, ys)
                                    ptsg = shapely.points(gx.ravel(), gy.ravel())
                                    inside = shapely.contains(core, ptsg)
                                    cc = core.centroid
                                    sel = ptsg[inside]
                                    sel = sorted(sel.tolist(), key=lambda q: q.distance(cc))[:400]
                                    cand += sel
                                for q in cand:
                                    ok, rvv = via_ok(int(q.x), int(q.y), n, (sid,))
                                    if ok:
                                        hit = (int(q.x), int(q.y), sid, La, Lr)
                                        break
                                if hit:
                                    break
                            if hit:
                                break
                        if hit:
                            break
                    if hit is None:
                        continue
                    x, y, sid, La, Lr = hit
                    v = via_row(cls, sid, x, y, 300000)
                    P = Point(x, y)
                    for L in range(spans[sid]["top"], spans[sid]["bot"] + 1):
                        lay[L].append_built(P, v["dia"] / 2.0, n, v["clr"], -1, v["hclr"])
                    holes.append_built(P, v["drill"] / 2.0, n, v["h2h"], -1)
                    hole_hclr = np.append(hole_hclr, float(v["hclr"]))
                    vcache.clear()
                    crule_cache.clear()
                    joins.append({"net": n, "sid": sid, "x": x, "y": y, "dia": v["dia"], "drill": v["drill"], "La": La, "Lr": Lr})
                    for fk in fks:
                        _, L_, g_ = fill_items[fk]
                        root_bare[(n, L_)] = g_ if (n, L_) not in root_bare else root_bare[(n, L_)].union(g_)
                        e_ = root_bare[(n, L_)].buffer(-ERODE)
                        if not e_.is_empty:
                            shapely.prepare(e_)
                            root_fill[(n, L_)] = e_
                    pending.remove(fks)
                    progress = True
    out["gmask_apertures"] = n_gm
    out["island_joins"] = {"vias": len(joins), "by_net": {}, "s": round(time.time() - T_isl, 2)}
    for j_ in joins:
        nm = nets[j_["net"]]["name"]
        out["island_joins"]["by_net"][nm] = out["island_joins"]["by_net"].get(nm, 0) + 1

    # ---------- sites ----------
    T1 = time.time()
    unit_KR = [kr(nets[u["net"]]["cls"]) for u in units]
    sites, site_at, net_sites = [], {}, {}
    own_sites = [[] for _ in units]
    dirs = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]

    def best_stack(x, y, n, Lp):
        best = None
        for chain, lays in stacks_from(Lp):
            if not reaches_root(x, y, n, lays, Lp):
                continue
            ok, rv = via_ok(x, y, n, chain)
            if ok and (best is None or len(chain) < best[2]):
                best = (chain, lays, len(chain), rv)
        return best

    def add_site(x, y, n, Lp, u):
        key = (int(x), int(y), n)
        if key in site_at:
            return site_at[key]
        st = best_stack(int(x), int(y), n, Lp)
        if st is None:
            site_at[key] = None
            return None
        sid = len(sites)
        sites.append({"x": int(x), "y": int(y), "net": n, "chain": st[0], "lays": st[1], "kappa": st[2], "rv": st[3],
                      "unit": u, "Lp": Lp})
        site_at[key] = sid
        net_sites.setdefault(n, []).append(sid)
        return sid

    def ray_pt(px, py, d, t):
        if d[0] and d[1]:
            k = int(round(t / math.sqrt(2.0)))
            return px + d[0] * k, py + d[1] * k
        return px + d[0] * int(t), py + d[1] * int(t)

    def gen_sites(ui, R):
        u = units[ui]
        n = u["net"]
        for i in u["pads"]:
            Lp = pad_layer(i)
            px, py = pads[i]["x"], pads[i]["y"]
            if fps[pads[i]["fp"]]["vip"]:
                s = add_site(px, py, n, Lp, ui)
                if s is not None:
                    own_sites[ui].append(s)
            ch = stacks_from(Lp)
            v0 = via_row(nets[n]["cls"], ch[0][0][0], px, py, 300000) if ch else None
            if v0 is None:
                continue
            rv0 = v0["dia"] / 2.0
            dbg = DEBUG == "%s:%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"])
            for d in dirs:
                if not dbg:
                    # the two loops below, with mask_clear evaluated for the whole ray at once: add_site is called at
                    # the same points in the same order (mask_clear is a pure test)
                    ts = []
                    t = 0.0
                    while t < R:
                        ts.append(t)
                        t += STEP
                    pts = [ray_pt(px, py, d, t) for t in ts]
                    mc = mask_clear_many([q[0] for q in pts], [q[1] for q in pts], rv0, n, i)
                    found = None
                    for k in np.flatnonzero(mc):
                        s = add_site(pts[k][0], pts[k][1], n, Lp, ui)
                        if s is not None:
                            found = (s, ts[k])
                            break
                    if found:
                        own_sites[ui].append(found[0])
                        t2 = found[1] + PITCH
                        if t2 < R:
                            x, y = ray_pt(px, py, d, t2)
                            if mask_clear(x, y, rv0, n, i):
                                s = add_site(x, y, n, Lp, ui)
                                if s is not None:
                                    own_sites[ui].append(s)
                    continue
                t = 0.0
                while t < R and not mask_clear(*ray_pt(px, py, d, t), rv0, n, i):
                    t += STEP
                if dbg:
                    x, y = ray_pt(px, py, d, t)
                    rr = []
                    tt = t
                    while tt < R and len(rr) < 6:
                        x, y = ray_pt(px, py, d, tt)
                        rr.append("%.2f:%s" % (tt / MM, ";".join("%s/%s" % ("R" if reaches_root(x, y, n, lays, Lp) else "-", why_via(x, y, n, chain))
                                                               for chain, lays in stacks_from(Lp))))
                        tt += 4 * STEP
                    log("DBG dir %s mask clear at %.2f mm (R %.2f): %s" % (d, t / MM, R / MM, " | ".join(rr)))
                found = None
                while t < R:
                    x, y = ray_pt(px, py, d, t)
                    if mask_clear(x, y, rv0, n, i):
                        s = add_site(x, y, n, Lp, ui)
                        if s is not None:
                            found = (s, t)
                            break
                    t += STEP
                if found:
                    own_sites[ui].append(found[0])
                    t2 = found[1] + PITCH
                    if t2 < R:
                        x, y = ray_pt(px, py, d, t2)
                        if mask_clear(x, y, rv0, n, i):
                            s = add_site(x, y, n, Lp, ui)
                            if s is not None:
                                own_sites[ui].append(s)

    for ui in range(len(units)):
        gen_sites(ui, unit_KR[ui][1])
    pad_unit = {i: ui for ui, u in enumerate(units) for i in u["pads"]}
    upads = list(pad_unit.keys())
    if upads:
        ptree = shapely.STRtree([Point(pads[i]["x"], pads[i]["y"]) for i in upads])
        for i in upads:
            ui = pad_unit[i]
            R = unit_KR[ui][1]
            for j in ptree.query(Point(pads[i]["x"], pads[i]["y"]), predicate="dwithin", distance=R):
                i2 = upads[j]
                if i2 <= i or pads[i2]["net"] != pads[i]["net"] or pad_layer(i2) != pad_layer(i):
                    continue
                mx, my = (pads[i]["x"] + pads[i2]["x"]) // 2, (pads[i]["y"] + pads[i2]["y"]) // 2
                ch = stacks_from(pad_layer(i))
                v0 = via_row(nets[pads[i]["net"]]["cls"], ch[0][0][0], mx, my, 300000) if ch else None
                if v0 is None:
                    continue
                rv0 = v0["dia"] / 2.0
                if mask_clear(mx, my, rv0, pads[i]["net"], i) and mask_clear(mx, my, rv0, pads[i]["net"], i2):
                    s = add_site(mx, my, pads[i]["net"], pad_layer(i), ui)
                    if s is not None:
                        own_sites[ui].append(s)
    tm["sites_s"] = time.time() - T1

    # ---------- facilities ----------
    T2 = time.time()
    root_pads_by = {}
    for i in range(len(pads)):
        if in_root[i]:
            root_pads_by.setdefault(pads[i]["net"], []).append(i)
    root_tree = {n: (shapely.STRtree([Point(pads[i]["x"], pads[i]["y"]) for i in ids]), ids) for n, ids in root_pads_by.items()}

    def site_tree(n):
        ids = net_sites.get(n, [])
        return (shapely.STRtree([Point(sites[s]["x"], sites[s]["y"]) for s in ids]), ids) if ids else None

    def facilities(ui, R, strees, neck=False):
        """neck: stubs at the class's DRC minimum width (tneck), at most NECK_LEN long (units with no facility at
        the routing width; H02's NTxx rail pads: 0.127 mm pads 0.24 mm apart, the human leaves them at 0.114 mm)"""
        u = units[ui]
        n = u["net"]
        own = set(own_sites[ui])
        cand_own, cand_sh, free = {}, {}, {}
        for i in u["pads"]:
            Lp = pad_layer(i)
            wn = None
            if neck:
                nk = tneck.get((nets[n]["cls"], Lp))
                if nk is None:
                    continue
                wn = nk[0]
                R = min(R, NECK_LEN)
            pp = (pads[i]["x"], pads[i]["y"])
            P = Point(pp)
            st = strees.get(n)
            if st is not None:
                tr, ids = st
                for j in tr.query(P, predicate="dwithin", distance=R):
                    s = ids[j]
                    S = sites[s]
                    if S["Lp"] != Lp:
                        continue
                    r = stub(Lp, pp, (S["x"], S["y"]), n, wn)
                    if r is None or r[0] > R:
                        continue
                    c = lam * S["kappa"] + beta(S["x"], S["y"], S["lays"], i) + r[0]
                    tgt = cand_own if s in own else cand_sh
                    if s not in tgt or c < tgt[s][0]:
                        tgt[s] = (c, Lp, r[1], r[0], wn)
            if n in root_tree:
                tr, ids = root_tree[n]
                for j in tr.query(P, predicate="dwithin", distance=R):
                    i2 = ids[j]
                    if Lp not in pads[i2]["layers"]:
                        continue
                    r = stub(Lp, pp, (pads[i2]["x"], pads[i2]["y"]), n, wn)
                    if r is not None and r[0] <= R and (("pad", i2) not in free or r[0] < free[("pad", i2)][0]):
                        free[("pad", i2)] = (r[0], Lp, r[1], r[0], wn)
            e = root_fill.get((n, Lp))
            if e is not None and e.distance(P) <= R:
                q = P if e.contains(P) else shapely.ops.nearest_points(P, e)[1]
                # step a little into the fill so the end point is inside it after rounding
                q = (int(round(q.x)), int(round(q.y)))
                r = stub(Lp, pp, q, n, wn)
                if r is not None and (wn is None or r[0] <= R):
                    free[("fill", ui, i)] = (r[0], Lp, r[1], r[0], wn)
        lst = []

        def fd(kind, key, v):
            d = {"kind": kind, "key": key, "cost": v[0], "L": v[1], "pts": v[2], "len": v[3]}
            if v[4] is not None:
                d["w"], d["pid"] = v[4], tneck[(nets[n]["cls"], v[1])][1]
            return d
        for s, v in sorted(cand_own.items(), key=lambda kv: kv[1][0])[:6]:
            lst.append(fd("site", s, v))
        for s, v in sorted(cand_sh.items(), key=lambda kv: kv[1][0])[:10]:
            lst.append(fd("site", s, v))
        for k, v in free.items():
            lst.append(fd("free", k, v))
        return lst

    strees = {n: site_tree(n) for n in net_sites}
    fac = [facilities(ui, unit_KR[ui][1], strees) for ui in range(len(units))]
    # second pass: units with no facility at R_n search again at 3 R_n (7.5 mm at most)
    wide = [ui for ui in range(len(units)) if not fac[ui]]
    for ui in wide:
        gen_sites(ui, min(3 * unit_KR[ui][1], 7.5 * MM))
    if wide:
        strees = {n: site_tree(n) for n in net_sites}
        for ui in wide:
            fac[ui] = facilities(ui, min(3 * unit_KR[ui][1], 7.5 * MM), strees)
    out["units_wide_search"] = len(wide)
    if NECK:
        # third pass: units still without a facility get neck-down stubs (class DRC minimum width, <= NECK_LEN)
        nk_u = [ui for ui in range(len(units)) if not fac[ui]]
        for ui in nk_u:
            fac[ui] = facilities(ui, min(3 * unit_KR[ui][1], 7.5 * MM), strees, neck=True)
        out["units_neck"] = {"tried": len(nk_u), "found": sum(1 for ui in nk_u if fac[ui])}
    out["units_without_facility"] = sum(1 for f in fac if not f)
    out["sites"] = len(sites)
    tm["facilities_s"] = time.time() - T2

    # ---------- conflicts ----------
    T3 = time.time()
    used = sorted({f["key"] for lst in fac for f in lst if f["kind"] == "site"})
    us_tree = shapely.STRtree([Point(sites[s]["x"], sites[s]["y"]) for s in used]) if used else None
    vrow = {s: via_row(nets[sites[s]["net"]]["cls"], sites[s]["chain"][0], sites[s]["x"], sites[s]["y"], sites[s]["rv"]) for s in used}
    vv = []
    for s in used:
        S, v = sites[s], vrow[s]
        for j in us_tree.query(Point(S["x"], S["y"]), predicate="dwithin", distance=S["rv"] * 2 + 600000):
            s2 = used[j]
            if s2 <= s:
                continue
            S2, v2 = sites[s2], vrow[s2]
            d = math.hypot(S["x"] - S2["x"], S["y"] - S2["y"])
            common = S["lays"] & S2["lays"]
            if common and (d < max(v["h2h"], v2["h2h"]) + v["drill"] / 2.0 + v2["drill"] / 2.0 - 1 or
                           (S["net"] != S2["net"] and (d < max(v["clr"], v2["clr"]) + S["rv"] + S2["rv"] - 1 or
                                                     d < max(v["hclr"], v2["hclr"], HCLR) + max(v["drill"] / 2.0 + S2["rv"], v2["drill"] / 2.0 + S["rv"]) - 1))):
                vv.append((s, s2))
    stubs = []
    for ui, lst in enumerate(fac):
        n = units[ui]["net"]
        for fi, f in enumerate(lst):
            if len(f["pts"]) < 2:
                continue
            w, clr, hc, _, _ = trule.get((nets[n]["cls"], f["L"]), (100000, 125000, 150000, 500000, -1))
            w = f.get("w", w)
            stubs.append((ui, fi, f["L"], LineString(f["pts"]), n, w / 2.0, clr, max(hc, HCLR)))
    ss, sv = [], []
    by_layer = {}
    for k, st in enumerate(stubs):
        by_layer.setdefault(st[2], []).append(k)
    for L, ks in by_layer.items():
        tr = shapely.STRtree([stubs[k][3] for k in ks])
        for a_ in ks:
            A = stubs[a_]
            for j in tr.query(A[3], predicate="dwithin", distance=A[5] + A[6] + 0.4 * MM):
                b_ = ks[j]
                if b_ <= a_ or stubs[b_][4] == A[4]:
                    continue
                B = stubs[b_]
                if A[3].distance(B[3]) < max(A[6], B[6]) + A[5] + B[5] - 1:
                    ss.append(((A[0], A[1]), (B[0], B[1])))
            if us_tree is not None:
                for j in us_tree.query(A[3], predicate="dwithin", distance=A[5] + A[6] + 0.6 * MM):
                    s = used[j]
                    S = sites[s]
                    if S["net"] == A[4] or L not in S["lays"]:
                        continue
                    dd = A[3].distance(Point(S["x"], S["y"]))
                    if dd < max(A[6], vrow[s]["clr"]) + A[5] + S["rv"] - 1 or dd < max(A[7], vrow[s]["hclr"]) + A[5] + vrow[s]["drill"] / 2.0 - 1:
                        sv.append(((A[0], A[1]), s))
    out["conflicts"] = {"via_via": len(vv), "stub_stub": len(ss), "stub_via": len(sv)}
    tm["conflicts_s"] = time.time() - T3

    # ---------- MILP (+ checker validation rounds) ----------
    banned_f = set()     # (ui, fi)
    banned_s = set()     # site ids
    stats = {"rounds": []}
    T4 = time.time()

    def solve():
        par2 = list(range(len(units)))

        def f2(x):
            while par2[x] != x:
                par2[x] = par2[par2[x]]
                x = par2[x]
            return x

        def u2(x, y):
            rx, ry = f2(x), f2(y)
            if rx != ry:
                par2[rx] = ry

        alive = lambda ui, fi: (ui, fi) not in banned_f and not (fac[ui][fi]["kind"] == "site" and fac[ui][fi]["key"] in banned_s)  # noqa: E731
        users = {}
        for ui, lst in enumerate(fac):
            for fi, f in enumerate(lst):
                if not alive(ui, fi):
                    continue
                if f["kind"] == "site":
                    users.setdefault(("s", f["key"]), []).append(ui)
                elif f["key"][0] == "pad":
                    users.setdefault(("p", f["key"][1]), []).append(ui)
        for us in users.values():
            for x in us[1:]:
                u2(us[0], x)
        for (s, s2) in vv:
            if ("s", s) in users and ("s", s2) in users:
                u2(users[("s", s)][0], users[("s", s2)][0])
        for (A, B) in ss:
            u2(A[0], B[0])
        for (A, s) in sv:
            if ("s", s) in users:
                u2(A[0], users[("s", s)][0])
        comp = {}
        for ui in range(len(units)):
            comp.setdefault(f2(ui), []).append(ui)
        chosen_f, chosen_s, miss = [], [], []
        st = {"components": len(comp), "max_binaries": 0, "time_limited": 0, "solve_s": 0.0, "worst_gap": 0.0, "status": {}}
        for us in comp.values():
            xs = [(ui, fi) for ui in us for fi in range(len(fac[ui])) if alive(ui, fi)]
            xi = {k: i for i, k in enumerate(xs)}
            ys = sorted({fac[ui][fi]["key"] for (ui, fi) in xs if fac[ui][fi]["kind"] == "site"})
            yi = {s: len(xs) + i for i, s in enumerate(ys)}
            mi = {ui: len(xs) + len(ys) + i for i, ui in enumerate(us)}
            nv = len(xs) + len(ys) + len(us)
            c = np.zeros(nv)
            for (ui, fi), i in xi.items():
                f = fac[ui][fi]
                c[i] = f["len"] / MM
            for s, i in yi.items():
                S = sites[s]
                c[i] = (lam * S["kappa"] + beta(S["x"], S["y"], S["lays"], units[S["unit"]]["pads"][0])) / MM
            for ui, i in mi.items():
                c[i] = 10.0 * lam / MM + 100.0
            rows, cols, vals, lo, hi = [], [], [], [], []
            r = [0]

            def row(ent, l_, h_):
                for (j, v) in ent:
                    rows.append(r[0])
                    cols.append(j)
                    vals.append(v)
                lo.append(l_)
                hi.append(h_)
                r[0] += 1

            for ui in us:
                row([(xi[(ui, fi)], 1.0) for fi in range(len(fac[ui])) if (ui, fi) in xi] + [(mi[ui], 1.0)],
                    units[ui]["need"], units[ui]["need"])
            su, pu = {}, {}
            for (ui, fi), i in xi.items():
                f = fac[ui][fi]
                if f["kind"] == "site":
                    row([(i, 1.0), (yi[f["key"]], -1.0)], -np.inf, 0.0)
                    su.setdefault(f["key"], []).append(i)
                elif f["key"][0] == "pad":
                    pu.setdefault(f["key"], []).append(i)
            for s, ent in su.items():
                row([(i, 1.0) for i in ent] + [(yi[s], -float(unit_KR[sites[s]["unit"]][0]))], -np.inf, 0.0)
            for ent in pu.values():
                if len(ent) > 8:
                    row([(i, 1.0) for i in ent], -np.inf, 8.0)
            for (s, s2) in vv:
                if s in yi and s2 in yi:
                    row([(yi[s], 1.0), (yi[s2], 1.0)], -np.inf, 1.0)
            for (A, B) in ss:
                if A in xi and B in xi:
                    row([(xi[A], 1.0), (xi[B], 1.0)], -np.inf, 1.0)
            for (A, s) in sv:
                if A in xi and s in yi:
                    row([(xi[A], 1.0), (yi[s], 1.0)], -np.inf, 1.0)
            Am = coo_matrix((vals, (rows, cols)), shape=(r[0], nv)).tocsr()
            ub = np.ones(nv)
            for ui, i in mi.items():
                ub[i] = units[ui]["need"]
            nbin = len(xs) + len(ys)
            t0 = time.time()
            tl_c = TL_OVER if TL_OVER is not None else (tl if nbin <= 400 else tl_big)
            opts = {"time_limit": tl_c, "mip_rel_gap": 0.0, "disp": False}
            if MILP_NODES is not None:
                # deterministic stop: a node limit, the wall limit only a backstop at MILP_BACKSTOP x
                opts["node_limit"] = MILP_NODES
                opts["time_limit"] = tl_c * MILP_BACKSTOP
            res = milp(c, constraints=LinearConstraint(Am, lo, hi), integrality=np.ones(nv),
                       bounds=Bounds(np.zeros(nv), ub), options=opts)
            dt_c = time.time() - t0
            st["solve_s"] += dt_c
            st["max_binaries"] = max(st["max_binaries"], nbin)
            st["status"][str(res.status)] = st["status"].get(str(res.status), 0) + 1
            nodes = getattr(res, "mip_node_count", None)
            if dt_c > 1.0 or res.status == 1:
                st.setdefault("big", []).append({"nbin": nbin, "rows": r[0], "nodes": None if nodes is None else int(nodes),
                                                 "s": round(dt_c, 2), "status": int(res.status),
                                                 "gap": None if getattr(res, "mip_gap", None) is None else float(res.mip_gap)})
            if res.x is None:
                miss.extend((ui, units[ui]["need"]) for ui in us)
                continue
            if res.status == 1:
                st["time_limited"] += 1
                if MILP_NODES is not None:
                    st["backstops"] = st.get("backstops", 0) + 1
            elif res.status == 4:
                # scipy maps HiGHS's node-limit stop (HiGHS status 16) to 4; the incumbent is in res.x
                st["node_limited"] = st.get("node_limited", 0) + 1
            gap = getattr(res, "mip_gap", None)
            if gap is not None and np.isfinite(gap):
                st["worst_gap"] = max(st["worst_gap"], float(gap))
            xv = np.round(res.x).astype(int)
            chosen_s.extend(s for s, i in yi.items() if xv[i])
            chosen_f.extend(k for k, i in xi.items() if xv[i])
            miss.extend((ui, int(xv[i])) for ui, i in mi.items() if xv[i])
        st["solve_s"] = round(st["solve_s"], 2)
        return chosen_f, chosen_s, miss, st

    def build_routes(chosen_f, chosen_s):
        tracks, vias, owner_t, owner_v = [], [], [], []
        for s in chosen_s:
            S = sites[s]
            cls = nets[S["net"]]["cls"]
            for sid in S["chain"]:
                v = via_row(cls, sid, S["x"], S["y"], S["rv"])
                vias.append({"net": S["net"], "sid": sid, "x": S["x"], "y": S["y"], "dia": v["dia"], "drill": v["drill"], "flags": "F"})
                owner_v.append(s)
        for k, J in enumerate(joins):
            vias.append({"net": J["net"], "sid": J["sid"], "x": J["x"], "y": J["y"], "dia": J["dia"], "drill": J["drill"], "flags": "F"})
            owner_v.append(("join", k))
        for (ui, fi) in chosen_f:
            f = fac[ui][fi]
            n = units[ui]["net"]
            w, _, _, _, pid = trule.get((nets[n]["cls"], f["L"]), (100000, 0, 0, 0, -1))
            w, pid = f.get("w", w), f.get("pid", pid)
            for a_, b_ in zip(f["pts"], f["pts"][1:]):
                if a_ != b_:
                    tracks.append({"net": n, "layer": f["L"], "pid": pid, "width": w, "flags": "F", "a": a_, "b": b_})
                    owner_t.append((ui, fi))
        return {"stage": "planes", "tracks": tracks, "vias": vias, "open": [], "stats": {}}, owner_t, owner_v

    pcbr = pcbr or PCBR_DEFAULT

    n_checks = [0]

    def run_check(path):
        rep = path + ".check.txt"
        subprocess.run([pcbr, "check", os.path.join(wd, "board.pcbr"), path, "--report", rep], capture_output=True, text=True)
        if os.environ.get("PCBR_PP_KEEP_CHECKS"):
            shutil.copyfile(rep, rep + ".r%d" % n_checks[0])
            shutil.copyfile(path, path + ".r%d" % n_checks[0])
        n_checks[0] += 1
        bad_t, bad_v, rels = set(), set(), {}
        for ln in open(rep, encoding="ascii", errors="replace"):
            t = ln.split()
            if not t or t[0] != "VIOL":
                continue
            rels[t[1]] = rels.get(t[1], 0) + 1
            for lab in t[2:4]:
                m = re.match(r"^([TV])(\d+)$", lab)
                if m:
                    (bad_t if m.group(1) == "T" else bad_v).add(int(m.group(2)))
        return bad_t, bad_v, {"violations": sum(rels.values()), "by_rel": rels, "items": len(bad_t) + len(bad_v)}

    viol_hist = []

    def check_loop():
        """solve, write, check; ban what the checker reports and solve again (rounds); the last round drops it"""
        for rnd in range(rounds + 1):
            chosen_f, chosen_s, miss, st = solve()
            stats["rounds"].append(st)
            routes, owner_t, owner_v = build_routes(chosen_f, chosen_s)
            pcbr_io.write_routes(out_routes, routes, b["hash"])
            if not os.path.exists(pcbr):
                viol_hist.append(None)
                break
            bad_t, bad_v, vh = run_check(out_routes)
            viol_hist.append(vh)
            if not bad_t and not bad_v:
                break
            if rnd == rounds:
                # still reported after the last round: drop the facilities whose items are reported
                for k in bad_t:
                    banned_f.add(owner_t[k])
                for k in bad_v:
                    banned_s.add(owner_v[k])
                chosen_f = [f for f in chosen_f if f not in banned_f and not (fac[f[0]][f[1]]["kind"] == "site" and fac[f[0]][f[1]]["key"] in banned_s)]
                chosen_s = [s for s in chosen_s if s not in banned_s and any(fac[u][fi]["kind"] == "site" and fac[u][fi]["key"] == s for (u, fi) in chosen_f)]
                served = {}
                for (u, fi) in chosen_f:
                    served[u] = served.get(u, 0) + 1
                miss = [(u, units[u]["need"] - served.get(u, 0)) for u in range(len(units)) if served.get(u, 0) < units[u]["need"]]
                routes, owner_t, owner_v = build_routes(chosen_f, chosen_s)
                pcbr_io.write_routes(out_routes, routes, b["hash"])
                break
            for k in bad_t:
                banned_f.add(owner_t[k])
            for k in bad_v:
                banned_s.add(owner_v[k])
        return chosen_f, chosen_s, miss, routes, owner_t, owner_v

    chosen_f, chosen_s, miss, routes, owner_t, owner_v = check_loop()

    # ---------- WALLAWARE (PCBR_S1P_WALLAWARE=<rounds>, 12-07; default off): S3's own wall flood (`pcbr detail` with
    # PCBR_S3_WALLONLY, the run's env) on the board without and with this copper; the signal pin groups our copper walls
    # in (dead with it, alive without it) get this planner's other-net vias and stubs within WA_NEAR of their pad banned,
    # and the MILP + check loop runs again. A round stands only when walled groups + missing units fall; the best round's
    # copper is kept. Lane 12-07 (SDCTCV, 35 boards): pre-S3 copper makes 1,130 of 1,517 dead groups, S1p alone 373,
    # mostly the pins of small ICs and passives near its fanout vias. Off: nothing runs, planes.json gets no "wall".
    wa_rounds = int(os.environ.get("PCBR_S1P_WALLAWARE", "0").strip() or "0")
    wa_on = wa_rounds > 0 and os.path.exists(pcbr)
    wall_d0 = {}

    def wall_base():
        """the bare board's dead groups (one flood per plan)"""
        if "d" not in wall_d0:
            wall_d0["d"] = wall_dead(pcbr, wd, None)
        return wall_d0["d"]

    if wa_on and WA_MILP and time.time() - T0 < WA_BUDGET_S:
        Tw = time.time()
        wout = {"rounds": []}
        d0 = wall_base()
        d1 = wall_dead(pcbr, wd, out_routes)
        if d0 is None or d1 is None:
            wout["error"] = "flood"
        else:
            def wscore(d, miss_):
                return len(d - d0) + sum(k for _, k in miss_)
            best = {"score": wscore(d1, miss), "walled": len(d1 - d0), "miss": sum(k for _, k in miss), "round": 0,
                    "res": (chosen_f, chosen_s, miss, routes, owner_t, owner_v), "bans": (set(banned_f), set(banned_s))}
            wout.update(base_dead=len(d0), dead=len(d1), walled=best["walled"], miss=best["miss"])
            dcur = d1
            for wr in range(1, wa_rounds + 1):
                if time.time() - T0 > WA_BUDGET_S:
                    wout["budget_stop"] = wr
                    break
                add_f, add_s = wall_bans(dcur - d0, pads, pad_core, routes, owner_t, owner_v)
                add_f -= banned_f
                add_s -= banned_s
                if not add_f and not add_s:
                    break
                banned_f |= add_f
                banned_s |= add_s
                res = check_loop()
                dcur = wall_dead(pcbr, wd, out_routes)
                if dcur is None:
                    wout["error"] = "flood r%d" % wr
                    break
                sc = wscore(dcur, res[2])
                wout["rounds"].append({"bans_f": len(add_f), "bans_s": len(add_s), "dead": len(dcur),
                                       "walled": len(dcur - d0), "miss": sum(k for _, k in res[2]), "score": sc})
                if sc < best["score"]:
                    best.update(score=sc, walled=len(dcur - d0), miss=sum(k for _, k in res[2]), round=wr, res=res,
                                bans=(set(banned_f), set(banned_s)))
                else:
                    break
            chosen_f, chosen_s, miss, routes, owner_t, owner_v = best["res"]
            banned_f.clear(); banned_f |= best["bans"][0]
            banned_s.clear(); banned_s |= best["bans"][1]
            pcbr_io.write_routes(out_routes, routes, b["hash"])
            wout.update(kept_round=best["round"], kept_walled=best["walled"], kept_miss=best["miss"])
        wout["s"] = round(time.time() - Tw, 1)
        out["wall"] = wout
        log("S1p WALLAWARE: %s" % json.dumps({k: v for k, v in wout.items() if k != "rounds"}))
    tm["milp_check_s"] = time.time() - T4
    out["milp"] = stats["rounds"][-1]
    out["milp_rounds"] = len(stats["rounds"])
    out["milp_all"] = [{"time_limited": s_["time_limited"], "solve_s": round(s_["solve_s"], 2), "big": s_.get("big", []),
                        "backstops": s_.get("backstops", 0), "node_limited": s_.get("node_limited", 0)} for s_ in stats["rounds"]]
    out["check"] = viol_hist
    out["banned"] = {"facilities": len(banned_f), "sites": len(banned_s)}

    # ---------- misses: maze search on the pad layer (ARCH §4.2 A* stub; S3's "any root copper of n" pin) ----------
    T5 = time.time()
    def run_maze(routes, miss, conn=None, depth=0):
        """route the misses (maze); returns the routes with the new copper appended, the misses left, stats and the
        new items with their owning unit. depth 1: WA_REROUTE's retry (no wall pass of its own)"""
        extra_t, extra_v, extra_owner_t, extra_owner_v = [], [], [], []
        mz = {"tried": 0, "routed": 0, "dropped": 0, "too_far": 0, "no_path": 0, "via_retry": 0}
        if miss and not os.environ.get("PCBR_PP_NO_MAZE"):
            placed_t = [(t["layer"], LineString([t["a"], t["b"]]), t["width"] / 2.0, t["net"]) for t in routes["tracks"]]
            placed_v = []
            for v in routes["vias"]:
                s = spans[v["sid"]]
                row_ = via_row(nets[v["net"]]["cls"], v["sid"], v["x"], v["y"], v["dia"] / 2.0)
                placed_v.append((set(range(s["top"], s["bot"] + 1)), Point(v["x"], v["y"]), v["dia"] / 2.0, v["drill"] / 2.0, v["net"],
                                 row_["clr"], max(row_["hclr"], HCLR), row_["h2h"]))
            # copper already joined to the root (targets of the search, chain depth 1 of ARCH §4.2): root pads,
            # pads of served units, our same-net tracks and vias; grows with every routed miss
            conn_geo = {}

            def add_conn_pad(i):
                for L in pads[i]["layers"]:
                    for (g, r) in pad_core.get((i, L), []):
                        conn_geo.setdefault((pads[i]["net"], L), []).append(g.buffer(max(r - 10000, 0)) if r > 0 else g)

            if conn is not None:
                # the copper verify() found in the root cluster of each net
                for k_, v_ in conn.items():
                    conn_geo[k_] = list(v_)
            else:
                missed_u = {u for (u, k) in miss}
                for i in range(len(pads)):
                    if in_root[i]:
                        add_conn_pad(i)
                for ui, u in enumerate(units):
                    if ui not in missed_u:
                        for i in u["pads"]:
                            add_conn_pad(i)
                for (L2, g, r, n2) in placed_t:
                    conn_geo.setdefault((n2, L2), []).append(g.buffer(max(r * 0.5, 1000)))
                for pv in placed_v:
                    for L2 in pv[0]:
                        conn_geo.setdefault((pv[4], L2), []).append(pv[1].buffer(pv[2] * 0.5))
            same_pads_outer = {}
            for i, p in enumerate(pads):
                if fps[p["fp"]]["vip"]:
                    continue
                for L in (0, nl - 1):
                    if L in p["layers"]:
                        mk = [(g, r) for (ml, g, r) in masks.get(i, []) if ml == L] or pad_core.get((i, L), [])
                        for (g, r) in mk:
                            same_pads_outer.setdefault((p["net"], L), []).append((g, r))

            def track_block(n, L, box, w, clr, hclr, eclr, m):
                parts = []
                Ly = lay[L]
                if Ly.tree is not None:
                    idx = Ly.tree.query(box)
                    idx = idx[(Ly.net[idx] != n) | (Ly.net[idx] == 0)]
                    idx = idx[~Ly.tied(idx, n)]
                    if len(idx):
                        c_ = np.maximum(np.maximum(Ly.clr[idx], clr), crule_floor(L, "track", nets[n]["cls"])[idx])
                        parts.extend(shapely.buffer(Ly.g[idx], c_ + w / 2.0 + Ly.r[idx] + m).tolist())
                if holes.tree is not None:
                    idx = holes.tree.query(box)
                    idx = idx[(holes.net[idx] != n) | (holes.net[idx] == 0)]
                    if len(idx):
                        parts.extend(shapely.buffer(holes.g[idx], np.maximum(hole_hclr[idx], hclr) + w / 2.0 + holes.r[idx] + m).tolist())
                if edges.tree is not None:
                    idx = edges.tree.query(box)
                    if len(idx):
                        parts.extend(shapely.buffer(edges.g[idx], eclr + w / 2.0 + edges.r[idx] + m).tolist())
                for (ls, kp) in keep_t:
                    if L in ls and kp is not None and kp.intersects(box):
                        parts.append(kp.buffer(w / 2.0 + m))
                for (L2, g, r, n2) in placed_t:
                    if L2 == L and n2 != n and g.intersects(box):
                        parts.append(g.buffer(clr + r + w / 2.0 + m))
                for (n2, L2), g in protect.items():
                    if L2 == L and n2 != n and g.intersects(box):
                        parts.append(g)
                for (ls, P, rv, rd, n2, vclr, vhclr, vh2h) in placed_v:
                    if L in ls and n2 != n and P.intersects(box):
                        parts.append(P.buffer(max(max(clr, vclr) + rv, max(hclr, vhclr) + rd) + w / 2.0 + m))
                return parts

            def via_block(n, SL, box, v, m):
                rv, rd = v["dia"] / 2.0, v["drill"] / 2.0
                vc, vh, vhh = v["clr"], max(v["hclr"], HCLR), v["h2h"]
                parts = []
                for L in SL:
                    Ly = lay[L]
                    if Ly.tree is not None:
                        idx = Ly.tree.query(box)
                        idx = idx[(Ly.net[idx] != n) | (Ly.net[idx] == 0)]
                        if len(idx):
                            vc_ = np.maximum(np.maximum(Ly.clr[idx], vc), crule_floor(L, "via", nets[n]["cls"])[idx])
                            land_ = np.where(Ly.tied(idx, n), -np.inf, vc_ + rv)   # net-tie copper: hole clearance only
                            rad = np.maximum(land_, np.maximum(Ly.hclr[idx], vh) + rd) + Ly.r[idx] + m
                            parts.extend(shapely.buffer(Ly.g[idx], rad).tolist())
                    for (ls, kp) in keep_v:
                        if L in ls and kp is not None and kp.intersects(box):
                            parts.append(kp.buffer(rv + m))
                    if L in (0, nl - 1):
                        for (g, r) in same_pads_outer.get((n, L), []):
                            if g.intersects(box):
                                parts.append(g.buffer(r + rv + m))
                    for (L2, g, r, n2) in placed_t:
                        if L2 == L and n2 != n and g.intersects(box):
                            parts.append(g.buffer(max(vc + rv, vh + rd) + r + m))
                    for (n2, L2), g in protect.items():
                        if L2 == L and n2 != n and g.intersects(box):
                            parts.append(g)
                if holes.tree is not None:
                    idx = holes.tree.query(box)
                    if len(idx):
                        rad = np.maximum(holes.clr[idx], vhh) + rd + holes.r[idx] + m
                        other = (holes.net[idx] != n) | (holes.net[idx] == 0)
                        rad = np.where(other, np.maximum(rad, np.maximum(hole_hclr[idx], vh) + rv + holes.r[idx] + m), rad)
                        parts.extend(shapely.buffer(holes.g[idx], rad).tolist())
                if edges.tree is not None:
                    idx = edges.tree.query(box)
                    if len(idx):
                        parts.extend(shapely.buffer(edges.g[idx], v["eclr"] + rv + edges.r[idx] + m).tolist())
                for (ls, P, rv2, rd2, n2, vclr, vhclr, vh2h) in placed_v:
                    if ls & set(SL) and P.intersects(box):
                        rr = max(vhh, vh2h) + rd + rd2
                        if n2 != n:
                            rr = max(rr, max(vc, vclr) + rv + rv2, max(vh, vhclr) + max(rd + rv2, rv + rd2))
                        parts.append(P.buffer(rr + m))
                return parts

            def maze(ui, i, avoid, scale=1.0):
                """route pad i of unit ui on its layer to root copper (fill, root pad, a placed same-net via) or to a
                legal via stack reaching the root; returns (tracks pts, via (x, y, chain) or None, length) or a reason"""
                n = units[ui]["net"]
                cls = nets[n]["cls"]
                Lp = pad_layer(i)
                px, py = pads[i]["x"], pads[i]["y"]
                P = Point(px, py)
                w, clr, hclr, eclr, pid = trule.get((cls, Lp), (100000, 125000, 150000, 500000, -1))
                hclr = max(hclr, HCLR)
                dr = [root_fill[(n, L)].distance(P) for L in range(nl) if (n, L) in root_fill]
                cg = conn_geo.get((n, Lp), [])
                if cg:
                    cgd = shapely.distance(np.array(cg, dtype=object), P)
                    dr.append(float(cgd.min()))
                if not dr:
                    return "no_root"
                droot = min(dr)
                half = min(max(droot + 2.5 * MM, 3.0 * MM) * scale, 25.0 * MM)
                if droot > 25.0 * MM:
                    return "too_far"
                g = 50000 if half <= 5 * MM else (75000 if half <= 10 * MM else 100000)
                K = int(half // g)
                ks = np.arange(-K, K + 1)
                X, Y = np.meshgrid(px + ks * g, py + ks * g)
                Wd = len(ks)
                box = shapely.box(px - half - 1.5 * MM, py - half - 1.5 * MM, px + half + 1.5 * MM, py + half + 1.5 * MM)
                # grid margin: a move between two free cells passes an obstacle edge of radius >= 0.1 mm by at most g^2 / 8R
                tb = track_block(n, Lp, box, w, clr, hclr, eclr, g * g / 800000.0 + 2000)
                pts_ = shapely.points(X.ravel(), Y.ravel())
                inside = shapely.contains_xy(outline, X, Y)
                free = ~raster_hit(tb, pts_, X.shape) & inside
                # sources: every free cell inside the pad's copper (a track may leave the pad anywhere), else its centre
                own = shapely.union_all([gg.buffer(rr) if rr > 0 else gg for (gg, rr) in pad_core.get((i, Lp), [])])
                src_m = shapely.contains_xy(own, X, Y) & free if not own.is_empty else np.zeros(X.shape, dtype=bool)
                if not src_m.any():
                    src_m[K, K] = True
                    free[K, K] = True
                tgt = np.zeros(X.shape, dtype=bool)
                if (n, Lp) in root_fill:
                    tgt |= shapely.contains_xy(root_fill[(n, Lp)], X, Y)
                if cg:
                    near = [cg[k] for k in np.flatnonzero(cgd <= 1.5 * half)]
                    if near:
                        tgt |= raster_hit(near, pts_, X.shape)
                tgt &= free
                vcost = np.full(X.shape, np.inf)
                vci = np.full(X.shape, -1, dtype=np.int64)
                chains = stacks_from(Lp)
                for ci, (chain, lays) in enumerate(chains):
                    v = via_row(cls, chain[0], px, py, 300000)
                    if v is None:
                        continue
                    rg = [root_fill[(n, L)] for L in lays if L != Lp and (n, L) in root_fill]
                    if not rg:
                        continue
                    reach = np.zeros(X.shape, dtype=bool)
                    for g_ in rg:
                        reach |= shapely.contains_xy(g_, X, Y)
                    if not reach.any():
                        continue
                    SL = sorted(set(L for sid in chain for L in range(spans[sid]["top"], spans[sid]["bot"] + 1)))
                    vbm = raster_hit(via_block(n, SL, box, v, 2000), pts_, X.shape)
                    ok = reach & free & ~vbm & inside
                    if DEBUG == "%s:%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]):
                        log("DBG chain %s: reach %d, reach&free %d, reach&viafree %d, ok %d" % (
                            chain, int(reach.sum()), int((reach & free).sum()),
                            int((reach & ~vbm).sum()), int(ok.sum())))
                        for (a_, b_) in list(zip(*np.nonzero(reach)))[:: max(1, int(reach.sum()) // 12)]:
                            log("DBG   reach cell (%d,%d): %s" % (X[a_, b_], Y[a_, b_], why_via(int(X[a_, b_]), int(Y[a_, b_]), n, chain)))
                    cost = lam * len(chain) + 0.3 * MM * sum(1 for L in SL if role[L] == "S")
                    better = ok & (cost < vcost)
                    vcost[better] = cost
                    vci[better] = ci
                for (a_, b_) in avoid:
                    vcost[a_, b_] = np.inf
                # cells over another zone net's bare fill on this layer cost (1 + FILL_PEN) x: a track there knocks the
                # fill out and can cut that net's pads off (H22: VSYS tracks on F.Cu round U1 / U7 leave their GND
                # pads in 0.2 mm2 islands); a via to the plane is preferred
                ofill = [g_ for (n2, L2), g_ in fills_u.items() if L2 == Lp and n2 != n and g_.intersects(box)]
                pen = raster_hit(ofill, pts_, X.shape).astype(np.float64) * FILL_PEN if ofill and FILL_PEN > 0 else None
                # Dijkstra over the free cells (scipy csgraph, multi-source); ends: copper targets, or a via at its price
                F = free
                nf = int(F.sum())
                ids = np.full(F.shape, -1, dtype=np.int64)
                ids[F] = np.arange(nf)
                rows, cols, ws = [], [], []
                for (dr_, dc_, f_) in ((0, 1, 1.0), (1, 0, 1.0), (1, 1, 1.4142135623730951), (1, -1, 1.4142135623730951)):
                    c0, c1 = max(0, -dc_), Wd - max(0, dc_)
                    A_ = ids[0:Wd - dr_, c0:c1]
                    B_ = ids[dr_:Wd, c0 + dc_:c1 + dc_]
                    m_ = (A_ >= 0) & (B_ >= 0)
                    rows.append(A_[m_])
                    cols.append(B_[m_])
                    if pen is None:
                        ws.append(np.full(int(m_.sum()), f_ * g))
                    else:
                        pa = pen[0:Wd - dr_, c0:c1][m_]
                        pb = pen[dr_:Wd, c0 + dc_:c1 + dc_][m_]
                        ws.append(f_ * g * (1.0 + 0.5 * (pa + pb)))
                Gm = csr_matrix((np.concatenate(ws), (np.concatenate(rows), np.concatenate(cols))), shape=(nf, nf))
                src = ids[src_m]
                src = src[src >= 0]
                limit = 3.0 * half * (1.0 + (FILL_PEN if pen is not None else 0.0)) + lam * 3
                dist_, pred_, _ = cs_dijkstra(Gm, directed=False, indices=src, min_only=True, return_predecessors=True, limit=limit)
                flat_of = np.flatnonzero(F.ravel())
                end, best = None, np.inf
                tm_ = tgt & F
                if tm_.any():
                    tid = ids[tm_]
                    k_ = int(np.argmin(dist_[tid]))
                    if np.isfinite(dist_[tid[k_]]):
                        best, end = float(dist_[tid[k_]]), ("cu", int(tid[k_]))
                vm_ = np.isfinite(vcost) & F
                if vm_.any():
                    vid = ids[vm_]
                    cv = dist_[vid] + vcost[vm_]
                    k_ = int(np.argmin(cv))
                    if cv[k_] < best:
                        best, end = float(cv[k_]), ("via", int(vid[k_]))
                if DEBUG == "%s:%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]):
                    log("DBG maze L%d half %.2f g %d: free %d/%d tgt %d via-ok %d reached %d end %s" % (
                        Lp, half / MM, g, nf, free.size, int(tgt.sum()), int(np.isfinite(vcost).sum()), int(np.isfinite(dist_).sum()), end))
                if end is None:
                    return "no_path"
                cells = []
                u = end[1]
                while u >= 0:
                    cells.append(int(flat_of[u]))
                    u = int(pred_[u])
                cells.reverse()
                end = (end[0], cells[-1])
                pts = [(int(X.flat[u]), int(Y.flat[u])) for u in cells]
                # corners only, then shortcut with octilinear one/two-segment paths that stay on free cells
                cor = [pts[0]]
                for k in range(1, len(pts) - 1):
                    d1 = (pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1])
                    d2 = (pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
                    if d1 != d2:
                        cor.append(pts[k])
                if len(pts) > 1:
                    cor.append(pts[-1])

                def on_free(path):
                    for a_, b_ in zip(path, path[1:]):
                        ln = math.hypot(b_[0] - a_[0], b_[1] - a_[1])
                        ns = max(1, int(ln / (0.5 * g)))
                        for k in range(ns + 1):
                            x = a_[0] + (b_[0] - a_[0]) * k / ns
                            y = a_[1] + (b_[1] - a_[1]) * k / ns
                            cc = int(round((x - px) / g)) + K
                            rr = int(round((y - py) / g)) + K
                            if not (0 <= rr < Wd and 0 <= cc < Wd) or not free[rr, cc]:
                                return False
                    return True

                out_pts = [cor[0]]
                k = 0
                while k < len(cor) - 1:
                    nxt = k + 1
                    best_path = [cor[k], cor[k + 1]]
                    for j in range(len(cor) - 1, k + 1, -1):
                        for path in oct_paths(cor[k], cor[j]):
                            if on_free(path):
                                nxt, best_path = j, path
                                break
                        if nxt == j:
                            break
                    out_pts.extend(best_path[1:])
                    k = nxt
                clean = [out_pts[0]]
                for q in out_pts[1:]:
                    if q != clean[-1]:
                        clean.append(q)
                via = None
                if end[0] == "via":
                    rr, cc = divmod(end[1], Wd)
                    via = (int(X[rr, cc]), int(Y[rr, cc]), chains[int(vci[rr, cc])][0], (rr, cc))
                return clean, via, Lp, w, pid

            order = sorted(miss, key=lambda uk: min([root_fill[(units[uk[0]]["net"], L)].distance(Point(pads[units[uk[0]]["pads"][0]]["x"], pads[units[uk[0]]["pads"][0]]["y"]))
                                                    for L in range(nl) if (units[uk[0]]["net"], L) in root_fill] or [1e18]))
            still = list(order)
            changed = None
            for pass_ in range(2):   # a second pass sees the copper the first pass joined (nets that got some)
                order, still = still, []
                now = set()
                for (ui, k) in order:
                    if changed is not None and units[ui]["net"] not in changed:
                        still.append((ui, k))
                        continue
                    got = 0
                    for i in units[ui]["pads"]:
                        if got >= k:
                            break
                        mz["tried"] += 1
                        avoid = set()
                        res = None
                        scale = 1.0
                        for attempt in range(5):
                            res = maze(ui, i, avoid, scale)
                            if res == "no_path" and scale < 2.0:
                                scale *= 2.5   # the nearest root copper may be unusable: look wider
                                continue
                            if isinstance(res, str):
                                break
                            pts, via, Lp, w, pid = res
                            if via is None or via_ok(via[0], via[1], units[ui]["net"], via[2])[0]:
                                break
                            avoid.add(via[3])
                            mz["via_retry"] += 1
                            res = "via_failed"
                        if isinstance(res, str):
                            mz[res] = mz.get(res, 0) + 1
                            continue
                        pts, via, Lp, w, pid = res
                        n = units[ui]["net"]
                        for a_, b_ in zip(pts, pts[1:]):
                            extra_t.append({"net": n, "layer": Lp, "pid": pid, "width": w, "flags": "F", "a": a_, "b": b_})
                            extra_owner_t.append(ui)
                            placed_t.append((Lp, LineString([a_, b_]), w / 2.0, n))
                            conn_geo.setdefault((n, Lp), []).append(LineString([a_, b_]).buffer(max(w * 0.25, 1000)))
                        if via is not None:
                            x, y, chain, _ = via
                            for sid in chain:
                                v = via_row(nets[n]["cls"], sid, x, y, 300000)
                                extra_v.append({"net": n, "sid": sid, "x": x, "y": y, "dia": v["dia"], "drill": v["drill"], "flags": "F"})
                                extra_owner_v.append(ui)
                                s = spans[sid]
                                placed_v.append((set(range(s["top"], s["bot"] + 1)), Point(x, y), v["dia"] / 2.0, v["drill"] / 2.0, n,
                                                 v["clr"], max(v["hclr"], HCLR), v["h2h"]))
                                for L2 in range(s["top"], s["bot"] + 1):
                                    conn_geo.setdefault((n, L2), []).append(Point(x, y).buffer(v["dia"] / 4.0))
                        got += 1
                        for i2 in units[ui]["pads"]:
                            add_conn_pad(i2)
                    if got:
                        now.add(units[ui]["net"])
                    if got < k:
                        still.append((ui, k - got))
                changed = now
                if not changed:
                    break
            # the checker on everything; a maze route with a reported item is dropped (its unit stays a miss)
            if extra_t or extra_v:
                for _ in range(3):
                    allr = {"stage": "planes", "tracks": routes["tracks"] + extra_t, "vias": routes["vias"] + extra_v, "open": [], "stats": {}}
                    pcbr_io.write_routes(out_routes, allr, b["hash"])
                    bad_t, bad_v, vh = run_check(out_routes)
                    viol_hist.append(vh)
                    nt0, nv0 = len(routes["tracks"]), len(routes["vias"])
                    bad_u = {extra_owner_t[k - nt0] for k in bad_t if k >= nt0} | {extra_owner_v[k - nv0] for k in bad_v if k >= nv0}
                    if not bad_u:
                        break
                    mz["dropped"] += len(bad_u)
                    keep_t_ = [k for k in range(len(extra_t)) if extra_owner_t[k] not in bad_u]
                    keep_v_ = [k for k in range(len(extra_v)) if extra_owner_v[k] not in bad_u]
                    extra_t = [extra_t[k] for k in keep_t_]
                    extra_owner_t = [extra_owner_t[k] for k in keep_t_]
                    extra_v = [extra_v[k] for k in keep_v_]
                    extra_owner_v = [extra_owner_v[k] for k in keep_v_]
                    for u in bad_u:
                        if not any(s_[0] == u for s_ in still):
                            still.append((u, units[u]["need"] if units[u]["need"] == 1 else 1))
            # WALLAWARE on the maze (PCBR_S1P_WA_MAZE=1 with PCBR_S1P_WALLAWARE >= 1; 12-07): S3's wall flood on everything;
            # a maze route with an item within WA_NEAR of a signal pin group it walls in is dropped as a reported one is
            # (its unit stays a miss: the verify after this call and S3's ONLY lines take it). Lane H06: the MILP's copper
            # walls 6 groups in, the planner's final copper 28.
            if WA_MAZE and wa_on and (extra_t or extra_v) and depth == 0:
                for _ in range(2):
                    d0_ = wall_base()
                    if d0_ is None or time.time() - T0 > WA_BUDGET_S:
                        break
                    allr = {"stage": "planes", "tracks": routes["tracks"] + extra_t, "vias": routes["vias"] + extra_v, "open": [], "stats": {}}
                    pcbr_io.write_routes(out_routes, allr, b["hash"])
                    d_ = wall_dead(pcbr, wd, out_routes)
                    if d_ is None:
                        break
                    bf_, bs_ = wall_bans(d_ - d0_, pads, pad_core, {"tracks": extra_t, "vias": extra_v}, extra_owner_t, extra_owner_v)
                    bad_u = set(bf_) | set(bs_)   # the maze items' owners are unit ids
                    mz["wall_walled"] = mz.get("wall_walled", []) + [len(d_ - d0_)]
                    if not bad_u:
                        break
                    mz["wall_dropped"] = mz.get("wall_dropped", 0) + len(bad_u)
                    keep_t_ = [k for k in range(len(extra_t)) if extra_owner_t[k] not in bad_u]
                    keep_v_ = [k for k in range(len(extra_v)) if extra_owner_v[k] not in bad_u]
                    extra_t = [extra_t[k] for k in keep_t_]
                    extra_owner_t = [extra_owner_t[k] for k in keep_t_]
                    extra_v = [extra_v[k] for k in keep_v_]
                    extra_owner_v = [extra_owner_v[k] for k in keep_v_]
                    for u in bad_u:
                        if not any(s_[0] == u for s_ in still):
                            still.append((u, units[u]["need"] if units[u]["need"] == 1 else 1))
                    if WA_REROUTE:
                        # PCBR_S1P_WA_MAZE=2: the walled pads get a halo closed to every other net on every layer
                        # (`protect`, as the plane necks are) and the dropped units are routed again around it at once,
                        # so the power pins stay with the planner (MWA 12-08: dropping them for S3 cost S3 its
                        # iterations on the big boards, H01 +103)
                        for (wn, wpid) in d_ - d0_:
                            if not (0 <= wpid < len(pads)):
                                continue
                            gs = [gg.buffer(rr) if rr > 0 else gg for L_ in pads[wpid]["layers"] for (gg, rr) in pad_core.get((wpid, L_), [])]
                            if not gs:
                                continue
                            halo = shapely.ops.unary_union(gs).buffer(WA_HALO)
                            for L_ in range(nl):
                                protect[(wn, L_)] = halo if (wn, L_) not in protect else protect[(wn, L_)].union(halo)
                        retry = [(u, k_) for (u, k_) in still if u in bad_u]
                        base_r = {"stage": "planes", "tracks": routes["tracks"] + extra_t, "vias": routes["vias"] + extra_v, "open": [], "stats": {}}
                        _r2, still2, _mz2, xt_, xv_, xot_, xov_ = run_maze(base_r, retry, conn=conn, depth=1)
                        extra_t += xt_
                        extra_v += xv_
                        extra_owner_t += xot_
                        extra_owner_v += xov_
                        mz["wall_rerouted"] = mz.get("wall_rerouted", 0) + sum(k_ for _, k_ in retry) - sum(k_ for _, k_ in still2)
                        still = [s_ for s_ in still if s_[0] not in bad_u] + list(still2)
            mz["routed"] = sum(k for _, k in miss) - sum(k for _, k in still)
            miss = still
        routes = {"stage": "planes", "tracks": routes["tracks"] + extra_t, "vias": routes["vias"] + extra_v, "open": [], "stats": {}}
        return routes, miss, mz, extra_t, extra_v, extra_owner_t, extra_owner_v

    pad_geo_cache = {}

    def pad_geo(i, L):
        k = (i, L)
        if k not in pad_geo_cache:
            gs = [gg.buffer(rr) if rr > 0 else gg for (gg, rr) in pad_core.get(k, [])]
            pad_geo_cache[k] = shapely.union_all(gs) if gs else None
        return pad_geo_cache[k]

    zone_at, zpar = {}, {}
    for z in b["zones"]:
        if z["net"] > 0:
            for L in z["layers"]:
                zone_at.setdefault((z["net"], L), z)
                c0, w0 = zpar.get((z["net"], L), (0, 0))
                zpar[(z["net"], L)] = (max(c0, z["clr"]), max(w0, z["min_width"]))
    fills_by = {}
    for (n_, L_, g_) in fill_items:
        fills_by.setdefault((n_, L_), []).append(g_)
    fills_u = {k: shapely.union_all(v) for k, v in fills_by.items()}
    root_fill0 = dict(root_fill)

    def geoms_of(g):
        return [] if g.is_empty else list(getattr(g, "geoms", [g]))

    ucl = {}   # unconnected non-ball pad -> its cluster in the last verify()
    last_pieces = {}   # (net, layer) -> fill pieces after our knockouts, in the last verify()

    th_pl = {}   # (pad, layer) -> THERMAL record (FORMAT.md item 22)
    for t_ in b.get("thermals", []):
        th_pl.setdefault((t_["pid"], t_["layer"]), t_)

    def verify(routes):
        """ARCH §4.2 last paragraph / §1.6, as KiCad's refill will see it: every bare fill of a zone net loses the
        knockouts of our copper of other nets (via land + clearance, via hole + hole clearance, track + clearance,
        then the zone's min-width pruning); then per zone net a union-find over its pads, our copper and the fill
        pieces. Returns the non-ball pads outside the root cluster, the cutters (our copper in a neck whose split-off
        side holds something of the net, or on the spokes of a pad it starves or cuts off), the areas to close to
        other nets, the root-cluster copper (maze targets), the root-cluster fill eroded by 0.2 mm, and statistics."""
        per_layer = {}
        for j, v in enumerate(routes["vias"]):
            s = spans[v["sid"]]
            row_ = via_row(nets[v["net"]]["cls"], v["sid"], v["x"], v["y"], v["dia"] / 2.0)
            for L in range(s["top"], s["bot"] + 1):
                per_layer.setdefault(L, []).append(("V", j, Point(v["x"], v["y"]), v["dia"] / 2.0, v["drill"] / 2.0, row_["clr"], v["net"]))
        for j, t in enumerate(routes["tracks"]):
            tr_ = trule.get((nets[t["net"]]["cls"], t["layer"]), (0, 0, 0, 0, 0))
            per_layer.setdefault(t["layer"], []).append(("T", j, LineString([t["a"], t["b"]]), t["width"] / 2.0, 0.0, tr_[1], t["net"]))
        st = {"layers_changed": 0, "pieces_split": 0, "starved_pads": 0, "spoke_cut_pads": 0}
        cutters, neck, pieces, changed = set(), {}, {}, set()
        dead = set()   # (pad, layer): every bare-fill spoke of a THERMAL pad reached by our foreign copper
        tl_by = {}
        for j, t in enumerate(routes["tracks"]):
            tl_by.setdefault((t["net"], t["layer"]), []).append(j)
        for (n, L), bare_g in fills_u.items():
            items = per_layer.get(L, [])
            zc, mw = zpar.get((n, L), (0, 0))
            bb = bare_g.bounds
            ko, ko_it = [], []
            for (kind, j, g, r, rd, iclr, n2) in items:
                if n2 == n:
                    continue
                x0, y0, x1, y1 = g.bounds
                if x1 < bb[0] - MM or x0 > bb[2] + MM or y1 < bb[1] - MM or y0 > bb[3] + MM:
                    continue
                rad = (max(r + max(zc, iclr), rd + HCLR) if kind == "V" else r + max(zc, iclr)) + KO_MARGIN
                ko.append(g.buffer(rad))
                ko_it.append((kind, j))
            kou = shapely.union_all(ko) if ko else None
            if kou is None or not kou.intersects(bare_g):
                pieces[(n, L)] = geoms_of(bare_g)
                continue
            st["layers_changed"] += 1
            changed.add((n, L))
            new = bare_g.difference(kou)
            if mw > 0:
                new = new.buffer(-mw / 2.0 + 1).buffer(mw / 2.0 - 1)
            new_p = geoms_of(new)
            pieces[(n, L)] = new_p
            own_tree = None
            for P in geoms_of(bare_g):
                sub = [q for q in new_p if P.contains(q.representative_point())]
                if len(sub) < 2:
                    continue
                sub.sort(key=lambda q: -q.area)
                st["pieces_split"] += len(sub) - 1
                # pieces holding nothing of the net (no pad, none of our copper) are KiCad's removed islands
                if own_tree is None:
                    og = [g for (kind, j, g, r, rd, iclr, n2) in items if n2 == n]
                    og += [pad_geo(i, L) for i in zpads.get(n, []) if L in pads[i]["layers"] and pad_geo(i, L) is not None]
                    own_tree = shapely.STRtree(og) if og else False
                rel = [q for q in sub[1:] if own_tree is not False and len(own_tree.query(q, predicate="intersects"))]
                if not rel:
                    continue
                reach_ = mw / 2.0 + 2 * ERODE
                for kg, it in zip(ko, ko_it):
                    if kg.distance(sub[0]) <= reach_ and any(kg.distance(q) <= reach_ for q in rel):
                        cutters.add(it)
                        neck.setdefault((n, L), []).append(kg)
            # thermal spokes of the pads this fill joins
            ko_tree = shapely.STRtree(ko)
            np_tree = shapely.STRtree(new_p) if new_p else None
            z = zone_at.get((n, L))
            for i in zpads.get(n, []):
                if ball[i] or L not in pads[i]["layers"]:
                    continue
                pg_ = pad_geo(i, L)
                if pg_ is None:
                    continue
                rec = th_pl.get((i, L)) if THERMAL_EXACT else None
                if rec is not None:
                    # KiCad's spokes (check.rs relation 8): a spoke dies when a foreign knockout reaches m-t; a
                    # same-net track of ours leaving the pad counts as one; none alive = the pad is off this fill
                    av_ = [LineString([s_["m"], s_["t"]]).buffer(rec["spoke_w"] / 2.0) for s_ in rec["spokes"] if s_["avail"]]
                    if not av_:
                        continue
                    blk, alive = set(), 0
                    for cg in av_:
                        hit = ko_tree.query(cg, predicate="intersects") if ko else []
                        if len(hit):
                            blk.update(int(q) for q in hit)
                        else:
                            alive += 1
                    for j in tl_by.get((n, L), []):
                        t = routes["tracks"][j]
                        ia, ib = pg_.intersects(Point(t["a"])), pg_.intersects(Point(t["b"]))
                        if ia != ib:
                            alive += 1
                    if alive == 0:
                        dead.add((i, L))
                        st["spoke_dead_pads"] = st.get("spoke_dead_pads", 0) + 1
                        for q in blk:
                            cutters.add(ko_it[q])
                        neck.setdefault((n, L), []).append(shapely.union_all(av_).buffer(zc + 0.25 * MM))
                    continue
                gap = pads[i].get("th_gap", -1)
                gap = gap if gap is not None and gap >= 0 else (z["th_gap"] if z else 500000)
                zone_ = pg_.buffer(gap + 0.3 * MM)
                near = ko_tree.query(zone_, predicate="intersects")
                if len(near) == 0:
                    continue
                ring = pg_.buffer(10000)
                bx = ring.bounds
                c0 = shapely.clip_by_rect(bare_g, *bx).intersection(ring)
                k0 = len(geoms_of(c0))
                if k0 == 0:
                    continue
                k1 = 0
                if np_tree is not None:
                    # a spoke counts only if it still joins a real piece of the fill (a cut spoke leaves a stub on the pad)
                    sw = pads[i].get("th_spoke", -1)
                    sw = sw if sw is not None and sw > 0 else (z["th_spoke"] if z else 250000)
                    amin = max(0.2 * MM * MM, 4.0 * sw * (gap + sw))
                    idx = [q for q in np_tree.query(ring, predicate="intersects") if new_p[q].area >= amin]
                    if idx:
                        c1 = shapely.union_all([shapely.clip_by_rect(new_p[q], *bx) for q in idx]).intersection(ring)
                        k1 = len(geoms_of(c1))
                conn = pads[i].get("zconn") or (z["connect"] if z else "solid")
                thermal = conn == "thermal" or (conn == "tht" and pads[i]["attr"] == "pth")
                minsp = z["min_spokes"] if z else 2
                starved = thermal and k1 < k0 and k1 < minsp
                if starved or k1 == 0:
                    st["starved_pads" if starved else "spoke_cut_pads"] += 1
                    for q in near:
                        cutters.add(ko_it[q])
                        neck.setdefault((n, L), []).append(ko[q].intersection(zone_))
        # union-find per zone net: pads, our copper, fill pieces
        t_by, v_by = {}, {}
        for j, t in enumerate(routes["tracks"]):
            t_by.setdefault(t["net"], []).append(j)
        for j, v in enumerate(routes["vias"]):
            v_by.setdefault(v["net"], []).append(j)
        unconn, targets, rootfill = {}, {}, {}
        ucl.clear()
        for n in root_comp:
            nodes, by_L = [], {}

            def add(k, L, g):
                by_L.setdefault(L, []).append((g, k))

            for i in zpads.get(n, []):
                k = len(nodes)
                nodes.append(("pad", i))
                for L in pads[i]["layers"]:
                    g = pad_geo(i, L)
                    if g is not None and (i, L) not in dead:
                        add(k, L, g)
            for j in t_by.get(n, []):
                t = routes["tracks"][j]
                k = len(nodes)
                nodes.append(("T", j))
                add(k, t["layer"], LineString([t["a"], t["b"]]).buffer(t["width"] / 2.0))
            for j in v_by.get(n, []):
                v = routes["vias"][j]
                s = spans[v["sid"]]
                k = len(nodes)
                nodes.append(("V", j))
                for L in range(s["top"], s["bot"] + 1):
                    add(k, L, Point(v["x"], v["y"]).buffer(v["dia"] / 2.0))
            for L in range(nl):
                for q in pieces.get((n, L), []):
                    k = len(nodes)
                    nodes.append(("F", L, q))
                    add(k, L, q)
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
            # the root cluster holds the fill piece with the most overlap with the root's bare fill (a piece can
            # spill over a touching non-root fill, so its representative point need not lie in the root)
            best, rc = 0.0, None
            for k, nd in enumerate(nodes):
                if nd[0] == "F" and (n, nd[1]) in root_bare and nd[2].area > best and nd[2].intersects(root_bare[(n, nd[1])]):
                    ov = nd[2].intersection(root_bare[(n, nd[1])]).area
                    if ov > best:
                        best, rc = ov, find(k)
            b0, rc0 = -1.0, None   # the rule before 11-14 (representative point inside the root), for attribution
            for k, nd in enumerate(nodes):
                if nd[0] == "F" and (n, nd[1]) in root_bare and nd[2].area > b0 and root_bare[(n, nd[1])].contains(nd[2].representative_point()):
                    b0, rc0 = nd[2].area, find(k)
            if rc0 != rc:
                st["root_pick_changed"] = st.get("root_pick_changed", 0) + 1
            if rc is None:
                continue
            bad = [nd[1] for k, nd in enumerate(nodes) if nd[0] == "pad" and not skip[nd[1]] and find(k) != rc]
            if bad:
                unconn[n] = bad
                for k, nd in enumerate(nodes):
                    if nd[0] == "pad" and not skip[nd[1]] and find(k) != rc:
                        ucl[nd[1]] = (n, find(k))
            per_fill = {}
            for k, nd in enumerate(nodes):
                if find(k) != rc:
                    continue
                if nd[0] == "pad":
                    for L in pads[nd[1]]["layers"]:
                        for (g, r) in pad_core.get((nd[1], L), []):
                            targets.setdefault((n, L), []).append(g.buffer(max(r - 10000, 0)) if r > 0 else g)
                elif nd[0] == "T":
                    t = routes["tracks"][nd[1]]
                    targets.setdefault((n, t["layer"]), []).append(LineString([t["a"], t["b"]]).buffer(max(t["width"] * 0.25, 1000)))
                elif nd[0] == "V":
                    v = routes["vias"][nd[1]]
                    s = spans[v["sid"]]
                    for L in range(s["top"], s["bot"] + 1):
                        targets.setdefault((n, L), []).append(Point(v["x"], v["y"]).buffer(v["dia"] / 4.0))
                else:
                    per_fill.setdefault(nd[1], []).append(nd[2])
            for L, qs in per_fill.items():
                if (n, L) not in changed and len(qs) == len(pieces.get((n, L), [])) and (n, L) in root_fill0:
                    rootfill[(n, L)] = root_fill0[(n, L)]
                    continue
                e = shapely.union_all(qs).buffer(-ERODE)
                if not e.is_empty:
                    shapely.prepare(e)
                    rootfill[(n, L)] = e
        st["unconnected_pads"] = sum(len(v) for v in unconn.values())
        st["unconnected_pads_outside_arrays"] = sum(1 for v in unconn.values() for i in v if not in_array(pads[i]["x"], pads[i]["y"]))
        st["cutters"] = len(cutters)
        last_pieces.clear()
        last_pieces.update(pieces)
        return unconn, cutters, {k: shapely.union_all(v) for k, v in neck.items()}, targets, rootfill, st

    own_t = [("fac", o) for o in owner_t]
    own_v = [("site", s) for s in owner_v]
    protect = {}   # (net, layer) -> plane necks and spoke areas closed to the copper of other nets
    miss_d = dict(miss)
    integ, mz_all = [], []
    n_units0 = len(units)

    def drop_items(routes, own_t, own_v, drop):
        """remove the copper of the owners in `drop`; a site with no unit left loses its vias; returns the routes,
        owners and the units that lost a connection"""
        global_lost = {}
        sites_cut = {o[1] for o in drop if o[0] == "site"}
        for (u, fi) in chosen_f:
            f = fac[u][fi]
            if ("fac", (u, fi)) in drop or (f["kind"] == "site" and f["key"] in sites_cut):
                drop.add(("fac", (u, fi)))
                global_lost[u] = global_lost.get(u, 0) + 1
        for o in drop:
            if o[0] == "maze":
                global_lost[o[1]] = global_lost.get(o[1], 0) + 1
        chosen_f[:] = [f for f in chosen_f if ("fac", f) not in drop]
        users = {fac[u][fi]["key"] for (u, fi) in chosen_f if fac[u][fi]["kind"] == "site"}
        for s in chosen_s:
            if s not in users:
                drop.add(("site", s))
        chosen_s[:] = [s for s in chosen_s if s in users]
        kt = [j for j in range(len(routes["tracks"])) if own_t[j] not in drop]
        kv = [j for j in range(len(routes["vias"])) if own_v[j] not in drop]
        routes = {"stage": "planes", "tracks": [routes["tracks"][j] for j in kt], "vias": [routes["vias"][j] for j in kv], "open": [], "stats": {}}
        return routes, [own_t[j] for j in kt], [own_v[j] for j in kv], global_lost

    changed_nets = None
    n_rounds = 5 if not os.environ.get("PCBR_PP_NO_INTEGRITY") else 1
    best = None   # (score, snapshot): the verified state with the fewest unconnected pads outside the arrays

    def snapshot():
        return ({"stage": "planes", "tracks": list(routes["tracks"]), "vias": list(routes["vias"]), "open": [], "stats": {}},
                list(own_t), list(own_v), list(chosen_f), list(chosen_s), dict(miss_d), dict(root_fill))

    for irnd in range(n_rounds):
        unconn, cutters, necks, targets, rootfill, ist = verify(routes)
        ist["action"] = "-"
        integ.append(ist)
        root_fill.clear()
        root_fill.update(rootfill)
        score =(ist["unconnected_pads_outside_arrays"], ist["unconnected_pads"], len(routes["vias"]))
        if best is None or score < best[0]:
            best = (score, snapshot(), irnd, {i for lst in unconn.values() for i in lst}, dict(last_pieces))
        if irnd == n_rounds - 1:
            break
        if irnd == 0 and cutters:
            # first: take the cutting copper out of the necks and off the spokes (its units are searched again,
            # those areas are closed to other nets), so the planes stay whole and the bare-fill pads keep their spokes
            drop = {own_v[j] for (kind, j) in cutters if kind == "V"} | {own_t[j] for (kind, j) in cutters if kind == "T"}
            drop = {o for o in drop if not (o[0] == "site" and isinstance(o[1], tuple) and o[1][0] == "join")}   # island joins stay
            for k_, g_ in necks.items():
                protect[k_] = g_ if k_ not in protect else protect[k_].union(g_)
            routes, own_t, own_v, lost = drop_items(routes, own_t, own_v, drop)
            for u, k in lost.items():
                miss_d[u] = min(units[u]["need"], miss_d.get(u, 0) + k)
            ist["action"] = "cutters"
            continue
        # pads outside the root cluster are routed again, grouped by the cluster they are in now: a unit holding
        # exactly those pads is redone as it is; pads a cut took out of their bare-fill unit (or that had none)
        # become a new unit per cluster (the maze routes a unit from its first pad, the rest joined by fill)
        redo = set()

        def new_unit(n, pis):
            units.append({"net": n, "pads": list(pis), "need": 1, "island": False})
            fac.append([])
            own_sites.append([])
            unit_KR.append(kr(nets[n]["cls"]))
            u = len(units) - 1
            for i in pis:
                in_root[i] = False
                pad_unit[i] = u
            return u

        for n, lst in unconn.items():
            groups = {}
            for i in lst:
                groups.setdefault(ucl.get(i, (n, -1 - i)), []).append(i)
            for cid, pis in sorted(groups.items(), key=lambda kv: min(kv[1])):
                single = [i for i in pis if pad_unit.get(i) is not None and len(units[pad_unit[i]]["pads"]) == 1]
                rest = [i for i in pis if i not in single]
                us = [pad_unit[i] for i in single]
                if rest:
                    ur = {pad_unit.get(i) for i in rest}
                    u0 = next(iter(ur))
                    if len(ur) == 1 and u0 is not None and set(units[u0]["pads"]) == set(rest):
                        us.append(u0)
                    else:
                        for i in rest:
                            u1 = pad_unit.get(i)
                            if u1 is not None and i in units[u1]["pads"] and len(units[u1]["pads"]) > 1:
                                units[u1]["pads"].remove(i)
                        us.append(new_unit(n, rest))
                for u in us:
                    if u not in miss_d:
                        redo.add(u)
        if redo:
            drop = {("maze", u) for u in redo} | {("fac", (u, fi)) for (u, fi) in chosen_f if u in redo}
            routes, own_t, own_v, lost = drop_items(routes, own_t, own_v, drop)
            for u in redo:
                miss_d[u] = units[u]["need"]
            for u, k in lost.items():
                if u not in redo:
                    miss_d[u] = min(units[u]["need"], miss_d.get(u, 0) + k)
            ist["action"] = "redo %d" % len(redo)
        todo =[(u, k) for u, k in sorted(miss_d.items()) if changed_nets is None or units[u]["net"] in changed_nets or u in redo]
        if not todo:
            break
        routes, still, mz, xt, xv, xo_t, xo_v = run_maze(routes, todo, conn=targets)
        own_t += [("maze", u) for u in xo_t]
        own_v += [("maze", u) for u in xo_v]
        for u, k in todo:
            miss_d.pop(u, None)
        for u, k in still:
            miss_d[u] = k
        changed_nets = {units[u]["net"] for u in set(xo_t) | set(xo_v)} | {units[u]["net"] for u in redo}
        mz_all.append(mz)
    # the rounds are not monotone (a round's maze copper of one net can cut another net's fill): keep the best
    # verified state
    routes, own_t, own_v, cf_, cs_, md_, rf_ = best[1]
    chosen_f[:] = cf_
    chosen_s[:] = cs_
    miss_d.clear()
    miss_d.update(md_)
    root_fill.clear()
    root_fill.update(rf_)
    out["integrity_best_round"] = best[2]
    # dangling maze tails: a maze track end that touches nothing of its net (no own track end or body, own via, pad,
    # or fill piece of the best state's verify) is KiCad's track_dangling; such leaves are taken out, repeatedly
    # (H02 1V0_SW: a later 1V0_REG maze track cut the fill back 0.36 mm from a maze track's end)
    n_dangle = 0
    if DANGLE_TRIM:
        pieces_b = best[4]
        while True:
            T_ = routes["tracks"]
            ends, segs_by = {}, {}
            for j, t in enumerate(T_):
                segs_by.setdefault((t["net"], t["layer"]), []).append(j)
                for p_ in (tuple(t["a"]), tuple(t["b"])):
                    ends[(t["net"], t["layer"], p_)] = ends.get((t["net"], t["layer"], p_), 0) + 1
            vxy = {}
            for v in routes["vias"]:
                s_ = spans[v["sid"]]
                for L in range(s_["top"], s_["bot"] + 1):
                    vxy.setdefault((v["net"], L), []).append((v["x"], v["y"], v["dia"] / 2.0))
            bad = set()
            for j, t in enumerate(T_):
                if own_t[j][0] != "maze":
                    continue
                n, L = t["net"], t["layer"]
                for p_ in (tuple(t["a"]), tuple(t["b"])):
                    if ends.get((n, L, p_), 0) > 1:
                        continue
                    P = Point(p_)
                    if any(math.hypot(x - p_[0], y - p_[1]) <= rv_ for (x, y, rv_) in vxy.get((n, L), [])):
                        continue
                    if any(j2 != j and LineString([T_[j2]["a"], T_[j2]["b"]]).distance(P) <= T_[j2]["width"] / 2.0 for j2 in segs_by.get((n, L), [])):
                        continue
                    if any(L in pads[i]["layers"] and pad_geo(i, L) is not None and pad_geo(i, L).distance(P) <= 1.0 for i in zpads.get(n, [])):
                        continue
                    if any(q.distance(P) <= 1.0 for q in pieces_b.get((n, L), [])):
                        continue
                    bad.add(j)
                    break
            if not bad:
                break
            keep = [j for j in range(len(T_)) if j not in bad]
            routes = {"stage": "planes", "tracks": [T_[j] for j in keep], "vias": routes["vias"], "open": [], "stats": {}}
            own_t = [own_t[j] for j in keep]
            n_dangle += len(bad)
    out["dangling_trimmed"] = n_dangle
    # thermal spokes (THERMAL records, FORMAT.md item 22): KiCad counts a same-net track leaving a pad through its
    # thermal gap as a spoke, and the human's fanout tracks are what keep most pads the bare fill feeds with too few
    # spokes from being starved (H18: 63 of our 70 starved pads have 1-3 human tracks there, the bare fill gives them
    # 1-3 spokes). A pad `pcbr check` reports starved_thermal gets a same-net stub along one of its spoke axes (pad
    # centre to the spoke box edge), spokes the bare fill holds first; a stub the checker reports is taken out again.
    th_by = {(t["pid"], t["zid"], t["layer"]): t for t in b.get("thermals", [])}
    sstat = {"starved_before": None, "starved_after": None, "stubs": 0, "no_room": 0, "dropped": 0}

    def starved_now(path):
        rep = path + ".check.txt"
        subprocess.run([pcbr, "check", os.path.join(wd, "board.pcbr"), path, "--report", rep], capture_output=True, text=True)
        res_, bad_ = [], set()
        for ln in open(rep, encoding="ascii", errors="replace"):
            t = ln.split()
            if len(t) >= 5 and t[0] == "VIOL" and t[1] == "starved_thermal" and t[2].startswith("PAD") and t[3].startswith("ZONE"):
                res_.append((int(t[2][3:]), int(t[3][4:]), int(t[4])))
            elif len(t) >= 3 and t[0] == "VIOL":
                for lab in t[2:4]:
                    m = re.match(r"^T(\d+)$", lab)
                    if m:
                        bad_.add(int(m.group(1)))
        return res_, bad_

    def clear_of_ours(L, g, w, clr, n):
        x0, y0, x1, y1 = g.bounds
        reach = w / 2.0 + clr + 2 * MM
        for t in routes["tracks"]:
            if t["layer"] != L or t["net"] == n:
                continue
            if min(t["a"][0], t["b"][0]) > x1 + reach or max(t["a"][0], t["b"][0]) < x0 - reach or \
               min(t["a"][1], t["b"][1]) > y1 + reach or max(t["a"][1], t["b"][1]) < y0 - reach:
                continue
            c2 = trule.get((nets[t["net"]]["cls"], L), (0, 0))[1]
            if g.distance(LineString([t["a"], t["b"]])) < w / 2.0 + t["width"] / 2.0 + max(clr, c2):
                return False
        for v in routes["vias"]:
            s_ = spans[v["sid"]]
            if v["net"] == n or not (s_["top"] <= L <= s_["bot"]):
                continue
            if abs(v["x"] - (x0 + x1) / 2.0) > reach + (x1 - x0) or abs(v["y"] - (y0 + y1) / 2.0) > reach + (y1 - y0):
                continue
            c2 = via_row(nets[v["net"]]["cls"], v["sid"], v["x"], v["y"], v["dia"] / 2.0)["clr"]
            if g.distance(Point(v["x"], v["y"])) < w / 2.0 + v["dia"] / 2.0 + max(clr, c2):
                return False
        return True

    if th_by and SPOKE_STUBS and os.path.exists(pcbr):
        tried = set()
        mine = set()   # indices of our spoke stubs in routes["tracks"]
        for rnd_ in range(4):
            pcbr_io.write_routes(out_routes, routes, b["hash"])
            st_list, bad_t = starved_now(out_routes)
            if sstat["starved_before"] is None:
                sstat["starved_before"] = len(st_list)
            sstat["starved_after"] = len(st_list)
            drop_ = sorted(mine & bad_t, reverse=True)
            for k in drop_:
                del routes["tracks"][k]
                del own_t[k]
                mine = {m - 1 if m > k else m for m in mine if m != k}
            sstat["dropped"] += len(drop_)
            if drop_:
                sstat["starved_after"] = None   # not re-counted after the drop: the final check below counts
                continue
            if rnd_ == 3:
                break
            added = 0
            for (pid_, zid_, L_) in st_list:
                t_ = th_by.get((pid_, zid_, L_))
                if t_ is None:
                    continue
                n = pads[pid_]["net"]
                w, clr, _, _, prof = trule.get((nets[n]["cls"], L_), (100000, 125000, 0, 0, -1))
                ok = False
                for k in sorted(range(len(t_["spokes"])), key=lambda k_: (not t_["spokes"][k_]["avail"], k_)):
                    if (pid_, L_, k) in tried:
                        continue
                    tried.add((pid_, L_, k))
                    s_ = t_["spokes"][k]
                    a_ = (int(round(s_["c"][0])), int(round(s_["c"][1])))
                    b_ = (int(round(s_["t"][0])), int(round(s_["t"][1])))
                    if a_ == b_ or not path_ok(L_, [a_, b_], n) or not clear_of_ours(L_, LineString([a_, b_]), w, clr, n):
                        continue
                    routes["tracks"].append({"net": n, "layer": L_, "pid": prof, "width": w, "flags": "F", "a": a_, "b": b_})
                    own_t.append(("spoke", pid_))
                    mine.add(len(routes["tracks"]) - 1)
                    added += 1
                    ok = True
                    break
                if not ok:
                    sstat["no_room"] += 1
            sstat["stubs"] += added
            if not added:
                break
        sstat["stubs_kept"] = len(mine)
    out["spoke_stubs"] = sstat
    # residual connections for S3 (coordinator 11-14): an unconnected zone-net pad outside the arrays whose root
    # plane copper outside the arrays is more than FAR away (or absent) is joined by the human with a power track;
    # S3 routes it to the nearest same-net pad that is joined to the root (`pcbr detail --only`)
    unc_best = best[3]
    abox_r = shapely.union_all([shapely.box(*a_["bbox"]) for a_ in arrays if not a_["module"]]) if any(not a_["module"] for a_ in arrays) else None
    resid = {}
    for i in sorted(unc_best):
        if ball[i] or in_array(pads[i]["x"], pads[i]["y"]):
            continue
        n = pads[i]["net"]
        P = Point(pads[i]["x"], pads[i]["y"])
        d = []
        for L in range(nl):
            if (n, L) in root_fill:
                g = root_fill[(n, L)] if abox_r is None else root_fill[(n, L)].difference(abox_r)
                if not g.is_empty:
                    d.append(g.distance(P))
        if d and min(d) <= FAR and not (RESID_D0 and FAR <= 0):
            continue
        resid.setdefault(n, []).append((i, min(d) if d else None))
    only_lines, res_out = [], []
    for n, lst in sorted(resid.items()):
        cand = [j for j in zpads.get(n, []) if not ball[j] and j not in unc_best]
        if not cand:
            res_out.append({"net": nets[n]["name"], "pads": ["%s.%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]) for i, _ in lst], "anchor": None})
            continue
        outside = [j for j in cand if not in_array(pads[j]["x"], pads[j]["y"])] or cand
        anchors = set()
        for i, _ in lst:
            anchors.add(min(outside, key=lambda j: math.hypot(pads[j]["x"] - pads[i]["x"], pads[j]["y"] - pads[i]["y"])))
        pl = sorted({i for i, _ in lst} | anchors)
        only_lines.append("ONLY %d %s" % (n, " ".join(str(j) for j in pl)))
        res_out.append({"net": nets[n]["name"], "pads": ["%s.%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]) for i, _ in lst],
                        "root_mm_outside_arrays": [None if dd is None else round(dd / MM, 1) for _, dd in lst],
                        "anchors": ["%s.%s" % (fps[pads[j]["fp"]]["ref"], pads[j]["num"]) for j in sorted(anchors)]})
    # a zone net with no root plane at all (no_root_net) is plain routing: S3 joins all its non-ball pads
    nr_by = {}
    for i in (no_root if RESID_NOROOT else []):
        nr_by.setdefault(pads[i]["net"], []).append(i)
    for n, lst in sorted(nr_by.items()):
        if len(lst) < 2 or all(in_array(pads[i]["x"], pads[i]["y"]) for i in lst):
            continue
        only_lines.append("ONLY %d %s" % (n, " ".join(str(j) for j in sorted(lst))))
        res_out.append({"net": nets[n]["name"], "pads": ["%s.%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]) for i in sorted(lst)],
                        "root_mm_outside_arrays": None, "anchors": [], "no_root_net": True})
    only_path = os.path.splitext(out_routes)[0] + ".only.txt"
    with open(only_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(s + "\n" for s in only_lines))
    out["residual"] = {"file": only_path, "nets": len(only_lines), "pads": sum(len(r["pads"]) for r in res_out if r.get("anchors") is not None),
                       "no_anchor_pads": sum(len(r["pads"]) for r in res_out if r.get("anchors") is None), "list": res_out}
    miss = sorted(miss_d.items())
    out["units_from_cut_pads"] = len(units) - n_units0
    out["integrity"] = integ
    pcbr_io.write_routes(out_routes, routes, b["hash"])
    _, _, vh = run_check(out_routes) if os.path.exists(pcbr) else (None, None, None)
    viol_hist.append(vh)
    mz = {k: sum(m.get(k, 0) for m in mz_all) for k in ("tried", "routed", "dropped", "too_far", "no_path", "via_retry")}
    mz["rounds"] = len(mz_all)
    if WA_MAZE and wa_on:
        mz["wall_dropped"] = sum(m.get("wall_dropped", 0) for m in mz_all)
        mz["wall_rerouted"] = sum(m.get("wall_rerouted", 0) for m in mz_all)
        mz["wall_walled"] = [w for m in mz_all for w in m.get("wall_walled", [])]
    mz["track_mm"] = round(sum(math.hypot(t["a"][0] - t["b"][0], t["a"][1] - t["b"][1]) for t, o in zip(routes["tracks"], own_t) if o[0] == "maze") / MM, 1)
    mz["via_objects"] = sum(1 for o in own_v if o[0] == "maze")
    mz["via_objects_outside_arrays"] = sum(1 for v, o in zip(routes["vias"], own_v) if o[0] == "maze" and not in_array(v["x"], v["y"]))
    out["maze"] = mz
    tm["maze_s"] = time.time() - T5

    # ---------- results ----------
    vias_out = sum(1 for v in routes["vias"] if not in_array(v["x"], v["y"]))
    out["ours"] = {
        "via_objects": len(routes["vias"]),
        "via_objects_outside_arrays": vias_out,
        "milp_via_objects_outside_arrays": vias_out - mz.get("via_objects_outside_arrays", 0),
        "sites": len(chosen_s),
        "stub_mm": round(sum(fac[u][fi]["len"] for (u, fi) in chosen_f) / MM, 1),
        "track_mm": round(sum(math.hypot(t["a"][0] - t["b"][0], t["a"][1] - t["b"][1]) for t in routes["tracks"]) / MM, 1),
        "misses": sum(k for _, k in miss),
        "miss_units_outside_arrays": sum(1 for (u, k) in miss if not all(in_array(pads[i]["x"], pads[i]["y"]) for i in units[u]["pads"])),
    }
    hz_a = out["human"]["zone_vias_outside_arrays"] if out["human"] else None
    hz_b = out["human"]["zone_vias_outside_arrays_not_ball"] if out["human"] else None
    out["ratio_vias_A"] = round(vias_out / max(1, hz_a), 3) if out["human"] else None
    out["ratio_vias_B"] = round(vias_out / max(1, hz_b), 3) if out["human"] else None
    out["K_R_used"] = {}
    for (K, R, src_) in unit_KR:
        k = "K%d_R%.2f_%s" % (K, R / MM, src_)
        out["K_R_used"][k] = out["K_R_used"].get(k, 0) + 1
    def root_dist(u):
        P = Point(pads[units[u]["pads"][0]]["x"], pads[units[u]["pads"][0]]["y"])
        n = units[u]["net"]
        return {"%s%d" % (role[L], L): round(root_fill[(n, L)].distance(P) / MM, 2) for L in range(nl) if (n, L) in root_fill}

    abox = shapely.union_all([shapely.box(*a_["bbox"]) for a_ in arrays if not a_["module"]]) if any(not a_["module"] for a_ in arrays) else None

    def root_dist_out(u):
        """root fill outside the array bboxes: none within reach = the unit needs the array's plane vias (M4)"""
        P = Point(pads[units[u]["pads"][0]]["x"], pads[units[u]["pads"][0]]["y"])
        n = units[u]["net"]
        d = []
        for L in range(nl):
            if (n, L) in root_fill:
                g = root_fill[(n, L)] if abox is None else root_fill[(n, L)].difference(abox)
                if not g.is_empty:
                    d.append(g.distance(P) / MM)
        return round(min(d), 2) if d else None

    out["miss_pads"] = [{"net": nets[units[u]["net"]]["name"], "fp": fps[pads[i]["fp"]]["ref"], "pad": pads[i]["num"],
                         "x": pads[i]["x"], "y": pads[i]["y"], "in_array_bbox": in_array(pads[i]["x"], pads[i]["y"]),
                         "pads": len(units[u]["pads"]), "facilities": len(fac[u]), "root_mm": root_dist(u),
                         "root_mm_outside_arrays": root_dist_out(u)}
                        for (u, k) in miss for i in units[u]["pads"][:1]]
    status = {}
    for i in range(len(pads)):
        if pads[i]["net"] in zone_net and pads[i]["attr"] != "npth":
            status[i] = "root" if in_root[i] else ("ball" if ball[i] else ("no_root_net" if i in set(no_root) else "?"))
    for (u, fi) in chosen_f:
        for i in units[u]["pads"]:
            status[i] = "milp_" + fac[u][fi]["kind"] + ("_" + str(fac[u][fi]["key"][0]) if fac[u][fi]["kind"] == "free" else "")
    for o in own_t + own_v:
        if o[0] == "maze":
            for i in units[o[1]]["pads"]:
                status[i] = "maze"
    for (u, k) in miss:
        for i in units[u]["pads"]:
            status[i] = "miss"
    out["pad_status"] = {"%s.%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]): v for i, v in status.items()}
    out["balls"] = sorted({"%s\t%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]) for i in range(len(pads)) if ball[i]})
    out["no_root_pads"] = ["%s\t%s" % (fps[pads[i]["fp"]]["ref"], pads[i]["num"]) for i in no_root]
    tm["total_s"] = time.time() - T0
    out["times_s"] = {k: round(v, 2) for k, v in tm.items()}
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    log(json.dumps({"board": out["board"], "units": out["units"], "need": out["need_total"], "ours": out["ours"],
                    "human_A": hz_a, "human_B": hz_b, "ratio_A": out["ratio_vias_A"], "ratio_B": out["ratio_vias_B"],
                    "check": viol_hist[-1], "milp_s": out["milp"]["solve_s"], "total_s": out["times_s"]["total_s"]}))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--out")
    ap.add_argument("--json")
    ap.add_argument("--pcbr")
    ap.add_argument("--judge-dir", help="judge side only: the human copper's counts from JD (human.routes, human_stats.json) "
                                        "to --json (default <wd>\\planes_human.json); no planning, no routes")
    a = ap.parse_args()
    wd = os.path.abspath(a.workdir)
    if a.judge_dir:
        plan(wd, None, a.json or os.path.join(wd, "planes_human.json"), judge_dir=os.path.abspath(a.judge_dir))
        return 0
    plan(wd, a.out or os.path.join(wd, "planes.routes"), a.json or os.path.join(wd, "planes.json"), pcbr=a.pcbr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
