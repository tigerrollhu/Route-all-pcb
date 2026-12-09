//! S5 pass 7, negotiated variant (ARCH §4.5 pass 7 with the §1.5 negotiation): on a small board
//! whose via count is above the human's, every routable net is ripped and the board is routed
//! again with the other nets' copper soft: a move that conflicts only with routed copper of other
//! nets costs a present-sharing penalty plus a history term on its cell (PathFinder); static and
//! rule conflicts stay hard. The nets in conflict are routed again with a rising present factor
//! until no two nets conflict. Sequential routing with every other net hard never finds the
//! arrangements in which one net detours so that another stays on one layer; negotiation can. The
//! result is pulled tight and kept only if the end-game potential drops. Owner: D.
use super::geo::{elen, oct_dist, oct_links, simplify};
use super::topo::Work;
use super::viaelim::{restore, rip, Saved};
use crate::board::{layer_bit, LayerId, NetId, ProfId, SpanId};
use crate::check::{Conflict, Rel};
use crate::geom::{BBox, Pt};
use crate::index::RoutedGeom;
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap, HashSet};

const DIRS: [(i64, i64); 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];
/// present-sharing penalty per conflicting item at factor 1 (nm)
const PEN: f64 = 1_000_000.0;

#[derive(Clone, Copy, PartialEq)]
struct Open {
    f: f64,
    g: f64,
    key: (u8, i32, i32),
}
impl Eq for Open {}
impl Ord for Open {
    fn cmp(&self, o: &Self) -> Ordering {
        o.f.partial_cmp(&self.f).unwrap_or(Ordering::Equal).then_with(|| self.g.partial_cmp(&o.g).unwrap_or(Ordering::Equal))
    }
}
impl PartialOrd for Open {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}

struct Neg {
    hist: HashMap<(u8, i64, i64), f64>,
    pres: f64,
    cell: i64,
}

impl Neg {
    fn key(&self, l: LayerId, p: Pt) -> (u8, i64, i64) {
        (l as u8, p.x.div_euclid(self.cell), p.y.div_euclid(self.cell))
    }
    fn h(&self, l: LayerId, a: Pt, b: Pt) -> f64 {
        let m = Pt::new((a.x + b.x) / 2, (a.y + b.y) / 2);
        *self.hist.get(&self.key(l, m)).unwrap_or(&0.0)
    }
    /// None if a hard conflict, else the penalty of the soft ones
    fn pen(&self, cs: &[Conflict]) -> Option<f64> {
        // DRCFIX: a co-located drill is not negotiable (a same-net one stays whoever rips)
        if cs.iter().any(|c| c.is_hard() || matches!(c, Conflict::Routed(_, Rel::Colocated))) {
            return None;
        }
        let ids: HashSet<_> = cs.iter().filter_map(|c| c.routed_id()).collect();
        Some(self.pres * PEN * ids.len() as f64)
    }
    /// `pen` of a via of `net`; DRCFIX (H19): hole-to-hole with a via of the net itself is not negotiable either (KiCad
    /// checks hole_to_hole whatever the nets, and `conflicts` never rips the own net)
    fn pen_via(&self, w: &Work, net: NetId, cs: &[Conflict]) -> Option<f64> {
        if w.chk.drcfix() && cs.iter().any(|c| matches!(c, Conflict::Routed(id, Rel::HoleToHole) if w.chk.routed.get(*id).is_some_and(|it| it.net == net))) {
            return None;
        }
        self.pen(cs)
    }
}

#[allow(clippy::too_many_arguments)]
fn soft_astar(w: &Work, neg: &Neg, net: NetId, prof: &[Option<ProfId>], span: Option<SpanId>, lam: f64, start: (LayerId, Pt), goals: &[(LayerId, Pt)], window: BBox, max_exp: usize, pitch: i64) -> Option<(f64, Vec<(LayerId, Pt)>)> {
    let o = start.1;
    let pos = |ix: i32, iy: i32| Pt::new(o.x + ix as i64 * pitch, o.y + iy as i64 * pitch);
    let hf = |l: LayerId, p: Pt| -> f64 {
        let mut best = f64::INFINITY;
        for &(gl, g) in goals {
            let d = oct_dist(p, g) + if gl != l { lam } else { 0.0 };
            if d < best {
                best = d;
            }
        }
        best
    };
    let reach = 2 * pitch + pitch / 2;
    let mut gmap: HashMap<(u8, i32, i32), (f64, (u8, i32, i32), bool)> = HashMap::new();
    let mut heap = BinaryHeap::new();
    let k0 = (start.0 as u8, 0, 0);
    gmap.insert(k0, (0.0, k0, false));
    heap.push(Open { f: hf(start.0, o), g: 0.0, key: k0 });
    let mut exp = 0usize;
    while let Some(Open { g, key, .. }) = heap.pop() {
        if let Some(&(gb, _, closed)) = gmap.get(&key) {
            if closed || g > gb + 1e-6 {
                continue;
            }
        }
        if let Some(e) = gmap.get_mut(&key) {
            e.2 = true;
        }
        exp += 1;
        w.count_pops(1);
        if exp > max_exp {
            return None;
        }
        let (l8, ix, iy) = key;
        let l = l8 as LayerId;
        let p = pos(ix, iy);
        let Some(pid) = prof[l as usize] else { continue };
        for &(gl, gp) in goals {
            if gl != l || (gp.x - p.x).abs() > reach || (gp.y - p.y).abs() > reach {
                continue;
            }
            let mut tail: Option<(f64, Vec<Pt>)> = None;
            if gp == p {
                tail = Some((0.0, vec![p]));
            } else {
                for c in oct_links(p, gp) {
                    let mut cost = 0.0;
                    let mut ok = true;
                    for s in c.windows(2) {
                        match neg.pen(&w.legal_segment(pid, l, s[0], s[1], net)) {
                            Some(pe) => cost += elen(s[0], s[1]) * (1.0 + neg.h(l, s[0], s[1])) + pe,
                            None => {
                                ok = false;
                                break;
                            }
                        }
                    }
                    if ok {
                        tail = Some((cost, c));
                        break;
                    }
                }
            }
            if let Some((tc, tail)) = tail {
                let mut rev = Vec::new();
                let mut k = key;
                loop {
                    rev.push((k.0 as LayerId, pos(k.1, k.2)));
                    let par = gmap[&k].1;
                    if par == k {
                        break;
                    }
                    k = par;
                }
                rev.reverse();
                for &t in &tail[1..] {
                    rev.push((l, t));
                }
                return Some((g + tc, rev));
            }
        }
        for (dx, dy) in DIRS {
            let (nx, ny) = (ix + dx as i32, iy + dy as i32);
            let np = pos(nx, ny);
            if np.x < window.x0 || np.x > window.x1 || np.y < window.y0 || np.y > window.y1 {
                continue;
            }
            let nk = (l8, nx, ny);
            let base = g + elen(p, np);
            if let Some(&(gb, _, _)) = gmap.get(&nk) {
                if gb <= base + 1e-6 {
                    continue;
                }
            }
            let Some(pe) = neg.pen(&w.legal_segment(pid, l, p, np, net)) else { continue };
            let ng = g + elen(p, np) * (1.0 + neg.h(l, p, np)) + pe;
            if let Some(&(gb, _, _)) = gmap.get(&nk) {
                if gb <= ng + 1e-6 {
                    continue;
                }
            }
            gmap.insert(nk, (ng, key, false));
            heap.push(Open { f: ng + hf(l, np), g: ng, key: nk });
        }
        if let Some(sp) = span {
            let s = &w.chk.board.spans[sp as usize];
            for l2 in s.top..=s.bot {
                if l2 == l || prof[l2 as usize].is_none() {
                    continue;
                }
                let nk = (l2 as u8, ix, iy);
                // DRCFIX: a via of the net already at p joining l and l2 is used as it is (route_soft adds none)
                let reuse = w.chk.drcfix() && w.chk.coloc_same_net(net, sp, p, l, l2, None) == Some(true);
                let Some(pe) = (if reuse { Some(0.0) } else { neg.pen_via(w, net, &w.legal_via(pid, sp, p, net)) }) else { continue };
                let ng = g + lam + pe;
                if let Some(&(gb, _, _)) = gmap.get(&nk) {
                    if gb <= ng + 1e-6 {
                        continue;
                    }
                }
                gmap.insert(nk, (ng, key, false));
                heap.push(Open { f: ng + hf(l2, p), g: ng, key: nk });
            }
        }
    }
    None
}

/// Route `net` (no copper) as a tree, nearest pad first, with soft foreign copper.
fn route_soft(w: &mut Work, neg: &Neg, net: NetId, lam: f64, max_exp: usize) -> bool {
    let b = &w.chk.board;
    let sig = b.signal_layers();
    let mut prof = vec![None; b.layers.len()];
    for &l in &sig {
        prof[l as usize] = b.default_profile(net, l);
    }
    let span = if b.spans.is_empty() || b.nets[net as usize].vcap == 0 { None } else { Some(0u32) };
    let stride = prof.iter().flatten().map(|&p| (b.profiles[p as usize].width + b.profiles[p as usize].clr) / 2).max().unwrap_or(200_000).max(25_000);
    let ext = b.extent.inflate(1_000_000);
    let pads: Vec<(Pt, Vec<LayerId>)> = b.net_pads[net as usize]
        .iter()
        .map(|&p| {
            let pd = &b.pads[p as usize];
            let cl = super::topo::conn_layers(pd);
            (pd.pos, sig.iter().copied().filter(|&l| cl & layer_bit(l) != 0 && prof[l as usize].is_some()).collect())
        })
        .filter(|(_, ls): &(Pt, Vec<LayerId>)| !ls.is_empty())
        .collect();
    if pads.len() < 2 {
        return false;
    }
    let p0 = super::search::base_pitch(w, &prof);
    let mut done = vec![false; pads.len()];
    done[0] = true;
    for _ in 1..pads.len() {
        let mut goals: Vec<(LayerId, Pt)> = Vec::new();
        for &l in &sig {
            goals.extend(super::reattach::tree_points(w, net, l, stride, pads[0].0, f64::INFINITY));
        }
        for (k, (p, ls)) in pads.iter().enumerate() {
            if done[k] {
                for &l in ls {
                    goals.push((l, *p));
                }
            }
        }
        let mut best_k = None;
        let mut best_d = f64::INFINITY;
        for (k, (p, _)) in pads.iter().enumerate() {
            if done[k] {
                continue;
            }
            for &(_, g) in &goals {
                let d = oct_dist(*p, g);
                if d < best_d {
                    best_d = d;
                    best_k = Some(k);
                }
            }
        }
        let Some(k) = best_k else { return false };
        let (pp, ref pls) = pads[k];
        let mut best: Option<(f64, Vec<(LayerId, Pt)>)> = None;
        for pitch in super::search::pitch_ladder(p0) {
            for &l in pls {
                if let Some((c, path)) = soft_astar(w, neg, net, &prof, span, lam, (l, pp), &goals, ext, max_exp, pitch) {
                    if best.as_ref().map(|x| c < x.0).unwrap_or(true) {
                        best = Some((c, path));
                    }
                }
            }
            // a path with a layer change: a finer lattice may still find one without
            if best.as_ref().map(|b| b.1.windows(2).all(|s| s[0].0 == s[1].0)).unwrap_or(false) {
                break;
            }
        }
        let Some((_, path)) = best else { return false };
        let (el, ep) = *path.last().unwrap();
        super::reattach::split_at(w, net, el, ep);
        // commit raw (no pull: the copper may still conflict), collinear runs merged
        let mut i = 0;
        while i < path.len() {
            let l = path[i].0;
            let mut j = i;
            while j + 1 < path.len() && path[j + 1].0 == l {
                j += 1;
            }
            let run: Vec<Pt> = simplify(&path[i..=j].iter().map(|x| x.1).collect::<Vec<_>>());
            let Some(pid) = prof[l as usize] else { return false };
            for s in run.windows(2) {
                if s[0] != s[1] {
                    w.add_seg(pid, l, s[0], s[1], net, "-");
                }
            }
            if j + 1 < path.len() {
                let p = path[j].1;
                // DRCFIX: soft_astar's reuse of a via of the net already at p
                if let Some(sp) = span.filter(|_| w.chk.drcfix()) {
                    if w.chk.coloc_same_net(net, sp, p, l, path[j + 1].0, None) == Some(true) {
                        i = j + 1;
                        continue;
                    }
                }
                match span.and_then(|sp| w.add_via(sp, p, net, "-")) {
                    Some(_) => {}
                    None => return false,
                }
            }
            i = j + 1;
        }
        done[k] = true;
    }
    true
}

/// Nets whose routed copper conflicts with another net's; the history grows on the cells of the
/// conflicting items.
fn conflicts(w: &Work, nets: &[NetId], neg: &mut Neg) -> HashSet<NetId> {
    let mut bad = HashSet::new();
    for &n in nets {
        for &id in &w.by_net[n as usize] {
            let Some(it) = w.chk.routed.get(id) else { continue };
            let (cs, l, p) = match it.geom {
                RoutedGeom::Seg { layer, a, b } => {
                    if it.pid < 0 {
                        continue;
                    }
                    (w.legal_segment(it.pid as ProfId, layer, a, b, n), layer, Pt::new((a.x + b.x) / 2, (a.y + b.y) / 2))
                }
                RoutedGeom::Via { span, top, p, .. } => (w.legal_via(0, span, p, n), top, p),
            };
            let mut hit = false;
            for c in &cs {
                if let Some(oid) = c.routed_id() {
                    if let Some(o) = w.chk.routed.get(oid) {
                        if o.net != n {
                            bad.insert(o.net);
                            hit = true;
                        }
                    }
                }
            }
            if hit {
                bad.insert(n);
                *neg.hist.entry(neg.key(l, p)).or_insert(0.0) += 1.0;
            }
        }
    }
    bad
}

/// Negotiated re-route of `nets` with via price `lam`; true if the result is kept (`accept` is
/// asked once the board is legal again and every net complete), else everything is restored.
pub fn negotiate(w: &mut Work, nets: &[NetId], lam: f64, accept: &dyn Fn(&Work) -> bool, max_iter: usize) -> bool {
    let saved: Vec<Saved> = nets.iter().map(|&n| rip(w, n)).collect();
    let revert = |w: &mut Work, saved: &[Saved]| {
        for s in saved {
            restore(w, s);
        }
        false
    };
    let mut neg = Neg { hist: HashMap::new(), pres: 0.5, cell: 500_000 };
    let mut dirty: Vec<NetId> = nets.to_vec();
    let mut converged = false;
    for _iter in 0..max_iter {
        if w.late(0.85) {
            break;
        }
        for &n in &dirty {
            let ids = w.by_net[n as usize].clone();
            for id in ids {
                w.remove(id);
            }
            if !route_soft(w, &neg, n, lam, 20_000) {
                return revert(w, &saved);
            }
        }
        let bad = conflicts(w, nets, &mut neg);
        if bad.is_empty() {
            converged = true;
            break;
        }
        neg.pres *= 1.6;
        dirty = nets.iter().copied().filter(|n| bad.contains(n)).collect();
    }
    if !converged {
        return revert(w, &saved);
    }
    for &n in nets {
        super::pulltight::pull_net(w, n);
    }
    let ok = nets.iter().all(|&n| w.topo(n).groups() == 1) && accept(w);
    if !ok {
        return revert(w, &saved);
    }
    true
}
