//! PCBR_DRCFIX=1 dead-end trim (KiCad 9 track_dangling / via_dangling): removes routed copper that ends in nothing,
//! in rounds, without changing any net's connected pad sets. Run by `opt::run` on what S5 returns (S5's own copper,
//! fixed escapes and the input it falls back to alike) and by `pcbr deadend`.
//!
//! Connectivity follows KiCad's CN model on each shared copper layer: two items join when an anchor of one (track
//! ends, via centre, pad position) lies in the other's copper, or when both are pads / vias whose copper touches; an
//! item joins a zone fill or a net graphic when one of its anchors lies in it, or (pad, via) when its copper touches
//! it. Pads join only on their connectivity layers (`Pad::conn_layers`). As in KiCad's CN_ANCHOR::IsDangling, a
//! track end is free when no item joined to the track reaches it within half the track width; a via is dangling
//! when the items joined to it all sit on one layer (CN_ITEM::Layer: a track's layer, the first layer of a via, pad
//! or fill).
//!
//! PCBR_DRCFIX_CN=1 (`Checker::drcfix_cn`): two items neither of which is a zone fill (a FILL polygon, or zone copper
//! as saved) join as KiCad 7+'s CN_VISITOR joins them, when their copper touches on a shared connection layer: a
//! track joins a pad, via, track or copper graphic it crosses anywhere along its length. Zone fills keep the rule
//! above (CN_VISITOR::checkZoneItemConnection: a track by its anchors, a pad or via by its copper). Off: the anchor
//! rule above for every pair, as at 9e5c0a1.
//!
//! An item goes only when it is dangling, not pinned, and the items joined to it are joined pairwise (it is no
//! cut vertex: removing it changes no connection among the rest). Pinned: static copper, human copper (flag H), and
//! the copper of zone nets (kind Z) joined to a fill of its net, which KiCad's refill at sign-off may still take
//! as a connection. A per-net check of the partition of the net's static copper (pads, fills, graphics) puts a
//! net's items back if it changed (it cannot, by the rule above; a guard against model bugs).
//!
//! PCBR_TRIM_FINAL=1 (`trim_final`; `pcbr trimfinal`, run by pipeline.py on the final output after S6): the same trim
//! with two more rules. (1) More is pinned: any routed item whose copper lies within ZONE_PIN_MARGIN of a zone
//! outline of its own net on a shared layer, whatever the net's kind, since KiCad's refill at sign-off may fill
//! anywhere in the outline and then count the item as joined (an island it touches is then not isolated); the S5
//! rule (zone net joined to a fill in our model) stays. (2) Islands: a component of live routed items (joined to each
//! other only) that joins no pad, static copper or fill, none of them pinned, goes whole: it connects nothing, so no
//! connected pad set changes. Off (`trim`): every byte as before.
use crate::board::{layer_bit, CuOwner, LayerId, LayerSet, NetId, StaticKind};
use crate::check::Checker;
use crate::geom::{shape_ge, shapes_touch, BBox, Pt, Shape};
use crate::routes::Routes;
use std::collections::{BTreeSet, HashMap, HashSet};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
enum Node {
    /// routed item: track i (i < tracks), else via i - tracks
    R(u32),
    /// pad
    P(u32),
    /// other static copper of a net (copper graphic, zone copper as saved on calibration boards): static id
    S(u32),
    /// a zone fill polygon (`FILL` record): index in `Model::fills`
    F(u32),
}

/// What one trim removed.
#[derive(Clone, Debug, Default)]
pub struct Stats {
    pub tracks: usize,
    pub vias: usize,
    /// nets that lost items
    pub nets: usize,
    /// nets put back by the partition check
    pub reverted: usize,
    /// set by the caller's guard (opt::deadend_guarded): nets left untouched because our topology split them
    pub guard_nets: usize,
    /// set by the caller's guard: the trim was dropped (it would have added a violation)
    pub dropped: bool,
    /// set by the caller's guard: violations of the result
    pub viol_after: Option<usize>,
    /// routed items still dangling by this model afterwards (pinned, or carrying a connection), and before
    pub left: usize,
    pub before: usize,
    /// trim_final only: routed items removed as islands (counted in `tracks` / `vias` too)
    pub islands: usize,
    /// trim_final only: routed items pinned by the zone-outline rule alone (the S5 rules would not pin them)
    pub pinned_outline: usize,
}

const CELL: i64 = 1_000_000;
/// trim_final: an item this close to a zone outline of its own net (on a shared layer) is pinned (10 um)
pub const ZONE_PIN_MARGIN: i64 = 10_000;
/// a dangling item with more joined items than this stays (the pairwise test is quadratic)
const MAX_NBRS: usize = 24;

#[inline]
fn half(d: i64) -> i64 {
    (d + 1) / 2
}

struct Model<'a> {
    chk: &'a Checker,
    r: &'a Routes,
    nt: usize,
    flash: Vec<LayerSet>,
    /// zone fills (net, layer, shape)
    fills: Vec<(NetId, LayerId, Shape)>,
    nbrs: Vec<Vec<Node>>,
    /// joins between static items found by the pairwise tests
    sadj: std::cell::RefCell<HashMap<(Node, Node), bool>>,
    /// PCBR_DRCFIX_CN: non-fill items join by copper contact (KiCad 7+ CN_VISITOR)
    cn: bool,
}

impl<'a> Model<'a> {
    fn net(&self, n: Node) -> NetId {
        let b = &self.chk.board;
        match n {
            Node::R(i) => {
                let i = i as usize;
                if i < self.nt {
                    self.r.tracks[i].net
                } else {
                    self.r.vias[i - self.nt].net
                }
            }
            Node::P(p) => b.pads[p as usize].net,
            Node::S(s) => b.statics[s as usize].net,
            Node::F(f) => self.fills[f as usize].0,
        }
    }

    fn layers(&self, n: Node) -> LayerSet {
        let b = &self.chk.board;
        match n {
            Node::R(i) => {
                let i = i as usize;
                if i < self.nt {
                    layer_bit(self.r.tracks[i].layer)
                } else {
                    let v = &self.r.vias[i - self.nt];
                    b.spans.get(v.span as usize).map_or(0, |s| s.layers()) & self.flash[i - self.nt]
                }
            }
            Node::P(p) => b.pads[p as usize].conn_layers(),
            Node::S(s) => b.statics[s as usize].layers,
            Node::F(f) => layer_bit(self.fills[f as usize].1),
        }
    }

    /// CN_ITEM::Layer(): the first layer
    fn layer_val(&self, n: Node) -> LayerId {
        let b = &self.chk.board;
        match n {
            Node::R(i) if (i as usize) < self.nt => self.r.tracks[i as usize].layer,
            Node::R(i) => b.spans.get(self.r.vias[i as usize - self.nt].span as usize).map_or(0, |s| s.top),
            _ => self.layers(n).trailing_zeros().min(63) as LayerId,
        }
    }

    fn is_track(&self, n: Node) -> bool {
        matches!(n, Node::R(i) if (i as usize) < self.nt)
    }

    /// pad or via
    fn area(&self, n: Node) -> bool {
        matches!(n, Node::P(_)) || matches!(n, Node::R(i) if (i as usize) >= self.nt)
    }

    fn rshape(&self, i: u32) -> Shape {
        let i = i as usize;
        if i < self.nt {
            let t = &self.r.tracks[i];
            Shape::Capsule { a: t.a, b: t.b, r: half(t.width) }
        } else {
            let v = &self.r.vias[i - self.nt];
            Shape::Circle { c: v.p, r: half(v.dia) }
        }
    }

    fn anchors(&self, n: Node, l: LayerId) -> Vec<Pt> {
        if self.layers(n) & layer_bit(l) == 0 {
            return Vec::new();
        }
        match n {
            Node::R(i) if (i as usize) < self.nt => {
                let t = &self.r.tracks[i as usize];
                vec![t.a, t.b]
            }
            Node::R(i) => vec![self.r.vias[i as usize - self.nt].p],
            Node::P(p) => vec![self.chk.board.pads[p as usize].pos],
            Node::S(_) | Node::F(_) => Vec::new(),
        }
    }

    /// `f` holds for one of n's copper shapes on layer l
    fn any_shape(&self, n: Node, l: LayerId, f: &mut dyn FnMut(&Shape) -> bool) -> bool {
        let b = &self.chk.board;
        let bit = layer_bit(l);
        if self.layers(n) & bit == 0 {
            return false;
        }
        match n {
            Node::R(i) => f(&self.rshape(i)),
            Node::P(p) => b.pads[p as usize].cu.iter().any(|&sid| {
                let s = &b.statics[sid as usize];
                s.layers & bit != 0 && f(&s.shape)
            }),
            Node::S(sid) => f(&b.statics[sid as usize].shape),
            Node::F(i) => f(&self.fills[i as usize].2),
        }
    }

    fn inside(&self, p: Pt, n: Node, l: LayerId) -> bool {
        let pt = Shape::Circle { c: p, r: 0 };
        self.any_shape(n, l, &mut |s| shapes_touch(&pt, s))
    }

    fn touch(&self, x: Node, y: Node, l: LayerId) -> bool {
        self.any_shape(x, l, &mut |sx| self.any_shape(y, l, &mut |sy| shapes_touch(sx, sy)))
    }

    /// KiCad's HitTest(p, acc): n's copper on l within acc of p
    fn hit(&self, p: Pt, n: Node, l: LayerId, acc: i64) -> bool {
        let pt = Shape::Circle { c: p, r: 0 };
        self.any_shape(n, l, &mut |s| !shape_ge(&pt, s, acc + 1))
    }

    /// a zone fill: a FILL polygon, or zone copper as saved (static copper owned by a zone)
    fn fill(&self, n: Node) -> bool {
        match n {
            Node::F(_) => true,
            Node::S(s) => matches!(self.chk.board.statics[s as usize].kind, StaticKind::Copper { owner: CuOwner::Zone(_), .. }),
            _ => false,
        }
    }

    fn adj_on(&self, x: Node, y: Node, l: LayerId) -> bool {
        if self.cn && !self.fill(x) && !self.fill(y) {
            // KiCad 7+ CN_VISITOR: effective shapes collide on the layer
            return self.touch(x, y, l);
        }
        let (xs, ys) = (matches!(x, Node::S(_) | Node::F(_)), matches!(y, Node::S(_) | Node::F(_)));
        if xs && ys {
            return self.touch(x, y, l);
        }
        if xs || ys {
            let (s, o) = if xs { (x, y) } else { (y, x) };
            return self.anchors(o, l).iter().any(|&a| self.inside(a, s, l)) || (self.area(o) && self.touch(o, s, l));
        }
        self.anchors(x, l).iter().any(|&a| self.inside(a, y, l))
            || self.anchors(y, l).iter().any(|&a| self.inside(a, x, l))
            || (self.area(x) && self.area(y) && self.touch(x, y, l))
    }

    fn adj(&self, x: Node, y: Node) -> bool {
        if self.net(x) != self.net(y) {
            return false;
        }
        let mut m = self.layers(x) & self.layers(y);
        while m != 0 {
            let l = m.trailing_zeros() as LayerId;
            m &= m - 1;
            if self.adj_on(x, y, l) {
                return true;
            }
        }
        false
    }

    /// joined, for two items that may both be static (cached)
    fn joined(&self, x: Node, y: Node) -> bool {
        match (x, y) {
            (Node::R(i), _) => self.nbrs[i as usize].contains(&y),
            (_, Node::R(j)) => self.nbrs[j as usize].contains(&x),
            _ => {
                let k = if x < y { (x, y) } else { (y, x) };
                if let Some(&v) = self.sadj.borrow().get(&k) {
                    return v;
                }
                let v = self.adj(x, y);
                self.sadj.borrow_mut().insert(k, v);
                v
            }
        }
    }

    fn cells(&self, i: u32) -> Vec<(i64, i64)> {
        let mut out = Vec::new();
        let add = |bb: BBox, out: &mut Vec<(i64, i64)>| {
            for cx in bb.x0.div_euclid(CELL)..=bb.x1.div_euclid(CELL) {
                for cy in bb.y0.div_euclid(CELL)..=bb.y1.div_euclid(CELL) {
                    out.push((cx, cy));
                }
            }
        };
        let iu = i as usize;
        if iu < self.nt {
            // cells along the track (a diagonal's bbox would hold far too many)
            let t = &self.r.tracks[iu];
            let (dx, dy) = ((t.b.x - t.a.x) as f64, (t.b.y - t.a.y) as f64);
            let len = (dx * dx + dy * dy).sqrt();
            let steps = (len / (CELL as f64 / 2.0)).ceil().max(1.0) as i64;
            let g = CELL / 4 + half(t.width) + 1;
            for k in 0..=steps {
                let f = k as f64 / steps as f64;
                let p = Pt::new(t.a.x + (dx * f).round() as i64, t.a.y + (dy * f).round() as i64);
                add(BBox::of_pt(p).inflate(g), &mut out);
            }
            out.sort_unstable();
            out.dedup();
        } else {
            add(self.rshape(i).bbox().inflate(1), &mut out);
        }
        out
    }
}

/// The trim of `r` (see the module doc); nets in `skip` keep every item.
pub fn trim(chk: &Checker, r: &Routes, skip: &BTreeSet<NetId>) -> (Routes, Stats) {
    trim_mode(chk, r, skip, false)
}

/// PCBR_TRIM_FINAL: the trim of the final output (the module doc's rules (1) and (2) on top of `trim`'s).
pub fn trim_final(chk: &Checker, r: &Routes, skip: &BTreeSet<NetId>) -> (Routes, Stats) {
    trim_mode(chk, r, skip, true)
}

/// trim_final's rule (1): per routed item (tracks, then vias), its copper within ZONE_PIN_MARGIN of a zone outline of
/// its own net on a layer both hold.
fn outline_pins(chk: &Checker, r: &Routes, flash: &[LayerSet]) -> Vec<bool> {
    let b = &chk.board;
    let mut by_net: HashMap<NetId, Vec<(LayerSet, Shape)>> = HashMap::new();
    for z in &b.zones {
        if z.net == 0 {
            continue;
        }
        for poly in &z.outline {
            by_net.entry(z.net).or_default().push((z.layers, Shape::General { poly: poly.clone(), r: 0 }));
        }
    }
    let near = |net: NetId, ls: LayerSet, s: &Shape| {
        by_net.get(&net).is_some_and(|v| v.iter().any(|(zl, zs)| zl & ls != 0 && !shape_ge(s, zs, ZONE_PIN_MARGIN)))
    };
    let mut out = Vec::with_capacity(r.tracks.len() + r.vias.len());
    for t in &r.tracks {
        out.push(near(t.net, layer_bit(t.layer), &Shape::Capsule { a: t.a, b: t.b, r: half(t.width) }));
    }
    for (j, v) in r.vias.iter().enumerate() {
        let ls = b.spans.get(v.span as usize).map_or(0, |s| s.layers()) & flash[j];
        out.push(near(v.net, ls, &Shape::Circle { c: v.p, r: half(v.dia) }));
    }
    out
}

fn trim_mode(chk: &Checker, r: &Routes, skip: &BTreeSet<NetId>, fin: bool) -> (Routes, Stats) {
    let b = &chk.board;
    let nt = r.tracks.len();
    let n = nt + r.vias.len();
    let mut flash = vec![u64::MAX; r.vias.len()];
    for &(vi, m) in &r.vflash {
        if vi < flash.len() {
            flash[vi] = m;
        }
    }
    // zone fills of the nets that have routed copper, per (net, layer)
    let routed_nets: HashSet<NetId> = r.tracks.iter().map(|t| t.net).chain(r.vias.iter().map(|v| v.net)).collect();
    let mut fills: Vec<(NetId, LayerId, Shape)> = Vec::new();
    let mut fill_at: HashMap<(NetId, LayerId), Vec<(u32, BBox)>> = HashMap::new();
    for z in &b.zones {
        if z.net == 0 || !routed_nets.contains(&z.net) {
            continue;
        }
        for (l, poly) in &z.fills {
            let s = Shape::General { poly: poly.clone(), r: 0 };
            fill_at.entry((z.net, *l)).or_default().push((fills.len() as u32, s.bbox()));
            fills.push((z.net, *l, s));
        }
    }
    let mut md = Model { chk, r, nt, flash, fills, nbrs: vec![Vec::new(); n], sadj: std::cell::RefCell::new(HashMap::new()), cn: chk.drcfix_cn() };
    // routed-routed joins (grid of 1 mm cells per layer)
    let mut grid: HashMap<(LayerId, i64, i64), Vec<u32>> = HashMap::new();
    for i in 0..n as u32 {
        if md.net(Node::R(i)) == 0 {
            continue;
        }
        let cs = md.cells(i);
        let mut m = md.layers(Node::R(i));
        while m != 0 {
            let l = m.trailing_zeros() as LayerId;
            m &= m - 1;
            for &(cx, cy) in &cs {
                grid.entry((l, cx, cy)).or_default().push(i);
            }
        }
    }
    let mut pairs: HashSet<(u32, u32)> = HashSet::new();
    for v in grid.values() {
        for a in 0..v.len() {
            for c in a + 1..v.len() {
                let (x, y) = (v[a].min(v[c]), v[a].max(v[c]));
                if x != y && md.net(Node::R(x)) == md.net(Node::R(y)) {
                    pairs.insert((x, y));
                }
            }
        }
    }
    let mut pairs: Vec<(u32, u32)> = pairs.into_iter().collect();
    pairs.sort_unstable();
    let mut nbrs = vec![Vec::new(); n];
    for (x, y) in pairs {
        if md.adj(Node::R(x), Node::R(y)) {
            nbrs[x as usize].push(Node::R(y));
            nbrs[y as usize].push(Node::R(x));
        }
    }
    // routed-static joins
    let mut ids = Vec::new();
    for i in 0..n as u32 {
        let net = md.net(Node::R(i));
        if net == 0 {
            continue;
        }
        let bb = md.rshape(i).bbox().inflate(1);
        let mut cand: BTreeSet<Node> = BTreeSet::new();
        let mut m = md.layers(Node::R(i));
        while m != 0 {
            let l = m.trailing_zeros() as LayerId;
            m &= m - 1;
            for &(fi, fb) in fill_at.get(&(net, l)).map(|v| v.as_slice()).unwrap_or(&[]) {
                if fb.overlaps(&bb) {
                    cand.insert(Node::F(fi));
                }
            }
            ids.clear();
            chk.stat.query(l, &bb, &mut ids);
            for &sid in &ids {
                let s = &b.statics[sid as usize];
                if s.net != net {
                    continue;
                }
                match s.kind {
                    StaticKind::Copper { owner: CuOwner::Pad(p), .. } => {
                        cand.insert(Node::P(p));
                    }
                    StaticKind::Copper { .. } => {
                        cand.insert(Node::S(sid));
                    }
                    _ => {}
                }
            }
        }
        for c in cand {
            if md.adj(Node::R(i), c) {
                nbrs[i as usize].push(c);
            }
        }
    }
    for l in nbrs.iter_mut() {
        l.sort_unstable();
        l.dedup();
    }
    md.nbrs = nbrs;
    let md = md;
    // candidates
    let zone_fill = |x: &Node| matches!(*x, Node::F(_)) || matches!(*x, Node::S(s) if matches!(b.statics[s as usize].kind, StaticKind::Copper { owner: CuOwner::Zone(_), .. }));
    let cand_s5: Vec<bool> = (0..n)
        .map(|i| {
            let node = Node::R(i as u32);
            let net = md.net(node);
            let flags = if i < nt { &r.tracks[i].flags } else { &r.vias[i - nt].flags };
            let zone_net = b.nets.get(net as usize).is_some_and(|x| x.kind == 'Z');
            net != 0 && !skip.contains(&net) && !flags.contains('H') && !(zone_net && md.nbrs[i].iter().any(|x| zone_fill(x)))
        })
        .collect();
    // trim_final's rule (1): the zone-outline pin on top of the S5 rules
    let opin = if fin { outline_pins(chk, r, &md.flash) } else { vec![false; n] };
    let cand: Vec<bool> = (0..n).map(|i| cand_s5[i] && !opin[i]).collect();
    let mut alive = vec![true; n];
    let live = |alive: &[bool], x: &Node| match *x {
        Node::R(j) => alive[j as usize],
        _ => true,
    };
    let dangling = |alive: &[bool], i: usize| -> bool {
        let node = Node::R(i as u32);
        let nb: Vec<Node> = md.nbrs[i].iter().copied().filter(|x| live(alive, x)).collect();
        if md.is_track(node) {
            let t = &r.tracks[i];
            let acc = half(t.width);
            [t.a, t.b].iter().any(|&e| !nb.iter().any(|&x| md.hit(e, x, t.layer, acc)))
        } else {
            let ls: BTreeSet<LayerId> = nb.iter().map(|&x| md.layer_val(x)).collect();
            ls.len() < 2
        }
    };
    let before = (0..n).filter(|&i| md.net(Node::R(i as u32)) != 0 && dangling(&alive, i)).count();
    let mut stack: Vec<usize> = (0..n).rev().filter(|&i| cand[i]).collect();
    let mut removed: Vec<usize> = Vec::new();
    while let Some(i) = stack.pop() {
        if !alive[i] || !dangling(&alive, i) {
            continue;
        }
        let nb: Vec<Node> = md.nbrs[i].iter().copied().filter(|x| live(&alive, x)).collect();
        if nb.len() > MAX_NBRS {
            continue;
        }
        let clique = (0..nb.len()).all(|a| (a + 1..nb.len()).all(|c| md.joined(nb[a], nb[c])));
        if !clique {
            continue;
        }
        alive[i] = false;
        removed.push(i);
        for x in nb {
            if let Node::R(j) = x {
                if cand[j as usize] && alive[j as usize] {
                    stack.push(j as usize);
                }
            }
        }
    }
    // trim_final's rule (2): components of live routed items joined to routed items only (no pad, static copper or
    // fill), every item a candidate (not pinned, not human, not skipped), go whole
    let mut isl = vec![false; n];
    if fin {
        let mut seen = vec![false; n];
        for s in 0..n {
            if seen[s] || !alive[s] || md.net(Node::R(s as u32)) == 0 {
                continue;
            }
            seen[s] = true;
            let mut comp = vec![s];
            let mut free = true;
            let mut k = 0;
            while k < comp.len() {
                let i = comp[k];
                k += 1;
                free &= cand[i];
                for x in &md.nbrs[i] {
                    match *x {
                        Node::R(j) => {
                            let j = j as usize;
                            if alive[j] && !seen[j] {
                                seen[j] = true;
                                comp.push(j);
                            }
                        }
                        _ => free = false,
                    }
                }
            }
            if free {
                for &i in &comp {
                    alive[i] = false;
                    isl[i] = true;
                    removed.push(i);
                }
            }
        }
    }
    // partition of each touched net's static copper, before and after
    let mut st = Stats::default();
    let mut by_net: HashMap<NetId, Vec<usize>> = HashMap::new();
    for &i in &removed {
        by_net.entry(md.net(Node::R(i as u32))).or_default().push(i);
    }
    let mut net_items: HashMap<NetId, Vec<usize>> = HashMap::new();
    for i in 0..n {
        let net = md.net(Node::R(i as u32));
        if by_net.contains_key(&net) {
            net_items.entry(net).or_default().push(i);
        }
    }
    let partition = |items: &[usize], alive: &[bool]| -> Vec<usize> {
        let mut statics: Vec<Node> = items.iter().flat_map(|&i| md.nbrs[i].iter().copied().filter(|x| !matches!(x, Node::R(_)))).collect();
        statics.sort_unstable();
        statics.dedup();
        let k = items.len();
        let mut par: Vec<usize> = (0..k + statics.len()).collect();
        fn find(p: &mut [usize], mut i: usize) -> usize {
            while p[i] != i {
                p[i] = p[p[i]];
                i = p[i];
            }
            i
        }
        fn join(p: &mut [usize], a: usize, c: usize) {
            let (ra, rc) = (find(p, a), find(p, c));
            if ra != rc {
                p[ra.max(rc)] = ra.min(rc);
            }
        }
        let pos_r: HashMap<usize, usize> = items.iter().enumerate().map(|(a, &i)| (i, a)).collect();
        let pos_s = |x: &Node| statics.binary_search(x).ok().map(|s| k + s);
        for (a, &i) in items.iter().enumerate() {
            if !alive[i] {
                continue;
            }
            for x in &md.nbrs[i] {
                let c = match *x {
                    Node::R(j) if alive[j as usize] => pos_r.get(&(j as usize)).copied(),
                    Node::R(_) => None,
                    _ => pos_s(x),
                };
                if let Some(c) = c {
                    join(&mut par, a, c);
                }
            }
        }
        for (&(x, y), &v) in md.sadj.borrow().iter() {
            if v {
                if let (Some(a), Some(c)) = (pos_s(&x), pos_s(&y)) {
                    join(&mut par, a, c);
                }
            }
        }
        // each static's label: the first static of its block
        let mut first: HashMap<usize, usize> = HashMap::new();
        (0..statics.len())
            .map(|s| {
                let root = find(&mut par, k + s);
                *first.entry(root).or_insert(s)
            })
            .collect()
    };
    let all_alive = vec![true; n];
    let mut nets: Vec<NetId> = by_net.keys().copied().collect();
    nets.sort_unstable();
    for net in nets {
        let items = &net_items[&net];
        if partition(items, &all_alive) != partition(items, &alive) {
            for &i in &by_net[&net] {
                alive[i] = true;
            }
            st.reverted += 1;
            eprintln!("pcbr deadend: net {} partition changed; its items kept", net);
        } else {
            st.nets += 1;
        }
    }
    st.before = before;
    st.left = (0..n).filter(|&i| alive[i] && md.net(Node::R(i as u32)) != 0 && dangling(&alive, i)).count();
    if fin {
        st.islands = (0..n).filter(|&i| isl[i] && !alive[i]).count();
        st.pinned_outline = (0..n).filter(|&i| opin[i] && cand_s5[i] && alive[i] && dangling(&alive, i)).count();
    }
    // the result, indices remapped
    let mut out = r.clone();
    let mut tmap = vec![None; nt];
    out.tracks.clear();
    for (i, t) in r.tracks.iter().enumerate() {
        if alive[i] {
            tmap[i] = Some(out.tracks.len());
            out.tracks.push(t.clone());
        } else {
            st.tracks += 1;
        }
    }
    let mut vmap = vec![None; r.vias.len()];
    out.vias.clear();
    for (j, v) in r.vias.iter().enumerate() {
        if alive[nt + j] {
            vmap[j] = Some(out.vias.len());
            out.vias.push(v.clone());
        } else {
            st.vias += 1;
        }
    }
    out.vflash = r.vflash.iter().filter_map(|&(vi, m)| vmap.get(vi).copied().flatten().map(|x| (x, m))).collect();
    out.arcs = r
        .arcs
        .iter()
        .filter_map(|&(t0, k, mid)| {
            if (t0..t0 + k).all(|t| tmap.get(t).copied().flatten().is_some()) {
                tmap.get(t0).copied().flatten().map(|x| (x, k, mid))
            } else {
                None
            }
        })
        .collect();
    (out, st)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::board::Board;
    use crate::routes::{Track, Via};

    fn mm(x: f64, y: f64) -> Pt {
        Pt::new((x * 1e6).round() as i64, (y * 1e6).round() as i64)
    }
    fn tr(a: (f64, f64), b: (f64, f64), flags: &str) -> Track {
        Track { net: 1, layer: 0, pid: 0, width: 200_000, flags: flags.into(), a: mm(a.0, a.1), b: mm(b.0, b.1) }
    }
    fn via(p: (f64, f64)) -> Via {
        Via { net: 1, span: 0, p: mm(p.0, p.1), dia: 600_000, drill: 300_000, flags: "-".into() }
    }
    /// the FORMAT.md tiny board (net 1: F.Cu pads at (2, 4) and (8, 4) mm); `kind` = net 1's kind; `zone`: a fill of
    /// net 1 on F.Cu over (4, 5.5)-(6, 7.5) mm
    fn board(kind: char, zone: bool) -> Board {
        let mut s = include_str!("../../../examples/tiny/board.pcbr").replace("NET 1 N1 0 -1 S", &format!("NET 1 N1 0 -1 {}", kind));
        if zone {
            s = s.replace("END", "ZONE 0 1 0 0 200000 200000 solid 300000 250000 2\nZPOLY 0 1 4 4000000 5500000 6000000 5500000 6000000 7500000 4000000 7500000\nFILL 0 0 1 4 4000000 5500000 6000000 5500000 6000000 7500000 4000000 7500000\nEND");
        }
        Board::parse(&s).unwrap()
    }
    fn trim_of(b: &Board, r: &Routes) -> (Routes, Stats) {
        let chk = Checker::new(b.clone());
        let (out, st) = trim(&chk, r, &BTreeSet::new());
        assert_eq!(crate::opt::pad_groups(b, r), crate::opt::pad_groups(b, &out), "pad groups changed");
        assert_eq!(st.reverted, 0);
        (out, st)
    }

    /// A stub off the pad-to-pad route, its continuation and the via that ends it go (via first, then the tracks it
    /// held), and so does a via that joins nothing; the route stays.
    #[test]
    fn removes_dangling_chain_keeps_route() {
        let b = board('S', false);
        let mut r = Routes::new(b.hash, "t");
        r.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-"), tr((5.0, 4.0), (5.0, 6.0), "F"), tr((5.0, 6.0), (6.0, 6.0), "F")];
        r.vias = vec![via((6.0, 6.0)), via((3.0, 6.5))];
        r.vflash = vec![(1, 3)];
        let (out, st) = trim_of(&b, &r);
        assert_eq!(out.tracks, vec![r.tracks[0].clone()]);
        assert!(out.vias.is_empty() && out.vflash.is_empty());
        assert_eq!((st.tracks, st.vias, st.nets), (2, 2, 1));
        // nothing dangling: nothing changes
        let mut r2 = r.clone();
        r2.tracks.truncate(1);
        r2.vias.clear();
        r2.vflash.clear();
        let (out2, st2) = trim_of(&b, &r2);
        assert_eq!((out2, st2.tracks + st2.vias), (r2, 0));
    }

    /// A track with a free end that also carries a connection (it crosses pad 1 on its way from pad 0) stays: removing
    /// it would split pad 0 from pad 1. Human copper (flag H) stays too.
    #[test]
    fn keeps_cut_items_and_human_copper() {
        let b = board('S', false);
        let mut r = Routes::new(b.hash, "t");
        r.tracks = vec![tr((2.0, 4.0), (9.0, 4.0), "-"), tr((5.0, 6.0), (6.0, 6.0), "H")];
        let (out, st) = trim_of(&b, &r);
        assert_eq!(out.tracks, r.tracks);
        assert_eq!(st.tracks, 0);
    }

    /// Zone nets: a track with one end in its net's fill and the other in nothing stays (KiCad's refill may take it);
    /// the same copper of a signal net goes; a zone-net track away from the fill goes.
    #[test]
    fn zone_net_end_in_fill_kept() {
        let mk = |b: &Board| {
            let mut r = Routes::new(b.hash, "t");
            r.tracks = vec![tr((5.0, 6.5), (7.0, 6.5), "-"), tr((8.0, 6.5), (9.0, 6.5), "-")];
            r
        };
        let bz = board('Z', true);
        let (out, st) = trim_of(&bz, &mk(&bz));
        assert_eq!(out.tracks, vec![mk(&bz).tracks[0].clone()]);
        assert_eq!(st.tracks, 1);
        let bs = board('S', true);
        let (out, st) = trim_of(&bs, &mk(&bs));
        assert!(out.tracks.is_empty(), "{:?}", out.tracks);
        assert_eq!(st.tracks, 2);
    }

    /// PCBR_DRCFIX_CN (H22, U3 row 10: an F.Cu GND track 50 um off the ball centres crosses the row's balls between
    /// its ends; KiCad 9 joins it to each, the anchor rule to none of those, and the trim took it). A
    /// track that crosses pads 0 and 1 with its ends and the pad centres outside each other's copper: off, it joins
    /// nothing and goes (9e5c0a1); on, it joins both pads and stays (they are not joined to each other). A stub over pad
    /// 0 alone still goes with the switch on.
    #[test]
    fn cn_track_across_pads_mid_segment() {
        let b = board('S', false);
        let mut r = Routes::new(b.hash, "t");
        // pads: 1.0 x 0.6 mm at (2, 4) and (8, 4); the track's copper spans y 4.15..4.35 (the centres 0.25 mm away),
        // the stub's y 3.65..3.85 under pad 0
        r.tracks = vec![tr((1.0, 4.25), (9.0, 4.25), "-"), tr((1.0, 3.75), (3.0, 3.75), "-")];
        let run = |cn: bool| {
            let mut chk = Checker::new(b.clone());
            chk.set_drcfix_cn(cn);
            let (out, st) = trim(&chk, &r, &BTreeSet::new());
            assert_eq!(st.reverted, 0);
            (out, st)
        };
        let (off, st_off) = run(false);
        assert!(off.tracks.is_empty(), "{:?}", off.tracks);
        assert_eq!(st_off.tracks, 2);
        let (on, st_on) = run(true);
        assert_eq!(on.tracks, vec![r.tracks[0].clone()]);
        assert_eq!(st_on.tracks, 1);
        // the stub alone over pad 0: gone either way
        let mut r1 = r.clone();
        r1.tracks.remove(0);
        let mut chk = Checker::new(b.clone());
        chk.set_drcfix_cn(true);
        let (o1, s1) = trim(&chk, &r1, &BTreeSet::new());
        assert!(o1.tracks.is_empty() && s1.tracks == 1, "{:?}", o1.tracks);
    }

    /// the tiny board with a zone of net 1 on F.Cu whose outline is (4, 5.5)-(6, 7.5) mm and that has no fill in our
    /// model (KiCad fills it at sign-off)
    fn board_outline(kind: char) -> Board {
        let s = include_str!("../../../examples/tiny/board.pcbr").replace("NET 1 N1 0 -1 S", &format!("NET 1 N1 0 -1 {}", kind)).replace(
            "END",
            "ZONE 0 1 0 0 200000 200000 solid 300000 250000 2\nZPOLY 0 1 4 4000000 5500000 6000000 5500000 6000000 7500000 4000000 7500000\nEND",
        );
        Board::parse(&s).unwrap()
    }
    fn final_of(b: &Board, r: &Routes) -> (Routes, Stats) {
        let chk = Checker::new(b.clone());
        let (out, st) = trim_final(&chk, r, &BTreeSet::new());
        assert_eq!(crate::opt::pad_groups(b, r), crate::opt::pad_groups(b, &out), "pad groups changed");
        assert_eq!(st.reverted, 0);
        (out, st)
    }

    /// PCBR_TRIM_FINAL rule (1): a signal-net stub with one end in its own zone's outline (no fill in our model) goes
    /// under the S5 trim and stays under the final trim (KiCad's refill may join it); a stub away from the outline goes
    /// under both; a zone-net stub in its fill stays under both (the S5 rule).
    #[test]
    fn final_pins_copper_in_own_zone_outline() {
        let b = board_outline('S');
        let mut r = Routes::new(b.hash, "t");
        r.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-"), tr((5.0, 6.5), (7.0, 6.5), "-"), tr((8.0, 6.5), (9.0, 6.5), "-")];
        let (s5, st5) = trim_of(&b, &r);
        assert_eq!(s5.tracks, vec![r.tracks[0].clone()]);
        assert_eq!(st5.tracks, 2);
        let (fo, stf) = final_of(&b, &r);
        assert_eq!(fo.tracks, vec![r.tracks[0].clone(), r.tracks[1].clone()]);
        assert_eq!((stf.tracks, stf.pinned_outline, stf.islands), (1, 1, 0));
        // 9 um outside the outline: pinned (margin 10 um); 11 um: goes
        let mut r9 = r.clone();
        r9.tracks[1] = tr((6.109, 6.5), (7.0, 6.5), "-");
        assert_eq!(final_of(&b, &r9).0.tracks.len(), 2);
        let mut r11 = r.clone();
        r11.tracks[1] = tr((6.111, 6.5), (7.0, 6.5), "-");
        assert_eq!(final_of(&b, &r11).0.tracks.len(), 1);
        // a zone net with a fill: the S5 pin holds in both modes
        let bz = board('Z', true);
        let mut rz = Routes::new(bz.hash, "t");
        rz.tracks = vec![tr((5.0, 6.5), (7.0, 6.5), "-")];
        assert_eq!(trim_of(&bz, &rz).0.tracks.len(), 1);
        assert_eq!(final_of(&bz, &rz).0.tracks.len(), 1);
    }

    /// PCBR_TRIM_FINAL rule (2): a closed triangle of net 1 joined to nothing but itself has no free end, so the S5
    /// trim keeps it; the final trim removes it whole. The same triangle with a corner in the zone outline stays, and
    /// one joined to a pad (a track from pad 0 into it) is no island.
    #[test]
    fn final_removes_islands_only() {
        let b = board('S', false);
        let tri = |dx: f64, dy: f64| {
            vec![tr((3.0 + dx, 6.5 + dy), (4.0 + dx, 6.5 + dy), "-"), tr((4.0 + dx, 6.5 + dy), (3.5 + dx, 7.5 + dy), "-"), tr((3.5 + dx, 7.5 + dy), (3.0 + dx, 6.5 + dy), "-")]
        };
        let mut r = Routes::new(b.hash, "t");
        r.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-")];
        r.tracks.extend(tri(0.0, 0.0));
        let (s5, st5) = trim_of(&b, &r);
        assert_eq!((s5.tracks.len(), st5.tracks), (4, 0));
        let (fo, stf) = final_of(&b, &r);
        assert_eq!(fo.tracks, vec![r.tracks[0].clone()]);
        assert_eq!((stf.tracks, stf.islands), (3, 3));
        // a corner inside the zone outline (4..6 x 5.5..7.5 mm): pinned, the island stays
        let bo = board_outline('S');
        let mut ro = Routes::new(bo.hash, "t");
        ro.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-")];
        ro.tracks.extend(tri(1.0, 0.0));
        assert_eq!(final_of(&bo, &ro).0.tracks.len(), 4);
        // joined to pad 0 through a track: not an island, and nothing dangles
        let mut rp = r.clone();
        rp.tracks.push(tr((2.0, 4.0), (3.0, 6.5), "-"));
        let (fp, stp) = final_of(&b, &rp);
        assert_eq!((fp.tracks.len(), stp.islands), (5, 0));
        // a floating via on its own (joined to nothing): dangling, gone in both modes
        let mut rv = Routes::new(b.hash, "t");
        rv.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-")];
        rv.vias = vec![via((5.0, 6.5))];
        assert!(trim_of(&b, &rv).0.vias.is_empty() && final_of(&b, &rv).0.vias.is_empty());
    }

    /// With no zone outline near the copper and no island, trim_final is trim (the dangling chain and the cut / human
    /// items of the tests above).
    #[test]
    fn final_equals_trim_without_zones_or_islands() {
        let b = board('S', false);
        let mut r = Routes::new(b.hash, "t");
        r.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-"), tr((5.0, 4.0), (5.0, 6.0), "F"), tr((5.0, 6.0), (6.0, 6.0), "F")];
        r.vias = vec![via((6.0, 6.0)), via((3.0, 6.5))];
        r.vflash = vec![(1, 3)];
        let (a, sa) = trim_of(&b, &r);
        let (f, sf) = final_of(&b, &r);
        assert_eq!((a, sa.tracks, sa.vias), (f, sf.tracks, sf.vias));
        let mut r2 = Routes::new(b.hash, "t");
        r2.tracks = vec![tr((2.0, 4.0), (9.0, 4.0), "-"), tr((5.0, 6.0), (6.0, 6.0), "H")];
        assert_eq!(trim_of(&b, &r2).0, final_of(&b, &r2).0);
    }

    /// The invariant on random copper (a fixed LCG, 200 cases of up to 14 tracks and 4 vias of net 1 on both layers
    /// of the tiny board): opt::deadend_final never changes a net's pad groups (our topology), returns a subset of the
    /// input, and removes nothing joined to a pad when the input has no free end and no island (it is then the input).
    #[test]
    fn final_keeps_pad_groups_random() {
        let b = board('S', false);
        let bo = board_outline('S');
        let mut s: u64 = 0x2545_f491_4f6c_dd1d;
        let mut rnd = |m: u64| {
            s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            (s >> 33) % m
        };
        let mut removed_any = 0;
        for case in 0..200 {
            let bb = if case % 2 == 0 { &b } else { &bo };
            let mut r = Routes::new(bb.hash, "t");
            let nt = 1 + rnd(14) as usize;
            let pt = |rnd: &mut dyn FnMut(u64) -> u64| (1.0 + rnd(17) as f64 * 0.5, 1.0 + rnd(13) as f64 * 0.5);
            for _ in 0..nt {
                let (a, c) = (pt(&mut rnd), pt(&mut rnd));
                if a == c {
                    continue;
                }
                let mut t = tr(a, c, "-");
                t.layer = rnd(2) as LayerId;
                r.tracks.push(t);
            }
            for _ in 0..rnd(5) {
                r.vias.push(via(pt(&mut rnd)));
            }
            let chk = Checker::new(bb.clone());
            let (out, st) = crate::opt::deadend_final(&chk, &r);
            assert_eq!(crate::opt::pad_groups(bb, &r), crate::opt::pad_groups(bb, &out), "case {}", case);
            assert!(out.tracks.iter().all(|t| r.tracks.contains(t)) && out.vias.iter().all(|v| r.vias.contains(v)), "case {}", case);
            if !st.dropped {
                assert_eq!(r.tracks.len() - out.tracks.len() + r.vias.len() - out.vias.len(), st.tracks + st.vias, "case {}", case);
            }
            removed_any += st.tracks + st.vias;
        }
        assert!(removed_any > 0);
    }

    /// `pcbr opt` under the switch: a fixed (flag F) stub that S5's cleanup leaves goes at the end (STAT
    /// deadend_tracks); switch off: kept, and no deadend STAT.
    #[test]
    fn opt_run_trims_fixed_stub() {
        let b = board('S', false);
        let mut r = Routes::new(b.hash, "detail");
        r.tracks = vec![tr((2.0, 4.0), (8.0, 4.0), "-"), tr((5.0, 4.0), (5.0, 6.0), "F")];
        let st = |o: &Routes, k: &str| o.stats.iter().find(|(a, _)| a == k).map(|(_, v)| v.clone());
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        let on = crate::opt::run(&mut c, &r, &crate::StageOpts::default());
        assert!(on.tracks.iter().all(|t| t.flags != "F"), "{:?}", on.tracks);
        assert_eq!(st(&on, "deadend_tracks").as_deref(), Some("1"));
        let off = crate::opt::run(&mut Checker::new(b.clone()), &r, &crate::StageOpts::default());
        assert!(off.tracks.iter().any(|t| t.flags == "F"), "{:?}", off.tracks);
        assert!(st(&off, "deadend_tracks").is_none());
    }
}
