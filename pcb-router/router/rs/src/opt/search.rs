//! Small octilinear A* used inside S5 (bridge removal, branch re-attachment, capped re-route).
//! Lattice anchored at the start point, pitch from the net's profile; every move passes the exact
//! checker (`legal_segment`, `legal_via`); the goal is reached by a final legal direct segment or
//! dogleg from a lattice node. The found path is pulled tight before it is returned. Owner: D.
use super::geo::{elen, oct_dist, oct_links};
use super::pulltight::pull_points;
use super::topo::Work;
use crate::board::{LayerId, NetId, ProfId, SpanId};
use crate::geom::{BBox, Pt};
use crate::index::ItemId;
use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap};

const DIRS: [(i64, i64); 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];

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

/// One search problem.
pub struct Query<'q> {
    pub net: NetId,
    /// routing profile per layer (None = layer not allowed)
    pub prof: Vec<Option<ProfId>>,
    /// via span for layer changes (None = no vias)
    pub span: Option<SpanId>,
    pub via_cost: f64,
    pub start: (LayerId, Pt),
    /// goal points with their layer
    pub goals: &'q [(LayerId, Pt)],
    pub window: BBox,
    pub max_exp: usize,
    /// give up when g exceeds this (nm)
    pub max_g: f64,
    /// lattice pitch (nm); 0 = from the profiles
    pub pitch: i64,
}

/// Base lattice pitch of a set of profiles: (w + c) / 2 floored to 5 um.
pub fn base_pitch(w: &Work, prof: &[Option<ProfId>]) -> i64 {
    prof.iter()
        .flatten()
        .map(|&p| {
            let pr = &w.chk.board.profiles[p as usize];
            ((pr.width + pr.clr) / 2 / 5000 * 5000).max(25_000)
        })
        .min()
        .unwrap_or(100_000)
}

/// Pitches to try, coarse to fine: the largest divisor-pitch <= p0 of the 1.27 mm (0.05 in) and
/// 0.5 mm placement grids (a lattice anchored at a pad centre then passes through the channel
/// centres between pads on that grid), then p0 / 2.
pub fn pitch_ladder(p0: i64) -> Vec<i64> {
    let mut v = Vec::new();
    for grid in [1_270_000i64, 500_000] {
        let mut k = 1;
        while k < 4096 {
            if grid % k == 0 && grid / k <= p0 && grid / k >= 20_000 {
                v.push(grid / k);
                break;
            }
            k += 1;
        }
    }
    v.push((p0 / 2 / 5000 * 5000).max(20_000));
    let mut out: Vec<i64> = Vec::new();
    for p in v {
        if !out.contains(&p) {
            out.push(p);
        }
    }
    out
}

/// Path as (layer, point) list; consecutive entries on different layers at the same point = via.
pub fn astar(w: &Work, q: &Query) -> Option<Vec<(LayerId, Pt)>> {
    let pitch = if q.pitch > 0 { q.pitch } else { base_pitch(w, &q.prof) };
    let o = q.start.1;
    let pos = |ix: i32, iy: i32| Pt::new(o.x + ix as i64 * pitch, o.y + iy as i64 * pitch);
    let h = |l: LayerId, p: Pt| -> f64 {
        let mut best = f64::INFINITY;
        for &(gl, g) in q.goals {
            let d = oct_dist(p, g) + if gl != l { q.via_cost } else { 0.0 };
            if d < best {
                best = d;
            }
        }
        best
    };
    let reach = 2 * pitch + pitch / 2;
    let mut gmap: HashMap<(u8, i32, i32), (f64, (u8, i32, i32), bool)> = HashMap::new();
    let mut heap = BinaryHeap::new();
    let k0 = (q.start.0, 0, 0);
    gmap.insert(k0, (0.0, k0, false));
    heap.push(Open { f: h(q.start.0, o), g: 0.0, key: k0 });
    let mut exp = 0usize;
    while let Some(Open { g, key, .. }) = heap.pop() {
        let (l, ix, iy) = key;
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
        if exp > q.max_exp || g > q.max_g {
            if super::endgame::dbg() {
                eprintln!("astar net {} stop: exp {} g {:.0} max_g {:.0}", q.net, exp, g, q.max_g);
            }
            return None;
        }
        let p = pos(ix, iy);
        let Some(pid) = q.prof[l as usize] else { continue };
        // goal test: exact hit or a final legal link
        for &(gl, gp) in q.goals {
            if gl != l || (gp.x - p.x).abs() > reach || (gp.y - p.y).abs() > reach {
                continue;
            }
            let tail: Option<Vec<Pt>> = if gp == p {
                Some(vec![p])
            } else {
                oct_links(p, gp).into_iter().find(|c| c.windows(2).all(|s| w.seg_ok(pid as i32, l, s[0], s[1], q.net)))
            };
            if let Some(tail) = tail {
                if g + super::geo::poly_len(&tail) > q.max_g {
                    continue;
                }
                // reconstruct
                let mut rev = Vec::new();
                let mut k = key;
                loop {
                    rev.push((k.0, pos(k.1, k.2)));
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
                return Some(rev);
            }
        }
        // moves
        for (dx, dy) in DIRS {
            let (nx, ny) = (ix + dx as i32, iy + dy as i32);
            let np = pos(nx, ny);
            if np.x < q.window.x0 || np.x > q.window.x1 || np.y < q.window.y0 || np.y > q.window.y1 {
                continue;
            }
            let nk = (l, nx, ny);
            let ng = g + elen(p, np);
            if let Some(&(gb, _, _)) = gmap.get(&nk) {
                if gb <= ng + 1e-6 {
                    continue;
                }
            }
            if !w.seg_ok(pid as i32, l, p, np, q.net) {
                continue;
            }
            gmap.insert(nk, (ng, key, false));
            heap.push(Open { f: ng + h(l, np), g: ng, key: nk });
        }
        if let Some(sp) = q.span {
            let s = &w.chk.board.spans[sp as usize];
            for l2 in s.top..=s.bot {
                if l2 == l || q.prof[l2 as usize].is_none() {
                    continue;
                }
                let nk = (l2, ix, iy);
                let ng = g + q.via_cost;
                if let Some(&(gb, _, _)) = gmap.get(&nk) {
                    if gb <= ng + 1e-6 {
                        continue;
                    }
                }
                // DRCFIX: a via of the net already at p joining l and l2 is used as it is (commit_path adds none)
                let reuse = w.chk.drcfix() && w.chk.coloc_same_net(q.net, sp, p, l, l2, None) == Some(true);
                if !reuse && !w.legal_via(pid, sp, p, q.net).is_empty() {
                    continue;
                }
                gmap.insert(nk, (ng, key, false));
                heap.push(Open { f: ng + h(l2, p), g: ng, key: nk });
            }
        }
    }
    if super::endgame::dbg() {
        eprintln!("astar net {} exhausted after {} expansions (pitch {})", q.net, exp, pitch);
    }
    None
}

/// Commit a found path: segments per layer run (pulled tight), vias at layer changes.
/// Returns the ids added, or None (nothing added) if a via cannot be placed.
pub fn commit_path(w: &mut Work, net: NetId, prof: &[Option<ProfId>], span: Option<SpanId>, path: &[(LayerId, Pt)]) -> Option<Vec<ItemId>> {
    let mut runs: Vec<(LayerId, Vec<Pt>)> = Vec::new();
    for &(l, p) in path {
        match runs.last_mut() {
            Some((rl, pts)) if *rl == l => pts.push(p),
            _ => runs.push((l, vec![p])),
        }
    }
    let mut added = Vec::new();
    for (i, (l, pts)) in runs.iter().enumerate() {
        let pid = prof[*l as usize]?;
        let pts = pull_points(w, net, pid as i32, *l, pts);
        for s in pts.windows(2) {
            if s[0] != s[1] {
                added.push(w.add_seg(pid, *l, s[0], s[1], net, "-"));
            }
        }
        if i + 1 < runs.len() {
            let p = *pts.last().unwrap();
            // DRCFIX: the layer change goes through a via of the net already at p (astar's reuse): no second drill
            if let Some(sp) = span.filter(|_| w.chk.drcfix()) {
                if w.chk.coloc_same_net(net, sp, p, *l, runs[i + 1].0, None) == Some(true) {
                    continue;
                }
            }
            match span.and_then(|sp| w.add_via(sp, p, net, "-")) {
                Some(id) => added.push(id),
                None => {
                    for id in added {
                        w.remove(id);
                    }
                    return None;
                }
            }
        }
    }
    Some(added)
}

/// Length of a committed set of items (segments only).
pub fn items_len(w: &Work, ids: &[ItemId]) -> f64 {
    ids.iter()
        .filter_map(|&id| w.chk.routed.get(id))
        .map(|it| match it.geom {
            crate::index::RoutedGeom::Seg { a, b, .. } => elen(a, b),
            _ => 0.0,
        })
        .sum()
}

/// Connect `pts` (all on `layer`) into one tree on that layer, sequentially by nearest point,
/// within total length `max_len`. Transactional: on failure nothing is added.
pub fn connect_points(w: &mut Work, net: NetId, layer: LayerId, pts: &[Pt], max_len: f64) -> Option<Vec<ItemId>> {
    let nl = w.chk.board.layers.len();
    let mut prof = vec![None; nl];
    prof[layer as usize] = Some(w.chk.board.default_profile(net, layer)?);
    let mut tree: Vec<Pt> = vec![pts[0]];
    let mut added: Vec<ItemId> = Vec::new();
    let mut total = 0.0;
    let mut bb = BBox::EMPTY;
    for &p in pts {
        bb.add_pt(p);
    }
    let window = bb.inflate(5_000_000);
    for &p in &pts[1..] {
        let goals: Vec<(LayerId, Pt)> = tree.iter().map(|&t| (layer, t)).collect();
        let mut found = None;
        for pitch in pitch_ladder(base_pitch(w, &prof)) {
            let q = Query { net, prof: prof.clone(), span: None, via_cost: 0.0, start: (layer, p), goals: &goals, window, max_exp: 20_000, max_g: max_len - total, pitch };
            found = astar(w, &q);
            if found.is_some() {
                break;
            }
        }
        let ok = found.and_then(|path| commit_path(w, net, &prof, None, &path));
        match ok {
            Some(ids) => {
                total += items_len(w, &ids);
                for &id in &ids {
                    if let Some(it) = w.chk.routed.get(id) {
                        if let crate::index::RoutedGeom::Seg { a, b, .. } = it.geom {
                            tree.push(a);
                            tree.push(b);
                        }
                    }
                }
                added.extend(ids);
                if total > max_len {
                    for id in added {
                        w.remove(id);
                    }
                    return None;
                }
            }
            None => {
                for id in added {
                    w.remove(id);
                }
                return None;
            }
        }
    }
    Some(added)
}
