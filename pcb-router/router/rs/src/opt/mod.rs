//! S5 post-route optimisation (ARCH §4.5). Owner: D.
//! Passes for M1: 1 cleanup (dangling and redundant copper), 2 pull-tight, 3 branch re-attachment,
//! 4a/4b via elimination (layer reassignment, bridge removal), 6 copper-equivalent trim.
//! Passes 1-4 loop until a round gains < 0.1 % WL and removes no via. Every new item passes the
//! exact checker (`Checker::legal_segment` / `legal_via`); removals and trims only shrink copper.
//! A final full check compares violations against the input: opt never returns more.
//!
//! Human mode: when every input track carries flag H (the human copper of `human.routes`), only
//! the trim runs, on any-angle segments, and the output reports the like-for-like human WL
//! (`STAT wl_nm` trimmed, `STAT wl_center_nm` as drawn).
pub mod cleanup;
pub mod deadend;
pub mod endgame;
pub mod geo;
pub mod negotiate;
pub mod planemerge;
pub mod pulltight;
pub mod reattach;
pub mod search;
pub mod topo;
pub mod trim;
pub mod viaelim;

use crate::board::{Board, LayerId, NetId, ProfId};
use crate::check::Checker;
use crate::geom::Pt;
use crate::index::RoutedGeom;
use crate::routes::Routes;
use crate::StageOpts;
use std::collections::HashSet;
use std::time::Instant;
use topo::Work;
use trim::TSeg;

/// PCBR_HUMAN_REF=1: the old behaviour that reads the human board's numbers (λ_v from WL_h / V_h, the end-game's
/// via / WL caps), for measurement only. Default (coordinator 11-14): S5 reads nothing of the human's.
pub fn human_ref() -> bool {
    std::env::var("PCBR_HUMAN_REF").map(|s| s.trim() == "1").unwrap_or(false)
}

/// λ_v without the human: 50 mm per via. Interim, leak-free baseline (coordinator 11-14): one fixed,
/// board-independent value, the same as py\pipeline.py LAMBDA_FREE_MM (which the pipeline passes as
/// PCBR_LAMBDA_NM) and C's S3; the real replacement comes from the merged Fable direction.
pub const LAMBDA_FREE_NM: f64 = 50e6;

/// λ_v of ARCH §4.3 in nm. Default: PCBR_LAMBDA_NM when set, else LAMBDA_FREE_NM. With PCBR_HUMAN_REF=1: neutral
/// price WL_h / V_h, clamped to [1, 50] mm, and PCBR_LAMBDA_NM (S1's adapted price) within [l0 / 4, 4 l0].
pub fn lambda_v(b: &Board) -> f64 {
    if !human_ref() {
        return match std::env::var("PCBR_LAMBDA_NM").ok().and_then(|s| s.trim().parse::<f64>().ok()) {
            Some(x) if x > 0.0 => x,
            _ => LAMBDA_FREE_NM,
        };
    }
    let (wl, v) = (b.rules.human_wl as f64, b.rules.human_vias as f64);
    let l0 = if v > 0.0 && wl > 0.0 { wl / v } else { 50e6 };
    let l0 = l0.clamp(1e6, 50e6);
    // adapted price from S1 (py\plan_nets.py, ARCH §4.3), within [l0 / 4, 4 l0]
    match std::env::var("PCBR_LAMBDA_NM").ok().and_then(|s| s.trim().parse::<f64>().ok()) {
        Some(x) if x > 0.0 => x.clamp(l0 / 4.0, 4.0 * l0),
        _ => l0,
    }
}

/// PCBR_S5_KEEPNECK=1: S5 loads its input as written: track widths (the plane planner's neck-down stubs are
/// narrower than their profile), via padstacks, VFLASH and LOPEN, as `Checker::load_routes` does. Unset or any
/// other value: the loader of 160ed79, which takes every track's width from its profile (on H02, H11, H13 and
/// H18 of arm D that widened the stubs, the output had violations the input did not, and S5 returned its input).
pub fn keep_neck() -> bool {
    std::env::var("PCBR_S5_KEEPNECK").map(|s| s.trim() == "1").unwrap_or(false)
}

/// The loader under PCBR_S5_KEEPNECK=1: our items into `chk` as written, the rest into `foreign` (as today:
/// tracks with no profile, vias whose span the net's class does not allow).
fn load_as_written(chk: &mut Checker, r: &Routes, foreign: &mut Routes) {
    for t in &r.tracks {
        if t.pid >= 0 && (t.pid as usize) < chk.board.profiles.len() {
            chk.add_segment_w(t.pid as ProfId, t.width, t.layer, t.a, t.b, t.net, &t.flags);
        } else {
            foreign.tracks.push(t.clone());
        }
    }
    let mut ids_v = Vec::with_capacity(r.vias.len());
    for v in &r.vias {
        let id = chk.add_via_pad(v.span, v.p, v.net, v.dia, v.drill, &v.flags);
        if id.is_none() {
            foreign.vias.push(v.clone());
        }
        ids_v.push(id);
    }
    for &(vi, m) in &r.vflash {
        if let Some(Some(id)) = ids_v.get(vi) {
            chk.set_via_flash(*id, m);
        }
    }
    chk.add_openings(&r.lopen);
}

fn via_points(routes: &Routes, b: &Board) -> HashSet<(NetId, LayerId, Pt)> {
    let mut s = HashSet::new();
    for v in &routes.vias {
        if let Some(sp) = b.spans.get(v.span as usize) {
            for l in sp.top..=sp.bot {
                s.insert((v.net, l, v.p));
            }
        }
    }
    s
}

/// FORMAT.md §2 writes T-junctions as split trunks; tolerate writers that do not: split every
/// segment (pid >= 0) at the same-net, same-layer segment end points and via centres that lie
/// exactly on its interior. Returns the number of splits.
fn split_t_junctions(tracks: &mut Vec<crate::routes::Track>, vias: &[crate::routes::Via], b: &Board) -> usize {
    use crate::geom::poly::on_segment;
    use std::collections::HashMap;
    let mut pts: HashMap<(NetId, LayerId), Vec<Pt>> = HashMap::new();
    for t in tracks.iter() {
        let e = pts.entry((t.net, t.layer)).or_default();
        e.push(t.a);
        e.push(t.b);
    }
    for v in vias {
        if let Some(sp) = b.spans.get(v.span as usize) {
            for l in sp.top..=sp.bot {
                pts.entry((v.net, l)).or_default().push(v.p);
            }
        }
    }
    for v in pts.values_mut() {
        v.sort_unstable_by_key(|p| (p.x, p.y));
        v.dedup();
    }
    let mut out = Vec::with_capacity(tracks.len());
    let mut n = 0;
    for t in tracks.iter() {
        if t.pid < 0 {
            out.push(t.clone());
            continue;
        }
        let mut cut: Vec<Pt> = pts
            .get(&(t.net, t.layer))
            .map(|v| v.iter().copied().filter(|&p| p != t.a && p != t.b && on_segment(t.a, t.b, p)).collect())
            .unwrap_or_default();
        if cut.is_empty() {
            out.push(t.clone());
            continue;
        }
        let d2 = |p: &Pt| ((p.x - t.a.x) as i128).pow(2) + ((p.y - t.a.y) as i128).pow(2);
        cut.sort_by_key(d2);
        let mut prev = t.a;
        for p in cut.into_iter().chain(std::iter::once(t.b)) {
            if p != prev {
                let mut s = t.clone();
                s.a = prev;
                s.b = p;
                out.push(s);
                prev = p;
            }
        }
        n += 1;
    }
    *tracks = out;
    n
}

fn human_mode(chk: &Checker, input: &Routes) -> Routes {
    let b = &chk.board;
    let mut segs: Vec<TSeg> = input.tracks.iter().map(|t| TSeg { net: t.net, layer: t.layer, a: t.a, b: t.b, width: t.width, fixed: false, alive: true }).collect();
    let vias = via_points(input, b);
    let wl0 = crate::length::total_length(input);
    let moved = trim::trim(b, &mut segs, &vias, true);
    let mut out = Routes::new(b.hash, "opt-human");
    for (t, s) in input.tracks.iter().zip(&segs) {
        if s.alive && s.a != s.b {
            let mut t2 = t.clone();
            t2.a = s.a;
            t2.b = s.b;
            out.tracks.push(t2);
        }
    }
    out.vias = input.vias.clone();
    out.open = input.open.clone();
    let wl = crate::length::total_length(&out);
    out.stat("mode", "human");
    out.stat("wl_nm", wl.round() as i64);
    out.stat("wl_center_nm", wl0.round() as i64);
    out.stat("trim_saved_nm", (wl0 - wl).round() as i64);
    out.stat("trim_changes", moved);
    out.stat("vias", out.vias.len());
    out
}

/// Pass 6 on the working state: trim our own segments; each change is re-tested.
fn trim_pass(w: &mut Work) -> usize {
    let b = &w.chk.board;
    let mut ids = Vec::new();
    let mut segs = Vec::new();
    let mut vias = HashSet::new();
    for (id, it) in w.chk.routed.iter() {
        match it.geom {
            RoutedGeom::Seg { layer, a, b: bb } => {
                ids.push((id, it.pid, it.flags.clone()));
                let fixed = it.pid < 0 || it.flags.contains('F') || it.flags.contains('H');
                segs.push(TSeg { net: it.net, layer, a, b: bb, width: it.size, fixed, alive: true });
            }
            RoutedGeom::Via { top, bot, p, .. } => {
                for l in top..=bot {
                    vias.insert((it.net, l, p));
                }
            }
        }
    }
    let orig = segs.clone();
    let n = trim::trim(b, &mut segs, &vias, false);
    if n == 0 {
        return 0;
    }
    let mut applied = 0;
    for (k, (s, o)) in segs.iter().zip(&orig).enumerate() {
        let (id, pid, ref flags) = ids[k];
        if !s.alive {
            w.remove(id);
            applied += 1;
        } else if s.a != o.a || s.b != o.b {
            // a shorter capsule on the same line is inside the old one; still re-test
            let was_ok = w.seg_ok(pid, o.layer, o.a, o.b, o.net);
            let now_ok = w.seg_ok(pid, s.layer, s.a, s.b, s.net);
            if now_ok || !was_ok {
                w.remove(id);
                w.add_seg(pid as ProfId, s.layer, s.a, s.b, s.net, flags);
                applied += 1;
            }
        }
    }
    applied
}

fn count_viol(board: &Board, r: &Routes) -> usize {
    let mut c = Checker::new(board.clone());
    c.check_routes(r).len()
}

/// Pad groups per net of a routes file (our connectivity rules), for the final guard.
fn net_groups(board: &Board, r: &Routes) -> Vec<usize> {
    let mut c = Checker::new(board.clone());
    if keep_neck() {
        let mut foreign = Routes::new(r.source, "foreign");
        load_as_written(&mut c, r, &mut foreign);
    } else {
        for t in &r.tracks {
            if t.pid >= 0 && (t.pid as usize) < c.board.profiles.len() {
                c.add_segment(t.pid as ProfId, t.layer, t.a, t.b, t.net, &t.flags);
            }
        }
        for v in &r.vias {
            let _ = c.add_via(v.span, v.p, v.net, &v.flags);
        }
    }
    let w = Work::new(&mut c, 0.0);
    (0..w.chk.board.nets.len() as NetId).map(|n| if n == 0 { 0 } else { w.topo(n).groups() }).collect()
}

/// Pad groups per net of a routes file (our topology, as S5's final guard counts them; `pcbr deadend`).
pub fn pad_groups(board: &Board, r: &Routes) -> Vec<usize> {
    net_groups(board, r)
}

/// PCBR_DRCFIX=1: the dead-end trim (deadend.rs) of `out`, guarded like S5's result: a net whose pad groups (our
/// topology, `net_groups`) would grow keeps its items, and the trim is dropped if it would add a violation. Returns
/// the routes (trimmed, or `out` unchanged) and what was removed.
pub fn deadend_guarded(chk: &Checker, out: &Routes) -> (Routes, deadend::Stats) {
    let board = &chk.board;
    let g0 = net_groups(board, out);
    let mut skip = std::collections::BTreeSet::new();
    for _ in 0..4 {
        let (cand, mut st) = deadend::trim(chk, out, &skip);
        st.guard_nets = skip.len();
        if st.tracks + st.vias == 0 {
            return (out.clone(), st);
        }
        let g1 = net_groups(board, &cand);
        let bad: Vec<NetId> = (0..g0.len()).filter(|&n| g1[n] > g0[n]).map(|n| n as NetId).collect();
        if !bad.is_empty() {
            eprintln!("pcbr opt: dead-end trim: nets {:?} lost connections in our topology; left as they were", bad);
            skip.extend(bad);
            continue;
        }
        let (v0, v1) = (count_viol(board, out), count_viol(board, &cand));
        if v1 > v0 {
            eprintln!("pcbr opt: dead-end trim: {} -> {} violations; dropped", v0, v1);
            st.dropped = true;
            st.viol_after = Some(v0);
            return (out.clone(), st);
        }
        st.viol_after = Some(v1);
        return (cand, st);
    }
    (out.clone(), deadend::Stats { dropped: true, guard_nets: skip.len(), ..Default::default() })
}

/// PCBR_TRIM_FINAL=1 (`pcbr trimfinal`, pipeline.py `_trim_final`): deadend::trim_final of the final output, guarded
/// like `deadend_guarded` but strictly: a net whose pad groups (our topology) differ at all keeps its items (removal
/// can only split a group, so an equal count is an equal partition), and the trim is dropped if it would add a
/// violation. Returns the routes (trimmed, or `out` unchanged) and what was removed.
pub fn deadend_final(chk: &Checker, out: &Routes) -> (Routes, deadend::Stats) {
    let board = &chk.board;
    let g0 = net_groups(board, out);
    let mut skip = std::collections::BTreeSet::new();
    for _ in 0..4 {
        let (cand, mut st) = deadend::trim_final(chk, out, &skip);
        st.guard_nets = skip.len();
        if st.tracks + st.vias == 0 {
            return (out.clone(), st);
        }
        let g1 = net_groups(board, &cand);
        let bad: Vec<NetId> = (0..g0.len()).filter(|&n| g1[n] != g0[n]).map(|n| n as NetId).collect();
        if !bad.is_empty() {
            eprintln!("pcbr trimfinal: nets {:?} changed pad groups in our topology; left as they were", bad);
            skip.extend(bad);
            continue;
        }
        let (v0, v1) = (count_viol(board, out), count_viol(board, &cand));
        if v1 > v0 {
            eprintln!("pcbr trimfinal: {} -> {} violations; dropped", v0, v1);
            st.dropped = true;
            st.viol_after = Some(v0);
            return (out.clone(), st);
        }
        st.viol_after = Some(v1);
        return (cand, st);
    }
    (out.clone(), deadend::Stats { dropped: true, guard_nets: skip.len(), ..Default::default() })
}

/// PCBR_S5_GUARD=1: the graded guard (rung G, G_SYNTH_20261120.md switch 1). When S5's result has more violations
/// than its input, or a net with more pad groups, give back only the offending nets (level 1), else run cleanup alone
/// on the input (level 2), else return the input (level 3, today's fallback). Unset or any other value: 160ed79's guard.
pub fn guard_on() -> bool {
    std::env::var("PCBR_S5_GUARD").map(|s| s.trim() == "1").unwrap_or(false)
}

/// Level-1 rounds of the graded guard: each gives back at least one more changed net.
const GUARD_ROUNDS: usize = 6;

/// Per net, the sorted multiset of its items (track: layer, end points in order, width, pid, flags; via: span, centre,
/// padstack, flags), for "did S5 change this net".
fn net_items(r: &Routes) -> std::collections::HashMap<NetId, Vec<String>> {
    let mut m: std::collections::HashMap<NetId, Vec<String>> = std::collections::HashMap::new();
    for t in &r.tracks {
        let (p, q) = if (t.a.x, t.a.y) <= (t.b.x, t.b.y) { (t.a, t.b) } else { (t.b, t.a) };
        m.entry(t.net).or_default().push(format!("T{} {} {} {} {} {} {} {}", t.layer, p.x, p.y, q.x, q.y, t.width, t.pid, t.flags));
    }
    for v in &r.vias {
        m.entry(v.net).or_default().push(format!("V{} {} {} {} {} {}", v.span, v.p.x, v.p.y, v.dia, v.drill, v.flags));
    }
    for v in m.values_mut() {
        v.sort_unstable();
    }
    m
}

/// The net of a violation label of `check_routes` (`T<i>` / `V<i>` of `r`); None for pads, zones and other statics.
fn label_net(r: &Routes, lab: &str) -> Option<NetId> {
    let i: usize = lab.get(1..)?.parse().ok()?;
    match lab.as_bytes().first()? {
        b'T' => r.tracks.get(i).map(|t| t.net),
        b'V' => r.vias.get(i).map(|v| v.net),
        _ => None,
    }
}

/// `cand` with every item of the nets in `bad` replaced by the input's items of those nets (VFLASH kept per via).
fn replace_nets(cand: &Routes, input: &Routes, bad: &std::collections::BTreeSet<NetId>) -> Routes {
    let mut r = cand.clone();
    r.tracks = cand.tracks.iter().filter(|t| !bad.contains(&t.net)).cloned().collect();
    r.tracks.extend(input.tracks.iter().filter(|t| bad.contains(&t.net)).cloned());
    r.vias.clear();
    r.vflash.clear();
    for (src, keep) in [(cand, false), (input, true)] {
        let fl: std::collections::HashMap<usize, u64> = src.vflash.iter().copied().collect();
        for (i, v) in src.vias.iter().enumerate() {
            if bad.contains(&v.net) == keep {
                if let Some(&m) = fl.get(&i) {
                    r.vflash.push((r.vias.len(), m));
                }
                r.vias.push(v.clone());
            }
        }
    }
    r
}

/// Level 1: from S5's result, give back the changed nets that a violation names or that gained pad groups, until the
/// result has no more violations than the input and no net more groups. Returns (result, nets given back, rounds).
fn guard_revert(board: &Board, input: &Routes, out: &Routes, vin: usize, g_in: &[usize], t0: Instant, late_s: f64) -> (Option<Routes>, Vec<NetId>, usize) {
    let k_in = net_items(input);
    let mut cand = out.clone();
    let mut reverted: std::collections::BTreeSet<NetId> = std::collections::BTreeSet::new();
    for round in 0..=GUARD_ROUNDS {
        let viol = Checker::new(board.clone()).check_routes(&cand);
        let g = net_groups(board, &cand);
        let gained: Vec<NetId> = (0..g_in.len()).filter(|&n| g[n] > g_in[n]).map(|n| n as NetId).collect();
        if viol.len() <= vin && gained.is_empty() {
            return (Some(cand), reverted.into_iter().collect(), round);
        }
        if round == GUARD_ROUNDS || (late_s > 0.0 && t0.elapsed().as_secs_f64() > late_s) {
            return (None, reverted.into_iter().collect(), round);
        }
        let k_c = net_items(&cand);
        let changed = |n: NetId| k_in.get(&n) != k_c.get(&n);
        let mut bad = std::collections::BTreeSet::new();
        for v in &viol {
            for lab in [&v.a, &v.b] {
                if let Some(n) = label_net(&cand, lab) {
                    if changed(n) {
                        bad.insert(n);
                    }
                }
            }
        }
        bad.extend(gained.into_iter().filter(|&n| changed(n)));
        if bad.is_empty() {
            return (None, reverted.into_iter().collect(), round);
        }
        cand = replace_nets(&cand, input, &bad);
        reverted.extend(bad);
    }
    (None, reverted.into_iter().collect(), GUARD_ROUNDS)
}

/// Level 2: the input as written, S5's cleanup pass alone (floating islands and dangling stubs of non-zone nets), kept
/// when it has no more violations than the input and no net more pad groups.
fn guard_cleanup(board: &Board, input: &Routes, vin: usize, g_in: &[usize]) -> Option<Routes> {
    let mut c = Checker::new(board.clone());
    let mut foreign = Routes::new(input.source, "foreign");
    load_as_written(&mut c, input, &mut foreign);
    if !foreign.tracks.is_empty() || !foreign.vias.is_empty() {
        let _ = c.check_routes(&foreign);
    }
    {
        let mut w = Work::new(&mut c, 0.0);
        cleanup::run(&mut w);
    }
    let r = c.to_routes("opt");
    let g = net_groups(board, &r);
    if count_viol(board, &r) <= vin && (0..g_in.len()).all(|n| g[n] <= g_in[n]) {
        Some(r)
    } else {
        None
    }
}

/// Nets with pads still in more than one group (the detail stage's OPEN nets and any other): connect
/// the missing pads to the copper already laid (until `late(ext_gate)`), else rip and route the net
/// afresh, else rip neighbours (until `late(rip_gate)`). Small nets first. Returns (completed, tried).
fn repair_open(w: &mut Work, input: &Routes, lam: f64, ext_gate: f64, rip_gate: f64) -> (usize, usize) {
    let mut fixed_open = 0;
    let mut open_nets: Vec<NetId> = input.open.iter().map(|x| x.0).collect();
    for n in 1..w.chk.board.nets.len() as NetId {
        if w.chk.board.net_pads[n as usize].len() >= 2 && !open_nets.contains(&n) && w.topo(n).groups() > 1 {
            open_nets.push(n);
        }
    }
    open_nets.retain(|&n| (n as usize) < w.chk.board.nets.len() && w.topo(n).groups() > 1);
    open_nets.sort_by_key(|&n| (w.chk.board.net_pads[n as usize].len(), n));
    for &net in &open_nets {
        if w.late(ext_gate) || w.chk.board.nets[net as usize].kind == 'Z' {
            continue;
        }
        let t = w.topo(net);
        if t.segs.iter().any(|s| s.fixed()) || t.vias.iter().any(|v| v.fixed()) {
            continue;
        }
        // keep the copper the detail stage laid and connect the missing pads to it
        if !t.segs.is_empty() && viaelim::extend_tree(w, net, lam, 40_000) {
            fixed_open += 1;
            pulltight::pull_net(w, net);
            continue;
        }
        if w.late(rip_gate) {
            continue;
        }
        let sv = viaelim::rip(w, net);
        let ok = viaelim::route_tree(w, net, lam, f64::INFINITY, 40_000) && {
            let t = w.topo(net);
            t.pad_groups(&vec![false; t.segs.len()], &vec![false; t.vias.len()]) == 1
        };
        if ok {
            fixed_open += 1;
            pulltight::pull_net(w, net);
        } else {
            viaelim::restore(w, &sv);
            if endgame::complete_with_ripup(w, net, lam) {
                fixed_open += 1;
            }
        }
    }
    (fixed_open, open_nets.len())
}

/// Load `input` into the checker, run the passes, return the result.
pub fn run(chk: &mut Checker, input: &Routes, opts: &StageOpts) -> Routes {
    let t0 = Instant::now();
    if !input.tracks.is_empty() && input.tracks.iter().all(|t| t.flags.contains('H')) {
        return human_mode(chk, input);
    }
    // T-junctions as split trunks (FORMAT.md §2 connectivity convention)
    let mut input_n = input.clone();
    let n_split = split_t_junctions(&mut input_n.tracks, &input_n.vias, &chk.board);
    let input = &input_n;
    // our copper through the public API (ids kept); foreign copper (pid -1) loaded as fixed
    let mut foreign = Routes::new(input.source, "foreign");
    let keepneck = keep_neck();
    if keepneck {
        load_as_written(chk, input, &mut foreign);
    } else {
        for t in &input.tracks {
            if t.pid >= 0 && (t.pid as usize) < chk.board.profiles.len() {
                chk.add_segment(t.pid as ProfId, t.layer, t.a, t.b, t.net, &t.flags);
            } else {
                foreign.tracks.push(t.clone());
            }
        }
        for v in &input.vias {
            if chk.add_via(v.span, v.p, v.net, &v.flags).is_none() {
                foreign.vias.push(v.clone());
            }
        }
    }
    if !foreign.tracks.is_empty() || !foreign.vias.is_empty() {
        let _ = chk.check_routes(&foreign);
    }
    let lam = lambda_v(&chk.board);
    let limit = if opts.time_limit_s > 0.0 { opts.time_limit_s } else { 0.0 };
    let wl_in = crate::length::total_length(input);
    let v_in = input.vias.len();
    let mut log = Vec::new();
    let mut still_open: Vec<(NetId, String)> = Vec::new();
    let (wl_center, wl_out, nv_out);
    let wstat: (f64, bool, bool, [u64; 6]);
    {
        let mut w = Work::new(chk, limit);
        let dbg = std::env::var("PCBR_DEBUG_GROUPS").is_ok();
        let g_load: Vec<usize> = if dbg { (0..w.chk.board.nets.len() as NetId).map(|n| if n == 0 { 0 } else { w.topo(n).groups() }).collect() } else { Vec::new() };
        let check_groups = |w: &Work, tag: &str| {
            if dbg {
                for n in 1..w.chk.board.nets.len() as NetId {
                    let g = w.topo(n).groups();
                    if g > g_load[n as usize] {
                        eprintln!("groups: net {} {} -> {} after {}", n, g_load[n as usize], g, tag);
                    }
                }
            }
        };
        if !input.open.is_empty() && std::env::var("PCBR_OPEN_LAST").is_err() {
            // open nets (criterion 1) before the polish rounds take the time: on PW-M at 216 s,
            // 0673 15 -> 1 open (5 with the rounds first), 0666 31 -> 26 (30), 0671 70 -> 50 (50)
            let (f, n) = repair_open(&mut w, input, lam, 0.5, 0.4);
            log.push(format!("open_first={} of {} t={:.2}", f, n, w.elapsed()));
            check_groups(&w, "open-first");
        }
        let mut rounds = 0;
        loop {
            rounds += 1;
            let wl0 = w.total_wl();
            let v0 = w.n_vias();
            let c = cleanup::run(&mut w);
            check_groups(&w, "cleanup");
            let p = pulltight::run(&mut w);
            check_groups(&w, "pulltight");
            let r = reattach::run(&mut w);
            check_groups(&w, "reattach");
            let v = viaelim::run(&mut w, lam);
            check_groups(&w, "viaelim");
            let c2 = cleanup::run(&mut w);
            check_groups(&w, "cleanup2");
            let p2 = pulltight::run(&mut w);
            check_groups(&w, "pulltight2");
            let wl1 = w.total_wl();
            let v1 = w.n_vias();
            log.push(format!(
                "round{} clean={}s/{}v pull={}c/{:.0}um reattach={}b/{:.0}um via={}f/{}r/{}b/{}j clean2={}s/{}v pull2={}c wl={:.0}->{:.0}um vias={}->{}",
                rounds, c.segs, c.vias, p.chains, p.gain / 1e3, r.branches, r.gain / 1e3, v.flipped, v.vias_removed, v.bridges, v.joint, c2.segs, c2.vias, p2.chains,
                wl0 / 1e3, wl1 / 1e3, v0, v1
            ));
            let gain = wl0 - wl1;
            // open nets (criterion 1) get the time before polishing does
            let stop = if input.open.is_empty() { 0.7 } else { 0.3 };
            if (gain < 0.001 * wl0.max(1.0) && v1 >= v0) || rounds >= 6 || w.late(stop) {
                break;
            }
        }
        log.push(format!("t_rounds={:.2}", w.elapsed()));
        // nets the detail stage left open: one fresh tree route each (kept only if complete)
        let (fixed_open, n_open) = repair_open(&mut w, input, lam, 0.7, 0.5);
        log.push(format!("open_repaired={} of {} t={:.2}", fixed_open, n_open, w.elapsed()));
        check_groups(&w, "open-repair");
        let tg = endgame::targets_from_env();
        let e = endgame::run(&mut w, lam, &tg);
        check_groups(&w, "endgame");
        let c3 = cleanup::run(&mut w);
        check_groups(&w, "cleanup3");
        let p3 = pulltight::run(&mut w);
        check_groups(&w, "pulltight3");
        log.push(format!(
            "endgame solo={} pairs={} gain={:.0}um targets={:?}/{:?} clean={}s/{}v pull={}c/{:.0}um wl={:.0}um vias={}",
            e.solo, e.pairs, e.gain / 1e3, tg.vias, tg.wl, c3.segs, c3.vias, p3.chains, p3.gain / 1e3, w.total_wl() / 1e3, w.n_vias()
        ));
        // OPEN records: only nets whose pads are still not all connected
        for &(net, ref why) in &input.open {
            if (net as usize) < w.chk.board.nets.len() {
                let t = w.topo(net);
                if t.pad_groups(&vec![false; t.segs.len()], &vec![false; t.vias.len()]) > 1 {
                    still_open.push((net, why.clone()));
                }
            }
        }
        wl_center = w.total_wl();
        let tr = trim_pass(&mut w);
        check_groups(&w, "trim");
        log.push(format!("trim changes={}", tr));
        wl_out = w.total_wl();
        nv_out = w.n_vias();
        log.push(format!("seconds={:.3} work={:.3}", w.elapsed(), w.work_s()));
        let c = &w.wc;
        wstat = (w.work_s(), w.wall_clock, w.backstop.get(), [c.seg.get(), c.via.get(), c.pop.get(), c.topo.get(), c.edit.get(), c.scan.get()]);
    }
    let mut out = chk.to_routes("opt");
    // safety net: never return more violations than came in
    let vin = count_viol(&chk.board, input);
    let mut vout = count_viol(&chk.board, &out);
    let vout_raw = vout;
    let mut fell_back = false;
    let g_in = net_groups(&chk.board, input);
    let g_out = net_groups(&chk.board, &out);
    let mut split: Vec<usize> = (0..g_in.len()).filter(|&n| g_out[n] > g_in[n]).collect();
    let n_guard = split.len();
    let mut restored_open: Vec<(NetId, String)> = Vec::new();
    if !split.is_empty() && vout <= vin {
        // put back only the nets that lost connections; kept if that is clean and connected
        let mut patched = out.clone();
        patched.tracks.retain(|t| !split.contains(&(t.net as usize)));
        patched.vias.retain(|v| !split.contains(&(v.net as usize)));
        patched.tracks.extend(input.tracks.iter().filter(|t| split.contains(&(t.net as usize))).cloned());
        patched.vias.extend(input.vias.iter().filter(|v| split.contains(&(v.net as usize))).cloned());
        let vp = count_viol(&chk.board, &patched);
        let gp = net_groups(&chk.board, &patched);
        if vp <= vin && (0..g_in.len()).all(|n| gp[n] <= g_in[n]) {
            eprintln!("pcbr opt: connectivity guard: nets {:?} lost connections; those nets restored from the input", split);
            out = patched;
            vout = vp;
            restored_open = input.open.iter().filter(|o| split.contains(&(o.0 as usize))).cloned().collect();
            split.clear();
        }
    }
    // PCBR_S5_GUARD=1: levels 1 and 2 before the whole-board fallback
    let guard = guard_on();
    let (mut g_level, mut g_reverted, mut g_rounds, mut open_in) = (0u8, 0usize, 0usize, false);
    if guard && (vout > vin || !split.is_empty()) {
        let late_s = if limit > 0.0 { 3.0 * limit } else { 0.0 };
        let (r1, rev, rounds) = if late_s > 0.0 && t0.elapsed().as_secs_f64() > late_s {
            (None, Vec::new(), 0)
        } else {
            guard_revert(&chk.board, input, &out, vin, &g_in, t0, late_s)
        };
        g_rounds = rounds;
        if let Some(r) = r1 {
            eprintln!("pcbr opt: guard level 1: nets {:?} given back to the input", rev);
            g_level = 1;
            g_reverted = rev.len();
            restored_open.extend(input.open.iter().filter(|o| rev.contains(&o.0)).cloned());
            out = r;
            vout = count_viol(&chk.board, &out);
            split.clear();
        } else if let Some(r) = guard_cleanup(&chk.board, input, vin, &g_in) {
            eprintln!("pcbr opt: guard level 2: S5's result dropped, cleanup alone on the input");
            g_level = 2;
            open_in = true;
            out = r;
            vout = count_viol(&chk.board, &out);
            split.clear();
        } else {
            g_level = 3;
        }
    }
    if !split.is_empty() {
        eprintln!("pcbr opt: connectivity guard: nets {:?} lost connections; returning the input", split);
    }
    if vout > vin || !split.is_empty() {
        fell_back = true;
        out = input.clone();
        out.stage = "opt".into();
        out.stats.clear();
    }
    out.open = if fell_back || open_in {
        input.open.clone()
    } else {
        let mut o = still_open;
        for r in restored_open {
            if !o.iter().any(|x| x.0 == r.0) {
                o.push(r);
            }
        }
        o
    };
    // PCBR_DRCFIX=1: dead-end trim (KiCad track_dangling / via_dangling) of what S5 returns, input copper included
    let dead = if chk.drcfix() {
        let (r, st) = deadend_guarded(chk, &out);
        if st.tracks + st.vias > 0 && !st.dropped {
            // `r` is `out` (open nets, stats, stage) without the removed items
            out = r;
            if !fell_back {
                vout = st.viol_after.unwrap_or(vout);
            }
        }
        Some(st)
    } else {
        None
    };
    let wl = crate::length::total_length(&out);
    out.stat("wl_nm", wl.round() as i64);
    out.stat("wl_center_nm", if fell_back || g_level >= 2 { wl.round() as i64 } else { wl_center.round() as i64 });
    out.stat("wl_in_nm", wl_in.round() as i64);
    out.stat("vias", out.vias.len());
    out.stat("vias_in", v_in);
    out.stat("viol_in", vin);
    out.stat("viol_out", if fell_back { vin } else { vout });
    out.stat("fell_back", fell_back as u8);
    out.stat("guard_split_nets", n_guard);
    out.stat("t_junctions_split", n_split);
    if keepneck {
        // input tracks whose written width is not their profile's (loaded as written)
        let n_neck = input
            .tracks
            .iter()
            .filter(|t| t.pid >= 0 && chk.board.profiles.get(t.pid as usize).map_or(false, |p| p.width != t.width))
            .count();
        out.stat("keep_neck_tracks", n_neck);
    }
    if guard {
        // graded guard: violations of S5's own result, the level that produced the output (0 S5, 1 nets given back,
        // 2 cleanup alone, 3 the input), nets given back, level-1 rounds
        out.stat("viol_out_raw", vout_raw);
        out.stat("guard_level", g_level);
        out.stat("guard_reverted_nets", g_reverted);
        out.stat("guard_rounds", g_rounds);
    }
    if let Some(st) = &dead {
        out.stat("deadend_tracks", st.tracks);
        out.stat("deadend_vias", st.vias);
        out.stat("deadend_nets", st.nets);
        out.stat("deadend_reverted_nets", st.reverted);
        out.stat("deadend_guard_nets", st.guard_nets);
        out.stat("deadend_dropped", st.dropped as u8);
    }
    out.stat("lambda_v_nm", lam.round() as i64);
    out.stat("human_ref", human_ref() as u8);
    out.stat("seconds", format!("{:.3}", t0.elapsed().as_secs_f64()));
    // work clock (topo.rs): deterministic stage clock; counters for its calibration
    out.stat("clock", if wstat.1 { "wall" } else { "work" });
    out.stat("seconds_work", format!("{:.3}", wstat.0));
    out.stat("backstop", wstat.2 as u8);
    for (k, name) in ["seg_checks", "via_checks", "astar_pops", "topo_items", "edits", "scan_items"].iter().enumerate() {
        out.stat(&format!("work_{}", name), wstat.3[k]);
    }
    let _ = (wl_out, nv_out);
    for (i, l) in log.iter().enumerate() {
        out.stat(&format!("log{}", i), l.replace(' ', ","));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::routes::Track;

    fn tiny() -> Board {
        Board::read(&format!("{}/../examples/tiny/board.pcbr", env!("CARGO_MANIFEST_DIR"))).unwrap()
    }
    fn mm(x: f64, y: f64) -> Pt {
        Pt::new((x * 1e6) as i64, (y * 1e6) as i64)
    }
    fn detour(b: &Board, flags: &str, pid: i32) -> Routes {
        let p = [mm(2.0, 4.0), mm(3.0, 4.0), mm(3.0, 5.0), mm(5.0, 5.0), mm(6.0, 4.0), mm(8.0, 4.0)];
        let mut r = Routes::new(b.hash, "detail");
        for s in p.windows(2) {
            r.tracks.push(Track { net: 1, layer: 0, pid, width: 200_000, flags: flags.into(), a: s[0], b: s[1] });
        }
        // a dangling stub and a via that connects nothing
        r.tracks.push(Track { net: 1, layer: 0, pid, width: 200_000, flags: flags.into(), a: mm(5.0, 5.0), b: mm(5.0, 6.0) });
        r
    }

    #[test]
    fn opt_pulls_cleans_and_trims() {
        let b = tiny();
        let input = detour(&b, "-", 0);
        let mut chk = Checker::new(b.clone());
        let out = run(&mut chk, &input, &StageOpts::default());
        assert_eq!(out.tracks.len(), 1, "{:?}", out.tracks);
        let t = &out.tracks[0];
        let (x0, x1) = (t.a.x.min(t.b.x), t.a.x.max(t.b.x));
        // pad-end sliding: each end 2 um inside its pad edge
        assert_eq!((x0, x1), (2_498_000, 7_502_000));
        assert_eq!(t.a.y, 4_000_000);
        let mut c2 = Checker::new(b);
        assert!(c2.check_routes(&out).is_empty());
    }

    #[test]
    fn route_tree_from_scratch() {
        let b = tiny();
        let mut chk = Checker::new(b);
        let mut w = Work::new(&mut chk, 0.0);
        assert!(viaelim::route_tree(&mut w, 1, 5e6, f64::INFINITY, 20_000));
        let wl = w.total_net_wl(1);
        assert!((wl - 6e6).abs() < 1.0, "{}", wl);
    }

    fn via(net: NetId, x: f64) -> crate::routes::Via {
        crate::routes::Via { net, span: 0, p: mm(x, 1.0), dia: 600_000, drill: 300_000, flags: "-".into() }
    }

    #[test]
    fn guard_helpers() {
        let b = tiny();
        // end points in either order are the same item
        let mut r1 = detour(&b, "-", 0);
        let mut r2 = r1.clone();
        let t = &mut r2.tracks[0];
        std::mem::swap(&mut t.a, &mut t.b);
        r2.tracks.reverse();
        assert_eq!(net_items(&r1), net_items(&r2));
        r2.tracks[0].width = 100_000;
        assert_ne!(net_items(&r1), net_items(&r2));
        // labels of check_routes
        r1.vias.push(via(1, 1.0));
        assert_eq!(label_net(&r1, "T3"), Some(1));
        assert_eq!(label_net(&r1, "V0"), Some(1));
        assert_eq!(label_net(&r1, "V1"), None);
        assert_eq!(label_net(&r1, "PAD0"), None);
        assert_eq!(label_net(&r1, "ZONE2:7"), None);
        // nets given back keep their own VFLASH, the others keep theirs, at their new via positions
        let mut cand = Routes::new(b.hash, "opt");
        cand.vias = vec![via(2, 1.0), via(1, 2.0), via(2, 3.0)];
        cand.vflash = vec![(0, 0b01), (1, 0b10)];
        let mut input = Routes::new(b.hash, "detail");
        input.vias = vec![via(1, 4.0), via(2, 5.0), via(1, 6.0)];
        input.vflash = vec![(2, 0b11)];
        let bad: std::collections::BTreeSet<NetId> = [1].into_iter().collect();
        let r = replace_nets(&cand, &input, &bad);
        let xs: Vec<(NetId, i64)> = r.vias.iter().map(|v| (v.net, v.p.x)).collect();
        assert_eq!(xs, vec![(2, 1_000_000), (2, 3_000_000), (1, 4_000_000), (1, 6_000_000)]);
        assert_eq!(r.vflash, vec![(0, 0b01), (3, 0b11)]);
    }

    #[test]
    fn guard_level1_gives_back_the_offending_net() {
        let b = tiny();
        let input = detour(&b, "-", 0);
        let vin = count_viol(&b, &input);
        let g_in = net_groups(&b, &input);
        // S5's result with one track of net 1 across the board edge
        let mut out = input.clone();
        out.tracks.push(Track { net: 1, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a: mm(5.0, 6.0), b: mm(5.0, 9.0) });
        assert!(count_viol(&b, &out) > vin);
        let (r, rev, rounds) = guard_revert(&b, &input, &out, vin, &g_in, Instant::now(), 0.0);
        let r = r.expect("level 1 accepts");
        assert_eq!(rev, vec![1]);
        assert_eq!(rounds, 1);
        assert_eq!(net_items(&r), net_items(&input));
        assert!(count_viol(&b, &r) <= vin);
    }

    #[test]
    fn guard_level2_cleanup_only() {
        let b = tiny();
        let input = detour(&b, "-", 0);
        let vin = count_viol(&b, &input);
        let g_in = net_groups(&b, &input);
        let r = guard_cleanup(&b, &input, vin, &g_in).expect("level 2 accepts");
        // the dangling stub is gone, the path is kept as it was (no pull-tight, no trim)
        assert_eq!(r.tracks.len(), input.tracks.len() - 1);
        assert!(r.tracks.iter().all(|t| input.tracks.iter().any(|u| (u.a, u.b) == (t.a, t.b))));
        assert!(count_viol(&b, &r) <= vin);
        assert_eq!(net_groups(&b, &r), g_in);
    }

    #[test]
    fn human_mode_trims_only() {
        let b = tiny();
        let input = detour(&b, "H", -1);
        let mut chk = Checker::new(b.clone());
        let out = run(&mut chk, &input, &StageOpts::default());
        assert_eq!(out.tracks.len(), input.tracks.len());
        let wl = crate::length::total_length(&out);
        let wl0 = crate::length::total_length(&input);
        // first segment 2.0 -> 3.0 loses 0.398 mm (end at 2.398), last loses 0.398 mm
        assert!((wl0 - wl - 796_000.0).abs() < 2.0, "{} {}", wl0, wl);
    }
}
