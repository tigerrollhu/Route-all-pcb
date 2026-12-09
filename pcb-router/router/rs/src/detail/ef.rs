//! PCBR_S3_EARLYFAIL (rung H; design\H_S3_EARLYFAIL_FABLE.md): a proof from the target side that ends a hopeless search
//! of an S3 plan early.
//!
//! A plan's search (plan_net_x, pt_plan) that has made T pops (EF_TRIG: 16,384, 131,072, 1,048,576) without reaching a
//! target probes: per target pin group (tag >> 16) a backward flood from the group's target nodes along M+, the moves
//! the search accepts (`orc.seg` / `orc.via` of the search's own oracle, conflicts walls in strict mode) without its
//! window, guide corridor, turn rule, length ceiling and the plan's own hole-to-hole (§2.1, §3.3: dropping a condition
//! only adds moves). A flood ends closed (queue empty: the group's pocket), reached (it met a node the search reached
//! from a source) or capped (more than T / 16 nodes). When every target group's pocket is closed and holds no source,
//! no source reaches a target along M+, so none along the search's moves: the search returns None, with the switch on
//! and off (§3.1). The plan keeps its closed pockets (EfPlan; the committed copper does not change during a plan) and a
//! later search of the plan whose every target group has a source-free pocket is not run.
//!
//! Values: `1` acts on the proof; `shadow` computes it where it would act, off the work clock, and does not act (STATs
//! ef_sh_*, ef_sh_wrong = proofs whose search then found a path, must be 0); `verify` (test-only) acts as `1` and runs
//! every hooked search once more without the hook, off the clock, and compares (ef_v_*). Unset, `0` or anything else:
//! nothing here runs, no STAT (the parent's code path). WALL's floods and the PCBR_DEBUG search are never hooked.
//!
//! The probe and verify's rerun read S3's run-long static verdict caches and fill none (`Orc::fill` false): a verdict
//! at a free pad depends on routed copper and on the asking net (lattice.rs MoveCache), so a fill made there could
//! change what a later search sees. Shadow thus leaves every cache as the parent does, and verify as `1` does.
use super::*;
use crate::astar::{Hook, Seen};
use crate::lattice::DIRS;
use std::collections::VecDeque;

/// pops counts of a search's probes (§2.3)
pub(super) const EF_TRIG: [usize; 3] = [16_384, 131_072, 1_048_576];
/// a probe's flood cap: its pops count / this
const EF_CAP_DIV: usize = 16;
/// a plan's cache takes no new pocket once it holds this many nodes (§7.2)
const EF_HOLD_MAX: usize = 1_000_000;
/// closed pocket size classes of ef_pocket_hist (and one more class above the last)
const EF_HIST: [usize; 6] = [16, 64, 256, 1024, 8192, 65536];
/// ef_net_<i> / ef_sh_net_<i> lines
const EF_NET_LINES: usize = 20;
/// `1` / verify: a probe is charged this many times its counted work on the work clock (STAT ef_charge_s). Its real
/// wall per work-second (ef_wall_s / ef_work_s) was 0.72-1.72 on the six EFSHADOW boards (c68a983, H11 1.702, H12
/// 1.715); 2.0 lies above that with headroom for the boards not measured. Shadow keeps the probe off the clock.
const EF_CHARGE_K: f64 = 2.0;

/// The switch's value.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(super) enum EfMode {
    /// unset, `0` or anything else
    #[default]
    Off,
    /// `1`
    On,
    /// `shadow`
    Shadow,
    /// `verify` (test-only)
    Verify,
}

/// PCBR_S3_EARLYFAIL's value (trimmed) as a mode.
pub(super) fn ef_mode_of(v: Option<&str>) -> EfMode {
    match v.map(str::trim) {
        Some("1") => EfMode::On,
        Some("shadow") => EfMode::Shadow,
        Some("verify") => EfMode::Verify,
        _ => EfMode::Off,
    }
}

/// The switch and its probe points (the tests pass smaller ones).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct EfCfg {
    pub mode: EfMode,
    pub trig: [usize; 3],
}

impl Default for EfCfg {
    fn default() -> Self {
        EfCfg { mode: EfMode::Off, trig: EF_TRIG }
    }
}

impl EfCfg {
    /// The one read of PCBR_S3_EARLYFAIL (run_x).
    pub(super) fn from_env() -> EfCfg {
        EfCfg { mode: ef_mode_of(std::env::var("PCBR_S3_EARLYFAIL").ok().as_deref()), trig: EF_TRIG }
    }
}

/// A plan's closed pockets (one plan_net_x / pt_plan call): per pin group its pocket as sorted nodes, flooded under
/// `key` = (strict, vias allowed); per group the largest cap at which its flood stopped capped.
#[derive(Default)]
pub(super) struct EfPlan {
    key: Option<(bool, bool)>,
    pockets: Vec<Vec<u32>>,
    at: HashMap<u32, usize>,
    held: usize,
    capped: HashMap<u32, usize>,
}

impl EfPlan {
    pub(super) fn reset(&mut self) {
        *self = EfPlan::default();
    }
    fn pocket(&self, gid: u32) -> Option<&[u32]> {
        self.at.get(&gid).map(|&i| self.pockets[i].as_slice())
    }
    /// Keep a closed pocket of group gid for the rest of the plan (not when the cache is full or holds one already).
    fn keep(&mut self, gid: u32, nodes: &[u32]) {
        if self.at.contains_key(&gid) || self.held + nodes.len() > EF_HOLD_MAX {
            return;
        }
        self.held += nodes.len();
        self.at.insert(gid, self.pockets.len());
        self.pockets.push(nodes.to_vec());
    }
}

/// Counters of one worker (summed into the STATs). Integers only, so that the sums do not depend on which thread
/// planned which net.
#[derive(Clone, Debug, Default)]
pub(super) struct EfStats {
    /// hooked searches; of them, with at least one probe; probes
    pub searches: u64,
    pub triggered: u64,
    pub triggers: u64,
    /// floods run, their nodes, their ends; group tests answered by a kept pocket
    pub floods: u64,
    pub nodes: u64,
    pub closed: u64,
    pub reached: u64,
    pub capped: u64,
    pub cache_hits: u64,
    /// searches proven at a probe / before they ran (from the plan's cache)
    pub certified: u64,
    pub skipped: u64,
    /// on / verify: the pops the proven searches made before their proof
    pub cert_pops: u64,
    /// failed searches that stopped at their pops cap without a proof: searches, pops
    pub uncert_capped: [u64; 2],
    /// the probes' work (work-clock picoseconds: the oracle's counters and the flood nodes at W_POP)
    pub work_ps: u64,
    /// the probes' wall time (nanoseconds, one Instant pair per probe; a wall-clock STAT, never a decision)
    pub wall_ns: u64,
    /// `1` / verify: the probes' charge on the work clock, EF_CHARGE_K x work_ps (picoseconds; 0 in shadow)
    pub charge_ps: u64,
    /// closed pocket sizes (EF_HIST classes, then larger)
    pub hist: [u64; 7],
    /// shadow: proven searches that found a path
    pub wrong: u64,
    /// shadow: proven searches (all; ended at the pops cap; empty heap; strict; negotiation): searches, pops after the proof
    pub saved: [[u64; 2]; 5],
    /// verify: searches run again without the hook; proven ones that found a path there; unproven ones whose result differs
    pub v_checked: u64,
    pub v_wrong: u64,
    pub v_diff: u64,
    /// per S3 net index: searches, triggered, certified, skipped, pops, saved pops (shadow), probe nodes, probe work ps,
    /// probe wall ns
    pub nets: HashMap<usize, [u64; 9]>,
}

impl EfStats {
    fn add(&mut self, o: &EfStats) {
        self.searches += o.searches;
        self.triggered += o.triggered;
        self.triggers += o.triggers;
        self.floods += o.floods;
        self.nodes += o.nodes;
        self.closed += o.closed;
        self.reached += o.reached;
        self.capped += o.capped;
        self.cache_hits += o.cache_hits;
        self.certified += o.certified;
        self.skipped += o.skipped;
        self.cert_pops += o.cert_pops;
        self.work_ps += o.work_ps;
        self.wall_ns += o.wall_ns;
        self.charge_ps += o.charge_ps;
        self.wrong += o.wrong;
        self.v_checked += o.v_checked;
        self.v_wrong += o.v_wrong;
        self.v_diff += o.v_diff;
        for i in 0..2 {
            self.uncert_capped[i] += o.uncert_capped[i];
            for k in 0..5 {
                self.saved[k][i] += o.saved[k][i];
            }
        }
        for i in 0..7 {
            self.hist[i] += o.hist[i];
        }
        for (&k, v) in &o.nets {
            let e = self.nets.entry(k).or_insert([0; 9]);
            for i in 0..9 {
                e[i] += v[i];
            }
        }
    }
}

/// What the switch did for one hooked search.
#[derive(Clone, Copy, Debug, Default)]
pub(super) struct EfOut {
    /// the pops count of the search at its proof (0: proven from the plan's cache before it ran)
    pub cert_at: Option<usize>,
    pub skipped: bool,
    pub triggered: bool,
    pub nodes: u64,
    pub work_ps: u64,
    pub wall_ns: u64,
}

/// How a backward flood ended.
#[derive(Debug, PartialEq, Eq)]
pub(super) enum EfEnd {
    /// queue empty: the nodes it visited (sorted), every node from which a seed can be reached along M+
    Closed(Vec<u32>),
    /// it visited a node for which `reached` holds
    Reached,
    /// it visited more than `cap` nodes
    Capped,
}

/// The backward flood (§2.2): breadth first from `seeds` along M+ backwards. A node m's predecessors are its 8 lattice
/// neighbours n with `orc.seg(n, m, k)` legal (k the direction n -> m: the call the forward search makes for that move)
/// and, when `vias` holds m's layer, the nodes n at m's xy on every other layer with `orc.via(n, m)` legal; strict: a
/// conflict count above 0 is a wall. `nodes` counts the nodes expanded.
pub(super) fn ef_close<O: Oracle>(orc: &mut O, lat: &Lattice, strict: bool, vias: Option<&[LayerId]>, seeds: &[u32], cap: usize, reached: impl Fn(u32) -> bool, nodes: &mut u64) -> EfEnd {
    let mut seen: HashSet<u32> = HashSet::new();
    let mut q: VecDeque<u32> = VecDeque::new();
    for &s in seeds {
        if seen.insert(s) {
            if reached(s) {
                return EfEnd::Reached;
            }
            if seen.len() > cap {
                return EfEnd::Capped;
            }
            q.push_back(s);
        }
    }
    let nx = lat.nx as i64;
    while let Some(m) = q.pop_front() {
        *nodes += 1;
        let (x, y) = lat.xy_of(m);
        for k in 0..8 {
            let (px, py) = (x as i64 - DIRS[k].0, y as i64 - DIRS[k].1);
            if !lat.valid(px, py) {
                continue;
            }
            let n = (m as i64 - DIRS[k].1 * nx - DIRS[k].0) as u32;
            if seen.contains(&n) {
                continue;
            }
            match orc.seg(n, m, k) {
                Some((_, c)) if !(strict && c > 0) => {}
                _ => continue,
            }
            seen.insert(n);
            if reached(n) {
                return EfEnd::Reached;
            }
            if seen.len() > cap {
                return EfEnd::Capped;
            }
            q.push_back(n);
        }
        let l = lat.layer_of(m);
        if vias.map_or(false, |v| v.contains(&l)) {
            for l1 in 0..lat.nl {
                if l1 == l {
                    continue;
                }
                let n = lat.on_layer(m, l1);
                if seen.contains(&n) {
                    continue;
                }
                match orc.via(n, m) {
                    Some(c) if !(strict && c > 0) => {}
                    _ => continue,
                }
                seen.insert(n);
                if reached(n) {
                    return EfEnd::Reached;
                }
                if seen.len() > cap {
                    return EfEnd::Capped;
                }
                q.push_back(n);
            }
        }
    }
    let mut v: Vec<u32> = seen.into_iter().collect();
    v.sort_unstable();
    EfEnd::Closed(v)
}

/// A target pin group of one search: its target nodes (sorted), whether a pocket proves it (kept or flooded in this
/// search) and whether that pocket holds a source of the search.
struct EfGroup {
    gid: u32,
    nodes: Vec<u32>,
    proven: bool,
    hit: bool,
}

/// The target groups of a search in order of first appearance; None when it has a kept-copper component among its
/// targets (PCBR_KEEP: never certified) or no target.
fn ef_groups(targets: &[Endpoint]) -> Option<Vec<EfGroup>> {
    let mut v: Vec<EfGroup> = Vec::new();
    for t in targets {
        if t.tag & COMP_BIT != 0 {
            return None;
        }
        let gid = t.tag >> 16;
        match v.last_mut().filter(|g| g.gid == gid) {
            Some(g) => g.nodes.push(t.node),
            None => match v.iter_mut().find(|g| g.gid == gid) {
                Some(g) => g.nodes.push(t.node),
                None => v.push(EfGroup { gid, nodes: vec![t.node], proven: false, hit: false }),
            },
        }
    }
    for g in &mut v {
        g.nodes.sort_unstable();
        g.nodes.dedup();
    }
    if v.is_empty() {
        None
    } else {
        Some(v)
    }
}

/// Do two sorted node lists share a node?
fn meets(a: &[u32], b: &[u32]) -> bool {
    let (s, l) = if a.len() <= b.len() { (a, b) } else { (b, a) };
    s.iter().any(|x| l.binary_search(x).is_ok())
}

fn hist_class(n: usize) -> usize {
    EF_HIST.iter().position(|&c| n <= c).unwrap_or(EF_HIST.len())
}

/// The probe of one search (Hook for the search's own oracle).
struct EfHook<'h> {
    lat: &'h Lattice,
    shadow: bool,
    strict: bool,
    vias: Option<&'h [LayerId]>,
    groups: &'h mut [EfGroup],
    plan: &'h mut EfPlan,
    efs: &'h mut EfStats,
    trig: [usize; 3],
    k: usize,
    cert_at: Option<usize>,
    triggered: bool,
    nodes: u64,
    work_ps: u64,
    wall_ns: u64,
}

impl EfHook<'_> {
    /// Is every target group proven by a closed, source-free pocket? Kept pockets were tested against the sources
    /// before the search; a group that stopped capped at this cap before in the plan, or whose kept pocket holds a
    /// source, ends the probe at once; the others are flooded in order, and the first that ends reached or capped ends
    /// the probe.
    fn prove(&mut self, cap: usize, seen: &Seen, orc: &mut Orc) -> bool {
        for g in self.groups.iter() {
            if g.hit || (!g.proven && self.plan.capped.get(&g.gid).map_or(false, |&c| c >= cap)) {
                return false;
            }
        }
        for gi in 0..self.groups.len() {
            if self.groups[gi].proven {
                continue;
            }
            self.efs.floods += 1;
            let mut nodes = 0u64;
            let end = ef_close(orc, self.lat, self.strict, self.vias, &self.groups[gi].nodes, cap, |n| seen.reached(n), &mut nodes);
            self.nodes += nodes;
            self.efs.nodes += nodes;
            // charged like pops (shadow: the counters are put back after the probe)
            orc.st.ef_nodes += nodes;
            let gid = self.groups[gi].gid;
            match end {
                EfEnd::Closed(v) => {
                    self.efs.closed += 1;
                    self.efs.hist[hist_class(v.len())] += 1;
                    // the flood met no node the search reached, so no source: the pocket proves the group for the
                    // whole search (the sources do not change), and for the plan's later searches against their sources
                    self.groups[gi].proven = true;
                    self.plan.keep(gid, &v);
                }
                EfEnd::Reached => {
                    self.efs.reached += 1;
                    return false;
                }
                EfEnd::Capped => {
                    self.efs.capped += 1;
                    let c = self.plan.capped.entry(gid).or_insert(0);
                    *c = (*c).max(cap);
                    return false;
                }
            }
        }
        true
    }
}

impl<'a> Hook<Orc<'a>> for EfHook<'_> {
    const ON: bool = true;

    fn next(&self) -> usize {
        if self.cert_at.is_some() {
            return usize::MAX;
        }
        self.trig.get(self.k).copied().unwrap_or(usize::MAX)
    }

    fn probe(&mut self, pops: usize, seen: &Seen, orc: &mut Orc<'a>) -> bool {
        self.k += 1;
        self.triggered = true;
        self.efs.triggers += 1;
        let cap = pops / EF_CAP_DIV;
        // the oracle as the search left it: the last via (§3.1), the per-search memo (the probe neither reads nor fills
        // it), the plan's own vias (ignored by the proof, §3.3), the run-long static verdict caches (read, never filled:
        // a verdict at a free pad depends on routed copper and the asking net, so a fill could change a later search)
        // and, in shadow mode, the counters (off the clock)
        let st0 = *orc.st;
        let lv = std::mem::replace(&mut orc.last_via, (u32::MAX, 0, None));
        let memo = orc.memo.take();
        let own = std::mem::take(&mut orc.own_vias);
        let fill = std::mem::replace(&mut orc.fill, false);
        let w0 = work_s(&*orc.st);
        // the proof's real cost, once per probe (STAT ef_wall_s against ef_work_s, the charge; never a decision)
        let t0 = Instant::now();
        let ok = self.prove(cap, seen, orc);
        let ns = t0.elapsed().as_nanos() as u64;
        let ps = ((work_s(&*orc.st) - w0) * 1e12).round() as u64;
        self.work_ps += ps;
        self.efs.work_ps += ps;
        self.wall_ns += ns;
        self.efs.wall_ns += ns;
        orc.fill = fill;
        orc.own_vias = own;
        orc.memo = memo;
        orc.last_via = lv;
        if self.shadow {
            *orc.st = st0;
        } else {
            // `1` / verify: the counters carry the probe's work once; the clock charges it EF_CHARGE_K times
            let extra = ((EF_CHARGE_K - 1.0) * ps as f64).round() as u64;
            orc.st.ef_extra_ps += extra;
            self.efs.charge_ps += ps + extra;
        }
        if ok {
            self.cert_at = Some(pops);
            self.efs.certified += 1;
            return !self.shadow;
        }
        false
    }
}

impl S3 {
    /// The switch's set-up (run_xzpe): the mode and the probe points. Shadow and verify must leave the run as the
    /// parent's (shadow) / as `1`'s (verify); the excess clock (PCBR_CHKUNITS) and PCBR_XCHECK keep counters the probe's
    /// checker calls could move, so with either on the switch stays off there and says so (STAT ef_mode).
    pub(super) fn ef_setup(&mut self, cfg: EfCfg) -> Option<&'static str> {
        self.ef_trig = cfg.trig;
        self.ef = cfg.mode;
        if (self.chku || self.xcheck > 0) && matches!(cfg.mode, EfMode::Shadow | EfMode::Verify) {
            self.ef = EfMode::Off;
            return Some(if cfg.mode == EfMode::Shadow { "shadow_off_chkunits_xcheck" } else { "verify_off_chkunits_xcheck" });
        }
        None
    }

    /// A hooked search with the switch on (`search_x`): the plan's kept pockets first (every target group proven and
    /// free of the search's sources: on / verify do not run it, shadow runs it unhooked), else the A* with the probe.
    /// None as the outcome: a search with a kept-copper component among its targets, run as with the switch off.
    pub(super) fn ef_run(&self, astar: &mut Astar, spec: &Spec, orc: &mut Orc, len_cap: Option<f32>, plan: &mut EfPlan, efs: &mut EfStats) -> (Option<Found>, Option<EfOut>) {
        let Some(mut groups) = ef_groups(spec.targets) else {
            return (astar.search_cap(&self.lat, spec, orc, len_cap), None);
        };
        efs.searches += 1;
        let vias = spec.via_cost.map(|_| spec.via_layers);
        let key = (spec.strict, vias.is_some());
        if plan.key != Some(key) {
            plan.reset();
            plan.key = Some(key);
        }
        let mut srcs: Option<Vec<u32>> = None;
        for g in groups.iter_mut() {
            let Some(p) = plan.pocket(g.gid) else { continue };
            if !g.nodes.iter().all(|n| p.binary_search(n).is_ok()) {
                continue;
            }
            let s = srcs.get_or_insert_with(|| {
                let mut v: Vec<u32> = spec.sources.iter().map(|e| e.node).collect();
                v.sort_unstable();
                v.dedup();
                v
            });
            g.proven = true;
            g.hit = meets(p, s);
            efs.cache_hits += 1;
        }
        let shadow = self.ef == EfMode::Shadow;
        if groups.iter().all(|g| g.proven && !g.hit) {
            efs.skipped += 1;
            let out = EfOut { cert_at: Some(0), skipped: true, ..EfOut::default() };
            let r = if shadow { astar.search_cap(&self.lat, spec, orc, len_cap) } else { None };
            return (r, Some(out));
        }
        let mut h = EfHook { lat: &self.lat, shadow, strict: spec.strict, vias, groups: &mut groups, plan, efs, trig: self.ef_trig, k: 0, cert_at: None, triggered: false, nodes: 0, work_ps: 0, wall_ns: 0 };
        let r = astar.search_hooked(&self.lat, spec, orc, len_cap, None, &mut h);
        let out = EfOut { cert_at: h.cert_at, skipped: false, triggered: h.triggered, nodes: h.nodes, work_ps: h.work_ps, wall_ns: h.wall_ns };
        (r, Some(out))
    }

    /// The counters of one hooked search once it ended (`search_x`): `dp` its pops, `max_pops` its cap.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn ef_note(&self, efs: &mut EfStats, ni: usize, eo: &EfOut, f: &Option<Found>, dp: u64, max_pops: usize, strict: bool) {
        let capped = f.is_none() && dp > max_pops as u64;
        let mut saved = 0u64;
        match eo.cert_at {
            None => {
                if capped {
                    efs.uncert_capped[0] += 1;
                    efs.uncert_capped[1] += dp;
                }
            }
            Some(c) if self.ef != EfMode::Shadow => efs.cert_pops += c as u64,
            Some(c) => {
                if f.is_some() {
                    efs.wrong += 1;
                    eprintln!("EARLYFAIL shadow: WRONG net {} proven at {} pops (skipped {}) found a path; {} pops", self.nets[ni].net, c, eo.skipped, dp);
                } else {
                    saved = dp.saturating_sub(c as u64);
                    for k in [0, if capped { 1 } else { 2 }, if strict { 3 } else { 4 }] {
                        efs.saved[k][0] += 1;
                        efs.saved[k][1] += saved;
                    }
                }
            }
        }
        efs.triggered += eo.triggered as u64;
        let e = efs.nets.entry(ni).or_insert([0; 9]);
        e[0] += 1;
        e[1] += eo.triggered as u64;
        e[2] += (eo.cert_at.is_some() && !eo.skipped) as u64;
        e[3] += eo.skipped as u64;
        e[4] += dp;
        e[5] += saved;
        e[6] += eo.nodes;
        e[7] += eo.work_ps;
        e[8] += eo.wall_ns;
    }

    /// PCBR_S3_EARLYFAIL=verify: the hooked search `r` (outcome `eo`) run once more without the hook, off the clock (the
    /// counters, A* totals put back): a proven search must find nothing there, an unproven one the same `Found`.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn ef_verify(&self, w: &mut Worker, chk: &Checker, ni: usize, own_vias: &[(Pt, SpanId, i64, i64)], sources: &[Endpoint], targets: &[Endpoint], hboxes: &[(i64, i64, i64, i64)], strict: bool, pres: f32, window: (i64, i64, i64, i64), gstage: u8, uc: Uc, max_pops: usize, eo: &EfOut, r: &Option<Found>) {
        let st0 = w.st;
        let tot = (w.astar.total_pops, w.astar.total_push, w.astar.total_hb);
        // the rerun reads the static verdict caches and fills none (as the probe), so the run goes on as `1`'s
        w.ef_rerun = true;
        let alt = self.search_x(w, chk, ni, own_vias, sources, targets, hboxes, strict, pres, window, gstage, uc, max_pops, false);
        w.ef_rerun = false;
        w.st = st0;
        (w.astar.total_pops, w.astar.total_push, w.astar.total_hb) = tot;
        w.efs.v_checked += 1;
        if eo.cert_at.is_some() {
            if alt.is_some() {
                w.efs.v_wrong += 1;
                eprintln!("EARLYFAIL verify: WRONG net {} proven at {:?} (skipped {}) but the search finds a path", self.nets[ni].net, eo.cert_at, eo.skipped);
            }
        } else if !same_found(r, &alt) {
            w.efs.v_diff += 1;
            eprintln!("EARLYFAIL verify: DIFF net {}: hooked {:?} / unhooked {:?}", self.nets[ni].net, r.as_ref().map(|f| (f.nodes.len(), f.cost, f.pops)), alt.as_ref().map(|f| (f.nodes.len(), f.cost, f.pops)));
        }
    }

    /// The switch's STATs (only when it is on, or when its set-up left it off: ef_mode then says why).
    pub(super) fn ef_stats(&self, chk: &Checker, r: &mut Routes, note: Option<&str>) {
        if let Some(n) = note {
            r.stat("ef_mode", n);
            return;
        }
        if self.ef == EfMode::Off {
            return;
        }
        let mut t = EfStats::default();
        for w in self.w0.iter().chain(self.pool.iter()) {
            t.add(&w.efs);
        }
        let sh = self.ef == EfMode::Shadow;
        let p = if sh { "ef_sh_" } else { "ef_" };
        let pair = |a: [u64; 2]| format!("{},{}", a[0], a[1]);
        let secs = |ps: u64| format!("{:.3}", ps as f64 * 1e-12 * self.wscale);
        let wall = |ns: u64| format!("{:.3}", ns as f64 * 1e-9);
        r.stat("ef_mode", match self.ef {
            EfMode::On => "on",
            EfMode::Shadow => "shadow",
            EfMode::Verify => "verify",
            EfMode::Off => "off",
        });
        r.stat("ef_trig", format!("{},{},{}", self.ef_trig[0], self.ef_trig[1], self.ef_trig[2]));
        r.stat("ef_searches", t.searches);
        r.stat("ef_triggered", t.triggered);
        r.stat("ef_triggers", t.triggers);
        r.stat("ef_groups_probed", t.floods);
        r.stat("ef_nodes", t.nodes);
        r.stat("ef_closed", t.closed);
        r.stat("ef_reached", t.reached);
        r.stat("ef_capped", t.capped);
        r.stat("ef_cache_hits", t.cache_hits);
        r.stat("ef_work_s", secs(t.work_ps));
        // what the work clock charged for the probes (EF_CHARGE_K x ef_work_s at `1` / verify, 0 in shadow)
        r.stat("ef_charge_k", format!("{:.3}", EF_CHARGE_K));
        r.stat("ef_charge_s", secs(t.charge_ps));
        // the probes' wall seconds (a wall-clock STAT: identity read-outs skip it), to set against ef_work_s
        r.stat("ef_wall_s", wall(t.wall_ns));
        r.stat(&format!("{}certified", p), t.certified);
        r.stat(&format!("{}skipped", p), t.skipped);
        if sh {
            r.stat("ef_sh_saved_pops", t.saved[0][1]);
            r.stat("ef_sh_saved_cap", pair(t.saved[1]));
            r.stat("ef_sh_saved_empty", pair(t.saved[2]));
            r.stat("ef_sh_saved_strict", pair(t.saved[3]));
            r.stat("ef_sh_saved_neg", pair(t.saved[4]));
            r.stat("ef_sh_wrong", t.wrong);
        } else {
            r.stat("ef_cert_pops", t.cert_pops);
        }
        r.stat(&format!("{}uncert_capped", p), pair(t.uncert_capped));
        let hist: Vec<String> = EF_HIST.iter().map(|c| c.to_string()).chain(std::iter::once("more".to_string())).zip(t.hist).map(|(c, n)| format!("{}:{}", c, n)).collect();
        r.stat(&format!("{}pocket_hist", p), hist.join(","));
        if self.ef == EfMode::Verify {
            r.stat("ef_v_checked", t.v_checked);
            r.stat("ef_v_wrong", t.v_wrong);
            r.stat("ef_v_diff", t.v_diff);
        }
        // per net: shadow by the pops its proofs would save, else by the pops of its hooked searches; then net index
        let mut rows: Vec<(usize, [u64; 9])> = t.nets.iter().map(|(&ni, &v)| (ni, v)).collect();
        rows.sort_by_key(|&(ni, v)| (std::cmp::Reverse(if sh { v[5] } else { v[4] }), ni));
        for (i, (ni, v)) in rows.iter().take(EF_NET_LINES).enumerate() {
            let name = encode_str(&chk.board.nets[self.nets[*ni].net as usize].name);
            let saved = if sh { v[5].to_string() } else { "-".to_string() };
            // the last column, wall_s, is wall clock
            r.stat(&format!("{}net_{}", p, i), format!("{}:{},{},{},{},{},{},{},{},{}", name, v[0], v[1], v[2], v[3], v[4], saved, v[6], secs(v[7]), wall(v[8])));
        }
    }
}

/// The same search result (path, profiles, tags, cost bits, pops)?
fn same_found(a: &Option<Found>, b: &Option<Found>) -> bool {
    match (a, b) {
        (None, None) => true,
        (Some(x), Some(y)) => x.nodes == y.nodes && x.profs == y.profs && x.src_tag == y.src_tag && x.tgt_tag == y.tgt_tag && x.cost.to_bits() == y.cost.to_bits() && x.pops == y.pops,
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    //! PCBR_S3_EARLYFAIL (design §7.3) on the tiny board (10 x 8 mm, F.Cu + B.Cu, pitch 0.2 mm). The mode and the probe
    //! points are set on the S3 (`s3.ef`, `s3.ef_trig`), never in the environment (tests run in parallel). Probe points
    //! are sized from the pocket each test floods first (`pocket`), so that a proof falls where the test says.
    use super::*;

    fn nm(v: f64) -> i64 {
        (v * 1e6).round() as i64
    }

    /// The tiny board with `nets` as NET 1, 2, .. (`<name> <cls> <vcap> <kind>`), then net W (no pads: the owner of the
    /// fixed walls), and per (net, x, y, half width, half height) in mm one F.Cu SMD pad, pad i on footprint i.
    fn board(nets: &[&str], pads: &[(u32, f64, f64, f64, f64)]) -> Board {
        let tiny = include_str!("../../../examples/tiny/board.pcbr");
        let head = &tiny[..tiny.find("NET 1 ").unwrap()];
        let tail = &tiny[tiny.find("OUTLINE").unwrap()..];
        let mut s = head.to_string();
        for (k, n) in nets.iter().enumerate() {
            s += &format!("NET {} {}\n", k + 1, n);
        }
        s += &format!("NET {} W 0 -1 S\n", nets.len() + 1);
        for (i, &(_, x, y, _, _)) in pads.iter().enumerate() {
            s += &format!("FP {} R{} {} {} 0 F 0\n", i, i + 1, nm(x), nm(y));
        }
        for (i, &(net, x, y, _, _)) in pads.iter().enumerate() {
            // PAD <id> <fp> <number> <net> <x> <y> <attr> ..
            s += &format!("PAD {} {} 1 {} {} {} smd 0\n", i, i, net, nm(x), nm(y));
        }
        for (i, &(_, x, y, hw, hh)) in pads.iter().enumerate() {
            let (x0, y0, x1, y1) = (nm(x - hw), nm(y - hh), nm(x + hw), nm(y + hh));
            s += &format!("CU P {} 0 1 200000 250000 P 0 4 {} {} {} {} {} {} {} {}\n", i, x0, y0, x1, y0, x1, y1, x0, y1);
            s += &format!("MASK {} 0 P 50000 4 {} {} {} {} {} {} {} {}\n", i, x0, y0, x1, y0, x1, y1, x0, y1);
        }
        s += tail;
        Board::parse(&s).unwrap()
    }

    /// The sides of the rectangle (x0, y0)-(x1, y1) in mm on F.Cu, without those named in `gap` ('t', 'b', 'l', 'r').
    fn sides((x0, y0, x1, y1): (f64, f64, f64, f64), gap: &str) -> Vec<(Pt, Pt)> {
        let p = |x: f64, y: f64| Pt::new(nm(x), nm(y));
        [('t', p(x0, y0), p(x1, y0)), ('b', p(x0, y1), p(x1, y1)), ('l', p(x0, y0), p(x0, y1)), ('r', p(x1, y0), p(x1, y1))].into_iter().filter(|s| !gap.contains(s.0)).map(|s| (s.1, s.2)).collect()
    }

    /// Fixed copper of net w (0.2 mm wide, F.Cu) along `segs`.
    fn fixed(b: &Board, w: u32, segs: &[(Pt, Pt)]) -> Routes {
        let mut r = Routes::new(b.hash, "pre");
        for &(a, bq) in segs {
            r.tracks.push(Track { net: w, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a, b: bq });
        }
        r
    }

    fn checker(b: &Board, pre: &Routes) -> Checker {
        let mut chk = Checker::new(b.clone());
        chk.load_routes(pre);
        chk
    }

    fn stat<'a>(r: &'a Routes, k: &str) -> Option<&'a str> {
        r.stats.iter().find(|(a, _)| a == k).map(|(_, v)| v.as_str())
    }

    fn n(r: &Routes, k: &str) -> u64 {
        stat(r, k).unwrap_or_else(|| panic!("no STAT {}", k)).parse().unwrap()
    }

    /// S3 as run_xzpe sets it up, with the switch `mode` and probe points `trig`.
    fn s3_ef(chk: &Checker, mode: EfMode, trig: [usize; 3]) -> S3 {
        let mut s3 = S3::new(chk, 36.0, 1, None);
        assert_eq!(s3.ef_setup(EfCfg { mode, trig }), None);
        s3
    }

    fn eps(s3: &S3, chk: &Checker, ni: usize, gi: usize, strict: bool) -> Vec<Endpoint> {
        let mut out = Vec::new();
        s3.group_endpoints(&mut Vec::new(), &mut [0; 8], chk, ni, gi, strict, if strict { 0.0 } else { 1.0 }, &mut out, Uc(None));
        out
    }

    /// One plan search of net ni under s3.ef on worker w: sources = `extra` and the endpoints of groups `src`, targets =
    /// the endpoints of groups `tgt`, the whole board unless `win`, no guide, the plan's own vias `own`.
    #[allow(clippy::too_many_arguments)]
    fn one(s3: &S3, chk: &Checker, w: &mut Worker, ni: usize, src: &[usize], extra: &[Endpoint], tgt: &[usize], strict: bool, max_pops: usize, win: Option<(i64, i64, i64, i64)>, own: &[(Pt, SpanId, i64, i64)]) -> Option<Found> {
        let mut sources = extra.to_vec();
        for &g in src {
            sources.extend(eps(s3, chk, ni, g, strict));
        }
        let (mut targets, mut hb) = (Vec::new(), Vec::new());
        for &g in tgt {
            targets.extend(eps(s3, chk, ni, g, strict));
            hb.push(s3.nets[ni].groups[g].bx);
        }
        let full = (0, 0, s3.lat.nx as i64 - 1, s3.lat.ny as i64 - 1);
        s3.search(w, chk, ni, own, &sources, &targets, &hb, strict, if strict { 0.0 } else { 1.0 }, win.unwrap_or(full), 0, Uc(None), max_pops, true)
    }

    /// The closed pocket of group gi of net ni (ef_close with no reached node, no cap, the plan's own vias ignored, as
    /// the probe floods it): its node count.
    fn pocket(s3: &S3, chk: &Checker, ni: usize, gi: usize, strict: bool) -> usize {
        let info = &s3.nets[ni];
        let mut seeds: Vec<u32> = eps(s3, chk, ni, gi, strict).iter().map(|e| e.node).collect();
        seeds.sort_unstable();
        seeds.dedup();
        let (mut buf, mut tmp, mut st) = (Vec::new(), Vec::new(), WStats::default());
        let mut orc = Orc { chk, lat: &s3.lat, ni: info, nc: &s3.caches[ni], owner: &s3.owner, span_of: &s3.span_of, via_layers: &s3.via_layers, memo: None, near: &s3.near, clear: &s3.clear, clear_via: &s3.clear_via, sref: &s3.sref, vref: &s3.vref, shared: &s3.shared, shared_via: &s3.shared_via, own_vias: &[], fvias: &[], buf: &mut buf, tmp: &mut tmp, st: &mut st, xcheck: 0, last_via: (u32::MAX, 0, None), neck_fixed: false, uc: Uc(None), fill: true, pm: false };
        let vias = if info.vias { Some(info.vlayers.as_slice()) } else { None };
        match ef_close(&mut orc, &s3.lat, strict, vias, &seeds, usize::MAX - 1, |_| false, &mut 0) {
            EfEnd::Closed(v) => v.len(),
            e => panic!("pocket of group {} not closed: {:?}", gi, e),
        }
    }

    /// Probe points whose first floods with cap p: a pocket of p nodes closes there.
    fn trig_at(p: usize) -> [usize; 3] {
        [EF_CAP_DIV * p, EF_CAP_DIV * p + 64, EF_CAP_DIV * p + 128]
    }

    /// A worker's counters without the wall-clock ones and `statics` (static checker calls that filled the S3's shared
    /// verdict caches: the first worker on an S3 fills them, so it depends on who ran first; a stderr diagnostic, no STAT).
    fn st_key(w: &Worker) -> String {
        let mut s = w.st;
        s.t_search = 0.0;
        s.t_plan = 0.0;
        s.prof = [0; 5];
        s.statics = 0;
        format!("{:?}", s)
    }

    /// R1 (inside POCKET) and R2; R2 the smaller pad, so a plan starts there (fewest access candidates)
    const R1: (u32, f64, f64, f64, f64) = (1, 2.0, 4.0, 0.5, 0.3);
    const R2: (u32, f64, f64, f64, f64) = (1, 8.0, 4.0, 0.2, 0.2);
    /// a ring of fixed copper around R1
    const POCKET: (f64, f64, f64, f64) = (0.9, 3.4, 3.1, 4.6);

    /// The walled pocket (R1 in a closed ring of net W), vias off: (board, checker, the pocket's node count).
    fn walled() -> (Board, Checker, usize) {
        let b = board(&["N1 0 0 S"], &[R1, R2]);
        let chk = checker(&b, &fixed(&b, 2, &sides(POCKET, "")));
        let p = pocket(&s3_ef(&chk, EfMode::Off, EF_TRIG), &chk, 0, 0, false);
        (b, chk, p)
    }

    /// Test 1: R1 in a pocket closed by fixed copper, the source R2 far away. Proven at the first probe; with the hook
    /// off the same search returns None by an empty heap, and with a pops cap between the probe and that end, at the cap.
    /// Both state models.
    #[test]
    fn ef_certifies_closed_pocket() {
        let (_b, chk, p) = walled();
        assert!(p > 0 && p < 100, "{}", p);
        let mut s3 = s3_ef(&chk, EfMode::Off, trig_at(p));
        let n0 = s3.lat.len();
        for ds in [false, true] {
            s3.ef = EfMode::Off;
            let mut w0 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
            let empty = w0.st.pops;
            assert!(empty > s3.ef_trig[0] as u64 && empty < FAIL_CAP as u64, "ds {} pops {} trig {:?}", ds, empty, s3.ef_trig);
            for cap in [FAIL_CAP, (s3.ef_trig[0] + empty as usize) / 2] {
                s3.ef = EfMode::Off;
                let mut w0 = Worker::new(n0, ds);
                assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, cap, None, &[]).is_none());
                assert_eq!(w0.st.pops, if cap == FAIL_CAP { empty } else { cap as u64 + 1 }, "ds {} cap {}", ds, cap);
                s3.ef = EfMode::On;
                let mut w1 = Worker::new(n0, ds);
                assert!(one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], false, cap, None, &[]).is_none());
                let e = &w1.efs;
                assert_eq!((w1.st.pops, w1.st.searches, w1.st.fail_searches), (s3.ef_trig[0] as u64, 1, 1), "ds {} cap {}", ds, cap);
                assert_eq!((e.searches, e.triggers, e.floods, e.closed, e.certified, e.skipped, e.cert_pops), (1, 1, 1, 1, 1, 0, s3.ef_trig[0] as u64));
                assert!(e.nodes > 0 && e.nodes <= p as u64 && w1.st.ef_nodes == e.nodes);
                assert_eq!(e.hist.iter().sum::<u64>(), 1);
                // charged: the flood nodes and the oracle's calls are on the work clock
                assert!(work_s(&w1.st) > w1.st.pops as f64 * W_POP);
                // ... EF_CHARGE_K times: the counters carry the probe's work once, ef_extra_ps the rest (in work_s)
                assert!(e.work_ps > 0 && w1.st.ef_extra_ps > 0);
                assert_eq!(e.charge_ps, e.work_ps + w1.st.ef_extra_ps);
                assert!((w1.st.ef_extra_ps as f64 - (EF_CHARGE_K - 1.0) * e.work_ps as f64).abs() <= e.triggers as f64, "ds {} cap {}", ds, cap);
                let mut base = w1.st;
                base.ef_extra_ps = 0;
                assert!((work_s(&w1.st) - work_s(&base) - w1.st.ef_extra_ps as f64 * 1e-12).abs() < 1e-9);
            }
        }
    }

    /// Test 2: the ring with a gap (its right side, toward the source; the left one would lie within the board edge's
    /// clearance): the probes (from 8 pops on, before the path's ~25 nodes are popped) end reached or capped, nothing
    /// is proven, and the Found equals the unhooked one. Both state models, negotiation and strict.
    #[test]
    fn ef_reachable_target_same_found() {
        let b = board(&["N1 0 0 S"], &[R1, R2]);
        let chk = checker(&b, &fixed(&b, 2, &sides(POCKET, "r")));
        let mut s3 = s3_ef(&chk, EfMode::Off, [8, 16, 24]);
        let n0 = s3.lat.len();
        for ds in [false, true] {
            for strict in [false, true] {
                s3.ef = EfMode::Off;
                let mut w0 = Worker::new(n0, ds);
                let f0 = one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], strict, FAIL_CAP, None, &[]);
                assert!(f0.is_some(), "ds {} strict {}", ds, strict);
                s3.ef = EfMode::On;
                let mut w1 = Worker::new(n0, ds);
                let f1 = one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], strict, FAIL_CAP, None, &[]);
                assert!(same_found(&f0, &f1), "ds {} strict {}: {:?} / {:?}", ds, strict, f0, f1);
                let e = &w1.efs;
                assert!(e.triggers >= 1 && e.floods >= 1, "ds {} strict {}: the probe did not run ({} pops)", ds, strict, w1.st.pops);
                assert_eq!((e.certified, e.skipped), (0, 0));
                // every flood ends reached or capped; a probe whose cap is not above a cap the group already stopped at
                // in this plan floods nothing (caps 0, 1, 1 here)
                assert_eq!(e.reached + e.capped, e.floods);
                assert!(e.floods <= e.triggers);
            }
        }
    }

    /// Test 3: a pocket larger than the first probe's cap: capped there, the search runs on, proven at the next probe.
    #[test]
    fn ef_capped_then_certified() {
        let (_b, chk, p) = walled();
        assert!(p >= 2);
        let mut s3 = s3_ef(&chk, EfMode::On, [EF_CAP_DIV * (p - 1), EF_CAP_DIV * p, EF_CAP_DIV * p + 64]);
        let mut w = Worker::new(s3.lat.len(), false);
        assert!(one(&s3, &chk, &mut w, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
        let e = &w.efs;
        assert_eq!((e.triggers, e.floods, e.capped, e.closed, e.certified), (2, 2, 1, 1, 1));
        assert_eq!(w.st.pops, (EF_CAP_DIV * p) as u64);
        assert_eq!(w.ef.capped.get(&0), Some(&(p - 1)));
        // the same cap again in this plan: the group is not flooded again, the probe ends at once
        s3.ef_trig = [EF_CAP_DIV * (p - 1), usize::MAX - 1, usize::MAX];
        let mut w2 = Worker::new(s3.lat.len(), false);
        w2.ef.capped.insert(0, p - 1);
        w2.ef.key = Some((false, false));
        assert!(one(&s3, &chk, &mut w2, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
        assert_eq!((w2.efs.triggers, w2.efs.floods, w2.efs.certified), (1, 0, 0));
    }

    /// The S3 net index of board net `net`.
    fn s3_index(s3: &S3, net: u32) -> usize {
        s3.nets.iter().position(|n| n.net as u32 == net).unwrap_or_else(|| panic!("net {} not an S3 net", net))
    }

    /// N1 (R1, R2) and N2 (two corner pads): the ring around R1 is N2's rippable copper. (checker, S3, N2's index).
    fn rippable(mode: EfMode) -> (Checker, S3, usize) {
        let b = board(&["N1 0 0 S", "N2 0 0 S"], &[R1, R2, (2, 0.8, 0.8, 0.2, 0.2), (2, 9.2, 7.2, 0.2, 0.2)]);
        let mut chk = Checker::new(b.clone());
        let mut s3 = s3_ef(&chk, mode, EF_TRIG);
        assert_eq!(s3_index(&s3, 1), 0);
        let n2 = s3_index(&s3, 2);
        for (a, bq) in sides(POCKET, "") {
            s3.commit_piece(&mut chk, n2, Piece::Seg { layer: 0, a, b: bq, prof: 0, nodes: Vec::new() });
        }
        (chk, s3, n2)
    }

    /// Test 4: a pocket walled by another S3 net's rippable copper: open in negotiation (the search finds its path
    /// through the conflicts, nothing proven), closed in strict mode (proven at the probe; unhooked: None).
    #[test]
    fn ef_strict_rippable_wall() {
        let (chk, mut s3, _) = rippable(EfMode::Off);
        let p = pocket(&s3, &chk, 0, 0, true);
        s3.ef_trig = trig_at(p);
        let n0 = s3.lat.len();
        for ds in [false, true] {
            s3.ef = EfMode::Off;
            let mut w0 = Worker::new(n0, ds);
            let f0 = one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]);
            assert!(f0.is_some());
            s3.ef = EfMode::On;
            let mut w1 = Worker::new(n0, ds);
            let f1 = one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]);
            assert!(same_found(&f0, &f1) && w1.efs.certified == 0);
            s3.ef = EfMode::Off;
            let mut w0 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], true, FAIL_CAP, None, &[]).is_none());
            assert!(w0.st.pops > s3.ef_trig[0] as u64);
            s3.ef = EfMode::On;
            let mut w1 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], true, FAIL_CAP, None, &[]).is_none());
            assert_eq!((w1.efs.certified, w1.st.pops), (1, s3.ef_trig[0] as u64), "ds {}", ds);
        }
    }

    /// Test 5, multi-group plan with a forest seed: A and B in one pocket, C outside with the fewest access candidates
    /// (the plan starts there). Step 1 targets A and B: both pockets close, the search is proven. The forest seeds A;
    /// A's access nodes lie in B's kept pocket, so step 2 is not proven and finds A-B as with the switch off. The plan
    /// (pieces, reason) equals the switch-off plan.
    #[test]
    fn ef_forest_seed_shares_pocket() {
        let b = board(&["N1 0 0 S"], &[(1, 1.5, 4.0, 0.3, 0.3), (1, 3.5, 4.0, 0.3, 0.3), (1, 8.0, 4.0, 0.1, 0.1)]);
        let chk = checker(&b, &fixed(&b, 2, &sides((0.6, 3.4, 4.4, 4.6), "")));
        let mut s3 = s3_ef(&chk, EfMode::Off, EF_TRIG);
        let g = &s3.nets[0].groups;
        assert_eq!(g.len(), 3);
        assert!(g[2].acc.len() < g[0].acc.len() && g[2].acc.len() < g[1].acc.len(), "{} {} {}", g[0].acc.len(), g[1].acc.len(), g[2].acc.len());
        let p = pocket(&s3, &chk, 0, 0, false).max(pocket(&s3, &chk, 0, 1, false));
        s3.ef_trig = trig_at(p);
        for ds in [false, true] {
            s3.ef = EfMode::Off;
            let mut w0 = Worker::new(s3.lat.len(), ds);
            assert!(one(&s3, &chk, &mut w0, 0, &[2], &[], &[0, 1], false, FAIL_CAP, None, &[]).is_none());
            assert!(w0.st.pops > s3.ef_trig[0] as u64);
            let mut w0 = Worker::new(s3.lat.len(), ds);
            let off = s3.plan_net(&mut w0, &chk, 0, false, 1.0);
            s3.ef = EfMode::On;
            let mut w1 = Worker::new(s3.lat.len(), ds);
            let on = s3.plan_net(&mut w1, &chk, 0, false, 1.0);
            assert_eq!(format!("{:?}", on.pieces), format!("{:?}", off.pieces), "ds {}", ds);
            assert_eq!((on.complete, on.reason), (off.complete, off.reason));
            assert_eq!((on.complete, on.reason), (false, "blocked"));
            assert!(!on.pieces.is_empty());
            let e = &w1.efs;
            assert_eq!((e.certified, e.skipped, e.closed), (1, 0, 2), "ds {} {:?}", ds, e);
            assert!(e.cache_hits >= 1);
            assert!(w1.st.pops < w0.st.pops);
        }
    }

    /// Test 6 (plane mode, at the search): a plane-site source (PLANE_BIT) whose end lies in the pocket: not proven, and
    /// the path from it is found as with the switch off; the same site left out (banned): proven.
    #[test]
    fn ef_site_source_in_pocket() {
        let (_b, chk, p) = walled();
        let mut s3 = s3_ef(&chk, EfMode::Off, trig_at(p));
        let lat = s3.lat.clone();
        let inner = lat.node(0, lat.floor_ix(nm(2.6)) as u32, lat.floor_iy(nm(4.0)) as u32);
        // a dear site (as a plane site far down the cost order): the search pops the whole outside first, so the
        // probe runs while the site is a source the search has not expanded yet
        let site = [Endpoint { node: inner, cost: 1000.0, tag: pt::PLANE_BIT }];
        s3.ef = EfMode::Off;
        let mut w0 = Worker::new(lat.len(), false);
        let f0 = one(&s3, &chk, &mut w0, 0, &[1], &site, &[0], false, FAIL_CAP, None, &[]);
        assert_eq!(f0.as_ref().map(|f| f.src_tag), Some(pt::PLANE_BIT));
        s3.ef = EfMode::On;
        let mut w1 = Worker::new(lat.len(), false);
        let f1 = one(&s3, &chk, &mut w1, 0, &[1], &site, &[0], false, FAIL_CAP, None, &[]);
        assert!(same_found(&f0, &f1) && w1.efs.certified == 0);
        let mut w2 = Worker::new(lat.len(), false);
        assert!(one(&s3, &chk, &mut w2, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
        assert_eq!(w2.efs.certified, 1);
        // the same plan, the site live again: the kept pocket holds it, so the next search is not skipped and finds it
        let f3 = one(&s3, &chk, &mut w2, 0, &[1], &site, &[0], false, FAIL_CAP, None, &[]);
        assert!(same_found(&f0, &f3) && w2.efs.skipped == 0 && w2.efs.cache_hits == 1);
    }

    /// A ring around the target (7, 4) with its right side open (x 8.1; a path round its ends runs at x >= 8.6), the
    /// small source pad at (2, 4): the target is reachable only from x > 8.1. The window ends at x = 8.4.
    fn window_case() -> (Checker, S3, (i64, i64, i64, i64)) {
        let b = board(&["N1 0 0 S"], &[(1, 2.0, 4.0, 0.2, 0.2), (1, 7.0, 4.0, 0.5, 0.3)]);
        let chk = checker(&b, &fixed(&b, 2, &sides((5.9, 3.4, 8.1, 4.6), "r")));
        let s3 = s3_ef(&chk, EfMode::Off, [64, 256, 1024]);
        let win = (0, 0, s3.lat.floor_ix(nm(8.4)), s3.lat.ny as i64 - 1);
        (chk, s3, win)
    }

    /// Test 7: a target reachable only outside the stage's window: never proven (the flood leaves the window and meets
    /// the search's nodes, or stops at its cap); the stage fails as today, with the same pops. Test 12 on the same
    /// search: it passes all three probes unproven, and the probes visit at most 7.2 % of its pops.
    #[test]
    fn ef_window_not_certified() {
        let (chk, mut s3, win) = window_case();
        let n0 = s3.lat.len();
        for ds in [false, true] {
            s3.ef = EfMode::Off;
            let mut w0 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w0, 0, &[0], &[], &[1], false, FAIL_CAP, None, &[]).is_some());
            let mut w0 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w0, 0, &[0], &[], &[1], false, FAIL_CAP, Some(win), &[]).is_none());
            s3.ef = EfMode::On;
            let mut w1 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w1, 0, &[0], &[], &[1], false, FAIL_CAP, Some(win), &[]).is_none());
            assert_eq!(w1.st.pops, w0.st.pops, "ds {}", ds);
            let e = &w1.efs;
            assert_eq!((e.triggers, e.certified, e.skipped), (3, 0, 0), "ds {} pops {}", ds, w1.st.pops);
            assert_eq!(e.reached + e.capped, 3);
            assert!(e.nodes <= (64 + 256 + 1024) as u64 / EF_CAP_DIV as u64 && e.nodes * 1000 <= w1.st.pops * 72, "ds {}: {} nodes for {} pops", ds, e.nodes, w1.st.pops);
        }
    }

    /// Test 8: vias allowed, R1 walled on F.Cu only; the plan's own vias (a grid over the pocket) block every via there by
    /// hole-to-hole, so the search fails. The proof ignores the plan's own vias: its flood leaves by a via and meets the
    /// search, nothing is proven, and the search fails as today.
    #[test]
    fn ef_own_via_not_certified() {
        // a ring wide enough for a via inside (probe_planar_uses_vias), and own vias 0.2 mm apart over all of it
        let b = board(&["N1 0 -1 S"], &[R1, R2]);
        let chk = checker(&b, &fixed(&b, 2, &sides((0.8, 2.8, 4.6, 5.2), "")));
        let mut own = Vec::new();
        for i in 0..=18 {
            for j in 0..=11 {
                own.push((Pt::new(nm(0.9 + 0.2 * i as f64), nm(2.9 + 0.2 * j as f64)), 0 as SpanId, 150_000i64, 250_000i64));
            }
        }
        let mut s3 = s3_ef(&chk, EfMode::Off, [64, 256, 1024]);
        assert!(s3.nets[0].vias);
        let n0 = s3.lat.len();
        s3.ef = EfMode::Off;
        let mut w0 = Worker::new(n0, false);
        assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_some());
        let mut w0 = Worker::new(n0, false);
        assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &own).is_none());
        s3.ef = EfMode::On;
        let mut w1 = Worker::new(n0, false);
        assert!(one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], false, FAIL_CAP, None, &own).is_none());
        assert_eq!(w1.st.pops, w0.st.pops);
        assert!(w1.efs.triggers >= 1 && w1.efs.certified == 0 && w1.efs.skipped == 0);
    }

    /// Test 9: the plan's cache. A second search of the plan with the same targets is not run (0 pops, a failed search);
    /// a new plan (the cache is per plan) after a rip that opens the pocket probes again and finds the path.
    #[test]
    fn ef_cache_per_plan() {
        let (_b, chk, p) = walled();
        let s3 = s3_ef(&chk, EfMode::On, trig_at(p));
        let mut w = Worker::new(s3.lat.len(), false);
        assert!(one(&s3, &chk, &mut w, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
        let (p1, s1, f1) = (w.st.pops, w.st.searches, w.st.fail_searches);
        assert!(one(&s3, &chk, &mut w, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
        assert_eq!((w.st.pops, w.st.searches, w.st.fail_searches), (p1, s1 + 1, f1 + 1));
        assert_eq!((w.efs.certified, w.efs.skipped, w.efs.cache_hits), (1, 1, 1));
        // strict mode: a key change empties the cache (the pockets were flooded in negotiation)
        assert!(one(&s3, &chk, &mut w, 0, &[1], &[], &[0], true, FAIL_CAP, None, &[]).is_none());
        assert_eq!(w.efs.skipped, 1);
        // a rippable ring, strict: blocked; rip its net and plan again: complete
        let (mut chk, mut s3, n2) = rippable(EfMode::On);
        s3.ef_trig = trig_at(pocket(&s3, &chk, 0, 0, true));
        let mut w = Worker::new(s3.lat.len(), false);
        let a = s3.plan_net(&mut w, &chk, 0, true, 0.0);
        assert_eq!((a.complete, a.reason), (false, "strict-fail"));
        assert!(w.efs.certified >= 1);
        s3.rip(&mut chk, n2);
        let skipped = w.efs.skipped;
        let b = s3.plan_net(&mut w, &chk, 0, true, 0.0);
        assert!(b.complete && !b.pieces.is_empty());
        assert_eq!(w.efs.skipped, skipped);
    }

    /// Test 10: WALL's floods are not hooked: with the switch on, the dead pocket's set-up flood gives the same verdict
    /// and no hooked search runs; in a run the wall_* STATs and the routes are the switch-off run's.
    #[test]
    fn ef_wall_not_hooked() {
        let b = board(&["N1 0 0 S"], &[(1, 2.0, 4.0, 0.5, 0.3), (1, 8.0, 4.0, 0.5, 0.3)]);
        let pre = fixed(&b, 2, &sides(POCKET, ""));
        let mut verdicts = Vec::new();
        for mode in [EfMode::Off, EfMode::On] {
            let mut chk = checker(&b, &pre);
            let mut s3 = s3_ef(&chk, mode, [16, 32, 64]);
            s3.wall.on = true;
            s3.wall.probed = vec![false; s3.nets.len()];
            verdicts.push(s3.probe_net(&mut chk, 0, WALL_CAP0));
            assert_eq!(s3.w0.as_ref().unwrap().efs.searches, 0);
        }
        assert_eq!(verdicts, vec![1, 1]);
        let run = |mode: EfMode| {
            let mut chk = checker(&b, &pre);
            run_xzpe(&mut chk, &StageOpts::default(), true, None, false, PtCfg::default(), EfCfg { mode, trig: [16, 32, 64] })
        };
        let (r0, r1) = (run(EfMode::Off), run(EfMode::On));
        assert_eq!((&r1.tracks, &r1.vias, &r1.open), (&r0.tracks, &r0.vias, &r0.open));
        let wall = |r: &Routes| r.stats.iter().filter(|(k, _)| k.starts_with("wall_")).cloned().collect::<Vec<_>>();
        assert_eq!(wall(&r1), wall(&r0));
        assert_eq!(stat(&r0, "wall_groups_dead"), Some("1"));
    }

    /// Test 11, property: random fixed walls (and rippable walls of N2, and rings), random source / target groups,
    /// negotiation and strict, both state models, vias on and off. Whenever the probe proves a search, the unhooked
    /// search returns None; whenever it does not, hooked and unhooked return the same Found.
    #[test]
    fn ef_property_random() {
        let mut rng = 0x9E37_79B9_7F4A_7C15u64;
        let mut next = move |m: u64| {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            rng % m
        };
        let (mut proven, mut found, mut failed, mut ran) = (0, 0, 0, 0);
        // inside the board's copper edge clearance
        let clampx = |v: i64| v.clamp(nm(0.4), nm(9.6));
        let clampy = |v: i64| v.clamp(nm(0.4), nm(7.6));
        for trial in 0..64 {
            let vcap = if trial % 3 == 0 { "-1" } else { "0" };
            let n1 = format!("N1 0 {} S", vcap);
            let mut pads = Vec::new();
            for _ in 0..3 {
                pads.push((1u32, 1.5 + next(70) as f64 / 10.0, 1.5 + next(50) as f64 / 10.0, 0.3, 0.3));
            }
            pads.push((2, 0.8, 0.8, 0.2, 0.2));
            pads.push((2, 9.2, 7.2, 0.2, 0.2));
            let b = board(&[n1.as_str(), "N2 0 0 S"], &pads);
            let mut segs: Vec<(Pt, Pt)> = Vec::new();
            for _ in 0..(4 + next(8)) {
                let (x, y) = (nm(0.5 + next(90) as f64 / 10.0), nm(0.5 + next(70) as f64 / 10.0));
                let (dx, dy) = [(1, 0), (0, 1), (1, 1), (1, -1)][next(4) as usize];
                let l = nm(0.4 + next(30) as f64 / 10.0);
                segs.push((Pt::new(x, y), Pt::new(clampx(x + dx * l), clampy(y + dy * l))));
            }
            // a ring (closed or open) around the first pad in most trials
            if next(4) > 0 {
                let (cx, cy) = (pads[0].1, pads[0].2);
                segs.extend(sides((cx - 1.0, cy - 0.7, cx + 1.0, cy + 0.7), ["", "", "l", "t"][next(4) as usize]));
            }
            let mut chk = checker(&b, &fixed(&b, 3, &segs));
            let mut s3 = s3_ef(&chk, EfMode::Off, [32 + 16 * next(8) as usize, 640, 1600]);
            let (Some(i1), Some(i2)) = (s3.nets.iter().position(|n| n.net == 1), s3.nets.iter().position(|n| n.net == 2)) else { continue };
            if s3.nets[i1].groups.len() < 2 {
                continue;
            }
            for _ in 0..next(4) {
                let (x, y) = (nm(0.5 + next(90) as f64 / 10.0), nm(0.5 + next(70) as f64 / 10.0));
                let l = nm(0.4 + next(20) as f64 / 10.0);
                let (a, bq) = if next(2) == 0 { (Pt::new(x, y), Pt::new(clampx(x + l), y)) } else { (Pt::new(x, y), Pt::new(x, clampy(y + l))) };
                s3.commit_piece(&mut chk, i2, Piece::Seg { layer: 0, a, b: bq, prof: 0, nodes: Vec::new() });
            }
            let ng = s3.nets[i1].groups.len();
            // the first pad's group (the ringed one) the target in half the trials
            let t = if next(2) == 0 { s3.nets[i1].groups.iter().position(|g| g.pads.contains(&0)).unwrap_or(0) } else { next(ng as u64) as usize };
            ran += 1;
            let src: Vec<usize> = (0..ng).filter(|&g| g != t && (next(3) > 0 || g == (t + 1) % ng)).collect();
            let tgt: Vec<usize> = (0..ng).filter(|&g| !src.contains(&g) && (g == t || next(2) == 0)).collect();
            for ds in [false, true] {
                for strict in [false, true] {
                    s3.ef = EfMode::Off;
                    let mut w0 = Worker::new(s3.lat.len(), ds);
                    let f0 = one(&s3, &chk, &mut w0, i1, &src, &[], &tgt, strict, FAIL_CAP, None, &[]);
                    s3.ef = EfMode::On;
                    let mut w1 = Worker::new(s3.lat.len(), ds);
                    let f1 = one(&s3, &chk, &mut w1, i1, &src, &[], &tgt, strict, FAIL_CAP, None, &[]);
                    if w1.efs.certified + w1.efs.skipped > 0 {
                        assert!(f0.is_none(), "trial {} ds {} strict {}: proven, but the search finds a path", trial, ds, strict);
                        proven += 1;
                    } else {
                        assert!(same_found(&f0, &f1), "trial {} ds {} strict {}", trial, ds, strict);
                        if f0.is_some() {
                            found += 1;
                        } else {
                            failed += 1;
                        }
                    }
                }
            }
        }
        eprintln!("ef_property_random: {} trials run; searches proven {} found {} failed unproven {}", ran, proven, found, failed);
        assert!(proven > 0 && found > 0, "coverage: {} trials; proven {} found {} failed unproven {}", ran, proven, found, failed);
    }

    /// Shadow: the search runs to its own end with the counters of the unhooked search (the probe is off the clock and
    /// leaves no trace), the proof is counted with the pops it would save; a second search of the plan that the cache
    /// would skip runs too and counts as skipped. A reachable target: the same Found and counters.
    #[test]
    fn ef_shadow_inert_and_counts() {
        let (_b, chk, p) = walled();
        let mut s3 = s3_ef(&chk, EfMode::Off, trig_at(p));
        let n0 = s3.lat.len();
        for ds in [false, true] {
            s3.ef = EfMode::Off;
            let mut w0 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
            let full = w0.st.pops;
            s3.ef = EfMode::Shadow;
            let mut w1 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
            assert_eq!(st_key(&w1), st_key(&w0), "ds {}", ds);
            let t0 = s3.ef_trig[0] as u64;
            let e = &w1.efs;
            assert_eq!((e.certified, e.skipped, e.wrong, e.cert_pops), (1, 0, 0, 0));
            assert_eq!(e.saved[0], [1, full - t0]);
            assert_eq!((e.saved[1], e.saved[2], e.saved[3], e.saved[4]), ([0, 0], [1, full - t0], [0, 0], [1, full - t0]));
            assert_eq!(e.nets.get(&0).copied(), Some([1, 1, 1, 0, full, full - t0, e.nodes, e.work_ps, e.wall_ns]));
            assert!(e.nodes > 0 && e.work_ps > 0);
            // shadow charges nothing
            assert_eq!((e.charge_ps, w1.st.ef_extra_ps), (0, 0));
            // the plan's second search: the cache would skip it; shadow runs it in full
            s3.ef = EfMode::Off;
            assert!(one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
            s3.ef = EfMode::Shadow;
            assert!(one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
            assert_eq!(st_key(&w1), st_key(&w0));
            assert_eq!((w1.efs.certified, w1.efs.skipped, w1.efs.saved[0]), (1, 1, [2, 2 * full - t0]));
            // at the pops cap: counted as a cap end
            let cap = (t0 as usize + full as usize) / 2;
            let mut w2 = Worker::new(n0, ds);
            assert!(one(&s3, &chk, &mut w2, 0, &[1], &[], &[0], false, cap, None, &[]).is_none());
            assert_eq!((w2.st.pops, w2.efs.saved[1]), (cap as u64 + 1, [1, cap as u64 + 1 - t0]));
        }
        // a reachable target
        let b = board(&["N1 0 0 S"], &[R1, R2]);
        let chk = checker(&b, &fixed(&b, 2, &sides(POCKET, "r")));
        let mut s3 = s3_ef(&chk, EfMode::Off, [8, 16, 24]);
        let mut w0 = Worker::new(s3.lat.len(), false);
        let f0 = one(&s3, &chk, &mut w0, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]);
        s3.ef = EfMode::Shadow;
        let mut w1 = Worker::new(s3.lat.len(), false);
        let f1 = one(&s3, &chk, &mut w1, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]);
        assert!(f0.is_some() && same_found(&f0, &f1) && st_key(&w0) == st_key(&w1) && w1.efs.triggers >= 1 && w1.efs.certified == 0);
    }

    /// Off is inert: the value parse; a hooked search with the switch off is the unhooked one (counters, Found) and
    /// touches no EARLYFAIL state; a run writes no ef_ STAT. Shadow / verify with PCBR_XCHECK stay off and say so.
    #[test]
    fn ef_off_is_inert() {
        for (v, m) in [(None, EfMode::Off), (Some(""), EfMode::Off), (Some("0"), EfMode::Off), (Some("true"), EfMode::Off), (Some("on"), EfMode::Off), (Some("Shadow"), EfMode::Off), (Some("2"), EfMode::Off), (Some("1"), EfMode::On), (Some(" 1 "), EfMode::On), (Some("shadow"), EfMode::Shadow), (Some("verify"), EfMode::Verify)] {
            assert_eq!(ef_mode_of(v), m, "{:?}", v);
        }
        assert_eq!(EfCfg::default(), EfCfg { mode: EfMode::Off, trig: EF_TRIG });
        let (b, chk, p) = walled();
        let s3 = s3_ef(&chk, EfMode::Off, trig_at(p));
        let full = (0, 0, s3.lat.nx as i64 - 1, s3.lat.ny as i64 - 1);
        let (src, tgt) = (eps(&s3, &chk, 0, 1, false), eps(&s3, &chk, 0, 0, false));
        let hb = [s3.nets[0].groups[0].bx];
        let mut ws = [Worker::new(s3.lat.len(), false), Worker::new(s3.lat.len(), false)];
        for (k, w) in ws.iter_mut().enumerate() {
            assert!(s3.search(w, &chk, 0, &[], &src, &tgt, &hb, false, 1.0, full, 0, Uc(None), FAIL_CAP, k == 1).is_none());
            assert!(w.ef_last.is_none() && w.efs.searches == 0 && w.ef.key.is_none() && w.st.ef_nodes == 0 && w.st.ef_extra_ps == 0);
        }
        assert_eq!(st_key(&ws[0]), st_key(&ws[1]));
        let mut chk2 = checker(&b, &fixed(&b, 2, &sides(POCKET, "")));
        let r = run_xzpe(&mut chk2, &StageOpts::default(), false, None, false, PtCfg::default(), EfCfg { mode: EfMode::Off, trig: trig_at(p) });
        assert!(r.stats.iter().all(|(k, _)| !k.starts_with("ef_")), "{:?}", r.stats);
        let mut s3x = S3::new(&chk, 36.0, 1, None);
        s3x.xcheck = 7;
        assert_eq!(s3x.ef_setup(EfCfg { mode: EfMode::Shadow, trig: EF_TRIG }), Some("shadow_off_chkunits_xcheck"));
        assert_eq!(s3x.ef, EfMode::Off);
        assert_eq!(s3x.ef_setup(EfCfg { mode: EfMode::On, trig: EF_TRIG }), None);
        assert_eq!(s3x.ef, EfMode::On);
    }

    /// Whole runs on the walled pocket (R2 the smaller pad: the plan starts outside and probes): shadow's routes and
    /// every STAT but the wall-clock ones and its own are the switch-off run's, ef_sh_wrong 0 with a proof counted; on
    /// and verify give the same routes and opens, verify finds no wrong proof and no different search, and two on runs
    /// are equal.
    #[test]
    fn ef_runs_shadow_on_verify() {
        let (b, _chk, p) = walled();
        let pre = fixed(&b, 2, &sides(POCKET, ""));
        let run = |mode: EfMode| {
            let mut chk = checker(&b, &pre);
            run_xzpe(&mut chk, &StageOpts::default(), false, None, false, PtCfg::default(), EfCfg { mode, trig: trig_at(p) })
        };
        let (off, sh, on, on2, ver) = (run(EfMode::Off), run(EfMode::Shadow), run(EfMode::On), run(EfMode::On), run(EfMode::Verify));
        // the wall-clock STATs (s3prof's cmp_routes.py WALL set)
        let wallclock = |k: &str| k.starts_with("seconds") || k.ends_with("_seconds") || (k.starts_with("prof_") && k.ends_with("_s"));
        let body = |r: &Routes| (r.tracks.clone(), r.vias.clone(), r.open.clone());
        let keep = |r: &Routes| r.stats.iter().filter(|(k, _)| !wallclock(k) && !k.starts_with("ef_")).cloned().collect::<Vec<_>>();
        assert_eq!(body(&sh), body(&off));
        assert_eq!(keep(&sh), keep(&off));
        assert!(!off.open.is_empty());
        assert_eq!(stat(&sh, "ef_mode"), Some("shadow"));
        assert_eq!(n(&sh, "ef_sh_wrong"), 0);
        assert!(n(&sh, "ef_sh_certified") + n(&sh, "ef_sh_skipped") >= 1 && n(&sh, "ef_sh_saved_pops") > 0, "{:?}", sh.stats);
        assert!(stat(&sh, "ef_sh_net_0").map_or(false, |v| v.starts_with("N1:")));
        assert_eq!(body(&on), body(&off));
        assert_eq!(body(&on2), body(&on));
        assert_eq!(keep(&on2), keep(&on));
        assert!(n(&on, "ef_certified") + n(&on, "ef_skipped") >= 1);
        assert!(n(&on, "pops") < n(&off, "pops"));
        assert_eq!(body(&ver), body(&on));
        assert_eq!(keep(&ver), keep(&on));
        assert!(n(&ver, "ef_v_checked") > 0);
        assert_eq!((n(&ver, "ef_v_wrong"), n(&ver, "ef_v_diff")), (0, 0));
        assert!(off.stats.iter().all(|(k, _)| !k.starts_with("ef_")));
        // the probes' wall seconds in every mode with the switch on, and as the per-net rows' 9th column (wall clock: no
        // value is asserted)
        for r in [&sh, &on, &ver] {
            assert!(stat(r, "ef_wall_s").map_or(false, |v| v.parse::<f64>().map_or(false, |x| x >= 0.0)), "{:?}", r.stats);
        }
        assert_eq!(stat(&sh, "ef_sh_net_0").map(|v| v.rsplit(':').next().unwrap().split(',').count()), Some(9));
        assert_eq!(stat(&on, "ef_net_0").map(|v| v.rsplit(':').next().unwrap().split(',').count()), Some(9));
        // the charge: none in shadow, printed at `1` and verify
        assert_eq!(stat(&sh, "ef_charge_s"), Some("0.000"));
        for r in [&on, &ver] {
            assert!(stat(r, "ef_charge_s").map_or(false, |v| v.parse::<f64>().is_ok()), "{:?}", r.stats);
        }
    }

    /// ef_close on its own: closed / reached / capped, the cap counted in visited nodes, the expanded nodes counted.
    #[test]
    fn ef_close_ends() {
        let (_b, chk, p) = walled();
        let s3 = s3_ef(&chk, EfMode::Off, EF_TRIG);
        let info = &s3.nets[0];
        let mut seeds: Vec<u32> = eps(&s3, &chk, 0, 0, false).iter().map(|e| e.node).collect();
        seeds.sort_unstable();
        seeds.dedup();
        let (mut buf, mut tmp, mut st) = (Vec::new(), Vec::new(), WStats::default());
        let mut orc = Orc { chk: &chk, lat: &s3.lat, ni: info, nc: &s3.caches[0], owner: &s3.owner, span_of: &s3.span_of, via_layers: &s3.via_layers, memo: None, near: &s3.near, clear: &s3.clear, clear_via: &s3.clear_via, sref: &s3.sref, vref: &s3.vref, shared: &s3.shared, shared_via: &s3.shared_via, own_vias: &[], fvias: &[], buf: &mut buf, tmp: &mut tmp, st: &mut st, xcheck: 0, last_via: (u32::MAX, 0, None), neck_fixed: false, uc: Uc(None), fill: true, pm: false };
        let mut nodes = 0u64;
        let EfEnd::Closed(v) = ef_close(&mut orc, &s3.lat, false, None, &seeds, p, |_| false, &mut nodes) else { panic!() };
        assert_eq!((v.len(), nodes), (p, p as u64));
        assert!(v.windows(2).all(|w| w[0] < w[1]) && seeds.iter().all(|s| v.binary_search(s).is_ok()));
        assert_eq!(ef_close(&mut orc, &s3.lat, false, None, &seeds, p - 1, |_| false, &mut nodes), EfEnd::Capped);
        let far = v[v.len() / 2];
        assert_eq!(ef_close(&mut orc, &s3.lat, false, None, &seeds, p, |n| n == far, &mut nodes), EfEnd::Reached);
        assert_eq!(ef_close(&mut orc, &s3.lat, false, None, &seeds, 0, |_| false, &mut nodes), EfEnd::Capped);
        assert_eq!(hist_class(16), 0);
        assert_eq!(hist_class(17), 1);
        assert_eq!(hist_class(65536), 5);
        assert_eq!(hist_class(65537), 6);
        assert!(meets(&[1, 5, 9], &[2, 9]) && !meets(&[1, 5], &[2, 6, 7]) && !meets(&[], &[1]));
    }

    /// The tiny board with `nets` as NET 1, 2, .. and per (net, x, y, half width, half height) in mm one F.Cu SMD pad
    /// whose copper is on the pad's net (no mask), pad i on footprint i; the pads `free` are free pads (FREEPAD).
    fn board_free(nets: &[&str], pads: &[(u32, f64, f64, f64, f64)], free: &[usize]) -> Board {
        let tiny = include_str!("../../../examples/tiny/board.pcbr");
        let head = &tiny[..tiny.find("NET 1 ").unwrap()];
        let tail = &tiny[tiny.find("OUTLINE").unwrap()..];
        let mut s = head.to_string();
        for (k, n) in nets.iter().enumerate() {
            s += &format!("NET {} {}\n", k + 1, n);
        }
        for (i, &(_, x, y, _, _)) in pads.iter().enumerate() {
            s += &format!("FP {} R{} {} {} 0 F 0\n", i, i + 1, nm(x), nm(y));
        }
        for (i, &(net, x, y, _, _)) in pads.iter().enumerate() {
            s += &format!("PAD {} {} 1 {} {} {} smd 0\n", i, i, net, nm(x), nm(y));
        }
        for (i, &(net, x, y, hw, hh)) in pads.iter().enumerate() {
            let (x0, y0, x1, y1) = (nm(x - hw), nm(y - hh), nm(x + hw), nm(y + hh));
            s += &format!("CU P {} 0 {} 200000 250000 P 0 4 {} {} {} {} {} {} {} {}\n", i, net, x0, y0, x1, y0, x1, y1, x0, y1);
        }
        for &i in free {
            s += &format!("FREEPAD {}\n", i);
        }
        s += tail;
        Board::parse(&s).unwrap()
    }

    /// Every entry of the S3's run-long static verdict caches: sref, vref, the far move caches and the nets' move
    /// caches, the far via caches and the nets' via caches (0 unknown, 1 legal, 2 illegal).
    fn verdicts(s3: &S3, chk: &Checker) -> Vec<u8> {
        let code = |v: Option<bool>| match v {
            None => 0u8,
            Some(true) => 1,
            Some(false) => 2,
        };
        let mut out: Vec<u8> = s3.sref.iter().chain(s3.vref.iter()).map(|a| a.load(Relaxed)).collect();
        let n = s3.lat.len() as u32;
        for m in s3.shared.iter().chain(s3.caches.iter().flat_map(|c| [&c.mc, &c.mcn])).filter(|m| m.is_allocated()) {
            for i in 0..n {
                out.extend((0..8).map(|k| code(m.get(i, k))));
            }
        }
        let (nsp, nxy) = (chk.board.spans.len(), s3.lat.nxy());
        for c in s3.shared_via.iter().chain(s3.caches.iter().map(|c| &c.vc)).filter(|c| c.is_allocated()) {
            for sl in 0..nsp {
                out.extend((0..nxy).map(|xy| code(c.get(sl, xy))));
            }
        }
        out
    }

    /// The oracle of net ni's searches on s3 (no memo, no own vias); `fill` as `Orc::fill`.
    fn test_orc<'a>(s3: &'a S3, chk: &'a Checker, ni: usize, buf: &'a mut Vec<ItemId>, tmp: &'a mut Vec<ItemId>, st: &'a mut WStats, fill: bool) -> Orc<'a> {
        Orc { chk, lat: &s3.lat, ni: &s3.nets[ni], nc: &s3.caches[ni], owner: &s3.owner, span_of: &s3.span_of, via_layers: &s3.via_layers, memo: None, near: &s3.near, clear: &s3.clear, clear_via: &s3.clear_via, sref: &s3.sref, vref: &s3.vref, shared: &s3.shared, shared_via: &s3.shared_via, own_vias: &[], fvias: &[], buf, tmp, st, xcheck: 0, last_via: (u32::MAX, 0, None), neck_fixed: false, uc: Uc(None), fill, pm: false }
    }

    /// Review 乙-1 (H_EARLYFAIL_REVIEW_OPUS.md): the probe reads S3's run-long static verdict caches and fills none. On
    /// the walled pocket it floods moves the search never makes; after a shadow search every cache is as after the
    /// unhooked search, after an on search a part of that, while the same flood with filling on adds entries.
    #[test]
    fn ef_probe_fills_no_cache() {
        let (_b, chk, p) = walled();
        for ds in [false, true] {
            let mut v = Vec::new();
            for mode in [EfMode::Off, EfMode::Shadow, EfMode::On] {
                let mut s3 = s3_ef(&chk, EfMode::Off, trig_at(p));
                s3.ef = mode;
                let mut w = Worker::new(s3.lat.len(), ds);
                assert!(one(&s3, &chk, &mut w, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
                assert_eq!(w.efs.certified, (mode != EfMode::Off) as u64, "ds {} {:?}", ds, mode);
                v.push(verdicts(&s3, &chk));
            }
            assert!(v[0].iter().any(|&x| x != 0));
            assert!(v[1] == v[0], "ds {}: the shadow search left other caches than the unhooked one", ds);
            assert!(v[2].iter().zip(&v[0]).all(|(a, b)| *a == 0 || a == b), "ds {}: the on search filled an entry the unhooked one did not", ds);
            // the probe's flood with filling on (`pocket`) writes entries the search did not
            let s3 = s3_ef(&chk, EfMode::Off, trig_at(p));
            let mut w = Worker::new(s3.lat.len(), ds);
            assert!(one(&s3, &chk, &mut w, 0, &[1], &[], &[0], false, FAIL_CAP, None, &[]).is_none());
            assert!(pocket(&s3, &chk, 0, 0, false) > 0);
            assert!(verdicts(&s3, &chk) != v[0], "ds {}: the pocket's flood filled nothing new", ds);
        }
    }

    /// The review's unit check (乙-1): a segment of N1 over the unowned free pad F passes the static check and fails once
    /// N2's copper touches F (`free_pad_owner` reads routed copper), so a verdict cached at F depends on when it was
    /// filled. The probe's oracle (fill false) answers the move over F and leaves every cache unfilled; once N2 owns F,
    /// a search's oracle (fill true) finds the move illegal.
    #[test]
    fn ef_free_pad_probe_leaves_cache() {
        let pads: [(u32, f64, f64, f64, f64); 5] = [(1, 2.0, 4.0, 0.2, 0.2), (1, 8.0, 4.0, 0.2, 0.2), (2, 0.8, 0.8, 0.2, 0.2), (2, 9.2, 7.2, 0.2, 0.2), (3, 5.0, 4.0, 0.2, 1.0)];
        let b = board_free(&["N1 0 0 S", "N2 0 0 S", "F 0 0 S"], &pads, &[4]);
        assert!(b.is_free_pad(4) && !b.is_free_pad(0));
        let mut chk = Checker::new(b.clone());
        let s3 = s3_ef(&chk, EfMode::Off, EF_TRIG);
        let n1 = s3_index(&s3, 1);
        // a move along DIRS[0] on F.Cu, across F
        assert_eq!(DIRS[0], (1, 0));
        let (ix, iy) = (s3.lat.floor_ix(nm(5.0)) as u32, s3.lat.floor_iy(nm(4.0)) as u32);
        let (from, to) = (s3.lat.node(0, ix, iy), s3.lat.node(0, ix + 1, iy));
        let (a, z) = (s3.lat.node_pos(from), s3.lat.node_pos(to));
        assert!(chk.segment_static_ok(0, 0, a, z, 1));
        let (mut buf, mut tmp, mut st) = (Vec::new(), Vec::new(), WStats::default());
        let before = verdicts(&s3, &chk);
        assert!(test_orc(&s3, &chk, n1, &mut buf, &mut tmp, &mut st, false).seg(from, to, 0).is_some());
        assert!(verdicts(&s3, &chk) == before, "the probe's oracle filled a cache");
        // N2's copper touches F's upper end, 0.7 mm from the move: F is N2's now
        chk.add_segment(0, 0, Pt::new(nm(5.0), nm(4.9)), Pt::new(nm(5.0), nm(6.0)), 2, "-");
        assert!(!chk.segment_static_ok(0, 0, a, z, 1));
        assert!(test_orc(&s3, &chk, n1, &mut buf, &mut tmp, &mut st, true).seg(from, to, 0).is_none());
    }

    /// Merge rule 2 onto the v2.2 tip (design H_S3RBUDGET_FABLE.md §3.6 item 2): Spec::via_chain (a via straight after a
    /// via; ZPOCKET's closures, astar.rs) adds only moves of M+, since ef_close takes a node's via predecessors from every
    /// other layer with no via-after-via rule. Three layers of 3 x 3 nodes, no lattice move legal, a via only between
    /// neighbouring layers: layer 2 is reached from layer 0 at one point only by two vias in a row. The A* finds that
    /// path with via_chain and none without it (both state models); the backward flood from the layer-2 node takes in
    /// the layer-0 source (closed with all three nodes; reached when the source is marked), so no probe can refuse it.
    #[test]
    fn ef_via_chain_in_m_plus() {
        struct Adj {
            nxy: u32,
        }
        impl Oracle for Adj {
            fn seg(&mut self, _: u32, _: u32, _: usize) -> Option<(u32, u16)> {
                None
            }
            fn via(&mut self, from: u32, to: u32) -> Option<u16> {
                if (from / self.nxy).abs_diff(to / self.nxy) == 1 {
                    Some(0)
                } else {
                    None
                }
            }
        }
        let lat = Lattice { origin: Pt::new(0, 0), pitch: 200_000, nx: 3, ny: 3, nl: 3 };
        let (src, mid, tgt) = (lat.node(0, 1, 1), lat.node(1, 1, 1), lat.node(2, 1, 1));
        let hist = vec![0.0f32; lat.len()];
        let layers: [LayerId; 3] = [0, 1, 2];
        let sources = [Endpoint { node: src, cost: 0.0, tag: 0 }];
        let targets = [Endpoint { node: tgt, cost: 0.0, tag: 1 << 16 }];
        let hb = [(1i64, 1i64, 1i64, 1i64)];
        for ds in [false, true] {
            let mut found = Vec::new();
            for chain in [false, true] {
                let spec = Spec { sources: &sources, targets: &targets, hboxes: &hb, strict: false, pres_fac: 1.0, hist: &hist, via_cost: Some(1.0), via_layers: &layers, window: (0, 0, 2, 2), max_pops: 1000, hweight: 1.0, guide: None, via_chain: chain };
                let mut a = Astar::new(lat.len(), ds);
                found.push(a.search_cap(&lat, &spec, &mut Adj { nxy: lat.nxy() }, None).map(|f| f.nodes));
            }
            assert_eq!(found, vec![None, Some(vec![src, mid, tgt])], "ds {}", ds);
        }
        let mut orc = Adj { nxy: lat.nxy() };
        let mut nodes = 0u64;
        assert_eq!(ef_close(&mut orc, &lat, false, Some(&layers[..]), &[tgt], 64, |_| false, &mut nodes), EfEnd::Closed(vec![src, mid, tgt]));
        assert_eq!(nodes, 3);
        assert_eq!(ef_close(&mut orc, &lat, false, Some(&layers[..]), &[tgt], 64, |n| n == src, &mut 0), EfEnd::Reached);
    }
}
