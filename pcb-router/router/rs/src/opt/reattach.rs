//! S5 pass 3: branch re-attachment for multi-pin nets (ARCH §4.5). A branch = a chain from a pad
//! to a junction of the net's tree. It is ripped and re-routed from its pad to the nearest point
//! of the remaining tree on the same layer (any point of a segment; the segment is split there);
//! accepted only if strictly shorter. Owner: D.
use super::geo::{oct_dist, oct_step, poly_len};
use super::search::{astar, commit_path, items_len, Query};
use super::topo::Work;
use crate::board::{LayerId, NetId, ProfId};
use crate::geom::poly::on_segment;
use crate::geom::{BBox, Pt};

#[derive(Default, Debug, Clone, Copy)]
pub struct ReStats {
    pub branches: usize,
    pub gain: f64,
}

/// Points of the net's copper on `layer`: endpoints and samples every `stride` nm along segments.
pub fn tree_points(w: &Work, net: NetId, layer: LayerId, stride: i64, near: Pt, radius: f64) -> Vec<(LayerId, Pt)> {
    let t = w.topo(net);
    let mut v = Vec::new();
    for s in &t.segs {
        if s.layer != layer {
            continue;
        }
        let ((sx, sy), n) = oct_step(s.a, s.b);
        let diag = sx != 0 && sy != 0;
        let st = if diag { (stride as f64 / std::f64::consts::SQRT_2) as i64 } else { stride }.max(1);
        let mut k = 0;
        while k <= n {
            let p = Pt::new(s.a.x + k * sx, s.a.y + k * sy);
            if oct_dist(near, p) <= radius {
                v.push((layer, p));
            }
            if k == n {
                break;
            }
            k = (k + st).min(n);
        }
    }
    for vi in &t.vias {
        if layer >= vi.top && layer <= vi.bot && oct_dist(near, vi.p) <= radius {
            v.push((layer, vi.p));
        }
    }
    v.sort_unstable_by_key(|&(l, p)| (l, p.x, p.y));
    v.dedup();
    v
}

/// Split the segment of `net` on `layer` that has `p` strictly inside, so `p` becomes a node.
pub fn split_at(w: &mut Work, net: NetId, layer: LayerId, p: Pt) {
    let t = w.topo(net);
    for s in &t.segs {
        if s.layer == layer && s.a != p && s.b != p && on_segment(s.a, s.b, p) && !s.fixed() {
            w.remove(s.id);
            w.add_seg(s.pid as ProfId, layer, s.a, p, net, &s.flags);
            w.add_seg(s.pid as ProfId, layer, p, s.b, net, &s.flags);
            return;
        }
    }
}

pub fn reattach_net(w: &mut Work, net: NetId) -> ReStats {
    let mut st = ReStats::default();
    let npads = w.chk.board.net_pads.get(net as usize).map(|v| v.len()).unwrap_or(0);
    if npads < 3 {
        return st;
    }
    let mut tried: Vec<(Pt, Pt)> = Vec::new();
    for _ in 0..64 {
        if w.late(0.75) {
            break;
        }
        let t = w.topo(net);
        let mut cands = Vec::new();
        for ch in t.chains() {
            if ch.fixed || ch.pid < 0 {
                continue;
            }
            let (s, e) = (ch.pts[0], *ch.pts.last().unwrap());
            let ns = t.node_of[&(ch.layer, s)];
            let ne = t.node_of[&(ch.layer, e)];
            let junction = |n: usize| t.node_segs[n].len() >= 3 && t.node_via[n].is_none() && t.node_pads[n].is_empty();
            let padend = |n: usize| !t.node_pads[n].is_empty() && t.node_via[n].is_none() && t.node_segs[n].len() == 1;
            let (pin, far, rev) = if padend(ns) && junction(ne) {
                (s, e, false)
            } else if padend(ne) && junction(ns) {
                (e, s, true)
            } else {
                continue;
            };
            if tried.contains(&(pin, far)) {
                continue;
            }
            let _ = rev;
            cands.push((poly_len(&ch.pts), ch, pin, far));
        }
        cands.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
        let Some((old_len, ch, pin, far)) = cands.into_iter().next() else { break };
        tried.push((pin, far));
        let groups0 = t.groups();
        let layer = ch.layer;
        let pid = ch.pid as ProfId;
        let ids: Vec<_> = ch.segs.iter().map(|&s| t.segs[s].id).collect();
        let saved: Vec<_> = ch.segs.iter().map(|&s| t.segs[s].clone()).collect();
        for &id in &ids {
            w.remove(id);
        }
        // goals: copper of the component the ripped branch leaves behind at its junction (connecting
        // the pin to its own pad group again would split the net)
        let t2 = w.topo(net);
        let comp = t2.components();
        let cj = t2.node_of.get(&(layer, far)).map(|&n| comp[n]);
        let pr = &w.chk.board.profiles[pid as usize];
        let stride = ((pr.width + pr.clr) / 2).max(25_000);
        let mut goals = Vec::new();
        if let Some(cj) = cj {
            for (si, s) in t2.segs.iter().enumerate() {
                if s.layer != layer || comp[t2.seg_nodes[si].0] != cj {
                    continue;
                }
                let ((sx, sy), n) = oct_step(s.a, s.b);
                let diag = sx != 0 && sy != 0;
                let st_ = if diag { (stride as f64 / std::f64::consts::SQRT_2) as i64 } else { stride }.max(1);
                let mut k = 0;
                loop {
                    let p = Pt::new(s.a.x + k * sx, s.a.y + k * sy);
                    if oct_dist(pin, p) <= old_len {
                        goals.push((layer, p));
                    }
                    if k == n {
                        break;
                    }
                    k = (k + st_).min(n);
                }
            }
        }
        goals.sort_unstable_by_key(|&(l, p)| (l, p.x, p.y));
        goals.dedup();
        let mut prof = vec![None; w.chk.board.layers.len()];
        prof[layer as usize] = Some(pid);
        let mut bb = BBox::of_pt(pin);
        for &(_, p) in &goals {
            bb.add_pt(p);
        }
        let mut ok = false;
        let mut found = None;
        if !goals.is_empty() {
            for pitch in super::search::pitch_ladder(super::search::base_pitch(w, &prof)) {
                let q = Query { net, prof: prof.clone(), span: None, via_cost: 0.0, start: (layer, pin), goals: &goals, window: bb.inflate(3_000_000), max_exp: 15_000, max_g: old_len - 1000.0, pitch };
                found = astar(w, &q);
                if found.is_some() {
                    break;
                }
            }
            if let Some(path) = found {
                let end = path.last().unwrap().1;
                split_at(w, net, layer, end);
                if let Some(added) = commit_path(w, net, &prof, None, &path) {
                    let nl = items_len(w, &added);
                    if nl < old_len - 1000.0 && w.topo(net).groups() <= groups0 {
                        st.branches += 1;
                        st.gain += old_len - nl;
                        ok = true;
                    } else {
                        for id in added {
                            w.remove(id);
                        }
                    }
                }
            }
        }
        if !ok {
            for s in &saved {
                w.add_seg(s.pid as ProfId, s.layer, s.a, s.b, net, &s.flags);
            }
        } else {
            super::cleanup::clean_net(w, net);
        }
    }
    st
}
pub fn run(w: &mut Work) -> ReStats {
    let mut st = ReStats::default();
    for net in 1..w.chk.board.nets.len() as NetId {
        if w.by_net[net as usize].is_empty() || w.chk.board.nets[net as usize].kind == 'Z' {
            continue;
        }
        if w.late(0.75) {
            break;
        }
        let s = reattach_net(w, net);
        st.branches += s.branches;
        st.gain += s.gain;
    }
    st
}
