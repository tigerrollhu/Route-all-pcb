//! M5 skew closure, the post-pass (design\TUNE_ROOM_DECISION.md §1 step 3, approved 11-15 with §4a;
//! REVIEW_TUNE_ROOM_A.md Part C in the merged form of CROSS_TUNE_ROOM_B_on_A.md §1.4). Child module of `pair`
//! (`#[path = "pair_close.rs"] mod close;`): it uses `PairRouter`'s private fields and the pair router's geometry.
//!
//! Switch `PCBR_PAIR_CLOSE=post`; unset (or any other value) is off, and then nothing here runs.
//!
//! After every pair is laid (`run_standalone`'s passes), each routed pair over its skew tolerance with uncoupled
//! length within its limit, no out-of-window coupling, both nets connected and not a single-net chain gets length on
//! its short track, from the pair's stored pieces (the `Emitted` store):
//! 1. gables, `accordion`'s shape (out t, roof d + d, back; d = ⌈pitch / (fpd·u)⌉, pitch = w + max(clr, w), base
//!    f = fpd·d). Smallest leg t_min = max(⌈w/2⌉, 20 µm), or w + 2 µm when the pair's skew rule carries a fromTo.
//!    Amount a = max(left, roof + 2·t_min·u); the last gable may overshoot while the total added stays
//!    ≤ |skew| + 0.5·tol. On a refusal the leg is cut by thirds down to t_min. Sites, longest segment first:
//!    (F) the short track's uncoupled straight segments, either side, no uncoupled cost; then (G) its coupled runs,
//!    away from the partner, each gable costing f·u + 2 µm of the uncoupled budget: first where the gable lies
//!    outside every array box (`array_fps`), then where it lies inside one;
//! 2. the remainder as triangles (`bumps`' shape), in the same site order, a coupled-run triangle costing its base
//!    + 2 µm.
//! Every leg passes the bounded coupling test `coupling_ok_within(acc_near·s)` against the partner's pieces and
//! `legal_segment`. Length added past the long track's counts against the budget too. The pair is re-emitted
//! (stubs unchanged) and measured, and kept only if it comes out clean (pair rules met and open = 0); otherwise its
//! old copper goes back. A pair still over tolerance on skew alone after the measure gets one more round.
//! The in-pass tuning in `route` is not changed, so with the switch off every pair is as before, and with it on
//! every pair the closure does not keep is as with it off.
//!
//! PAIR fields: `close=<kept>/<F>/<G>/<B>/<reason>`, with the gables on F and G sites and the triangles of the last
//! attempt; reason `-`, `budget` (the uncoupled budget refused a site), `floor` (the smallest gable would overshoot
//! past |skew| + 0.5·tol), `nosite:legal` (a site passed the coupling test and failed legality, or no straight
//! segment was long enough for a device), `nosite:couple` (every site tested failed the coupling test), `gap` (the
//! measure found an out-of-window coupling). `closeruns=<n>`: straight coupled runs of the short track long enough
//! for one gable (`-`: the pair was not tried); 0 is "no straight non-F run".
use super::*;

/// PCBR_PAIR_CLOSE=post
pub(super) fn on() -> bool {
    std::env::var("PCBR_PAIR_CLOSE").is_ok_and(|s| s == "post")
}

/// Smallest gable leg (nm): max(⌈w/2⌉, 20 µm), or w + 2 µm when the pair's winning skew rule has a fromTo.
fn leg_floor(b: &Board, p: NetId, w: i64) -> i64 {
    let fromto = net_skew_rule(b, p).is_some_and(|k| b.lrules.iter().any(|r| r.k == k && r.from_to.is_some()));
    if fromto {
        w + 2_000
    } else {
        ((w + 1) / 2).max(20_000)
    }
}

/// A gable on heading k: u, the length of one step of k (and of its perpendicular); ud, of a 45° neighbour; d, roof
/// steps each way; f, steps of k under the roof; hs, site step and end margin; roof_add, the roof's length over its
/// base; tmin, the smallest leg in steps.
struct Gable {
    u: f64,
    d: i64,
    f: i64,
    hs: i64,
    roof_add: f64,
    tmin: i64,
}

fn gable_dim(k: usize, w: i64, clr: i64, tmin_nm: i64) -> Gable {
    let (u, ud, fpd) = if k % 2 == 0 { (1.0, SQRT2, 2) } else { (SQRT2, 1.0, 1) };
    let pitch = (w + clr.max(w)) as f64;
    let d = ((pitch / (fpd as f64 * u)).ceil() as i64).max(1);
    let f = fpd * d;
    Gable { u, d, f, hs: (pitch / u).ceil() as i64, roof_add: 2.0 * d as f64 * ud - f as f64 * u, tmin: ((tmin_nm as f64 / u).ceil() as i64).max(1) }
}

/// The partner's segments on layer l (P pieces when the short track is N, and the other way round).
fn partner_on(out: &Pieces, short_is_p: bool, l: LayerId) -> Vec<(Pt, Pt, Option<PadId>)> {
    out.iter().filter(|x| x.0 != short_is_p && x.1 == l).flat_map(|x| x.2.windows(2).map(|w| (w[0], w[1], None)).collect::<Vec<_>>()).collect()
}

/// +1 when the partner run coupled with a-b (as `coupled_seg` finds it; the one with the longest overlap) lies on
/// the left of a-b's heading (lat grows), −1 on its right, 0 when there is none.
fn partner_side(g: &Geo, a: Pt, b: Pt, partner: &[(Pt, Pt, Option<PadId>)]) -> i64 {
    let Some((k1, _)) = dir_to(a, b) else { return 0 };
    let hi = g.gmax.unwrap_or(2 * g.gap) as f64 + 2_000.0;
    let lo = g.gmin.map_or(f64::MIN, |m| m as f64 - 2_000.0);
    let v = dv(k1);
    let pr = |x: Pt| x.x as i128 * v.x as i128 + x.y as i128 * v.y as i128;
    let (s0, s1) = (pr(a).min(pr(b)), pr(a).max(pr(b)));
    let mut best: Option<(i128, i64)> = None;
    for &(c, d, _) in partner {
        let Some((k2, _)) = dir_to(c, d) else { continue };
        if k1 % 4 != k2 % 4 {
            continue;
        }
        let (t0, t1) = (pr(c).min(pr(d)), pr(c).max(pr(d)));
        let ov = s1.min(t1) - s0.max(t0);
        if ov <= 0 {
            continue;
        }
        let dl = lat(k1, c) - lat(k1, a);
        let dist = dl.abs() as f64 / if k1 % 2 == 0 { 1.0 } else { SQRT2 };
        let gap = dist - (g.wp + g.wn) as f64 / 2.0;
        if gap < lo || gap > hi || dl == 0 {
            continue;
        }
        if best.map_or(true, |(o, _)| ov > o) {
            best = Some((ov, dl.signum() as i64));
        }
    }
    best.map_or(0, |x| x.1)
}

fn in_any_box(pts: &[Pt], boxes: &[BBox]) -> bool {
    let (mut x0, mut y0, mut x1, mut y1) = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
    for p in pts {
        (x0, y0, x1, y1) = (x0.min(p.x), y0.min(p.y), x1.max(p.x), y1.max(p.y));
    }
    boxes.iter().any(|b| !(x1 < b.x0 || x0 > b.x1 || y1 < b.y0 || y0 > b.y1))
}

/// Why sites were refused in one round.
#[derive(Default)]
struct Tally {
    budget: bool,
    floor: bool,
    legal: usize,
    couple: usize,
}

/// Open pad groups of the pair's two nets with its kept escapes and `em` (KiCad's connectivity rules, the vias as
/// the judged board has them: no VFLASH records), as `run_standalone` counts them on the whole output.
fn pair_open(rt: &PairRouter<'_>, job: &PairJob, em: &Emitted, human: &Routes) -> usize {
    let mut r = Routes::new(rt.chk.board.hash, "pair");
    for &ti in &job.esc_t {
        r.tracks.push(human.tracks[ti].clone());
    }
    r.tracks.extend(em.tracks.iter().cloned());
    for &vi in &job.esc_v {
        r.vias.push(human.vias[vi].clone());
    }
    r.vias.extend(em.vias.iter().cloned());
    length::net_open(&rt.chk.board, &r, job.p) + length::net_open(&rt.chk.board, &r, job.n)
}

impl PairRouter<'_> {
    /// Straight coupled runs of the short track long enough for one gable.
    fn close_runs(&self, job: &PairJob, pieces: &Pieces, short_is_p: bool) -> usize {
        let mut n_runs = 0;
        for pc in pieces.iter().filter(|x| x.0 == short_is_p) {
            let Some(g) = job.geo[pc.1 as usize] else { continue };
            let pid = g.pid(short_is_p);
            let w = if short_is_p { g.wp } else { g.wn };
            let clr = self.chk.board.profiles[pid as usize].clr;
            let partner = partner_on(pieces, short_is_p, pc.1);
            for s in pc.2.windows(2) {
                let Some((k, n)) = dir_to(s[0], s[1]) else { continue };
                let dim = gable_dim(k, w, clr, leg_floor(&self.chk.board, job.p, w));
                if n - dim.hs >= dim.f + 2 * dim.hs && coupled_seg(&g, s[0], s[1], &partner) {
                    n_runs += 1;
                }
            }
        }
        n_runs
    }

    /// One gable on segment i of piece pi, at the first site that takes one: (points to insert after the
    /// segment start, the vertices off the base line, length added, uncoupled cost). `left`: length still to add;
    /// `cap`: most length the round may still add; `room`: uncoupled budget left; `over`: length already added past
    /// the long track (the cost of more is counted). Class 0: an F site, 1: G outside every array box, 2: G inside.
    #[allow(clippy::too_many_arguments)]
    fn close_gable(&mut self, job: &PairJob, out: &Pieces, pi: usize, i: usize, short_is_p: bool, class: usize, left: f64, cap: f64, room: f64, over: f64, boxes: &[BBox], tl: &mut Tally) -> Option<(Vec<Pt>, Vec<Pt>, f64, f64)> {
        let l = out[pi].1;
        let g = job.geo[l as usize]?;
        let pid = g.pid(short_is_p);
        let net = if short_is_p { job.p } else { job.n };
        let w = if short_is_p { g.wp } else { g.wn };
        let clr = self.chk.board.profiles[pid as usize].clr;
        let (a, b) = (out[pi].2[i], out[pi].2[i + 1]);
        let (k, n) = dir_to(a, b)?;
        let dim = gable_dim(k, w, clr, leg_floor(&self.chk.board, job.p, w));
        let ms = dim.hs;
        if n - ms < dim.f + dim.hs + ms {
            return None;
        }
        let a_min = dim.roof_add + 2.0 * dim.tmin as f64 * dim.u;
        let want = left.max(a_min);
        if want > cap {
            tl.floor = true;
            return None;
        }
        let base_cost = if class > 0 { dim.f as f64 * dim.u + 2_000.0 } else { 0.0 };
        // `over` is length already past the long track (< 0: still short by that much)
        let cost_of = |add: f64| base_cost + (over + add).max(0.0) - over.max(0.0);
        if cost_of(want) > room {
            tl.budget = true;
            return None;
        }
        let partner = partner_on(out, short_is_p, l);
        let sides: Vec<i64> = if class == 0 {
            vec![1, -1]
        } else {
            match partner_side(&g, a, b, &partner) {
                0 => vec![1, -1],
                ps => vec![ps],
            }
        };
        let near = self.acc_near * g.s() as f64;
        let tmax = ((2_500_000.0 / dim.u) as i64).max(dim.tmin);
        let t0 = (((want - dim.roof_add) / (2.0 * dim.u)).ceil() as i64).clamp(dim.tmin, tmax);
        let mut x = add(a, mul(dv(k), ms));
        let mut rest = n - ms;
        while rest >= dim.f + dim.hs + ms {
            let (mut tried, mut leg_fail) = (false, false);
            let mut t = t0;
            loop {
                for &side in &sides {
                    let kp = rot(k, 2 * side);
                    let p1 = add(x, mul(dv(kp), t));
                    let p2 = add(p1, mul(dv(rot(k, side)), dim.d));
                    let p3 = add(p2, mul(dv(rot(k, -side)), dim.d));
                    let p4 = add(x, mul(dv(k), dim.f));
                    if class > 0 && in_any_box(&[x, p1, p2, p3, p4], boxes) != (class == 2) {
                        continue;
                    }
                    let legs = [(x, p1, None), (p1, p2, None), (p2, p3, None), (p3, p4, None)];
                    let free = if short_is_p { coupling_ok_within(&self.chk.board, &g, l, &legs, &partner, near) } else { coupling_ok_within(&self.chk.board, &g, l, &partner, &legs, near) };
                    tried = true;
                    if !free {
                        continue;
                    }
                    if legs.iter().all(|s| self.chk.legal_segment(pid, l, s.0, s.1, net).is_empty()) {
                        let added = 2.0 * t as f64 * dim.u + dim.roof_add;
                        return Some((vec![x, p1, p2, p3, p4], vec![p1, p2, p3], added, cost_of(added)));
                    }
                    leg_fail = true;
                }
                if t <= dim.tmin {
                    break;
                }
                t = (t * 2 / 3).max(dim.tmin);
            }
            if tried {
                if leg_fail {
                    tl.legal += 1;
                } else {
                    tl.couple += 1;
                }
            }
            x = add(x, mul(dv(k), dim.hs));
            rest -= dim.hs;
        }
        None
    }

    /// One triangle (`bumps`' shape: 45° out, 90° apex, 45° back) on segment i of piece pi, at the first site that
    /// takes one; arguments and result as `close_gable`.
    #[allow(clippy::too_many_arguments)]
    fn close_tri(&mut self, job: &PairJob, out: &Pieces, pi: usize, i: usize, short_is_p: bool, class: usize, left: f64, room: f64, over: f64, boxes: &[BBox], tl: &mut Tally) -> Option<(Vec<Pt>, Vec<Pt>, f64, f64)> {
        let l = out[pi].1;
        let g = job.geo[l as usize]?;
        let pid = g.pid(short_is_p);
        let net = if short_is_p { job.p } else { job.n };
        let (a, b) = (out[pi].2[i], out[pi].2[i + 1]);
        let (k, n) = dir_to(a, b)?;
        // added length per unit t: axis 2√2 − 2 (base 2t), diagonal 2 − √2 (base t diagonal steps)
        let (coef, per, u) = if k % 2 == 0 { (2.0 * SQRT2 - 2.0, 2, 1.0) } else { (2.0 - SQRT2, 1, SQRT2) };
        let margin = (g.s() / if k % 2 == 0 { 1 } else { 2 }).max(1);
        let cost_of = |t: i64| if class > 0 { (per * t) as f64 * u + 2_000.0 } else { 0.0 } + (over + coef * t as f64).max(0.0) - over.max(0.0);
        let t_want = (left / coef).ceil() as i64;
        if (n - 2 * margin) / per < 1000 {
            return None;
        }
        if cost_of(t_want.clamp(1000, ((n - 2 * margin) / per).max(1000))) > room {
            tl.budget = true;
            return None;
        }
        let partner = partner_on(out, short_is_p, l);
        let sides: Vec<i64> = if class == 0 {
            vec![1, -1]
        } else {
            match partner_side(&g, a, b, &partner) {
                0 => vec![1, -1],
                ps => vec![-ps],
            }
        };
        let near = self.acc_near * g.s() as f64;
        let mut off = margin;
        while (n - off - margin) / per >= 1000 {
            let x0 = add(a, mul(dv(k), off));
            let tmax = (n - off - margin) / per;
            let mut t = t_want.clamp(1, tmax);
            let (mut tried, mut leg_fail) = (false, false);
            while t >= 1000 {
                for &side in &sides {
                    let apex = add(x0, mul(dv(rot(k, -side)), t));
                    let x1 = add(apex, mul(dv(rot(k, side)), t));
                    if dir_to(x0, x1).map(|x| x.0) != Some(k) {
                        continue;
                    }
                    if class > 0 && in_any_box(&[x0, apex, x1], boxes) != (class == 2) {
                        continue;
                    }
                    let legs = [(x0, apex, None), (apex, x1, None)];
                    let free = if short_is_p { coupling_ok_within(&self.chk.board, &g, l, &legs, &partner, near) } else { coupling_ok_within(&self.chk.board, &g, l, &partner, &legs, near) };
                    tried = true;
                    if !free {
                        continue;
                    }
                    if legs.iter().all(|s| self.chk.legal_segment(pid, l, s.0, s.1, net).is_empty()) {
                        return Some((vec![x0, apex, x1], vec![apex], coef * t as f64, cost_of(t)));
                    }
                    leg_fail = true;
                }
                t = t * 2 / 3;
            }
            if tried {
                if leg_fail {
                    tl.legal += 1;
                } else {
                    tl.couple += 1;
                }
            }
            off += margin;
        }
        None
    }

    /// One round of the closure on `pieces` (module text): Ok with the new pieces and the devices placed (gables on
    /// F sites, gables on G sites, triangles), Err with the reason and the devices placed before the round stopped.
    /// `s`: |skew|; `room`: unc_max − unc.
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    fn close_skew(&mut self, job: &PairJob, pieces: &Pieces, short_is_p: bool, s: f64, tol: f64, room: f64, boxes: &[BBox]) -> Result<(Pieces, [usize; 3]), (&'static str, [usize; 3])> {
        let need = s - 0.25 * tol;
        let cap = s + 0.5 * tol;
        let mut out = pieces.clone();
        // vertices the closure placed off a base line, per piece: segments touching one take no device
        let mut made: HashSet<(usize, Pt)> = HashSet::new();
        let (mut added, mut spent) = (0.0f64, 0.0f64);
        let mut cnt = [0usize; 3];
        let mut tl = Tally::default();
        for dev in 0..2 {
            for class in 0..3 {
                'restart: loop {
                    let left = need - added;
                    if left <= 0.0 {
                        break;
                    }
                    // the class's segments of the short track, longest first
                    let mut cands: Vec<(i64, usize, usize)> = Vec::new();
                    for pi in 0..out.len() {
                        if out[pi].0 != short_is_p {
                            continue;
                        }
                        let l = out[pi].1;
                        let Some(g) = job.geo[l as usize] else { continue };
                        let partner = partner_on(&out, short_is_p, l);
                        for i in 0..out[pi].2.len().saturating_sub(1) {
                            let (a, b) = (out[pi].2[i], out[pi].2[i + 1]);
                            if made.contains(&(pi, a)) || made.contains(&(pi, b)) {
                                continue;
                            }
                            let Some((k, n)) = dir_to(a, b) else { continue };
                            if coupled_seg(&g, a, b, &partner) != (class > 0) {
                                continue;
                            }
                            cands.push(((n as f64 * if k % 2 == 0 { 1.0 } else { SQRT2 }) as i64, pi, i));
                        }
                    }
                    cands.sort_by(|x, y| y.0.cmp(&x.0).then(x.1.cmp(&y.1)).then(x.2.cmp(&y.2)));
                    for &(_, pi, i) in &cands {
                        let over = added - s;
                        let r = if dev == 0 {
                            self.close_gable(job, &out, pi, i, short_is_p, class, left, cap - added, room - spent, over, boxes, &mut tl)
                        } else {
                            self.close_tri(job, &out, pi, i, short_is_p, class, left, room - spent, over, boxes, &mut tl)
                        };
                        if let Some((pts, marks, a, c)) = r {
                            if self.dbg {
                                eprintln!("  close: {} class {} piece {} seg {} adds {:.0} nm, cost {:.0} nm", if dev == 0 { "gable" } else { "triangle" }, class, pi, i, a, c);
                            }
                            out[pi].2.splice(i + 1..i + 1, pts);
                            made.extend(marks.into_iter().map(|p| (pi, p)));
                            added += a;
                            spent += c;
                            cnt[if dev == 1 { 2 } else if class == 0 { 0 } else { 1 }] += 1;
                            continue 'restart;
                        }
                    }
                    break;
                }
            }
        }
        if self.dbg {
            eprintln!("  close round: need {:.0} added {:.0} spent {:.0} of {:.0}; F/G/B {:?}; budget {} floor {} legal {} couple {}", need, added, spent, room, cnt, tl.budget, tl.floor, tl.legal, tl.couple);
        }
        if need - added > 0.0 {
            let why = if tl.budget {
                "budget"
            } else if tl.floor {
                "floor"
            } else if tl.couple > 0 && tl.legal == 0 {
                "nosite:couple"
            } else {
                "nosite:legal"
            };
            return Err((why, cnt));
        }
        Ok((out, cnt))
    }
}

/// The post-pass over every pair (module text). `res` and `ems` are `run_standalone`'s, indexed by job: a pair the
/// closure keeps gets its new copper in `ems` (same place in the emission order) and its new figures in `res`.
#[allow(clippy::too_many_arguments)]
pub(super) fn post_pass(rt: &mut PairRouter<'_>, jobs: &[PairJob], res: &mut [Option<PairStat>], ems: &mut [Option<Emitted>], human: &Routes, esc_ids: &HashMap<usize, ItemId>, arrays: &HashMap<u32, BBox>, t0: Instant, time_limit_s: f64) {
    let mut boxes: Vec<BBox> = arrays.values().copied().collect();
    boxes.sort_by_key(|b| (b.x0, b.y0, b.x1, b.y1));
    for ji in 0..jobs.len() {
        if time_limit_s > 0.0 && t0.elapsed().as_secs_f64() > time_limit_s {
            break;
        }
        let job0 = &jobs[ji];
        let Some(st) = res[ji].as_ref() else { continue };
        let Some(tol) = job0.rules.skew_max else { continue };
        if !st.routed || st.skew.abs() <= tol || st.gap_bad > 0 || job0.single.is_some() || job0.rules.unc_max.is_some_and(|m| st.unc > m) {
            continue;
        }
        let Some(em0) = ems[ji].take() else { continue };
        if em0.pieces.is_empty() || pair_open(rt, job0, &em0, human) > 0 {
            ems[ji] = Some(em0);
            continue;
        }
        // the geometry the pair was routed with (A15: the fallback geometry when `hgeo`)
        let jh;
        let job = match &job0.geo_h {
            Some(gh) if st.hgeo => {
                jh = PairJob { geo: gh.clone(), geo_h: None, ..job0.clone() };
                &jh
            }
            _ => job0,
        };
        let tc = Instant::now();
        rt.dbg = rt.dbg_pat.as_ref().is_some_and(|s| rt.chk.board.nets[job.p as usize].name.contains(s.as_str()));
        let mut stn = st.clone();
        stn.close_runs = Some(rt.close_runs(job, &em0.pieces, st.skew < 0));
        if rt.dbg {
            eprintln!("close {} skew {} tol {} unc {} / {:?} runs {:?}", rt.chk.board.nets[job.p as usize].name, st.skew, tol, st.unc, job.rules.unc_max, stn.close_runs);
        }
        let (mut pieces, mut skew, mut unc) = (em0.pieces.clone(), st.skew, st.unc);
        let mut tot = [0usize; 3];
        let mut why: &'static str = "";
        // the copper of the previous round when it is in the checker in place of em0; em0 taken out of the checker
        let mut cur: Option<Emitted> = None;
        let mut moved = false;
        let mut kept: Option<(Emitted, (i64, usize, i64, i64))> = None;
        for round in 0..2 {
            let short_is_p = skew < 0;
            let room = job.rules.unc_max.map_or(f64::INFINITY, |m| (m - unc) as f64);
            let (np, c) = match rt.close_skew(job, &pieces, short_is_p, skew.abs() as f64, tol as f64, room, &boxes) {
                Ok(x) => x,
                Err((w, c)) => {
                    tot = [tot[0] + c[0], tot[1] + c[1], tot[2] + c[2]];
                    why = w;
                    break;
                }
            };
            tot = [tot[0] + c[0], tot[1] + c[1], tot[2] + c[2]];
            match cur.take() {
                Some(e) => rt.unemit(&e),
                None => rt.unemit(&em0),
            }
            moved = true;
            let p2: Pieces = np.iter().chain(em0.stub_p.iter()).cloned().collect();
            let v2: PVias = em0.pvias.iter().chain(em0.stub_v.iter()).copied().collect();
            let Some(mut e2) = rt.emit(job, &p2, &v2) else {
                why = "nosite:legal";
                break;
            };
            let m = rt.measure(job, &e2, human, esc_ids);
            let unc_ok = job.rules.unc_max.map_or(true, |u| m.0 <= u);
            if m.1 > 0 || !unc_ok {
                why = if m.1 > 0 { "gap" } else { "budget" };
                rt.unemit(&e2);
                break;
            }
            if m.2.abs() <= tol {
                if pair_open(rt, job, &e2, human) == 0 {
                    (e2.pieces, e2.pvias, e2.sides, e2.stub_p, e2.stub_v) = (np, em0.pvias.clone(), em0.sides.clone(), em0.stub_p.clone(), em0.stub_v.clone());
                    kept = Some((e2, m));
                } else {
                    eprintln!("close: {} connected before, open after", rt.chk.board.nets[job.p as usize].name);
                    rt.unemit(&e2);
                }
                break;
            }
            if round == 1 {
                eprintln!("close: {} skew {} after two rounds (tol {})", rt.chk.board.nets[job.p as usize].name, m.2, tol);
                rt.unemit(&e2);
                break;
            }
            (pieces, skew, unc) = (np, m.2, m.0);
            cur = Some(e2);
        }
        if let Some(e) = cur.take() {
            rt.unemit(&e);
        }
        match kept {
            Some((e2, m)) => {
                (stn.unc, stn.gap_bad, stn.skew, stn.len) = m;
                stn.clean = true;
                stn.status = "clean".into();
                stn.close = [1, tot[0], tot[1], tot[2]];
                ems[ji] = Some(e2);
            }
            None => {
                // the old copper back (whatever a round left in the checker was taken out above); when no round
                // got as far as emitting, em0 never left the checker
                stn.close = [0, tot[0], tot[1], tot[2]];
                stn.close_why = why;
                ems[ji] = Some(if moved { rt.reemit(&em0) } else { em0 });
            }
        }
        stn.seconds += tc.elapsed().as_secs_f64();
        if rt.dbg {
            eprintln!("close {}: kept {} F/G/B {}/{}/{} why {}", rt.chk.board.nets[job.p as usize].name, stn.close[0], stn.close[1], stn.close[2], stn.close[3], if stn.close_why.is_empty() { "-" } else { stn.close_why });
        }
        res[ji] = Some(stn);
    }
    rt.dbg = false;
}
