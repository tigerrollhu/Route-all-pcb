//! S5 working state: routed items grouped by net, and the per-net topology rebuilt from the
//! FORMAT.md §2 connectivity rules (exact endpoint equality, via centre, end point inside pad copper).
//! Owner: D.
use super::geo::pt_in_shape;
use crate::board::*;
use crate::check::Checker;
use crate::geom::Pt;
use crate::check::Conflict;
use crate::index::{ItemId, RoutedGeom};
use std::cell::Cell;
use std::collections::HashMap;
use std::time::Instant;

// Work clock (as S3's, C 7034e77). S5's gates (`Work::late`) and its --time-limit count deterministic
// work in virtual seconds, so the same input gives the same output on any machine and load. The work is
// exact checker calls (segment, via), A* pops, items walked by per-net topology builds and whole-board
// totals, and copper edits. Wall time is only a backstop at WALL_BACKSTOP x the limit (STAT backstop=1).
// PCBR_OPT_CLOCK=wall restores the wall clock (comparison only).
// Weights: non-negative least squares (relative error) of process CPU seconds on 25 PC S5 runs on the
// wall clock (20 PW-T2 boards, EQUIV 0532, PW-M 0673 0675 0652 0671; their pipeline inputs and limits):
// rms error 11 %, worst -20 % (0675) / +18 %. Pops, edits and scans fit to zero; they keep small floors
// so every loop advances the clock. x WORK_HEADROOM = the mean wall / CPU of those runs (1.19, 3 jobs
// on a loaded PC), so a board's S5 time stays about what it was on the PC wall clock.
pub const W_SEG: f64 = 1.02e-6;
pub const W_VIA: f64 = 1.62e-6;
pub const W_POP: f64 = 2.0e-8;
pub const W_TOPO: f64 = 3.16e-5;
pub const W_EDIT: f64 = 1.0e-6;
pub const W_SCAN: f64 = 1.0e-8;
pub const WORK_HEADROOM: f64 = 1.2;
/// the wall-time backstop, as a multiple of the stage limit: only against a runaway. At S3's 1.25 it
/// ended 4 of 6 work-clock test runs (0448 / 0571 / 0599 twice) on the loaded PC of 11-14, where wall /
/// work reached 2.7 (process CPU was a third of the wall).
pub const WALL_BACKSTOP: f64 = 4.0;

/// Work-clock counters (Cell: the searches and checks run on `&Work`).
#[derive(Default)]
pub struct WorkCtr {
    /// legal_segment calls
    pub seg: Cell<u64>,
    /// legal_via calls
    pub via: Cell<u64>,
    /// A* pops (search::astar, negotiate::soft_astar)
    pub pop: Cell<u64>,
    /// routed items walked by NetTopo builds (+ 1 per build)
    pub topo: Cell<u64>,
    /// add / remove of routed items
    pub edit: Cell<u64>,
    /// routed items walked by whole-board totals (total_wl, n_vias)
    pub scan: Cell<u64>,
}

impl WorkCtr {
    fn bump(c: &Cell<u64>, n: u64) {
        c.set(c.get() + n);
    }
}

#[derive(Clone, Debug)]
pub struct SegRec {
    pub id: ItemId,
    pub layer: LayerId,
    pub a: Pt,
    pub b: Pt,
    pub pid: i32,
    pub width: i64,
    pub flags: String,
}

impl SegRec {
    /// Fixed pre-route or foreign copper: never modified by S5.
    pub fn fixed(&self) -> bool {
        self.pid < 0 || self.flags.contains('F') || self.flags.contains('H')
    }
}

#[derive(Clone, Debug)]
pub struct ViaRec {
    pub id: ItemId,
    pub p: Pt,
    pub span: SpanId,
    pub top: LayerId,
    pub bot: LayerId,
    pub flags: String,
}

impl ViaRec {
    pub fn fixed(&self) -> bool {
        self.flags.contains('F') || self.flags.contains('H')
    }
}

/// A maximal run of segments on one layer with one profile whose interior nodes have degree 2,
/// no via and no pad. `pts[i] -> pts[i+1]` is segment `segs[i]`.
#[derive(Clone, Debug)]
pub struct Chain {
    pub layer: LayerId,
    pub pid: i32,
    pub width: i64,
    pub flags: String,
    pub fixed: bool,
    pub segs: Vec<usize>,
    pub pts: Vec<Pt>,
}

pub struct NetTopo {
    pub net: NetId,
    pub segs: Vec<SegRec>,
    pub vias: Vec<ViaRec>,
    pub nodes: Vec<(LayerId, Pt)>,
    pub node_of: HashMap<(LayerId, Pt), usize>,
    pub seg_nodes: Vec<(usize, usize)>,
    pub node_segs: Vec<Vec<usize>>,
    pub node_via: Vec<Option<usize>>,
    pub node_pads: Vec<Vec<PadId>>,
    pub pads: Vec<PadId>,
    /// pairs (i, j) of indices into `pads` whose copper overlaps on a common layer: KiCad joins
    /// such pads (e.g. alternative footprints stacked on one net) without any track.
    pub pad_links: Vec<(usize, usize)>,
}

/// Copper layers where KiCad's connectivity joins items to the pad: every layer of a plated through-hole
/// pad; an SMD, connector or NPTH pad only on the first copper layer of its set (KiCad CN_LIST::Add gives
/// such a pad one layer, CuStack().front()). An SMD pad on "*.Cu" keeps its copper (clearance) on every
/// layer, but a track that ends on it off that layer is unconnected in KiCad: PW-679 0279 J1, 0422 SMA_E1
/// and 0551 J10, B.Cu tracks into F.Cu-side connector pads on "*.Cu" (KiCad: on and flashed on B.Cu, the
/// end point inside the pad, no connection).
pub fn conn_layers(pad: &Pad) -> LayerSet {
    match pad.attr {
        PadAttr::Pth => pad.layers,
        _ => pad.layers & pad.layers.wrapping_neg(),
    }
}

/// Pad copper joins another pad's without a track only when the two overlap by more than this (nm).
/// KiCad's connectivity does not join tangent pads (distance exactly 0): PW-679 0407 (P3.1 / P5.1, two
/// 1.9 mm pins 1.9 mm apart), 0643 (R5.1 / a via footprint's pad), 0674 (three IC pads / via footprints, a
/// via footprint / U4.1 on B.Cu) were S3-complete and ended 1-4 unconnected in KiCad.
pub const PAD_JOIN_MIN: i64 = 1000;

/// Penetration depth (nm) of two convex polygons by separating axes (<= 0: apart or tangent).
fn convex_penetration(a: &[Pt], b: &[Pt]) -> f64 {
    let mut best = f64::INFINITY;
    for poly in [a, b] {
        let n = poly.len();
        for i in 0..n {
            let (p, q) = (poly[i], poly[(i + 1) % n]);
            let (nx, ny) = (-((q.y - p.y) as f64), (q.x - p.x) as f64);
            let len = (nx * nx + ny * ny).sqrt();
            if len == 0.0 {
                continue;
            }
            let proj = |s: &[Pt]| s.iter().fold((f64::INFINITY, f64::NEG_INFINITY), |(lo, hi), v| {
                let d = (v.x as f64 * nx + v.y as f64 * ny) / len;
                (lo.min(d), hi.max(d))
            });
            let ((a0, a1), (b0, b1)) = (proj(a), proj(b));
            best = best.min(a1.min(b1) - a0.max(b0));
            if best <= 0.0 {
                return best;
            }
        }
    }
    best
}

/// Pad copper `a` and `b` (on a common layer) are joined as KiCad joins them: they overlap by more than
/// PAD_JOIN_MIN. Rounded shapes by core distance, two sharp convex polygons by separating axes; other
/// sharp shapes (general polygons) by contact, as before.
pub fn pads_joined(a: &crate::geom::Shape, b: &crate::geom::Shape) -> bool {
    use crate::geom::Shape;
    if a.radius() + b.radius() > PAD_JOIN_MIN {
        return !crate::geom::shape_ge(a, b, -PAD_JOIN_MIN);
    }
    match (a, b) {
        (Shape::Poly { pts: pa, .. }, Shape::Poly { pts: pb, .. }) => convex_penetration(pa, pb) > PAD_JOIN_MIN as f64,
        _ => crate::geom::shapes_touch(a, b),
    }
}

/// Per net: pairs of indices into `net_pads[net]` whose copper is joined (pads_joined) on a common layer.
pub fn pad_touch_links(b: &Board) -> Vec<Vec<(usize, usize)>> {
    let mut out = vec![Vec::new(); b.net_pads.len()];
    for (net, pads) in b.net_pads.iter().enumerate() {
        if net == 0 || pads.len() < 2 {
            continue;
        }
        // each primitive on the pad's connection layers only (conn_layers)
        let prims: Vec<Vec<(LayerSet, crate::geom::BBox, &crate::geom::Shape)>> = pads
            .iter()
            .map(|&p| {
                let cl = conn_layers(&b.pads[p as usize]);
                b.pads[p as usize].cu.iter().map(|&s| { let st = &b.statics[s as usize]; (st.layers & cl, st.shape.bbox(), &st.shape) }).collect()
            })
            .collect();
        for i in 0..pads.len() {
            for j in i + 1..pads.len() {
                let hit = prims[i].iter().any(|(la, ba, sa)| prims[j].iter().any(|(lb, bb, sb)| la & lb != 0 && ba.overlaps(bb) && pads_joined(sa, sb)));
                if hit {
                    out[net].push((i, j));
                }
            }
        }
    }
    out
}

/// Pads of `net` whose copper on `layer` contains `p`.
pub fn pads_at(board: &Board, net: NetId, layer: LayerId, p: Pt) -> Vec<PadId> {
    let mut v = Vec::new();
    if net == 0 || net as usize >= board.net_pads.len() {
        return v;
    }
    for &pid in &board.net_pads[net as usize] {
        let pad = &board.pads[pid as usize];
        if conn_layers(pad) & layer_bit(layer) == 0 {
            continue;
        }
        for &sid in &pad.cu {
            let s = &board.statics[sid as usize];
            if s.layers & layer_bit(layer) != 0 && pt_in_shape(p, &s.shape) {
                v.push(pid);
                break;
            }
        }
    }
    v
}

struct Dsu(Vec<usize>);
impl Dsu {
    fn new(n: usize) -> Dsu {
        Dsu((0..n).collect())
    }
    fn find(&mut self, x: usize) -> usize {
        let mut r = x;
        while self.0[r] != r {
            r = self.0[r];
        }
        let mut y = x;
        while self.0[y] != r {
            let n = self.0[y];
            self.0[y] = r;
            y = n;
        }
        r
    }
    fn union(&mut self, a: usize, b: usize) {
        let (ra, rb) = (self.find(a), self.find(b));
        if ra != rb {
            self.0[ra] = rb;
        }
    }
}

impl NetTopo {
    fn node(&mut self, l: LayerId, p: Pt) -> usize {
        if let Some(&i) = self.node_of.get(&(l, p)) {
            return i;
        }
        let i = self.nodes.len();
        self.nodes.push((l, p));
        self.node_of.insert((l, p), i);
        self.node_segs.push(Vec::new());
        self.node_via.push(None);
        i
    }

    pub fn build(chk: &Checker, net: NetId, ids: &[ItemId], pad_links: &[(usize, usize)]) -> NetTopo {
        let mut t = NetTopo {
            pad_links: pad_links.to_vec(),
            net,
            segs: Vec::new(),
            vias: Vec::new(),
            nodes: Vec::new(),
            node_of: HashMap::new(),
            seg_nodes: Vec::new(),
            node_segs: Vec::new(),
            node_via: Vec::new(),
            node_pads: Vec::new(),
            pads: chk.board.net_pads.get(net as usize).cloned().unwrap_or_default(),
        };
        for &id in ids {
            let Some(it) = chk.routed.get(id) else { continue };
            match it.geom {
                RoutedGeom::Seg { layer, a, b } => t.segs.push(SegRec { id, layer, a, b, pid: it.pid, width: it.size, flags: it.flags.clone() }),
                RoutedGeom::Via { span, top, bot, p, .. } => t.vias.push(ViaRec { id, p, span, top, bot, flags: it.flags.clone() }),
            }
        }
        for si in 0..t.segs.len() {
            let (l, a, b) = (t.segs[si].layer, t.segs[si].a, t.segs[si].b);
            let na = t.node(l, a);
            let nb = t.node(l, b);
            t.seg_nodes.push((na, nb));
            t.node_segs[na].push(si);
            t.node_segs[nb].push(si);
        }
        for vi in 0..t.vias.len() {
            let (p, top, bot) = (t.vias[vi].p, t.vias[vi].top, t.vias[vi].bot);
            for l in top..=bot {
                let n = t.node(l, p);
                t.node_via[n] = Some(vi);
            }
        }
        let b = &chk.board;
        t.node_pads = t.nodes.iter().map(|&(l, p)| pads_at(b, net, l, p)).collect();
        t
    }

    pub fn is_anchor(&self, n: usize) -> bool {
        let s = &self.node_segs[n];
        if s.len() != 2 || self.node_via[n].is_some() || !self.node_pads[n].is_empty() {
            return true;
        }
        let (x, y) = (&self.segs[s[0]], &self.segs[s[1]]);
        x.pid != y.pid || x.width != y.width || x.flags != y.flags || x.fixed() != y.fixed()
    }

    /// Number of distinct connected groups among the net's pads, ignoring segments with
    /// `skip_seg[i]` and vias with `skip_via[j]`.
    pub fn pad_groups(&self, skip_seg: &[bool], skip_via: &[bool]) -> usize {
        let nn = self.nodes.len();
        let mut d = Dsu::new(nn + self.pads.len());
        for (si, &(a, b)) in self.seg_nodes.iter().enumerate() {
            if !skip_seg[si] {
                d.union(a, b);
            }
        }
        let mut via_first: Vec<Option<usize>> = vec![None; self.vias.len()];
        for n in 0..nn {
            if let Some(v) = self.node_via[n] {
                if skip_via[v] {
                    continue;
                }
                match via_first[v] {
                    Some(f) => d.union(f, n),
                    None => via_first[v] = Some(n),
                }
            }
        }
        let pad_ix: HashMap<PadId, usize> = self.pads.iter().enumerate().map(|(i, &p)| (p, i)).collect();
        for n in 0..nn {
            for p in &self.node_pads[n] {
                if let Some(&k) = pad_ix.get(p) {
                    d.union(n, nn + k);
                }
            }
        }
        for &(i, j) in &self.pad_links {
            d.union(nn + i, nn + j);
        }
        let mut roots: Vec<usize> = (0..self.pads.len()).map(|k| d.find(nn + k)).collect();
        roots.sort_unstable();
        roots.dedup();
        roots.len()
    }

    /// Connected-component label of every node (segments, vias and pad copper all connect).
    pub fn components(&self) -> Vec<usize> {
        let nn = self.nodes.len();
        let mut d = Dsu::new(nn + self.pads.len());
        for &(a, b) in &self.seg_nodes {
            d.union(a, b);
        }
        let mut via_first: Vec<Option<usize>> = vec![None; self.vias.len()];
        for n in 0..nn {
            if let Some(v) = self.node_via[n] {
                match via_first[v] {
                    Some(f) => d.union(f, n),
                    None => via_first[v] = Some(n),
                }
            }
        }
        let pad_ix: HashMap<PadId, usize> = self.pads.iter().enumerate().map(|(i, &p)| (p, i)).collect();
        for n in 0..nn {
            for p in &self.node_pads[n] {
                if let Some(&k) = pad_ix.get(p) {
                    d.union(n, nn + k);
                }
            }
        }
        for &(i, j) in &self.pad_links {
            d.union(nn + i, nn + j);
        }
        (0..nn).map(|n| d.find(n)).collect()
    }

    /// Component root of every node and of every pad (same labels: a pad and a node share a root
    /// iff they are connected).
    pub fn labels(&self) -> (Vec<usize>, Vec<usize>) {
        let nn = self.nodes.len();
        let mut d = Dsu::new(nn + self.pads.len());
        for &(a, b) in &self.seg_nodes {
            d.union(a, b);
        }
        let mut via_first: Vec<Option<usize>> = vec![None; self.vias.len()];
        for n in 0..nn {
            if let Some(v) = self.node_via[n] {
                match via_first[v] {
                    Some(f) => d.union(f, n),
                    None => via_first[v] = Some(n),
                }
            }
        }
        let pad_ix: HashMap<PadId, usize> = self.pads.iter().enumerate().map(|(i, &p)| (p, i)).collect();
        for n in 0..nn {
            for p in &self.node_pads[n] {
                if let Some(&k) = pad_ix.get(p) {
                    d.union(n, nn + k);
                }
            }
        }
        for &(i, j) in &self.pad_links {
            d.union(nn + i, nn + j);
        }
        ((0..nn).map(|n| d.find(n)).collect(), (0..self.pads.len()).map(|k| d.find(nn + k)).collect())
    }

    /// pad_groups with nothing skipped.
    pub fn groups(&self) -> usize {
        self.pad_groups(&vec![false; self.segs.len()], &vec![false; self.vias.len()])
    }

    /// Distinct layers on which a via has copper connections (segments ending at its centre, or
    /// same-net pad copper containing its centre).
    pub fn via_layers(&self, vi: usize) -> LayerSet {
        let v = &self.vias[vi];
        let mut m = 0;
        for l in v.top..=v.bot {
            if let Some(&n) = self.node_of.get(&(l, v.p)) {
                if !self.node_segs[n].is_empty() || !self.node_pads[n].is_empty() {
                    m |= layer_bit(l);
                }
            }
        }
        m
    }

    pub fn chains(&self) -> Vec<Chain> {
        let mut seen = vec![false; self.segs.len()];
        let mut out = Vec::new();
        let walk = |start: usize, s0: usize, seen: &mut Vec<bool>, out: &mut Vec<Chain>| {
            let sr = &self.segs[s0];
            let mut ch = Chain { layer: sr.layer, pid: sr.pid, width: sr.width, flags: sr.flags.clone(), fixed: sr.fixed(), segs: Vec::new(), pts: vec![self.nodes[start].1] };
            let mut cur = start;
            let mut s = s0;
            loop {
                seen[s] = true;
                ch.segs.push(s);
                let (a, b) = self.seg_nodes[s];
                let nxt = if a == cur { b } else { a };
                ch.pts.push(self.nodes[nxt].1);
                cur = nxt;
                if cur == start || self.is_anchor(cur) {
                    break;
                }
                let ns = &self.node_segs[cur];
                let next = if ns[0] == s { ns[1] } else { ns[0] };
                if seen[next] {
                    break;
                }
                s = next;
            }
            out.push(ch);
        };
        for n in 0..self.nodes.len() {
            if !self.is_anchor(n) {
                continue;
            }
            for &s in &self.node_segs[n] {
                if !seen[s] {
                    walk(n, s, &mut seen, &mut out);
                }
            }
        }
        for s in 0..self.segs.len() {
            if !seen[s] {
                let start = self.seg_nodes[s].0;
                walk(start, s, &mut seen, &mut out);
            }
        }
        out
    }
}

/// Mutable S5 state: the checker plus the routed item ids of every net.
pub struct Work<'a> {
    pub chk: &'a mut Checker,
    pub by_net: Vec<Vec<ItemId>>,
    pub t0: Instant,
    /// stage limit in virtual seconds of work (wall seconds with PCBR_OPT_CLOCK=wall)
    pub limit_s: f64,
    pub pad_links: Vec<Vec<(usize, usize)>>,
    pub wc: WorkCtr,
    /// PCBR_OPT_CLOCK=wall: gates on wall time (the clock before the work clock; comparison only)
    pub wall_clock: bool,
    /// PCBR_OPT_WORKSCALE scales the work clock (calibration; > 1 = less work per limit second)
    pub wscale: f64,
    /// the wall backstop ended a gate
    pub backstop: Cell<bool>,
}

impl<'a> Work<'a> {
    pub fn new(chk: &'a mut Checker, limit_s: f64) -> Work<'a> {
        let nn = chk.board.nets.len();
        let mut by_net = vec![Vec::new(); nn];
        for (id, it) in chk.routed.iter() {
            if (it.net as usize) < nn {
                by_net[it.net as usize].push(id);
            }
        }
        let pad_links = pad_touch_links(&chk.board);
        let wall_clock = std::env::var("PCBR_OPT_CLOCK").map(|s| s == "wall").unwrap_or(false);
        let wscale = std::env::var("PCBR_OPT_WORKSCALE").ok().and_then(|s| s.parse().ok()).unwrap_or(1.0);
        Work { chk, by_net, t0: Instant::now(), limit_s, pad_links, wc: WorkCtr::default(), wall_clock, wscale, backstop: Cell::new(false) }
    }

    pub fn elapsed(&self) -> f64 {
        self.t0.elapsed().as_secs_f64()
    }

    /// Virtual seconds of work so far.
    pub fn work_s(&self) -> f64 {
        let c = &self.wc;
        (c.seg.get() as f64 * W_SEG + c.via.get() as f64 * W_VIA + c.pop.get() as f64 * W_POP + c.topo.get() as f64 * W_TOPO
            + c.edit.get() as f64 * W_EDIT + c.scan.get() as f64 * W_SCAN)
            * WORK_HEADROOM
            * self.wscale
    }

    /// The stage clock: work seconds (wall seconds with PCBR_OPT_CLOCK=wall).
    pub fn clock(&self) -> f64 {
        if self.wall_clock {
            self.elapsed()
        } else {
            self.work_s()
        }
    }

    /// True once `frac` of the time limit is used (never when there is no limit). Work clock; the wall
    /// clock ends the stage only past WALL_BACKSTOP x the limit.
    pub fn late(&self, frac: f64) -> bool {
        if self.limit_s <= 0.0 {
            return false;
        }
        if self.clock() > frac * self.limit_s {
            return true;
        }
        if !self.wall_clock && self.elapsed() > WALL_BACKSTOP * self.limit_s {
            self.backstop.set(true);
            return true;
        }
        false
    }

    /// Checker calls on the work clock.
    pub fn legal_segment(&self, pid: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId) -> Vec<Conflict> {
        WorkCtr::bump(&self.wc.seg, 1);
        self.chk.legal_segment(pid, layer, a, b, net)
    }

    pub fn legal_via(&self, pid: ProfId, span: SpanId, p: Pt, net: NetId) -> Vec<Conflict> {
        WorkCtr::bump(&self.wc.via, 1);
        self.chk.legal_via(pid, span, p, net)
    }

    /// A* pops on the work clock.
    pub fn count_pops(&self, n: usize) {
        WorkCtr::bump(&self.wc.pop, n as u64);
    }

    pub fn topo(&self, net: NetId) -> NetTopo {
        WorkCtr::bump(&self.wc.topo, 1 + self.by_net[net as usize].len() as u64);
        NetTopo::build(self.chk, net, &self.by_net[net as usize], &self.pad_links[net as usize])
    }

    pub fn add_seg(&mut self, pid: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId, flags: &str) -> ItemId {
        WorkCtr::bump(&self.wc.edit, 1);
        let id = self.chk.add_segment(pid, layer, a, b, net, flags);
        self.by_net[net as usize].push(id);
        id
    }

    pub fn add_via(&mut self, span: SpanId, p: Pt, net: NetId, flags: &str) -> Option<ItemId> {
        WorkCtr::bump(&self.wc.edit, 1);
        let id = self.chk.add_via(span, p, net, flags)?;
        self.by_net[net as usize].push(id);
        Some(id)
    }

    pub fn remove(&mut self, id: ItemId) {
        WorkCtr::bump(&self.wc.edit, 1);
        if let Some(it) = self.chk.remove(id) {
            if let Some(v) = self.by_net.get_mut(it.net as usize) {
                v.retain(|&x| x != id);
            }
        }
    }

    /// Segment of net `net` with profile `pid` legal against statics, rules and other nets.
    pub fn seg_ok(&self, pid: i32, layer: LayerId, a: Pt, b: Pt, net: NetId) -> bool {
        pid >= 0 && a != b && self.legal_segment(pid as ProfId, layer, a, b, net).is_empty()
    }

    /// Replace the segments `old` (ids) by the polyline `pts` on `layer` with profile `pid`.
    pub fn replace_polyline(&mut self, old: &[ItemId], pts: &[Pt], layer: LayerId, pid: ProfId, net: NetId, flags: &str) {
        for &id in old {
            self.remove(id);
        }
        for w in pts.windows(2) {
            if w[0] != w[1] {
                self.add_seg(pid, layer, w[0], w[1], net, flags);
            }
        }
    }

    pub fn total_wl(&self) -> f64 {
        WorkCtr::bump(&self.wc.scan, self.chk.routed.len() as u64);
        let mut s = 0.0;
        for (_, it) in self.chk.routed.iter() {
            if let RoutedGeom::Seg { a, b, .. } = it.geom {
                s += crate::length::seg_len(a, b);
            }
        }
        s
    }

    /// Track length of one net (nm).
    pub fn total_net_wl(&self, net: NetId) -> f64 {
        let mut s = 0.0;
        for &id in &self.by_net[net as usize] {
            if let Some(it) = self.chk.routed.get(id) {
                if let RoutedGeom::Seg { a, b, .. } = it.geom {
                    s += crate::length::seg_len(a, b);
                }
            }
        }
        s
    }

    /// Via count of one net.
    pub fn net_vias(&self, net: NetId) -> usize {
        self.by_net[net as usize].iter().filter(|&&id| matches!(self.chk.routed.get(id).map(|i| &i.geom), Some(RoutedGeom::Via { .. }))).count()
    }

    pub fn n_vias(&self) -> usize {
        WorkCtr::bump(&self.wc.scan, self.chk.routed.len() as u64);
        self.chk.routed.iter().filter(|(_, it)| matches!(it.geom, RoutedGeom::Via { .. })).count()
    }
}
