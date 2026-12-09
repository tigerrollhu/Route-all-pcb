//! S2 global routing (ARCH §1.4, §1.5, §4.3): 3-D gcell grid over the routing layers, PathFinder
//! negotiated congestion with integrated layer assignment (a via edge between any two open layers of a
//! gcell, price lambda_v), tree growth per net (multi-source Dijkstra from the growing tree). Plane layers
//! are closed at first and opened one at a time at edge cost x3 while the grid still overflows after 30
//! iterations. Output: per-net guides (lattice layer x gcell sets) that S3 follows (cost factor outside the
//! guide, corridor growth on failure). Owner: C.
//!
//! The grid is aligned to the S3 lattice: a gcell is `gsz` x `gsz` lattice nodes. Capacity of a gcell
//! boundary on a layer, in reference tracks (2 pitches each): sum over the runs of free crossing nodes of
//! ceil(run / 2); a crossing node is free when it is inside the outline and no static item (any net)
//! comes within w_ref/2 + c_ref of it (with PCBR_S2_FIXEDCAP=1, no routed item with flag F either).
use crate::board::{layer_bit, LayerId, LayerSet, StaticKind};
use crate::check::Checker;
use crate::geom::{Pt, Shape};
use crate::lattice::Lattice;
use crate::routes::Routes;
use crate::StageOpts;
use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::time::Instant;

pub fn run(_chk: &mut Checker, _opts: &StageOpts) -> Result<Routes, String> {
    Err("global: S2 runs inside `pcbr detail` (boards above 300 pads); its guides are not a routes file".into())
}

/// One net for the global router.
#[derive(Clone, Debug)]
pub struct GNetIn {
    /// pin groups: lattice (ix, iy) and the layers the group can be reached on
    pub pins: Vec<(i64, i64, Vec<LayerId>)>,
    /// reference-track units per boundary crossing
    pub demand: u16,
    /// vias allowed
    pub vias: bool,
    /// plane net: every plane layer is open to it at factor 1, vias at PLANE_VIA x the price
    pub plane: bool,
}

/// Per-net guides on the gcell grid.
#[derive(Clone, Debug, Default)]
pub struct Guides {
    /// gcell side in lattice steps
    pub gsz: i64,
    pub gx: usize,
    pub gy: usize,
    /// per net: bitset over (lattice layer * ncells + cell) of the global route (tree nodes, pin cells)
    pub bits: Vec<Vec<u64>>,
    /// plane layers opened for routing
    pub opened: Vec<LayerId>,
    pub iterations: usize,
    pub overflow: usize,
    pub overflow0: usize,
    pub seconds: f64,
    pub wl_cells: usize,
    pub vias: usize,
    /// boundary crossings per lattice layer
    pub layer_wl: Vec<usize>,
    /// per cell (xy): the largest overflow (demand - capacity, tracks) of its four boundaries over the
    /// routing layers, at the end
    pub cell_over: Vec<f32>,
    /// per net: overflow summed over the boundaries its global route crosses
    pub net_over: Vec<f32>,
    /// the loop stopped on its wall budget with overflow left: the guides depend on the machine load (S3 sets
    /// STAT backstop 1; design\REVIEW_BACKSTOP.md step 2)
    pub timed_out: bool,
}

impl Guides {
    #[inline]
    pub fn ncells(&self) -> usize {
        self.gx * self.gy
    }
    /// The guide of `net` grown by r gcells in the plane (per layer), and its box in gcells.
    pub fn dilate(&self, net: usize, nl: usize, r: i64) -> (Vec<u64>, (i64, i64, i64, i64)) {
        let n = self.ncells();
        let src = &self.bits[net];
        let mut out = vec![0u64; (nl * n).div_ceil(64)];
        let mut bx = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
        for l in 0..nl {
            for c in 0..n {
                let i = l * n + c;
                if src[i >> 6] & (1u64 << (i & 63)) == 0 {
                    continue;
                }
                let (cx, cy) = ((c % self.gx) as i64, (c / self.gx) as i64);
                let (x0, y0) = ((cx - r).max(0), (cy - r).max(0));
                let (x1, y1) = ((cx + r).min(self.gx as i64 - 1), (cy + r).min(self.gy as i64 - 1));
                bx = (bx.0.min(x0), bx.1.min(y0), bx.2.max(x1), bx.3.max(y1));
                for y in y0..=y1 {
                    for x in x0..=x1 {
                        let k = l * n + y as usize * self.gx + x as usize;
                        out[k >> 6] |= 1u64 << (k & 63);
                    }
                }
            }
        }
        (out, bx)
    }
}

const PF0: f32 = 0.5;
const PF_MUL: f32 = 1.5;
const PF_MAX: f32 = 1.0e4;
const HF: f32 = 1.0;
/// iterations before the first plane layer is opened, and between openings
const OPEN_AT: usize = 30;
const OPEN_EVERY: usize = 8;
const TAIL_ITERS: usize = 12;
/// cost factor of a plane layer opened for routing (ARCH §4.3)
const PLANE_COST: f32 = 3.0;
/// cost factor against a layer's preferred direction (boards with >= 4 signal layers)
const DIR_COST: f32 = 1.1;
/// window margin around a net's pins (gcells) before the whole grid
const MARGIN: usize = 4;
/// via price factor of plane nets
const PLANE_VIA: f32 = 0.25;
/// share of a boundary's straight-track capacity that detailed routing can use
const CAP_DERATE: f32 = 0.6;
/// edge factor of a plane net on a signal layer
const PLANE_NET_SIG: f32 = 2.0;

struct Grid {
    gx: usize,
    gy: usize,
    /// signal layers come first in `layers`
    nsig: usize,
    /// routing layers (lattice layer ids); open flag and per-move factor
    layers: Vec<LayerId>,
    open: Vec<bool>,
    lcost: Vec<f32>,
    /// preferred direction per routing layer: 0 = horizontal, 1 = vertical, 2 = none
    pref: Vec<u8>,
    /// per routing layer and cell: capacity / demand / history of the east (x -> x+1) and south (y -> y+1) boundary
    cap: Vec<[f32; 2]>,
    dem: Vec<[f32; 2]>,
    hist: Vec<[f32; 2]>,
    via_cost: f32,
}

impl Grid {
    #[inline]
    fn n(&self) -> usize {
        self.gx * self.gy
    }
    #[inline]
    fn edge_cost(&self, li: usize, c: usize, d: usize, dem: f32, pf: f32, plane: bool) -> f32 {
        let i = li * self.n() + c;
        let over = (self.dem[i][d] + dem - self.cap[i][d]).max(0.0);
        let p = 1.0 + pf * over;
        let dir = if self.pref[li] == 2 || self.pref[li] as usize == d { 1.0 } else { DIR_COST };
        let lc = if plane {
            if li < self.nsig {
                PLANE_NET_SIG
            } else {
                1.0
            }
        } else {
            self.lcost[li]
        };
        (1.0 + self.hist[i][d]) * p * dir * lc
    }
    #[inline]
    fn usable(&self, li: usize, plane: bool) -> bool {
        self.open[li] || (plane && li >= self.nsig)
    }
    fn overflow(&self) -> usize {
        let mut o = 0.0f32;
        for i in 0..self.dem.len() {
            for d in 0..2 {
                o += (self.dem[i][d] - self.cap[i][d]).max(0.0);
            }
        }
        o.ceil() as usize
    }
}

/// Global route of one net: grid nodes (li * n + cell) and the boundaries it uses (li * n + cell, dir).
#[derive(Clone, Debug, Default)]
struct Tree {
    nodes: Vec<usize>,
    edges: Vec<(usize, usize)>,
    vias: usize,
}

struct Bufs {
    dist: Vec<f32>,
    par: Vec<u32>,
    stamp: Vec<u32>,
    tgt: Vec<u32>,
    intree: Vec<u32>,
    cur: u32,
    heap: BinaryHeap<(Reverse<u32>, u32)>,
}

impl Bufs {
    fn bump(&mut self) -> u32 {
        self.cur = self.cur.wrapping_add(1);
        if self.cur == 0 {
            self.stamp.iter_mut().for_each(|s| *s = 0);
            self.tgt.iter_mut().for_each(|s| *s = 0);
            self.intree.iter_mut().for_each(|s| *s = 0);
            self.cur = 1;
        }
        self.cur
    }
}

fn route_net(g: &Grid, net: &GNetIn, pf: f32, bf: &mut Bufs) -> Tree {
    let n = g.n();
    let nlr = g.layers.len();
    let groups: Vec<Vec<usize>> = net
        .pins
        .iter()
        .map(|(cx, cy, ls)| {
            let c = *cy as usize * g.gx + *cx as usize;
            ls.iter().filter_map(|l| g.layers.iter().position(|x| x == l)).filter(|&li| g.usable(li, net.plane)).map(|li| li * n + c).collect::<Vec<_>>()
        })
        .filter(|v: &Vec<usize>| !v.is_empty())
        .collect();
    let mut tree = Tree::default();
    if groups.len() < 2 {
        for gr in &groups {
            tree.nodes.extend_from_slice(gr);
        }
        return tree;
    }
    // tree membership (one stamp per net)
    let tree_id = bf.bump();
    let mut conn = vec![false; groups.len()];
    conn[0] = true;
    for &v in &groups[0] {
        if bf.intree[v] != tree_id {
            bf.intree[v] = tree_id;
            tree.nodes.push(v);
        }
    }
    let dem = net.demand as f32;
    let pl = net.plane;
    let vcost = if pl { g.via_cost * PLANE_VIA } else { g.via_cost };
    let (mut x0, mut y0, mut x1, mut y1) = (usize::MAX, usize::MAX, 0usize, 0usize);
    for (cx, cy, _) in &net.pins {
        x0 = x0.min(*cx as usize);
        y0 = y0.min(*cy as usize);
        x1 = x1.max(*cx as usize);
        y1 = y1.max(*cy as usize);
    }
    let mut full = false;
    while !conn.iter().all(|&c| c) {
        let (wx0, wy0, wx1, wy1) = if full { (0, 0, g.gx - 1, g.gy - 1) } else { (x0.saturating_sub(MARGIN), y0.saturating_sub(MARGIN), (x1 + MARGIN).min(g.gx - 1), (y1 + MARGIN).min(g.gy - 1)) };
        let cs = bf.bump();
        bf.heap.clear();
        for gi in 0..groups.len() {
            if !conn[gi] {
                for &v in &groups[gi] {
                    bf.tgt[v] = cs;
                }
            }
        }
        for &v in &tree.nodes {
            bf.stamp[v] = cs;
            bf.dist[v] = 0.0;
            bf.par[v] = u32::MAX;
            bf.heap.push((Reverse(0f32.to_bits()), v as u32));
        }
        let mut hit: Option<usize> = None;
        while let Some((Reverse(db), v)) = bf.heap.pop() {
            let v = v as usize;
            let d = f32::from_bits(db);
            if d > bf.dist[v] {
                continue;
            }
            if bf.tgt[v] == cs {
                hit = Some(v);
                break;
            }
            let li = v / n;
            let c = v % n;
            let (cx, cy) = (c % g.gx, c / g.gx);
            let mut moves: [(usize, f32); 4] = [(usize::MAX, 0.0); 4];
            if cx < wx1 {
                moves[0] = (v + 1, g.edge_cost(li, c, 0, dem, pf, pl));
            }
            if cx > wx0 {
                moves[1] = (v - 1, g.edge_cost(li, c - 1, 0, dem, pf, pl));
            }
            if cy < wy1 {
                moves[2] = (v + g.gx, g.edge_cost(li, c, 1, dem, pf, pl));
            }
            if cy > wy0 {
                moves[3] = (v - g.gx, g.edge_cost(li, c - g.gx, 1, dem, pf, pl));
            }
            for (u, w) in moves {
                if u == usize::MAX {
                    continue;
                }
                let nd = d + w;
                if bf.stamp[u] != cs || nd < bf.dist[u] {
                    bf.stamp[u] = cs;
                    bf.dist[u] = nd;
                    bf.par[u] = v as u32;
                    bf.heap.push((Reverse(nd.to_bits()), u as u32));
                }
            }
            if net.vias {
                for lj in 0..nlr {
                    if lj == li || !g.usable(lj, pl) {
                        continue;
                    }
                    let u = lj * n + c;
                    let nd = d + vcost;
                    if bf.stamp[u] != cs || nd < bf.dist[u] {
                        bf.stamp[u] = cs;
                        bf.dist[u] = nd;
                        bf.par[u] = v as u32;
                        bf.heap.push((Reverse(nd.to_bits()), u as u32));
                    }
                }
            }
        }
        let Some(end) = hit else {
            if full {
                // no path at all (e.g. layers closed): S3 routes the rest unguided
                break;
            }
            full = true;
            continue;
        };
        // walk back to the tree
        let mut v = end;
        loop {
            if bf.intree[v] != tree_id {
                bf.intree[v] = tree_id;
                tree.nodes.push(v);
            }
            let p = bf.par[v];
            if p == u32::MAX {
                break;
            }
            let p = p as usize;
            if p / n == v / n {
                let (a, b) = if p < v { (p, v) } else { (v, p) };
                let d = if b - a == 1 { 0 } else { 1 };
                tree.edges.push((a, d));
            } else {
                tree.vias += 1;
            }
            v = p;
        }
        // every group the tree now touches is connected; its other layers join the tree
        for gi in 0..groups.len() {
            if !conn[gi] && groups[gi].iter().any(|&u| bf.intree[u] == tree_id) {
                conn[gi] = true;
                for &u in &groups[gi] {
                    if bf.intree[u] != tree_id {
                        bf.intree[u] = tree_id;
                        tree.nodes.push(u);
                    }
                }
            }
        }
    }
    tree.edges.sort_unstable();
    tree.edges.dedup();
    tree
}

/// Mark the lattice nodes within `reach` of a static shape (capsules and circles exactly in floats,
/// polygons by their box).
fn mark_static(blocked: &mut [bool], lat: &Lattice, shape: &Shape, reach: i64) {
    let bb = shape.bbox().inflate(reach);
    let ix0 = lat.floor_ix(bb.x0).max(0);
    let iy0 = lat.floor_iy(bb.y0).max(0);
    let ix1 = (lat.floor_ix(bb.x1) + 1).min(lat.nx as i64 - 1);
    let iy1 = (lat.floor_iy(bb.y1) + 1).min(lat.ny as i64 - 1);
    if ix0 > ix1 || iy0 > iy1 {
        return;
    }
    let seg = match shape {
        Shape::Circle { c, r } => Some((*c, *c, *r)),
        Shape::Capsule { a, b, r } => Some((*a, *b, *r)),
        _ => None,
    };
    for iy in iy0..=iy1 {
        for ix in ix0..=ix1 {
            if let Some((a, b, r)) = seg {
                let q = lat.pos(ix as u32, iy as u32);
                if seg_dist(q, a, b) > (r + reach) as f64 {
                    continue;
                }
            }
            blocked[iy as usize * lat.nx as usize + ix as usize] = true;
        }
    }
}

fn seg_dist(q: Pt, a: Pt, b: Pt) -> f64 {
    let (ax, ay, bx, by, qx, qy) = (a.x as f64, a.y as f64, b.x as f64, b.y as f64, q.x as f64, q.y as f64);
    let (dx, dy) = (bx - ax, by - ay);
    let l2 = dx * dx + dy * dy;
    let t = if l2 > 0.0 { (((qx - ax) * dx + (qy - ay) * dy) / l2).clamp(0.0, 1.0) } else { 0.0 };
    let (px, py) = (ax + t * dx - qx, ay + t * dy - qy);
    (px * px + py * py).sqrt()
}

/// Global routing of `nets` on the lattice's gcell grid. `sig`: signal layers; `planes`: plane layers
/// that may be opened (in this order). `ref_w`, `ref_c`: reference track width and clearance (nm).
#[allow(clippy::too_many_arguments)]
pub fn plan(chk: &Checker, lat: &Lattice, nets: &[GNetIn], sig: &[LayerId], planes: &[LayerId], ref_w: i64, ref_c: i64, lambda_v_nm: f64, deadline_s: f64) -> Guides {
    let t0 = Instant::now();
    let b = &chk.board;
    let p = lat.pitch;
    let gside = (8 * (ref_w + ref_c)).clamp(500_000, 2_000_000);
    let gsz = (gside / p).max(4);
    let gx = ((lat.nx as i64 + gsz - 1) / gsz).max(1) as usize;
    let gy = ((lat.ny as i64 + gsz - 1) / gsz).max(1) as usize;
    let n = gx * gy;
    let layers: Vec<LayerId> = sig.iter().chain(planes.iter()).copied().collect();
    let nlr = layers.len();
    let nx = lat.nx as usize;
    let ny = lat.ny as usize;
    let gs = gsz as usize;
    let nxy = lat.nxy() as usize;
    // inside the outline, for the crossing nodes
    let mut inside = vec![false; nxy];
    for cy in 0..gy {
        for cx in 0..gx {
            for k in 0..gs {
                let (ix, iy) = ((cx + 1) * gs, cy * gs + k);
                if cx + 1 < gx && ix < nx && iy < ny {
                    inside[iy * nx + ix] = b.inside_outline(lat.pos(ix as u32, iy as u32));
                }
                let (ix, iy) = (cx * gs + k, (cy + 1) * gs);
                if cy + 1 < gy && ix < nx && iy < ny {
                    inside[iy * nx + ix] = b.inside_outline(lat.pos(ix as u32, iy as u32));
                }
            }
        }
    }
    let reach = ref_w / 2 + ref_c;
    // usable share of the straight-track capacity (turns, pin escapes and vias take the rest)
    let derate: f32 = std::env::var("PCBR_S2CAP").ok().and_then(|s| s.parse().ok()).unwrap_or(CAP_DERATE);
    let mut cap = vec![[0f32; 2]; nlr * n];
    let mut blocked = vec![false; nxy];
    // S2F (design\TUNE_ROOM_DECISION.md M6-3; PCBR_S2_FIXEDCAP=1, default off): routed copper with flag F (fixed
    // pre-routes: escapes, frozen group members) takes capacity as the statics do. Off: the statics only.
    let fixed: Vec<(LayerSet, Shape)> = if std::env::var("PCBR_S2_FIXEDCAP").map(|s| s.trim() == "1").unwrap_or(false) {
        chk.routed.iter().filter(|(_, it)| it.flags.contains('F')).map(|(_, it)| (it.layers(), it.shape())).collect()
    } else {
        Vec::new()
    };
    for (li, &l) in layers.iter().enumerate() {
        blocked.iter_mut().for_each(|v| *v = false);
        for s in &b.statics {
            if s.layers & layer_bit(l) == 0 {
                continue;
            }
            if let StaticKind::Keepout { no_tracks: false, .. } = s.kind {
                continue;
            }
            mark_static(&mut blocked, lat, &s.shape, reach);
        }
        for (ls, shape) in &fixed {
            if ls & layer_bit(l) != 0 {
                mark_static(&mut blocked, lat, shape, reach);
            }
        }
        for cy in 0..gy {
            for cx in 0..gx {
                let c = cy * gx + cx;
                for d in 0..2 {
                    if (d == 0 && cx + 1 >= gx) || (d == 1 && cy + 1 >= gy) {
                        continue;
                    }
                    let mut tracks = 0usize;
                    let mut run = 0usize;
                    for k in 0..gs {
                        let (ix, iy) = if d == 0 { ((cx + 1) * gs, cy * gs + k) } else { (cx * gs + k, (cy + 1) * gs) };
                        if ix < nx && iy < ny && inside[iy * nx + ix] && !blocked[iy * nx + ix] {
                            run += 1;
                        } else {
                            tracks += run.div_ceil(2);
                            run = 0;
                        }
                    }
                    tracks += run.div_ceil(2);
                    cap[li * n + c][d] = tracks as f32 * derate;
                }
            }
        }
    }
    if std::env::var_os("PCBR_S2DEBUG").is_some() {
        let tot: Vec<i64> = (0..nlr).map(|li| (0..n).map(|c| (cap[li * n + c][0] + cap[li * n + c][1]) as i64).sum()).collect();
        eprintln!("S2 grid {}x{} gsz {} layers {:?} capacity per layer {:?}", gx, gy, gsz, layers, tot);
    }
    // preferred directions alternate over the layers when there are >= 4 signal layers
    let pref: Vec<u8> = (0..nlr).map(|li| if sig.len() >= 4 { (li % 2) as u8 } else { 2 }).collect();
    // PCBR_OPEN_PLANES (experiment): every plane layer open from the start
    let open_all = std::env::var_os("PCBR_OPEN_PLANES").is_some() && !planes.is_empty();
    let open: Vec<bool> = (0..nlr).map(|li| li < sig.len() || open_all).collect();
    let lcost: Vec<f32> = (0..nlr).map(|li| if li < sig.len() { 1.0 } else { PLANE_COST }).collect();
    let via_cost = (lambda_v_nm / (gsz * p) as f64) as f32;
    let mut g = Grid { gx, gy, nsig: sig.len(), layers, open, lcost, pref, cap, dem: vec![[0.0; 2]; nlr * n], hist: vec![[0.0; 2]; nlr * n], via_cost };
    let gnets: Vec<GNetIn> = nets
        .iter()
        .map(|nt| GNetIn { pins: nt.pins.iter().map(|(ix, iy, ls)| ((*ix / gsz).clamp(0, gx as i64 - 1), (*iy / gsz).clamp(0, gy as i64 - 1), ls.clone())).collect(), demand: nt.demand, vias: nt.vias, plane: nt.plane })
        .collect();
    let hp = |nt: &GNetIn| {
        let (mut x0, mut y0, mut x1, mut y1) = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
        for (x, y, _) in &nt.pins {
            x0 = x0.min(*x);
            y0 = y0.min(*y);
            x1 = x1.max(*x);
            y1 = y1.max(*y);
        }
        (x1 - x0) + (y1 - y0)
    };
    let mut order: Vec<usize> = (0..gnets.len()).collect();
    order.sort_by_key(|&i| (hp(&gnets[i]), i));
    let nn = nlr * n;
    let mut bf = Bufs { dist: vec![0.0; nn], par: vec![u32::MAX; nn], stamp: vec![0; nn], tgt: vec![0; nn], intree: vec![0; nn], cur: 0, heap: BinaryHeap::new() };
    let mut trees: Vec<Tree> = vec![Tree::default(); gnets.len()];
    fn add(g: &mut Grid, t: &Tree, dem: f32, sign: f32) {
        for &(i, d) in &t.edges {
            g.dem[i][d] += sign * dem;
        }
    }
    let mut pf = PF0;
    for &i in &order {
        let t = route_net(&g, &gnets[i], pf, &mut bf);
        add(&mut g, &t, gnets[i].demand as f32, 1.0);
        trees[i] = t;
    }
    let ov0 = g.overflow();
    let mut ov = ov0;
    let mut iters = 0;
    let mut opened: Vec<LayerId> = Vec::new();
    let mut next_open = OPEN_AT;
    let max_iters = OPEN_AT + OPEN_EVERY * planes.len() + TAIL_ITERS;
    // residual overflow below this (pin cells, 0.2 % of the demand) does not open a plane layer
    let total: f32 = trees.iter().zip(&gnets).map(|(t, nt)| t.edges.len() as f32 * nt.demand as f32).sum();
    let open_min = (total * 0.002).max(4.0) as usize;
    let (mut best_ov, mut since) = (ov0, 0usize);
    if open_all {
        opened = planes.to_vec();
    }
    let mut timed_out = false;
    for it in 1..=max_iters {
        if ov == 0 {
            break;
        }
        if t0.elapsed().as_secs_f64() > deadline_s {
            timed_out = true;
            break;
        }
        if it >= next_open && opened.len() < planes.len() && ov > open_min {
            g.open[sig.len() + opened.len()] = true;
            opened.push(planes[opened.len()]);
            next_open = it + OPEN_EVERY;
        }
        iters = it;
        for i in 0..g.dem.len() {
            for d in 0..2 {
                if g.dem[i][d] > g.cap[i][d] {
                    g.hist[i][d] += HF;
                }
            }
        }
        pf = (pf * PF_MUL).min(PF_MAX);
        for &i in &order {
            let bad = trees[i].edges.iter().any(|&(e, d)| g.dem[e][d] > g.cap[e][d]);
            if !bad {
                continue;
            }
            let dem = gnets[i].demand as f32;
            let old = std::mem::take(&mut trees[i]);
            add(&mut g, &old, dem, -1.0);
            let t = route_net(&g, &gnets[i], pf, &mut bf);
            add(&mut g, &t, dem, 1.0);
            trees[i] = t;
        }
        ov = g.overflow();
        if ov < best_ov {
            best_ov = ov;
            since = 0;
        } else {
            since += 1;
        }
        if ov <= open_min && since >= 8 && (opened.len() == planes.len() || it < next_open) {
            break;
        }
        if std::env::var_os("PCBR_S2DEBUG").is_some() {
            eprintln!("S2 iter {} overflow {} pf {:.1} open {:?} t {:.2}", it, ov, pf, opened, t0.elapsed().as_secs_f64());
        }
    }
    // guides: tree nodes (pin cells included) as (lattice layer, cell) bits
    let nl = lat.nl as usize;
    let words = (nl * n).div_ceil(64);
    let mut bits = Vec::with_capacity(gnets.len());
    let (mut wl, mut nv) = (0usize, 0usize);
    let mut layer_wl = vec![0usize; nl];
    for t in &trees {
        let mut w = vec![0u64; words];
        for &v in &t.nodes {
            let li = v / n;
            let k = g.layers[li] as usize * n + v % n;
            w[k >> 6] |= 1u64 << (k & 63);
        }
        for &(e, _) in &t.edges {
            layer_wl[g.layers[e / n] as usize] += 1;
        }
        wl += t.edges.len();
        nv += t.vias;
        bits.push(w);
    }
    let mut cell_over = vec![0f32; n];
    for i in 0..g.dem.len() {
        let c = i % n;
        let (cx, cy) = (c % gx, c / gx);
        for d in 0..2 {
            let o = (g.dem[i][d] - g.cap[i][d]).max(0.0);
            if o <= 0.0 {
                continue;
            }
            let c2 = if d == 0 { cy * gx + cx + 1 } else { (cy + 1) * gx + cx };
            cell_over[c] = cell_over[c].max(o);
            if c2 < n {
                cell_over[c2] = cell_over[c2].max(o);
            }
        }
    }
    let net_over = trees.iter().map(|t| t.edges.iter().map(|&(e, d)| (g.dem[e][d] - g.cap[e][d]).max(0.0)).sum()).collect();
    Guides { gsz, gx, gy, bits, opened, iterations: iters, overflow: ov, overflow0: ov0, seconds: t0.elapsed().as_secs_f64(), wl_cells: wl, vias: nv, layer_wl, cell_over, net_over, timed_out }
}
