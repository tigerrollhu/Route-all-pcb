//! S5 pass 6: copper-equivalent trim (ARCH §4.5, Amendment A5). For every track end that lies in
//! a pad of its own net on its layer (no via there), move the end along its segment to the
//! farthest point E' with disc(E', w/2 + 2 µm) inside one pad primitive; a segment that lies
//! wholly inside the pad is dropped and the next one is trimmed in turn. The removed copper lies
//! inside the pad, so the fabricated copper is unchanged and KiCad still connects the end.
//! The same code trims the human copper (any angle, flag H) for the like-for-like WL of
//! criterion 3. Owner: D.
use super::geo::disc_in_shape;
use crate::board::{layer_bit, Board, LayerId, NetId};
use crate::geom::Pt;
use std::collections::HashSet;

/// Margin of the end disc beyond the half width (ARCH §4.5: 2 µm).
pub const MARGIN: i64 = 2_000;
/// Shortest segment kept after a trim (nm).
pub const MIN_LEN: i64 = 2_000;

#[derive(Clone, Debug)]
pub struct TSeg {
    pub net: NetId,
    pub layer: LayerId,
    pub a: Pt,
    pub b: Pt,
    pub width: i64,
    pub fixed: bool,
    pub alive: bool,
}

/// Pad primitives (static ids) of `net` on `layer` whose copper contains disc(p, rr).
fn prims_with_disc(board: &Board, net: NetId, layer: LayerId, p: Pt, rr: i64) -> Vec<usize> {
    let mut v = Vec::new();
    if net == 0 || net as usize >= board.net_pads.len() {
        return v;
    }
    for &pid in &board.net_pads[net as usize] {
        let pad = &board.pads[pid as usize];
        if super::topo::conn_layers(pad) & layer_bit(layer) == 0 {
            continue;
        }
        for &sid in &pad.cu {
            let s = &board.statics[sid as usize];
            // convex primitives only: then the removed copper provably lies inside the pad
            let convex = !matches!(s.shape, crate::geom::Shape::General { .. });
            if convex && s.layers & layer_bit(layer) != 0 && disc_in_shape(p, rr, &s.shape) {
                v.push(sid as usize);
            }
        }
    }
    v
}

/// Farthest point from `e` toward `o` (exclusive of nothing) with the disc inside static `sid`.
/// Octilinear segments move in exact unit steps; any-angle (human) segments by rounding.
fn retract(board: &Board, sid: usize, e: Pt, o: Pt, rr: i64, any_angle: bool) -> Pt {
    let s = &board.statics[sid].shape;
    let inside = |p: Pt| disc_in_shape(p, rr, s);
    let dx = o.x - e.x;
    let dy = o.y - e.y;
    let octi = dx == 0 || dy == 0 || dx.abs() == dy.abs();
    if octi || !any_angle {
        let (sx, sy) = (dx.signum(), dy.signum());
        let n = dx.abs().max(dy.abs());
        let at = |k: i64| Pt::new(e.x + k * sx, e.y + k * sy);
        let (mut lo, mut hi) = (0i64, n); // lo inside, hi: unknown -> treat as outside unless inside
        if inside(at(n)) {
            return o;
        }
        while hi - lo > 1 {
            let mid = lo + (hi - lo) / 2;
            if inside(at(mid)) {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        at(lo)
    } else {
        let at = |t: f64| Pt::new(e.x + (dx as f64 * t).round() as i64, e.y + (dy as f64 * t).round() as i64);
        if inside(o) {
            return o;
        }
        let (mut lo, mut hi) = (0.0f64, 1.0f64);
        for _ in 0..48 {
            let mid = 0.5 * (lo + hi);
            if inside(at(mid)) {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        let p = at(lo);
        if inside(p) {
            p
        } else {
            e
        }
    }
}

/// Trim in place. `vias` = (net, layer, point) of every via land centre; ends there are kept.
/// Returns the number of ends moved plus segments dropped.
pub fn trim(board: &Board, segs: &mut [TSeg], vias: &HashSet<(NetId, LayerId, Pt)>, any_angle: bool) -> usize {
    let mut changes = 0;
    for _round in 0..32 {
        let mut changed = false;
        for i in 0..segs.len() {
            if !segs[i].alive || segs[i].fixed {
                continue;
            }
            let s = segs[i].clone();
            let rr = (s.width + 1) / 2 + MARGIN;
            let mut na = s.a;
            let mut nb = s.b;
            let mut drop = false;
            for end in 0..2 {
                let (e, o) = if end == 0 { (s.a, s.b) } else { (s.b, s.a) };
                if vias.contains(&(s.net, s.layer, e)) {
                    continue;
                }
                let prims = prims_with_disc(board, s.net, s.layer, e, rr);
                if prims.is_empty() {
                    continue;
                }
                // whole segment inside one primitive: drop it unless the far end carries a via
                if prims.iter().any(|&sid| disc_in_shape(o, rr, &board.statics[sid].shape)) && !vias.contains(&(s.net, s.layer, o)) {
                    drop = true;
                    break;
                }
                let mut best = e;
                let mut best_d: i128 = 0;
                for &sid in &prims {
                    let p = retract(board, sid, e, o, rr, any_angle);
                    let d = ((p.x - e.x) as i128).pow(2) + ((p.y - e.y) as i128).pow(2);
                    if d > best_d {
                        best_d = d;
                        best = p;
                    }
                }
                if end == 0 {
                    na = best;
                } else {
                    nb = best;
                }
            }
            if drop {
                segs[i].alive = false;
                changes += 1;
                changed = true;
                continue;
            }
            if na == s.a && nb == s.b {
                continue;
            }
            // keep orientation and a minimum length
            let dot = (nb.x - na.x) as i128 * (s.b.x - s.a.x) as i128 + (nb.y - na.y) as i128 * (s.b.y - s.a.y) as i128;
            let l2 = ((nb.x - na.x) as i128).pow(2) + ((nb.y - na.y) as i128).pow(2);
            if dot <= 0 || l2 < (MIN_LEN as i128).pow(2) {
                continue;
            }
            segs[i].a = na;
            segs[i].b = nb;
            changes += 1;
            changed = true;
        }
        if !changed {
            break;
        }
    }
    changes
}
