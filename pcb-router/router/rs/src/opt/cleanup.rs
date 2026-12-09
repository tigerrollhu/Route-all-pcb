//! S5 pass 1: dangling and redundant copper (ARCH §4.5). Removes every via and every chain whose
//! removal leaves the connectivity of the net's pads unchanged: dangling stubs, floating islands,
//! vias with copper on fewer than two layers, and the longest chain of every redundant loop.
//! Removal only frees space, so no legality test is needed. Owner: D.
use super::geo::poly_len;
use super::topo::Work;
use crate::board::NetId;

#[derive(Default, Debug, Clone, Copy)]
pub struct CleanStats {
    pub vias: usize,
    pub segs: usize,
    pub wl: f64,
}

/// Clean one net. Returns what was removed.
pub fn clean_net(w: &mut Work, net: NetId) -> CleanStats {
    let mut st = CleanStats::default();
    loop {
        let t = w.topo(net);
        if t.segs.is_empty() && t.vias.is_empty() {
            return st;
        }
        let ns = t.segs.len();
        let nv = t.vias.len();
        let mut skip_s = vec![false; ns];
        let mut skip_v = vec![false; nv];
        let base = t.pad_groups(&skip_s, &skip_v);
        let mut changed = false;
        // vias first: a via costs more than any wire
        for vi in 0..nv {
            if t.vias[vi].fixed() {
                continue;
            }
            let one_layer = t.via_layers(vi).count_ones() < 2;
            skip_v[vi] = true;
            if one_layer || t.pad_groups(&skip_s, &skip_v) == base {
                st.vias += 1;
                changed = true;
            } else {
                skip_v[vi] = false;
            }
        }
        // chains, longest first
        let mut chains = t.chains();
        chains.sort_by(|a, b| poly_len(&b.pts).partial_cmp(&poly_len(&a.pts)).unwrap_or(std::cmp::Ordering::Equal));
        for ch in &chains {
            if ch.fixed {
                continue;
            }
            for &s in &ch.segs {
                skip_s[s] = true;
            }
            if t.pad_groups(&skip_s, &skip_v) == base {
                st.segs += ch.segs.len();
                st.wl += poly_len(&ch.pts);
                changed = true;
            } else {
                for &s in &ch.segs {
                    skip_s[s] = false;
                }
            }
        }
        if !changed {
            return st;
        }
        let ids: Vec<_> = (0..ns).filter(|&i| skip_s[i]).map(|i| t.segs[i].id).chain((0..nv).filter(|&j| skip_v[j]).map(|j| t.vias[j].id)).collect();
        for id in ids {
            w.remove(id);
        }
    }
}

pub fn run(w: &mut Work) -> CleanStats {
    let mut tot = CleanStats::default();
    for net in 1..w.chk.board.nets.len() as NetId {
        // zone nets connect through fills the topology does not model (M3): left alone
        if w.by_net[net as usize].is_empty() || w.chk.board.nets[net as usize].kind == 'Z' {
            continue;
        }
        let s = clean_net(w, net);
        tot.vias += s.vias;
        tot.segs += s.segs;
        tot.wl += s.wl;
    }
    tot
}
