//! S5 pass 7 (ARCH 搂4.5): budget end-game against the human via/WL caps, small-board version.
//! (a) every net is ripped and routed again alone (others hard), longest detour first;
//! (b) for the worst nets, the net and one blocking neighbour are ripped together and routed in
//!     both orders. A move is kept only if the board potential
//!     Psi = max(0, V - V*)/max(1, V*) + max(0, WL - WL*)/WL* does not grow and the priced cost
//!     WL + lambda_v * V drops, or Psi drops. Targets V*, WL* come from the environment variable
//!     PCBR_TARGETS ("vias=<n>,wl_nm=<n>": the human via count and like-for-like WL, set by
//!     pipeline.py) only with PCBR_HUMAN_REF=1 (measurement). By default (`Targets::own`) nothing of the
//!     human's is read: Psi is 0, every move is kept only if our own cost WL + lambda_v * V drops (moved
//!     nets complete, the checker's rules hold), and the via moves of (c) and the detour moves of (d) run
//!     while the board has vias / detours, a move improves and the work budget lasts (searches at lambda_v
//!     and the existing raised / lowered steps, acceptance always at lambda_v). Owner: D.
use super::geo::oct_dist;
use super::topo::Work;
use super::viaelim::{restore, rip, route_tree, Saved};
use crate::board::NetId;
use crate::geom::{BBox, Pt};

/// Own mode (no human via target): the random global orders of (c) stop after this many tries in a row
/// that kept nothing (convergence). Interim, leak-free baseline (coordinator 11-14).
const OWN_STALL: usize = 20;

#[derive(Default, Debug, Clone, Copy)]
pub struct EndStats {
    pub solo: usize,
    pub pairs: usize,
    pub gain: f64,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Targets {
    pub vias: Option<f64>,
    pub wl: Option<f64>,
    /// our own objective only (no human caps): the default, see the module doc
    pub own: bool,
}

pub fn targets_from_env() -> Targets {
    let mut t = Targets::default();
    if !super::human_ref() {
        t.own = true;
        return t;
    }
    if let Ok(s) = std::env::var("PCBR_TARGETS") {
        for kv in s.split(',') {
            let mut it = kv.splitn(2, '=');
            let (k, v) = (it.next().unwrap_or(""), it.next().unwrap_or(""));
            if let Ok(x) = v.trim().parse::<f64>() {
                match k.trim() {
                    "vias" => t.vias = Some(x),
                    "wl_nm" => t.wl = Some(x),
                    _ => {}
                }
            }
        }
    }
    t
}

pub fn dbg() -> bool {
    std::env::var("PCBR_DEBUG").is_ok()
}

fn psi(t: &Targets, v: f64, wl: f64) -> f64 {
    let mut p = 0.0;
    if let Some(tv) = t.vias {
        p += (v - tv).max(0.0) / tv.max(1.0);
    }
    if let Some(tw) = t.wl {
        if tw > 0.0 {
            p += (wl - tw).max(0.0) / tw;
        }
    }
    p
}

/// Octilinear MST length of the net's pad centres (a lower bound proxy for its WL).
fn mst(w: &Work, net: NetId) -> f64 {
    let b = &w.chk.board;
    let pts: Vec<_> = b.net_pads[net as usize].iter().map(|&p| b.pads[p as usize].pos).collect();
    let n = pts.len();
    if n < 2 {
        return 0.0;
    }
    let mut inq = vec![false; n];
    let mut d = vec![f64::INFINITY; n];
    d[0] = 0.0;
    let mut tot = 0.0;
    for _ in 0..n {
        let mut k = usize::MAX;
        for i in 0..n {
            if !inq[i] && (k == usize::MAX || d[i] < d[k]) {
                k = i;
            }
        }
        inq[k] = true;
        tot += d[k];
        for i in 0..n {
            if !inq[i] {
                let x = oct_dist(pts[k], pts[i]);
                if x < d[i] {
                    d[i] = x;
                }
            }
        }
    }
    tot
}

struct Board {
    v: f64,
    wl: f64,
}

fn state(w: &Work) -> Board {
    Board { v: w.n_vias() as f64, wl: w.total_wl() }
}

fn better(t: &Targets, lam: f64, old: &Board, new: &Board) -> bool {
    let (p0, p1) = (psi(t, old.v, old.wl), psi(t, new.v, new.wl));
    if p1 < p0 - 1e-9 {
        return true;
    }
    p1 <= p0 + 1e-12 && new.wl + lam * new.v < old.wl + lam * old.v - 1000.0
}

fn routable(w: &Work, net: NetId) -> bool {
    let t = w.topo(net);
    w.chk.board.net_pads[net as usize].len() >= 2
        && !t.segs.is_empty()
        && !t.segs.iter().any(|s| s.fixed())
        && !t.vias.iter().any(|v| v.fixed())
        && t.pad_groups(&vec![false; t.segs.len()], &vec![false; t.vias.len()]) == 1
        && w.chk.board.nets[net as usize].kind != 'Z'
}

/// (a) one net alone.
fn solo(w: &mut Work, net: NetId, lam: f64, tg: &Targets) -> Option<f64> {
    solo_a(w, net, lam, lam, tg)
}

/// `solo` routed at via price `lam` and kept by `better` priced at `lam_acc`.
fn solo_a(w: &mut Work, net: NetId, lam: f64, lam_acc: f64, tg: &Targets) -> Option<f64> {
    let before = state(w);
    let wl0 = w.total_net_wl(net);
    let v0 = w.net_vias(net) as f64;
    let sv = rip(w, net);
    let budget = wl0 + lam * v0;
    let routed = route_tree(w, net, lam, budget, 20_000) && w.topo(net).groups() == 1;
    if routed {
        super::pulltight::pull_net(w, net);
        let after = state(w);
        if dbg() {
            eprintln!("solo net {} wl {:.0}->{:.0} v {}->{} better {}", net, wl0, w.total_net_wl(net), v0, w.net_vias(net), better(tg, lam_acc, &before, &after));
        }
        if better(tg, lam_acc, &before, &after) {
            return Some(before.wl - after.wl);
        }
    } else if dbg() {
        eprintln!("solo net {} route failed (wl0 {:.0} budget {:.0})", net, wl0, budget);
    }
    restore(w, &sv);
    None
}

/// (b) the net with one neighbour, both routing orders.
fn pair(w: &mut Work, a: NetId, b: NetId, lam: f64, tg: &Targets) -> Option<f64> {
    pair_a(w, a, b, lam, lam, tg)
}

/// `pair` routed at via price `lam` and kept by `better` priced at `lam_acc`.
fn pair_a(w: &mut Work, a: NetId, b: NetId, lam: f64, lam_acc: f64, tg: &Targets) -> Option<f64> {
    let before = state(w);
    let sa = rip(w, a);
    let sb = rip(w, b);
    let wl_a: f64 = sa.segs.iter().map(|s| super::geo::elen(s.a, s.b)).sum();
    let wl_b: f64 = sb.segs.iter().map(|s| super::geo::elen(s.a, s.b)).sum();
    let cap = wl_a + wl_b + lam * (sa.vias.len() + sb.vias.len()) as f64;
    for order in [[a, b], [b, a]] {
        let mut ok = true;
        for &n in &order {
            if !route_tree(w, n, lam, cap, 20_000) || w.topo(n).groups() != 1 {
                ok = false;
                break;
            }
        }
        if ok {
            super::pulltight::pull_net(w, a);
            super::pulltight::pull_net(w, b);
            let after = state(w);
            if better(tg, lam_acc, &before, &after) {
                return Some(before.wl - after.wl);
            }
        }
        // clear both before the next order
        for n in [a, b] {
            let ids = w.by_net[n as usize].clone();
            for id in ids {
                w.remove(id);
            }
        }
    }
    restore_both(w, &sa, &sb);
    None
}

/// Several nets ripped together and routed in the given order (each capped by the group's old
/// priced cost), with a via cost per net (`lams[i]` for `order[i]`); kept only if every net ends
/// complete and `better`, priced at `lam`, holds.
fn multi_l(w: &mut Work, order: &[NetId], lams: &[f64], lam: f64, tg: &Targets) -> Option<f64> {
    let before = state(w);
    let saved: Vec<Saved> = order.iter().map(|&n| rip(w, n)).collect();
    let lmax = lams.iter().cloned().fold(lam, f64::max);
    let cap: f64 = saved.iter().map(|s| s.segs.iter().map(|x| super::geo::elen(x.a, x.b)).sum::<f64>() + lmax * s.vias.len() as f64).sum::<f64>() + lmax;
    let ok = order.iter().zip(lams).all(|(&n, &l)| {
        let r = route_tree(w, n, l, cap, 20_000) && w.topo(n).groups() == 1;
        if !r && dbg() {
            eprintln!("multi {:?}: net {} failed", order, n);
        }
        r
    });
    if ok {
        for &n in order {
            super::pulltight::pull_net(w, n);
        }
        let after = state(w);
        if dbg() {
            eprintln!("multi {:?}: v {}->{} wl {:.0}->{:.0} better {}", order, before.v, after.v, before.wl, after.wl, better(tg, lam, &before, &after));
        }
        if better(tg, lam, &before, &after) {
            return Some(before.wl - after.wl);
        }
    }
    for &n in order {
        let ids = w.by_net[n as usize].clone();
        for id in ids {
            w.remove(id);
        }
    }
    for s in &saved {
        restore(w, s);
    }
    None
}

fn restore_both(w: &mut Work, sa: &Saved, sb: &Saved) {
    restore(w, sa);
    restore(w, sb);
}

/// Nets with copper inside the box of `net`'s pads (inflated), most items first.
pub(super) fn neighbours(w: &Work, net: NetId, grow: i64) -> Vec<NetId> {
    let b = &w.chk.board;
    let mut bb = BBox::EMPTY;
    for &p in &b.net_pads[net as usize] {
        bb.add_pt(b.pads[p as usize].pos);
    }
    let bb = bb.inflate(grow);
    let mut cnt: std::collections::HashMap<NetId, usize> = Default::default();
    for (_, it) in w.chk.routed.iter() {
        if it.net != net && it.net != 0 && it.bbox().overlaps(&bb) {
            *cnt.entry(it.net).or_default() += 1;
        }
    }
    let mut v: Vec<_> = cnt.into_iter().collect();
    v.sort_by(|x, y| y.1.cmp(&x.1).then(x.0.cmp(&y.0)));
    v.into_iter().map(|x| x.0).collect()
}

/// Completion repair for a net whose pads are not all connected (and which solo routing could not
/// finish): rip it together with one neighbour (up to 4 tried), route the open net first, then the
/// neighbour; kept only if both end complete. Criterion 1 ranks above criterion 3, so the cost may
/// grow. Returns true if the net is complete afterwards.
/// Nets whose copper lies within `r` of a pad of `net`, nearest first: on a large board these are
/// what encloses a pad (the escape blockers), not the nets with most copper in the net's box.
fn pad_blockers(w: &Work, net: NetId, r: i64) -> Vec<NetId> {
    let b = &w.chk.board;
    let mut best: std::collections::HashMap<NetId, f64> = Default::default();
    for &p in &b.net_pads[net as usize] {
        let c = b.pads[p as usize].pos;
        let bb = BBox::of_pt(c).inflate(r);
        for (_, it) in w.chk.routed.iter() {
            if it.net == net || it.net == 0 || !it.bbox().overlaps(&bb) {
                continue;
            }
            let ib = it.bbox();
            let d = oct_dist(c, Pt::new(ib.cx(), ib.cy()));
            let e = best.entry(it.net).or_insert(f64::INFINITY);
            if d < *e {
                *e = d;
            }
        }
    }
    let mut v: Vec<_> = best.into_iter().collect();
    v.sort_by(|x, y| x.1.partial_cmp(&y.1).unwrap_or(std::cmp::Ordering::Equal).then(x.0.cmp(&y.0)));
    v.into_iter().map(|x| x.0).collect()
}

pub fn complete_with_ripup(w: &mut Work, net: NetId, lam: f64) -> bool {
    let mut cand = pad_blockers(w, net, 1_000_000);
    cand.truncate(3);
    for m in neighbours(w, net, 2_000_000) {
        if !cand.contains(&m) {
            cand.push(m);
        }
    }
    let nb: Vec<NetId> = cand
        .into_iter()
        .filter(|&m| {
            let t = w.topo(m);
            w.chk.board.nets[m as usize].kind != 'Z' && t.groups() == 1 && !t.segs.iter().any(|s| s.fixed()) && !t.vias.iter().any(|v| v.fixed())
        })
        .take(4)
        .collect();
    if dbg() {
        eprintln!("complete_with_ripup net {} neighbours {:?}", net, nb);
    }
    // candidate rip sets with routing orders: each neighbour alone (both orders), then the open
    // net with the first three neighbours (open net first; neighbours forward and reversed)
    let mut tries: Vec<Vec<NetId>> = Vec::new();
    for &m in &nb {
        tries.push(vec![net, m]);
        tries.push(vec![m, net]);
    }
    if nb.len() >= 2 {
        let k = nb.len().min(3);
        let mut f = vec![net];
        f.extend_from_slice(&nb[..k]);
        let mut r = vec![net];
        r.extend(nb[..k].iter().rev());
        tries.push(f);
        tries.push(r);
    }
    for order in tries {
        if w.late(0.6) {
            return false;
        }
        let saved: Vec<Saved> = order.iter().map(|&n| rip(w, n)).collect();
        let ok = order.iter().all(|&n| route_tree(w, n, lam, f64::INFINITY, 40_000) && w.topo(n).groups() == 1);
        if dbg() {
            eprintln!("  rip-up order {:?}: {}", order, ok);
        }
        if ok {
            for &n in &order {
                super::pulltight::pull_net(w, n);
            }
            return true;
        }
        for &n in &order {
            let ids = w.by_net[n as usize].clone();
            for id in ids {
                w.remove(id);
            }
        }
        for s in &saved {
            restore(w, s);
        }
    }
    false
}

pub fn run(w: &mut Work, lam: f64, tg: &Targets) -> EndStats {
    let mut st = EndStats::default();
    let nn = w.chk.board.nets.len() as NetId;
    // detour of every routed net: WL - MST
    let mut order: Vec<(f64, NetId)> = (1..nn).filter(|&n| routable(w, n)).map(|n| (w.total_net_wl(n) - mst(w, n) + lam * w.net_vias(n) as f64, n)).collect();
    order.sort_by(|x, y| y.0.partial_cmp(&x.0).unwrap_or(std::cmp::Ordering::Equal));
    for &(ex, n) in &order {
        if w.late(0.55) {
            break;
        }
        if ex < 50_000.0 {
            break;
        }
        if let Some(g) = solo(w, n, lam, tg) {
            st.solo += 1;
            st.gain += g;
        }
    }
    // pairs for the worst remaining nets
    let mut order: Vec<(f64, NetId)> = (1..nn).filter(|&n| routable(w, n)).map(|n| (w.total_net_wl(n) - mst(w, n) + lam * w.net_vias(n) as f64, n)).collect();
    order.sort_by(|x, y| y.0.partial_cmp(&x.0).unwrap_or(std::cmp::Ordering::Equal));
    for &(ex, n) in order.iter().take(6) {
        if ex < 200_000.0 {
            break;
        }
        for m in neighbours(w, n, 1_000_000).into_iter().take(3) {
            if w.late(0.7) {
                return st;
            }
            if !routable(w, m) || !routable(w, n) {
                continue;
            }
            if let Some(g) = pair(w, n, m, lam, tg) {
                st.pairs += 1;
                st.gain += g;
                break;
            }
        }
    }
    via_excess(w, lam, tg, &mut st);
    wl_excess(w, lam, tg, &mut st);
    st
}

/// (d) WL above the human WL* while vias are at or below V*: nets with the largest detour are
/// routed with a low via cost (alone, or together with a neighbour that has vias, which is routed
/// with a high via cost: a via moves from one net to the other when that shortens the board).
/// Own mode (`tg.own`): no WL* gate; the low-price searches are kept only if WL + lambda_v * V drops.
fn wl_excess(w: &mut Work, lam: f64, tg: &Targets, st: &mut EndStats) {
    let tw = if tg.own {
        0.0
    } else {
        let (Some(_), Some(tw)) = (tg.vias, tg.wl) else { return };
        tw
    };
    if state(w).wl <= tw || w.late(0.8) {
        return;
    }
    let lam_lo = (lam / 10.0).max(1_000_000.0);
    let lam_hi = (lam * 4.0).min(200e6);
    // the price `solo` keeps a move at: lam_lo as before with the human caps (Psi decides), lam in own mode
    let acc_lo = if tg.own { lam } else { lam_lo };
    let nn = w.chk.board.nets.len() as NetId;
    let mut order: Vec<(f64, NetId)> = (1..nn).filter(|&n| routable(w, n)).map(|n| (w.total_net_wl(n) - mst(w, n), n)).collect();
    order.sort_by(|x, y| y.0.partial_cmp(&x.0).unwrap_or(std::cmp::Ordering::Equal));
    for &(ex, n) in order.iter().take(8) {
        if ex < 200_000.0 || w.late(0.85) || state(w).wl <= tw {
            return;
        }
        if !routable(w, n) {
            continue;
        }
        if let Some(g) = solo_a(w, n, lam_lo, acc_lo, tg) {
            st.solo += 1;
            st.gain += g;
            if dbg() {
                eprintln!("wl_excess solo net {} ok, wl now {:.0}", n, w.total_wl());
            }
            continue;
        }
        let nb: Vec<NetId> = neighbours(w, n, 1_000_000).into_iter().filter(|&m| w.net_vias(m) > 0 && routable(w, m)).take(3).collect();
        for &m in &nb {
            if w.late(0.85) {
                return;
            }
            if !routable(w, n) || !routable(w, m) {
                continue;
            }
            let mut won = false;
            for (ord, ls) in [([m, n], [lam_hi, lam_lo]), ([n, m], [lam_lo, lam_hi])] {
                if let Some(g) = multi_l(w, &ord, &ls, lam, tg) {
                    st.pairs += 1;
                    st.gain += g;
                    won = true;
                    if dbg() {
                        eprintln!("wl_excess swap {:?} ok, wl now {:.0} vias {}", ord, w.total_wl(), w.n_vias());
                    }
                    break;
                }
            }
            if won {
                break;
            }
        }
    }
}

/// (c) more vias than the human target V*: while WL is below WL* every removed via is worth up to
/// the WL headroom, so nets with vias are routed again (alone, then with each of up to four
/// neighbours) with the via cost raised to that headroom. Kept only if Psi drops (`better`).
/// Own mode (`tg.own`): no V* / WL*. The same moves run while the board has vias, a move improves and
/// the work budget lasts; the human's WL headroom drops out of the search price (lam, and the existing
/// x3 / x4 steps), and a move is kept only if WL + lambda_v * V drops.
fn via_excess(w: &mut Work, lam: f64, tg: &Targets, st: &mut EndStats) {
    let (tv, tw) = if tg.own {
        (0.0, f64::INFINITY)
    } else {
        let (Some(tv), Some(tw)) = (tg.vias, tg.wl) else { return };
        (tv, tw)
    };
    // the search price: with the caps the WL headroom (at least lam); own mode lam
    let price = |wl: f64| if tg.own { lam } else { lam.max((tw - wl).min(200e6)) };
    // the acceptance price: the search price with the caps (Psi guards WL), lam in own mode
    let acc = |l: f64| if tg.own { lam } else { l };
    // small boards: the negotiated re-route of the whole board first (it is the move that finds
    // detours which keep other nets on one layer); the per-net moves below then polish
    {
        let s = state(w);
        let nn = w.chk.board.nets.len() as NetId;
        let all: Vec<NetId> = (1..nn).filter(|&n| routable(w, n)).collect();
        if s.v > tv && all.len() >= 2 && all.len() <= 16 && !w.late(0.4) {
            // the via price at the WL headroom, then three times that (the WL cap is guarded by Psi);
            // own mode: lam, then 3 lam
            for mult in [1.0, 3.0] {
                let s = state(w);
                if s.v <= tv || w.late(0.5) {
                    break;
                }
                let lam_e = if tg.own { lam * mult } else { lam.max((tw - s.wl).max(0.0).min(200e6)) * mult };
                let lam_a = acc(lam_e);
                let accept = |w: &Work| better(tg, lam_a, &s, &state(w)) && state(w).v < s.v;
                let ok = super::negotiate::negotiate(w, &all, lam_e, &accept, 30);
                if dbg() {
                    eprintln!("via_excess negotiate x{}: {} vias now {} wl {:.0}", mult, ok, w.n_vias(), w.total_wl());
                }
                if ok {
                    st.pairs += 1;
                    st.gain += s.wl - state(w).wl;
                }
            }
        }
    }
    for _round in 0..2 {
        let s = state(w);
        if s.v <= tv || w.late(0.8) {
            return;
        }
        let lam_e = price(s.wl);
        let lam_a = acc(lam_e);
        let nn = w.chk.board.nets.len() as NetId;
        let mut nets: Vec<(usize, NetId)> = (1..nn).filter(|&n| w.net_vias(n) > 0 && routable(w, n)).map(|n| (w.net_vias(n), n)).collect();
        nets.sort_by(|x, y| y.0.cmp(&x.0).then(x.1.cmp(&y.1)));
        let mut changed = false;
        for &(_, n) in &nets {
            if w.late(0.8) || state(w).v <= tv {
                return;
            }
            if w.net_vias(n) == 0 || !routable(w, n) {
                continue;
            }
            if let Some(g) = solo_a(w, n, lam_e, lam_a, tg) {
                st.solo += 1;
                st.gain += g;
                changed = true;
                if dbg() {
                    eprintln!("via_excess solo net {} ok, vias now {}", n, w.n_vias());
                }
                continue;
            }
            let nb: Vec<NetId> = neighbours(w, n, 1_000_000).into_iter().filter(|&m| routable(w, m)).take(4).collect();
            let mut won = false;
            for &m in &nb {
                if w.late(0.8) {
                    return;
                }
                if !routable(w, m) || !routable(w, n) {
                    continue;
                }
                if let Some(g) = pair_a(w, n, m, lam_e, lam_a, tg) {
                    st.pairs += 1;
                    st.gain += g;
                    changed = true;
                    won = true;
                    if dbg() {
                        eprintln!("via_excess pair {} + {} ok, vias now {}", n, m, w.n_vias());
                    }
                    break;
                }
            }
            // the net with its first three neighbours, the via net first
            if !won && nb.len() >= 2 && !w.late(0.8) && routable(w, n) && nb.iter().all(|&m| routable(w, m)) {
                let k = nb.len().min(3);
                let mut f = vec![n];
                f.extend_from_slice(&nb[..k]);
                let mut r = vec![n];
                r.extend(nb[..k].iter().rev());
                for order in [f, r] {
                    if w.late(0.8) {
                        return;
                    }
                    if let Some(g) = multi_l(w, &order, &vec![lam_e; order.len()], lam_a, tg) {
                        st.pairs += 1;
                        st.gain += g;
                        changed = true;
                        if dbg() {
                            eprintln!("via_excess group {:?} ok, vias now {}", order, w.n_vias());
                        }
                        break;
                    }
                }
            }
        }
        if !changed {
            break;
        }
    }
    // small boards: rip every routable net and route all again in a few global orders
    let s = state(w);
    if s.v <= tv || w.late(0.75) {
        return;
    }
    let lam_e = price(s.wl);
    let lam_a = acc(lam_e);
    let nn = w.chk.board.nets.len() as NetId;
    let all: Vec<NetId> = (1..nn).filter(|&n| routable(w, n)).collect();
    if all.len() < 2 || all.len() > 16 {
        return;
    }
    let pads = |n: NetId| w.chk.board.net_pads[n as usize].len();
    let msts: std::collections::HashMap<NetId, f64> = all.iter().map(|&n| (n, mst(w, n))).collect();
    let vias: std::collections::HashMap<NetId, usize> = all.iter().map(|&n| (n, w.net_vias(n))).collect();
    let mut o1 = all.clone();
    o1.sort_by(|a, b| vias[b].cmp(&vias[a]).then(msts[b].partial_cmp(&msts[a]).unwrap_or(std::cmp::Ordering::Equal)));
    let mut o2 = all.clone();
    o2.sort_by(|a, b| pads(*b).cmp(&pads(*a)).then(a.cmp(b)));
    let mut o3 = all.clone();
    o3.sort_by(|a, b| msts[a].partial_cmp(&msts[b]).unwrap_or(std::cmp::Ordering::Equal));
    for order in [o1, o2, o3] {
        if w.late(0.8) || state(w).v <= tv {
            return;
        }
        if let Some(g) = multi_l(w, &order, &vec![lam_e; order.len()], lam_a, tg) {
            st.pairs += 1;
            st.gain += g;
            if dbg() {
                eprintln!("via_excess global {:?} ok, vias now {}", order, w.n_vias());
            }
        }
    }
    // negotiated re-route of the whole board with the raised via price (other nets soft)
    if !w.late(0.6) && state(w).v > tv {
        let before = state(w);
        let accept = |w: &Work| better(tg, lam_a, &before, &state(w));
        let ok = super::negotiate::negotiate(w, &all, lam_e, &accept, 30);
        if dbg() {
            eprintln!("via_excess negotiate: {} vias now {} wl {:.0}", ok, w.n_vias(), w.total_wl());
        }
        if ok {
            st.pairs += 1;
            st.gain += before.wl - state(w).wl;
        }
    }
    // then random global orders (deterministic seed) while time remains: on boards this small a
    // net order that reaches the human's via count is often only found by trying orders
    let mut rng: u64 = 0x9E37_79B9_7F4A_7C15 ^ (all.len() as u64);
    let mut tries = 0;
    // own mode has no via target to stop at: the orders stop when OWN_STALL tries in a row kept nothing
    let mut stall = 0;
    while tries < 400 && !w.late(0.8) && state(w).v > tv && !(tg.own && stall >= OWN_STALL) {
        tries += 1;
        stall += 1;
        let mut order = all.clone();
        for i in (1..order.len()).rev() {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            let j = (rng % (i as u64 + 1)) as usize;
            order.swap(i, j);
        }
        let l = if tries % 2 == 0 { lam_e } else { (lam_e * 4.0).min(400e6) };
        if let Some(g) = multi_l(w, &order, &vec![l; order.len()], acc(l), tg) {
            stall = 0;
            st.pairs += 1;
            st.gain += g;
            if dbg() {
                eprintln!("via_excess random order #{} {:?} ok, vias now {}", tries, order, w.n_vias());
            }
        }
    }
    if dbg() {
        eprintln!("via_excess random orders tried {}", tries);
    }
}
