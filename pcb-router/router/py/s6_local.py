"""S6 local engine, part 1: STITCH (rung H, PCBR_S6_STITCH=1; design\\H_H10_FINISH_FABLE.md §3, §4). Off: pipeline.py
never imports this file.

After an S6 sign-off (apply, KiCad's refill, DRC) every item of KiCad's unconnected list that has a legal join with
nothing moved gets one: a track on one role-S layer, one through via, or two through vias and a track on another
role-S layer. The join uses the board's own rules and the router's own padstack (board.pcbr): the net's routing
profile on that layer (TRACKRULE region 0, its pid_opt), the net's VIARULE padstack on the through span, never the
board minimum. It reads our own out.kicad_pcb and our own drc.json only (the leak rule); the original board is never
opened.

  KiCad python:  python s6_local.py --kicad-stitch <out.kicad_pcb> <drc.json> <board.pcbr> <routes> <out.json>
                                    [--deadline-s S]
                 (pipeline.stitch_loop starts it as the KiCad step "s6_stitch" through kicad_step.run)

Items: KiCad's unconnected list, every end located by its uuid (never by the description text, which is KiCad's
wording and language). Per net the island-aware clusters (pads, tracks and vias joined by KiCad's own connectivity,
every zone fill island its own node joined to the own-net copper it overlaps; island-only clusters dropped, as KiCad
does); a net whose list names a zone end gets its edges as the minimum spanning tree of those clusters (nearest
anchor pair), any other net KiCad's own pairs. Zone-island items first, then shortest first.

Legality, per item, in a window (the ends' box grown by clamp(0.3 x length, 1.5 mm, 4 mm)), on a grid of 25 um (a
multiple of 25 um when the window is large):
  - a track node is free when the track's centreline there keeps max(own clearance, the other item's) from every
    other-net pad, track, via and copper graphic, the hole clearance from every other-net or unplated hole, the
    copper-to-edge clearance from the board outline, and stays outside every no-track rule area; role-S layers only;
  - a via node is free when the VIARULE land keeps the clearance (and its hole the hole clearance) from other-net
    copper on every layer, its hole keeps the hole-to-hole distance from every hole (own net included), the land
    touches no own-net SMD pad (no via-in-pad), and it stays out of every no-via rule area and inside the outline;
  - other nets' pours give way (KiCad refills them around new copper), under one rule: no new split. A candidate
    whose knockout (the new copper grown by max(zone clearance, its own clearance), the via hole by the hole
    clearance) would cut an other-net fill island into more pieces that hold copper of that net (or that touch the
    test box's border), or take a piece from copper it held, after the zone's minimum-width opening, is refused;
    the search then tries again without the via site / track nodes that cut, at most NOSPLIT_TRIES times.
Search: fewest vias first (0, 1, 2), then shortest (8-neighbour grid, no corner cutting). Every track end lies inside
the copper it joins by at least half its width (pads, fill islands, via lands; an own track: within max(its half
width - ours, a quarter of its width) of its centreline); a via joins a fill island when its centre lies inside the
island by half the zone's minimum width, a track of its net when its centre lies on that track's copper. Every
segment found is checked again exactly against the same obstacles (segment against segment, disk and polygon
edges); a failure searches again with every track clearance grown by 0.75 grid steps, and a second failure refuses
the item ("geometry"). Stitches of one run do not interact: each one is an obstacle (and a knockout) for the later
ones. A net's VIARULE cap (vcap) counts the vias it already has in the routes file. Within a net, the run keeps a
union-find of the clusters its stitches joined (a stitch joins its two sides, and a new via also the clusters whose
fill island holds its centre by half the zone's minimum width, a same-net plane for instance): an edge whose two
clusters are joined already is recorded "joined" and gets nothing; otherwise each side is every cluster joined to
its end so far (so a later join can use a plane an earlier via reached).

Refusals: no-path (no join with at most two vias inside the window), via-rule (none with the VIARULE via, one with
the board's minimum via: recorded, never used), vcap, no-split, geometry, same-cluster (KiCad's two ends are one
island-aware cluster), touching (the two sides' contacts share a node), unlocated (an end KiCad names is not on the
board), wall-bound (the deadline came first), error (the edge's or its net's search raised; its text is recorded and
the run goes on with the next edge or net). The deadline counts from the step's start (the board load included) and
is checked in the per-net clusters and tree, in every search and in the no-split tests.

Output <out.json> (deterministic: no timing; the seconds go to <out>_t.json): the new tracks (net id, layer index,
profile, width, ends) and vias (net id, span 0, centre, padstack), one record per edge, the counts.

Test hook: with PCBR_TEST_S6L_SCENE=<scene.json> the scene is read from that file (test_s6_stitch.py's synthetic
boards) instead of out.kicad_pcb, and pcbnew is never imported; production never sets it.
"""
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))   # kquiet (as signoff.py)
for _p in (HARNESS, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import numpy as np  # noqa: E402  (KiCad 9.0.8's python on the PC has numpy 2.4.1; the box's KiCad python must have it)

GRID_NM = 25000            # the grid of every new track end and via centre (design §3 "Geometry written")
MAX_NODES = 160000         # nodes per layer of a window's grid; a larger window gets a coarser multiple of 25 um
WIN_MIN, WIN_MAX = 1.5e6, 4.0e6   # window margin clamp(0.3 x length, 1.5 mm, 4 mm) (design §3 "Search")
NOSPLIT_TRIES = 4          # searches after a candidate split another pour
NOSPLIT_H = 25000          # pixel of the no-split raster
NOSPLIT_BOX = 1.5e6        # the no-split test box: the knockout's box grown by this + the zone's minimum width
MAX_VIAS = 2
ORTH, DIAG = 1000, 1414    # step costs (length in thousandths of a grid step)
# VIP1 (--vip1, pipeline PCBR_S6_VIP1=1, 12-06): a via may stand inside a surface pad of its own net when the judge's own
# rule calls that pad type (i) (tools/vip_kind.py; a type (i) via-in-pad is a column, never a failure: RULES_FROZEN.md
# section 4, 2026-11-16) and, narrower than the judge, the pad is on a power net (vip_kind.power_name), meets letter E
# (exposed / tab pad) or H (heatsink), and is not a ball of an array package (VIP1_BGA_PADS copper pads or more, round):
# the user's 11-20 BGA rule stays the VIP=nofit grant. Not Z or P alone (12-06): Z marks every power pad inside a
# same-net pour, mostly small passive pads (7,176 pads on HT-35 with Z), where an open via wicks solder and a filled,
# capped via costs money on the real board (the user's 12-06 test for rule 1.5: real use or cost -> keep the rule). The via's land lies inside the pad by half its diameter (it overlaps
# that pad only), and a via site in a pad costs VIP1_PEN_MM of track, so a join with the via beside the pad wins when
# one exists. Off: no pad is marked and every mask is as before.
VIP1_LETTERS = frozenset("EH")
VIP1_BGA_PADS = 25
VIP1_PEN_MM = 2.0


def vip1_refs(pcb):
    """--vip1: the "REF-NUM" of every pad a VIP1 via may stand in (see VIP1_LETTERS), read from our own out.kicad_pcb
    with the judge's tools/kpcb_lite.py and tools/vip_kind.py (plain Python; the original board is never opened)"""
    tools = os.path.normpath(os.path.join(HERE, "..", "..", "tools"))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import kpcb_lite
    import vip_kind
    B = kpcb_lite.Board(pcb)
    kind = vip_kind.board_kinds(B, kpcb_lite.in_poly)
    out = set()
    for p in B.pads:
        if p.kind not in ("smd", "connect") or not vip_kind.power_name(p.netname):
            continue
        lay = next((L for L in p.layers if L in ("F.Cu", "B.Cu")), None)
        if lay is None or not (set(kind(p, lay)) & VIP1_LETTERS):
            continue
        cu = [q for q in p.fp["pads"] if any(L.endswith(".Cu") for L in q.layers)]
        if len(cu) >= VIP1_BGA_PADS and p.shape == "circle":
            continue
        out.add("%s-%s" % (p.fp["ref"], p.num))
    return out
INF = np.int64(1) << np.int64(60)
TEST_SCENE_ENV = "PCBR_TEST_S6L_SCENE"
OFFS = ((1, 0, ORTH), (-1, 0, ORTH), (0, 1, ORTH), (0, -1, ORTH),
        (1, 1, DIAG), (1, -1, DIAG), (-1, 1, DIAG), (-1, -1, DIAG))


# ------------------------------------------------------------------------------------------------ geometry (numpy)
def ring_edges(rings):
    """rings (lists of (x, y)) -> (E, 4) float array of edges ax ay bx by (every ring closed)"""
    out = []
    for r in rings:
        a = np.asarray(r, dtype=np.float64).reshape(-1, 2)
        if len(a) < 2:
            continue
        b = np.roll(a, -1, axis=0)
        out.append(np.hstack([a, b]))
    return np.vstack(out) if out else np.zeros((0, 4))


def edges_bbox(E):
    if not len(E):
        return None
    return (float(min(E[:, 0].min(), E[:, 2].min())), float(min(E[:, 1].min(), E[:, 3].min())),
            float(max(E[:, 0].max(), E[:, 2].max())), float(max(E[:, 1].max(), E[:, 3].max())))


def edges_near(E, box, g):
    """the edges whose box comes within g of box"""
    if not len(E):
        return E
    x0, y0, x1, y1 = box
    m = ((np.maximum(E[:, 0], E[:, 2]) >= x0 - g) & (np.minimum(E[:, 0], E[:, 2]) <= x1 + g)
         & (np.maximum(E[:, 1], E[:, 3]) >= y0 - g) & (np.minimum(E[:, 1], E[:, 3]) <= y1 + g))
    return E[m]


def inside_rows(xs, ys, E):
    """even-odd inside test of the grid xs x ys against the edges E -> bool (len(ys), len(xs))"""
    res = np.zeros((len(ys), len(xs)), dtype=bool)
    if not len(E):
        return res
    ay, by = E[:, 1], E[:, 3]
    lo, hi = np.minimum(ay, by), np.maximum(ay, by)
    for j, y in enumerate(ys):
        m = (lo <= y) & (hi > y) & (ay != by)
        if not m.any():
            continue
        e = E[m]
        t = (y - e[:, 1]) / (e[:, 3] - e[:, 1])
        cx = np.sort(e[:, 0] + t * (e[:, 2] - e[:, 0]))
        res[j] = (np.searchsorted(cx, xs, side="left") % 2) == 1
    return res


def inside_pts(px, py, E):
    """even-odd inside test of points (1-d arrays)"""
    px, py = np.asarray(px, dtype=np.float64), np.asarray(py, dtype=np.float64)
    if not len(E):
        return np.zeros(px.shape, dtype=bool)
    ax, ay, bx, by = E[:, 0][None], E[:, 1][None], E[:, 2][None], E[:, 3][None]
    lo, hi = np.minimum(ay, by), np.maximum(ay, by)
    m = (lo <= py[:, None]) & (hi > py[:, None]) & (ay != by)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (py[:, None] - ay) / (by - ay)
        cx = ax + t * (bx - ax)
    return ((m & (cx < px[:, None])).sum(1) % 2) == 1


def pt_edges_dist(px, py, E):
    """min distance of points (1-d arrays) to the edges E (inf without edges)"""
    px, py = np.asarray(px, dtype=np.float64).ravel(), np.asarray(py, dtype=np.float64).ravel()
    best = np.full(px.shape, np.inf)
    if not len(E) or not len(px):
        return best
    step = max(1, 2000000 // max(len(px), 1))
    for s in range(0, len(E), step):
        e = E[s:s + step]
        ax, ay, bx, by = e[:, 0][None], e[:, 1][None], e[:, 2][None], e[:, 3][None]
        dx, dy = bx - ax, by - ay
        l2 = np.maximum(dx * dx + dy * dy, 1e-9)
        t = np.clip(((px[:, None] - ax) * dx + (py[:, None] - ay) * dy) / l2, 0.0, 1.0)
        d = np.hypot(px[:, None] - ax - t * dx, py[:, None] - ay - t * dy).min(1)
        best = np.minimum(best, d)
    return best


def pt_seg_dist(px, py, ax, ay, bx, by):
    px, py = np.asarray(px, dtype=np.float64), np.asarray(py, dtype=np.float64)
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 0:
        return np.hypot(px - ax, py - ay)
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / l2, 0.0, 1.0)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def seg_edges_dist(p, q, E):
    """distance between segment pq and every edge of E (0 where they cross)"""
    if not len(E):
        return np.zeros(0)
    ax, ay, bx, by = E[:, 0], E[:, 1], E[:, 2], E[:, 3]
    d = np.minimum(np.minimum(pt_seg_dist(ax, ay, p[0], p[1], q[0], q[1]), pt_seg_dist(bx, by, p[0], p[1], q[0], q[1])),
                   np.minimum(_pt_on_edges(p, E), _pt_on_edges(q, E)))

    def orient(ux, uy, vx, vy, wx, wy):
        return np.sign((vx - ux) * (wy - uy) - (vy - uy) * (wx - ux))
    o1 = orient(p[0], p[1], q[0], q[1], ax, ay)
    o2 = orient(p[0], p[1], q[0], q[1], bx, by)
    o3 = orient(ax, ay, bx, by, p[0], p[1])
    o4 = orient(ax, ay, bx, by, q[0], q[1])
    cross = (o1 * o2 < 0) & (o3 * o4 < 0)
    d[cross] = 0.0
    return d


def _pt_on_edges(p, E):
    ax, ay, bx, by = E[:, 0], E[:, 1], E[:, 2], E[:, 3]
    dx, dy = bx - ax, by - ay
    l2 = np.maximum(dx * dx + dy * dy, 1e-9)
    t = np.clip(((p[0] - ax) * dx + (p[1] - ay) * dy) / l2, 0.0, 1.0)
    return np.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def seg_seg_dist(p, q, a, b):
    E = np.array([[a[0], a[1], b[0], b[1]]], dtype=np.float64)
    return float(seg_edges_dist(p, q, E)[0])


def capsule_edges(a, b, r, n=16):
    """a polygon (one ring) holding the capsule a-b of radius r (the circle's chords lie outside it)"""
    R = r / math.cos(math.pi / n)
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    pts = []
    for c, a0 in ((b, ang - math.pi / 2), (a, ang + math.pi / 2)):
        for k in range(n // 2 + 1):
            t = a0 + math.pi * k / (n // 2)
            pts.append((c[0] + R * math.cos(t), c[1] + R * math.sin(t)))
    return ring_edges([pts])


# ------------------------------------------------------------------------------------------------ grid
class Grid:
    """nodes x0 + i g, y0 + j g (multiples of g, g a multiple of GRID_NM) covering box"""

    def __init__(self, box, g):
        self.g = int(g)
        self.x0 = int(math.floor(box[0] / g)) * self.g
        self.y0 = int(math.floor(box[1] / g)) * self.g
        self.nx = int(math.ceil(box[2] / g)) - self.x0 // self.g + 1
        self.ny = int(math.ceil(box[3] / g)) - self.y0 // self.g + 1
        self.xs = self.x0 + self.g * np.arange(self.nx, dtype=np.float64)
        self.ys = self.y0 + self.g * np.arange(self.ny, dtype=np.float64)
        self.box = (self.x0, self.y0, self.x0 + (self.nx - 1) * self.g, self.y0 + (self.ny - 1) * self.g)

    def sub(self, box, grow):
        """index ranges (i0, i1, j0, j1) of the nodes inside box grown by `grow` (empty: i0 >= i1 or j0 >= j1)"""
        i0 = max(0, int(math.floor((box[0] - grow - self.x0) / self.g)))
        i1 = min(self.nx, int(math.ceil((box[2] + grow - self.x0) / self.g)) + 1)
        j0 = max(0, int(math.floor((box[1] - grow - self.y0) / self.g)))
        j1 = min(self.ny, int(math.ceil((box[3] + grow - self.y0) / self.g)) + 1)
        return i0, i1, j0, j1

    def xy(self, j, i):
        return (self.x0 + i * self.g, self.y0 + j * self.g)

    def node(self, x, y):
        """(j, i) of the node at (x, y) (a node position, as xy gives it)"""
        return (int(round((y - self.y0) / self.g)), int(round((x - self.x0) / self.g)))

    def zeros(self, dtype=bool):
        return np.zeros((self.ny, self.nx), dtype=dtype)


def grid_for(box):
    w, h = box[2] - box[0], box[3] - box[1]
    k = max(1, int(math.ceil(math.sqrt(max(w, 1) * max(h, 1) / (float(GRID_NM) ** 2 * MAX_NODES)))))
    return Grid(box, GRID_NM * k)


# shapes: ("seg", ax, ay, bx, by, hw) | ("disk", x, y, r) | ("poly", E, bbox)
def shape_bbox(s):
    if s[0] == "seg":
        return (min(s[1], s[3]) - s[5], min(s[2], s[4]) - s[5], max(s[1], s[3]) + s[5], max(s[2], s[4]) + s[5])
    if s[0] == "disk":
        return (s[1] - s[3], s[2] - s[3], s[1] + s[3], s[2] + s[3])
    return s[2]


def shape_dist_sub(grid, s, i0, i1, j0, j1):
    """distance of the nodes of the sub-rect to the shape's copper (0 inside)"""
    X, Y = np.meshgrid(grid.xs[i0:i1], grid.ys[j0:j1])
    if s[0] == "seg":
        return np.maximum(pt_seg_dist(X, Y, s[1], s[2], s[3], s[4]) - s[5], 0.0)
    if s[0] == "disk":
        return np.maximum(np.hypot(X - s[1], Y - s[2]) - s[3], 0.0)
    E = s[1]
    ins = inside_rows(grid.xs[i0:i1], grid.ys[j0:j1], E)
    sub_box = (grid.xs[i0], grid.ys[j0], grid.xs[i1 - 1], grid.ys[j1 - 1])
    d = pt_edges_dist(X.ravel(), Y.ravel(), edges_near(E, sub_box, 0)).reshape(X.shape) if len(E) else np.full(X.shape, np.inf)
    d[ins] = 0.0
    return d


def block(free, grid, s, req):
    """free &= the nodes farther than req from the shape's copper"""
    bb = shape_bbox(s)
    if bb is None:
        return
    i0, i1, j0, j1 = grid.sub(bb, req + grid.g)
    if i0 >= i1 or j0 >= j1:
        return
    if s[0] == "poly":
        E = edges_near(s[1], (grid.xs[i0], grid.ys[j0], grid.xs[i1 - 1], grid.ys[j1 - 1]), req + grid.g)
        X, Y = np.meshgrid(grid.xs[i0:i1], grid.ys[j0:j1])
        ins = inside_rows(grid.xs[i0:i1], grid.ys[j0:j1], s[1])
        d = pt_edges_dist(X.ravel(), Y.ravel(), E).reshape(X.shape)
        bad = ins | (d < req)
    else:
        bad = shape_dist_sub(grid, s, i0, i1, j0, j1) < req
    free[j0:j1, i0:i1] &= ~bad


def within(grid, s, e, mode):
    """mode "in": nodes inside the shape by at least e (eroded); mode "near": nodes within e of the shape's centre
    line / centre (seg, disk) -> bool mask of the whole grid"""
    out = grid.zeros()
    bb = shape_bbox(s)
    if bb is None:
        return out
    i0, i1, j0, j1 = grid.sub(bb, grid.g + (e if mode == "near" else 0.0))
    if i0 >= i1 or j0 >= j1:
        return out
    X, Y = np.meshgrid(grid.xs[i0:i1], grid.ys[j0:j1])
    if s[0] == "seg":
        ok = pt_seg_dist(X, Y, s[1], s[2], s[3], s[4]) <= (e if mode == "near" else s[5] - e)
    elif s[0] == "disk":
        ok = np.hypot(X - s[1], Y - s[2]) <= (e if mode == "near" else s[3] - e)
    else:
        ins = inside_rows(grid.xs[i0:i1], grid.ys[j0:j1], s[1])
        if e > 0 and ins.any():
            E = edges_near(s[1], (grid.xs[i0], grid.ys[j0], grid.xs[i1 - 1], grid.ys[j1 - 1]), e + grid.g)
            d = pt_edges_dist(X[ins], Y[ins], E)
            ins2 = np.zeros_like(ins)
            ins2[ins] = d >= e
            ins = ins2
        ok = ins
    out[j0:j1, i0:i1] = ok
    return out


# ------------------------------------------------------------------------------------------------ distance fields
def _moves(free):
    """per offset: (target slice, source slice, allowed mask) for an 8-neighbour step without corner cutting"""
    ny, nx = free.shape
    res = []
    for dx, dy, c in OFFS:
        tj = slice(max(dy, 0), ny + min(dy, 0))
        ti = slice(max(dx, 0), nx + min(dx, 0))
        sj = slice(max(-dy, 0), ny + min(-dy, 0))
        si = slice(max(-dx, 0), nx + min(-dx, 0))
        ok = free[tj, ti] & free[sj, si]
        if dx and dy:   # no corner cutting: both orthogonal neighbours free
            ok = ok & free[tj, si] & free[sj, ti]
        res.append(((tj, ti), (sj, si), ok, c, dx, dy))
    return res


class Deadline(Exception):
    """the run's deadline passed inside a search (run() records the edge and every later one wall-bound)"""


DEADLINE = [None]   # absolute time.time() of the run's deadline, or None


def check_deadline():
    """raise Deadline once the run's deadline has passed: every long part of the step's work calls it (the per-net
    clusters and tree, each search, the no-split tests), so the step ends near its deadline, not at its kill (review
    乙-1)"""
    if DEADLINE[0] is not None and time.time() > DEADLINE[0]:
        raise Deadline()


def field(free, init, moves=None):
    """multi-source shortest paths on the free nodes: init holds a source's start cost (INF elsewhere)"""
    d = np.where(free, init, INF).astype(np.int64)
    if not (d < INF).any():
        return d
    moves = moves or _moves(free)
    for it_ in range(8 * (free.shape[0] + free.shape[1]) + 16):
        if DEADLINE[0] is not None and it_ % 16 == 15 and time.time() > DEADLINE[0]:
            raise Deadline()
        changed = False
        for (t, s, ok, c, _dx, _dy) in moves:
            cand = d[s] + c
            m = ok & (cand < d[t])
            if m.any():
                dt = d[t]
                dt[m] = cand[m]
                changed = True
        if not changed:
            break
    return d


def descend(d, init, free, j, i):
    """the node path from a source to (j, i) along the field d (deterministic: OFFS order)"""
    ny, nx = d.shape
    path = [(j, i)]
    guard = 0
    while d[j, i] != init[j, i] or init[j, i] >= INF:
        guard += 1
        if guard > ny * nx:
            raise RuntimeError("descend: no way back")
        for dx, dy, c in OFFS:
            pj, pi = j - dy, i - dx   # predecessor at (pj, pi) stepped by (dx, dy) to (j, i)
            if not (0 <= pj < ny and 0 <= pi < nx) or not free[pj, pi]:
                continue
            if dx and dy and not (free[pj, i] and free[j, pi]):
                continue
            if d[pj, pi] < INF and d[pj, pi] + c == d[j, i]:
                j, i = pj, pi
                break
        else:
            raise RuntimeError("descend: stuck")
        path.append((j, i))
    path.reverse()
    return path


def path_segments(grid, nodes):
    """grid nodes -> straight octilinear segments [(p, q)] (collinear steps merged)"""
    if len(nodes) < 2:
        return []
    segs = []
    start = nodes[0]
    dirn = None
    prev = nodes[0]
    for n in nodes[1:]:
        dd = (n[0] - prev[0], n[1] - prev[1])
        if dirn is None:
            dirn = dd
        elif dd != dirn:
            segs.append((grid.xy(*start), grid.xy(*prev)))
            start, dirn = prev, dd
        prev = n
    segs.append((grid.xy(*start), grid.xy(*prev)))
    return [(p, q) for p, q in segs if p != q]


# ------------------------------------------------------------------------------------------------ rules (board.pcbr)
class Rules:
    """The router's own rules from board.pcbr: layers and roles, nets, the profile and TRACKRULE of a net's class on a
    layer (region 0), its VIARULE on the through span (region 0), the board's hole / edge rules."""

    def __init__(self, board):
        self.b = board
        self.layers = board["layers"]
        self.n = len(self.layers)
        self.kid2idx = {la["kicad_id"]: i for i, la in enumerate(self.layers)}
        self.role_s = [i for i, la in enumerate(self.layers) if la["role"] == "S"]
        self.nets = board["nets"]
        self.byname = {}
        for i, n in enumerate(self.nets):
            if i > 0:
                self.byname.setdefault(n["name"], i)
        R = board["rules"]
        self.HC = int(R.get("hole_clearance", 0))
        self.HH = int(R.get("hole_to_hole", 0))
        self.EC = int(R.get("copper_edge_clearance", 0))
        self.CMIN = int(R.get("min_clearance", 0))
        dmin = int(R.get("min_through_drill", 0))
        dmin = dmin if dmin >= 50000 else 150000
        self.min_via = (max(int(R.get("min_via_diameter", 0)), dmin + 2 * max(int(R.get("min_annular", 0)), 50000)), dmin)
        self.through = next((k for k, s in enumerate(board["spans"]) if s["top"] == 0 and s["bot"] == self.n - 1), 0)

    def track(self, nid, L):
        cls = self.nets[nid]["cls"]
        for r in self.b["trackrules"]:
            if r["cls"] == cls and r["rid"] == 0 and L in r["layers"] and r["pid_opt"] >= 0:
                pr = self.b["profiles"][r["pid_opt"]]
                return {"pid": r["pid_opt"], "w": int(pr["width"]), "clr": max(int(pr["clr"]), int(r["clr"])),
                        "hclr": max(int(r["hclr"]), self.HC), "eclr": max(int(r["eclr"]), self.EC)}
        return None

    def via(self, nid):
        cls = self.nets[nid]["cls"]
        for r in self.b["viarules"]:
            if r["cls"] == cls and r["sid"] == self.through and r["rid"] == 0:
                return {"D": int(r["dia"]), "d": int(r["drill"]), "clr": int(r["clr"]), "hclr": max(int(r["hclr"]), self.HC),
                        "h2h": max(int(r["h2h"]), self.HH), "eclr": max(int(r["eclr"]), self.EC)}
        return None

    def vcap(self, nid):
        return int(self.nets[nid]["vcap"])


# ------------------------------------------------------------------------------------------------ scene
class It:
    __slots__ = ("kind", "code", "layers", "bb", "clr", "hole", "smd", "uuid", "ref", "a", "b", "w", "x", "y", "r",
                 "zmin", "zclr", "zl", "ext", "new", "isl", "vip1")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def isl_keep(pn, z):
    """a zone's island removal (fix 2): None when KiCad removes every isolated fill piece (ALWAYS), else the smallest
    area (nm^2) of an isolated piece KiCad keeps, and reports as isolated copper (NEVER: 0; AREA: the zone's minimum
    island area). A failure of the API reads as 0 (kept: the stricter reading)."""
    try:
        mode = int(z.GetIslandRemovalMode())
        if mode == int(getattr(pn, "ISLAND_REMOVAL_MODE_ALWAYS", 0)):
            return None
        if mode == int(getattr(pn, "ISLAND_REMOVAL_MODE_AREA", 2)):
            return max(0, int(z.GetMinIslandArea()))
        return 0
    except Exception:  # noqa: BLE001
        return 0


class Scene:
    """Items of one board in board.pcbr layer indices (nm). Backends: KScene (pcbnew, production), JScene (a JSON file:
    the tests' synthetic boards)."""

    def finish(self):
        self.BB = np.array([it.bb for it in self.items], dtype=np.float64).reshape(-1, 4)
        self.CODE = np.array([it.code for it in self.items], dtype=np.int64)
        self.uid = {}
        self.zone_ids = {}
        for i, it in enumerate(self.items):
            if it.kind == "island":
                self.zone_ids.setdefault(it.uuid, []).append(i)
            elif it.uuid:
                self.uid.setdefault(it.uuid, i)
        self.ecache = {}

    def near(self, box, grow):
        x0, y0, x1, y1 = box
        B = self.BB
        if not len(B):
            return []
        m = (B[:, 2] >= x0 - grow) & (B[:, 0] <= x1 + grow) & (B[:, 3] >= y0 - grow) & (B[:, 1] <= y1 + grow)
        return np.nonzero(m)[0].tolist()

    def add(self, it):
        """a new item (an accepted stitch's track or via): an obstacle for the later stitches"""
        self.items.append(it)
        self.BB = np.vstack([self.BB, np.array([it.bb], dtype=np.float64)])
        self.CODE = np.append(self.CODE, it.code)

    def shape(self, i, L, box=None):
        it = self.items[i]
        if it.kind == "track":
            return ("seg", it.a[0], it.a[1], it.b[0], it.b[1], it.w / 2.0)
        if it.kind == "via":
            return ("disk", it.x, it.y, it.r)
        E = self.edges(i, L, box)
        return ("poly", E, edges_bbox(E) if len(E) else None)

    def anchors(self, i):
        it = self.items[i]
        if it.kind == "track":
            return [tuple(it.a), tuple(it.b)]
        if it.kind in ("island", "poly"):
            E = self.edges(i, it.layers[0], None)
            pts = E[:, :2]
            if len(pts) > 3000:
                pts = pts[:: len(pts) // 3000 + 1]
            return [tuple(p) for p in pts.tolist()]
        if it.kind == "via":
            return [(it.x, it.y)]
        return [((it.bb[0] + it.bb[2]) / 2.0, (it.bb[1] + it.bb[3]) / 2.0)] if it.x is None else [(it.x, it.y)]


class JScene(Scene):
    """the test hook's scene: {"outline": [rings], "items": [{kind, code, layers, clr, hole, smd, uuid, ref, a, b, w,
    x, y, r, zmin, zclr, rings: {layer: [rings]}}], "keepouts": [{rings, layers, tracks, vias}], "clusters": {code:
    [[item ids]]}, "names": {code: net name}}"""

    def __init__(self, path, rules):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        self.rules = rules
        self.names = {int(k): v for k, v in d["names"].items()}
        self.outline_E = ring_edges(d["outline"])
        self.keepouts = [{"E": ring_edges(k["rings"]), "layers": set(k["layers"]), "tracks": bool(k.get("tracks")),
                          "vias": bool(k.get("vias"))} for k in d.get("keepouts", [])]
        self.items, self.rings = [], []
        for x in d["items"]:
            kind = x["kind"]
            rings = {int(k): v for k, v in (x.get("rings") or {}).items()}
            if kind == "track":
                w = x["w"]
                bb = (min(x["a"][0], x["b"][0]) - w / 2, min(x["a"][1], x["b"][1]) - w / 2,
                      max(x["a"][0], x["b"][0]) + w / 2, max(x["a"][1], x["b"][1]) + w / 2)
            elif kind == "via":
                bb = (x["x"] - x["r"], x["y"] - x["r"], x["x"] + x["r"], x["y"] + x["r"])
            else:
                E = ring_edges([r for rs in rings.values() for r in rs])
                bb = edges_bbox(E) if len(E) else (x["x"], x["y"], x["x"], x["y"])
            if x.get("hole"):
                h = x["hole"]
                bb = (min(bb[0], h[0] - h[2]), min(bb[1], h[1] - h[2]), max(bb[2], h[0] + h[2]), max(bb[3], h[1] + h[2]))
            self.items.append(It(kind=kind, code=int(x["code"]), layers=list(x.get("layers") or []), bb=bb,
                                 clr=int(x.get("clr", rules.CMIN)), hole=tuple(x["hole"]) if x.get("hole") else None,
                                 smd=bool(x.get("smd")), uuid=x.get("uuid"), ref=x.get("ref", kind),
                                 a=tuple(x["a"]) if "a" in x else None, b=tuple(x["b"]) if "b" in x else None,
                                 w=x.get("w"), x=x.get("x"), y=x.get("y"), r=x.get("r"), zmin=x.get("zmin"),
                                 zclr=x.get("zclr"), zl=(x.get("layers") or [None])[0] if kind == "island" else None,
                                 isl=x.get("isl"), vip1=bool(x.get("vip1"))))
            self.rings.append(rings)
        self._clusters = {int(k): v for k, v in (d.get("clusters") or {}).items()}
        self.finish()

    def edges(self, i, L, box=None):
        k = (i, L)
        if k not in self.ecache:
            self.ecache[k] = ring_edges(self.rings[i].get(L, [])) if i < len(self.rings) else np.zeros((0, 4))
        return self.ecache[k]

    def clusters(self, code):
        cls = [list(m) for m in self._clusters.get(code, [])]
        return cls, 0

    def net_name(self, code):
        return self.names.get(code, str(code))


class KScene(Scene):
    """pcbnew: our own out.kicad_pcb after the sign-off's refill (never the original board)"""

    def __init__(self, path, rules):
        import kquiet  # noqa: F401  (must precede pcbnew)
        import pcbnew
        self.pn = pcbnew
        self.rules = rules
        b = pcbnew.LoadBoard(path)
        b.BuildConnectivity()
        self.b, self.con = b, b.GetConnectivity()
        ds = b.GetDesignSettings()
        self.ERR = max(1000, int(ds.m_MaxError))
        self.CMIN = max(int(ds.m_MinClearance), rules.CMIN)
        CU = [int(x) for x in b.GetEnabledLayers().CuStack()]
        self.k2i = {}
        for L in CU:
            if L not in rules.kid2idx:
                raise RuntimeError("layer %s of the board is not in board.pcbr" % b.GetLayerName(L))
            self.k2i[L] = rules.kid2idx[L]
        self.i2k = {v: k for k, v in self.k2i.items()}
        self.names = {}
        self.items, self.objs = [], []
        for p in b.GetPads():
            lay = [self.k2i[L] for L in CU if p.IsOnLayer(L) and p.FlashLayer(L)]
            ds_ = p.GetDrillSize()
            hole = (p.GetPosition().x, p.GetPosition().y, max(ds_.x, ds_.y) // 2) if (p.HasHole() and max(ds_.x, ds_.y) > 0) else None
            fp = p.GetParentFootprint()
            clr = max(p.GetOwnClearance(self.i2k[lay[0]]) if lay else self.CMIN, self.CMIN)
            bb = p.GetBoundingBox()
            self._add(p, It(kind="pad", code=p.GetNetCode(), layers=lay, bb=(bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()),
                            clr=clr, hole=hole, smd=p.GetAttribute() in (pcbnew.PAD_ATTRIB_SMD, pcbnew.PAD_ATTRIB_CONN),
                            uuid=p.m_Uuid.AsString(), ref="%s-%s" % (fp.GetReference() if fp else "?", p.GetNumber()),
                            x=p.GetPosition().x, y=p.GetPosition().y))
        for t in b.GetTracks():
            cl = t.GetClass()
            bb = t.GetBoundingBox()
            bbt = (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom())
            if cl == "PCB_VIA":
                lay = [self.k2i[L] for L in CU if t.IsOnLayer(L) and t.FlashLayer(L)]
                try:
                    r = t.GetWidth(t.TopLayer()) // 2
                except TypeError:
                    r = t.GetWidth() // 2
                self._add(t, It(kind="via", code=t.GetNetCode(), layers=lay, bb=bbt,
                                clr=max(t.GetOwnClearance(self.i2k[lay[0]]) if lay else self.CMIN, self.CMIN),
                                hole=(t.GetPosition().x, t.GetPosition().y, t.GetDrillValue() // 2), uuid=t.m_Uuid.AsString(),
                                ref="via", x=t.GetPosition().x, y=t.GetPosition().y, r=r))
            else:
                L = int(t.GetLayer())
                if L not in self.k2i:
                    continue
                kind = "poly" if cl == "PCB_ARC" else "track"
                s, e = t.GetStart(), t.GetEnd()
                self._add(t, It(kind=kind, code=t.GetNetCode(), layers=[self.k2i[L]], bb=bbt,
                                clr=max(t.GetOwnClearance(L), self.CMIN), uuid=t.m_Uuid.AsString(), ref=kind,
                                a=(s.x, s.y), b=(e.x, e.y), w=t.GetWidth()))
        # copper graphics (board and footprint level): obstacles, with their net when they have one
        graphics = list(b.GetDrawings())
        for fp in b.GetFootprints():
            graphics += list(fp.GraphicalItems())
        for g in graphics:
            try:
                L = int(g.GetLayer())
            except Exception:  # noqa: BLE001
                continue
            if L not in self.k2i:
                continue
            code = g.GetNetCode() if hasattr(g, "GetNetCode") else 0
            bb = g.GetBoundingBox()
            self._add(g, It(kind="poly", code=int(code), layers=[self.k2i[L]], bb=(bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()),
                            clr=self.CMIN, uuid=None, ref="graphic"))
        self.NONZONE = len(self.items)
        self.keepouts = []
        zones = list(b.Zones())
        for fp in b.GetFootprints():
            zones += list(fp.Zones())
        for z in zones:
            if z.GetIsRuleArea():
                lays = set(self.k2i[int(L)] for L in z.GetLayerSet().Seq() if int(L) in self.k2i)
                self.keepouts.append({"E": self._ps_edges(z.Outline()), "layers": lays, "tracks": bool(z.GetDoNotAllowTracks()),
                                      "vias": bool(z.GetDoNotAllowVias())})
                continue
            keep = isl_keep(pcbnew, z)
            for L in [int(x) for x in z.GetLayerSet().Seq()]:
                if L not in self.k2i:
                    continue
                f = z.GetFilledPolysList(L)
                for k in range(f.OutlineCount()):
                    u = f.UnitSet(k)
                    bb = u.BBox()
                    self._add(u, It(kind="island", code=z.GetNetCode(), layers=[self.k2i[L]],
                                    bb=(bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()),
                                    clr=max(z.GetOwnClearance(L), self.CMIN), uuid=z.m_Uuid.AsString(), ref="zone island",
                                    zmin=int(z.GetMinThickness()), zclr=max(z.GetOwnClearance(L), self.CMIN), zl=self.k2i[L],
                                    ext=(z, L, k), isl=keep))
        ol = pcbnew.SHAPE_POLY_SET()
        b.GetBoardPolygonOutlines(ol)
        self.outline_E = self._ps_edges(ol)
        self.finish()

    def _add(self, obj, it):
        self.items.append(it)
        self.objs.append(obj)

    def add(self, it):
        Scene.add(self, it)
        self.objs.append(None)

    def _ps_edges(self, ps):
        rings = []
        for i in range(ps.OutlineCount()):
            rings.append(self._chain(ps.Outline(i)))
            for h in range(ps.HoleCount(i)):
                rings.append(self._chain(ps.Hole(i, h)))
        return ring_edges(rings)

    @staticmethod
    def _chain(ch):
        return [(ch.CPoint(j).x, ch.CPoint(j).y) for j in range(ch.PointCount())]

    def net_name(self, code):
        if code not in self.names:
            n = self.b.FindNet(int(code))
            self.names[code] = n.GetNetname() if n is not None else str(code)
        return self.names[code]

    def _rect(self, x0, y0, x1, y1):
        pn = self.pn
        ch = pn.SHAPE_LINE_CHAIN()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            ch.Append(int(x), int(y))
        ch.SetClosed(True)
        ps = pn.SHAPE_POLY_SET()
        ps.AddOutline(ch)
        return ps

    def edges(self, i, L, box=None):
        it = self.items[i]
        if it.kind == "island":
            kb = None if box is None else tuple(int(v) for v in box)
            k = (i, kb)
            if k not in self.ecache:
                u = self.objs[i]
                if box is not None and not (it.bb[0] >= box[0] and it.bb[1] >= box[1] and it.bb[2] <= box[2] and it.bb[3] <= box[3]):
                    t = self.pn.SHAPE_POLY_SET(u)
                    t.BooleanIntersection(self._rect(*box))
                    u = t
                self.ecache[k] = self._ps_edges(u)
                if len(self.ecache) > 50000:
                    self.ecache.clear()
            return self.ecache[k]
        k = (i, L)
        if k not in self.ecache:
            o = self.objs[i]
            ps = self.pn.SHAPE_POLY_SET()
            if o is not None:
                o.TransformShapeToPolygon(ps, self.i2k[L], 0, self.ERR, self.pn.ERROR_OUTSIDE)
            self.ecache[k] = self._ps_edges(ps)
        return self.ecache[k]

    # ---- island-aware clusters (the closest-3 diagnosis's, results\ladder_1120\lad1120_closest3_diag.md "Ends")
    def _pcb_poly(self, j, L):
        o = self.objs[j]
        ps = self.pn.SHAPE_POLY_SET()
        o.TransformShapeToPolygon(ps, self.i2k[L], 0, self.ERR, self.pn.ERROR_OUTSIDE)
        return ps

    def _nonempty_and(self, a, bq):
        t = self.pn.SHAPE_POLY_SET(a)
        t.BooleanIntersection(bq)
        return t.OutlineCount() > 0 and t.Area() > 1e6

    def clusters(self, code):
        pn = self.pn
        idx = [i for i in np.nonzero(self.CODE[:len(self.objs)] == code)[0].tolist() if self.objs[i] is not None]
        par = {i: i for i in idx}

        def find(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        def join(a, c):
            ra, rc = find(a), find(c)
            if ra != rc:
                par[ra] = rc
        nz = [i for i in idx if i < self.NONZONE and self.items[i].kind in ("pad", "track", "via", "poly") and self.items[i].uuid]
        for n_, i in enumerate(nz):
            if n_ % 256 == 255:
                check_deadline()
            o = self.objs[i]
            if self.items[i].kind == "poly" and self.items[i].ref == "graphic":
                continue
            for q in list(self.con.GetConnectedPads(o)) + list(self.con.GetConnectedTracks(o)):
                j = self.uid.get(q.m_Uuid.AsString())
                if j is not None and j in par and j < self.NONZONE:
                    join(i, j)
        isl = [i for i in idx if self.items[i].kind == "island"]
        for i in isl:
            check_deadline()
            it = self.items[i]
            L = it.zl
            x0, y0, x1, y1 = it.bb
            fill = self.objs[i]
            fill.BuildBBoxCaches()
            for n_, j in enumerate(nz):
                if n_ % 64 == 63:
                    check_deadline()
                jt = self.items[j]
                if L not in jt.layers:
                    continue
                a0, b0, a1, b1 = jt.bb
                if a1 < x0 or a0 > x1 or b1 < y0 or b0 > y1:
                    continue
                if find(i) == find(j):
                    continue
                o = self.objs[j]
                pos = o.GetPosition() if jt.kind not in ("track", "poly") else o.GetStart()
                if fill.Contains(pn.VECTOR2I(pos.x, pos.y), 0, 0, True):
                    join(i, j)
                    continue
                if jt.kind in ("track", "poly"):
                    e = o.GetEnd()
                    if fill.Contains(pn.VECTOR2I(e.x, e.y), 0, 0, True):
                        join(i, j)
                        continue
                R = int(math.hypot(a1 - a0, b1 - b0) / 2) + 1000
                try:
                    if not fill.Collide(pn.VECTOR2I(int((a0 + a1) / 2), int((b0 + b1) / 2)), R):
                        continue
                except Exception:  # noqa: BLE001
                    pass
                if self._nonempty_and(self._pcb_poly(j, L), fill):
                    join(i, j)
            for j in isl:
                if j <= i or self.items[j].zl != L or self.items[j].uuid == it.uuid:
                    continue
                a0, b0, a1, b1 = self.items[j].bb
                if a1 < x0 or a0 > x1 or b1 < y0 or b0 > y1:
                    continue
                if find(i) != find(j) and self._nonempty_and(fill, self.objs[j]):
                    join(i, j)
        cl = {}
        for i in idx:
            cl.setdefault(find(i), []).append(i)
        real = [m for m in cl.values() if any(self.items[i].kind != "island" for i in m)]
        real.sort(key=lambda m: min(m))
        return real, sum(1 for m in cl.values() if not any(self.items[i].kind != "island" for i in m))


# ------------------------------------------------------------------------------------------------ the KiCad list
def drc_unconnected(drc_json):
    """KiCad's unconnected list -> [{"k": index, "ends": [{"uuid", "pos": (x_nm, y_nm)}]}]; the description text is
    never read (its wording is KiCad's and its language the run's)"""
    with open(drc_json, encoding="utf-8") as f:
        d = json.load(f)
    out = []
    for k, u in enumerate(d.get("unconnected_items") or []):
        ends = []
        for x in u.get("items") or []:
            p = x.get("pos") or {}
            ends.append({"uuid": x.get("uuid"), "pos": (float(p.get("x", 0.0)) * 1e6, float(p.get("y", 0.0)) * 1e6)})
        out.append({"k": k, "ends": ends})
    return out


def mst(scene, cls):
    """Prim's tree over clusters, nearest anchor pair: [(ci, cj, pa, pb)]"""
    k = len(cls)
    if k <= 1:
        return []
    A = [np.array([p for i in m for p in scene.anchors(i)], dtype=np.float64).reshape(-1, 2) for m in cls]

    def near(a, c):
        best = (float("inf"), 0, 0)
        if not len(a) or not len(c):
            return best
        step = max(1, 2000000 // max(len(c), 1))
        for s in range(0, len(a), step):
            dd = ((a[s:s + step, None, :] - c[None, :, :]) ** 2).sum(-1)
            j = int(np.argmin(dd))
            v = dd.flat[j]
            if v < best[0]:
                best = (v, s + j // dd.shape[1], j % dd.shape[1])
        return best
    used = [False] * k
    used[0] = True
    best = [None] * k
    for j in range(1, k):
        if j % 64 == 0:
            check_deadline()
        d, ia, ib = near(A[0], A[j])
        best[j] = (d, 0, ia, ib)
    res = []
    for _ in range(k - 1):
        check_deadline()
        j = min((x for x in range(k) if not used[x]), key=lambda x: (best[x][0], x))
        used[j] = True
        d, i, ia, ib = best[j]
        res.append((i, j, tuple(A[i][ia]) if len(A[i]) else (0.0, 0.0), tuple(A[j][ib]) if len(A[j]) else (0.0, 0.0)))
        for x in range(k):
            if not used[x]:
                d2, a2, b2 = near(A[j], A[x])
                if d2 < best[x][0]:
                    best[x] = (d2, j, a2, b2)
    return res


def _item_note(scene, code, x, why, err=None):
    """the record of a KiCad item that gets no edge: refused `why` (wall-bound, error)"""
    r = {"k": x["k"], "net": scene.net_name(code), "result": "refused", "why": why}
    if err:
        r["error"] = err
    return r


def edges_of(scene, items):
    """the joins to look for: one per KiCad item (KiCad's pair) or per tree edge (a net with a zone end). A net whose
    clusters or tree hit the run's deadline gets no edge, its items and every later net's are recorded wall-bound; a
    net whose clusters raise is recorded `error` (its items) and the next net goes on (review 乙-1, 乙-4)."""
    by_code, notes = {}, []
    for x in items:
        code = None
        zone = False
        for e in x["ends"]:
            u = e.get("uuid")
            if u in scene.uid:
                code = scene.items[scene.uid[u]].code if code is None else code
            elif u in scene.zone_ids:
                zone = True
                if code is None:
                    code = scene.items[scene.zone_ids[u][0]].code
        if code is None:
            notes.append({"k": x["k"], "result": "refused", "why": "unlocated"})
            continue
        g = by_code.setdefault(code, {"items": [], "zone": False})
        g["items"].append(x)
        g["zone"] = g["zone"] or zone
    edges = []
    net_check = {}
    codes = sorted(by_code)
    for n_code, code in enumerate(codes):
        g = by_code[code]
        try:
            check_deadline()
            cls, orphan = scene.clusters(code)
            tree = mst(scene, cls) if g["zone"] else None
        except Deadline:
            for c2 in codes[n_code:]:
                notes += [_item_note(scene, c2, x, "wall-bound") for x in by_code[c2]["items"]]
            break
        except Exception as e:  # noqa: BLE001  (乙-4: one net's geometry does not end the step)
            err = ("%s: %s" % (type(e).__name__, e))[:200]
            notes += [_item_note(scene, code, x, "error", err) for x in g["items"]]
            continue
        cl_of = {}
        for ci, m in enumerate(cls):
            for i in m:
                cl_of[i] = ci
        net_check[scene.net_name(code)] = {"kicad": len(g["items"]), "clusters": len(cls), "orphan_islands": orphan}
        if not g["zone"]:
            for x in g["items"]:
                e = x["ends"]
                ia, ib = scene.uid.get(e[0]["uuid"]), scene.uid.get(e[-1]["uuid"])
                ci, cj = cl_of.get(ia), cl_of.get(ib)
                edges.append({"ks": [x["k"]], "code": code, "how": "pair", "ci": ci, "cj": cj, "cls": cls,
                              "pa": e[0]["pos"], "pb": e[-1]["pos"], "zone": False})
        else:
            ks = [x["k"] for x in g["items"]]
            for n, (ci, cj, pa, pb) in enumerate(tree):
                edges.append({"ks": [ks[n]] if n < len(ks) else [], "code": code, "how": "mst", "ci": ci, "cj": cj,
                              "cls": cls, "pa": pa, "pb": pb, "zone": True})
    for e in edges:
        e["len"] = math.hypot(e["pa"][0] - e["pb"][0], e["pa"][1] - e["pb"][1])
    edges.sort(key=lambda e: (0 if e["zone"] else 1, round(e["len"]), e["code"], e["ks"][:1]))
    return edges, notes, net_check


# ------------------------------------------------------------------------------------------------ one join
class Job:
    """everything the search of one edge needs"""

    def __init__(self, ctx, edge):
        self.ctx, self.sc, self.R = ctx, ctx.scene, ctx.rules
        self.code = edge["code"]
        self.nid = self.R.byname.get(self.sc.net_name(self.code))
        # the two sides: every cluster already joined to ci's / cj's by this run's stitches (run's union-find)
        self.A = edge.get("A") or edge["cls"][edge["ci"]]
        self.B = edge.get("B") or edge["cls"][edge["cj"]]
        pa, pb = edge["pa"], edge["pb"]
        L = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
        M = min(max(0.3 * L, WIN_MIN), WIN_MAX)
        self.box = (min(pa[0], pb[0]) - M, min(pa[1], pb[1]) - M, max(pa[0], pb[0]) + M, max(pa[1], pb[1]) + M)
        self.grid = grid_for(self.box)
        self.tr = {L_: self.R.track(self.nid, L_) for L_ in self.R.role_s} if self.nid is not None else {}
        self.tr = {k: v for k, v in self.tr.items() if v}
        self.vr = self.R.via(self.nid) if self.nid is not None else None
        self.layers_s = sorted(self.tr)
        reach = 2.0e6
        self.sel = self.sc.near(self.grid.box, reach)
        self.isl_box = (self.grid.box[0] - 1.0e6, self.grid.box[1] - 1.0e6, self.grid.box[2] + 1.0e6, self.grid.box[3] + 1.0e6)

    def other(self, it):
        return it.code != self.code or it.code == 0

    # ---- free masks
    def outline_ok(self, req):
        g = self.grid
        E = self.sc.outline_E
        ins = inside_rows(g.xs, g.ys, E)
        X, Y = np.meshgrid(g.xs, g.ys)
        d = pt_edges_dist(X.ravel(), Y.ravel(), edges_near(E, g.box, req + g.g)).reshape(X.shape)
        return ins & (d >= req)

    def track_free(self, L, margin=0.0):
        g, t = self.grid, self.tr[L]
        hw = t["w"] / 2.0
        free = self.outline_ok(t["eclr"] + hw + margin)
        for i in self.sel:
            it = self.sc.items[i]
            if it.kind == "island" or not self.other(it):
                continue
            if L in it.layers:
                block(free, g, self.sc.shape(i, L), max(t["clr"], it.clr) + hw + margin)
            if it.hole:
                block(free, g, ("disk", it.hole[0], it.hole[1], it.hole[2]), t["hclr"] + hw + margin)
        for ko in self.sc.keepouts:
            if ko["tracks"] and L in ko["layers"]:
                block(free, g, ("poly", ko["E"], edges_bbox(ko["E"])), hw + margin)
        return free

    def via_free(self, pad=None):
        g = self.grid
        D, d, v = (pad if pad else (self.vr["D"], self.vr["d"])) + (self.vr,)
        free = self.outline_ok(v["eclr"] + D / 2.0)
        for i in self.sel:
            it = self.sc.items[i]
            if it.kind == "island":
                continue
            if self.other(it):
                for L in it.layers:
                    block(free, g, self.sc.shape(i, L), max(max(v["clr"], it.clr) + D / 2.0, v["hclr"] + d / 2.0))
                if it.hole:
                    block(free, g, ("disk", it.hole[0], it.hole[1], it.hole[2]), max(v["hclr"] + D / 2.0, v["h2h"] + d / 2.0))
            else:
                if it.hole:
                    block(free, g, ("disk", it.hole[0], it.hole[1], it.hole[2]), v["h2h"] + d / 2.0)
                if it.kind == "pad" and it.smd:
                    for L in it.layers:
                        s = self.sc.shape(i, L)
                        # VIP1: the nodes inside a marked pad by half the land stay as free as they were
                        keep = (free & within(g, s, D / 2.0, "in")) if it.vip1 else None
                        block(free, g, s, D / 2.0 + 1.0)   # no via-in-pad: the land touches no own SMD pad
                        if keep is not None:
                            free |= keep
        for ko in self.sc.keepouts:
            if ko["vias"]:
                block(free, g, ("poly", ko["E"], edges_bbox(ko["E"])), D / 2.0)
        return free

    # ---- contacts
    def track_contact(self, members, L):
        g, w = self.grid, self.tr[L]["w"]
        out = g.zeros()
        for i in members:
            it = self.sc.items[i]
            if L not in it.layers:
                continue
            x0, y0, x1, y1 = it.bb
            if x1 < g.box[0] or x0 > g.box[2] or y1 < g.box[1] or y0 > g.box[3]:
                continue
            if it.kind == "track":
                out |= within(g, self.sc.shape(i, L), max(it.w / 2.0 - w / 2.0, it.w / 4.0), "near")
            elif it.kind == "via":
                out |= within(g, ("disk", it.x, it.y, it.r), w / 2.0, "in")
            elif it.kind in ("pad", "island", "poly"):
                s = self.sc.shape(i, L, self.isl_box if it.kind == "island" else None)
                if s[2] is not None:
                    out |= within(g, s, w / 2.0, "in")
        return out

    def via_contact(self, members, L):
        g = self.grid
        out = g.zeros()
        for i in members:
            it = self.sc.items[i]
            if L not in it.layers:
                continue
            x0, y0, x1, y1 = it.bb
            if x1 < g.box[0] or x0 > g.box[2] or y1 < g.box[1] or y0 > g.box[3]:
                continue
            if it.kind == "island":
                s = self.sc.shape(i, L, self.isl_box)
                if s[2] is not None:
                    out |= within(g, s, max(float(it.zmin or 0) / 2.0, 1.0), "in")
            elif it.kind == "track":
                out |= within(g, self.sc.shape(i, L), it.w / 2.0, "near")
        return out

    def via_contact_vip(self, members, D):
        """VIP1: via sites whose land lies inside a marked pad of the side by half its diameter D (any layer)"""
        g = self.grid
        out = g.zeros()
        for i in members:
            it = self.sc.items[i]
            if it.kind != "pad" or not it.vip1:
                continue
            x0, y0, x1, y1 = it.bb
            if x1 < g.box[0] or x0 > g.box[2] or y1 < g.box[1] or y0 > g.box[3]:
                continue
            for L in it.layers:
                out |= within(g, self.sc.shape(i, L), D / 2.0, "in")
        return out

    # ---- the search: fewest vias, then shortest
    def search(self, maxv, margin=0.0, pad=None, blocked_v=None, blocked_t=None):
        check_deadline()
        g = self.grid
        S = self.layers_s
        F = {}
        for L in S:
            F[L] = self.track_free(L, margin)
            check_deadline()
        if blocked_t:
            for L, m in blocked_t.items():
                if L in F:
                    F[L] &= ~m
        TA = {L: self.track_contact(self.A, L) & F[L] for L in S}
        TB = {L: self.track_contact(self.B, L) & F[L] for L in S}
        moves = {L: _moves(F[L]) for L in S}
        best = None
        dA, dB, iA, iB = {}, {}, {}, {}
        for L in S:
            iA[L] = np.where(TA[L], 0, INF).astype(np.int64)
            iB[L] = np.where(TB[L], 0, INF).astype(np.int64)
            if TA[L].any():
                dA[L] = field(F[L], iA[L], moves[L])
            if TB[L].any():
                dB[L] = field(F[L], iB[L], moves[L])
            if L in dA and TB[L].any():
                c = np.where(TB[L], dA[L], INF)
                j, i = np.unravel_index(int(np.argmin(c)), c.shape)
                if c[j, i] < INF and (best is None or c[j, i] < best[0]):
                    best = (int(c[j, i]), L, j, i)
        if best is not None:
            _, L, j, i = best
            nodes = descend(dA[L], iA[L], F[L], j, i)
            return {"vias": [], "tracks": [(L, s) for s in path_segments(g, nodes)], "cost": best[0]}
        if maxv < 1 or self.vr is None:
            return None
        check_deadline()
        V = self.via_free(pad)
        if blocked_v is not None:
            V &= ~blocked_v
        if not V.any():
            return None
        VA = g.zeros()
        VB = g.zeros()
        for L in range(self.R.n):
            VA |= self.via_contact(self.A, L)
            VB |= self.via_contact(self.B, L)
        Dv = pad[0] if pad else self.vr["D"]
        VAp = self.via_contact_vip(self.A, Dv)   # VIP1 (all False unless a pad is marked)
        VBp = self.via_contact_vip(self.B, Dv)
        pen = int(round(VIP1_PEN_MM * 1e6 / g.g * ORTH))

        def cost(dd, VC, VCp):
            # a via site: in the side's via contact (cost 0, no track), or reached by a track of positive length (a
            # site at a track-contact node with no track would join by its own position, which is the via-contact rule);
            # VIP1: a site inside a marked pad of the side joins it at the in-pad penalty
            c = np.where(VC & V, 0, np.where(VCp & V, pen, INF)).astype(np.int64)
            lay = np.full(c.shape, -1, dtype=np.int64)
            for L in S:
                if L in dd:
                    x = np.where(V & F[L] & (dd[L] > 0), dd[L], INF)
                    m = x < c
                    c[m] = x[m]
                    lay[m] = L
            return c, lay
        cA, lA = cost(dA, VA, VAp)
        cB, lB = cost(dB, VB, VBp)
        inpad = VAp | VBp

        def vip(path):   # VIP1: which of the path's vias stand in a marked pad (recorded on the via, no key when off)
            if inpad.any():
                path["vip"] = [bool(inpad[g.node(x, y)]) for (x, y) in path["vias"]]
            return path
        ok = (cA < INF) & (cB < INF)
        if ok.any():
            tot = np.where(ok, cA + cB, INF)
            j, i = np.unravel_index(int(np.argmin(tot)), tot.shape)
            return vip({"vias": [g.xy(j, i)], "tracks": self._leg(dA, iA, F, lA, j, i, False) + self._leg(dB, iB, F, lB, j, i, True),
                        "cost": int(tot[j, i])})
        if maxv < 2:
            return None
        v = self.vr
        D, d = pad if pad else (v["D"], v["d"])
        sep = v["h2h"] + d
        cands = []
        for Lc in S:
            check_deadline()
            init = np.where(V & F[Lc] & (cA < INF), cA, INF).astype(np.int64)
            if not (init < INF).any():
                continue
            dc = field(F[Lc], init, moves[Lc])
            tot = np.where(V & F[Lc] & (cB < INF), dc + cB, INF)
            tot = np.where(tot < INF, tot, INF)
            for _ in range(64):
                j2, i2 = np.unravel_index(int(np.argmin(tot)), tot.shape)
                if tot[j2, i2] >= INF:
                    break
                nodes = descend(dc, init, F[Lc], j2, i2)
                j1, i1 = nodes[0]
                p1, p2 = g.xy(j1, i1), g.xy(j2, i2)
                if math.hypot(p1[0] - p2[0], p1[1] - p2[1]) >= sep:
                    cands.append((int(tot[j2, i2]), Lc, nodes))
                    break
                tot[j2, i2] = INF
        if not cands:
            return None
        cands.sort(key=lambda x: (x[0], x[1]))
        c0, Lc, nodes = cands[0]
        (j1, i1), (j2, i2) = nodes[0], nodes[-1]
        return vip({"vias": [g.xy(j1, i1), g.xy(j2, i2)],
                    "tracks": self._leg(dA, iA, F, lA, j1, i1, False) + [(Lc, s) for s in path_segments(g, nodes)]
                    + self._leg(dB, iB, F, lB, j2, i2, True), "cost": c0})

    def _leg(self, dd, ii, F, lay, j, i, rev):
        L = int(lay[j, i])
        if L < 0:
            return []
        nodes = descend(dd[L], ii[L], F[L], j, i)
        if rev:
            nodes = nodes[::-1]
        return [(L, s) for s in path_segments(self.grid, nodes)]

    # ---- the exact check of a path found on the grid
    def verify(self, path):
        sc = self.sc
        for L, (p, q) in path["tracks"]:
            t = self.tr[L]
            hw = t["w"] / 2.0
            bb = (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
            if not (inside_pts([p[0], q[0]], [p[1], q[1]], sc.outline_E).all()):
                return "outline"
            if len(sc.outline_E) and seg_edges_dist(p, q, edges_near(sc.outline_E, bb, t["eclr"] + hw + 1)).min(initial=np.inf) < t["eclr"] + hw:
                return "edge"
            for i in sc.near(bb, 3.0e6):
                it = sc.items[i]
                if it.kind == "island" or not self.other(it):
                    continue
                if L in it.layers:
                    req = max(t["clr"], it.clr) + hw
                    s = sc.shape(i, L)
                    if s[0] == "seg":
                        dist = seg_seg_dist(p, q, (s[1], s[2]), (s[3], s[4])) - s[5]
                    elif s[0] == "disk":
                        dist = float(pt_seg_dist(s[1], s[2], p[0], p[1], q[0], q[1])) - s[3]
                    else:
                        E = s[1]
                        if not len(E):
                            continue
                        if inside_pts([p[0], q[0]], [p[1], q[1]], E).any():
                            return "clearance"
                        dist = float(seg_edges_dist(p, q, edges_near(E, bb, req + 1)).min(initial=np.inf))
                    if dist < req:
                        return "clearance"
                if it.hole:
                    if float(pt_seg_dist(it.hole[0], it.hole[1], p[0], p[1], q[0], q[1])) - it.hole[2] < t["hclr"] + hw:
                        return "hole"
            for ko in sc.keepouts:
                if ko["tracks"] and L in ko["layers"] and len(ko["E"]):
                    if inside_pts([p[0], q[0]], [p[1], q[1]], ko["E"]).any() or seg_edges_dist(p, q, ko["E"]).min() < hw:
                        return "keepout"
        if len(path["vias"]) == 2:
            (x1, y1), (x2, y2) = path["vias"]
            if math.hypot(x1 - x2, y1 - y2) < self.vr["h2h"] + self.vr["d"]:
                return "hole"
        return None

    # ---- no new split of another net's pour
    def elements(self, path):
        out = []
        for L, (p, q) in path["tracks"]:
            out.append(("seg", L, p, q, self.tr[L]["w"] / 2.0, self.tr[L]["clr"]))
        for (x, y) in path["vias"]:
            out.append(("via", None, (x, y), None, self.vr["D"] / 2.0, self.vr["clr"], self.vr["d"] / 2.0))
        return out

    def split(self, path):
        """-> None, or (the element index that cuts, island item, why)"""
        els = self.elements(path)
        if not els:
            return None
        sc = self.sc
        allb = None
        for e in els:
            b = (min(e[2][0], (e[3] or e[2])[0]), min(e[2][1], (e[3] or e[2])[1]), max(e[2][0], (e[3] or e[2])[0]), max(e[2][1], (e[3] or e[2])[1]))
            allb = b if allb is None else (min(allb[0], b[0]), min(allb[1], b[1]), max(allb[2], b[2]), max(allb[3], b[3]))
        for i in sc.near(allb, 1.0e6):
            it = sc.items[i]
            if it.kind != "island" or it.code == self.code or it.code == 0:
                continue
            check_deadline()
            L = it.zl
            mine = [k for k, e in enumerate(els) if e[0] == "via" or e[1] == L]
            if not mine:
                continue
            r = split_test(self.ctx, i, [els[k] for k in mine])
            if r:
                which = None
                for k in mine:   # the element that cuts alone, if one does
                    check_deadline()
                    if split_test(self.ctx, i, [els[k]]):
                        which = k
                        break
                return (which, i, r)
        return None


def knock_radius(e, zclr, HC):
    if e[0] == "seg":
        return e[4] + max(zclr, e[5])
    return max(e[4] + max(zclr, e[5]), e[6] + HC)


def _disk_offsets(r):
    r = int(r)
    return [(dy, dx) for dy in range(-r, r + 1) for dx in range(-r, r + 1) if dx * dx + dy * dy <= r * r]


def _erode(m, r):
    if r <= 0:
        return m.copy()
    P = np.pad(m, r, mode="edge")
    out = np.ones_like(m)
    ny, nx = m.shape
    for dy, dx in _disk_offsets(r):
        out &= P[r + dy:r + dy + ny, r + dx:r + dx + nx]
    return out


def _dilate(m, r):
    if r <= 0:
        return m.copy()
    P = np.pad(m, r, mode="constant", constant_values=False)
    out = np.zeros_like(m)
    ny, nx = m.shape
    for dy, dx in _disk_offsets(r):
        out |= P[r + dy:r + dy + ny, r + dx:r + dx + nx]
    return out


def label4(m):
    """4-connected components of a bool image -> int labels (0 = background), count"""
    ny, nx = m.shape
    lab = np.zeros((ny, nx), dtype=np.int64)
    par = [0]

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    prev = []
    for j in range(ny):
        row = m[j]
        if not row.any():
            prev = []
            continue
        d = np.diff(np.concatenate(([0], row.view(np.int8), [0])))
        st, en = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
        cur = []
        for a, b in zip(st.tolist(), en.tolist()):
            par.append(len(par))
            lb = len(par) - 1
            for (pa, pb, pl) in prev:
                if pa < b and a < pb:
                    ra, rb = find(lb), find(pl)
                    if ra != rb:
                        par[max(ra, rb)] = min(ra, rb)
            lab[j, a:b] = lb
            cur.append((a, b, lb))
        prev = cur
    roots = {}
    for x in range(1, len(par)):
        rt = find(x)
        roots.setdefault(rt, len(roots) + 1)
    remap = np.zeros(len(par), dtype=np.int64)
    for x in range(1, len(par)):
        remap[x] = roots[find(x)]
    return remap[lab], len(roots)


def split_test(ctx, isl, els):
    """does the knockout of `els` (plus the earlier stitches' of other nets) split island item `isl`? -> why or None"""
    sc, R = ctx.scene, ctx.rules
    it = sc.items[isl]
    L = it.zl
    zclr = float(it.zclr or it.clr or 0)
    zmin = float(it.zmin or 0)
    kn = [(e, knock_radius(e, zclr, R.HC)) for e in els]
    for e in ctx.knocks:
        if e[0] != it.code and (e[1][0] == "via" or e[1][1] == L):
            kn.append((e[1], knock_radius(e[1], zclr, R.HC)))
    bb = None
    for e, r in kn[:len(els)]:
        q = e[3] or e[2]
        b = (min(e[2][0], q[0]) - r, min(e[2][1], q[1]) - r, max(e[2][0], q[0]) + r, max(e[2][1], q[1]) + r)
        bb = b if bb is None else (min(bb[0], b[0]), min(bb[1], b[1]), max(bb[2], b[2]), max(bb[3], b[3]))
    grow = NOSPLIT_BOX + zmin
    box = (bb[0] - grow, bb[1] - grow, bb[2] + grow, bb[3] + grow)
    g = Grid(box, NOSPLIT_H)
    E = sc.edges(isl, L, (box[0] - 1e6, box[1] - 1e6, box[2] + 1e6, box[3] + 1e6))
    if not len(E):
        return None
    I0 = inside_rows(g.xs, g.ys, E)
    if not I0.any():
        return None
    K = g.zeros()
    X, Y = np.meshgrid(g.xs, g.ys)
    for e, r in kn:
        if e[0] == "seg":
            K |= pt_seg_dist(X, Y, e[2][0], e[2][1], e[3][0], e[3][1]) < r
        else:
            K |= np.hypot(X - e[2][0], Y - e[2][1]) < r
    if not (I0 & K).any():
        return None
    I1 = I0 & ~K
    rp = max(1, int(round(zmin / 2.0 / NOSPLIT_H)))
    O0 = _dilate(_erode(I0, rp), rp) & I0
    O1 = _dilate(_erode(I1, rp), rp) & I1
    l0, n0 = label4(O0)
    l1, n1 = label4(O1)
    # anchors: the island net's own copper on L (pads, tracks, vias) in the box, and the box border
    anchors = []
    for j in sc.near(box, 0):
        jt = sc.items[j]
        if jt.code != it.code or jt.kind == "island" or (L not in jt.layers):
            continue
        s = sc.shape(j, L)
        if s[0] == "poly" and s[2] is None:
            continue
        m = shape_dist_sub(g, s, 0, g.nx, 0, g.ny) <= 1.5 * NOSPLIT_H
        if m.any():
            anchors.append(m)
    border = g.zeros()
    border[0, :] = border[-1, :] = True
    border[:, 0] = border[:, -1] = True
    anchors.append(border)
    live1 = set()
    for m in anchors:
        live1 |= set(np.unique(l1[m]).tolist()) - {0}
    for c in range(1, n0 + 1):
        C = l0 == c
        a_in = [m for m in anchors if (m & C).any()]
        if not a_in:
            continue
        after = set(np.unique(l1[C]).tolist()) - {0}
        live_after = after & live1
        held = set()
        for m in a_in:
            held |= set(np.unique(l1[m & C]).tolist()) - {0}
        if len(live_after & held) > 1:
            return "split"
        for m in a_in:
            if not (set(np.unique(l1[m & C]).tolist()) - {0}):
                return "lost"
        if it.isl is not None:
            # fix 2 (director 11-23): a piece of C that no copper of the net and no border of the test box holds after
            # the cut is isolated copper the stitch would make; KiCad keeps it (and reports it) when the zone keeps
            # islands (of at least it.isl nm^2)
            for o in sorted(after - live1):
                if it.isl <= 0 or int((l1 == o).sum()) * NOSPLIT_H * NOSPLIT_H >= it.isl:
                    return "isolated"
    return None


# ------------------------------------------------------------------------------------------------ the run
class Ctx:
    def __init__(self, scene, rules, via_count):
        self.scene, self.rules = scene, rules
        self.via_count = dict(via_count)
        self.knocks = []   # (net code, element) of the stitches accepted so far


def solve_edge(ctx, edge):
    """-> record, and the new copper ({"tracks", "vias"}) when stitched"""
    rec = {"ks": edge["ks"], "net": ctx.scene.net_name(edge["code"]), "how": edge["how"], "zone": edge["zone"],
           "len_um": int(round(edge["len"] / 1000.0))}
    if edge["ci"] is None or edge["cj"] is None:
        rec.update(result="refused", why="unlocated")
        return rec, None
    if edge["ci"] == edge["cj"]:
        rec.update(result="refused", why="same-cluster")
        return rec, None
    job = Job(ctx, edge)
    rec["nid"] = job.nid
    rec["grid_um"] = job.grid.g // 1000
    if job.nid is None or not job.layers_s:
        rec.update(result="refused", why="no-rule")
        return rec, None
    maxv = MAX_VIAS
    cap = ctx.rules.vcap(job.nid)
    if cap >= 0:
        maxv = max(0, min(MAX_VIAS, cap - ctx.via_count.get(job.nid, 0)))
    bv, bt = None, {}
    tries = 0
    split_seen = None
    path = None
    while True:
        path = job.search(maxv, blocked_v=bv, blocked_t=bt)
        if path is None:
            break
        bad = job.verify(path)
        if bad:
            p2 = job.search(maxv, margin=0.75 * job.grid.g, blocked_v=bv, blocked_t=bt)
            if p2 is None or job.verify(p2):
                rec.update(result="refused", why="geometry", detail=bad)
                return rec, None
            path = p2
        sp = job.split(path)
        if not sp:
            break
        split_seen = sp
        tries += 1
        if tries >= NOSPLIT_TRIES:
            path = None
            break
        which, isl, why = sp
        els = job.elements(path)
        g = job.grid
        cut = [els[which]] if which is not None else [e for e in els if e[0] == "via" or e[1] == ctx.scene.items[isl].zl]
        for e in cut:
            if e[0] == "via":
                bv = g.zeros() if bv is None else bv
                bv |= within(g, ("disk", e[2][0], e[2][1], 0.0), e[4] + g.g, "near")
            else:
                m = within(g, ("seg", e[2][0], e[2][1], e[3][0], e[3][1], 0.0), e[4] + g.g, "near")
                bt[e[1]] = m if e[1] not in bt else (bt[e[1]] | m)
    if path is None:
        if split_seen:
            rec.update(result="refused", why="no-split", tries=tries, cut=split_seen[2])
            return rec, None
        why = "no-path"
        if maxv < MAX_VIAS and job.vr is not None and job.search(MAX_VIAS) is not None:
            why = "vcap"
        elif job.vr is not None and maxv >= 1 and tuple(ctx.rules.min_via) != (job.vr["D"], job.vr["d"]) \
                and job.search(maxv, pad=tuple(ctx.rules.min_via)) is not None:
            why = "via-rule"
        rec.update(result="refused", why=why)
        return rec, None
    if not path["tracks"] and not path["vias"]:   # the two sides' contacts share a node: their copper overlaps already
        rec.update(result="refused", why="touching")
        return rec, None
    new = {"tracks": [], "vias": []}
    for L, (p, q) in path["tracks"]:
        t = job.tr[L]
        new["tracks"].append({"net": job.nid, "layer": L, "pid": t["pid"], "width": t["w"],
                              "a": [int(p[0]), int(p[1])], "b": [int(q[0]), int(q[1])]})
    for n_, (x, y) in enumerate(path["vias"]):
        new["vias"].append({"net": job.nid, "sid": ctx.rules.through, "x": int(x), "y": int(y), "dia": job.vr["D"],
                            "drill": job.vr["d"]})
        if path.get("vip") and path["vip"][n_]:   # VIP1: a via inside a marked pad
            new["vias"][-1]["vip1"] = True
    if path.get("vip") and any(path["vip"]):
        rec["vip1"] = sum(1 for x in path["vip"] if x)
    rec.update(result="stitched", vias=len(new["vias"]), tracks=len(new["tracks"]),
               track_um=int(round(sum(math.hypot(q[0] - p[0], q[1] - p[1]) for _, (p, q) in path["tracks"]) / 1000.0)),
               layers=sorted(set(ctx.rules.layers[L]["name"] for L, _ in path["tracks"])), tries=tries)
    # the stitch is an obstacle, a knockout and own copper for what follows
    for e in job.elements(path):
        ctx.knocks.append((job.code, e))
    for tk in new["tracks"]:
        w = tk["width"]
        a, b = tuple(tk["a"]), tuple(tk["b"])
        ctx.scene.add(It(kind="track", code=job.code, layers=[tk["layer"]], a=a, b=b, w=w,
                         bb=(min(a[0], b[0]) - w / 2, min(a[1], b[1]) - w / 2, max(a[0], b[0]) + w / 2, max(a[1], b[1]) + w / 2),
                         clr=job.tr[tk["layer"]]["clr"], uuid=None, ref="stitch", new=True))
    for v in new["vias"]:
        r = v["dia"] / 2.0
        ctx.scene.add(It(kind="via", code=job.code, layers=list(range(ctx.rules.n)), x=v["x"], y=v["y"], r=r,
                         bb=(v["x"] - r, v["y"] - r, v["x"] + r, v["y"] + r), clr=job.vr["clr"],
                         hole=(v["x"], v["y"], v["drill"] / 2.0), uuid=None, ref="stitch", new=True))
        ctx.via_count[job.nid] = ctx.via_count.get(job.nid, 0) + 1
    return rec, new


def _uf_find(par, x):
    while par[x] != x:
        par[x] = par[par[x]]
        x = par[x]
    return x


def _via_touched(scene, cls, new_vias):
    """clusters (indices into cls) with a fill island that holds one of the new vias' centres by half the zone's
    minimum width (the via-contact rule), on any layer: KiCad joins the via to them as well"""
    out = []
    for c, m in enumerate(cls):
        for i in m:
            it = scene.items[i]
            if it.kind != "island":
                continue
            hit = False
            for v in new_vias:
                x, y = float(v["x"]), float(v["y"])
                if not (it.bb[0] <= x <= it.bb[2] and it.bb[1] <= y <= it.bb[3]):
                    continue
                box = (x - 2.0e6, y - 2.0e6, x + 2.0e6, y + 2.0e6)
                E = scene.edges(i, it.zl, box)
                if len(E) and bool(inside_pts([x], [y], E)[0]) and \
                        float(pt_edges_dist(np.array([x]), np.array([y]), E)[0]) >= max(float(it.zmin or 0) / 2.0, 1.0):
                    hit = True
                    break
            if hit:
                out.append(c)
                break
    return out


def routes_via_count(routes_path):
    n = {}
    with open(routes_path, encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith("V "):
                t = line.split()
                n[int(t[1])] = n.get(int(t[1]), 0) + 1
    return n


def edge_key(scene, e):
    """SKIPREP (--skip): an edge's key across rounds: net name, how, and its two anchor points to the micron, in order.
    KiCad's item indices change from round to round; the anchors (KiCad's item positions, or the tree's nearest anchor
    pair) of an unchanged join do not"""
    a = (int(round(e["pa"][0] / 1000.0)), int(round(e["pa"][1] / 1000.0)))
    b = (int(round(e["pb"][0] / 1000.0)), int(round(e["pb"][1] / 1000.0)))
    a, b = min(a, b), max(a, b)
    return "%s|%s|%d,%d|%d,%d" % (scene.net_name(e["code"]), e["how"], a[0], a[1], b[0], b[1])


def run(pcb, drc_json, board_file, routes_path, deadline_s=None, t0=None, skip=None, vip1=False):
    """the step's work -> (result, timings). skip (SKIPREP, --skip <json list>): None as before; a set of edge keys:
    every record of an edge gets its key ("ek"), and an edge whose key is in the set is not searched (refused "skip").
    vip1 (--vip1): pads marked by vip1_refs (a test scene's own "vip1" flags) may hold a via (VIP1_LETTERS); off: none"""
    import pcbr_io
    t0 = t0 or time.time()
    # the deadline holds from the step's start: the board load counts in it, and the clusters, trees, searches and
    # no-split tests check it (review 乙-1; the load itself is one call and is not cut)
    DEADLINE[0] = None if deadline_s is None else t0 + deadline_s
    try:
        return _run(pcb, drc_json, board_file, routes_path, deadline_s, t0, pcbr_io, skip, vip1)
    finally:
        DEADLINE[0] = None


def _run(pcb, drc_json, board_file, routes_path, deadline_s, t0, pcbr_io, skip=None, vip1=False):
    rules = Rules(pcbr_io.read_board(board_file))
    scene_json = os.environ.get(TEST_SCENE_ENV)
    scene = JScene(scene_json, rules) if scene_json else KScene(pcb, rules)
    n_vip = None
    if vip1:
        refs = None if scene_json else vip1_refs(pcb)
        for it in scene.items:
            if refs is not None:
                it.vip1 = bool(it.kind == "pad" and it.smd and it.ref in refs)
            else:
                it.vip1 = bool(it.vip1 and it.kind == "pad" and it.smd)
        n_vip = sum(1 for it in scene.items if it.vip1)
    else:
        for it in scene.items:
            it.vip1 = False
    t_load = time.time() - t0
    items = drc_unconnected(drc_json)
    edges, notes, net_check = edges_of(scene, items)
    ctx = Ctx(scene, rules, routes_via_count(routes_path))
    recs, tracks, vias, times = list(notes), [], [], []
    wall_bound = any(r.get("why") == "wall-bound" for r in notes)
    uf = {}   # per net code: union-find over its clusters, joined by this run's stitches

    def ek(r, e2):   # SKIPREP: the edge's key on its record (only with --skip)
        if skip is not None:
            r["ek"] = edge_key(scene, e2)
        return r

    def cut(n):
        for e2 in edges[n:]:
            recs.append(ek({"ks": e2["ks"], "net": scene.net_name(e2["code"]), "how": e2["how"], "zone": e2["zone"],
                            "len_um": int(round(e2["len"] / 1000.0)), "result": "refused", "why": "wall-bound"}, e2))
    for n, e in enumerate(edges):
        if deadline_s is not None and time.time() - t0 > deadline_s:
            wall_bound = True
            cut(n)
            break
        if skip and edge_key(scene, e) in skip:   # SKIPREP: refused in an earlier round on copper that only grew since
            recs.append(ek({"ks": e["ks"], "net": scene.net_name(e["code"]), "how": e["how"], "zone": e["zone"],
                            "len_um": int(round(e["len"] / 1000.0)), "result": "refused", "why": "skip"}, e))
            continue
        par = uf.setdefault(e["code"], list(range(len(e["cls"]))))
        if e["ci"] is not None and e["cj"] is not None and e["ci"] != e["cj"]:
            ra, rb = _uf_find(par, e["ci"]), _uf_find(par, e["cj"])
            if ra == rb:   # an earlier stitch of this run joined them: nothing to add
                recs.append(ek({"ks": e["ks"], "net": scene.net_name(e["code"]), "how": e["how"], "zone": e["zone"],
                                "len_um": int(round(e["len"] / 1000.0)), "result": "joined"}, e))
                continue
            e = dict(e, A=[i for c, m in enumerate(e["cls"]) if _uf_find(par, c) == ra for i in m],
                     B=[i for c, m in enumerate(e["cls"]) if _uf_find(par, c) == rb for i in m])
        t1 = time.time()
        try:
            rec, new = solve_edge(ctx, e)
        except Deadline:   # inside a search: this edge and the rest are wall-bound, nothing of this edge written
            wall_bound = True
            cut(n)
            break
        except Exception as ex:  # noqa: BLE001  (review 乙-4: one edge's failure is that edge's record, the run goes on)
            rec, new = ({"ks": e["ks"], "net": scene.net_name(e["code"]), "how": e["how"], "zone": e["zone"],
                         "len_um": int(round(e["len"] / 1000.0)), "result": "refused", "why": "error",
                         "error": ("%s: %s" % (type(ex).__name__, ex))[:200]}, None)
        times.append(round(time.time() - t1, 3))
        recs.append(ek(rec, e))
        if new:
            par[_uf_find(par, e["ci"])] = _uf_find(par, e["cj"])
            try:
                touched = _via_touched(scene, e["cls"], new["vias"])
            except Exception:  # noqa: BLE001  (乙-4: no extra joins recorded; later edges of the net search again)
                touched = []
            for c in touched:   # a via in another cluster's island joins it too
                par[_uf_find(par, c)] = _uf_find(par, e["cj"])
            k = len(recs) - 1
            for x in new["tracks"]:
                tracks.append(dict(x, item=k))
            for x in new["vias"]:
                vias.append(dict(x, item=k))
    refused = {}
    for r in recs:
        if r["result"] == "refused":
            refused[r["why"]] = refused.get(r["why"], 0) + 1
    res = {"version": 1, "drc_items": len(items), "edges": len(edges), "stitched": sum(1 for r in recs if r["result"] == "stitched"),
           "tracks": tracks, "vias": vias, "items": recs, "refused": dict(sorted(refused.items())), "wall_bound": wall_bound,
           "net_check": net_check}
    if n_vip is not None:   # VIP1: the marked pads and the vias stood in them (keys only with --vip1)
        res["vip1_pads"] = n_vip
        res["vip1_vias"] = sum(1 for v in vias if v.get("vip1"))
    tim = {"load_s": round(t_load, 2), "edge_s": times, "total_s": round(time.time() - t0, 2)}
    return res, tim


def main(argv):
    if len(argv) >= 7 and argv[1] == "--kicad-stitch":
        t0 = time.time()
        dl = None
        if "--deadline-s" in argv:
            dl = float(argv[argv.index("--deadline-s") + 1])
        sk = None
        if "--skip" in argv:   # SKIPREP: a json list of edge keys
            with open(argv[argv.index("--skip") + 1], encoding="utf-8") as f:
                sk = set(json.load(f))
        res, tim = run(argv[2], argv[3], argv[4], argv[5], deadline_s=dl, t0=t0, skip=sk, vip1="--vip1" in argv)
        out = argv[6]
        with open(os.path.splitext(out)[0] + "_t.json", "w", encoding="utf-8") as f:
            json.dump(tim, f)
        tmp = out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, sort_keys=True)
        os.replace(tmp, out)
        print("RESULT s6_stitch edges=%d stitched=%d tracks=%d vias=%d wall_bound=%d s=%.1f" % (
            res["edges"], res["stitched"], len(res["tracks"]), len(res["vias"]), int(res["wall_bound"]), tim["total_s"]))
        return 0
    sys.stderr.write("usage: s6_local.py --kicad-stitch <out.kicad_pcb> <drc.json> <board.pcbr> <routes> <out.json> "
                     "[--deadline-s S] [--skip <keys.json>] [--vip1]\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
