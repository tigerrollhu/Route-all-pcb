//! S5 pass 4 (ARCH §4.5): via elimination.
//! 4a layer reassignment with fixed geometry: a net is cut at vias, pads and layer changes into
//! pieces (same-layer connected copper); each piece may take every signal layer on which all of
//! its segments are legal (exact test) and its pads and vias still connect; the assignment that
//! minimises the number of needed vias is found exhaustively (or by single flips when large).
//! 4b bridge removal and 4c capped net re-route use `search.rs`. Owner: D.
use super::cleanup;
use super::search;
use super::topo::{pads_at, NetTopo, Work};
use crate::board::{layer_bit, LayerId, NetId, ProfId};
use crate::geom::Pt;
use crate::index::ItemId;
use std::collections::{HashMap, HashSet};

#[derive(Default, Debug, Clone, Copy)]
pub struct ViaStats {
    pub flipped: usize,
    pub vias_removed: usize,
    pub bridges: usize,
    pub rerouted: usize,
    /// vias removed by 4d (two nets reassigned together)
    pub joint: usize,
}

struct Piece {
    segs: Vec<usize>,
    layer: LayerId,
    /// candidate layers (first = current) with the profile of every segment on that layer
    opts: Vec<(LayerId, Vec<ProfId>)>,
    vias: Vec<usize>,
}

fn find(p: &mut Vec<usize>, x: usize) -> usize {
    let mut r = x;
    while p[r] != r {
        r = p[r];
    }
    let mut y = x;
    while p[y] != r {
        let n = p[y];
        p[y] = r;
        y = n;
    }
    r
}

fn pieces(w: &Work, t: &NetTopo) -> Vec<Piece> {
    let nn = t.nodes.len();
    let mut par: Vec<usize> = (0..nn).collect();
    for &(a, b) in &t.seg_nodes {
        let (ra, rb) = (find(&mut par, a), find(&mut par, b));
        if ra != rb {
            par[ra] = rb;
        }
    }
    let mut by_root: std::collections::HashMap<usize, usize> = Default::default();
    let mut out: Vec<Piece> = Vec::new();
    for (si, s) in t.segs.iter().enumerate() {
        let r = find(&mut par, t.seg_nodes[si].0);
        let k = *by_root.entry(r).or_insert_with(|| {
            out.push(Piece { segs: Vec::new(), layer: s.layer, opts: Vec::new(), vias: Vec::new() });
            out.len() - 1
        });
        out[k].segs.push(si);
    }
    let b = &w.chk.board;
    let sig = b.signal_layers();
    for pc in out.iter_mut() {
        let mut nodes: Vec<usize> = pc.segs.iter().flat_map(|&s| [t.seg_nodes[s].0, t.seg_nodes[s].1]).collect();
        nodes.sort_unstable();
        nodes.dedup();
        for &n in &nodes {
            if let Some(v) = t.node_via[n] {
                if !pc.vias.contains(&v) {
                    pc.vias.push(v);
                }
            }
        }
        let cur: Vec<ProfId> = pc.segs.iter().map(|&s| t.segs[s].pid.max(0) as ProfId).collect();
        pc.opts.push((pc.layer, cur));
        if pc.vias.is_empty() || pc.segs.iter().any(|&s| t.segs[s].fixed()) {
            continue;
        }
        'lay: for &l in &sig {
            if l == pc.layer {
                continue;
            }
            for &n in &nodes {
                let p = t.nodes[n].1;
                if let Some(v) = t.node_via[n] {
                    let vr = &t.vias[v];
                    if l < vr.top || l > vr.bot {
                        continue 'lay;
                    }
                }
                if !t.node_pads[n].is_empty() {
                    let there = pads_at(b, t.net, l, p);
                    if !t.node_pads[n].iter().all(|q| there.contains(q)) {
                        continue 'lay;
                    }
                }
            }
            let mut prof = Vec::with_capacity(pc.segs.len());
            for &s in &pc.segs {
                let sr = &t.segs[s];
                let pid = if sr.flags.contains('N') {
                    match w.chk.track_rule_at(t.net, l, sr.a, sr.b, sr.width) {
                        Some(r) if r.pid_neck >= 0 => r.pid_neck as ProfId,
                        _ => continue 'lay,
                    }
                } else {
                    match b.default_profile(t.net, l) {
                        Some(p) => p,
                        None => continue 'lay,
                    }
                };
                if !w.seg_ok(pid as i32, l, sr.a, sr.b, t.net) {
                    continue 'lay;
                }
                prof.push(pid);
            }
            pc.opts.push((l, prof));
        }
    }
    out
}

/// Vias needed under the layer choice `ch` (index into each piece's opts).
fn needed(t: &NetTopo, pcs: &[Piece], ch: &[usize], via_pieces: &[Vec<usize>]) -> usize {
    let mut n = 0;
    for (v, ps) in via_pieces.iter().enumerate() {
        let mut m = 0u64;
        for &k in ps {
            m |= layer_bit(pcs[k].opts[ch[k]].0);
        }
        // same-net pad copper at the via centre (via in pad) pins that layer
        let vr = &t.vias[v];
        for l in vr.top..=vr.bot {
            if let Some(&nd) = t.node_of.get(&(l, vr.p)) {
                if !t.node_pads[nd].is_empty() {
                    m |= layer_bit(l);
                }
            }
        }
        if m.count_ones() >= 2 || t.vias[v].fixed() {
            n += 1;
        }
    }
    n
}

/// 4a on one net; returns (pieces flipped, vias removed).
pub fn reassign_net(w: &mut Work, net: NetId) -> (usize, usize) {
    let t = w.topo(net);
    if t.vias.is_empty() {
        return (0, 0);
    }
    let pcs = pieces(w, &t);
    let mut via_pieces = vec![Vec::new(); t.vias.len()];
    for (k, p) in pcs.iter().enumerate() {
        for &v in &p.vias {
            via_pieces[v].push(k);
        }
    }
    let flex: Vec<usize> = (0..pcs.len()).filter(|&k| pcs[k].opts.len() > 1).collect();
    if flex.is_empty() {
        return (0, 0);
    }
    let mut best = vec![0usize; pcs.len()];
    let base = needed(&t, &pcs, &best, &via_pieces);
    let mut best_n = base;
    let mut best_flips = 0usize;
    let combos: f64 = flex.iter().map(|&k| pcs[k].opts.len() as f64).product();
    if combos <= 8192.0 {
        let mut ch = vec![0usize; pcs.len()];
        loop {
            // odometer over the flexible pieces
            let mut i = 0;
            loop {
                if i == flex.len() {
                    break;
                }
                let k = flex[i];
                ch[k] += 1;
                if ch[k] < pcs[k].opts.len() {
                    break;
                }
                ch[k] = 0;
                i += 1;
            }
            if i == flex.len() {
                break;
            }
            let n = needed(&t, &pcs, &ch, &via_pieces);
            let flips = flex.iter().filter(|&&k| ch[k] != 0).count();
            if n < best_n || (n == best_n && n < base && flips < best_flips) {
                best_n = n;
                best_flips = flips;
                best = ch.clone();
            }
        }
    } else {
        let mut ch = vec![0usize; pcs.len()];
        let mut cur = base;
        let mut improved = true;
        while improved {
            improved = false;
            for &k in &flex {
                for o in 0..pcs[k].opts.len() {
                    if o == ch[k] {
                        continue;
                    }
                    let old = ch[k];
                    ch[k] = o;
                    let n = needed(&t, &pcs, &ch, &via_pieces);
                    if n < cur {
                        cur = n;
                        improved = true;
                    } else {
                        ch[k] = old;
                    }
                }
            }
        }
        best_n = cur;
        best = ch;
    }
    if best_n >= base {
        return (0, 0);
    }
    let mut flipped = 0;
    for (k, pc) in pcs.iter().enumerate() {
        if best[k] == 0 {
            continue;
        }
        let (l, prof) = &pc.opts[best[k]];
        for (i, &s) in pc.segs.iter().enumerate() {
            let sr = &t.segs[s];
            w.remove(sr.id);
            w.add_seg(prof[i], *l, sr.a, sr.b, net, &sr.flags);
        }
        flipped += 1;
    }
    let before = t.vias.len();
    cleanup::clean_net(w, net);
    let after = w.topo(net).vias.len();
    (flipped, before.saturating_sub(after))
}

/// 4d (ARCH §4.5): layer reassignment of two nets at once with their 2-D geometry fixed. 4a moves
/// the pieces of one net against fixed copper; two crossing nets can often only lose their vias by
/// swapping layers together (the constrained via minimisation of Pinter / Chen-Kajitani-Chan on
/// the conflict graph of the pair). Piece options are computed with the other net's flexible pieces
/// removed, pairwise same-layer conflicts between the two nets' pieces by the exact checker, and
/// every combination of the flexible pieces (<= 4096) is scored by the vias it needs. Applied only
/// if both nets end legal, connected and with fewer vias in total. Returns the vias removed.
pub fn joint_reassign(w: &mut Work, a: NetId, b: NetId) -> usize {
    let ta0 = w.topo(a);
    let tb0 = w.topo(b);
    if ta0.vias.is_empty() && tb0.vias.is_empty() {
        return 0;
    }
    if [&ta0, &tb0].iter().any(|t| t.segs.iter().any(|s| s.fixed()) || t.vias.iter().any(|v| v.fixed())) {
        return 0;
    }
    let v0 = ta0.vias.len() + tb0.vias.len();
    let (ga0, gb0) = (ta0.groups(), tb0.groups());
    let sa = Saved { net: a, segs: ta0.segs.clone(), vias: ta0.vias.clone() };
    let sb = Saved { net: b, segs: tb0.segs.clone(), vias: tb0.vias.clone() };
    // flexible pieces of a net: those with vias (the only ones pieces() gives options)
    let flex_ids = |w: &Work, t: &NetTopo| -> Vec<super::topo::SegRec> {
        let pcs = pieces(w, t);
        pcs.iter().filter(|p| !p.vias.is_empty()).flat_map(|p| p.segs.iter().map(|&s| t.segs[s].clone())).collect()
    };
    let fa_segs = flex_ids(w, &ta0);
    let fb_segs = flex_ids(w, &tb0);
    // options of a with b's flexible copper out, and of b with a's out
    let opts_without = |w: &mut Work, net: NetId, other_flex: &[super::topo::SegRec], other: NetId| -> (NetTopo, Vec<Piece>) {
        for s in other_flex {
            w.remove(s.id);
        }
        let t = w.topo(net);
        let pcs = pieces(w, &t);
        let _ = other;
        (t, pcs)
    };
    let (ta, pa) = opts_without(w, a, &fb_segs, b);
    restore(w, &sb);
    let fa_now: Vec<super::topo::SegRec> = {
        let t = w.topo(a);
        let geo: HashSet<(LayerId, Pt, Pt)> = fa_segs.iter().map(|s| (s.layer, s.a, s.b)).collect();
        t.segs.iter().filter(|s| geo.contains(&(s.layer, s.a, s.b))).cloned().collect()
    };
    let (tb, pb) = opts_without(w, b, &fa_now, a);
    restore(w, &sa);
    let flex_a: Vec<usize> = (0..pa.len()).filter(|&k| pa[k].opts.len() > 1).collect();
    let flex_b: Vec<usize> = (0..pb.len()).filter(|&k| pb[k].opts.len() > 1).collect();
    if flex_a.is_empty() || flex_b.is_empty() {
        return 0;
    }
    let combos: f64 = flex_a.iter().map(|&k| pa[k].opts.len() as f64).chain(flex_b.iter().map(|&k| pb[k].opts.len() as f64)).product();
    if combos > 4096.0 {
        return 0;
    }
    // pairwise conflicts on a common layer: both nets out, b's piece placed on L, a's piece tested
    let _ = rip(w, a);
    let _ = rip(w, b);
    let mut conflict: HashSet<(usize, usize, LayerId)> = HashSet::new();
    for &i in &flex_a {
        for &j in &flex_b {
            for (oi, (li, profs_i)) in pa[i].opts.iter().enumerate() {
                for (oj, (lj, profs_j)) in pb[j].opts.iter().enumerate() {
                    if li != lj || (oi == 0 && oj == 0) {
                        continue;
                    }
                    let tmp: Vec<_> = pb[j].segs.iter().zip(profs_j).map(|(&s, &pid)| {
                        let sr = &tb.segs[s];
                        w.add_seg(pid, *lj, sr.a, sr.b, b, &sr.flags)
                    }).collect();
                    let tmp_set: HashSet<_> = tmp.iter().copied().collect();
                    let hit = pa[i].segs.iter().zip(profs_i).any(|(&s, &pid)| {
                        let sr = &ta.segs[s];
                        w.legal_segment(pid, *li, sr.a, sr.b, a).iter().any(|c| c.routed_id().map(|id| tmp_set.contains(&id)).unwrap_or(false))
                    });
                    for id in tmp {
                        w.remove(id);
                    }
                    if hit {
                        conflict.insert((i, j, *li));
                    }
                }
            }
        }
    }
    restore(w, &sa);
    restore(w, &sb);
    // enumerate
    let mut via_pa = vec![Vec::new(); ta.vias.len()];
    for (k, p) in pa.iter().enumerate() {
        for &v in &p.vias {
            via_pa[v].push(k);
        }
    }
    let mut via_pb = vec![Vec::new(); tb.vias.len()];
    for (k, p) in pb.iter().enumerate() {
        for &v in &p.vias {
            via_pb[v].push(k);
        }
    }
    let mut cha = vec![0usize; pa.len()];
    let mut chb = vec![0usize; pb.len()];
    let base = needed(&ta, &pa, &cha, &via_pa) + needed(&tb, &pb, &chb, &via_pb);
    let mut best: Option<(usize, Vec<usize>, Vec<usize>)> = None;
    let slots: Vec<(bool, usize)> = flex_a.iter().map(|&k| (true, k)).chain(flex_b.iter().map(|&k| (false, k))).collect();
    loop {
        // odometer
        let mut i = 0;
        loop {
            if i == slots.len() {
                break;
            }
            let (isa, k) = slots[i];
            let (ch, n) = if isa { (&mut cha, pa[k].opts.len()) } else { (&mut chb, pb[k].opts.len()) };
            ch[k] += 1;
            if ch[k] < n {
                break;
            }
            ch[k] = 0;
            i += 1;
        }
        if i == slots.len() {
            break;
        }
        let ok = flex_a.iter().all(|&ia| flex_b.iter().all(|&jb| {
            let (la, lb) = (pa[ia].opts[cha[ia]].0, pb[jb].opts[chb[jb]].0);
            la != lb || (cha[ia] == 0 && chb[jb] == 0) || !conflict.contains(&(ia, jb, la))
        }));
        if !ok {
            continue;
        }
        let n = needed(&ta, &pa, &cha, &via_pa) + needed(&tb, &pb, &chb, &via_pb);
        if n < base && best.as_ref().map(|x| n < x.0).unwrap_or(true) {
            best = Some((n, cha.clone(), chb.clone()));
        }
    }
    let Some((_, ba, bb)) = best else { return 0 };
    // apply on the current copper (ids from fresh topologies, matched by geometry)
    for (net, t, pcs, ch) in [(a, &ta, &pa, &ba), (b, &tb, &pb, &bb)] {
        let cur = w.topo(net);
        let ids: HashMap<(LayerId, Pt, Pt), ItemId> = cur.segs.iter().map(|s| ((s.layer, s.a, s.b), s.id)).collect();
        for (k, pc) in pcs.iter().enumerate() {
            if ch[k] == 0 {
                continue;
            }
            let (l, prof) = &pc.opts[ch[k]];
            for (i, &s) in pc.segs.iter().enumerate() {
                let sr = &t.segs[s];
                if let Some(&id) = ids.get(&(sr.layer, sr.a, sr.b)) {
                    w.remove(id);
                }
                w.add_seg(prof[i], *l, sr.a, sr.b, net, &sr.flags);
            }
        }
        cleanup::clean_net(w, net);
    }
    let (t1a, t1b) = (w.topo(a), w.topo(b));
    let legal = [(a, &t1a), (b, &t1b)].iter().all(|(net, t)| t.segs.iter().all(|s| w.seg_ok(s.pid, s.layer, s.a, s.b, *net)));
    let v1 = t1a.vias.len() + t1b.vias.len();
    if !legal || v1 >= v0 || t1a.groups() > ga0 || t1b.groups() > gb0 {
        restore(w, &sa);
        restore(w, &sb);
        return 0;
    }
    v0 - v1
}

/// 4b: a piece between vias whose outer neighbours share a layer is re-routed on that layer.
/// Accepted when the WL increase is at most 2 lambda_v per removed via.
pub fn bridges_net(w: &mut Work, net: NetId, lambda_v: f64) -> usize {
    let mut done = 0;
    // one attempt per topology: a failed attempt restores the piece with new item ids, so the
    // topology is rebuilt after every attempt; tried pieces are keyed by layer and via points
    let mut tried: std::collections::HashSet<(LayerId, Vec<Pt>)> = Default::default();
    for _round in 0..64 {
        if w.late(0.8) {
            break;
        }
        let t = w.topo(net);
        if t.vias.is_empty() {
            break;
        }
        let pcs = pieces(w, &t);
        let mut via_pieces = vec![Vec::new(); t.vias.len()];
        for (k, p) in pcs.iter().enumerate() {
            for &v in &p.vias {
                via_pieces[v].push(k);
            }
        }
        let mut changed = false;
        for (k, pc) in pcs.iter().enumerate() {
            if pc.segs.iter().any(|&s| t.segs[s].fixed()) || pc.vias.len() < 2 {
                continue;
            }
            let mut key_pts: Vec<Pt> = pc.vias.iter().map(|&v| t.vias[v].p).collect();
            key_pts.sort_by_key(|p| (p.x, p.y));
            if tried.contains(&(pc.layer, key_pts.clone())) {
                continue;
            }
            // the piece's own pads pin it to its layer
            let has_pad = pc.segs.iter().any(|&s| {
                let (a, b) = t.seg_nodes[s];
                !t.node_pads[a].is_empty() || !t.node_pads[b].is_empty()
            });
            if has_pad {
                continue;
            }
            // target layer: the layer of all other pieces at its vias
            let mut tl: Option<LayerId> = None;
            let mut ok = true;
            for &v in &pc.vias {
                for &o in &via_pieces[v] {
                    if o == k {
                        continue;
                    }
                    let l = pcs[o].layer;
                    match tl {
                        None => tl = Some(l),
                        Some(x) if x == l => {}
                        _ => ok = false,
                    }
                }
            }
            let Some(tl) = tl else { continue };
            if !ok || tl == pc.layer || pc.vias.iter().any(|&v| t.vias[v].fixed()) {
                continue;
            }
            let ends: Vec<Pt> = pc.vias.iter().map(|&v| t.vias[v].p).collect();
            let old_len: f64 = pc.segs.iter().map(|&s| super::geo::elen(t.segs[s].a, t.segs[s].b)).sum();
            // ARCH §4.5 4b: accepted if the WL increase is at most lambda_v per removed via
            let budget = old_len + lambda_v * pc.vias.len() as f64;
            // rip the piece and its vias, route the via points together on tl
            let seg_ids: Vec<_> = pc.segs.iter().map(|&s| t.segs[s].id).collect();
            let via_ids: Vec<_> = pc.vias.iter().map(|&v| t.vias[v].id).collect();
            let saved_s: Vec<_> = pc.segs.iter().map(|&s| t.segs[s].clone()).collect();
            let saved_v: Vec<_> = pc.vias.iter().map(|&v| t.vias[v].clone()).collect();
            tried.insert((pc.layer, key_pts));
            for &id in seg_ids.iter().chain(via_ids.iter()) {
                w.remove(id);
            }
            let g0 = t.groups();
            let mut routed = search::connect_points(w, net, tl, &ends, budget);
            if let Some(added) = &routed {
                if w.topo(net).groups() > g0 {
                    for &id in added {
                        w.remove(id);
                    }
                    routed = None;
                }
            }
            match routed {
                Some(_) => {
                    done += 1;
                    changed = true;
                    cleanup::clean_net(w, net);
                    break;
                }
                None => {
                    for s in &saved_s {
                        w.add_seg(s.pid.max(0) as ProfId, s.layer, s.a, s.b, net, &s.flags);
                    }
                    for v in &saved_v {
                        w.add_via(v.span, v.p, net, &v.flags);
                    }
                    // item ids changed: rebuild the topology before the next attempt
                    changed = true;
                    break;
                }
            }
        }
        if !changed {
            break;
        }
    }
    done
}

/// Lower bound on the vias of a net (ARCH §4.3): 0 if one signal layer reaches every pad, else 1.
pub fn via_lb(w: &Work, net: NetId) -> usize {
    let b = &w.chk.board;
    let sig: u64 = b.signal_layers().iter().fold(0, |m, &l| m | layer_bit(l));
    let mut common = sig;
    let mut tht = false;
    for &p in &b.net_pads[net as usize] {
        let ls = super::topo::conn_layers(&b.pads[p as usize]);
        common &= ls;
        // a pad on every signal layer is a free layer change for the net's tree
        if ls & sig == sig {
            tht = true;
        }
    }
    if common != 0 || tht {
        0
    } else {
        1
    }
}

/// Route all pads of `net` (which must have no copper) from scratch as a tree, nearest pad first,
/// vias priced lambda_v, total length at most `max_len`. On failure every item of the net is
/// removed again and false is returned.
pub fn route_tree(w: &mut Work, net: NetId, lambda_v: f64, max_len: f64, max_exp: usize) -> bool {
    let b = &w.chk.board;
    let nl = b.layers.len();
    let sig = b.signal_layers();
    let mut prof = vec![None; nl];
    for &l in &sig {
        prof[l as usize] = b.default_profile(net, l);
    }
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
    let ext = b.extent;
    let span = if b.spans.is_empty() || b.nets[net as usize].vcap == 0 { None } else { Some(0u32) };
    let mut done = vec![false; pads.len()];
    done[0] = true;
    let stride = prof.iter().flatten().map(|&p| (b.profiles[p as usize].width + b.profiles[p as usize].clr) / 2).max().unwrap_or(200_000).max(25_000);
    let fail = |w: &mut Work| {
        let ids = w.by_net[net as usize].clone();
        for id in ids {
            w.remove(id);
        }
        false
    };
    for _ in 1..pads.len() {
        if w.late(0.9) {
            return fail(w);
        }
        // goals: copper of the tree on every layer + the connected pads' centres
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
        // next pad: nearest to the tree
        let mut best_k = None;
        let mut best_d = f64::INFINITY;
        for (k, (p, _)) in pads.iter().enumerate() {
            if done[k] {
                continue;
            }
            for &(_, g) in &goals {
                let d = super::geo::oct_dist(*p, g);
                if d < best_d {
                    best_d = d;
                    best_k = Some(k);
                }
            }
        }
        let Some(k) = best_k else { return fail(w) };
        let (pp, ref pls) = pads[k];
        let used = w.total_net_wl(net);
        let mut best: Option<(f64, Vec<(LayerId, Pt)>)> = None;
        for pitch in super::search::pitch_ladder(super::search::base_pitch(w, &prof)) {
            for &l in pls {
                let q = super::search::Query { net, prof: prof.clone(), span, via_cost: lambda_v, start: (l, pp), goals: &goals, window: ext.inflate(1_000_000), max_exp, max_g: max_len - used, pitch };
                if let Some(path) = super::search::astar(w, &q) {
                    let len = super::geo::poly_len(&path.iter().map(|x| x.1).collect::<Vec<_>>());
                    let nv = path.windows(2).filter(|s| s[0].0 != s[1].0).count();
                    let c = len + lambda_v * nv as f64;
                    if best.as_ref().map(|b| c < b.0).unwrap_or(true) {
                        best = Some((c, path));
                    }
                }
            }
            // stop at the first pitch with a path, unless that path changes layer: a finer lattice
            // may pass a gap the coarse one misses and save the via
            if best.as_ref().map(|b| b.1.windows(2).all(|s| s[0].0 == s[1].0)).unwrap_or(false) || (best.is_some() && w.late(0.5)) {
                break;
            }
        }
        if best.is_none() {
            // reverse search: the lattice is anchored at the start point, so a tight escape at the
            // far pad (a gap that only one off-lattice line clears) is found from that pad's side
            let mut dps: Vec<(f64, usize)> = (0..pads.len()).filter(|&j| done[j]).map(|j| (super::geo::oct_dist(pads[j].0, pp), j)).collect();
            dps.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
            let rgoals: Vec<(LayerId, Pt)> = pls.iter().map(|&l| (l, pp)).collect();
            'rev: for pitch in super::search::pitch_ladder(super::search::base_pitch(w, &prof)) {
                for &(_, j) in dps.iter().take(1) {
                    if w.late(0.9) {
                        break 'rev;
                    }
                    for &l in &pads[j].1 {
                        let q = super::search::Query { net, prof: prof.clone(), span, via_cost: lambda_v, start: (l, pads[j].0), goals: &rgoals, window: ext.inflate(1_000_000), max_exp, max_g: max_len - used, pitch };
                        if let Some(path) = super::search::astar(w, &q) {
                            let len = super::geo::poly_len(&path.iter().map(|x| x.1).collect::<Vec<_>>());
                            let nv = path.windows(2).filter(|s| s[0].0 != s[1].0).count();
                            let c = len + lambda_v * nv as f64;
                            if best.as_ref().map(|b| c < b.0).unwrap_or(true) {
                                best = Some((c, path));
                            }
                        }
                    }
                }
                if best.is_some() {
                    if super::endgame::dbg() {
                        eprintln!("route_tree net {} pad {}: found by reverse search", net, k);
                    }
                    break;
                }
            }
            if let Some((_, ref path)) = best {
                let (sl, s0) = path[0];
                super::reattach::split_at(w, net, sl, s0);
            }
        }
        let Some((_, path)) = best else {
            if super::endgame::dbg() {
                eprintln!("route_tree net {} pad {} at {:?} layers {:?}: no path (goals {}, max_g {:.0})", net, k, pp, pls, goals.len(), max_len - used);
            }
            return fail(w);
        };
        let (el, ep) = *path.last().unwrap();
        super::reattach::split_at(w, net, el, ep);
        if super::search::commit_path(w, net, &prof, span, &path).is_none() {
            return fail(w);
        }
        done[k] = true;
        if w.total_net_wl(net) > max_len {
            return fail(w);
        }
    }
    true
}

/// Complete a partly routed net without ripping it: while its pads form several groups, the pad
/// nearest to the largest group's copper is connected to that copper (A* forward, then reverse
/// from the nearest pad of the group). Returns true if the net ends complete; on failure every item
/// this call added is removed again.
pub fn extend_tree(w: &mut Work, net: NetId, lambda_v: f64, max_exp: usize) -> bool {
    let b = &w.chk.board;
    let sig = b.signal_layers();
    let mut prof = vec![None; b.layers.len()];
    for &l in &sig {
        prof[l as usize] = b.default_profile(net, l);
    }
    let span = if b.spans.is_empty() || b.nets[net as usize].vcap == 0 { None } else { Some(0u32) };
    let stride = prof.iter().flatten().map(|&p| (b.profiles[p as usize].width + b.profiles[p as usize].clr) / 2).max().unwrap_or(200_000).max(25_000);
    let ext = b.extent;
    let pad_layers: Vec<(Pt, Vec<LayerId>)> = b.net_pads[net as usize]
        .iter()
        .map(|&p| {
            let pd = &b.pads[p as usize];
            let cl = super::topo::conn_layers(pd);
            (pd.pos, sig.iter().copied().filter(|&l| cl & layer_bit(l) != 0 && prof[l as usize].is_some()).collect())
        })
        .collect();
    // splits change item ids, so failure restores the whole net as it was
    let sv = {
        let t = w.topo(net);
        Saved { net, segs: t.segs.clone(), vias: t.vias.clone() }
    };
    let undo = |w: &mut Work, sv: &Saved| {
        restore(w, sv);
        false
    };
    for _ in 0..pad_layers.len() {
        if w.late(0.9) {
            return undo(w, &sv);
        }
        let t = w.topo(net);
        let (nroot, proot) = t.labels();
        let mut cnt: std::collections::HashMap<usize, usize> = std::collections::HashMap::new();
        for (k, &r) in proot.iter().enumerate() {
            if !pad_layers[k].1.is_empty() {
                *cnt.entry(r).or_default() += 1;
            }
        }
        if cnt.len() <= 1 {
            return true;
        }
        let main = *cnt.iter().max_by(|a, b| a.1.cmp(b.1).then(b.0.cmp(a.0))).unwrap().0;
        // goals: copper and pads of the main group
        let mut goals: Vec<(LayerId, Pt)> = Vec::new();
        for (si, s) in t.segs.iter().enumerate() {
            if nroot[t.seg_nodes[si].0] != main {
                continue;
            }
            let ((sx, sy), n) = super::geo::oct_step(s.a, s.b);
            let diag = sx != 0 && sy != 0;
            let st = if diag { (stride as f64 / std::f64::consts::SQRT_2) as i64 } else { stride }.max(1);
            let mut k = 0;
            while k <= n {
                goals.push((s.layer, Pt::new(s.a.x + k * sx, s.a.y + k * sy)));
                if k == n {
                    break;
                }
                k = (k + st).min(n);
            }
        }
        for (n, &(l, p)) in t.nodes.iter().enumerate() {
            if nroot[n] == main && t.node_via[n].is_some() {
                goals.push((l, p));
            }
        }
        for (k, (p, ls)) in pad_layers.iter().enumerate() {
            if proot[k] == main {
                for &l in ls {
                    goals.push((l, *p));
                }
            }
        }
        goals.sort_unstable_by_key(|&(l, p)| (l, p.x, p.y));
        goals.dedup();
        // the outside pad nearest to the main group
        let mut best_k = None;
        let mut best_d = f64::INFINITY;
        for (k, (p, ls)) in pad_layers.iter().enumerate() {
            if proot[k] == main || ls.is_empty() {
                continue;
            }
            for &(_, g) in &goals {
                let d = super::geo::oct_dist(*p, g);
                if d < best_d {
                    best_d = d;
                    best_k = Some(k);
                }
            }
        }
        let Some(k) = best_k else { return undo(w, &sv) };
        let (pp, ref pls) = pad_layers[k];
        let mut best: Option<(f64, Vec<(LayerId, Pt)>)> = None;
        let consider = |best: &mut Option<(f64, Vec<(LayerId, Pt)>)>, path: Vec<(LayerId, Pt)>| {
            let len = super::geo::poly_len(&path.iter().map(|x| x.1).collect::<Vec<_>>());
            let nv = path.windows(2).filter(|s| s[0].0 != s[1].0).count();
            let c = len + lambda_v * nv as f64;
            if best.as_ref().map(|b| c < b.0).unwrap_or(true) {
                *best = Some((c, path));
            }
        };
        for pitch in super::search::pitch_ladder(super::search::base_pitch(w, &prof)) {
            for &l in pls {
                let q = super::search::Query { net, prof: prof.clone(), span, via_cost: lambda_v, start: (l, pp), goals: &goals, window: ext.inflate(1_000_000), max_exp, max_g: f64::INFINITY, pitch };
                if let Some(path) = super::search::astar(w, &q) {
                    consider(&mut best, path);
                }
            }
            if best.is_some() || w.late(0.9) {
                break;
            }
        }
        if best.is_none() {
            // reverse: from the main group's pad nearest to pp
            let mut mp: Option<(f64, usize)> = None;
            for (j, (p, ls)) in pad_layers.iter().enumerate() {
                if proot[j] == main && !ls.is_empty() {
                    let d = super::geo::oct_dist(*p, pp);
                    if mp.map(|m| d < m.0).unwrap_or(true) {
                        mp = Some((d, j));
                    }
                }
            }
            if let Some((_, j)) = mp {
                let rgoals: Vec<(LayerId, Pt)> = pls.iter().map(|&l| (l, pp)).collect();
                for pitch in super::search::pitch_ladder(super::search::base_pitch(w, &prof)) {
                    if w.late(0.9) {
                        break;
                    }
                    for &l in &pad_layers[j].1 {
                        let q = super::search::Query { net, prof: prof.clone(), span, via_cost: lambda_v, start: (l, pad_layers[j].0), goals: &rgoals, window: ext.inflate(1_000_000), max_exp, max_g: f64::INFINITY, pitch };
                        if let Some(path) = super::search::astar(w, &q) {
                            consider(&mut best, path);
                        }
                    }
                    if best.is_some() {
                        break;
                    }
                }
            }
        }
        let Some((_, path)) = best else {
            if super::endgame::dbg() {
                eprintln!("extend_tree net {} pad {} at {:?}: no path ({} groups)", net, k, pp, cnt.len());
            }
            return undo(w, &sv);
        };
        let (sl, s0) = path[0];
        super::reattach::split_at(w, net, sl, s0);
        let (el, ep) = *path.last().unwrap();
        super::reattach::split_at(w, net, el, ep);
        if super::search::commit_path(w, net, &prof, span, &path).is_none() {
            return undo(w, &sv);
        }
    }
    if w.topo(net).groups() != 1 {
        return undo(w, &sv);
    }
    true
}

/// Saved copy of a net's items (for transactional re-routes).
pub struct Saved {
    pub net: NetId,
    pub segs: Vec<super::topo::SegRec>,
    pub vias: Vec<super::topo::ViaRec>,
}

/// Rip every item of `net`; returns what was there.
pub fn rip(w: &mut Work, net: NetId) -> Saved {
    let t = w.topo(net);
    let sv = Saved { net, segs: t.segs.clone(), vias: t.vias.clone() };
    for s in &sv.segs {
        w.remove(s.id);
    }
    for v in &sv.vias {
        w.remove(v.id);
    }
    sv
}

/// Remove whatever the net has now and put the saved items back.
pub fn restore(w: &mut Work, sv: &Saved) {
    let ids = w.by_net[sv.net as usize].clone();
    for id in ids {
        w.remove(id);
    }
    for s in &sv.segs {
        w.add_seg(s.pid.max(0) as ProfId, s.layer, s.a, s.b, sv.net, &s.flags);
    }
    for v in &sv.vias {
        w.add_via(v.span, v.p, sv.net, &v.flags);
    }
}

/// 4c: rip the net and route it again with vias priced lambda_v; accepted if it has fewer vias and
/// the WL increase is at most lambda_v per removed via.
pub fn reroute_net(w: &mut Work, net: NetId, lambda_v: f64) -> bool {
    let t = w.topo(net);
    let nv0 = t.vias.len();
    if nv0 <= via_lb(w, net) || t.segs.iter().any(|s| s.fixed()) || t.vias.iter().any(|v| v.fixed()) {
        return false;
    }
    let wl0: f64 = t.segs.iter().map(|s| super::geo::elen(s.a, s.b)).sum();
    let g0 = t.groups();
    let sv = rip(w, net);
    let budget = wl0 + lambda_v * nv0 as f64;
    if route_tree(w, net, lambda_v, budget, 30_000) {
        let t1 = w.topo(net);
        let nv = t1.vias.len();
        let wl = w.total_net_wl(net);
        if nv < nv0 && wl - wl0 <= lambda_v * (nv0 - nv) as f64 && t1.groups() <= g0 {
            cleanup::clean_net(w, net);
            return true;
        }
    }
    restore(w, &sv);
    false
}
pub fn run(w: &mut Work, lambda_v: f64) -> ViaStats {
    let mut st = ViaStats::default();
    for net in 1..w.chk.board.nets.len() as NetId {
        if w.by_net[net as usize].is_empty() || w.chk.board.nets[net as usize].kind == 'Z' {
            continue;
        }
        if w.late(0.8) {
            break;
        }
        let dbg = super::endgame::dbg();
        let g0 = if dbg { w.topo(net).groups() } else { 0 };
        let (f, r) = reassign_net(w, net);
        st.flipped += f;
        st.vias_removed += r;
        // 4d: the net together with each of its nearest neighbours
        if w.topo(net).vias.len() > via_lb(w, net) && !w.late(0.7) {
            for m in super::endgame::neighbours(w, net, 500_000).into_iter().take(3) {
                if w.chk.board.nets[m as usize].kind == 'Z' || w.late(0.7) {
                    continue;
                }
                let r = joint_reassign(w, net, m);
                st.vias_removed += r;
                st.joint += r;
                if r > 0 && w.topo(net).vias.len() <= via_lb(w, net) {
                    break;
                }
            }
        }
        if dbg && w.topo(net).groups() > g0 {
            eprintln!("viaelim: net {} split by reassign ({} -> {})", net, g0, w.topo(net).groups());
        }
        let before = w.topo(net).vias.len();
        if before > 0 {
            let b = bridges_net(w, net, lambda_v);
            st.bridges += b;
            if dbg && w.topo(net).groups() > g0 {
                eprintln!("viaelim: net {} split by bridges ({} -> {})", net, g0, w.topo(net).groups());
            }
            if w.topo(net).vias.len() > via_lb(w, net) && !w.late(0.7) && reroute_net(w, net, lambda_v) {
                st.rerouted += 1;
            }
            if dbg && w.topo(net).groups() > g0 {
                eprintln!("viaelim: net {} split by reroute ({} -> {})", net, g0, w.topo(net).groups());
            }
            let after = w.topo(net).vias.len();
            st.vias_removed += before.saturating_sub(after);
        }
    }
    st
}
