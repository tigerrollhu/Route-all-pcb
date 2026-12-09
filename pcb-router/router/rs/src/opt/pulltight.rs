//! S5 pass 2: pull-tight (ARCH §4.5): per chain, greedy farthest legal octilinear shortcut
//! (direct segment or either dogleg), merge of collinear runs, then 45-degree corner chamfers
//! of maximal legal size (binary search, exact test per candidate). Chain end points (pads, vias,
//! junctions) never move. Every new segment passes `Checker::legal_segment`. Owner: D.
use super::geo::{elen, oct_dist, oct_links, oct_step, oct_vec, poly_len, simplify};
use super::topo::{Chain, NetTopo, Work};
use crate::board::{LayerId, NetId, ProfId};
use crate::geom::Pt;

/// Smallest chamfer worth a segment (nm of travel along each leg).
const MIN_CHAMFER: i64 = 10_000;
/// Longest look-ahead of the shortcut search (points).
const MAX_SPAN: usize = 400;

#[derive(Default, Debug, Clone, Copy)]
pub struct PullStats {
    pub chains: usize,
    pub gain: f64,
}

fn poly_ok(w: &Work, pid: i32, layer: LayerId, net: NetId, pts: &[Pt]) -> bool {
    pts.windows(2).all(|s| w.seg_ok(pid, layer, s[0], s[1], net))
}

/// Greedy farthest-shortcut string pulling.
fn shortcut(w: &Work, pid: i32, layer: LayerId, net: NetId, pts: &[Pt]) -> Vec<Pt> {
    let k = pts.len() - 1;
    let mut cum = vec![0.0; k + 1];
    for i in 0..k {
        cum[i + 1] = cum[i] + elen(pts[i], pts[i + 1]);
    }
    let mut out = vec![pts[0]];
    let mut i = 0;
    while i < k {
        let mut adv = false;
        let mut j = k.min(i + MAX_SPAN);
        while j >= i + 2 {
            let sub = cum[j] - cum[i];
            if oct_dist(pts[i], pts[j]) <= sub + 0.5 {
                for c in oct_links(pts[i], pts[j]) {
                    // a gain in length, or the same length with fewer segments
                    if poly_len(&c) >= sub - 0.5 && c.len() - 1 >= j - i {
                        continue;
                    }
                    if poly_ok(w, pid, layer, net, &c) {
                        out.extend_from_slice(&c[1..]);
                        i = j;
                        adv = true;
                        break;
                    }
                }
            }
            if adv {
                break;
            }
            j -= 1;
        }
        if !adv {
            out.push(pts[i + 1]);
            i += 1;
        }
    }
    simplify(&out)
}

/// One sweep of 45-degree chamfers over the corners of `pts`; true if anything changed.
fn chamfer(w: &Work, pid: i32, layer: LayerId, net: NetId, pts: &mut Vec<Pt>) -> bool {
    let mut any = false;
    let mut v = 1;
    while v + 1 < pts.len() {
        let (u, c, x) = (pts[v - 1], pts[v], pts[v + 1]);
        let (d1, n1) = oct_step(u, c);
        let (d2, n2) = oct_step(c, x);
        let e = (d1.0 + d2.0, d1.1 + d2.1);
        if e == (0, 0) {
            // reversal spike u -> c -> x: the copper of u -> x lies inside the old copper
            if u == x || w.seg_ok(pid, layer, u, x, net) {
                pts.remove(v);
                *pts = simplify(pts);
                any = true;
                v = 1;
                continue;
            }
            v += 1;
            continue;
        }
        if !oct_vec(e.0, e.1) {
            v += 1;
            continue;
        }
        let smax = n1.min(n2);
        let at = |s: i64| (Pt::new(c.x - s * d1.0, c.y - s * d1.1), Pt::new(c.x + s * d2.0, c.y + s * d2.1));
        let ok = |s: i64| {
            let (p, q) = at(s);
            w.seg_ok(pid, layer, p, q, net)
        };
        let mut lo = 0i64;
        if smax >= MIN_CHAMFER {
            if ok(smax) {
                lo = smax;
            } else if ok(MIN_CHAMFER) {
                lo = MIN_CHAMFER;
                let mut hi = smax;
                while hi - lo > 1000 {
                    let mid = lo + (hi - lo) / 2;
                    if ok(mid) {
                        lo = mid;
                    } else {
                        hi = mid;
                    }
                }
            }
        }
        if lo >= MIN_CHAMFER {
            let (p, q) = at(lo);
            let mut rep = Vec::with_capacity(2);
            if p != u {
                rep.push(p);
            }
            if q != x {
                rep.push(q);
            }
            pts.splice(v..v + 1, rep);
            any = true;
        }
        v += 1;
    }
    if any {
        *pts = simplify(pts);
    }
    any
}

/// Shortest legal polyline found from `pts` by shortcuts and chamfers (end points kept).
pub fn pull_points(w: &Work, net: NetId, pid: i32, layer: LayerId, pts: &[Pt]) -> Vec<Pt> {
    let mut pts = simplify(pts);
    if pts.len() < 3 {
        return pts;
    }
    for _ in 0..4 {
        let n0 = pts.len();
        let l0 = poly_len(&pts);
        pts = shortcut(w, pid, layer, net, &pts);
        let cut = chamfer(w, pid, layer, net, &mut pts);
        if !cut && pts.len() == n0 && (poly_len(&pts) - l0).abs() < 1.0 {
            break;
        }
    }
    pts
}

/// End margin inside the pad after a slide: the end point's 2 µm disc lies inside pad copper.
const SLIDE_MARGIN: i64 = 2_000;

/// Pad primitives (static ids on `layer`) and pad position at a chain end, if the end is a pad node
/// without a via.
fn end_pad(w: &Work, t: &NetTopo, layer: LayerId, p: Pt) -> Option<(Pt, Vec<usize>)> {
    let n = *t.node_of.get(&(layer, p))?;
    if t.node_via[n].is_some() || t.node_pads[n].is_empty() {
        return None;
    }
    let b = &w.chk.board;
    let mut prims = Vec::new();
    for &pid in &t.node_pads[n] {
        for &sid in &b.pads[pid as usize].cu {
            if b.statics[sid as usize].layers & crate::board::layer_bit(layer) != 0 {
                prims.push(sid as usize);
            }
        }
    }
    Some((b.pads[t.node_pads[n][0] as usize].pos, prims))
}

/// Move the start of `pts` (inside a pad) to the pad point that gives the shortest legal straight
/// octilinear approach to some later chain point. Returns the new polyline if it is shorter.
fn slide_start(w: &Work, net: NetId, pid: i32, layer: LayerId, pts: &[Pt], centre: Pt, prims: &[usize]) -> Option<Vec<Pt>> {
    let b = &w.chk.board;
    let inside = |p: Pt| prims.iter().any(|&s| super::geo::disc_in_shape(p, SLIDE_MARGIN, &b.statics[s].shape));
    let k = pts.len() - 1;
    let mut cum = vec![0.0; k + 1];
    for i in 0..k {
        cum[i + 1] = cum[i] + elen(pts[i], pts[i + 1]);
    }
    let mut best: Option<(f64, usize, Pt)> = None;
    const D8: [(i64, i64); 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];
    for j in 1..=k {
        let tgt = pts[j];
        for &(dx, dy) in &D8 {
            // ray tgt + s*(dx,dy), s >= 0, towards the pad: s_c = projection of the pad position
            let dot = (centre.x - tgt.x) * dx + (centre.y - tgt.y) * dy;
            let dd = dx * dx + dy * dy;
            if dot <= 0 {
                continue;
            }
            let sc = dot / dd;
            let at = |s: i64| Pt::new(tgt.x + s * dx, tgt.y + s * dy);
            if !inside(at(sc)) {
                continue;
            }
            let e = if inside(tgt) {
                tgt
            } else {
                let (mut lo, mut hi) = (0i64, sc);
                while hi - lo > 1 {
                    let mid = lo + (hi - lo) / 2;
                    if inside(at(mid)) {
                        hi = mid;
                    } else {
                        lo = mid;
                    }
                }
                at(hi)
            };
            let nl = elen(e, tgt);
            let gain = cum[j] - nl;
            if gain > best.map(|b| b.0).unwrap_or(1_000.0) && (e == tgt || w.seg_ok(pid, layer, e, tgt, net)) {
                best = Some((gain, j, e));
            }
        }
    }
    let (_, j, e) = best?;
    let mut out = Vec::with_capacity(k + 2 - j);
    if e != pts[j] {
        out.push(e);
    }
    out.extend_from_slice(&pts[j..]);
    if out.len() < 2 {
        return None;
    }
    Some(simplify(&out))
}

/// Pull one chain tight against the current copper; commits and returns the gain (nm).
fn pull_chain(w: &mut Work, net: NetId, ch: &Chain, t: &NetTopo) -> Option<f64> {
    if ch.fixed || ch.pid < 0 || ch.pts.len() < 2 {
        return None;
    }
    let before = poly_len(&ch.pts);
    let mut pts = pull_points(w, net, ch.pid, ch.layer, &ch.pts);
    // pad ends may move anywhere inside their pad (the end stays inside its copper)
    for end in 0..2 {
        let p = if end == 0 { pts[0] } else { *pts.last().unwrap() };
        let orig_end = if end == 0 { ch.pts[0] } else { *ch.pts.last().unwrap() };
        if let Some((c, prims)) = end_pad(w, t, ch.layer, orig_end) {
            let mut seq = pts.clone();
            if end == 1 {
                seq.reverse();
            }
            debug_assert_eq!(seq[0], p);
            if let Some(mut s) = slide_start(w, net, ch.pid, ch.layer, &seq, c, &prims) {
                if end == 1 {
                    s.reverse();
                }
                pts = pull_points(w, net, ch.pid, ch.layer, &s);
            }
        }
    }
    let after = poly_len(&pts);
    if after < before - 1.0 || pts.len() < ch.pts.len() {
        let ids: Vec<_> = ch.segs.iter().map(|&s| t.segs[s].id).collect();
        w.replace_polyline(&ids, &pts, ch.layer, ch.pid as ProfId, net, &ch.flags);
        Some(before - after)
    } else {
        None
    }
}
/// Pull every chain of one net (chains are segment-disjoint, so one topology serves them all).
pub fn pull_net(w: &mut Work, net: NetId) -> PullStats {
    let mut st = PullStats::default();
    let t = w.topo(net);
    for ch in t.chains() {
        if let Some(g) = pull_chain(w, net, &ch, &t) {
            st.chains += 1;
            st.gain += g;
        }
    }
    st
}

pub fn run(w: &mut Work) -> PullStats {
    let mut st = PullStats::default();
    for net in 1..w.chk.board.nets.len() as NetId {
        if w.by_net[net as usize].is_empty() {
            continue;
        }
        if w.late(0.85) {
            break;
        }
        let s = pull_net(w, net);
        st.chains += s.chains;
        st.gain += s.gain;
    }
    st
}
