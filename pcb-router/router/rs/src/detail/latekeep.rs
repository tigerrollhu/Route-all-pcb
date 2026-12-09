//! PCBR_S3_LATEKEEP=1 (rung H; design\H_PTFAST_FLOOD_DIAG.md §3, PTFAST2's part 4 as a switch of its own, the
//! director's ruling 11-21; the review design\H_PTFAST2_REVIEW_OPUS.md 丙1-丙7, 丙9 folded in). On top of
//! PCBR_S3_PLANETGT=1 (pt.rs PtCfg::with_latekeep; alone, unset or not `1`: nothing here runs, every output as without it).
//!
//! A negotiation pass (route_many inside negotiate(), not strict) does not rip and re-plan a plane-mode net that has
//! copper when the work-clock time left before the negotiation deadline is less than the work of the net's last committed
//! plan (`work`: its own work plus its excess clock, scaled, 丙3) and the net's via permission is the one that plan had
//! (丙5). The net keeps its copper, and its conflicts for strict mode, as if the pass had ended just before it. The test
//! sits in all three paths of route_many: sequential, speculative and batched (there at the batch's formation, and the
//! net leaves the pass). Without it a pass that starts a few seconds before the deadline rips such a net and its re-plan
//! is cut (OPEN time): on H11 under PTFAST iteration 2 began 14.6 s before the deadline (limit x 0.7, switch_big); GND's
//! re-plan was cut after 54 groups, the plan before it had joined 380. HROLES's own GND plan of iteration 1 ran into the
//! deadline the same way.
//!
//! Re-plans inside a pass (丙1): a plane-mode net ripped for the pass whose plan hits copper committed earlier in its
//! round (batched, overlapping rounds before the last) or batch (speculative) is planned again; when the time left then
//! is less than the larger of its last committed plan's work and the plan in hand's, the plan in hand is committed instead
//! (as the last round would commit it; conflicts are allowed in negotiation). Only for a net with a committed plan in the
//! attempt (work record > 0).
//!
//! The big-board switch test (negotiate_x, 丙6) counts a pass's kept nets with their recorded work, as if it had planned
//! them. The work records hold one attempt (attempt() clears them: an attempt starts with no S3 copper). STATs
//! (lk_stats, only with the switch, summed over the attempts):
//! - latekeep_kept: re-plans not started;
//! - latekeep_nets: distinct nets kept at least once;
//! - latekeep_groups: over the kept events, the net's pin groups on the plane in the copper it kept (pt_group_kinds 0-2:
//!   through fixed copper, by a plane-site via, by tracks; the diag's `conn`);
//! - latekeep_groups_s3: the same without the groups on the plane through their fixed copper (kinds 1-2: what a cut
//!   re-plan can lose);
//! - latekeep_defer_committed: plans in hand committed instead of planned again (丙1);
//! - latekeep_calls: per event `NAME:k|c:work_s:left_s` (k kept, c committed; at most LK_CALLS, in order), and
//!   latekeep_ratio_min, the smallest work / left over the events with time left (丙9: clear calls or marginal ones);
//! - latekeep_net_<k>: `NAME:kept,groups,groups_s3` per kept net, the most groups first (at most LK_NET_LINES).
use super::*;

/// at most this many latekeep_net_<k> lines / latekeep_calls entries
const LK_NET_LINES: usize = 8;
const LK_CALLS: usize = 32;

/// PCBR_S3_LATEKEEP state of S3 (Default: off, empty).
#[derive(Default)]
pub(super) struct LateKeep {
    /// the switch (with PCBR_S3_PLANETGT)
    pub on: bool,
    /// per net: the work-clock seconds (scaled, excess included) of its last committed plan in this attempt (0: none
    /// yet), and the net's via permission when it was planned
    pub work: Vec<f64>,
    pub vias: Vec<bool>,
    /// re-plans not started (STAT latekeep_kept), plans committed instead of planned again (latekeep_defer_committed)
    pub kept: u64,
    pub committed: u64,
    /// per net: kept events, and over them the groups on the plane in the kept copper (all / by S3 copper)
    pub per_net: Vec<(u64, u64, u64)>,
    /// the recorded work of the nets the current pass kept (negotiate_x takes it for the switch test)
    pub pass_work: f64,
    /// latekeep_calls entries (at most LK_CALLS: net, kind, work, time left) and the smallest work / left
    pub calls: Vec<(usize, char, f64, f64)>,
    pub ratio_min: Option<f64>,
}

impl S3 {
    /// run_xzp after PLANETGT's set-up, the switch on: a record per net.
    pub(super) fn lk_setup(&mut self) {
        let nn = self.nets.len();
        self.lk = LateKeep { on: true, work: vec![0.0; nn], vias: vec![false; nn], per_net: vec![(0, 0, 0); nn], ..LateKeep::default() };
    }

    /// The start of an attempt: no net has copper yet, no plan's work counts.
    pub(super) fn lk_reset(&mut self) {
        self.lk.work.iter_mut().for_each(|w| *w = 0.0);
        self.lk.pass_work = 0.0;
    }

    /// The work-clock seconds a plan took: its own work plus its excess clock, scaled (丙3; the excess is slightly high
    /// while the grace lasts, the safe side for keeping).
    fn lk_plan_work(&self, work: f64, xs: f64) -> f64 {
        (work + xs) * self.wscale
    }

    /// commit_plan of net ni, the switch on: the plan's work (`work`, `xs`: NetRt's, before scaling) and the via
    /// permission it was planned with (plane-mode nets only; a plain overwrite, 丙2).
    pub(super) fn lk_work(&mut self, ni: usize, work: f64, xs: f64) {
        if !self.pt_mode(ni) || ni >= self.lk.work.len() {
            return;
        }
        self.lk.work[ni] = self.lk_plan_work(work, xs);
        self.lk.vias[ni] = self.nets[ni].vias;
    }

    /// The negotiation test (in negotiate(), not strict, plane-mode net ni): false with the switch off.
    fn lk_neg(&self, ni: usize, strict: bool) -> bool {
        self.lk.on && self.in_negotiate && !strict && self.pt_mode(ni)
    }

    /// A negotiation pass does not rip and re-plan plane-mode net ni, which has copper, because the work-clock time left
    /// before the deadline is less than the work of its last committed plan, planned under the via permission it has now
    /// (the switch on; false otherwise, and in strict mode, repair and the fix: they run outside negotiate()).
    pub(super) fn lk_late(&self, ni: usize, strict: bool) -> bool {
        self.lk_neg(ni, strict) && !self.rts[ni].pieces.is_empty() && self.lk.vias[ni] == self.nets[ni].vias && self.lk.work[ni] > self.deadline - self.elapsed()
    }

    /// lk_late held for net ni: the pass leaves it as it is; counted, with the groups its copper keeps on the plane.
    pub(super) fn lk_keep(&mut self, ni: usize) {
        let k = self.pt_group_kinds(ni);
        let on = k.iter().filter(|&&x| x != 3).count() as u64;
        let by_s3 = k.iter().filter(|&&x| x == 1 || x == 2).count() as u64;
        let w = self.lk.work[ni];
        self.lk.kept += 1;
        self.lk.pass_work += w;
        let e = &mut self.lk.per_net[ni];
        e.0 += 1;
        e.1 += on;
        e.2 += by_s3;
        self.lk_call(ni, 'k', w);
    }

    /// 丙1: plane-mode net ni (ripped for this pass) has a plan in hand that hits copper committed earlier in its round or
    /// batch. True (and counted) when the time left is less than the larger of its last committed plan's work and the plan
    /// in hand's: the caller commits the plan in hand instead of planning the net again. False with the switch off, in
    /// strict mode, outside negotiation and for a net with no committed plan in the attempt.
    pub(super) fn lk_commit_late(&mut self, ni: usize, strict: bool, plan: &NetRt) -> bool {
        if !self.lk_neg(ni, strict) || self.lk.work[ni] <= 0.0 {
            return false;
        }
        let w = self.lk.work[ni].max(self.lk_plan_work(plan.work, plan.xs));
        if w <= self.deadline - self.elapsed() {
            return false;
        }
        self.lk.committed += 1;
        self.lk_call(ni, 'c', w);
        true
    }

    /// One latekeep_calls entry: net, kind, the work it compared, the time left.
    fn lk_call(&mut self, ni: usize, kind: char, w: f64) {
        let left = self.deadline - self.elapsed();
        if left > 0.0 {
            let r = w / left;
            self.lk.ratio_min = Some(self.lk.ratio_min.map_or(r, |m| m.min(r)));
        }
        if self.lk.calls.len() < LK_CALLS {
            self.lk.calls.push((ni, kind, w, left));
        }
    }

    /// STATs of the switch, written only when it is on (one token per value).
    pub(super) fn lk_stats(&self, chk: &Checker, r: &mut Routes) {
        let b = &chk.board;
        let name = |ni: usize| encode_str(&b.nets[self.nets[ni].net as usize].name);
        let pn = &self.lk.per_net;
        let mut nets: Vec<usize> = (0..pn.len()).filter(|&ni| pn[ni].0 > 0).collect();
        r.stat("latekeep_kept", self.lk.kept);
        r.stat("latekeep_nets", nets.len());
        r.stat("latekeep_groups", nets.iter().map(|&ni| pn[ni].1).sum::<u64>());
        r.stat("latekeep_groups_s3", nets.iter().map(|&ni| pn[ni].2).sum::<u64>());
        r.stat("latekeep_defer_committed", self.lk.committed);
        let calls: Vec<String> = self.lk.calls.iter().map(|&(ni, k, w, left)| format!("{}:{}:{:.3}:{:.3}", name(ni), k, w, left)).collect();
        r.stat("latekeep_calls", if calls.is_empty() { "-".to_string() } else { calls.join(",") });
        r.stat("latekeep_ratio_min", self.lk.ratio_min.map_or("-".to_string(), |m| format!("{:.3}", m)));
        nets.sort_by_key(|&ni| (std::cmp::Reverse(pn[ni].1), ni));
        for (i, &ni) in nets.iter().take(LK_NET_LINES).enumerate() {
            let (k, g, s) = pn[ni];
            r.stat(&format!("latekeep_net_{}", i), format!("{}:{},{},{}", name(ni), k, g, s));
        }
    }
}
