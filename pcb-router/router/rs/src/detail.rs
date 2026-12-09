//! S3 detailed routing (ARCH 搂1.5): negotiated rip-up and reroute over all nets on the octilinear
//! lattice (PathFinder present/history costs), then strict mode (conflicts forbidden) and a
//! rip-up repair loop for nets left open. Exact legality: static moves through the checker's
//! `segment_static_ok` / `via_static_ok` (cached per net), routed copper through the bucket index with
//! the checker's clearance formula, and every committed item re-checked with `legal_segment` / `legal_via`.
//! Owner: C.
use crate::astar::{Astar, Endpoint, Found, GuideView, Oracle, Spec};
use crate::global::GNetIn;
use crate::board::*;
use crate::check::{Checker, Conflict};
use crate::geom::dist::{core_cmp, Core};
use crate::geom::poly::convex_contains;
use crate::geom::{shape_ge, BBox, Pt, Shape};
use crate::index::{ItemId, RoutedGeom};
use crate::lattice::{Lattice, MoveCache, NodeBits, ViaCache};
use crate::routes::{Routes, Track, Via};
use crate::StageOpts;
use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicBool, AtomicU8, AtomicUsize};
use std::sync::Mutex;
use std::time::Instant;

mod latekeep;
mod pt;
use pt::PtCfg;
mod ef;
use ef::{EfCfg, EfMode, EfOut, EfPlan, EfStats};

/// Two-segment octilinear path p -> q; `diag_first` chooses which leg comes first.
pub fn dogleg(p: Pt, q: Pt, diag_first: bool) -> Vec<(Pt, Pt)> {
    let dx = q.x - p.x;
    let dy = q.y - p.y;
    let d = dx.abs().min(dy.abs());
    let diag = Pt::new(d * dx.signum(), d * dy.signum());
    let mid = if diag_first { Pt::new(p.x + diag.x, p.y + diag.y) } else { Pt::new(q.x - diag.x, q.y - diag.y) };
    let mut v = Vec::new();
    if mid != p {
        v.push((p, mid));
    }
    if mid != q {
        v.push((mid, q));
    }
    v
}

/// PCBR_S3_BATCHKEEP's tests (rs\src\detail\batchkeep_tests.rs)
#[cfg(test)]
mod batchkeep_tests;
/// PCBR_S3_BATCHKEEP: indices of the counters S3::bk (STAT batchkeep_<name>_z / _other)
const BK_CUT: usize = 0;
const BK_TRIED: usize = 1;
const BK_NETS: usize = 2;
const BK_CONNS: usize = 3;
const BK_PIECES: usize = 4;
const BK_DROPPED: usize = 5;
const BK_NAMES: [&str; 6] = ["cut", "tried", "nets", "connections", "pieces", "dropped"];
/// PCBR_S3_BATCHKEEP: the output's read-out of the restored nets (S3::bk_stats; STAT batchkeep_final_<name>_z / _other)
const BK_FINAL: [&str; 6] = ["kept", "replaced", "lost_strict", "lost_repair", "lost_other", "lost_connections"];

/// PCBR_S3_BATCHKEEP: a net bk_keep_time restored in the current attempt
#[derive(Clone, Debug)]
struct BkNet {
    ni: usize,
    /// 1 for net kind Z, else 0
    z: usize,
    /// the restored copper (bk_key)
    key: Vec<[i64; 7]>,
    /// its open connections right after the restore
    open: usize,
    /// the stage of the net's last rip since (S3::bk_stage at the rip; 0 none)
    last: u8,
}

/// PCBR_S3_BATCHKEEP: a net's copper as a sorted list (the same copper gives the same key, in any piece order)
fn bk_key(pieces: &[Piece]) -> Vec<[i64; 7]> {
    let mut k: Vec<[i64; 7]> = pieces
        .iter()
        .map(|pc| match pc {
            Piece::Seg { layer, a, b, prof, .. } => [0, *layer as i64, a.x, a.y, b.x, b.y, *prof as i64],
            Piece::Via { p, span, .. } => [1, *span as i64, p.x, p.y, 0, 0, 0],
        })
        .collect();
    k.sort_unstable();
    k
}

const NO_OWNER: u32 = u32::MAX;
/// owner value of items of a net that the recursive rip-up has fixed for now (hard for everyone)
const LOCKED: u32 = u32::MAX - 1;
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
/// Replica counters (seg_routed calls, candidates, exact tests; via_routed calls, candidates), per
/// worker (WStats::segr): global atomics were one cache line shared by every thread on every move
/// evaluation, and thread_local! on windows-gnu is a small heap box per thread
/// segr_calls, segr_cand, segr_exact, via_calls, via_cand, chk_seg_calls, chk_via_calls, checker excess units
type SegCnt = [u64; 8];
// wall-clock phase timers of S3 (thread scaling, STAT seconds_ph_*)
/// parallel planning regions: wall time / worker-seconds available (wall x threads) / worker-seconds busy
const PH_PAR_WALL: usize = 0;
const PH_PAR_SLOTS: usize = 1;
const PH_PAR_BUSY: usize = 2;
/// planning on the calling thread (sequential path, one-net batches, replans in commit order)
const PH_SEQ_PLAN: usize = 3;
/// rip, plan_hits and commit (serial)
const PH_COMMIT: usize = 4;
/// conflict scans over all nets (history, conflicting nets)
const PH_SCAN: usize = 5;
/// S2 global plan
const PH_S2: usize = 6;
const PH_N: usize = 7;
const PH_NAMES: [&str; PH_N] = ["par_wall", "par_slots", "par_busy", "seq_plan", "commit", "scan", "s2"];

const TREE_TAG: u32 = u32::MAX;
/// pins reachable from the pad edge by an access stub of at most this many pitches
const ACCESS_REACH: i64 = 3;
/// a track end must lie this far inside the pad copper to count as connected
const INSIDE_MARGIN: i64 = 1_000;
const CHUNK: usize = 8;
const PRES0: f32 = 0.5;
const PRES_MUL: f32 = 1.5;
/// large boards (batched negotiation): fewer, dearer iterations
const PRES_MUL_LARGE: f32 = 2.0;
const PRES_MAX: f32 = 5_000.0;
const HIST_INC: f32 = 0.3;
const PLANAR_ITERS: usize = 30;
/// nets per parallel negotiation batch (fixed, so results do not depend on the thread count)
const BATCH: usize = 16;
/// boards with more pads than this negotiate in batches (ARCH 搂1.5)
const BATCH_MIN_PADS: usize = 300;
/// clear raster: a static item whose inflated box spans more lattice cells than this blocks only the
/// nodes within reach of its copper (not the whole box)
const CLEAR_BOX_CELLS: i64 = 4096;
/// auto boards switch to M2 when fewer than this many iterations of the last pass's length fit before
/// the negotiation deadline (tested after iteration 1), or when the first pass takes more than
/// SWITCH_INIT of the negotiation time
const SWITCH_ITERS: f64 = 12.0;
const SWITCH_INIT: f64 = 0.25;
/// during the first pass: switch at once when the pass, projected by the half-perimeter routed so far
/// (trusted after SWITCH_MIN_S), would take more than SWITCH_PROJ of the negotiation time
const SWITCH_MIN_S: f64 = 3.0;
/// time limits above this (s) are the multilayer ones: the restart portfolio may use their whole share
const LONG_LIMIT_S: f64 = 120.0;
const SWITCH_PROJ: f64 = 0.5;
/// ... and at least this many conflicts are left after iteration 1 (PW-M: 0672 271 / 0675 300 converge
/// on the sequential path, 0673 1636 / 0671 2670 do not)
const SWITCH_CF: usize = 1000;

// Work clock. S3's time limit is counted in deterministic work (virtual seconds: search pops, move
// evaluations, exact routed checks, via candidates; parallel batches count their makespan on the
// configured thread count), so that the same build gives the same routes twice whatever the machine
// load. Wall time is only a hard backstop (STAT backstop = 1 when it ended the run).
// Weights: least squares (relative error) of process CPU seconds on PW-M 36 (bin66, 4 threads, other
// sessions loading the machine): per board CPU / predicted 0.88-1.27, then x 1.2 headroom for wall time
// lost to load. Heuristic box evaluations are the dearest item on boards whose nets have many pin groups
// (0672: 1700 per pop).
const W_POP: f64 = 5.4e-7;
const W_EVAL: f64 = 1.76e-7;
const W_EXACT: f64 = 1.73e-7;
const W_VIAC: f64 = 3.77e-7;
/// (0.6 x its fitted CPU cost: the full cost cut 0640 / 0657 / 0533 to fewer iterations on PW-M, while
/// at this weight PW-M ran at wall / work <= 1.35 with no backstop)
const W_HB: f64 = 2.7e-9;
/// boards with custom pair rules (CRULE): every routed check is the checker's own legal_segment / legal_via
/// (H32, PCBR_PROF: 1.94 / 3.53 us per call, x 1.2; without them H32 hit the backstop at 120 s of work)
const W_CSEG: f64 = 2.3e-6;
const W_CVIA: f64 = 4.2e-6;
/// parallel batches: makespan on the configured threads / PAR_EFF (threads share a loaded machine)
const PAR_EFF: f64 = 0.85;
/// one routed item of a conflict scan
const W_SCAN: f64 = 2.0e-6;
/// the wall-time backstop, as a multiple of the stage limit (PCBR_BACKSTOP=x overrides, x >= 1). A failure detector, not
/// a time limit: a run it ends (STAT backstop 1, also set when S2 stops on its wall budget) is a failed row
/// (design\REVIEW_BACKSTOP.md step 2). 4.0 = S5's WALL_BACKSTOP (opt/topo.rs); wall / work reached 2.7 on the loaded PC,
/// and the box costs about 2.2x the PC per operation on the checker path (H37). It was 1.25 (7034e77).
const WALL_BACKSTOP: f64 = 4.0;
// ---- counted excess on the checker path (design\REVIEW_BACKSTOP.md step 3; PCBR_CHKUNITS=1, default 0). On a board
// with custom pair rules (nbits != 0) every legal_segment / legal_via of a search and every static fill of the verdict
// caches reads the checker's unit counter (check.rs chk_units: one unit = one query candidate, or UNIT_VERTS = 16
// polygon vertices in a shape test). Units beyond the call's allowance go on a second clock, xt; elapsed() adds the
// part of xt above EXCESS_GRACE x limit. W_CSEG / W_CVIA keep paying for the allowance.
/// seconds per checker unit: 25 us per shape_ge against about 6000 vertices (H37) = 4.17 ns per vertex, x 16, x 1.2
const W_U: f64 = 8.0e-8;
/// units a segment check uses at no charge: 2.2 x what W_CSEG pays for (2.3 us / W_U = 29)
const U_FREE_SEG: u64 = 64;
/// units a via check uses at no charge: 2.4 x what W_CVIA pays for (4.2 us / W_U = 52)
const U_FREE_VIA: u64 = 128;
/// excess up to this share of the limit is not charged (the old backstop multiple minus 1, 7034e77)
const EXCESS_GRACE: f64 = 0.25;

/// The planning thread's checker unit counter while the excess clock is on (None: off). plan_net takes the cell once
/// (check::with_units) and hands it down: a thread_local read per call is an emutls call on windows-gnu, and two per
/// checker call made H13's S3 21 % slower.
#[derive(Clone, Copy)]
struct Uc<'a>(Option<&'a std::cell::Cell<u64>>);

impl Uc<'_> {
    #[inline]
    fn t0(self) -> Option<u64> {
        self.0.map(|c| c.get())
    }
    /// Units since `u0` beyond the allowance `free` (0 while off).
    #[inline]
    fn excess(self, u0: Option<u64>, free: u64) -> u64 {
        match (self.0, u0) {
            (Some(c), Some(u0)) => (c.get() - u0).saturating_sub(free),
            _ => 0,
        }
    }
}
// ---- interim, leak-free baseline (coordinator 11-14). These are fixed, board-independent values. There is
// no new mechanism, so the before -> after measures the leak and nothing else. The real replacements come from
// the merged Fable direction.
//   - via price: LAMBDA_FREE_MM for every board, with no 10 mm fallback. The median of WL_h / V_h is 53 mm,
//     and 51 % of boards already ran at the old 50 mm clamp. This is the same value as S5's opt::LAMBDA_FREE_NM.
//   - M2 price adaptation: off (the price stays LAMBDA_FREE_MM).
//   - restarts: scored by our own result (open nets, then our own violations, which are 0 after strict mode,
//     then WL + LAMBDA_FREE_MM * vias). They stop when their budget is spent, or when the best result is
//     complete and a restart does not improve it. While the result is open they go on as before.
/// λ_v (mm of track per via), interim, leak-free baseline
const LAMBDA_FREE_MM: f64 = 50.0;

/// Pops cap of one S3 search (the value of every search before PCBR_S3_FAILCAP).
const FAIL_CAP: usize = 3_000_000;
/// PCBR_S3_WALL=1 (G_SYNTH_20261120 row 2, G_DIRECTION_B 3.2 with G_CROSS_A_on_B 2.4): pops cap of a pin group's flood
/// at set-up / after its net's first `blocked` plan
const WALL_CAP0: usize = 400;
const WALL_CAP1: usize = 20_000;
/// fixed items within this distance of a dead group's first pad centre are counted (its `wall_<i>` line: nf, nz)
const WALL_NEAR: i64 = 600_000;
/// at most this many `wall_<i>` STAT lines
const WALL_LOG_MAX: usize = 400;
/// WALL_LOG_MAX, or no cap with PCBR_S3_WALLONLY set (the measurement run and S1p's WALLAWARE read every dead group)
fn wall_log_max() -> usize {
    static M: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
    *M.get_or_init(|| if std::env::var_os("PCBR_S3_WALLONLY").is_some() { usize::MAX } else { WALL_LOG_MAX })
}
/// a flood's verdict: it reached another pin group / it stopped at its cap / it ran empty (the group is dead)
const WALL_REACH: u8 = 0;
const WALL_CAPPED: u8 = 1;
const WALL_DEAD: u8 = 2;
/// PCBR_S3_SFSWEEP=1 (UNTIL part C; design\H_STRICTFAIL_DESIGN_20261121.md B2, level 1): pops cap of a sweep search,
/// the sweep's share of the time from its start to the repair deadline, retry passes at most
const SFS_CAP: usize = 200_000;
const SFS_SHARE: f64 = 0.5;
const SFS_PASSES: usize = 3;
/// sfs_st indices (STATs sfsweep_*, summed over the attempts of the process)
const SF_CALLS: usize = 0;
const SF_NO_TIME: usize = 1;
const SF_TRIED: usize = 2;
const SF_COMPLETED: usize = 3;
const SF_IMPROVED: usize = 4;
const SF_CONN: usize = 5;
const SF_SKIPPED: usize = 6;
const SF_LIST: usize = 7;
const SF_NETS: usize = 8;
const SF_OC0: usize = 9;
const SF_OC1: usize = 10;
const SF_N: usize = 11;

/// Pops cap of a search: FAIL_CAP, or `PCBR_S3_FAILCAP` (`env`) for a non-strict search of a net whose board kind is
/// not Z (A 2.4.1 / 2.4.3: zone nets and strict searches always keep FAIL_CAP).
fn fail_cap_of(env: Option<usize>, strict: bool, kind: char) -> usize {
    match env {
        Some(c) if !strict && kind != 'Z' => c,
        _ => FAIL_CAP,
    }
}

/// PCBR_S3_TIGHTQ=1 (default off): the routed-copper queries of the searches (seg_routed_x, via_routed) skip the bucket
/// entries whose own rule cannot bring them within reach (RoutedIndex::query_overlap_nets_tight); the candidates left
/// are a subsequence of the default query's, in its order, so every verdict is the same; fewer `via_cand` units go on
/// the work clock
fn tightq() -> bool {
    tightq_level() >= 1
}

/// PCBR_S3_TIGHTQ=2 (experiment, not exact): as 1 on the checker path; the fast path's routed queries use query_tight2
/// in an index rebuilt with small buckets (run_xzpse), candidates sorted by id (the first hard hit in id order)
fn tightq2() -> bool {
    tightq_level() >= 2
}

fn tightq_level() -> u8 {
    static T: std::sync::OnceLock<u8> = std::sync::OnceLock::new();
    *T.get_or_init(|| match std::env::var("PCBR_S3_TIGHTQ").map(|v| v.trim().to_string()).as_deref() {
        Ok("1") => 1,
        Ok("2") => 2,
        _ => 0,
    })
}

/// `PCBR_S3_FAILCAP=<pops>` (> 0), else None (every search keeps FAIL_CAP).
fn fail_cap_env() -> Option<usize> {
    std::env::var("PCBR_S3_FAILCAP").ok().and_then(|s| s.trim().parse::<usize>().ok()).filter(|&c| c > 0)
}

/// LAMBDA_FREE_MM, or `PCBR_LAMBDA_FREE_MM=<mm>` (> 0) for the price arms of MERGED 2.6 / P3. The override reaches
/// every use of the price in S3, because all of them derive from `lambda_mm`: the search price (`via_cost`),
/// S2's price (global_plan), the via pass's keep rule (via_pass) and the restart score (score). `PCBR_LAM0` scales
/// only the search price, so it gives a mixed arm. Default: no override, inert.
fn lambda_free_mm() -> f64 {
    std::env::var("PCBR_LAMBDA_FREE_MM").ok().and_then(|s| s.trim().parse::<f64>().ok()).filter(|&x| x > 0.0).unwrap_or(LAMBDA_FREE_MM)
}

/// PCBR_HUMAN_REF=1 restores the old reads of the human board's numbers, for measurement only (the same switch
/// as S0 / A, S5 / D and pairs / B). Those reads are RULE human_vias / human_wl: λ_v = WL_h / V_h, the M2
/// λ adaptation toward the human's via / WL margins, and the restart portfolio's criterion-3 caps (its score
/// and its stop). Default: S3 reads nothing of the human's.
fn human_ref() -> bool {
    std::env::var("PCBR_HUMAN_REF").map(|s| s.trim() == "1").unwrap_or(false)
}
/// PCBR_WORKSCALE scales the work clock (calibration; > 1 = less work per limit second)
fn work_scale() -> f64 {
    std::env::var("PCBR_WORKSCALE").ok().and_then(|s| s.parse().ok()).unwrap_or(1.0)
}

/// Virtual seconds of a worker's counters so far. The last two terms (PCBR_S3_EARLYFAIL's flood nodes, charged like pops,
/// and the probes' extra charge, detail\ef.rs EF_CHARGE_K) are 0 with the switch off, and adding 0.0 last leaves the sum
/// as it was.
fn work_s(st: &WStats) -> f64 {
    st.pops as f64 * W_POP + st.move_evals as f64 * W_EVAL + st.segr[2] as f64 * W_EXACT + st.segr[4] as f64 * W_VIAC + st.ast[1] as f64 * W_HB + st.segr[5] as f64 * W_CSEG + st.segr[6] as f64 * W_CVIA + st.ef_nodes as f64 * W_POP + st.ef_extra_ps as f64 * 1e-12
}

/// Makespan of plans with these work amounts on `nt` threads, handed out in order to the first free
/// thread (as plan_batch does).
fn makespan(work: &[f64], nt: usize) -> f64 {
    let nt = nt.clamp(1, work.len().max(1));
    if nt == 1 {
        return work.iter().sum();
    }
    let mut free = vec![0.0f64; nt];
    for &t in work {
        let k = (0..nt).min_by(|&i, &j| free[i].total_cmp(&free[j])).unwrap();
        free[k] += t;
    }
    (free.iter().cloned().fold(0.0, f64::max) / PAR_EFF).min(work.iter().sum())
}

/// An empty plane: routing space for the plane nets from the start and for every net once S2 opens it (LAYERS_MERGED.md
/// 1.4 class E; SIGNOFF_LB.md round 6, D2). With the merged layer records (LCLASS, PCBR_ROLES=merged) it is a layer of
/// class E. Without them (interim roles) it is a role-P layer with no zone, as before. The two lists differ only on a
/// zone-less plane that step 1a closes (class K); no board of PW-M or HT-35 has one.
fn empty_plane(b: &Board, l: usize) -> bool {
    match b.layer_roles.get(l) {
        Some(r) => r.class == LayerClass::E,
        None => b.layers[l].role == 'P' && !b.zones.iter().any(|z| z.layers & layer_bit(l as LayerId) != 0),
    }
}

#[inline]
fn ceil_half(d: i64) -> i64 {
    (d + 1) / 2
}

/// Disc of radius m at q lies inside shape s (q is safely inside the copper).
fn inside(q: Pt, s: &Shape, m: i64) -> bool {
    let r = s.radius();
    if r >= m {
        // dist(q, core) <= r - m
        return !core_cmp(&Core::Point(q), &s.core(), r - m, true);
    }
    let need = m - r;
    match s {
        Shape::Poly { pts, .. } => {
            if !convex_contains(pts, q) {
                return false;
            }
            let n = pts.len();
            (0..n).all(|i| core_cmp(&Core::Point(q), &Core::Seg(pts[i], pts[(i + 1) % n]), need, false))
        }
        Shape::General { poly, .. } => poly.contains(q) && poly.edges().all(|(a, b)| core_cmp(&Core::Point(q), &Core::Seg(a, b), need, false)),
        _ => false,
    }
}

#[derive(Clone, Copy, Debug)]
struct Geo {
    /// half width
    r: i64,
    /// own copper clearance (max over the class's rows on the layer: conservative)
    own: i64,
    hclr: i64,
}

#[derive(Clone, Debug)]
struct Access {
    node: u32,
    /// pitch units
    cost: f32,
    /// stub from the pad point to the node (empty when the node lies inside the pad)
    segs: Vec<(Pt, Pt)>,
    prof: ProfId,
}

#[derive(Clone, Debug)]
struct Group {
    pads: Vec<PadId>,
    acc: Vec<Access>,
    bx: (i64, i64, i64, i64),
    /// PCBR_NECK_FIXED=2 only (empty otherwise): (index into acc, the node's neck stub) beside a
    /// default-profile stub, tried by group_endpoints when that stub hits fixed copper. Endpoint tags
    /// number them after acc (`access`)
    alt: Vec<(usize, Access)>,
    /// PCBR_S3_WALL: a flood from the group ran empty (walled in for the run). Its access lists are moved to
    /// acc_dead / alt_dead, so every `acc.is_empty()` test skips it
    dead: bool,
    acc_dead: Vec<Access>,
    alt_dead: Vec<(usize, Access)>,
    /// PCBR_S3_WALL: a flood from the group reached another pin group (it is never flooded again)
    reach: bool,
}

impl Group {
    /// The access an endpoint tag's low half names: acc, then alt.
    fn access(&self, i: usize) -> &Access {
        if i < self.acc.len() {
            &self.acc[i]
        } else {
            &self.alt[i - self.acc.len()].1
        }
    }
    /// Every access stub of the group (acc, then alt): what the copper of a pin group may end in.
    fn all_access(&self) -> impl Iterator<Item = &Access> {
        self.acc.iter().chain(self.alt.iter().map(|x| &x.1))
    }
}

#[derive(Clone, Debug)]
struct NetInfo {
    net: NetId,
    cls: ClassId,
    groups: Vec<Group>,
    prof: Vec<Option<ProfId>>,
    neck: Vec<Option<ProfId>>,
    geo: Vec<Option<Geo>>,
    geo_neck: Vec<Option<Geo>>,
    /// vias allowed for this net (vcap != 0, a via rule, >= 2 signal layers)
    vias_ok: bool,
    /// vias currently enabled (planar-first negotiation)
    vias: bool,
    hp: i64,
    bbox: BBox,
    /// layers this net may route on (a via may land on), ascending
    vlayers: Vec<LayerId>,
    /// plane net (many pins, boards with zone-less plane layers): plane layers at factor 1, cheaper vias
    plane: bool,
    /// PCBR_LENCAP (item 11 step 5, ITEM11_B.md A1): the net's length ceiling for S3's lattice path, in pitches
    /// (group ceiling minus the net's fixed copper); None = no ceiling
    len_cap: Option<f32>,
}

impl NetInfo {
    /// Profiles (default and neck-down) of the net on layer l.
    fn open_layer(&mut self, b: &Board, l: LayerId) {
        let (net, cls) = (self.net, self.cls);
        if let Some(p) = b.default_profile(net, l) {
            self.prof[l as usize] = Some(p);
            self.geo[l as usize] = Some(geo_for(b, cls, l, p));
            if !self.vlayers.contains(&l) {
                self.vlayers.push(l);
                self.vlayers.sort_unstable();
            }
        }
        for &i in &b.track_rules_of[cls as usize] {
            let r = &b.track_rules[i];
            if r.layers & layer_bit(l) != 0 && r.pid_neck >= 0 && Some(r.pid_neck as ProfId) != self.prof[l as usize] {
                self.neck[l as usize] = Some(r.pid_neck as ProfId);
                self.geo_neck[l as usize] = Some(geo_for(b, cls, l, r.pid_neck as ProfId));
                if !self.vlayers.contains(&l) {
                    self.vlayers.push(l);
                    self.vlayers.sort_unstable();
                }
            }
        }
    }
}

#[derive(Clone, Debug)]
enum Piece {
    Seg { layer: LayerId, a: Pt, b: Pt, prof: ProfId, nodes: Vec<u32> },
    Via { p: Pt, span: SpanId, nodes: Vec<u32> },
}

impl Piece {
    fn nodes(&self) -> &[u32] {
        match self {
            Piece::Seg { nodes, .. } | Piece::Via { nodes, .. } => nodes,
        }
    }
}

#[derive(Clone, Debug, Default)]
struct NetRt {
    pieces: Vec<Piece>,
    items: Vec<ItemId>,
    keep: Vec<(LayerId, Pt)>,
    complete: bool,
    reason: &'static str,
    /// work clock seconds the plan took (plan_net)
    work: f64,
    /// excess-clock seconds of the plan's own checker calls (plan_net; 0 with the excess clock off)
    xs: f64,
    /// PCBR_LENCAP: the plan came from the search repeated without the net's ceiling (LENCAPX)
    released: bool,
    /// PCBR_S3_PLANETGT: the plane-site vias of the copper (position, span); always empty with the switch off
    pt_vias: Vec<(Pt, SpanId)>,
    /// PCBR_DRCFIX with PCBR_S3_PLANETGT, plane-mode nets only: the layer changes the copper makes through a fixed via
    /// of the net (position, span, the two nodes), where plan_path places no via piece; pt_comps joins them as that
    /// via piece would (P10). Empty otherwise
    fv_join: Vec<(Pt, SpanId, u32, u32)>,
}

#[derive(Default)]
struct NetCache {
    mc: MoveCache,
    mcn: MoveCache,
    vc: ViaCache,
}

/// Routed conflicts of a segment: the fast replica (`seg_routed`) where the board has no checker-type
/// custom pair rules, else the checker's own `legal_segment` (per-pair rule resolution is B's).
#[allow(clippy::too_many_arguments)]
fn seg_conf(chk: &Checker, owner: &[u32], buf: &mut Vec<ItemId>, cnt: &mut SegCnt, net: NetId, cls: ClassId, layer: LayerId, a: Pt, b: Pt, g: &Geo, prof: ProfId, uc: Uc) -> Option<u16> {
    seg_conf_x(chk, owner, buf, cnt, net, cls, layer, a, b, g, prof, uc).ok()
}

/// Why a routed check is hard: the first hard item found is fixed copper S3 did not create (`--pre` copper:
/// escapes, frozen members; owner NO_OWNER), or anything else (a locked net, the own net).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Hard {
    Fixed,
    Other,
}

#[inline]
fn hard_of(o: u32) -> Hard {
    if o == NO_OWNER { Hard::Fixed } else { Hard::Other }
}

/// seg_conf with the cause of a hard result (the same decisions).
#[allow(clippy::too_many_arguments)]
fn seg_conf_x(chk: &Checker, owner: &[u32], buf: &mut Vec<ItemId>, cnt: &mut SegCnt, net: NetId, cls: ClassId, layer: LayerId, a: Pt, b: Pt, g: &Geo, prof: ProfId, uc: Uc) -> Result<u16, Hard> {
    if chk.board.nbits == 0 {
        return seg_routed_x(chk, owner, buf, cnt, net, cls, layer, a, b, g);
    }
    cnt[5] += 1;
    let u0 = uc.t0();
    // PCBR_S3_TIGHTQ: only the routed part (count_routed_x reads only the Routed entries; same list, same order)
    let cs = if tightq() { chk.routed_segment(prof, layer, a, b, net) } else { chk.legal_segment(prof, layer, a, b, net) };
    cnt[7] += uc.excess(u0, U_FREE_SEG);
    count_routed_x(chk, owner, &cs, net)
}

/// Routed conflicts of an access stub, segment by segment (stops at the first hard one).
#[allow(clippy::too_many_arguments)]
fn stub_conf(chk: &Checker, owner: &[u32], buf: &mut Vec<ItemId>, cnt: &mut SegCnt, net: NetId, cls: ClassId, layer: LayerId, segs: &[(Pt, Pt)], g: &Geo, prof: ProfId, uc: Uc) -> Result<u16, Hard> {
    let mut n = 0u16;
    for &(a, b) in segs {
        n += seg_conf_x(chk, owner, buf, cnt, net, cls, layer, a, b, g, prof, uc)?;
    }
    Ok(n)
}

/// Distinct rippable nets among the Routed conflicts; None if any conflict is with copper we may not rip
/// (pre-routes, locked nets, own net).
fn count_routed(chk: &Checker, owner: &[u32], cs: &[Conflict], net: NetId) -> Option<u16> {
    count_routed_x(chk, owner, cs, net).ok()
}

fn count_routed_x(chk: &Checker, owner: &[u32], cs: &[Conflict], net: NetId) -> Result<u16, Hard> {
    let mut nets: Vec<NetId> = Vec::new();
    for c in cs {
        if let Conflict::Routed(id, _) = c {
            let o = owner.get(*id as usize).copied().unwrap_or(NO_OWNER);
            if o >= LOCKED {
                return Err(hard_of(o));
            }
            let n = chk.routed.get(*id).map(|it| it.net).unwrap_or(0);
            if n == net {
                return Err(Hard::Other);
            }
            if !nets.contains(&n) {
                nets.push(n);
            }
        }
    }
    Ok(nets.len() as u16)
}

/// Routed-copper conflicts of a segment, with the checker's clearance formula (check.rs seg_conflicts)./// None = conflict with copper we may not rip (pre-routes); else the number of distinct conflicting nets.
#[allow(clippy::too_many_arguments)]
fn seg_routed(chk: &Checker, owner: &[u32], buf: &mut Vec<ItemId>, cnt: &mut SegCnt, net: NetId, cls: ClassId, layer: LayerId, a: Pt, b: Pt, g: &Geo) -> Option<u16> {
    seg_routed_x(chk, owner, buf, cnt, net, cls, layer, a, b, g).ok()
}

/// seg_routed with the cause of a hard result.
#[allow(clippy::too_many_arguments)]
fn seg_routed_x(chk: &Checker, owner: &[u32], buf: &mut Vec<ItemId>, cnt: &mut SegCnt, net: NetId, cls: ClassId, layer: LayerId, a: Pt, b: Pt, g: &Geo) -> Result<u16, Hard> {
    let bd = &chk.board;
    let shape = Shape::Capsule { a, b, r: g.r };
    let sb = shape.bbox();
    let q = sb.inflate(bd.max_clr + 1);
    buf.clear();
    let mut loose = 0u64;
    if tightq2() {
        // PCBR_S3_TIGHTQ=2 (experiment): small buckets, only the cells within reach; id order (the first hard hit in id
        // order); the counters get the entries that met the reach box (not the default query's count)
        let own = g.own.max(g.hclr).max(chk.routed.pc_max());
        chk.routed.query_tight2(layer, &sb, own, |n| !same_net(net, n), buf, &mut loose);
        buf.sort_unstable();
    } else if tightq() {
        // PCBR_S3_TIGHTQ: only entries within max(the asker's rules, the entry's own) of the capsule (a subsequence of the
        // query below: every distance tested here is at most that); the counters keep the default query's count
        let own = g.own.max(g.hclr).max(chk.routed.pc_max());
        chk.routed.query_overlap_nets_tight(layer, &q, &sb, own, |n| !same_net(net, n), buf, &mut loose);
    } else {
        chk.routed.query_overlap_nets(layer, &q, |n| !same_net(net, n), buf);
        loose = buf.len() as u64;
    }
    cnt[0] += 1;
    cnt[1] += loose;
    if buf.is_empty() {
        return Ok(0);
    }
    let eps = bd.rules.eps;
    let pairs = !bd.pair_clr.is_empty();
    let mut nets = [0u32; 8];
    let mut nn = 0usize;
    let mut tested = [u32::MAX; 16];
    let mut nt = 0usize;
    for &id in buf.iter() {
        let Some(it) = chk.routed.get(id) else { continue };
        if same_net(net, it.net) {
            continue;
        }
        let pc = if pairs { bd.pair_clearance(cls, it.cls, layer) } else { 0 };
        let t = g.own.max(it.clr).max(pc) - eps;
        let th = g.hclr.max(it.hclr) - eps;
        // bbox prefilter (exact reject: boxes farther apart than the clearance cannot conflict)
        if !sb.inflate(t.max(th).max(0)).overlaps(&it.bbox()) {
            continue;
        }
        if tested[..nt].contains(&id) {
            continue;
        }
        if nt < 16 {
            tested[nt] = id;
            nt += 1;
        }
        cnt[2] += 1;
        let mut hit = !shape_ge(&shape, &it.shape(), t);
        if !hit {
            if let Some(d) = it.drill_shape() {
                hit = !shape_ge(&shape, &d, th);
            }
        }
        if hit {
            let o = owner.get(id as usize).copied().unwrap_or(NO_OWNER);
            if o >= LOCKED {
                return Err(hard_of(o));
            }
            if !nets[..nn].contains(&it.net) && nn < 8 {
                nets[nn] = it.net;
                nn += 1;
            }
        }
    }
    Ok(nn as u16)
}

/// Routed-copper conflicts of a via (check.rs via_conflicts, routed part). Own-net hole-to-hole = hard.
#[allow(clippy::too_many_arguments)]
fn via_routed(chk: &Checker, owner: &[u32], buf: &mut Vec<ItemId>, tmp: &mut Vec<ItemId>, cnt: &mut SegCnt, net: NetId, cls: ClassId, span: SpanId, p: Pt) -> Option<u16> {
    let bd = &chk.board;
    let rule = chk.via_rule(net, span, p)?;
    let (clr, hclr, h2h) = (rule.clr, rule.hclr, rule.h2h);
    let sp = &bd.spans[span as usize];
    let (vdia, vdrill) = chk.via_pad_r(net, span, p, rule);   // PCBR_S3_VIAMIN (off: the row's)
    let land = Shape::Circle { c: p, r: ceil_half(vdia) };
    let hole = Shape::Circle { c: p, r: ceil_half(vdrill) };
    let lb = land.bbox();
    let q = lb.inflate(bd.max_clr + 1);
    buf.clear();
    let _ = tmp;
    // box-filtered per layer; the planned net is ripped, so own-net items cannot be present and the
    // query may skip them; a via spanning several layers shows up once per layer
    let tq = tightq();
    let own = clr.max(hclr).max(h2h).max(chk.routed.pc_max());
    let mut loose = 0u64;
    let tq2 = tightq2();
    for l in sp.top..=sp.bot {
        if tq2 {
            // PCBR_S3_TIGHTQ=2 (experiment): as in seg_routed_x (sorted and deduplicated below)
            chk.routed.query_tight2(l, &lb, own, |n| !same_net(net, n), buf, &mut loose);
        } else if tq {
            // PCBR_S3_TIGHTQ: as in seg_routed_x; the hole lies inside the land, so the land's bbox covers both. via_cand
            // (on the work clock, W_VIAC) keeps the default query's count, so the work clock and every result stay as off
            chk.routed.query_overlap_nets_tight(l, &q, &lb, own, |n| !same_net(net, n), buf, &mut loose);
        } else {
            chk.routed.query_overlap_nets(l, &q, |n| !same_net(net, n), buf);
        }
    }
    if !tq {
        loose = buf.len() as u64;
    }
    cnt[3] += 1;
    cnt[4] += loose;
    if buf.is_empty() {
        return Some(0);
    }
    if sp.bot > sp.top {
        buf.sort_unstable();
        buf.dedup();
    }
    let eps = bd.rules.eps;
    let mut nets = [0u32; 8];
    let mut nn = 0usize;
    for &id in buf.iter() {
        let Some(it) = chk.routed.get(id) else { continue };
        let same = same_net(net, it.net);
        let hit = match it.geom {
            RoutedGeom::Seg { layer, .. } => {
                if same {
                    continue;
                }
                let t = clr.max(it.clr).max(bd.pair_clearance(cls, it.cls, layer)) - eps;
                !shape_ge(&land, &it.shape(), t) || !shape_ge(&hole, &it.shape(), hclr.max(it.hclr) - eps)
            }
            RoutedGeom::Via { p: op, top, bot, .. } => {
                let stacked = op == p && (bot == sp.top || top == sp.bot);
                let ohole = it.drill_shape().unwrap();
                if !stacked && !shape_ge(&hole, &ohole, h2h.max(it.h2h) - eps) {
                    if same {
                        return None;
                    }
                    true
                } else if same {
                    continue;
                } else {
                    let shared = top.max(sp.top) as LayerId;
                    let t = clr.max(it.clr).max(bd.pair_clearance(cls, it.cls, shared)) - eps;
                    !shape_ge(&land, &it.shape(), t) || !shape_ge(&hole, &it.shape(), hclr.max(it.hclr) - eps) || !shape_ge(&land, &ohole, hclr.max(it.hclr) - eps)
                }
            }
        };
        if hit {
            if owner.get(id as usize).copied().unwrap_or(NO_OWNER) >= LOCKED {
                return None;
            }
            if !nets[..nn].contains(&it.net) && nn < 8 {
                nets[nn] = it.net;
                nn += 1;
            }
        }
    }
    Some(nn as u16)
}

/// slot-1 marker of the near raster: statics of three or more nets within reach
const NEAR_MANY: u32 = u32::MAX;

/// Can net `net` have statics within reach of `node` (then its static results are its own)?
#[inline]
fn near_own(near: &[[u32; 2]], node: u32, net: NetId) -> bool {
    let e = near[node as usize];
    e[0] == net || e[1] == net || e[1] == NEAR_MANY
}

/// Per-search memo of move results (routed copper does not change during one search).
#[derive(Default)]
struct Memo {
    cur: u32,
    stamp: Vec<u32>,
    seg: Vec<[u16; 8]>,
    via: Vec<[u16; 4]>,
}

const M_UNK: u16 = 0xFFFF;
const M_HARD: u16 = 0xFFFE;
const M_NECK: u16 = 0x2000;

impl Memo {
    fn new(n: usize) -> Memo {
        Memo { cur: 0, stamp: vec![0; n], seg: vec![[M_UNK; 8]; n], via: vec![[M_UNK; 4]; n] }
    }
    fn next(&mut self) {
        self.cur = self.cur.wrapping_add(1);
        if self.cur == 0 {
            self.stamp.iter_mut().for_each(|s| *s = 0);
            self.cur = 1;
        }
    }
    #[inline]
    fn touch(&mut self, n: u32) {
        let i = n as usize;
        if self.stamp[i] != self.cur {
            self.stamp[i] = self.cur;
            self.seg[i] = [M_UNK; 8];
            self.via[i] = [M_UNK; 4];
        }
    }
}

/// Per-worker counters (summed into the STATs at the end).
#[derive(Clone, Copy, Debug, Default)]
struct WStats {
    searches: u64,
    fails_noaccess: u64,
    fail_searches: u64,
    fail_pops: u64,
    pops: u64,
    moves: u64,
    move_evals: u64,
    t_search: f64,
    clear_seg: u64,
    clear_via: u64,
    xtests: u64,
    xbad: u64,
    xn: u64,
    via_reuse: u64,
    /// static checker calls (per worker: a global atomic counter was a shared cache line)
    statics: u64,
    segr: SegCnt,
    /// PCBR_PROF: ns in static seg / static via / routed seg / routed via checks, static via calls
    prof: [u64; 5],
    /// A* heap pushes, heuristic box evaluations, sources + targets set up
    ast: [u64; 3],
    /// time spent planning nets (parallel batches: busy time of this worker)
    t_plan: f64,
    plans: u64,
    /// excess units of static fills into the shared verdict caches that this worker won (the thread that set the
    /// entry first; the winners' sum over a batch does not depend on the schedule)
    xu_sh: u64,
    /// PCBR_S3_FAILCAP: searches under that cap that failed at it
    cap_hits: u64,
    /// PCBR_S3_NEGFAIL: non-strict plans that stopped seeding forest trees at the budget
    negfail_stops: u64,
    /// PCBR_S3_STRICTFAIL: strict plans that stopped at the budget
    strictfail_stops: u64,
    /// PCBR_S3_PLANETGT: of fail_searches / fail_pops, those of the plane-mode plans (pt_plan); 0 with the switch off
    pt_fail_searches: u64,
    pt_fail_pops: u64,
    /// PCBR_S3_ZPOCKET: of the plane-mode plans' failed searches, those aiming at a group of a true pocket: count, pops,
    /// over the cap; then the same for a soft pocket (0 with the switch off)
    zp_fail: [u64; 6],
    /// PCBR_S3_EARLYFAIL: nodes of the probes' floods, on the work clock at W_POP (0 with the switch off; shadow puts the
    /// counters back after each probe)
    ef_nodes: u64,
    /// PCBR_S3_EARLYFAIL=1 / verify: the probes' charge above their counted work, (EF_CHARGE_K - 1) x it, in work-clock
    /// picoseconds (0 with the switch off and in shadow)
    ef_extra_ps: u64,
}

impl WStats {
    fn add(&mut self, o: &WStats) {
        self.statics += o.statics; for k in 0..8 { self.segr[k] += o.segr[k]; }
        self.xu_sh += o.xu_sh; for k in 0..5 { self.prof[k] += o.prof[k]; } for k in 0..3 { self.ast[k] += o.ast[k]; }
        self.t_plan += o.t_plan;
        self.plans += o.plans;
        self.searches += o.searches;
        self.fails_noaccess += o.fails_noaccess;
        self.fail_searches += o.fail_searches;
        self.fail_pops += o.fail_pops;
        self.pops += o.pops;
        self.moves += o.moves;
        self.move_evals += o.move_evals;
        self.t_search += o.t_search;
        self.clear_seg += o.clear_seg;
        self.clear_via += o.clear_via;
        self.xtests += o.xtests;
        self.xbad += o.xbad;
        self.via_reuse += o.via_reuse;
        self.cap_hits += o.cap_hits;
        self.negfail_stops += o.negfail_stops;
        self.strictfail_stops += o.strictfail_stops;
        self.pt_fail_searches += o.pt_fail_searches;
        self.pt_fail_pops += o.pt_fail_pops;
        for k in 0..6 {
            self.zp_fail[k] += o.zp_fail[k];
        }
        self.ef_nodes += o.ef_nodes;
        self.ef_extra_ps += o.ef_extra_ps;
    }
}

/// Search state owned by one thread (own cache lines: its counters are written on every pop).
#[repr(align(128))]
struct Worker {
    astar: Astar,
    memo: Option<Memo>,
    buf: Vec<ItemId>,
    tmp: Vec<ItemId>,
    st: WStats,
    /// work_s at the start of the current plan
    u0: f64,
    /// excess units (segr[7]) at the start of the current plan
    x0: u64,
    /// st.xu_sh already on the excess clock
    xu_c: u64,
    /// PCBR_LENCAP: this plan's searches run without the net's ceiling
    nocap: bool,
    /// PCBR_S3_ZPOCKET (review 甲-2): this worker's searches may take a via from a node a via reached (Spec::via_chain);
    /// set only by zp_label_x around its closures, false otherwise
    chain: bool,
    /// PCBR_S3_EARLYFAIL (detail\ef.rs): the current plan's closed pockets, the counters, the last hooked search's outcome
    /// (empty with the switch off)
    ef: EfPlan,
    efs: EfStats,
    ef_last: Option<EfOut>,
    /// PCBR_S3_EARLYFAIL=verify: the search running is ef_verify's rerun (its oracle fills no static verdict cache)
    ef_rerun: bool,
    /// PCBR_S3_PLANMEMO: the move memo lives for the current plan (set by plan_net around it), not for one search
    pm: bool,
}

/// PCBR_S3_PLANMEMO: a worker gets a plan memo only while its memo stays under this size (28 B per lattice node), and
/// the workers of one board under PM_TOTAL_MAX together; the others plan as before
const PM_WORKER_MAX: usize = 640 << 20;
const PM_TOTAL_MAX: usize = 2 << 30;

impl Worker {
    fn new(n: usize, dir_states: bool) -> Worker {
        Worker { astar: Astar::new(n, dir_states), memo: if dir_states { Some(Memo::new(n)) } else { None }, buf: Vec::new(), tmp: Vec::new(), st: WStats::default(), u0: 0.0, x0: 0, xu_c: 0, nocap: false, chain: false, ef: EfPlan::default(), efs: EfStats::default(), ef_last: None, ef_rerun: false, pm: false }
    }

    /// PCBR_S3_PLANMEMO: give the worker a move memo (it has one already with PCBR_DS=1) when `budget` (bytes left
    /// for plan memos on this board) allows; true when it has one now
    fn pm_alloc(&mut self, n: usize, budget: &mut usize) -> bool {
        if self.memo.is_some() {
            return true;
        }
        let need = n.saturating_mul(28);
        if need > PM_WORKER_MAX || need > *budget {
            return false;
        }
        *budget -= need;
        self.memo = Some(Memo::new(n));
        true
    }
}

/// Static-shortcut verdict per (profile, layer, axis/diagonal) or per (class, span): 0 not yet known,
/// 1 = a move (via) starting at a clear node is legal, 2 = not applicable (ask the checker).
const SC_UNK: u8 = 0;
const SC_OK: u8 = 1;
const SC_NO: u8 = 2;

struct Orc<'a> {
    chk: &'a Checker,
    lat: &'a Lattice,
    ni: &'a NetInfo,
    nc: &'a NetCache,
    owner: &'a [u32],
    span_of: &'a [Vec<Option<SpanId>>],
    via_layers: &'a [LayerId],
    memo: Option<&'a mut Memo>,
    near: &'a [[u32; 2]],
    clear: &'a NodeBits,
    clear_via: &'a NodeBits,
    sref: &'a [AtomicU8],
    vref: &'a [AtomicU8],
    shared: &'a [MoveCache],
    shared_via: &'a [ViaCache],
    /// vias already planned for this net (not committed yet): own-net hole-to-hole is hard
    own_vias: &'a [(Pt, SpanId, i64, i64)],
    /// PCBR_DRCFIX=1: the net's fixed vias (`S3::fvias`; empty without it)
    fvias: &'a [ItemId],
    buf: &'a mut Vec<ItemId>,
    tmp: &'a mut Vec<ItemId>,
    st: &'a mut WStats,
    xcheck: u64,
    /// last via evaluated: (xy, span, result)
    last_via: (u32, SpanId, Option<u16>),
    /// PCBR_NECK_FIXED=1: a default-profile move blocked by fixed copper tries the neck profile
    neck_fixed: bool,
    /// the checker unit counter of this thread (excess clock on) or None
    uc: Uc<'a>,
    /// the run-long static verdict caches (sref / vref, the far and the net's caches) take this oracle's verdicts.
    /// False only for PCBR_S3_EARLYFAIL's probe and verify rerun (detail\ef.rs): they read the caches and fill none,
    /// since a verdict at a free pad depends on routed copper and on the asking net (lattice.rs MoveCache)
    fill: bool,
    /// PCBR_S3_PLANMEMO: `memo` holds the verdicts of the plan's earlier searches (Worker::pm)
    pm: bool,
}

impl<'a> Oracle for Orc<'a> {
    fn seg(&mut self, from: u32, to: u32, k: usize) -> Option<(u32, u16)> {
        self.st.moves += 1;
        if let Some(memo) = self.memo.as_deref_mut() {
            memo.touch(from);
            let m = memo.seg[from as usize][k];
            if m != M_UNK {
                if m == M_HARD {
                    return None;
                }
                let l = self.lat.layer_of(from) as usize;
                let p = if m & M_NECK != 0 { self.ni.neck[l] } else { self.ni.prof[l] };
                return Some((p.unwrap(), m & 0x1FFF));
            }
        }
        self.st.move_evals += 1;
        let r = self.seg_eval(from, to, k);
        if let Some(memo) = self.memo.as_deref_mut() {
            let l = self.lat.layer_of(from) as usize;
            memo.seg[from as usize][k] = match r {
                None => M_HARD,
                Some((p, n)) => n.min(0x1FFF) | if self.ni.prof[l] != Some(p) { M_NECK } else { 0 },
            };
        }
        r
    }

    fn via(&mut self, from: u32, to: u32) -> Option<u16> {
        self.st.moves += 1;
        let l2 = self.lat.layer_of(to);
        let slot = self.via_layers.iter().position(|&x| x == l2).filter(|&s| s < 4);
        let mut hit = None;
        if let (Some(s), Some(memo)) = (slot, self.memo.as_deref_mut()) {
            memo.touch(from);
            let m = memo.via[from as usize][s];
            if m != M_UNK {
                hit = Some(m);
            }
        }
        if let Some(m) = hit {
            if m == M_HARD {
                return None;
            }
            // PCBR_S3_PLANMEMO: the memo lives for the whole plan, while the plan's own vias grow between its searches;
            // a verdict taken before a nearby own via was placed is checked against them again (they only add hard)
            if self.pm && !self.own_vias.is_empty() {
                let l1 = self.lat.layer_of(from);
                if let Some(span) = self.span_of[l1 as usize][l2 as usize] {
                    if self.own_h2h(span, self.lat.node_pos(from)) {
                        return None;
                    }
                }
            }
            return Some(m);
        }
        self.st.move_evals += 1;
        let r = self.via_eval(from, to);
        if let (Some(s), Some(memo)) = (slot, self.memo.as_deref_mut()) {
            memo.via[from as usize][s] = r.unwrap_or(M_HARD);
        }
        r
    }
}

impl<'a> Orc<'a> {
    /// Static legality of a segment move from a clear node without the checker, once the verdict for its
    /// (profile, layer, axis/diagonal) is known; None = ask the checker (through the caches).
    #[inline]
    fn seg_shortcut(&mut self, p: ProfId, l: LayerId, k: usize, a: Pt, b: Pt) -> Option<bool> {
        let i = ((p as usize) * self.lat.nl as usize + l as usize) * 2 + (k & 1);
        match self.sref[i].load(Relaxed) {
            SC_OK => {
                self.st.clear_seg += 1;
                if self.xcheck > 0 {
                    self.st.xn += 1;
                    if self.st.xn % self.xcheck == 0 {
                        self.st.xtests += 1;
                        if !self.chk.segment_static_ok(p, l, a, b, self.ni.net) {
                            self.st.xbad += 1;
                            eprintln!("xcheck: static shortcut wrong for net {} prof {} L{} {:?}-{:?}", self.ni.net, p, l, a, b);
                            return Some(false);
                        }
                    }
                }
                Some(true)
            }
            SC_NO => None,
            _ => {
                let t = prof_t0();
                let v = self.chk.segment_static_ok(p, l, a, b, self.ni.net);
                prof_add(&mut self.st.prof[0], t);
                self.st.statics += 1;
                if self.fill {
                    self.sref[i].store(if v { SC_OK } else { SC_NO }, Relaxed);
                }
                // counted as a shortcut too: whether this query or another thread's filled the verdict first
                // depends on the schedule, the count of OK shortcut queries does not (H07 / H13, 11-14)
                if v {
                    self.st.clear_seg += 1;
                }
                Some(v)
            }
        }
    }

    #[inline]
    fn seg_static(&mut self, p: ProfId, neck: bool, from: u32, to: u32, k: usize, a: Pt, b: Pt, far: bool, clear: bool) -> bool {
        let l = self.lat.layer_of(from);
        if clear {
            if let Some(v) = self.seg_shortcut(p, l, k, a, b) {
                return v;
            }
        }
        let cache = if far { &self.shared[p as usize] } else if neck { &self.nc.mcn } else { &self.nc.mc };
        match cache.get(from, k) {
            Some(v) => v,
            None => {
                let t = prof_t0();
                let u0 = self.uc.t0();
                let v = self.chk.segment_static_ok(p, l, a, b, self.ni.net);
                prof_add(&mut self.st.prof[0], t);
                self.st.statics += 1;
                // the canonical end (lower node) first: its set decides which thread filled the entry
                let (c, kc, o, ko) = if from < to { (from, k, to, (k + 4) % 8) } else { (to, (k + 4) % 8, from, k) };
                let won = self.fill && {
                    let won = cache.set(c, kc, v);
                    cache.set(o, ko, v);
                    won
                };
                if u0.is_some() {
                    let x = self.uc.excess(u0, U_FREE_SEG);
                    // a query that fills nothing (EARLYFAIL's probe) is its plan's own excess
                    if !far || !self.fill {
                        self.st.segr[7] += x;
                    } else if won {
                        self.st.xu_sh += x;
                    }
                }
                v
            }
        }
    }

    fn seg_eval(&mut self, from: u32, to: u32, k: usize) -> Option<(u32, u16)> {
        let l = self.lat.layer_of(from);
        let a = self.lat.node_pos(from);
        let b = self.lat.node_pos(to);
        let net = self.ni.net;
        let clear = self.clear.get(from);
        let far = clear || (!near_own(self.near, from, net) && !near_own(self.near, to, net));
        if let Some(p) = self.ni.prof[l as usize] {
            if self.seg_static(p, false, from, to, k, a, b, far, clear) {
                let g = self.ni.geo[l as usize].as_ref().unwrap();
                let t = prof_t0();
                let r = seg_conf_x(self.chk, self.owner, self.buf, &mut self.st.segr, self.ni.net, self.ni.cls, l, a, b, g, p, self.uc);
                prof_add(&mut self.st.prof[2], t);
                match r {
                    Ok(n) => return Some((p, n)),
                    // PCBR_NECK_FIXED=1: the default profile is blocked by fixed copper (`--pre`: escapes, frozen
                    // members), so the neck row is tried as on a static conflict. Its static test keeps it inside
                    // the row's region and width window (A20)
                    Err(Hard::Fixed) if self.neck_fixed && self.ni.neck[l as usize].is_some() => {}
                    Err(_) => return None,
                }
            }
        }
        if let Some(p) = self.ni.neck[l as usize] {
            if self.seg_static(p, true, from, to, k, a, b, far, clear) {
                let g = self.ni.geo_neck[l as usize].as_ref().unwrap();
                let t = prof_t0();
                let r = seg_conf(self.chk, self.owner, self.buf, &mut self.st.segr, self.ni.net, self.ni.cls, l, a, b, g, p, self.uc).map(|n| (p, n));
                prof_add(&mut self.st.prof[2], t);
                return r;
            }
        }
        None
    }

    fn via_eval(&mut self, from: u32, to: u32) -> Option<u16> {
        let l1 = self.lat.layer_of(from);
        let l2 = self.lat.layer_of(to);
        let span = self.span_of[l1 as usize][l2 as usize]?;
        let xy = from % self.lat.nxy();
        let p = self.lat.node_pos(from);
        // DRCFIX: a fixed via of the net at p that joins l1 and l2 is used as it is (plan_path places nothing); one
        // whose drill KiCad calls co-located but that does not serve forbids the via (depends on l2: before the cache)
        if !self.fvias.is_empty() {
            match self.chk.coloc_same_net(self.ni.net, span, p, l1, l2, Some(self.fvias)) {
                Some(true) => return Some(0),
                Some(false) => return None,
                None => {}
            }
            // DRCFIX (H19): nor closer than hole-to-hole to one (via_routed's query skips the net's own copper)
            if self.chk.same_net_h2h(self.ni.net, span, p, self.fvias) {
                return None;
            }
        }
        // one through via serves every target layer of a pop: same (xy, span) -> same answer
        if self.last_via.0 == xy && self.last_via.1 == span {
            self.st.via_reuse += 1;
            return self.last_via.2;
        }
        let r = self.via_eval_x(from, span, xy, p);
        self.last_via = (xy, span, r);
        r
    }

    /// Own-net hole-to-hole of a via at p on `span` against the vias this plan already placed (the committed state has
    /// none): true = too close (the via move is hard).
    fn own_h2h(&self, span: SpanId, p: Pt) -> bool {
        let bd = &self.chk.board;
        let sp = &bd.spans[span as usize];
        if let Some(rule) = self.chk.via_rule(self.ni.net, span, p) {
            let r1 = ceil_half(self.chk.via_pad_r(self.ni.net, span, p, rule).1);
            for &(q, s2, r2, h2) in self.own_vias {
                let t = rule.h2h.max(h2) - bd.rules.eps + r1 + r2;
                if t <= 0 || (p.x - q.x).abs() >= t || (p.y - q.y).abs() >= t {
                    continue;
                }
                let o = &bd.spans[s2 as usize];
                let stacked = q == p && (o.bot == sp.top || o.top == sp.bot);
                if stacked {
                    continue;
                }
                let (dx, dy) = ((p.x - q.x) as i128, (p.y - q.y) as i128);
                if dx * dx + dy * dy < (t as i128) * (t as i128) {
                    return true;
                }
            }
        }
        false
    }

    fn via_eval_x(&mut self, from: u32, span: SpanId, xy: u32, p: Pt) -> Option<u16> {
        let bd = &self.chk.board;
        let sp = &bd.spans[span as usize];
        // own-net hole-to-hole against vias this plan already placed (the committed state has none)
        if !self.own_vias.is_empty() && self.own_h2h(span, p) {
            return None;
        }
        let clear = (sp.top..=sp.bot).all(|l| self.clear_via.get(self.lat.on_layer(from, l)));
        let mut ok = None;
        if clear {
            let i = self.ni.cls as usize * bd.spans.len() + span as usize;
            ok = match self.vref[i].load(Relaxed) {
                SC_OK => {
                    self.st.clear_via += 1;
                    if self.xcheck > 0 {
                        self.st.xn += 1;
                        if self.st.xn % self.xcheck == 0 {
                            self.st.xtests += 1;
                            if !self.chk.via_static_ok(span, p, self.ni.net) {
                                self.st.xbad += 1;
                                eprintln!("xcheck: via shortcut wrong for net {} span {} at {:?}", self.ni.net, span, p);
                                return None;
                            }
                        }
                    }
                    Some(true)
                }
                SC_NO => None,
                _ => {
                    let t = prof_t0();
                    let v = self.chk.via_static_ok(span, p, self.ni.net);
                    prof_add(&mut self.st.prof[1], t);
                    self.st.prof[4] += 1;
                    if self.fill {
                        self.vref[i].store(if v { SC_OK } else { SC_NO }, Relaxed);
                    }
                    // as in seg_shortcut: the count of OK shortcut queries does not depend on the schedule
                    if v {
                        self.st.clear_via += 1;
                    }
                    Some(v)
                }
            };
        }
        let ok = match ok {
            Some(v) => v,
            None => {
                let far = clear || (sp.top..=sp.bot).all(|l| !near_own(self.near, self.lat.on_layer(from, l), self.ni.net));
                let cache = if far { &self.shared_via[self.ni.cls as usize] } else { &self.nc.vc };
                match cache.get(span as usize, xy) {
                    Some(v) => v,
                    None => {
                        let t = prof_t0();
                        let u0 = self.uc.t0();
                        let v = self.chk.via_static_ok(span, p, self.ni.net);
                        prof_add(&mut self.st.prof[1], t);
                        self.st.prof[4] += 1;
                        let won = self.fill && cache.set(span as usize, xy, v);
                        if u0.is_some() {
                            let x = self.uc.excess(u0, U_FREE_VIA);
                            if !far || !self.fill {
                                self.st.segr[7] += x;
                            } else if won {
                                self.st.xu_sh += x;
                            }
                        }
                        v
                    }
                }
            }
        };
        if !ok {
            return None;
        }
        if bd.nbits != 0 {
            self.st.segr[6] += 1;
            let t = prof_t0();
            let u0 = self.uc.t0();
            // PCBR_S3_TIGHTQ: only the routed part; the static verdict (`ok` above) already passed, so the static and rule
            // entries of legal_via are empty here
            let cs = if tightq() { self.chk.routed_via(span, p, self.ni.net) } else { self.chk.legal_via(0, span, p, self.ni.net) };
            self.st.segr[7] += self.uc.excess(u0, U_FREE_VIA);
            let r = if cs.iter().any(|c| c.is_hard()) { None } else { count_routed(self.chk, self.owner, &cs, self.ni.net) };
            prof_add(&mut self.st.prof[3], t);
            return r;
        }
        let t = prof_t0();
        let r = via_routed(self.chk, self.owner, self.buf, self.tmp, &mut self.st.segr, self.ni.net, self.ni.cls, span, p);
        prof_add(&mut self.st.prof[3], t);
        r
    }
}

/// PCBR_PROF=1: wall-time the checker / routed-copper calls of the searches (diagnostic only).
static PROF: AtomicBool = AtomicBool::new(false);

#[inline]
fn prof_t0() -> Option<Instant> {
    if PROF.load(Relaxed) { Some(Instant::now()) } else { None }
}

#[inline]
fn prof_add(acc: &mut u64, t: Option<Instant>) {
    if let Some(t) = t {
        *acc += t.elapsed().as_nanos() as u64;
    }
}

struct S3 {
    lat: Lattice,
    nets: Vec<NetInfo>,
    rts: Vec<NetRt>,
    caches: Vec<NetCache>,
    owner: Vec<u32>,
    hist: Vec<f32>,
    via_layers: Vec<LayerId>,
    via_cost: f32,
    span_of: Vec<Vec<Option<SpanId>>>,
    t0: Instant,
    /// work clock (virtual seconds, deterministic); wall time is only the backstop
    vt: f64,
    /// wall seconds after which the stage ends whatever the work clock says
    hard_wall: f64,
    /// the wall backstop ended something (the output may then depend on the machine load)
    backstop: std::sync::atomic::AtomicBool,
    /// PCBR_S3_WALLCAP=<s> (12-07; the pipeline's S3 ROOM rerun only): wall seconds from S3's start after which the run
    /// ends as on its deadline and writes its routes (STAT wallcap 1), so that the pipeline's wall kill of the rerun
    /// never throws the rerun away; INFINITY without the key (the run as before)
    wall_cap: f64,
    /// the wall cap ended something (the output then depends on the machine load; not a backstop)
    capped: std::sync::atomic::AtomicBool,
    /// PCBR_S3_WALLFRAC=1 (12-08, default off): wall_over scales wall_cap by deadline / limit. Why: out_of_time is
    /// permanent once the wall cap passes, so strict (which then only salvages) and repair got nothing on the
    /// wallcap-bound boards (MSQ2: H04 H05 H06 H07 H11 H37 H39 H40); lane H15: 40 its + strict / repair oc 209 vs
    /// 67 its of negotiation 287 at the same work.
    wallfrac: bool,
    /// PCBR_S3_NEGSTALL: the iteration at which the last negotiation stopped on its stall rule (0 = never)
    negstall_it: usize,
    /// PCBR_S3_SCOREOC=1 (12-08, default off): score()'s first key is the open connections, not the open nets (lane
    /// H03 NEGFRAC 0.6: a phase-1 attempt of 1 iteration had 21 open nets vs 22 but 119 open connections, and won)
    score_oc: bool,
    /// work clock of the conflict scans (nanoseconds; scan_all is &self)
    vt_scan: AtomicU64,
    wscale: f64,
    /// PCBR_NECK_FIXED (default 0): level 1, a move whose default profile is blocked by fixed copper tries the
    /// neck row; level 2, level 1 and a pin stub so blocked tries the node's neck stub (Group::alt)
    neck_fixed: u8,
    /// excess clock (seconds of checker units above the allowances; REVIEW_BACKSTOP.md step 3), 0 while it is off
    xt: f64,
    /// excess not charged: EXCESS_GRACE x limit
    grace: f64,
    /// the excess clock is on (nbits != 0 and PCBR_CHKUNITS=1)
    chku: bool,
    deadline: f64,
    /// PCBR_LENCAP (item 11 step 5): some net has a length ceiling
    lencap: bool,
    /// inside negotiate(): a capped net whose plan fails is not planned again without its ceiling
    in_negotiate: bool,
    /// PCBR_LENCAP: plans repeated without the ceiling (LENCAPX lines)
    lencap_x: AtomicU64,
    /// PCBR_LENCAP: STAT lines of the set-up (groups, ceilings)
    lencap_stats: Vec<(String, String)>,
    hweight: f32,
    near: Vec<[u32; 2]>,
    /// nodes with no static obstacle of any net, no region boundary and no outline within reach of a
    /// segment move from them / of a via at them
    clear: NodeBits,
    clear_via: NodeBits,
    sref: Vec<AtomicU8>,
    vref: Vec<AtomicU8>,
    xcheck: u64,
    shared: Vec<MoveCache>,
    shared_via: Vec<ViaCache>,
    via_scale: f32,
    zero_hist: Vec<f32>,
    rng: u64,
    hist_inc: f32,
    pres_mul: f32,
    /// PCBR_S3_PSCHED=<P> (> 0): time-aware present-cost schedule; each iteration's factor is at least what takes pres
    /// to P by the negotiation deadline at the last pass's cost per iteration (0 = off, the fixed pres_mul only)
    psched: f32,
    /// PCBR_S3_NEGFAIL=<pops> (> 0): a non-strict plan stops seeding forest trees once its failed searches spent this many
    /// pops (0 = off). In negotiation other nets' copper is passable, so a failed search ran into fixed copper: it fails
    /// again every iteration (H06 net 48: 44 groups, 63 failed searches, 35M pops = 77% of the first pass, every pass)
    negfail: u64,
    /// PCBR_S3_PLANMEMO=1 (default off): a plan's searches share one move memo (Worker::pm_alloc gives the workers one
    /// without PCBR_DS); `pm_left` = bytes still free for plan memos on this board, `pm_workers` = workers that got one
    plan_memo: bool,
    pm_left: usize,
    pm_workers: usize,
    /// PCBR_S3_STRICT_ORDER=lo: strict mode takes the conflicting nets fewest conflicts first (then shortest), not most
    /// first. Big boards run out of strict time (H07 base: 209 of 228 opens `time`); most-first spends it on the nets that
    /// fail anyway
    strict_lo: bool,
    /// PCBR_S3_STRICT_CAP=<pops> (> 0): pops cap of a strict search of a non-zone net (else FAIL_CAP)
    strict_cap: usize,
    /// PCBR_S3_STRICTFAIL=<pops> (> 0): NEGFAIL's budget for strict plans. H07 base: strict mode planned 26 nets; its first
    /// batch held net 2 (606 groups, 383 searches, 12.9M pops, 69 wall s, failed), 246, 294, 1 (all failed), and the
    /// 190 nets behind them were cut by the deadline (`time`)
    strictfail: u64,
    /// PCBR_S3_STRICTKEEP=<k> (>= 2; 0 = off): strict_rip keeps the non-conflicting copper of nets with >= k pin groups
    strict_keep: usize,
    /// PCBR_S3_STRICT_BIGLAST=<k>: see strict_late
    strict_biglast: usize,
    /// worker for sequential routing, plus the pool for parallel batches
    w0: Option<Worker>,
    pool: Vec<Worker>,
    threads: usize,
    /// negotiation in parallel batches of nets (large boards)
    batched: bool,
    /// batches may hold nets with overlapping boxes (planned against the state before the batch)
    overlap: bool,
    /// speculative batches: the next nets in order are planned in parallel against the state with
    /// their old routes still in place, then committed in order; a plan that hits copper committed
    /// earlier in the batch is planned again at once (sequential semantics up to stale old routes)
    spec: bool,
    /// large multilayer board (M2 machinery)
    big: bool,
    stats: WStats,
    /// S2 global-routing guides (large boards)
    gd: Option<GuideData>,
    /// plane layers opened for routing by S2
    opened: Vec<LayerId>,
    /// at most this many pin groups (the nearest to the tree) are targets of one search
    max_targets: usize,
    s2_stats: Vec<(&'static str, String)>,
    /// wall-clock phase timers (thread scaling): see PH_* indices
    ph: [f64; PH_N],
    /// parallel planning regions entered
    par_regions: u64,
    /// wall time of the conflict scans (scan_all is &self)
    scan_ns: AtomicU64,
    /// PCBR_BATCHLOG (one-thread runs): seconds of every plan of every batch, for the makespan model
    /// of the parallel batches (thread scaling without a quiet machine)
    batch_log: Option<Vec<Vec<f64>>>,
    /// plans redone because they hit copper of an earlier net of the same batch
    replans: usize,
    /// lambda_v adaptation factor (ARCH 搂4.3), large boards
    lam: f32,
    lam_adapt: bool,
    /// the human's (vias, WL nm), only with PCBR_HUMAN_REF=1 and RULE human_wl in the board (measurement)
    href: Option<(usize, i64)>,
    /// base λ_v (mm per via): LAMBDA_FREE_MM, or WL_h / V_h with PCBR_HUMAN_REF=1
    lambda_mm: f64,
    /// corridor of negotiation searches: 3 = guide +-3 gcells, 9 = whole board (soft guide)
    neg_stage: u8,
    /// planning rounds per overlapping batch (the last commits every plan)
    replan_rounds: usize,
    batch_size: usize,
    /// board eligible for the M2 machinery that starts on the sequential path: it switches to M2
    /// (`switch_big`) when, after the first negotiation iteration, fewer than `switch_iters` more
    /// iterations of that length fit before the negotiation deadline
    auto: bool,
    switch_iters: f64,
    /// negotiation iteration at which the board switched to M2 (0 = never)
    switched: usize,
    /// the M2 settings applied at the switch: (pres_mul, max_targets, lam_adapt, overlap, S2 budget s)
    m2: (f32, usize, bool, bool, f64),
    use_s2: bool,
    dir_states: bool,
    /// S3 time limit of the current attempt (deadline fractions)
    limit: f64,
    /// the first routing pass of a negotiation is running
    pass0: bool,
    /// a net whose tree cannot reach its remaining pin groups grows a forest (new tree at the hardest
    /// group left) instead of stopping (PCBR_NOFOREST=1: stop)
    forest: bool,
    /// strict mode out of time: a conflicting net keeps its negotiated copper minus the conflicting
    /// pieces instead of being ripped whole (PCBR_NOSALVAGE=1: rip)
    salvage: bool,
    /// PCBR_S3_BATCHKEEP=1 (default off; NB_CHECK_ab82fe5 B3): a batched negotiation re-plan cut short by the deadline
    /// (OPEN `time`) gives the net its copper from before the batch's rip back, minus the pieces that conflict now,
    /// when that joins more of its pin groups (bk_keep_time)
    batchkeep: bool,
    /// PCBR_S3_BATCHKEEP: per net, 1 + its index in bk_net once bk_keep_time restored it in the current attempt, else 0
    /// (empty with the switch off)
    bk_mark: Vec<u32>,
    /// PCBR_S3_BATCHKEEP: the stage a rip is in, for BkNet::last: 1 strict mode, 2 repair, 3 the other stages after it
    /// (window_repair, via_pass), 0 none (negotiation, between attempts); set at the entries of strict, repair,
    /// window_repair and via_pass, 0 again at the end of via_pass
    bk_stage: u8,
    /// PCBR_S3_BATCHKEEP counters of the current attempt, [0] nets of kind != Z, [1] kind Z: [BK_CUT] time-cut plans,
    /// [BK_TRIED] of them with copper before the rip, [BK_NETS] restores, [BK_CONNS] connections the restores join over
    /// the cut plans, [BK_PIECES] tracks + vias restored, [BK_DROPPED] old pieces left out as conflicting
    bk: [[usize; 6]; 2],
    /// PCBR_S3_BATCHKEEP: the nets restored in the current attempt (one entry per net, its last restore)
    bk_net: Vec<BkNet>,
    /// PCBR_S3_BATCHKEEP: per finished attempt (portfolio order), its counters and restored nets (bk_file)
    bk_att: Vec<([[usize; 6]; 2], Vec<BkNet>)>,
    /// PCBR_S3_BATCHKEEP: an attempt has started and is not filed yet
    bk_open: bool,
    /// PCBR_KEEP=N (experiment, default off): a negotiation re-plan of a net with >= N (at least 2) pin
    /// groups rips only its conflicting pieces; the rest seeds the plan (connection-level rip-up instead
    /// of whole nets). Off by default: at 19d8e4c its routes left copper that S5's cleanup removes and
    /// then must repair (box PW-M all four 24 -> 18, two-layer 114 -> 108)
    keep_min: usize,
    /// PCBR_KEEP_AFTER=f (with PCBR_KEEP): connection-level rip-up only once the work clock has used the
    /// fraction f of the time limit (a board that converges earlier routes exactly as without it)
    keep_after: f64,
    /// per net: the kept copper its next plan grows from (set by rip_keep, cleared at commit)
    seeds: Vec<Option<Seed>>,
    /// PCBR_WREPAIR (experiment): local negotiation around nets that repair left open
    wrepair: bool,
    /// PCBR_S3_WALL: the probes' switch, state and counters
    wall: Wall,
    /// PCBR_S3_FAILCAP: pops cap of the non-strict searches of nets of kind != Z (None: FAIL_CAP everywhere)
    fail_cap: Option<usize>,
    /// PCBR_S3_ZPARTIAL=1 (default off; the director 11-20, H1 read-out: H11 VCC_1V1 open 38 -> 207, OPEN `time`): a net
    /// with a zone keeps the copper it has when a re-plan would leave it joining fewer of its pin groups
    /// (zp_keep_time: a negotiation re-plan the deadline cut short; zp_keep_strict: a strict re-plan left open)
    zpartial: bool,
    /// PCBR_S3_ZPARTIAL: per net, has a zone (zone_net); empty with the switch off
    zp_zone: Vec<bool>,
    /// PCBR_S3_ZPARTIAL counters: negotiation re-plans of zone nets cut by the deadline, of them given their old
    /// copper back; strict re-plans of zone nets left open, of them given their old copper minus its conflicts
    zp: [usize; 4],
    /// PCBR_S3_PLANETGT=1 (default off; design\H_PLANETGT_DESIGN_20261120.md): a zone net may join a pin group by a via
    /// into the main body of its own plane (detail\pt.rs); Default = off, empty
    pt: pt::PlaneGt,
    /// PCBR_S3_LATEKEEP=1 (with PCBR_S3_PLANETGT=1; detail\latekeep.rs): late negotiation re-plans of plane-mode nets not
    /// started; Default = off, empty
    lk: latekeep::LateKeep,
    /// PCBR_DRCFIX=1: per net, its routed vias present at set-up (fixed copper: escapes, human vias), which the
    /// searches reuse instead of drilling a co-located duplicate (KiCad holes_co_located); empty lists without it
    fvias: Vec<Vec<ItemId>>,
    /// PCBR_S3_SFSWEEP=1 (default off): the strict retry sweep after an attempt's first strict() (sf_sweep); sfs_cap
    /// is the pops cap of every search while a sweep runs (None otherwise); its counters (SF_*) and work seconds
    sfs: bool,
    sfs_cap: Option<usize>,
    sfs_st: [u64; SF_N],
    sfs_work: f64,
    /// PCBR_S3_EARLYFAIL (default off; design\H_S3_EARLYFAIL_FABLE.md, detail\ef.rs): the mode (set by run_xzpse) and
    /// the pops counts of a plan search's probes
    ef: EfMode,
    ef_trig: [usize; 3],
}

/// PCBR_S3_WALL=1 (default off): per-net state and the counters of the STATs `wall_*`.
#[derive(Default)]
struct Wall {
    on: bool,
    /// per net: the lazy probe ran (once per run)
    probed: Vec<bool>,
    /// floods run (a group flooded at set-up and again after its net's first `blocked` plan counts twice)
    floods: u64,
    dead: u64,
    /// dead groups with / without fixed copper within WALL_NEAR of their first pad
    dead_fixed: u64,
    dead_static: u64,
    pops: u64,
    /// work-clock seconds of the floods
    work_s: f64,
    /// `net,pad,pops,nf,nz` per dead group (at most WALL_LOG_MAX)
    log: Vec<String>,
}

/// Kept copper of a net for its next plan: the component with the most pin groups seeds the tree,
/// the other components (>= 2 groups each) are targets as a whole.
#[derive(Clone, Debug, Default)]
struct Seed {
    tree: Vec<u32>,
    conn: Vec<bool>,
    /// nodes, pin groups, lattice box (x0, y0, x1, y1)
    comps: Vec<(Vec<u32>, Vec<usize>, (i64, i64, i64, i64))>,
    /// kept vias (own-net hole-to-hole for the plan)
    vias: Vec<(Pt, SpanId)>,
}

const COMP_BIT: u32 = 1 << 31;

/// S2 guides in S3's terms (ARCH 搂1.5: factor GUIDE_OUT outside the guide +-1 gcell; corridor
/// growth guide +-1 -> +-3 gcells -> whole board).
struct GuideData {
    cx: Vec<u32>,
    cy: Vec<u32>,
    ncells: u32,
    /// per net (empty = no guide): guide +-1 and +-3 gcells, and their windows in lattice coordinates
    g1: Vec<Vec<u64>>,
    g3: Vec<Vec<u64>>,
    w1: Vec<(i64, i64, i64, i64)>,
    w3: Vec<(i64, i64, i64, i64)>,
    /// per lattice layer: move factor inside / outside the guide (other nets, plane nets)
    inside: Vec<f32>,
    out: Vec<f32>,
    in_plane: Vec<f32>,
    out_plane: Vec<f32>,
}

/// Move factor outside the S2 guide (ARCH 搂1.5), times PLANE_OUT on an opened plane layer.
const GUIDE_OUT: f32 = 4.0;
const PLANE_OUT: f32 = 3.0;
/// default number of target groups per search
const MAX_TARGETS: usize = 6;
/// plane nets: at least this many pin groups (boards with zone-less plane layers); their via price factor
const PLANE_PINS: usize = 10;
const PLANE_VIA: f32 = 0.25;
/// move factor of a plane net on a signal layer (it belongs on the planes, like the human's)
const PLANE_NET_SIG: f32 = 2.0;

/// Clear raster of a large static item: set (on its lattice layers) every node of the box whose distance to
/// `core` is <= t. Tiles whose centre is farther than t + half-diagonal are skipped, tiles within
/// t - half-diagonal are set whole, the rest split; the same nodes as one test per node (0195, a postcard
/// with 63 board-sized GMASK polygons: setup 36 s, all of it in this raster, outside the work clock).
fn mark_near(lat: &Lattice, blocked: &mut NodeBits, core: &Core, t: i64, layers: LayerSet, (ix0, iy0, ix1, iy1): (i64, i64, i64, i64)) {
    if ix0 > ix1 || iy0 > iy1 {
        return;
    }
    let set = |blocked: &mut NodeBits, ix: i64, iy: i64| {
        for l in 0..lat.nl {
            if layers & layer_bit(l) != 0 {
                blocked.set(lat.node(l, ix as u32, iy as u32), true);
            }
        }
    };
    let (w, h) = (ix1 - ix0 + 1, iy1 - iy0 + 1);
    if w * h > 16 {
        let (p0, p1) = (lat.pos(ix0 as u32, iy0 as u32), lat.pos(ix1 as u32, iy1 as u32));
        let c = Pt::new(p0.x + (p1.x - p0.x) / 2, p0.y + (p1.y - p0.y) / 2);
        let r = ((p1.x - c.x) as f64).hypot((p1.y - c.y) as f64).ceil() as i64 + 2;
        if core_cmp(&Core::Point(c), core, t + r, true) {
            return;
        }
        if t - r > 0 && !core_cmp(&Core::Point(c), core, t - r, true) {
            for iy in iy0..=iy1 {
                for ix in ix0..=ix1 {
                    set(blocked, ix, iy);
                }
            }
            return;
        }
        if w >= h {
            let m = ix0 + w / 2;
            mark_near(lat, blocked, core, t, layers, (ix0, iy0, m - 1, iy1));
            mark_near(lat, blocked, core, t, layers, (m, iy0, ix1, iy1));
        } else {
            let m = iy0 + h / 2;
            mark_near(lat, blocked, core, t, layers, (ix0, iy0, ix1, m - 1));
            mark_near(lat, blocked, core, t, layers, (ix0, m, ix1, iy1));
        }
        return;
    }
    for iy in iy0..=iy1 {
        for ix in ix0..=ix1 {
            if !core_cmp(&Core::Point(lat.pos(ix as u32, iy as u32)), core, t, true) {
                set(blocked, ix, iy);
            }
        }
    }
}

/// Union-find over the pads of one net: pads whose copper is joined as KiCad joins it (overlap > 1 um,
/// `opt::topo::pads_joined`) on a common connection layer (`opt::topo::conn_layers`) are one pin group.
/// Tangent pads are two groups (PW-679 0407, 0643, 0674 were S3-complete and ended unconnected in KiCad).
fn pin_groups(b: &Board, pads: &[PadId]) -> Vec<Vec<PadId>> {
    use crate::opt::topo::{conn_layers, pads_joined};
    let n = pads.len();
    let mut par: Vec<usize> = (0..n).collect();
    fn find(p: &mut Vec<usize>, i: usize) -> usize {
        let mut r = i;
        while p[r] != r {
            r = p[r];
        }
        let mut j = i;
        while p[j] != r {
            let nx = p[j];
            p[j] = r;
            j = nx;
        }
        r
    }
    for i in 0..n {
        for j in i + 1..n {
            let (pa, pb) = (&b.pads[pads[i] as usize], &b.pads[pads[j] as usize]);
            let cl = conn_layers(pa) & conn_layers(pb);
            if cl == 0 {
                continue;
            }
            let mut touch = false;
            'o: for &sa in &pa.cu {
                for &sb in &pb.cu {
                    let (x, y) = (&b.statics[sa as usize], &b.statics[sb as usize]);
                    if x.layers & y.layers & cl != 0 && x.shape.bbox().overlaps(&y.shape.bbox()) && pads_joined(&x.shape, &y.shape) {
                        touch = true;
                        break 'o;
                    }
                }
            }
            if touch {
                let (ri, rj) = (find(&mut par, i), find(&mut par, j));
                par[ri] = rj;
            }
        }
    }
    let mut m: HashMap<usize, Vec<PadId>> = HashMap::new();
    for i in 0..n {
        let r = find(&mut par, i);
        m.entry(r).or_default().push(pads[i]);
    }
    let mut v: Vec<Vec<PadId>> = m.into_values().collect();
    v.sort();
    v
}

/// PCBR_S3_FIXJOIN=1 (12-06, RESERVE KEEP): the pin groups that the net's copper already in the checker (the --pre
/// file's: kept copper, escapes) joins, by KiCad's connectivity (opt::topo NetTopo), become one group, so S3 plans only
/// the connections still open and open_connections counts them as the board's other counters do. A net without such
/// copper keeps its groups.
fn join_by_fixed(chk: &Checker, net: NetId, groups: Vec<Vec<PadId>>) -> Vec<Vec<PadId>> {
    use crate::opt::topo::NetTopo;
    if groups.len() < 2 {
        return groups;
    }
    let ids: Vec<_> = chk.routed.iter().filter(|(_, it)| it.net == net).map(|(id, _)| id).collect();
    if ids.is_empty() {
        return groups;
    }
    let t = NetTopo::build(chk, net, &ids, &[]);
    let (_, proot) = t.labels();
    let root_of: HashMap<PadId, usize> = t.pads.iter().copied().zip(proot.iter().copied()).collect();
    let n = groups.len();
    let mut par: Vec<usize> = (0..n).collect();
    fn find(p: &mut [usize], i: usize) -> usize {
        let mut r = i;
        while p[r] != r {
            r = p[r];
        }
        r
    }
    let mut first: HashMap<usize, usize> = HashMap::new();
    for (gi, g) in groups.iter().enumerate() {
        for p in g {
            if let Some(&r) = root_of.get(p) {
                match first.get(&r) {
                    Some(&gj) => {
                        let (a, b) = (find(&mut par, gi), find(&mut par, gj));
                        if a != b {
                            par[a] = b;
                        }
                    }
                    None => {
                        first.insert(r, gi);
                    }
                }
            }
        }
    }
    let mut m: HashMap<usize, Vec<PadId>> = HashMap::new();
    for (gi, g) in groups.iter().enumerate() {
        let r = find(&mut par, gi);
        m.entry(r).or_default().extend(g.iter().copied());
    }
    let mut v: Vec<Vec<PadId>> = m.into_values().collect();
    for g in v.iter_mut() {
        g.sort();
    }
    v.sort();
    v
}

fn geo_for(b: &Board, cls: ClassId, layer: LayerId, pid: ProfId) -> Geo {
    let p = &b.profiles[pid as usize];
    let mut own = p.clr;
    let mut hclr = 0;
    for &i in &b.track_rules_of[cls as usize] {
        let r = &b.track_rules[i];
        if r.layers & layer_bit(layer) != 0 {
            own = own.max(r.clr);
            hclr = hclr.max(r.hclr);
        }
    }
    if hclr == 0 {
        hclr = b.rules.hole_clearance;
    }
    Geo { r: ceil_half(p.width), own, hclr }
}

// ---------------------------------------------------------------------- off-lattice pin escape
//
// A pad whose lattice access nodes are enclosed (the only way out is a passage that no lattice line
// crosses) gets extra access stubs from a local gridless graph: the lattice lines of the four
// octilinear families near the pad, the lines through the pad centre, and the centre line of every
// narrow passage between two nearby obstacles (support-function midline, per family) whose free width
// is below one lattice spacing. Nodes = intersections, edges = consecutive intersections on a line,
// legality = the checker's static test. Dijkstra from the points inside the pad copper; a path that
// has used a non-lattice line (or turned off a lattice node) ends at the first lattice node it reaches,
// which becomes an access candidate with that polyline as its stub.

/// normal of each line family: 0 horizontal (c = y), 1 along (1,1) (c = y - x), 2 vertical (c = x),
/// 3 along (-1,1) (c = x + y)
const ESC_NORMAL: [(i64, i64); 4] = [(0, 1), (-1, 1), (1, 0), (1, 1)];
/// lattice direction of increasing parameter along each family
const ESC_FWD: [usize; 4] = [0, 1, 2, 7];
/// graph size cap per pad and layer
const ESC_MAX_PTS: usize = 30_000;

#[inline]
fn esc_c(o: usize, q: Pt) -> i64 {
    q.x * ESC_NORMAL[o].0 + q.y * ESC_NORMAL[o].1
}

#[inline]
fn esc_param(o: usize, q: Pt) -> i64 {
    if o == 2 {
        q.y
    } else {
        q.x
    }
}

/// Intersection of line (o1, c1) and line (o2, c2), families different; None if not an integer point.
fn esc_meet(o1: usize, c1: i64, o2: usize, c2: i64) -> Option<Pt> {
    let (a, ca, b, cb) = if o1 < o2 { (o1, c1, o2, c2) } else { (o2, c2, o1, c1) };
    match (a, b) {
        (0, 1) => Some(Pt::new(ca - cb, ca)),
        (0, 2) => Some(Pt::new(cb, ca)),
        (0, 3) => Some(Pt::new(cb - ca, ca)),
        (1, 2) => Some(Pt::new(cb, ca + cb)),
        (1, 3) => {
            let s = cb - ca;
            if s.rem_euclid(2) != 0 {
                None
            } else {
                Some(Pt::new(s / 2, (cb + ca) / 2))
            }
        }
        (2, 3) => Some(Pt::new(ca, cb - ca)),
        _ => None,
    }
}

/// [min, max] of n . x over the shape (its core grown by r), n unnormalised.
fn esc_support(s: &Shape, n: (i64, i64)) -> (f64, f64) {
    let nn = ((n.0 * n.0 + n.1 * n.1) as f64).sqrt();
    let (mut lo, mut hi) = (f64::MAX, f64::MIN);
    for q in s.core_points() {
        let v = (q.x * n.0 + q.y * n.1) as f64;
        lo = lo.min(v);
        hi = hi.max(v);
    }
    let r = s.radius() as f64 * nn;
    (lo - r, hi + r)
}

#[inline]
fn esc_turn(din: usize, k: usize) -> Option<f32> {
    if din == 8 {
        return Some(0.0);
    }
    match (k + 8 - din) % 8 {
        0 => Some(0.0),
        1 | 7 => Some(0.1),
        2 | 6 => Some(0.5),
        _ => None,
    }
}

/// Escape stubs of one pad on one layer with profile pf (see the section comment).
#[allow(clippy::too_many_arguments)]
fn escape_one(chk: &Checker, lat: &Lattice, net: NetId, l: LayerId, pf: ProfId, shapes: &[&Shape], center: Pt, out: &mut Vec<Access>) {
    let b = &chk.board;
    let p = lat.pitch;
    let prof = &b.profiles[pf as usize];
    let rr = ceil_half(prof.width);
    let mut pb = BBox::EMPTY;
    for s in shapes {
        pb = pb.union(&s.bbox());
    }
    let reg = pb.inflate(ACCESS_REACH * p + rr + prof.clr);
    let par = (lat.origin.x + lat.origin.y).rem_euclid(2);
    let fix_par = |o: usize, c: f64| -> i64 {
        let mut ci = c.round() as i64;
        if (o == 1 || o == 3) && (ci - par).rem_euclid(2) != 0 {
            ci += if c >= ci as f64 { 1 } else { -1 };
        }
        ci
    };
    let mut lines: [Vec<i64>; 4] = Default::default();
    // lattice lines of each family crossing the region
    let corners = [Pt::new(reg.x0, reg.y0), Pt::new(reg.x1, reg.y0), Pt::new(reg.x0, reg.y1), Pt::new(reg.x1, reg.y1)];
    for (o, fam) in lines.iter_mut().enumerate() {
        let base = esc_c(o, lat.origin);
        let cmin = corners.iter().map(|&q| esc_c(o, q)).min().unwrap();
        let cmax = corners.iter().map(|&q| esc_c(o, q)).max().unwrap();
        let k0 = (cmin - base).div_euclid(p);
        let k1 = (cmax - base).div_euclid(p) + 1;
        for k in k0..=k1 {
            fam.push(base + k * p);
        }
        fam.push(fix_par(o, esc_c(o, center) as f64));
    }
    // passage midlines between pairs of nearby obstacles
    let mut ids = Vec::new();
    chk.stat.query(l, &reg, &mut ids);
    let mut obs: Vec<(&Shape, BBox, i64)> = Vec::new();
    for &sid in &ids {
        let s = &b.statics[sid as usize];
        let clr = match s.kind {
            StaticKind::Copper { clr, .. } => {
                if s.net == net {
                    continue;
                }
                clr
            }
            StaticKind::Hole { hclr, .. } => {
                if s.net == net {
                    continue;
                }
                hclr
            }
            StaticKind::Mask { .. } => continue,
            StaticKind::Edge { .. } => b.rules.copper_edge_clearance,
            StaticKind::Keepout { no_tracks, .. } => {
                if !no_tracks {
                    continue;
                }
                0
            }
        };
        obs.push((&s.shape, s.shape.bbox(), clr));
    }
    let pf64 = p as f64;
    for i in 0..obs.len() {
        for j in i + 1..obs.len() {
            let (bi, bj) = (obs[i].1, obs[j].1);
            let dx = (bi.x0 - bj.x1).max(bj.x0 - bi.x1).max(0) as f64;
            let dy = (bi.y0 - bj.y1).max(bj.y0 - bi.y1).max(0) as f64;
            let di = (rr + prof.clr.max(obs[i].2)) as f64;
            let dj = (rr + prof.clr.max(obs[j].2)) as f64;
            if (dx * dx + dy * dy).sqrt() >= di + dj + 2.0 * pf64 {
                continue;
            }
            for (o, fam) in lines.iter_mut().enumerate() {
                let n = ESC_NORMAL[o];
                let nn = ((n.0 * n.0 + n.1 * n.1) as f64).sqrt();
                let (alo, ahi) = esc_support(obs[i].0, n);
                let (blo, bhi) = esc_support(obs[j].0, n);
                let (lo, hi, dlo, dhi) = if ahi < blo {
                    (ahi, blo, di, dj)
                } else if bhi < alo {
                    (bhi, alo, dj, di)
                } else {
                    continue;
                };
                let (f0, f1) = (lo + dlo * nn, hi - dhi * nn);
                // feasible and narrower than the lattice spacing of the family (else a lattice line crosses it)
                if f1 < f0 || f1 - f0 >= pf64 {
                    continue;
                }
                fam.push(fix_par(o, (f0 + f1) / 2.0));
            }
        }
    }
    for fam in lines.iter_mut() {
        fam.sort_unstable();
        fam.dedup();
    }
    // points and lines
    let mut lid_of: Vec<(usize, i64)> = Vec::new();
    for (o, fam) in lines.iter().enumerate() {
        for &c in fam {
            lid_of.push((o, c));
        }
    }
    let nlines = lid_of.len();
    let lattice_line: Vec<bool> = lid_of.iter().map(|&(o, c)| (c - esc_c(o, lat.origin)).rem_euclid(p) == 0).collect();
    let mut pts: Vec<Pt> = Vec::new();
    let mut idx: HashMap<Pt, u32> = HashMap::new();
    let mut on: Vec<Vec<(i64, u32)>> = vec![Vec::new(); nlines];
    for la in 0..nlines {
        for lb in la + 1..nlines {
            let ((oa, ca), (ob, cb)) = (lid_of[la], lid_of[lb]);
            if oa == ob {
                continue;
            }
            let Some(q) = esc_meet(oa, ca, ob, cb) else { continue };
            if q.x < reg.x0 || q.x > reg.x1 || q.y < reg.y0 || q.y > reg.y1 {
                continue;
            }
            let id = *idx.entry(q).or_insert_with(|| {
                pts.push(q);
                (pts.len() - 1) as u32
            });
            on[la].push((esc_param(oa, q), id));
            on[lb].push((esc_param(ob, q), id));
        }
        if pts.len() > ESC_MAX_PTS {
            return;
        }
    }
    let np = pts.len();
    let mut adj: Vec<Vec<(u32, u8, u32)>> = vec![Vec::new(); np];
    for (lid, list) in on.iter_mut().enumerate() {
        list.sort_unstable();
        list.dedup();
        let o = lid_of[lid].0;
        for w in list.windows(2) {
            let (u, v) = (w[0].1, w[1].1);
            if u == v {
                continue;
            }
            adj[u as usize].push((v, ESC_FWD[o] as u8, lid as u32));
            adj[v as usize].push((u, ((ESC_FWD[o] + 4) % 8) as u8, lid as u32));
        }
    }
    let is_node = |q: Pt| -> Option<u32> {
        if !lat.on_lattice(q) {
            return None;
        }
        let ix = (q.x - lat.origin.x) / p;
        let iy = (q.y - lat.origin.y) / p;
        if lat.valid(ix, iy) {
            Some(lat.node(l, ix as u32, iy as u32))
        } else {
            None
        }
    };
    // Dijkstra over (point, incoming direction 0..8, off-lattice flag)
    const NONE: u32 = u32::MAX;
    let ns = np * 18;
    let mut dist = vec![f32::MAX; ns];
    let mut parent = vec![NONE; ns];
    let mut heap: std::collections::BinaryHeap<(std::cmp::Reverse<u32>, u32)> = std::collections::BinaryHeap::new();
    for (i, &q) in pts.iter().enumerate() {
        if shapes.iter().any(|s| inside(q, s, INSIDE_MARGIN)) {
            let off = is_node(q).is_none() as usize;
            let st = i * 18 + 8 * 2 + off;
            dist[st] = 0.0;
            heap.push((std::cmp::Reverse(0f32.to_bits()), st as u32));
        }
    }
    let mut legal: HashMap<(u32, u32), bool> = HashMap::new();
    let mut found: HashMap<u32, (f32, u32)> = HashMap::new();
    while let Some((std::cmp::Reverse(db), st)) = heap.pop() {
        let d = f32::from_bits(db);
        let su = st as usize;
        if d > dist[su] {
            continue;
        }
        let (q, din, off) = (su / 18, (su % 18) / 2, su % 2);
        if off == 1 && parent[su] != NONE {
            if let Some(node) = is_node(pts[q]) {
                let e = found.entry(node).or_insert((f32::MAX, NONE));
                if d < e.0 {
                    *e = (d, st);
                }
                continue;
            }
        }
        for &(to, k, lid) in &adj[q] {
            let k = k as usize;
            let Some(tc) = esc_turn(din, k) else { continue };
            let off2 = off == 1 || !lattice_line[lid as usize] || (din != 8 && din != k && is_node(pts[q]).is_none());
            let nst = to as usize * 18 + k * 2 + off2 as usize;
            let len = crate::length::seg_len(pts[q], pts[to as usize]) as f32 / p as f32;
            let nd = d + len + tc;
            if nd >= dist[nst] {
                continue;
            }
            let key = (q.min(to as usize) as u32, q.max(to as usize) as u32);
            let ok = *legal.entry(key).or_insert_with(|| chk.segment_static_ok(pf, l, pts[q], pts[to as usize], net));
            if !ok {
                continue;
            }
            dist[nst] = nd;
            parent[nst] = st;
            heap.push((std::cmp::Reverse(nd.to_bits()), nst as u32));
        }
    }
    // in node order (a HashMap's order changes per process: escape candidates must not)
    let mut found: Vec<(u32, (f32, u32))> = found.into_iter().collect();
    found.sort_unstable_by_key(|x| x.0);
    for (node, (_, st)) in found {
        // polyline back to the pad, merged at direction changes
        let mut chain: Vec<usize> = Vec::new();
        let mut s = st;
        while s != NONE {
            chain.push(s as usize);
            s = parent[s as usize];
        }
        chain.reverse();
        let mut segs: Vec<(Pt, Pt)> = Vec::new();
        let mut len = 0.0f64;
        for w in chain.windows(2) {
            let (a, bq) = (pts[w[0] / 18], pts[w[1] / 18]);
            let k = (w[1] % 18) / 2;
            len += crate::length::seg_len(a, bq);
            let same = segs.last().map(|&(sa, sb)| sb == a && crate::astar::dir_of(sb.x - sa.x, sb.y - sa.y) == Some(k)).unwrap_or(false);
            if same {
                segs.last_mut().unwrap().1 = bq;
            } else {
                segs.push((a, bq));
            }
        }
        if segs.is_empty() {
            continue;
        }
        let cost = (len / p as f64) as f32 + 0.2 + 0.3 * (segs.len() - 1) as f32;
        out.push(Access { node, cost, segs, prof: pf });
    }
}

/// Escape stubs of every pad of a pin group (default profile first, the neck profile where it finds none).
fn escape_access(chk: &Checker, lat: &Lattice, info: &NetInfo, g: &Group) -> Vec<Access> {
    let b = &chk.board;
    let mut out: Vec<Access> = Vec::new();
    for &pid in &g.pads {
        let pad = &b.pads[pid as usize];
        for l in 0..b.layers.len() as LayerId {
            // only where KiCad connects the pad (an SMD pad on "*.Cu": its first layer)
            if crate::opt::topo::conn_layers(pad) & layer_bit(l) == 0 {
                continue;
            }
            let shapes: Vec<&Shape> = pad.cu.iter().map(|&s| &b.statics[s as usize]).filter(|s| s.layers & layer_bit(l) != 0).map(|s| &s.shape).collect();
            if shapes.is_empty() {
                continue;
            }
            for pf in [info.prof[l as usize], info.neck[l as usize]].iter().flatten() {
                let n0 = out.len();
                escape_one(chk, lat, info.net, l, *pf, &shapes, pad.pos, &mut out);
                if out.len() > n0 {
                    break;
                }
            }
        }
    }
    out
}

impl S3 {
    /// Work-clock seconds so far (deterministic: the same build gives the same routes on a busy machine).
    fn elapsed(&self) -> f64 {
        self.vt + self.vt_scan.load(Relaxed) as f64 * 1e-9 + self.excess_over(0.0)
    }
    /// The charged part of the excess clock with `own` more excess seconds: max(0, xt + own - grace); 0 while it is off.
    fn excess_over(&self, own: f64) -> f64 {
        if self.chku { (self.xt + own - self.grace).max(0.0) } else { 0.0 }
    }
    /// Shared-cache excess of all workers not yet on the excess clock, in seconds (before scaling); marks it charged.
    fn take_shared_excess(&mut self) -> f64 {
        let mut u = 0u64;
        for w in self.w0.iter_mut().chain(self.pool.iter_mut()) {
            u += w.st.xu_sh - w.xu_c;
            w.xu_c = w.st.xu_sh;
        }
        u as f64 * W_U
    }
    fn wall_over(&self) -> bool {
        let e = self.t0.elapsed().as_secs_f64();
        if e > self.hard_wall {
            self.backstop.store(true, Relaxed);
            return true;
        }
        // PCBR_S3_WALLFRAC=1: the wall cap is cut in the work clock's shares (deadline / limit: negotiation to NEGFRAC,
        // strict to 0.9, repair to 0.95), so a run on its wall cap still gets its strict and repair passes
        let cap = if self.wallfrac && self.limit > 0.0 { self.wall_cap * (self.deadline / self.limit).clamp(0.0, 1.0) } else { self.wall_cap };
        if e > cap {
            self.capped.store(true, Relaxed);
            return true;
        }
        false
    }
    fn out_of_time(&self) -> bool {
        self.elapsed() > self.deadline || self.wall_over()
    }
    /// Inside a plan: the work clock at the start of the plan's batch plus the plan's own work.
    fn plan_out_of_time(&self, w: &Worker) -> bool {
        let own = if self.chku { (w.st.segr[7] - w.x0) as f64 * W_U * self.wscale } else { 0.0 };
        self.vt + self.vt_scan.load(Relaxed) as f64 * 1e-9 + self.excess_over(own) + (work_s(&w.st) - w.u0) * self.wscale > self.deadline || self.wall_over()
    }
    /// Advance the work clock by work done in plans (virtual seconds before scaling).
    fn tick(&mut self, s: f64) {
        self.vt += s * self.wscale;
    }

    fn new(chk: &Checker, deadline: f64, threads: usize, only: Option<&HashMap<NetId, Vec<PadId>>>) -> S3 {
        let b = &chk.board;
        let t0 = Instant::now();
        let lat = Lattice::for_board(b);
        let sig = b.signal_layers();
        let nl = b.layers.len();
        // via spans per layer pair: the smallest allowed span covering both layers
        let mut span_of = vec![vec![None; nl]; nl];
        for l1 in 0..nl {
            for l2 in 0..nl {
                if l1 == l2 {
                    continue;
                }
                let (lo, hi) = (l1.min(l2) as LayerId, l1.max(l2) as LayerId);
                let mut best: Option<(u8, SpanId)> = None;
                for (sid, s) in b.spans.iter().enumerate() {
                    if s.top <= lo && s.bot >= hi {
                        let w = s.bot - s.top;
                        if best.map(|(bw, _)| w < bw).unwrap_or(true) {
                            best = Some((w, sid as SpanId));
                        }
                    }
                }
                span_of[l1][l2] = best.map(|(_, s)| s);
            }
        }
        // λ_v: one global constant by default; the human's WL_h / V_h only with PCBR_HUMAN_REF=1. A board without
        // RULE human_wl (S0 no longer writes it by default) is never read as zeros: it runs leak-free.
        let href = if human_ref() && b.rules.human_wl > 0 { Some((b.rules.human_vias.max(0) as usize, b.rules.human_wl)) } else { None };
        if human_ref() && href.is_none() {
            eprintln!("pcbr detail: PCBR_HUMAN_REF=1 but the board has no RULE human_wl; S3 runs without the human's numbers");
        }
        let lambda_mm = match href {
            Some((hv, hwl)) if hv > 0 => (hwl as f64 / hv as f64 / 1e6).clamp(1.0, 50.0),
            Some(_) => 10.0,
            None => lambda_free_mm(),
        };
        let via_cost = (lambda_mm * 1e6 / lat.pitch as f64) as f32;
        // large multilayer boards (more than two signal layers, or zone-less plane layers) may get the M2
        // machinery: parallel batches, S2 guides, overlapping batches, lambda_v adaptation, faster pres,
        // nearest targets. They start on the sequential path and switch when its iterations are too slow
        // for the time limit (auto); PCBR_BIG=1 / 0 forces M2 from the start / never. Two-layer boards keep
        // the M1 behaviour (sequential, routes unchanged).
        let zoneless_planes = (0..nl).any(|l| empty_plane(b, l));
        let eligible = b.pads.len() > BATCH_MIN_PADS && (sig.len() > 2 || zoneless_planes);
        let big_env = std::env::var("PCBR_BIG").ok();
        let big = big_env.as_deref() == Some("1");
        let switch_iters: f64 = std::env::var("PCBR_SWITCH").ok().and_then(|s| s.parse().ok()).unwrap_or(SWITCH_ITERS);
        let auto = eligible && big_env.is_none() && switch_iters > 0.0;
        let m2 = (
            std::env::var("PCBR_PMUL").ok().and_then(|s| s.parse().ok()).unwrap_or(PRES_MUL_LARGE),
            std::env::var("PCBR_KT").ok().and_then(|s| s.parse().ok()).unwrap_or(MAX_TARGETS),
            std::env::var("PCBR_LAMADAPT").map(|v| v != "0").unwrap_or(true),
            std::env::var("PCBR_OVERLAP").map(|v| v != "0").unwrap_or(true),
            std::env::var("PCBR_S2BUDGET").ok().and_then(|s| s.parse().ok()).unwrap_or((deadline * 0.08).clamp(2.0, 30.0)),
        );
        let batched = match std::env::var("PCBR_BATCH").ok().as_deref() {
            Some("1") => true,
            Some("0") => false,
            _ => big,
        };
        let mut s3 = S3 {
            hist: vec![0.0; lat.len()],
            lat,
            nets: Vec::new(),
            rts: Vec::new(),
            caches: Vec::new(),
            owner: Vec::new(),
            via_layers: sig.clone(),
            via_cost,
            span_of,
            t0,
            vt: 0.0, hard_wall: deadline / 0.9 * std::env::var("PCBR_BACKSTOP").ok().and_then(|s| s.parse::<f64>().ok()).filter(|&x| x >= 1.0).unwrap_or(WALL_BACKSTOP), backstop: std::sync::atomic::AtomicBool::new(false), vt_scan: AtomicU64::new(0), wscale: work_scale(),
            wall_cap: std::env::var("PCBR_S3_WALLCAP").ok().and_then(|s| s.trim().parse::<f64>().ok()).filter(|&x| x > 0.0).unwrap_or(f64::INFINITY),
            capped: std::sync::atomic::AtomicBool::new(false),
            wallfrac: std::env::var("PCBR_S3_WALLFRAC").map(|s| s.trim() == "1").unwrap_or(false),
            negstall_it: 0,
            score_oc: std::env::var("PCBR_S3_SCOREOC").map(|s| s.trim() == "1").unwrap_or(false),
            lencap: false,
            in_negotiate: false,
            lencap_x: AtomicU64::new(0),
            lencap_stats: Vec::new(),
            neck_fixed: match std::env::var("PCBR_NECK_FIXED").as_deref().map(str::trim) {
                Ok("1") => 1,
                Ok("2") => 2,
                _ => 0,
            },
            xt: 0.0,
            grace: EXCESS_GRACE * deadline / 0.9,
            chku: b.nbits != 0 && std::env::var("PCBR_CHKUNITS").map(|s| s.trim() == "1").unwrap_or(false),
            deadline,
            near: Vec::new(),
            clear: NodeBits::default(),
            clear_via: NodeBits::default(),
            sref: Vec::new(),
            vref: Vec::new(),
            xcheck: {
                PROF.store(std::env::var("PCBR_PROF").is_ok(), Relaxed);
                crate::index::buckets::IDX_PROF.store(std::env::var("PCBR_PROF").is_ok(), Relaxed);
                std::env::var("PCBR_XCHECK").ok().and_then(|s| s.parse().ok()).unwrap_or(0)
            },
            shared: Vec::new(),
            shared_via: Vec::new(),
            via_scale: 1.0,
            zero_hist: Vec::new(),
            rng: 1,
            hist_inc: std::env::var("PCBR_HIST").ok().and_then(|s| s.parse().ok()).unwrap_or(HIST_INC),
            pres_mul: std::env::var("PCBR_PMUL").ok().and_then(|s| s.parse().ok()).unwrap_or(if big { PRES_MUL_LARGE } else { PRES_MUL }),
            psched: std::env::var("PCBR_S3_PSCHED").ok().and_then(|s| s.trim().parse::<f32>().ok()).filter(|&x| x > 0.0).unwrap_or(0.0),
            negfail: std::env::var("PCBR_S3_NEGFAIL").ok().and_then(|s| s.trim().parse::<u64>().ok()).unwrap_or(0),
            plan_memo: std::env::var("PCBR_S3_PLANMEMO").map(|v| v.trim() == "1").unwrap_or(false),
            pm_left: PM_TOTAL_MAX,
            pm_workers: 0,
            strict_lo: std::env::var("PCBR_S3_STRICT_ORDER").map(|s| s.trim() == "lo").unwrap_or(false),
            strict_cap: std::env::var("PCBR_S3_STRICT_CAP").ok().and_then(|s| s.trim().parse::<usize>().ok()).unwrap_or(0),
            strictfail: std::env::var("PCBR_S3_STRICTFAIL").ok().and_then(|s| s.trim().parse::<u64>().ok()).unwrap_or(0),
            strict_keep: match std::env::var("PCBR_S3_STRICTKEEP").ok().and_then(|s| s.trim().parse::<usize>().ok()) {
                Some(0) | None => 0,
                Some(n) => n.max(2),
            },
            strict_biglast: std::env::var("PCBR_S3_STRICT_BIGLAST").ok().and_then(|s| s.trim().parse::<usize>().ok()).unwrap_or(0),
            hweight: std::env::var("PCBR_HW").ok().and_then(|s| s.parse().ok()).unwrap_or(1.0),
            w0: None,
            pool: Vec::new(),
            threads: threads.max(1),
            batched,
            overlap: batched && std::env::var("PCBR_OVERLAP").map(|v| v == "1").unwrap_or(big),
            spec: batched && std::env::var("PCBR_SPEC").map(|v| v == "1").unwrap_or(false),
            big,
            stats: WStats::default(),
            gd: None,
            opened: Vec::new(),
            // two-layer boards keep the full target set (their M1 routes stay as they were)
            max_targets: std::env::var("PCBR_KT").ok().and_then(|s| s.parse().ok()).unwrap_or(if big { MAX_TARGETS } else { 0 }),
            s2_stats: Vec::new(),
            ph: [0.0; PH_N],
            par_regions: 0,
            scan_ns: AtomicU64::new(0),
            batch_log: std::env::var_os("PCBR_BATCHLOG").map(|_| Vec::new()),
            replans: 0,
            lam: std::env::var("PCBR_LAM0").ok().and_then(|s| s.parse().ok()).unwrap_or(1.0),
            lam_adapt: match std::env::var("PCBR_LAMADAPT").ok().as_deref() {
                Some("1") => true,
                Some("0") => false,
                _ => big,
            },
            href,
            lambda_mm,
            neg_stage: std::env::var("PCBR_NEGSTAGE").ok().and_then(|s| s.parse().ok()).unwrap_or(3),
            replan_rounds: std::env::var("PCBR_ROUNDS").ok().and_then(|s| s.parse().ok()).unwrap_or(4),
            batch_size: std::env::var("PCBR_BATCHN").ok().and_then(|s| s.parse().ok()).unwrap_or(BATCH),
            auto,
            switch_iters,
            switched: 0,
            m2,
            use_s2: false,
            dir_states: false,
            limit: deadline / 0.9,
            pass0: false,
            forest: std::env::var_os("PCBR_NOFOREST").is_none(),
            salvage: std::env::var_os("PCBR_NOSALVAGE").is_none(),
            batchkeep: std::env::var("PCBR_S3_BATCHKEEP").map(|s| s.trim() == "1").unwrap_or(false),
            bk_mark: Vec::new(),
            bk_stage: 0,
            bk: [[0; 6]; 2],
            bk_net: Vec::new(),
            bk_att: Vec::new(),
            bk_open: false,
            keep_min: match std::env::var("PCBR_KEEP").ok().and_then(|s| s.parse::<usize>().ok()) {
                Some(0) => 0,
                Some(n) => n.max(2),
                None => 0,
            },
            keep_after: std::env::var("PCBR_KEEP_AFTER").ok().and_then(|s| s.parse::<f64>().ok()).unwrap_or(0.0).clamp(0.0, 1.0),
            seeds: Vec::new(),
            wrepair: std::env::var_os("PCBR_WREPAIR").is_some(),
            // set by run_x (PCBR_S3_WALL, PCBR_S3_FAILCAP)
            wall: Wall::default(),
            fail_cap: None,
            // set by run_xz (PCBR_S3_ZPARTIAL)
            zpartial: false,
            zp_zone: Vec::new(),
            zp: [0; 4],
            // set by run_xzp (PCBR_S3_PLANETGT)
            pt: pt::PlaneGt::default(),
            // set by run_xzp (PCBR_S3_LATEKEEP, with PCBR_S3_PLANETGT)
            lk: latekeep::LateKeep::default(),
            fvias: Vec::new(),
            // set by run_xzpse (PCBR_S3_SFSWEEP)
            sfs: false,
            sfs_cap: None,
            sfs_st: [0; SF_N],
            sfs_work: 0.0,
            // set by run_xzpse (PCBR_S3_EARLYFAIL)
            ef: EfMode::Off,
            ef_trig: ef::EF_TRIG,
        };
        // PCBR_S3_FIXJOIN=1 (default off; RESERVE KEEP): pin groups joined by the net's copper in the checker are one
        let fixjoin = std::env::var("PCBR_S3_FIXJOIN").is_ok_and(|v| v == "1");
        for net in 1..b.nets.len() as NetId {
            let mut pads: Vec<PadId> = b.net_pads[net as usize].iter().copied().filter(|&p| sig.iter().any(|&l| b.pads[p as usize].layers & layer_bit(l) != 0)).collect();
            // --only / PCBR_ONLY: route only the listed nets, with only their listed pads as pins
            if let Some(only) = only {
                match only.get(&net) {
                    Some(list) => pads.retain(|p| list.contains(p)),
                    None => continue,
                }
            }
            if pads.len() < 2 {
                continue;
            }
            let mut groups = pin_groups(b, &pads);
            if fixjoin {
                groups = join_by_fixed(chk, net, groups);
            }
            if groups.len() < 2 {
                continue;
            }
            let cls = b.nets[net as usize].cls;
            let prof = vec![None; nl];
            let neck = vec![None; nl];
            let geo = vec![None; nl];
            let geo_neck = vec![None; nl];
            let mut info = NetInfo { net, cls, groups: Vec::new(), prof, neck, geo, geo_neck, vias_ok: false, vias: false, hp: 0, bbox: BBox::EMPTY, vlayers: Vec::new(), plane: false, len_cap: None };
            for &l in &sig {
                info.open_layer(b, l);
            }
            let NetInfo { prof, neck, geo, geo_neck, vlayers, .. } = info;
            let has_via_rule = b.via_rules_of[cls as usize].iter().any(|&i| b.via_rules[i].region == 0);
            let vias = b.nets[net as usize].vcap != 0 && sig.len() >= 2 && has_via_rule;
            let mut bbox = BBox::EMPTY;
            for &p in &pads {
                bbox.add_pt(b.pads[p as usize].pos);
            }
            let hp = (bbox.x1 - bbox.x0) + (bbox.y1 - bbox.y0);
            let groups = groups.into_iter().map(|pads| Group { pads, acc: Vec::new(), bx: (0, 0, 0, 0), alt: Vec::new(), dead: false, acc_dead: Vec::new(), alt_dead: Vec::new(), reach: false }).collect();
            s3.nets.push(NetInfo { net, cls, groups, prof, neck, geo, geo_neck, vias_ok: vias, vias, hp, bbox, vlayers, plane: false, len_cap: None });
        }
        for ni in 0..s3.nets.len() {
            s3.build_access(chk, ni);
        }
        s3.fvias = vec![Vec::new(); s3.nets.len()];
        if chk.drcfix() {
            let mut of_net: HashMap<NetId, usize> = HashMap::new();
            for (ni, info) in s3.nets.iter().enumerate() {
                of_net.insert(info.net, ni);
            }
            for (id, it) in chk.routed.iter() {
                if let (RoutedGeom::Via { .. }, Some(&ni)) = (&it.geom, of_net.get(&it.net)) {
                    s3.fvias[ni].push(id);
                }
            }
        }
        let use_s2 = match std::env::var("PCBR_GLOBAL").ok().as_deref() {
            Some("1") => true,
            Some("0") => false,
            _ => s3.big || s3.auto,
        };
        s3.use_s2 = use_s2 && sig.len() >= 2;
        // auto boards plan S2 only when they switch
        if s3.use_s2 && !s3.auto {
            let t = Instant::now();
            s3.global_plan(chk, m2.4);
            s3.ph[PH_S2] += t.elapsed().as_secs_f64();
        }
        s3.rts = vec![NetRt::default(); s3.nets.len()];
        let n = s3.lat.len();
        let ds = std::env::var("PCBR_DS").map(|v| v == "1").unwrap_or(false);
        s3.dir_states = ds;
        s3.w0 = Some(Worker::new(n, ds));
        if s3.batched && s3.threads > 1 {
            s3.pool = (0..s3.threads).map(|_| Worker::new(n, ds)).collect();
        }
        if s3.plan_memo {
            s3.pm_give();
        }
        s3.zero_hist = vec![0.0; n];
        s3.sref = (0..b.profiles.len() * s3.lat.nl as usize * 2).map(|_| AtomicU8::new(SC_UNK)).collect();
        s3.vref = (0..b.classes.len() * b.spans.len()).map(|_| AtomicU8::new(SC_UNK)).collect();
        // nodes near copper/holes/masks of a net: there the static result of that net differs (own-net
        // exemptions); for every other net it depends only on the profile (class) and is shared.
        {
            let lat = &s3.lat;
            let mut rmax = 0i64;
            for p in &b.profiles {
                rmax = rmax.max(ceil_half(p.width));
            }
            for v in &b.via_rules {
                rmax = rmax.max(ceil_half(v.dia));
            }
            let reach = b.max_clr + rmax + 2 * lat.pitch;
            // per node the (up to two) nets with statics within reach; NEAR_MANY in slot 1 = three or more
            let mut near = vec![[0u32; 2]; n];
            for s in &b.statics {
                if s.net == 0 {
                    continue;
                }
                let bb = s.shape.bbox().inflate(reach);
                let ix0 = lat.floor_ix(bb.x0).max(0);
                let iy0 = lat.floor_iy(bb.y0).max(0);
                let ix1 = (lat.floor_ix(bb.x1) + 1).min(lat.nx as i64 - 1);
                let iy1 = (lat.floor_iy(bb.y1) + 1).min(lat.ny as i64 - 1);
                for l in 0..lat.nl {
                    if s.layers & layer_bit(l) == 0 {
                        continue;
                    }
                    for iy in iy0..=iy1 {
                        for ix in ix0..=ix1 {
                            let e = &mut near[lat.node(l, ix as u32, iy as u32) as usize];
                            if e[0] == s.net || e[1] == s.net || e[1] == NEAR_MANY {
                                continue;
                            }
                            if e[0] == 0 {
                                e[0] = s.net;
                            } else if e[1] == 0 {
                                e[1] = s.net;
                            } else {
                                e[1] = NEAR_MANY;
                            }
                        }
                    }
                }
            }
            s3.near = near;
            // clear raster: no static item of any net (copper, hole, mask, edge, keepout), no rule region
            // and no outline edge within `reach`, and inside the outline. A move or via starting at a clear
            // node then sees no obstacle, and its rules are those of region 0, which depend only on
            // (profile, layer) or (class, span): one checker verdict per such key decides all of them
            // (sref / vref). Boards with custom pair rules (CRULE) keep the per-move checker calls.
            let use_clear = b.nbits == 0 && std::env::var("PCBR_NOCLEAR").is_err() && (b.outline.is_empty() || !b.edges.is_empty());
            // two rasters with their own reach. Segment moves (to an 8-neighbour, length <= 1.415 pitch):
            // the checker can only find a static within max_clr + 1 of the track copper (w/2 around the
            // segment), so dist(static, from) > max_clr + w/2 + 1.5 pitch + 2 rules it out. Vias at the
            // node: copper (and hole) within dia/2 of it, so max_clr + dia/2 + pitch/2 + 2.
            let mut wmax = 0i64;
            for p in &b.profiles {
                wmax = wmax.max(ceil_half(p.width));
            }
            let mut vmax = 0i64;
            for v in &b.via_rules {
                vmax = vmax.max(ceil_half(v.dia));
            }
            let legacy = std::env::var_os("PCBR_CLEAR1").is_some();
            let reach_t = if legacy { reach } else { (b.max_clr + wmax + 3 * lat.pitch / 2 + 2).min(reach) };
            let reach_v = if legacy { reach } else { (b.max_clr + vmax + lat.pitch / 2 + 2).min(reach) };
            let nth = s3.threads.max(1);
            let build = |reach: i64| -> NodeBits {
                let mut blocked = NodeBits::new(n);
                let mark = |blocked: &mut NodeBits, bb: BBox, layers: LayerSet| {
                    let ix0 = lat.floor_ix(bb.x0).max(0);
                    let iy0 = lat.floor_iy(bb.y0).max(0);
                    let ix1 = (lat.floor_ix(bb.x1) + 1).min(lat.nx as i64 - 1);
                    let iy1 = (lat.floor_iy(bb.y1) + 1).min(lat.ny as i64 - 1);
                    if ix0 > ix1 || iy0 > iy1 {
                        return;
                    }
                    for l in 0..lat.nl {
                        if layers & layer_bit(l) == 0 {
                            continue;
                        }
                        for iy in iy0..=iy1 {
                            for ix in ix0..=ix1 {
                                blocked.set(lat.node(l, ix as u32, iy as u32), true);
                            }
                        }
                    }
                };
                let mut large: Vec<(usize, (i64, i64, i64, i64), i64)> = Vec::new();
                for (si, s) in b.statics.iter().enumerate() {
                    let bb = s.shape.bbox().inflate(reach);
                    let cells = ((bb.x1 - bb.x0) / lat.pitch + 1) * ((bb.y1 - bb.y0) / lat.pitch + 1);
                    if cells <= CLEAR_BOX_CELLS {
                        mark(&mut blocked, bb, s.layers);
                        continue;
                    }
                    // large items (long diagonal outline edges, big polygons): only the nodes within
                    // reach of the copper itself, dist(node, core) <= r + reach, not the whole box
                    if (0..lat.nl).all(|l| s.layers & layer_bit(l) == 0) {
                        continue;
                    }
                    let t = s.shape.radius() + reach;
                    let ix0 = lat.floor_ix(bb.x0).max(0);
                    let iy0 = lat.floor_iy(bb.y0).max(0);
                    let ix1 = (lat.floor_ix(bb.x1) + 1).min(lat.nx as i64 - 1);
                    let iy1 = (lat.floor_iy(bb.y1) + 1).min(lat.ny as i64 - 1);
                    if ix0 > ix1 || iy0 > iy1 {
                        continue;
                    }
                    // column strips of >= 64 columns, up to 4 per thread
                    let w = ix1 - ix0 + 1;
                    let k = (w / 64).clamp(1, 4 * nth as i64);
                    for j in 0..k {
                        large.push((si, (ix0 + w * j / k, iy0, ix0 + w * (j + 1) / k - 1, iy1), t));
                    }
                }
                // the large items' strips on the threads, each into its own raster (the union is the same
                // whatever the thread count)
                if !large.is_empty() {
                    let parts: Vec<NodeBits> = std::thread::scope(|sc| {
                        let hs: Vec<_> = (0..nth)
                            .map(|tid| {
                                let large = &large;
                                sc.spawn(move || {
                                    let mut nb = NodeBits::new(n);
                                    for (i, &(si, bx, t)) in large.iter().enumerate() {
                                        if i % nth == tid {
                                            let s = &b.statics[si];
                                            mark_near(lat, &mut nb, &s.shape.core(), t, s.layers, bx);
                                        }
                                    }
                                    nb
                                })
                            })
                            .collect();
                        hs.into_iter().map(|h| h.join().unwrap()).collect()
                    });
                    for p in &parts {
                        blocked.or_with(p);
                    }
                }
                for r in b.regions.iter().skip(1) {
                    for bb in &r.bboxes {
                        mark(&mut blocked, bb.inflate(reach), r.layers);
                    }
                }
                let mut clear = NodeBits::new(n);
                // runs of unblocked nodes along a row cannot cross the outline (its edges are statics):
                // one containment test per run, checked at both ends
                for l in 0..lat.nl {
                    for iy in 0..lat.ny {
                        let mut ix = 0u32;
                        while ix < lat.nx {
                            if blocked.get(lat.node(l, ix, iy)) {
                                ix += 1;
                                continue;
                            }
                            let s = ix;
                            while ix < lat.nx && !blocked.get(lat.node(l, ix, iy)) {
                                ix += 1;
                            }
                            let e = ix - 1;
                            let a_in = b.inside_outline(lat.pos(s, iy));
                            let b_in = b.inside_outline(lat.pos(e, iy));
                            for jx in s..=e {
                                let inside = if a_in == b_in { a_in } else { b.inside_outline(lat.pos(jx, iy)) };
                                if inside {
                                    clear.set(lat.node(l, jx, iy), true);
                                }
                            }
                        }
                    }
                }
                clear
            };
            if use_clear {
                s3.clear = build(reach_t);
                s3.clear_via = if reach_v == reach_t { s3.clear.clone() } else { build(reach_v) };
            }
            let mut used = vec![false; b.profiles.len()];
            for ni in &s3.nets {
                for p in ni.prof.iter().chain(ni.neck.iter()).flatten() {
                    used[*p as usize] = true;
                }
            }
            s3.shared = used.iter().map(|&u| if u { MoveCache::new(n) } else { MoveCache::default() }).collect();
            let mut vcls = vec![false; b.classes.len()];
            for ni in &s3.nets {
                if ni.vias {
                    vcls[ni.cls as usize] = true;
                }
            }
            s3.shared_via = vcls.iter().map(|&u| if u { ViaCache::new(b.spans.len(), lat.nxy() as usize) } else { ViaCache::default() }).collect();
        }
        let nxy = s3.lat.nxy() as usize;
        let nspans = b.spans.len();
        s3.caches = s3
            .nets
            .iter()
            .map(|ni| NetCache {
                mc: MoveCache::new(n),
                mcn: if ni.neck.iter().any(|x| x.is_some()) { MoveCache::new(n) } else { MoveCache::default() },
                vc: if ni.vias { ViaCache::new(nspans, nxy) } else { ViaCache::default() },
            })
            .collect();
        s3
    }

    /// S2 (global.rs) over the nets' pin groups; opens the plane layers S2 opened (profiles, via layers)
    /// and keeps each net's guide as corridor bitsets.
    fn global_plan(&mut self, chk: &Checker, budget_s: f64) {
        let b = &chk.board;
        let lat = &self.lat.clone();
        let sig = b.signal_layers();
        // the empty planes (empty_plane) that a via span reaches from every signal layer, in stack order (ARCH 搂4.3:
        // lowest zone coverage first)
        let planes: Vec<LayerId> = (0..b.layers.len() as LayerId).filter(|&l| empty_plane(b, l as usize)).filter(|&l| sig.iter().all(|&s| self.span_of[s as usize][l as usize].is_some())).collect();
        // reference track: the narrowest w + c over the nets' profiles
        let mut wc_ref = (i64::MAX, 0i64, 0i64);
        let wc_of = |ni: &NetInfo| -> Option<(i64, i64)> {
            let p = sig.iter().find_map(|&l| ni.prof[l as usize])?;
            let pr = &b.profiles[p as usize];
            Some((pr.width, pr.clr))
        };
        for ni in &self.nets {
            if let Some((w, c)) = wc_of(ni) {
                if w + c < wc_ref.0 {
                    wc_ref = (w + c, w, c);
                }
            }
        }
        if wc_ref.0 == i64::MAX {
            return;
        }
        // plane nets: on a board with zone-less plane layers, the nets with many pin groups route on the
        // planes like the human's power/ground copper (ARCH 搂4.2 replacement while there is no zone)
        let plane_pins: usize = std::env::var("PCBR_PLANE_PINS").ok().and_then(|s| s.parse().ok()).unwrap_or(PLANE_PINS);
        if !planes.is_empty() && plane_pins > 0 {
            for ni in self.nets.iter_mut() {
                ni.plane = ni.vias_ok && ni.groups.len() >= plane_pins;
            }
        }
        let gnets: Vec<GNetIn> = self
            .nets
            .iter()
            .map(|ni| {
                let pins = ni
                    .groups
                    .iter()
                    .filter(|g| !g.acc.is_empty())
                    .map(|g| {
                        let mut ls: Vec<LayerId> = g.acc.iter().map(|a| lat.layer_of(a.node)).collect();
                        ls.sort_unstable();
                        ls.dedup();
                        ((g.bx.0 + g.bx.2) / 2, (g.bx.1 + g.bx.3) / 2, ls)
                    })
                    .collect();
                let demand = wc_of(ni).map(|(w, c)| (((w + c) as f64 / wc_ref.0 as f64).round() as u16).max(1)).unwrap_or(1);
                GNetIn { pins, demand, vias: ni.vias_ok, plane: ni.plane }
            })
            .collect();
        let lambda_nm = self.via_cost as f64 * lat.pitch as f64;
        // S2 ends on its own iteration cap; its wall budget is only a backstop (x4), so that the guides
        // do not depend on the machine load
        let gs = crate::global::plan(chk, lat, &gnets, &sig, &planes, wc_ref.1, wc_ref.2, lambda_nm, budget_s * 4.0);
        if gs.timed_out {
            // S2 stopped on its wall budget with overflow left: the guides, and so the routes, depend on the load
            self.backstop.store(true, Relaxed);
        }
        let nl = lat.nl as usize;
        let n = gs.ncells();
        if let Some(path) = std::env::var_os("PCBR_S2DUMP") {
            // diagnostics (open-net census): grid, per-cell overflow, per-net guide cells and overflow
            use std::fmt::Write as _;
            let o = lat.pos(0, 0);
            let mut s = String::new();
            let _ = write!(s, "{{\"gsz\":{},\"pitch\":{},\"ox\":{},\"oy\":{},\"gx\":{},\"gy\":{},\"iterations\":{},\"overflow\":{},\"cell_over\":[", gs.gsz, lat.pitch, o.x, o.y, gs.gx, gs.gy, gs.iterations, gs.overflow);
            for (i, v) in gs.cell_over.iter().enumerate() {
                let _ = write!(s, "{}{:.2}", if i > 0 { "," } else { "" }, v);
            }
            s.push_str("],\"nets\":[");
            for (ni, info) in self.nets.iter().enumerate() {
                let mut cells: Vec<usize> = Vec::new();
                if let Some(w) = gs.bits.get(ni) {
                    for l in 0..nl {
                        for c in 0..n {
                            let k = l * n + c;
                            if w[k >> 6] & (1u64 << (k & 63)) != 0 {
                                cells.push(c);
                            }
                        }
                    }
                }
                cells.sort_unstable();
                cells.dedup();
                let name = b.nets[info.net as usize].name.replace('\\', "\\\\").replace('"', "\\\"");
                let _ = write!(s, "{}{{\"net\":{},\"name\":\"{}\",\"over\":{:.2},\"cells\":{:?}}}", if ni > 0 { "," } else { "" }, info.net, name, gs.net_over.get(ni).copied().unwrap_or(0.0), cells);
            }
            s.push_str("]}\n");
            let _ = std::fs::write(path, s);
        }
        let any_plane = self.nets.iter().any(|ni| ni.plane);
        // PCBR_OPEN_PLANES (experiment): every zone-less plane layer is open to every net
        let open_all = std::env::var_os("PCBR_OPEN_PLANES").is_some();
        for &l in &planes {
            let for_all = gs.opened.contains(&l) || open_all;
            if !for_all && !any_plane {
                continue;
            }
            for ni in self.nets.iter_mut() {
                if for_all || ni.plane {
                    ni.open_layer(b, l);
                }
            }
            self.via_layers.push(l);
        }
        self.via_layers.sort_unstable();
        self.opened = gs.opened.clone();
        let cx: Vec<u32> = (0..lat.nx as i64).map(|ix| ((ix / gs.gsz) as usize).min(gs.gx - 1) as u32).collect();
        let cy: Vec<u32> = (0..lat.ny as i64).map(|iy| (((iy / gs.gsz) as usize).min(gs.gy - 1) * gs.gx) as u32).collect();
        let to_lat = |bx: (i64, i64, i64, i64)| (bx.0 * gs.gsz, bx.1 * gs.gsz, ((bx.2 + 1) * gs.gsz - 1).min(lat.nx as i64 - 1), ((bx.3 + 1) * gs.gsz - 1).min(lat.ny as i64 - 1));
        let mut gd = GuideData {
            cx,
            cy,
            ncells: n as u32,
            g1: Vec::new(),
            g3: Vec::new(),
            w1: Vec::new(),
            w3: Vec::new(),
            inside: vec![1.0; nl],
            out: (0..nl).map(|l| if planes.contains(&(l as LayerId)) { GUIDE_OUT * PLANE_OUT } else { GUIDE_OUT }).collect(),
            in_plane: (0..nl).map(|l| if planes.contains(&(l as LayerId)) { 1.0 } else { PLANE_NET_SIG }).collect(),
            out_plane: (0..nl).map(|l| if planes.contains(&(l as LayerId)) { GUIDE_OUT } else { GUIDE_OUT * PLANE_NET_SIG }).collect(),
        };
        let mut guided = 0;
        for ni in 0..self.nets.len() {
            let (g1, b1) = gs.dilate(ni, nl, 1);
            if b1.0 == i64::MAX {
                gd.g1.push(Vec::new());
                gd.g3.push(Vec::new());
                gd.w1.push((0, 0, 0, 0));
                gd.w3.push((0, 0, 0, 0));
                continue;
            }
            guided += 1;
            let (g3, b3) = gs.dilate(ni, nl, 3);
            gd.g1.push(g1);
            gd.g3.push(g3);
            gd.w1.push(to_lat(b1));
            gd.w3.push(to_lat(b3));
        }
        self.s2_stats = vec![
            ("s2_gcells", format!("{}x{}", gs.gx, gs.gy)),
            ("s2_gsz", gs.gsz.to_string()),
            ("s2_iterations", gs.iterations.to_string()),
            ("s2_overflow0", gs.overflow0.to_string()),
            ("s2_overflow", gs.overflow.to_string()),
            ("s2_vias", gs.vias.to_string()),
            ("s2_wl_mm", format!("{:.0}", gs.wl_cells as f64 * (gs.gsz * lat.pitch) as f64 / 1e6)),
            ("s2_seconds", format!("{:.3}", gs.seconds)),
            ("s2_layer_mm", format!("{:?}", gs.layer_wl.iter().map(|&c| (c as f64 * (gs.gsz * lat.pitch) as f64 / 1e6).round() as i64).collect::<Vec<_>>()).replace(' ', "")),
            ("s2_guided_nets", guided.to_string()),
            ("s2_opened", format!("{:?}", gs.opened).replace(' ', "")),
        ];
        self.gd = Some(gd);
    }

    /// Access candidates of every pin group: lattice nodes inside the pad copper (cost 0), and nodes
    /// reachable from the pad centre by a one- or two-segment octilinear stub within ACCESS_REACH pitches
    /// of the pad (exact static test; routed conflicts are evaluated at search time).
    fn build_access(&mut self, chk: &Checker, ni: usize) {
        let b = &chk.board;
        let lat = &self.lat;
        let p = lat.pitch;
        let info = &self.nets[ni];
        let net = info.net;
        let lvl2 = self.neck_fixed >= 2;
        let mut out: Vec<(Vec<Access>, Vec<(usize, Access)>, (i64, i64, i64, i64))> = Vec::new();
        for g in &info.groups {
            let mut acc: Vec<Access> = Vec::new();
            // per acc entry: PCBR_NECK_FIXED=2, the node's neck stub beside a default-profile stub
            let mut alts: Vec<Option<Access>> = Vec::new();
            let mut seen: HashMap<u32, usize> = HashMap::new();
            for &pid in &g.pads {
                let pad = &b.pads[pid as usize];
                for l in 0..b.layers.len() as LayerId {
                    // access only on the pad's connection layers (PW-679 0551 J10, 0422 SMA_E1, 0279 J1:
                    // B.Cu tracks into "*.Cu" connector pads that KiCad connects on F.Cu only)
                    if crate::opt::topo::conn_layers(pad) & layer_bit(l) == 0 {
                        continue;
                    }
                    let profs: Vec<ProfId> = [info.prof[l as usize], info.neck[l as usize]].iter().flatten().copied().collect();
                    if profs.is_empty() {
                        continue;
                    }
                    let shapes: Vec<&Shape> = pad.cu.iter().map(|&s| &b.statics[s as usize]).filter(|s| s.layers & layer_bit(l) != 0).map(|s| &s.shape).collect();
                    if shapes.is_empty() {
                        continue;
                    }
                    let mut bb = BBox::EMPTY;
                    for s in &shapes {
                        bb = bb.union(&s.bbox());
                    }
                    let c = pad.pos;
                    let c_in = shapes.iter().any(|s| inside(c, s, INSIDE_MARGIN));
                    let reach = ACCESS_REACH * p;
                    let ix0 = lat.floor_ix(bb.x0 - reach).max(0);
                    let iy0 = lat.floor_iy(bb.y0 - reach).max(0);
                    let ix1 = (lat.floor_ix(bb.x1 + reach) + 1).min(lat.nx as i64 - 1);
                    let iy1 = (lat.floor_iy(bb.y1 + reach) + 1).min(lat.ny as i64 - 1);
                    for iy in iy0..=iy1 {
                        for ix in ix0..=ix1 {
                            let q = lat.pos(ix as u32, iy as u32);
                            let node = lat.node(l, ix as u32, iy as u32);
                            if shapes.iter().any(|s| inside(q, s, INSIDE_MARGIN)) {
                                let a = Access { node, cost: 0.0, segs: Vec::new(), prof: profs[0] };
                                match seen.get(&node) {
                                    Some(&k) => {
                                        acc[k] = a;
                                        alts[k] = None;
                                    }
                                    None => {
                                        seen.insert(node, acc.len());
                                        acc.push(a);
                                        alts.push(None);
                                    }
                                }
                                continue;
                            }
                            if !c_in {
                                continue;
                            }
                            if let Some(&k) = seen.get(&node) {
                                if acc[k].cost == 0.0 {
                                    continue;
                                }
                            }
                            let mut best: Option<Access> = None;
                            for &pf in &profs {
                                for diag_first in [false, true] {
                                    let segs = dogleg(c, q, diag_first);
                                    if segs.is_empty() {
                                        continue;
                                    }
                                    let len: f64 = segs.iter().map(|&(a, b)| crate::length::seg_len(a, b)).sum();
                                    let cost = (len / p as f64) as f32 + 0.2 + if segs.len() > 1 { 0.3 } else { 0.0 };
                                    if best.as_ref().map(|x| cost >= x.cost).unwrap_or(false) {
                                        continue;
                                    }
                                    if segs.iter().all(|&(a, bq)| chk.segment_static_ok(pf, l, a, bq, net)) {
                                        best = Some(Access { node, cost, segs, prof: pf });
                                    }
                                }
                                if best.is_some() {
                                    break;
                                }
                            }
                            if let Some(a) = best {
                                let set = match seen.get(&node) {
                                    Some(&k) => {
                                        if a.cost < acc[k].cost {
                                            acc[k] = a;
                                            Some(k)
                                        } else {
                                            None
                                        }
                                    }
                                    None => {
                                        seen.insert(node, acc.len());
                                        acc.push(a);
                                        alts.push(None);
                                        Some(acc.len() - 1)
                                    }
                                };
                                if let Some(k) = set {
                                    alts[k] = None;
                                    // PCBR_NECK_FIXED=2: beside a default-profile stub, the cheapest statically
                                    // legal neck dogleg to the same node. The neck's static test keeps it inside
                                    // the S0 neck row's region and width window (A20)
                                    if let (true, Some(np)) = (lvl2, info.neck[l as usize]) {
                                        if info.prof[l as usize] == Some(acc[k].prof) && np != acc[k].prof {
                                            let mut nb: Option<Access> = None;
                                            for diag_first in [false, true] {
                                                let segs = dogleg(c, q, diag_first);
                                                if segs.is_empty() {
                                                    continue;
                                                }
                                                let len: f64 = segs.iter().map(|&(a, b)| crate::length::seg_len(a, b)).sum();
                                                let cost = (len / p as f64) as f32 + 0.2 + if segs.len() > 1 { 0.3 } else { 0.0 };
                                                if nb.as_ref().map(|x| cost >= x.cost).unwrap_or(false) {
                                                    continue;
                                                }
                                                if segs.iter().all(|&(a, bq)| chk.segment_static_ok(np, l, a, bq, net)) {
                                                    nb = Some(Access { node, cost, segs, prof: np });
                                                }
                                            }
                                            alts[k] = nb;
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            let mut bx = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
            for a in &acc {
                let (x, y) = lat.xy_of(a.node);
                bx = (bx.0.min(x as i64), bx.1.min(y as i64), bx.2.max(x as i64), bx.3.max(y as i64));
            }
            let alt: Vec<(usize, Access)> = alts.into_iter().enumerate().filter_map(|(k, a)| a.map(|a| (k, a))).collect();
            out.push((acc, alt, bx));
        }
        for (g, (acc, alt, bx)) in self.nets[ni].groups.iter_mut().zip(out) {
            g.acc = acc;
            g.alt = alt;
            g.bx = bx;
        }
    }

    /// Add the off-lattice escape stubs to every pin group of net ni; returns the number of new or
    /// cheaper candidates.
    fn augment_access(&mut self, chk: &Checker, ni: usize) -> usize {
        let mut added = 0;
        for gi in 0..self.nets[ni].groups.len() {
            // PCBR_S3_WALL: a dead group stays dead for the run (no later search aims at it)
            if self.nets[ni].groups[gi].dead {
                continue;
            }
            let extra = escape_access(chk, &self.lat, &self.nets[ni], &self.nets[ni].groups[gi]);
            let lat = &self.lat;
            let g = &mut self.nets[ni].groups[gi];
            let mut seen: HashMap<u32, usize> = g.acc.iter().enumerate().map(|(i, a)| (a.node, i)).collect();
            for a in extra {
                match seen.get(&a.node) {
                    Some(&k) => {
                        if a.cost < g.acc[k].cost {
                            g.acc[k] = a;
                            added += 1;
                        }
                    }
                    None => {
                        seen.insert(a.node, g.acc.len());
                        g.acc.push(a);
                        added += 1;
                    }
                }
            }
            let mut bx = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
            for a in &g.acc {
                let (x, y) = lat.xy_of(a.node);
                bx = (bx.0.min(x as i64), bx.1.min(y as i64), bx.2.max(x as i64), bx.3.max(y as i64));
            }
            g.bx = bx;
        }
        added
    }

    // ------------------------------------------------------------------ commit / rip

    fn commit_piece(&mut self, chk: &mut Checker, ni: usize, pc: Piece) {
        let net = self.nets[ni].net;
        let id = match &pc {
            Piece::Seg { layer, a, b, prof, .. } => {
                let neck = self.nets[ni].neck[*layer as usize] == Some(*prof) && self.nets[ni].prof[*layer as usize] != Some(*prof);
                chk.add_segment(*prof, *layer, *a, *b, net, if neck { "N" } else { "-" })
            }
            Piece::Via { p, span, .. } => match chk.add_via(*span, *p, net, "-") {
                Some(id) => id,
                None => return,
            },
        };
        if self.owner.len() <= id as usize {
            self.owner.resize(id as usize + 1, NO_OWNER);
        }
        self.owner[id as usize] = ni as u32;
        let rt = &mut self.rts[ni];
        rt.pieces.push(pc);
        rt.items.push(id);
    }

    fn rip(&mut self, chk: &mut Checker, ni: usize) {
        // PCBR_S3_BATCHKEEP: a net bk_keep_time restored is ripped after negotiation: its last rip's stage (bk_stats)
        if let Some(&m) = self.bk_mark.get(ni) {
            if m > 0 && self.bk_stage > 0 {
                self.bk_net[m as usize - 1].last = self.bk_stage;
            }
        }
        if let Some(s) = self.seeds.get_mut(ni) {
            *s = None;
        }
        let rt = std::mem::take(&mut self.rts[ni]);
        for id in rt.items {
            chk.remove(id);
            if (id as usize) < self.owner.len() {
                self.owner[id as usize] = NO_OWNER;
            }
        }
    }

    fn snapshot(&self, ni: usize) -> NetRt {
        self.rts[ni].clone()
    }

    fn restore(&mut self, chk: &mut Checker, ni: usize, snap: NetRt) {
        self.rip(chk, ni);
        for pc in snap.pieces {
            self.commit_piece(chk, ni, pc);
        }
        self.rts[ni].keep = snap.keep;
        self.rts[ni].complete = snap.complete;
        self.rts[ni].reason = snap.reason;
        self.rts[ni].released = snap.released;
        self.rts[ni].pt_vias = snap.pt_vias;
        self.rts[ni].fv_join = snap.fv_join;
    }

    /// Append a found path (plus the access stubs at both ends) to a plan of net pieces.
    #[allow(clippy::too_many_arguments)]
    fn plan_path(&self, chk: &Checker, ni: usize, plan: &mut NetRt, own_vias: &mut Vec<(Pt, SpanId, i64, i64)>, f: &Found, src: Option<&Access>, tgt: Option<&Access>) {
        let lat = &self.lat;
        let first = f.nodes[0];
        let last = *f.nodes.last().unwrap();
        plan.keep.push((lat.layer_of(first), lat.node_pos(first)));
        plan.keep.push((lat.layer_of(last), lat.node_pos(last)));
        for acc in [src, tgt].into_iter().flatten() {
            let l = lat.layer_of(acc.node);
            for &(a, b) in &acc.segs {
                plan.keep.push((l, a));
                plan.keep.push((l, b));
                plan.pieces.push(Piece::Seg { layer: l, a, b, prof: acc.prof, nodes: vec![acc.node] });
            }
        }
        // lattice moves: runs of equal direction, layer and profile, chunked
        let n = f.nodes.len();
        let mut i = 1;
        while i < n {
            let a = f.nodes[i - 1];
            let b = f.nodes[i];
            if f.profs[i] == u32::MAX && lat.layer_of(a) != lat.layer_of(b) {
                let p = lat.node_pos(a);
                let (l1, l2) = (lat.layer_of(a), lat.layer_of(b));
                if let Some(span) = self.span_of[l1 as usize][l2 as usize] {
                    plan.keep.push((l1, p));
                    plan.keep.push((l2, p));
                    // DRCFIX: the move goes through a fixed via of the net (Orc::via_eval): no second drill there
                    let fv = self.fvias.get(ni).map(|v| v.as_slice()).unwrap_or(&[]);
                    if !fv.is_empty() && chk.coloc_same_net(self.nets[ni].net, span, p, l1, l2, Some(fv)) == Some(true) {
                        // (with PCBR_S3_PLANETGT) the plane-aware count still sees the layer change (fv_join)
                        if self.pt_mode(ni) {
                            plan.fv_join.push((p, span, a, b));
                        }
                        i += 1;
                        continue;
                    }
                    plan.pieces.push(Piece::Via { p, span, nodes: vec![a, b] });
                    if let Some(r) = chk.via_rule(self.nets[ni].net, span, p) {
                        own_vias.push((p, span, ceil_half(chk.via_pad_r(self.nets[ni].net, span, p, r).1), r.h2h));
                    }
                }
                i += 1;
                continue;
            }
            let prof = f.profs[i];
            let d = (b as i64) - (a as i64);
            let mut j = i;
            let mut nodes = vec![a, b];
            while j + 1 < n && nodes.len() <= CHUNK {
                let c = f.nodes[j];
                let e = f.nodes[j + 1];
                if f.profs[j + 1] != prof || (e as i64) - (c as i64) != d || lat.layer_of(e) != lat.layer_of(c) {
                    break;
                }
                nodes.push(e);
                j += 1;
            }
            let l = lat.layer_of(a);
            let pa = lat.node_pos(a);
            let pb = lat.node_pos(*nodes.last().unwrap());
            plan.pieces.push(Piece::Seg { layer: l, a: pa, b: pb, prof, nodes });
            i = j + 1;
        }
    }

    /// Commit a plan as the pieces of net ni (which must be ripped).
    fn commit_plan(&mut self, chk: &mut Checker, ni: usize, plan: NetRt) {
        if let Some(s) = self.seeds.get_mut(ni) {
            *s = None;
        }
        for pc in plan.pieces {
            self.commit_piece(chk, ni, pc);
        }
        let rt = &mut self.rts[ni];
        rt.keep.extend(plan.keep);
        rt.complete = plan.complete;
        rt.reason = plan.reason;
        rt.released = plan.released;
        rt.pt_vias.extend(plan.pt_vias);
        rt.fv_join.extend(plan.fv_join);
        // PCBR_S3_LATEKEEP: the plan's work, for the negotiation passes after it
        if self.lk.on {
            self.lk_work(ni, plan.work, plan.xs);
        }
    }

    // ------------------------------------------------------------------ routing one net

    /// Source/target endpoints of every pin group with their current cost (stub length + conflicts).
    #[allow(clippy::too_many_arguments)]
    /// `cache`: per group, its endpoints (the committed state does not change while a net is planned).
    fn endpoints(&self, buf: &mut Vec<ItemId>, cnt: &mut SegCnt, chk: &Checker, ni: usize, conn: &[bool], want: &[bool], strict: bool, pres: f32, cache: &mut [Option<Vec<Endpoint>>], sources: &mut Vec<Endpoint>, targets: &mut Vec<Endpoint>, hboxes: &mut Vec<(i64, i64, i64, i64)>, uc: Uc) {
        let info = &self.nets[ni];
        for (gi, g) in info.groups.iter().enumerate() {
            if !conn[gi] && !want[gi] {
                continue;
            }
            if cache[gi].is_none() {
                let mut v = Vec::new();
                self.group_endpoints(buf, cnt, chk, ni, gi, strict, pres, &mut v, uc);
                cache[gi] = Some(v);
            }
            let eps = cache[gi].as_ref().unwrap();
            if conn[gi] {
                sources.extend_from_slice(eps);
            } else {
                targets.extend_from_slice(eps);
                hboxes.push(g.bx);
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn group_endpoints(&self, buf: &mut Vec<ItemId>, cnt: &mut SegCnt, chk: &Checker, ni: usize, gi: usize, strict: bool, pres: f32, out: &mut Vec<Endpoint>, uc: Uc) {
        let lat = &self.lat;
        let owner = &self.owner;
        let info = &self.nets[ni];
        {
            let g = &info.groups[gi];
            let na = g.acc.len();
            let mut ak = 0usize;
            for (ai, acc) in g.acc.iter().enumerate() {
                let mut c = acc.cost;
                if !acc.segs.is_empty() {
                    let l = lat.layer_of(acc.node);
                    let geo = if info.prof[l as usize] == Some(acc.prof) { info.geo[l as usize] } else { info.geo_neck[l as usize] };
                    let Some(geo) = geo else { continue };
                    match stub_conf(chk, owner, buf, cnt, info.net, info.cls, l, &acc.segs, &geo, acc.prof, uc) {
                        Ok(n) => {
                            if strict && n > 0 {
                                continue;
                            }
                            c += pres * n as f32;
                        }
                        // PCBR_NECK_FIXED=2: the default-profile stub hits fixed copper (`--pre`); the node's neck
                        // stub is tried in its place. Locked and own-net hits stay hard
                        Err(Hard::Fixed) if !g.alt.is_empty() && info.prof[l as usize] == Some(acc.prof) => {
                            while ak < g.alt.len() && g.alt[ak].0 < ai {
                                ak += 1;
                            }
                            let (Some((_, alt)), Some(gn)) = (g.alt.get(ak).filter(|x| x.0 == ai), info.geo_neck[l as usize]) else { continue };
                            let ti = na + ak;
                            if ti > 0xffff {
                                continue;
                            }
                            if let Ok(n) = stub_conf(chk, owner, buf, cnt, info.net, info.cls, l, &alt.segs, &gn, alt.prof, uc) {
                                if !(strict && n > 0) {
                                    out.push(Endpoint { node: alt.node, cost: alt.cost + pres * n as f32, tag: ((gi as u32) << 16) | ti as u32 });
                                }
                            }
                            continue;
                        }
                        Err(_) => continue,
                    }
                }
                out.push(Endpoint { node: acc.node, cost: c, tag: ((gi as u32) << 16) | ai as u32 });
            }
        }
    }

    /// Plan net ni from scratch against the committed copper of the other nets (read-only): tree growth,
    /// one search per pin group. Returns the pieces (not committed), completeness and the reason.
    fn plan_net(&self, w: &mut Worker, chk: &Checker, ni: usize, strict: bool, pres: f32) -> NetRt {
        let tn = Instant::now();
        let s0 = (w.st.searches, w.st.pops);
        w.u0 = work_s(&w.st);
        w.x0 = w.st.segr[7];
        // PCBR_S3_PLANMEMO: one memo for every search of this plan (the committed copper does not change while it runs)
        let pm = self.plan_memo && w.memo.is_some();
        if pm {
            if let Some(m) = w.memo.as_mut() {
                m.next();
            }
            w.pm = true;
        }
        let mut plan = if self.chku { crate::check::with_units(|c| self.plan_net_x(w, chk, ni, strict, pres, Uc(Some(c)))) } else { self.plan_net_x(w, chk, ni, strict, pres, Uc(None)) };
        // PCBR_LENCAP (ITEM11_B.md A1): outside negotiation (strict, repair, fix, the via pass) a capped net whose
        // plan fails is planned once more without its ceiling, so the ceiling alone never opens a net
        if !plan.complete && !self.in_negotiate && self.nets[ni].len_cap.is_some() {
            w.nocap = true;
            // PCBR_S3_PLANMEMO: a new plan (its own vias start empty again)
            if pm {
                if let Some(m) = w.memo.as_mut() {
                    m.next();
                }
            }
            plan = if self.chku { crate::check::with_units(|c| self.plan_net_x(w, chk, ni, strict, pres, Uc(Some(c)))) } else { self.plan_net_x(w, chk, ni, strict, pres, Uc(None)) };
            w.nocap = false;
            plan.released = true;
            self.lencap_x.fetch_add(1, Relaxed);
            eprintln!("LENCAPX {} {} strict {} ok {}", self.nets[ni].net, chk.board.nets[self.nets[ni].net as usize].name, strict as u8, plan.complete as u8);
        }
        w.pm = false;
        plan.work = work_s(&w.st) - w.u0;
        plan.xs = (w.st.segr[7] - w.x0) as f64 * W_U;
        if std::env::var_os("PCBR_NETTIME").is_some() {
            eprintln!("nettime net {} groups {} searches {} pops {} s {:.3} ok {} t {:.1}", self.nets[ni].net, self.nets[ni].groups.len(), w.st.searches - s0.0, w.st.pops - s0.1, tn.elapsed().as_secs_f64(), plan.complete, self.elapsed());
        }
        plan
    }

    fn plan_net_x(&self, w: &mut Worker, chk: &Checker, ni: usize, strict: bool, pres: f32, uc: Uc) -> NetRt {
        // PCBR_S3_EARLYFAIL: a closed pocket is kept for one plan (the committed copper does not change while it runs)
        if self.ef != EfMode::Off {
            w.ef.reset();
        }
        // PCBR_S3_PLANETGT: a plane-mode net joins its pin groups to its plane (detail\pt.rs)
        if self.pt_mode(ni) {
            return self.pt_plan(w, chk, ni, strict, pres, uc);
        }
        let mut plan = NetRt::default();
        let mut own_vias: Vec<(Pt, SpanId, i64, i64)> = Vec::new();
        let ng = self.nets[ni].groups.len();
        let mut conn = vec![false; ng];
        // start from the group with the fewest access candidates (hardest pin first)
        let start = (0..ng).filter(|&g| !self.nets[ni].groups[g].acc.is_empty()).min_by_key(|&g| self.nets[ni].groups[g].acc.len());
        let Some(start) = start else {
            plan.reason = "no-access";
            return plan;
        };
        // PCBR_KEEP: grow from the net's kept copper (main component = tree, the others = targets)
        let seed = self.seeds.get(ni).and_then(|s| s.as_ref());
        let mut tree: Vec<u32> = Vec::new();
        let mut in_comp = vec![false; ng];
        let mut comp_done: Vec<bool> = Vec::new();
        if let Some(sd) = seed {
            conn.copy_from_slice(&sd.conn);
            tree.extend_from_slice(&sd.tree);
            for c in &sd.comps {
                for &g in &c.1 {
                    in_comp[g] = true;
                }
            }
            comp_done = vec![false; sd.comps.len()];
            for &(p, span) in &sd.vias {
                if let Some(r) = chk.via_rule(self.nets[ni].net, span, p) {
                    own_vias.push((p, span, ceil_half(chk.via_pad_r(self.nets[ni].net, span, p, r).1), r.h2h));
                }
            }
        } else {
            conn[start] = true;
        }
        let full = (0i64, 0i64, self.lat.nx as i64 - 1, self.lat.ny as i64 - 1);
        // nets with many pin groups: each search targets only the groups nearest to the tree
        // (octile distance in lattice steps from the tree to the group's box)
        let many = self.max_targets > 0 && ng > self.max_targets + 1;
        let mut gdist: Vec<i64> = vec![i64::MAX; ng];
        let bdist = |bx: &(i64, i64, i64, i64), x: i64, y: i64| -> i64 {
            let dx = (bx.0 - x).max(x - bx.2).max(0);
            let dy = (bx.1 - y).max(y - bx.3).max(0);
            dx.max(dy) * 5 + dx.min(dy) * 2
        };
        let update_dist = |gdist: &mut Vec<i64>, conn: &[bool], nodes: &mut dyn Iterator<Item = u32>| {
            for n in nodes {
                let (x, y) = self.lat.xy_of(n);
                for (gi, g) in self.nets[ni].groups.iter().enumerate() {
                    if !conn[gi] && !g.acc.is_empty() {
                        let d = bdist(&g.bx, x as i64, y as i64);
                        if d < gdist[gi] {
                            gdist[gi] = d;
                        }
                    }
                }
            }
        };
        if many {
            let acc_nodes: Vec<u32> = if seed.is_some() { tree.clone() } else { self.nets[ni].groups[start].acc.iter().map(|a| a.node).collect() };
            update_dist(&mut gdist, &conn, &mut acc_nodes.into_iter());
        }
        let all_groups: Vec<bool> = in_comp.iter().map(|&c| !c).collect();
        let mut ep_cache: Vec<Option<Vec<Endpoint>>> = vec![None; ng];
        let mut failed = false;
        let mut fail_pops: u64 = 0;
        let ok = loop {
            if conn.iter().all(|&c| c) {
                break !failed;
            }
            let pq = w.astar.total_pops;
            if self.plan_out_of_time(w) {
                plan.reason = "time";
                break false;
            }
            let info = &self.nets[ni];
            let lat = &self.lat;
            let want: Vec<bool> = if many {
                let mut cand: Vec<(i64, usize)> = (0..ng).filter(|&g| !conn[g] && !in_comp[g] && !info.groups[g].acc.is_empty()).map(|g| (gdist[g], g)).collect();
                cand.sort_unstable();
                let mut v = vec![false; ng];
                for &(_, g) in cand.iter().take(self.max_targets) {
                    v[g] = true;
                }
                v
            } else {
                all_groups.clone()
            };
            // window: net bbox + margin first, then the whole board; with an S2 guide: the corridor
            // guide +-1 gcell, then +-3, then the whole board (factor GUIDE_OUT outside the guide)
            let marg = (info.hp / 2).max(5_000_000);
            let win = (
                lat.floor_ix(info.bbox.x0 - marg).max(0),
                lat.floor_iy(info.bbox.y0 - marg).max(0),
                (lat.floor_ix(info.bbox.x1 + marg) + 1).min(lat.nx as i64 - 1),
                (lat.floor_iy(info.bbox.y1 + marg) + 1).min(lat.ny as i64 - 1),
            );
            // negotiation (conflicts allowed) never fails inside a corridor, so it gets the wider one: a
            // net must be able to leave its guide (at factor GUIDE_OUT) when the guide is congested
            let stages: Vec<(u8, (i64, i64, i64, i64))> = match self.gd.as_ref().filter(|gd| !gd.g1[ni].is_empty()) {
                Some(gd) if !strict => vec![(self.neg_stage, if self.neg_stage == 3 { gd.w3[ni] } else { full }), (9, full)],
                Some(gd) => vec![(1, gd.w1[ni]), (3, gd.w3[ni]), (9, full)],
                None if win != full => vec![(0, win), (0, full)],
                None => vec![(0, full)],
            };
            let mut found = None;
            let mut sources: Vec<Endpoint> = Vec::new();
            let mut targets: Vec<Endpoint> = Vec::new();
            let mut hboxes = Vec::new();
            for pass in 0..2 {
                // sources: tree nodes and the access candidates of connected groups
                sources.clear();
                sources.extend(tree.iter().map(|&n| Endpoint { node: n, cost: 0.0, tag: TREE_TAG }));
                targets.clear();
                hboxes.clear();
                let wv = if pass == 0 { &want } else { &all_groups };
                self.endpoints(&mut w.buf, &mut w.st.segr, chk, ni, &conn, wv, strict, pres, &mut ep_cache, &mut sources, &mut targets, &mut hboxes, uc);
                if let Some(sd) = seed {
                    for (ci, c) in sd.comps.iter().enumerate() {
                        if !comp_done[ci] {
                            targets.extend(c.0.iter().map(|&n| Endpoint { node: n, cost: 0.0, tag: COMP_BIT | ci as u32 }));
                            hboxes.push(c.2);
                        }
                    }
                }
                if targets.is_empty() || sources.is_empty() {
                    if pass == 0 && many {
                        continue;
                    }
                    break;
                }
                let kind = chk.board.nets[info.net as usize].kind;
                let cap = match self.sfs_cap {
                    Some(c) => c,
                    None => fail_cap_of(self.fail_cap, strict, kind),
                };
                // PCBR_S3_STRICT_CAP: strict searches of non-zone nets stop failing at the smaller cap
                let cap = if strict && self.strict_cap > 0 && kind != 'Z' { cap.min(self.strict_cap) } else { cap };
                let env_cap = self.fail_cap.is_some() && !strict && kind != 'Z';
                for &(gs, wn) in &stages {
                    let p0 = w.astar.total_pops;
                    found = self.search(w, chk, ni, &own_vias, &sources, &targets, &hboxes, strict, pres, wn, gs, uc, cap, true);
                    if env_cap && found.is_none() && w.astar.total_pops - p0 > cap as u64 {
                        w.st.cap_hits += 1;
                    }
                    if found.is_some() {
                        break;
                    }
                }
                if found.is_some() || !many {
                    break;
                }
            }
            if found.is_none() && (targets.is_empty() || sources.is_empty()) {
                if !failed {
                    plan.reason = "no-access";
                }
                w.st.fails_noaccess += 1;
                break false;
            }
            if found.is_none() && strict && std::env::var("PCBR_DEBUG").is_ok() {
                // diagnostic search: not on the work clock (a debug run gives the same routes)
                let st0 = w.st;
                let alt = self.search(w, chk, ni, &own_vias, &sources, &targets, &hboxes, false, 1000.0, full, 0, uc, FAIL_CAP, false);
                w.st = st0;
                match alt {
                    None => eprintln!("  strict fail net {}: no path even with conflicts", self.nets[ni].net),
                    Some(f) => {
                        let lat = &self.lat;
                        let nv = f.nodes.windows(2).filter(|w| lat.layer_of(w[0]) != lat.layer_of(w[1])).count();
                        let mut where_ = Vec::new();
                        for wn in f.nodes.windows(2) {
                            if lat.layer_of(wn[0]) == lat.layer_of(wn[1]) {
                                let (ax, ay) = lat.xy_of(wn[0]);
                                let (bx, by) = lat.xy_of(wn[1]);
                                let k = crate::astar::dir_of(bx as i64 - ax as i64, by as i64 - ay as i64).unwrap();
                                let g = self.nets[ni].geo[lat.layer_of(wn[0]) as usize].unwrap();
                                let n = seg_routed(chk, &self.owner, &mut Vec::new(), &mut [0; 8], self.nets[ni].net, self.nets[ni].cls, lat.layer_of(wn[0]), lat.node_pos(wn[0]), lat.node_pos(wn[1]), &g);
                                if n != Some(0) {
                                    where_.push(format!("L{} {:?} k{} -> {:?}", lat.layer_of(wn[0]), lat.node_pos(wn[0]), k, n));
                                }
                            } else if let Some(span) = self.span_of[lat.layer_of(wn[0]) as usize][lat.layer_of(wn[1]) as usize] {
                                let n = via_routed(chk, &self.owner, &mut Vec::new(), &mut Vec::new(), &mut [0; 8], self.nets[ni].net, self.nets[ni].cls, span, lat.node_pos(wn[0]));
                                if n != Some(0) {
                                    where_.push(format!("via {:?} -> {:?}", lat.node_pos(wn[0]), n));
                                }
                            }
                        }
                        eprintln!("  strict fail net {}: alt path {} nodes {} vias cost {:.1} from L{} {:?} to L{} {:?}; conflicts at {:?}", self.nets[ni].net, f.nodes.len(), nv, f.cost, lat.layer_of(f.nodes[0]), lat.node_pos(f.nodes[0]), lat.layer_of(*f.nodes.last().unwrap()), lat.node_pos(*f.nodes.last().unwrap()), where_.iter().take(6).collect::<Vec<_>>());
                    }
                }
            }
            let Some(f) = found else {
                if !failed {
                    plan.reason = if strict { "strict-fail" } else { "blocked" };
                }
                // PCBR_S3_NEGFAIL: no more forest trees once this plan's failed searches spent the budget (non-strict)
                fail_pops += w.astar.total_pops - pq;
                if !strict && self.negfail > 0 && fail_pops > self.negfail {
                    w.st.negfail_stops += 1;
                    break false;
                }
                // PCBR_S3_STRICTFAIL: the same for strict plans
                if strict && self.strictfail > 0 && fail_pops > self.strictfail {
                    w.st.strictfail_stops += 1;
                    break false;
                }
                // forest: the groups left cannot be reached from the tree; seed a new tree at the hardest
                // of them, so that the rest of the net still connects (one open connection, not all)
                // (kept copper: an unreached component joins the forest first)
                if self.forest {
                    if let Some(sd) = seed {
                        if let Some(ci) = (0..sd.comps.len()).find(|&c| !comp_done[c]) {
                            failed = true;
                            comp_done[ci] = true;
                            tree.extend_from_slice(&sd.comps[ci].0);
                            for &g in &sd.comps[ci].1 {
                                conn[g] = true;
                            }
                            if many {
                                update_dist(&mut gdist, &conn, &mut sd.comps[ci].0.iter().copied());
                            }
                            continue;
                        }
                    }
                }
                let fseed = if self.forest { (0..ng).filter(|&g| !conn[g] && !in_comp[g] && !self.nets[ni].groups[g].acc.is_empty()).min_by_key(|&g| self.nets[ni].groups[g].acc.len()) } else { None };
                let Some(g) = fseed else { break false };
                failed = true;
                conn[g] = true;
                if many {
                    let acc_nodes: Vec<u32> = self.nets[ni].groups[g].acc.iter().map(|a| a.node).collect();
                    update_dist(&mut gdist, &conn, &mut acc_nodes.into_iter());
                }
                continue;
            };
            let src = if f.src_tag == TREE_TAG { None } else { Some(self.nets[ni].groups[(f.src_tag >> 16) as usize].access((f.src_tag & 0xffff) as usize)) };
            if f.tgt_tag & COMP_BIT != 0 {
                // reached a kept component: its pin groups join the tree with it
                let sd = seed.expect("component target without a seed");
                let ci = (f.tgt_tag & !COMP_BIT) as usize;
                self.plan_path(chk, ni, &mut plan, &mut own_vias, &f, src, None);
                tree.extend_from_slice(&f.nodes);
                tree.extend_from_slice(&sd.comps[ci].0);
                comp_done[ci] = true;
                for &g in &sd.comps[ci].1 {
                    conn[g] = true;
                }
                if many {
                    update_dist(&mut gdist, &conn, &mut f.nodes.iter().copied().chain(sd.comps[ci].0.iter().copied()));
                }
                continue;
            }
            let tg = (f.tgt_tag >> 16) as usize;
            let tgt = self.nets[ni].groups[tg].access((f.tgt_tag & 0xffff) as usize);
            self.plan_path(chk, ni, &mut plan, &mut own_vias, &f, src, Some(tgt));
            tree.extend_from_slice(&f.nodes);
            conn[tg] = true;
            if many {
                update_dist(&mut gdist, &conn, &mut f.nodes.iter().copied());
            }
        };
        plan.complete = ok;
        if ok {
            plan.reason = "";
        }
        plan
    }

    /// Route net ni from scratch (it must be ripped) on the calling thread and commit it.
    fn route_net(&mut self, chk: &mut Checker, ni: usize, strict: bool, pres: f32) -> bool {
        let t = Instant::now();
        let mut w = self.w0.take().expect("worker 0");
        let plan = self.plan_net(&mut w, chk, ni, strict, pres);
        self.w0 = Some(w);
        let t1 = Instant::now();
        self.ph[PH_SEQ_PLAN] += (t1 - t).as_secs_f64();
        self.tick(plan.work);
        if self.chku {
            let sh = self.take_shared_excess();
            self.xt += (plan.xs + sh) * self.wscale;
        }
        let ok = plan.complete;
        self.commit_plan(chk, ni, plan);
        self.ph[PH_COMMIT] += t1.elapsed().as_secs_f64();
        ok
    }

    /// Rip and re-route every net of `list` in order: sequentially, or (large boards) in batches of
    /// up to BATCH nets with pairwise disjoint boxes, planned in parallel against the state before the
    /// batch and committed in list order. The batches do not depend on the thread count.
    fn route_many(&mut self, chk: &mut Checker, list: &[usize], strict: bool, pres: f32) {
        if !self.batched {
            // auto board, first pass: switch to M2 as soon as the pass has taken SWITCH_INIT of the
            // negotiation time, or would take SWITCH_PROJ of it (projected by half-perimeter x pin
            // groups routed so far); the rest of the pass goes batched
            let pass0 = self.auto && self.pass0;
            let tot: f64 = if pass0 { list.iter().map(|&ni| self.pass_weight(ni)).sum() } else { 0.0 };
            let t_start = self.elapsed();
            let budget = self.deadline - t_start;
            let mut done = 0.0f64;
            for (i, &ni) in list.iter().enumerate() {
                if self.out_of_time() {
                    break;
                }
                // PCBR_S3_LATEKEEP: too late to re-plan this plane-mode net; it keeps its copper
                if self.lk_late(ni, strict) {
                    self.lk_keep(ni);
                    continue;
                }
                let tc = Instant::now();
                let before = self.zp_snap(ni, strict);
                if self.keep_min > 0 && self.nets[ni].groups.len() >= self.keep_min && !strict && !self.pass0 && self.elapsed() >= self.keep_after * self.limit && !self.pt_mode(ni) {
                    self.rip_keep(chk, ni);
                } else {
                    self.rip(chk, ni);
                }
                self.ph[PH_COMMIT] += tc.elapsed().as_secs_f64();
                self.route_net(chk, ni, strict, pres);
                self.zp_keep_time(chk, ni, before);
                if pass0 {
                    done += self.pass_weight(ni);
                    let dt = self.elapsed() - t_start;
                    if dt > budget * SWITCH_INIT || (dt > SWITCH_MIN_S && dt * tot / done > budget * SWITCH_PROJ) {
                        self.switch_big(chk, 1);
                        self.route_many(chk, &list[i + 1..], strict, pres);
                        return;
                    }
                }
            }
            return;
        }
        if self.spec {
            // a net's own old copper does not block its plan (same net), so it need not be ripped first
            let k = self.batch_size.max(1);
            let mut in_batch = vec![false; self.nets.len()];
            for chunk in list.chunks(k) {
                if self.out_of_time() {
                    break;
                }
                // PCBR_S3_LATEKEEP: plane-mode nets too late to re-plan keep their copper (off: the chunk as it is)
                let mut left: Vec<usize> = Vec::new();
                let chunk: &[usize] = if self.lk.on {
                    for &ni in chunk {
                        if self.lk_late(ni, strict) {
                            self.lk_keep(ni);
                        } else {
                            left.push(ni);
                        }
                    }
                    if left.is_empty() {
                        continue;
                    }
                    &left
                } else {
                    chunk
                };
                let tb = Instant::now();
                let plans = self.plan_batch(chk, chunk, strict, pres);
                let mut replans = 0;
                for (&ni, plan) in chunk.iter().zip(plans) {
                    let before = self.zp_snap(ni, strict);
                    self.rip(chk, ni);
                    // (PCBR_S3_LATEKEEP: a plane-mode net too late to plan again commits the plan in hand)
                    if self.plan_hits(chk, ni, &plan, &in_batch) && !self.lk_commit_late(ni, strict, &plan) {
                        replans += 1;
                        self.route_net(chk, ni, strict, pres);
                    } else {
                        self.commit_plan(chk, ni, plan);
                    }
                    self.zp_keep_time(chk, ni, before);
                    in_batch[ni] = true;
                }
                for &ni in chunk {
                    in_batch[ni] = false;
                }
                self.replans += replans;
                if std::env::var_os("PCBR_NETTIME").is_some() {
                    eprintln!("spec n {} replans {} s {:.3} t {:.1}", chunk.len(), replans, tb.elapsed().as_secs_f64(), self.elapsed());
                }
            }
            return;
        }
        let marg = 1_000_000;
        let mut rest: Vec<usize> = list.to_vec();
        while !rest.is_empty() {
            if self.out_of_time() {
                break;
            }
            let mut batch: Vec<usize> = Vec::new();
            let mut boxes: Vec<BBox> = Vec::new();
            let mut next: Vec<usize> = Vec::new();
            let bmax = self.batch_size.max(1);
            for &ni in &rest {
                // PCBR_S3_LATEKEEP: too late to re-plan this plane-mode net; it keeps its copper (and leaves the pass)
                if self.lk_late(ni, strict) {
                    self.lk_keep(ni);
                    continue;
                }
                let bb = self.nets[ni].bbox.inflate(marg);
                if batch.len() < bmax && boxes.iter().all(|b| !b.overlaps(&bb)) {
                    batch.push(ni);
                    boxes.push(bb);
                } else {
                    next.push(ni);
                }
            }
            if self.lk.on && batch.is_empty() {
                // LATEKEEP kept every net of `rest` (the first net not kept always enters the batch, so `next` is empty
                // too); with the switch off no batch is empty
                break;
            }
            // overlapping batches: fill up with the next nets in order, nets with more pin groups first;
            // a plan that hits copper committed earlier in the same batch is planned again
            if self.overlap && batch.len() < bmax && !next.is_empty() {
                let k = (bmax - batch.len()).min(next.len());
                batch.extend(next.drain(..k));
                batch.sort_by_key(|&ni| std::cmp::Reverse(self.nets[ni].groups.len()));
            }
            // PCBR_S3_BATCHKEEP: the batch's copper before the rip (bk_keep_time; nothing with the switch off)
            let bk_old: Vec<NetRt> = if self.batchkeep && !strict { batch.iter().map(|&ni| self.snapshot(ni)).collect() } else { Vec::new() };
            let tc = Instant::now();
            let befores: Vec<Option<NetRt>> = if self.zpartial { batch.iter().map(|&ni| self.zp_snap(ni, strict)).collect() } else { Vec::new() };
            for &ni in &batch {
                if self.keep_min > 0 && self.nets[ni].groups.len() >= self.keep_min && !strict && !self.pass0 && self.elapsed() >= self.keep_after * self.limit && !self.pt_mode(ni) {
                    self.rip_keep(chk, ni);
                } else {
                    self.rip(chk, ni);
                }
            }
            self.ph[PH_COMMIT] += tc.elapsed().as_secs_f64();
            // rounds: plan the pending nets in parallel against the current state, commit in order every
            // plan that does not hit copper committed earlier in the same round, plan the others again
            // (they now see that copper); the last round commits everything
            let tb = Instant::now();
            let mut pending = batch.clone();
            let mut replans = 0;
            let mut in_round = vec![false; self.nets.len()];
            for round in 0..self.replan_rounds.max(1) {
                let plans = self.plan_batch(chk, &pending, strict, pres);
                let last = round + 1 == self.replan_rounds.max(1);
                let tc = Instant::now();
                in_round.iter_mut().for_each(|x| *x = false);
                let mut again = Vec::new();
                for (&ni, plan) in pending.iter().zip(plans) {
                    // (PCBR_S3_LATEKEEP: a plane-mode net too late for another round commits the plan in hand)
                    if self.overlap && !last && self.plan_hits(chk, ni, &plan, &in_round) && !self.lk_commit_late(ni, strict, &plan) {
                        again.push(ni);
                        continue;
                    }
                    self.commit_plan(chk, ni, plan);
                    in_round[ni] = true;
                }
                self.ph[PH_COMMIT] += tc.elapsed().as_secs_f64();
                replans += again.len();
                pending = again;
                if pending.is_empty() {
                    break;
                }
            }
            for (i, before) in befores.into_iter().enumerate() {
                self.zp_keep_time(chk, batch[i], before);
            }
            self.replans += replans;
            if std::env::var_os("PCBR_NETTIME").is_some() {
                eprintln!("batch n {} replans {} s {:.3} t {:.1}", batch.len(), replans, tb.elapsed().as_secs_f64(), self.elapsed());
            }
            for (i, old) in bk_old.into_iter().enumerate() {
                self.bk_keep_time(chk, batch[i], old);
            }
            rest = next;
        }
    }

    /// PCBR_S3_BATCHKEEP (NB_CHECK_ab82fe5 B3): net ni's plan in a negotiation batch ended open with reason `time` (the
    /// deadline cut it short, often before its first piece, after the batch had ripped the net); `old` is its copper
    /// from before that rip. When `old` has a piece and the cut plan leaves an open connection, `old` is put back and
    /// every piece of it that conflicts with the copper committed now is left out (scan / salvage_net: exact, checker
    /// API), so the restored copper is legal in the current state. It stays when it leaves the net fewer open
    /// connections (open_connections: pin groups - 1 - joins) than the cut plan's copper; else the plan's copper goes
    /// back as it was. An incomplete restored net keeps the reason `time`. Counters per kind (Z / other) in `bk`.
    fn bk_keep_time(&mut self, chk: &mut Checker, ni: usize, old: NetRt) {
        if self.rts[ni].complete || self.rts[ni].reason != "time" {
            return;
        }
        let z = (chk.board.nets[self.nets[ni].net as usize].kind == 'Z') as usize;
        self.bk[z][BK_CUT] += 1;
        let oc_new = self.open_connections(ni);
        if old.pieces.is_empty() || oc_new == 0 {
            return;
        }
        self.bk[z][BK_TRIED] += 1;
        let n_old = old.pieces.len();
        // the conflict scans of the old copper, on the work clock (as rip_keep's)
        self.tick(n_old as f64 * W_SCAN);
        let new = self.snapshot(ni);
        self.restore(chk, ni, old);
        let (bad, _) = self.scan(chk, ni);
        if !bad.is_empty() {
            self.salvage_net(chk, ni, "time");
        } else if !self.rts[ni].complete {
            self.rts[ni].reason = "time";
        }
        let oc_old = self.open_connections(ni);
        if oc_old < oc_new {
            let kept = self.rts[ni].pieces.len();
            let c = &mut self.bk[z];
            c[BK_NETS] += 1;
            c[BK_CONNS] += oc_new - oc_old;
            c[BK_PIECES] += kept;
            c[BK_DROPPED] += n_old - kept;
            if self.bk_mark.len() < self.nets.len() {
                self.bk_mark.resize(self.nets.len(), 0);
            }
            let e = BkNet { ni, z, key: bk_key(&self.rts[ni].pieces), open: oc_old, last: 0 };
            match self.bk_mark[ni] {
                0 => {
                    self.bk_net.push(e);
                    self.bk_mark[ni] = self.bk_net.len() as u32;
                }
                m => self.bk_net[m as usize - 1] = e,
            }
        } else {
            self.restore(chk, ni, new);
        }
    }

    /// PCBR_S3_BATCHKEEP: a portfolio attempt starts (attempt's entry): the attempt before it is filed.
    fn bk_attempt(&mut self) {
        if !self.batchkeep {
            return;
        }
        if self.bk_open {
            self.bk_file();
        }
        self.bk_open = true;
        self.bk_stage = 0;
    }

    /// PCBR_S3_BATCHKEEP: the current attempt's counters and restored nets go to bk_att; the next attempt starts empty.
    fn bk_file(&mut self) {
        if !self.bk_open {
            return;
        }
        let c = std::mem::take(&mut self.bk);
        let n = std::mem::take(&mut self.bk_net);
        self.bk_att.push((c, n));
        self.bk_mark.iter_mut().for_each(|m| *m = 0);
        self.bk_open = false;
    }

    /// PCBR_S3_BATCHKEEP STATs of the winning attempt `best` (its index in the portfolio), read on the output copper:
    /// batchkeep_<BK_NAMES>_<z|other>, then per restored net batchkeep_final_<BK_FINAL>_<z|other>: `kept` its output
    /// copper is the restored copper (bk_key; a rip that put it back counts as kept); `replaced` other copper with no
    /// more open connections than right after the restore; `lost_strict` / `lost_repair` / `lost_other` other copper
    /// with more, by the stage of the net's last rip (strict mode; repair; window_repair, via_pass or none);
    /// `lost_connections` the open connections those lost nets added.
    fn bk_stats(&mut self, best: usize) -> Vec<(String, usize)> {
        self.bk_file();
        let (c, nets) = self.bk_att.get(best).cloned().unwrap_or_default();
        let mut f = [[0usize; 6]; 2];
        for e in &nets {
            let open = self.open_connections(e.ni);
            if bk_key(&self.rts[e.ni].pieces) == e.key {
                f[e.z][0] += 1;
            } else if open <= e.open {
                f[e.z][1] += 1;
            } else {
                f[e.z][match e.last {
                    1 => 2,
                    2 => 3,
                    _ => 4,
                }] += 1;
                f[e.z][5] += open - e.open;
            }
        }
        let mut out = Vec::new();
        for (k, name) in BK_NAMES.iter().enumerate() {
            out.push((format!("batchkeep_{}_z", name), c[1][k]));
            out.push((format!("batchkeep_{}_other", name), c[0][k]));
        }
        for (k, name) in BK_FINAL.iter().enumerate() {
            out.push((format!("batchkeep_final_{}_z", name), f[1][k]));
            out.push((format!("batchkeep_final_{}_other", name), f[0][k]));
        }
        out
    }

    /// Expected routing work of a net in the first pass (half-perimeter x pin groups).
    fn pass_weight(&self, ni: usize) -> f64 {
        self.nets[ni].hp.max(1) as f64 * self.nets[ni].groups.len().max(1) as f64
    }

    /// Does a plan of net ni conflict with copper of the nets marked in `nets` (exact, checker API)?
    fn plan_hits(&self, chk: &Checker, ni: usize, plan: &NetRt, nets: &[bool]) -> bool {
        let net = self.nets[ni].net;
        for pc in &plan.pieces {
            let cs = match pc {
                Piece::Seg { layer, a, b, prof, .. } => chk.legal_segment(*prof, *layer, *a, *b, net),
                Piece::Via { p, span, .. } => chk.legal_via(0, *span, *p, net),
            };
            for c in cs {
                if let Conflict::Routed(oid, _) = c {
                    let o = self.owner.get(oid as usize).copied().unwrap_or(NO_OWNER);
                    if o < LOCKED && nets[o as usize] {
                        return true;
                    }
                }
            }
        }
        false
    }

    fn plan_batch(&mut self, chk: &Checker, batch: &[usize], strict: bool, pres: f32) -> Vec<NetRt> {
        if batch.len() == 1 || self.pool.len() <= 1 {
            let t = Instant::now();
            let mut w = self.w0.take().expect("worker 0");
            let mut times: Vec<f64> = Vec::new();
            let log = self.batch_log.is_some();
            let plans: Vec<NetRt> = batch
                .iter()
                .map(|&ni| {
                    let tn = Instant::now();
                    let p = self.plan_net(&mut w, chk, ni, strict, pres);
                    if log {
                        times.push(tn.elapsed().as_secs_f64());
                    }
                    p
                })
                .collect();
            self.w0 = Some(w);
            self.ph[PH_SEQ_PLAN] += t.elapsed().as_secs_f64();
            if let Some(l) = self.batch_log.as_mut() {
                l.push(times);
            }
            let work: Vec<f64> = plans.iter().map(|p| p.work).collect();
            self.tick(makespan(&work, self.threads));
            self.tick_excess(&plans);
            return plans;
        }
        let t = Instant::now();
        let mut pool = std::mem::take(&mut self.pool);
        let nt = pool.len().min(batch.len());
        // nets are handed out in batch order (overlapping batches are sorted by pin groups, which is
        // close to largest-first already: a largest-first order gave the same makespan on logicbone)
        let next = AtomicUsize::new(0);
        let out: Vec<Mutex<Option<NetRt>>> = batch.iter().map(|_| Mutex::new(None)).collect();
        {
            let me = &*self;
            std::thread::scope(|s| {
                for w in pool.iter_mut().take(nt) {
                    let next = &next;
                    let out = &out;
                    s.spawn(move || {
                        let tw = Instant::now();
                        loop {
                            let i = next.fetch_add(1, Relaxed);
                            if i >= batch.len() {
                                break;
                            }
                            let plan = me.plan_net(w, chk, batch[i], strict, pres);
                            *out[i].lock().unwrap() = Some(plan);
                        }
                        w.st.t_plan += tw.elapsed().as_secs_f64();
                        w.st.plans += 1;
                    });
                }
            });
        }
        self.pool = pool;
        let dt = t.elapsed().as_secs_f64();
        self.ph[PH_PAR_WALL] += dt;
        self.ph[PH_PAR_SLOTS] += dt * self.pool.len() as f64;
        self.par_regions += 1;
        let plans: Vec<NetRt> = out.into_iter().map(|m| m.into_inner().unwrap().unwrap_or_default()).collect();
        let work: Vec<f64> = plans.iter().map(|p| p.work).collect();
        self.tick(makespan(&work, self.threads));
        self.tick_excess(&plans);
        plans
    }

    /// Excess clock of a planned batch: the makespan of the plans' own excess on the configured threads, plus the
    /// shared-cache excess (the fills' winners) spread over those threads. Both do not depend on the schedule.
    fn tick_excess(&mut self, plans: &[NetRt]) {
        if !self.chku {
            return;
        }
        let xs: Vec<f64> = plans.iter().map(|p| p.xs).collect();
        let nt = self.threads.clamp(1, plans.len().max(1));
        let sh = self.take_shared_excess();
        self.xt += (makespan(&xs, self.threads) + sh / nt as f64) * self.wscale;
    }

    #[allow(clippy::too_many_arguments)]
    /// `max_pops`: the search's pops cap (fail_cap_of; a PCBR_S3_WALL flood: WALL_CAP0 / WALL_CAP1). `hook`: a plan's
    /// search (plan_net_x, pt_plan), probed under PCBR_S3_EARLYFAIL (detail\ef.rs); WALL's floods and the PCBR_DEBUG
    /// search pass false. With the switch off it changes nothing.
    fn search(&self, w: &mut Worker, chk: &Checker, ni: usize, own_vias: &[(Pt, SpanId, i64, i64)], sources: &[Endpoint], targets: &[Endpoint], hboxes: &[(i64, i64, i64, i64)], strict: bool, pres: f32, window: (i64, i64, i64, i64), gstage: u8, uc: Uc, max_pops: usize, hook: bool) -> Option<Found> {
        let r = self.search_x(w, chk, ni, own_vias, sources, targets, hboxes, strict, pres, window, gstage, uc, max_pops, hook && self.ef != EfMode::Off);
        if hook && self.ef == EfMode::Verify {
            if let Some(eo) = w.ef_last.take() {
                self.ef_verify(w, chk, ni, own_vias, sources, targets, hboxes, strict, pres, window, gstage, uc, max_pops, &eo, &r);
            }
        }
        r
    }

    /// `search`; `ef_on`: with the probe of PCBR_S3_EARLYFAIL (ef_run).
    #[allow(clippy::too_many_arguments)]
    fn search_x(&self, w: &mut Worker, chk: &Checker, ni: usize, own_vias: &[(Pt, SpanId, i64, i64)], sources: &[Endpoint], targets: &[Endpoint], hboxes: &[(i64, i64, i64, i64)], strict: bool, pres: f32, window: (i64, i64, i64, i64), gstage: u8, uc: Uc, max_pops: usize, ef_on: bool) -> Option<Found> {
        let info = &self.nets[ni];
        // gstage: 0 unguided, 1 / 3 corridor guide +-1 / +-3 gcells, 9 whole board (soft guide only)
        let guide = match (gstage, self.gd.as_ref()) {
            (0, _) | (_, None) => None,
            (_, Some(gd)) if gd.g1[ni].is_empty() => None,
            (s, Some(gd)) => Some(GuideView {
                cx: &gd.cx,
                cy: &gd.cy,
                ncells: gd.ncells,
                soft: &gd.g1[ni],
                hard: match s {
                    1 => &gd.g1[ni],
                    3 => &gd.g3[ni],
                    _ => &[],
                },
                inside: if info.plane { &gd.in_plane } else { &gd.inside },
                out: if info.plane { &gd.out_plane } else { &gd.out },
            }),
        };
        // PCBR_LENCAP: the net's ceiling, unless this plan was released from it
        let len_cap = if w.nocap { None } else { info.len_cap };
        let via_chain = w.chain;
        let fill = !w.ef_rerun;
        let pm = w.pm;
        let Worker { astar, memo, buf, tmp, st, ef, efs, ef_last, .. } = w;
        st.searches += 1;
        // PCBR_S3_PLANMEMO: the plan's searches share one memo (routed copper does not change during a plan; plan_net
        // started it); every other search starts its own
        if let Some(m) = memo.as_mut() {
            if !pm {
                m.next();
            }
        }
        let mut orc = Orc {
            chk,
            lat: &self.lat,
            ni: info,
            nc: &self.caches[ni],
            owner: &self.owner,
            span_of: &self.span_of,
            via_layers: &self.via_layers,
            memo: memo.as_mut(),
            near: &self.near,
            clear: &self.clear,
            clear_via: &self.clear_via,
            sref: &self.sref,
            vref: &self.vref,
            shared: &self.shared,
            shared_via: &self.shared_via,
            own_vias,
            fvias: self.fvias.get(ni).map(|v| v.as_slice()).unwrap_or(&[]),
            buf,
            tmp,
            st,
            xcheck: self.xcheck,
            last_via: (u32::MAX, 0, None),
            neck_fixed: self.neck_fixed >= 1,
            uc,
            fill,
            pm,
        };
        let spec = Spec {
            sources,
            targets,
            hboxes,
            strict,
            pres_fac: pres,
            // strict mode forbids conflicts; negotiation history would only bend its paths
            hist: if strict { &self.zero_hist } else { &self.hist },
            via_cost: if info.vias { Some(self.via_cost * self.via_scale * self.lam * if info.plane { PLANE_VIA } else { 1.0 }) } else { None },
            via_layers: &info.vlayers,
            window,
            max_pops,
            hweight: self.hweight,
            guide,
            via_chain,
        };
        let before = astar.total_pops;
        let (pu0, hb0) = (astar.total_push, astar.total_hb);
        let ends = (spec.sources.len() + spec.targets.len()) as u64;
        let ts = Instant::now();
        let mut eo = None;
        let r = if ef_on {
            let (r, o) = self.ef_run(astar, &spec, &mut orc, len_cap, ef, efs);
            eo = o;
            r
        } else {
            astar.search_cap(&self.lat, &spec, &mut orc, len_cap)
        };
        drop(orc);
        st.ast[2] += ends;
        st.t_search += ts.elapsed().as_secs_f64();
        let dp = astar.total_pops - before;
        st.pops += dp;
        st.ast[0] += astar.total_push - pu0;
        st.ast[1] += astar.total_hb - hb0;
        if r.is_none() {
            st.fail_searches += 1;
            st.fail_pops += dp;
        }
        if ef_on {
            if let Some(o) = &eo {
                self.ef_note(efs, ni, o, &r, dp, max_pops, strict);
            }
            *ef_last = eo;
        }
        r
    }

    // ------------------------------------------------------------------ PCBR_S3_WALL: walled pin groups

    /// Can a flood's verdict stand for the rest of the run? Only when no net can gain a routing layer later: S2
    /// (global_plan) opens zone-less plane layers, and on an auto board it runs only at the switch.
    fn wall_final(&self, b: &Board) -> bool {
        self.gd.is_some() || !self.use_s2 || !(0..b.layers.len()).any(|l| empty_plane(b, l))
    }

    /// Flood every pin group of net ni that has access, is not dead and has not reached another group yet: from its
    /// own access nodes, with negotiation legality (other S3 nets passable; statics and fixed copper not), the net's
    /// full via permission (`vias_ok`, also in a planar attempt), no length cap, the whole board, no guide, toward
    /// every other group with access, at most `cap` pops. A flood that runs empty below the cap proves the group dead:
    /// its access moves to acc_dead / alt_dead, so no later search aims at it. The floods run on worker 0 and count
    /// on the work clock (not as searches / failed searches). A net with copper is ripped for its floods, as for a
    /// plan, and gets its copper back. Returns the dead groups found.
    fn probe_net(&mut self, chk: &mut Checker, ni: usize, cap: usize) -> usize {
        let live = self.nets[ni].groups.iter().filter(|g| !g.acc.is_empty()).count();
        // the director 11-20 (G read-out: WALL's dead GND groups on H11 / H16, +26 judge GND edges on each): a net with
        // a zone (kind Z, or a ZONE of its own) is never flooded, so none of its groups is ever given up
        if live < 2 || self.seeds.get(ni).map_or(false, |s| s.is_some()) || zone_net(&chk.board, self.nets[ni].net) {
            return 0;
        }
        let snap = if self.rts[ni].items.is_empty() {
            None
        } else {
            let s = self.snapshot(ni);
            self.rip(chk, ni);
            Some(s)
        };
        let vias0 = self.nets[ni].vias;
        self.nets[ni].vias = self.nets[ni].vias_ok;
        let mut w = self.w0.take().expect("worker 0");
        let (u0, x0) = (work_s(&w.st), w.st.segr[7]);
        let ck: &Checker = chk;
        let res = if self.chku { crate::check::with_units(|c| self.probe_groups(&mut w, ck, ni, cap, Uc(Some(c)))) } else { self.probe_groups(&mut w, ck, ni, cap, Uc(None)) };
        let work = work_s(&w.st) - u0;
        let xs = (w.st.segr[7] - x0) as f64 * W_U;
        self.w0 = Some(w);
        self.tick(work);
        if self.chku {
            let sh = self.take_shared_excess();
            self.xt += (xs + sh) * self.wscale;
        }
        self.nets[ni].vias = vias0;
        self.wall.work_s += work * self.wscale;
        let mut ndead = 0;
        for (gi, pops, v) in res {
            self.wall.floods += 1;
            self.wall.pops += pops;
            if v == WALL_REACH {
                self.nets[ni].groups[gi].reach = true;
            } else if v == WALL_DEAD {
                let (nf, nz) = self.fixed_near(chk, ni, gi);
                let net = self.nets[ni].net;
                let g = &mut self.nets[ni].groups[gi];
                g.dead = true;
                g.acc_dead = std::mem::take(&mut g.acc);
                g.alt_dead = std::mem::take(&mut g.alt);
                let pad = g.pads[0];
                self.wall.dead += 1;
                if nf > 0 {
                    self.wall.dead_fixed += 1;
                } else {
                    self.wall.dead_static += 1;
                }
                if self.wall.log.len() < wall_log_max() {
                    self.wall.log.push(format!("{},{},{},{},{}", net, pad, pops, nf, nz));
                }
                ndead += 1;
            }
        }
        if let Some(s) = snap {
            self.restore(chk, ni, s);
        }
        ndead
    }

    /// The floods of probe_net: per flooded group (group, pops, WALL_REACH / WALL_CAPPED / WALL_DEAD). A group
    /// found dead is no target of the later floods; once fewer than two groups with access are left, none is flooded.
    fn probe_groups(&self, w: &mut Worker, chk: &Checker, ni: usize, cap: usize, uc: Uc) -> Vec<(usize, u64, u8)> {
        let info = &self.nets[ni];
        let ng = info.groups.len();
        let full = (0i64, 0i64, self.lat.nx as i64 - 1, self.lat.ny as i64 - 1);
        let mut dead = vec![false; ng];
        let mut ep_cache: Vec<Option<Vec<Endpoint>>> = vec![None; ng];
        let (mut sources, mut targets, mut hboxes) = (Vec::new(), Vec::new(), Vec::new());
        let nocap = w.nocap;
        w.nocap = true;
        let mut out = Vec::new();
        for gi in 0..ng {
            if info.groups[gi].acc.is_empty() || info.groups[gi].reach {
                continue;
            }
            let want: Vec<bool> = (0..ng).map(|k| k != gi && !dead[k] && !info.groups[k].acc.is_empty()).collect();
            if !want.iter().any(|&x| x) {
                break;
            }
            let mut conn = vec![false; ng];
            conn[gi] = true;
            sources.clear();
            targets.clear();
            hboxes.clear();
            self.endpoints(&mut w.buf, &mut w.st.segr, chk, ni, &conn, &want, false, PRES0, &mut ep_cache, &mut sources, &mut targets, &mut hboxes, uc);
            if targets.is_empty() {
                continue;
            }
            let c0 = (w.st.searches, w.st.fail_searches, w.st.fail_pops);
            let p0 = w.astar.total_pops;
            let f = self.search(w, chk, ni, &[], &sources, &targets, &hboxes, false, PRES0, full, 0, uc, cap, false);
            let dp = w.astar.total_pops - p0;
            (w.st.searches, w.st.fail_searches, w.st.fail_pops) = c0;
            let v = if f.is_some() {
                WALL_REACH
            } else if dp <= cap as u64 {
                dead[gi] = true;
                WALL_DEAD
            } else {
                WALL_CAPPED
            };
            out.push((gi, dp, v));
        }
        w.nocap = nocap;
        out
    }

    /// Fixed items (owner NO_OWNER: copper S3 did not create) within WALL_NEAR of the first pad centre of group gi,
    /// any layer, and how many of them are on nets of kind Z.
    fn fixed_near(&self, chk: &Checker, ni: usize, gi: usize) -> (usize, usize) {
        let b = &chk.board;
        let c = b.pads[self.nets[ni].groups[gi].pads[0] as usize].pos;
        let q = BBox { x0: c.x - WALL_NEAR, y0: c.y - WALL_NEAR, x1: c.x + WALL_NEAR, y1: c.y + WALL_NEAR };
        let mut ids: Vec<ItemId> = Vec::new();
        for l in 0..b.layers.len() as LayerId {
            chk.routed.query_overlap_nets(l, &q, |_| true, &mut ids);
        }
        ids.sort_unstable();
        ids.dedup();
        let dot = Shape::Circle { c, r: 0 };
        let (mut nf, mut nz) = (0, 0);
        for id in ids {
            if self.owner.get(id as usize).copied().unwrap_or(NO_OWNER) != NO_OWNER {
                continue;
            }
            let Some(it) = chk.routed.get(id) else { continue };
            if !shape_ge(&dot, &it.shape(), WALL_NEAR) {
                nf += 1;
                if b.nets.get(it.net as usize).map_or(false, |n| n.kind == 'Z') {
                    nz += 1;
                }
            }
        }
        (nf, nz)
    }

    /// The lazy probe, after a negotiation pass: every net still open with reason `blocked` and not probed lazily
    /// yet is flooded once with WALL_CAP1 (pockets larger than WALL_CAP0 nodes).
    fn probe_blocked(&mut self, chk: &mut Checker) {
        if !self.wall.on || !self.wall_final(&chk.board) {
            return;
        }
        for ni in 0..self.nets.len() {
            if self.out_of_time() {
                return;
            }
            if !self.rts[ni].complete && self.rts[ni].reason == "blocked" && !self.wall.probed[ni] {
                self.wall.probed[ni] = true;
                self.probe_net(chk, ni, WALL_CAP1);
            }
        }
    }

    // ------------------------------------------------------------------ conflicts (exact, checker API)

    /// Conflicting pieces of net ni and the nets they conflict with (exact, through legal_segment / legal_via).
    fn scan(&self, chk: &Checker, ni: usize) -> (Vec<usize>, Vec<usize>) {
        let net = self.nets[ni].net;
        let rt = &self.rts[ni];
        let mut bad = Vec::new();
        let mut partners: Vec<usize> = Vec::new();
        for (k, &id) in rt.items.iter().enumerate() {
            let Some(it) = chk.routed.get(id) else { continue };
            let cs = match it.geom {
                RoutedGeom::Seg { layer, a, b } => chk.legal_segment(it.pid.max(0) as ProfId, layer, a, b, net),
                RoutedGeom::Via { span, p, .. } => chk.legal_via(0, span, p, net),
            };
            let mut any = false;
            for c in cs {
                match c {
                    Conflict::Routed(oid, _) => {
                        if oid == id {
                            continue;
                        }
                        any = true;
                        let o = self.owner.get(oid as usize).copied().unwrap_or(NO_OWNER);
                        if o < LOCKED && o as usize != ni && !partners.contains(&(o as usize)) {
                            partners.push(o as usize);
                        }
                    }
                    _ => any = true,
                }
            }
            if any {
                bad.push(k);
            }
        }
        (bad, partners)
    }

    /// Debug: conflicting pieces with the checker's conflicts and the search replica's count.
    fn dump_conflicts(&self, chk: &Checker, max: usize) {
        let b = &chk.board;
        let mut shown = 0;
        let mut kinds: HashMap<String, usize> = HashMap::new();
        for ni in 0..self.nets.len() {
            let (bad, _) = self.scan(chk, ni);
            let info = &self.nets[ni];
            for k in bad {
                let id = self.rts[ni].items[k];
                let Some(it) = chk.routed.get(id) else { continue };
                let (desc, cs, rep) = match it.geom {
                    RoutedGeom::Seg { layer, a, b: bb } => {
                        let cs = chk.legal_segment(it.pid.max(0) as ProfId, layer, a, bb, info.net);
                        let p = it.pid.max(0) as ProfId;
                        let g = if info.prof[layer as usize] == Some(p) { info.geo[layer as usize] } else { info.geo_neck[layer as usize] };
                        let rep = g.map(|g| seg_routed(chk, &self.owner, &mut Vec::new(), &mut [0; 8], info.net, info.cls, layer, a, bb, &g));
                        let stub = self.rts[ni].pieces[k].nodes().len() == 1;
                        (format!("{} L{} ({},{})-({},{})", if stub { "stub" } else { "seg" }, layer, a.x, a.y, bb.x, bb.y), cs, format!("{:?}", rep))
                    }
                    RoutedGeom::Via { span, p, .. } => {
                        let cs = chk.legal_via(0, span, p, info.net);
                        let rep = via_routed(chk, &self.owner, &mut Vec::new(), &mut Vec::new(), &mut [0; 8], info.net, info.cls, span, p);
                        (format!("via ({},{})", p.x, p.y), cs, format!("{:?}", rep))
                    }
                };
                let cs: Vec<String> = cs
                    .iter()
                    .filter(|c| c.routed_id() != Some(id))
                    .map(|c| match c {
                        Conflict::Routed(o, rel) => {
                            let on = chk.routed.get(*o).map(|x| x.net).unwrap_or(0);
                            let kind = match chk.routed.get(*o).map(|x| &x.geom) {
                                Some(RoutedGeom::Via { .. }) => "via",
                                _ => "seg",
                            };
                            *kinds.entry(format!("routed-{}-{:?}{}", kind, rel, if on == info.net { "-own" } else { "" })).or_insert(0) += 1;
                            format!("R{:?}:{}:{}", rel, kind, b.nets[on as usize].name)
                        }
                        other => {
                            *kinds.entry(format!("{:?}", other)).or_insert(0) += 1;
                            format!("{:?}", other)
                        }
                    })
                    .collect();
                if shown < max {
                    eprintln!("cf {} {}: {:?} replica {}", b.nets[info.net as usize].name, desc, cs, rep);
                    shown += 1;
                }
            }
        }
        let mut kv: Vec<(String, usize)> = kinds.into_iter().collect();
        kv.sort_by_key(|(k, v)| (std::cmp::Reverse(*v), k.clone()));
        eprintln!("cf kinds {:?}", kv);
    }

    /// Conflicting pieces of every net. Wall-clock runs scan in parallel on `threads` threads (the scans
    /// are read-only; results do not depend on the thread count); the CPU clock keeps one thread.
    fn scan_all(&self, chk: &Checker) -> Vec<Vec<usize>> {
        let t = Instant::now();
        let n = self.nets.len();
        let nt = if !self.batched || n < 64 { 1 } else { self.threads.clamp(1, n) };
        let res: Vec<Vec<usize>> = if nt <= 1 {
            (0..n).map(|ni| self.scan(chk, ni).0).collect()
        } else {
            let next = AtomicUsize::new(0);
            let out: Vec<Mutex<Vec<usize>>> = (0..n).map(|_| Mutex::new(Vec::new())).collect();
            std::thread::scope(|s| {
                for _ in 0..nt {
                    s.spawn(|| {
                        loop {
                            let i = next.fetch_add(1, Relaxed);
                            if i >= n {
                                break;
                            }
                            *out[i].lock().unwrap() = self.scan(chk, i).0;
                        }
                    });
                }
            });
            out.into_iter().map(|m| m.into_inner().unwrap()).collect()
        };
        self.scan_ns.fetch_add(t.elapsed().as_nanos() as u64, Relaxed);
        // work clock: scans run on the calling thread between plans, so this stays deterministic
        let items: usize = self.rts.iter().map(|r| r.items.len()).sum();
        self.vt_scan.fetch_add((items as f64 * W_SCAN * self.wscale / nt as f64 * 1e9) as u64, Relaxed);
        res
    }

    fn conflicting_nets(&self, chk: &Checker) -> Vec<(usize, usize)> {
        self.scan_all(chk).into_iter().enumerate().filter(|(_, bad)| !bad.is_empty()).map(|(ni, bad)| (ni, bad.len())).collect()
    }

    /// Adds the history cost of every conflicting piece; returns the number of conflicting pieces and
    /// the conflicting nets (as conflicting_nets, from the same scan).
    fn add_history(&mut self, chk: &Checker) -> (usize, Vec<(usize, usize)>) {
        let mut total = 0;
        let mut cfl = Vec::new();
        for (ni, bad) in self.scan_all(chk).into_iter().enumerate() {
            if bad.is_empty() {
                continue;
            }
            total += bad.len();
            cfl.push((ni, bad.len()));
            for k in bad {
                for &n in self.rts[ni].pieces[k].nodes() {
                    self.hist[n as usize] += self.hist_inc;
                }
            }
        }
        (total, cfl)
    }

    // ------------------------------------------------------------------ phases

    fn rand(&mut self) -> u64 {
        // xorshift64*
        let mut x = self.rng;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.rng = x;
        x.wrapping_mul(0x2545F4914F6CDD1D)
    }

    /// Negotiated congestion over all nets. `planar`: vias only for nets that are blocked without them
    /// or, one net at a time, for the most conflicted net when the conflict count stalls (ARCH 搂4.3).
    /// `seed` > 0 perturbs the net order and the choice of the via net (restart portfolio).
    /// Auto board whose sequential iterations are too slow: switch to the M2 machinery for the rest of
    /// the run (S2 guides, parallel overlapping batches, nearest targets, lambda_v adaptation, faster
    /// pres, the large-board deadline split). Routes so far stay; the clock becomes wall time.
    /// PCBR_S3_PLANMEMO: move memos for the workers (w0, the pool) while the board's budget lasts
    fn pm_give(&mut self) {
        let n = self.lat.len();
        let mut left = self.pm_left;
        let mut k = 0;
        if let Some(w) = self.w0.as_mut() {
            k += w.pm_alloc(n, &mut left) as usize;
        }
        for w in self.pool.iter_mut() {
            k += w.pm_alloc(n, &mut left) as usize;
        }
        self.pm_left = left;
        self.pm_workers = k;
    }

    fn switch_big(&mut self, chk: &mut Checker, it: usize) {
        self.auto = false;
        self.big = true;
        self.switched = it.max(1);
        self.batched = true;
        let (pm, kt, la, ov, s2b) = self.m2;
        self.pres_mul = pm;
        self.max_targets = kt;
        self.lam_adapt = la;
        self.overlap = ov;
        if self.threads > 1 && self.pool.is_empty() {
            let n = self.lat.len();
            self.pool = (0..self.threads).map(|_| Worker::new(n, self.dir_states)).collect();
            if self.plan_memo {
                self.pm_give();
            }
        }
        if self.use_s2 && self.gd.is_none() {
            let t = Instant::now();
            self.global_plan(chk, s2b);
            self.ph[PH_S2] += t.elapsed().as_secs_f64();
        }
        // PCBR_S3_ZPOCKET (Fable §5 2): the labels the set-up put off (wall_final did not hold: S2 could still open plane
        // layers), now that S2 has run; other nets' S3 copper is passable to the searches, and each net's own is lifted
        // off the board while it is labelled and put back exactly (review 甲-1: zp_lift, zp_drop)
        if self.pt.cfg.on && self.pt.cfg.zpocket != 0 && self.pt.zp.pending {
            let all: Vec<usize> = (0..self.nets.len()).collect();
            self.zp_label_mut(chk, &all);
        }
        self.deadline = self.deadline.min(self.limit * 0.7);
    }

    fn negotiate(&mut self, chk: &mut Checker, max_iter: usize, planar: bool, seed: u64) -> usize {
        // PCBR_LENCAP: the ceiling stays on through negotiation, with no plan repeated without it
        self.in_negotiate = true;
        let r = self.negotiate_x(chk, max_iter, planar, seed);
        self.in_negotiate = false;
        r
    }

    fn negotiate_x(&mut self, chk: &mut Checker, max_iter: usize, planar: bool, seed: u64) -> usize {
        let mut order: Vec<usize> = (0..self.nets.len()).collect();
        if seed == 0 {
            // plane nets first (they go to the planes; the others then route around their vias); PCBR_S3_PLANETGT: the
            // plane-mode nets too (P14, PCBR_S3_PT_FIRST)
            order.sort_by_key(|&ni| self.order_key(ni));
        } else {
            self.rng = seed.wrapping_mul(0x9E3779B97F4A7C15) | 1;
            let mut keyed: Vec<(i64, usize)> = order.iter().map(|&ni| (self.nets[ni].hp, ni)).collect();
            for k in keyed.iter_mut() {
                let r = (self.rand() % 1000) as i64;
                k.0 = k.0 / 1000 * (500 + r);
            }
            keyed.sort();
            order = keyed.into_iter().map(|(_, ni)| ni).collect();
        }
        let mut pres = PRES0;
        let mut iters = 0;
        let planar_iters: usize = std::env::var("PCBR_PLANAR_ITERS").ok().and_then(|s| s.parse().ok()).unwrap_or(PLANAR_ITERS);
        let planar_stall: usize = std::env::var("PCBR_PLANAR_STALL").ok().and_then(|s| s.parse().ok()).unwrap_or(2);
        let pres_max: f32 = std::env::var("PCBR_PMAX").ok().and_then(|s| s.parse().ok()).unwrap_or(PRES_MAX);
        let rr_all = std::env::var_os("PCBR_RRALL").is_some();
        // once the conflict count has not improved for k iterations (PCBR_RRSTALL=k, default 6; 0 = off),
        // every routed net is re-planned each iteration from then on (sequential path only). Re-planning
        // only the conflicting nets deadlocks where a net that is not in conflict boxes in a pin (0559: a
        // neighbour's diagonal in front of a connector pad); classic PathFinder lets it move. Box A/B at
        // 6943046, k=6 vs off: PW-679 strict-fail set all four 8 -> 9, PW-M 24 -> 25, PW-T2 113 -> 113,
        // no board lost.
        let rr_stall: usize = std::env::var("PCBR_RRSTALL").ok().and_then(|s| s.parse().ok()).unwrap_or(6);
        let mut rr_on = false;
        if planar {
            for ni in 0..self.nets.len() {
                self.nets[ni].vias = false;
            }
        }
        let t_neg0 = self.elapsed();
        if std::env::var_os("PCBR_BUS").is_some() {
            // bus pre-pass (experiment): its complete nets keep their copper through the first pass
            let done = self.bus_prepass(chk);
            order.retain(|&ni| !done.contains(&ni));
        }
        self.pass0 = true;
        self.route_many(chk, &order, false, pres);
        self.pass0 = false;
        // length of the last routing pass (the switch test of auto boards)
        let mut t_pass = self.elapsed() - t_neg0;
        // all-net passes (PCBR_RRSTALL) cost about one first pass each; they run only while one more fits
        // in the first half of what this negotiation has left before its deadline, so that iterations,
        // strict mode and repair keep their time (each portfolio attempt gets its own half)
        let t_full = t_pass;
        // PCBR_S3_WALL: nets the first pass left `blocked` are flooded once more, with the larger cap
        self.probe_blocked(chk);
        let rr_budget = t_neg0 + 0.5 * (self.deadline - t_neg0);
        let mut best_ncf = usize::MAX;
        let mut stall = 0;
        // PCBR_S3_NEGSTALL=k[:eps] (12-08, default off): negotiation ends once the conflict count has not dropped below
        // (1 - eps) x its best for k iterations (eps default 0.02), so strict mode and repair get the rest of the budget.
        // Why: strict's deadline is limit x 0.9 = NEGFRAC's on M1 boards, so a run that negotiates to its deadline only
        // salvages; lane 12-08 at equal work: H15 40 its + strict / repair oc 209 vs 67 its 287, H19 191 vs 225; H19 /
        // H20 conflicts flat from it ~13 (2400 / 3000).
        let negstall: Option<(usize, f64)> = std::env::var("PCBR_S3_NEGSTALL").ok().and_then(|s| {
            let mut p = s.trim().split(':');
            let k = p.next()?.trim().parse::<usize>().ok()?;
            let e = p.next().and_then(|x| x.trim().parse::<f64>().ok()).unwrap_or(0.02).clamp(0.0, 0.5);
            if k > 0 { Some((k, e)) } else { None }
        });
        let (mut ns_best, mut ns_stall) = (f64::INFINITY, 0usize);
        for it in 1..=max_iter {
            iters = it;
            let (ncf, cfl0) = self.add_history(chk);
            if self.auto && it <= 2 {
                // too slow for the sequential path: the first pass takes a large share of the time, or
                // after iteration 1 many conflicts are left and few more iterations fit
                let left = self.deadline - self.elapsed();
                let slow = if it == 1 { t_pass > (self.deadline - t_neg0) * SWITCH_INIT } else { left < t_pass * self.switch_iters && ncf >= SWITCH_CF };
                if slow {
                    self.switch_big(chk, it);
                }
            }
            if let (true, Some((hv, hw))) = (self.lam_adapt, self.href) {
                // ARCH 搂4.3: vias dearer while the via margin is the smaller one, cheaper while the length margin is.
                // The margins are the human's, so this runs only with PCBR_HUMAN_REF=1 (measurement)
                if hv > 0 && hw > 0 {
                    let (mut v, mut wl) = (0usize, 0.0f64);
                    for ni in 0..self.nets.len() {
                        let (a, b) = self.net_vias_wl(ni);
                        v += a;
                        wl += b;
                    }
                    let (mv, mw) = (1.0 - v as f64 / hv as f64, 1.0 - wl / hw as f64);
                    self.lam = (self.lam as f64 * (2.0 * (mw - mv)).exp()).clamp(0.25, 4.0) as f32;
                }
            }
            if std::env::var("PCBR_CFDUMP").ok().and_then(|s| s.parse::<usize>().ok()) == Some(it) {
                self.dump_conflicts(chk, 400);
            }
            if std::env::var_os("PCBR_NETTIME").is_some() {
                let open = (0..self.nets.len()).filter(|&ni| !self.rts[ni].complete).count();
                // debug scans do not count on the work clock (traces must not change the result)
                let vs0 = self.vt_scan.load(Relaxed);
                let cfl = self.conflicting_nets(chk);
                self.vt_scan.store(vs0, Relaxed);
                let mut part: HashMap<usize, (usize, usize)> = HashMap::new();
                for &(ni, nb) in &cfl {
                    let e = part.entry(ni).or_insert((0, 0));
                    e.0 += nb;
                    for p in self.scan(chk, ni).1 {
                        part.entry(p).or_insert((0, 0)).1 += 1;
                    }
                }
                let mut top: Vec<(usize, (usize, usize))> = part.into_iter().collect();
                top.sort_by_key(|&(ni, (a, b))| (std::cmp::Reverse(a + b), ni));
                let mut names: Vec<String> = top.iter().take(6).map(|&(ni, (a, b))| format!("{}:{}p/{}n", chk.board.nets[self.nets[ni].net as usize].name, a, b)).collect();
                // copper per layer (mm) and vias, plane nets / others
                let nl = self.lat.nl as usize;
                let (mut lp, mut lo) = (vec![0.0f64; nl], vec![0.0f64; nl]);
                let (mut vp, mut vo) = (0usize, 0usize);
                for (ni, rt) in self.rts.iter().enumerate() {
                    for pc in &rt.pieces {
                        match pc {
                            Piece::Seg { layer, a, b, .. } => {
                                let v = if self.nets[ni].plane { &mut lp } else { &mut lo };
                                v[*layer as usize] += crate::length::seg_len(*a, *b) / 1e6;
                            }
                            Piece::Via { .. } => {
                                if self.nets[ni].plane {
                                    vp += 1
                                } else {
                                    vo += 1
                                }
                            }
                        }
                    }
                }
                names.push(format!("plane mm {:?} vias {} / other mm {:?} vias {}", lp.iter().map(|x| x.round() as i64).collect::<Vec<_>>(), vp, lo.iter().map(|x| x.round() as i64).collect::<Vec<_>>(), vo));
                eprintln!("iter {} conflicts {} nets {} open {} pres {:.2} lam {:.2} replans {} t {:.1} top {:?}", it, ncf, cfl.len(), open, pres, self.lam, self.replans, self.elapsed(), names);
            }
            if ncf == 0 && (0..self.nets.len()).all(|ni| self.rts[ni].complete || self.rts[ni].reason == "no-access" || self.nets[ni].vias == self.nets[ni].vias_ok) {
                break;
            }
            if self.out_of_time() {
                break;
            }
            if let Some((k, e)) = negstall {
                if (ncf as f64) < ns_best * (1.0 - e) {
                    ns_best = ncf as f64;
                    ns_stall = 0;
                } else {
                    ns_stall += 1;
                }
                if ns_stall >= k {
                    self.negstall_it = it;
                    break;
                }
            }
            if ncf < best_ncf {
                best_ncf = ncf;
                stall = 0;
            } else {
                stall += 1;
            }
            // PCBR_S3_PSCHED: on a big board the fixed factor leaves pres far below its working range when the deadline
            // allows few iterations (H07 at the base limit: 5 iterations, pres 8, 4448 conflicts left to strict mode);
            // the factor here is at least what reaches P by the deadline, iterations costing what the last pass did
            let mut mul = self.pres_mul;
            // not after the first pass: it plans every net, so its cost undercounts the iterations left (B4MPS: a faster
            // early ramp on boards that converge, S3 class +76 over 35 boards)
            if self.psched > 0.0 && pres < self.psched && (it >= 2 || std::env::var_os("PCBR_S3_PSCHED_IT1").is_some()) {
                let left = (self.deadline - self.elapsed()).max(0.0);
                let n_left = (left / t_pass.max(1e-3)).floor().max(1.0);
                mul = mul.max((self.psched / pres).powf((1.0 / n_left) as f32));
            }
            pres = (pres * mul).min(pres_max);
            let rr_fits = self.elapsed() + t_full.max(if rr_on { t_pass } else { 0.0 }) <= rr_budget;
            if rr_stall > 0 && !rr_on && !self.big && stall >= rr_stall && rr_fits {
                rr_on = true;
                if std::env::var("PCBR_DEBUG").is_ok() {
                    eprintln!("iter {}: all nets re-planned from now on ({} conflicts, stall {})", it, ncf, stall);
                }
            } else if rr_on && !rr_fits {
                rr_on = false;
                if std::env::var("PCBR_DEBUG").is_ok() {
                    eprintln!("iter {}: all-net passes stop (time)", it);
                }
            }
            // no copper changed since the history scan: its conflicting nets are current
            let cf: Vec<usize> = cfl0.iter().map(|&(ni, _)| ni).collect();
            let mut todo = cf.clone();
            if (rr_all || rr_on) && ncf > 0 {
                // PCBR_RRALL (experiment): every routed net is re-planned each iteration (classic PathFinder)
                for ni in 0..self.nets.len() {
                    if self.rts[ni].reason != "no-access" && !todo.contains(&ni) {
                        todo.push(ni);
                    }
                }
            }
            // incomplete nets get another chance too (with vias if they may have them)
            for ni in 0..self.nets.len() {
                if !self.rts[ni].complete && self.rts[ni].reason != "no-access" && !todo.contains(&ni) {
                    todo.push(ni);
                }
                if !self.rts[ni].complete {
                    if std::env::var("PCBR_DEBUG").is_ok() && !self.nets[ni].vias && self.nets[ni].vias_ok {
                        eprintln!("iter {}: vias on for net {} (incomplete: {})", it, self.nets[ni].net, self.rts[ni].reason);
                    }
                    self.nets[ni].vias = self.nets[ni].vias_ok;
                }
            }
            // vias for one conflicting net at a time (the one in most conflicts), each time the
            // conflict count has stalled; all of them after planar_iters
            if it >= planar_iters {
                for &ni in &cf {
                    self.nets[ni].vias = self.nets[ni].vias_ok;
                }
            } else if stall >= planar_stall {
                let cands: Vec<(usize, usize)> = cfl0.iter().copied().filter(|&(ni, _)| !self.nets[ni].vias && self.nets[ni].vias_ok).collect();
                let cand = if seed == 0 || cands.is_empty() { cands.iter().copied().max_by_key(|&(ni, n)| (n, self.nets[ni].hp)) } else { let k = (self.rand() % cands.len() as u64) as usize; Some(cands[k]) };
                if let Some((ni, _)) = cand {
                    if std::env::var("PCBR_DEBUG").is_ok() {
                        eprintln!("iter {}: vias on for net {} (conflict, stall {})", it, self.nets[ni].net, stall);
                    }
                    self.nets[ni].vias = true;
                    stall = 0;
                    best_ncf = usize::MAX;
                }
            }
            todo.sort_by_key(|&ni| self.order_key(ni));
            let tr = self.elapsed();
            self.route_many(chk, &todo, false, pres);
            t_pass = self.elapsed() - tr;
            // PCBR_S3_LATEKEEP (review 丙6): the pass as if it had planned the nets it kept (the big-board switch test)
            if self.lk.on {
                t_pass += std::mem::take(&mut self.lk.pass_work);
            }
            self.probe_blocked(chk);
        }
        iters
    }

    /// Strict mode: while conflicts remain, rip the worst net and reroute it with conflicts forbidden.
    fn strict(&mut self, chk: &mut Checker) {
        self.bk_stage = 1;
        // conflict counts kept incrementally: a strict re-route (or a failed one, which leaves the net
        // ripped) removes the net's conflicts and those of its partners with it, and adds none
        let mut cf: std::collections::BTreeMap<usize, usize> = self.conflicting_nets(chk).into_iter().collect();
        if self.overlap && self.pool.len() > 1 {
            // large boards: the worst conflicting nets in batches, planned strictly in parallel rounds;
            // a plan that hits copper committed earlier in its round is planned again (the last round
            // one net at a time, so that nothing committed here conflicts)
            while cf.len() > 1 && !self.out_of_time() {
                let mut order: Vec<(usize, usize)> = cf.iter().map(|(&ni, &n)| (ni, n)).collect();
                if self.strict_lo {
                    order.sort_by_key(|&(ni, n)| (self.strict_late(ni), n, self.nets[ni].hp, ni));
                } else {
                    order.sort_by_key(|&(ni, n)| (self.strict_late(ni), std::cmp::Reverse(n), std::cmp::Reverse(self.nets[ni].hp), std::cmp::Reverse(ni)));
                }
                let batch: Vec<usize> = order.iter().take(self.batch_size.max(2)).map(|&(ni, _)| ni).collect();
                let mut partners: Vec<usize> = Vec::new();
                for &ni in &batch {
                    for p in self.scan(chk, ni).1 {
                        if !partners.contains(&p) && !batch.contains(&p) {
                            partners.push(p);
                        }
                    }
                }
                let snaps: Vec<NetRt> = if self.salvage { batch.iter().map(|&ni| self.snapshot(ni)).collect() } else { Vec::new() };
                for &ni in &batch {
                    self.strict_rip(chk, ni);
                }
                let mut pending = batch.clone();
                let mut in_round = vec![false; self.nets.len()];
                for _round in 0..self.replan_rounds.max(1).saturating_sub(1) {
                    let plans = self.plan_batch(chk, &pending, true, 0.0);
                    in_round.iter_mut().for_each(|x| *x = false);
                    let mut again = Vec::new();
                    for (&ni, plan) in pending.iter().zip(plans) {
                        if self.plan_hits(chk, ni, &plan, &in_round) {
                            again.push(ni);
                            continue;
                        }
                        self.commit_plan(chk, ni, plan);
                        in_round[ni] = true;
                    }
                    pending = again;
                    if pending.is_empty() {
                        break;
                    }
                }
                for &ni in &pending {
                    if self.out_of_time() {
                        if self.salvage {
                            // no time to re-route: its negotiated copper back, minus the conflicting pieces
                            let i = batch.iter().position(|&x| x == ni).unwrap();
                            self.restore(chk, ni, snaps[i].clone());
                            self.salvage_net(chk, ni, "time");
                        } else {
                            self.rts[ni].reason = "time";
                        }
                        continue;
                    }
                    self.route_net(chk, ni, true, 0.0);
                }
                // strict plans cut short by the deadline: the negotiated copper minus its conflicts instead
                if self.salvage {
                    for (i, &ni) in batch.iter().enumerate() {
                        if !self.rts[ni].complete && self.rts[ni].reason == "time" {
                            self.restore(chk, ni, snaps[i].clone());
                            self.salvage_net(chk, ni, "time");
                        } else if !self.rts[ni].complete && self.zp_on(ni) {
                            self.zp_keep_strict(chk, ni, snaps[i].clone());
                        }
                    }
                }
                for p in batch.iter().copied().chain(partners) {
                    let (bad, _) = self.scan(chk, p);
                    if bad.is_empty() {
                        cf.remove(&p);
                    } else {
                        cf.insert(p, bad.len());
                    }
                }
            }
        }
        while !cf.is_empty() {
            let (&ni, _) = if self.strict_lo {
                cf.iter().min_by_key(|&(&ni, &n)| (self.strict_late(ni), n, self.nets[ni].hp, ni)).unwrap()
            } else {
                cf.iter().max_by_key(|&(&ni, &n)| (!self.strict_late(ni), n, self.nets[ni].hp, ni)).unwrap()
            };
            let (_, partners) = self.scan(chk, ni);
            if !self.out_of_time() {
                let snap = if self.salvage { Some(self.snapshot(ni)) } else { None };
                self.strict_rip(chk, ni);
                self.route_net(chk, ni, true, 0.0);
                if let Some(s) = snap {
                    if !self.rts[ni].complete && self.rts[ni].reason == "time" {
                        self.restore(chk, ni, s);
                        self.salvage_net(chk, ni, "time");
                    } else if !self.rts[ni].complete && self.zp_on(ni) {
                        self.zp_keep_strict(chk, ni, s);
                    }
                }
            } else if self.salvage {
                // no time to re-route: keep the negotiated copper minus its conflicting pieces
                self.salvage_net(chk, ni, "time");
            } else {
                self.rip(chk, ni);
                self.rts[ni].reason = "time";
            }
            cf.remove(&ni);
            for p in std::iter::once(ni).chain(partners) {
                let (bad, _) = self.scan(chk, p);
                if bad.is_empty() {
                    cf.remove(&p);
                } else {
                    cf.insert(p, bad.len());
                }
            }
        }
    }

    /// Remove the pieces of net ni that conflict with anything (exact, checker API) and keep the rest:
    /// the net is then legal but open (fewer open connections than ripping it whole).
    fn salvage_net(&mut self, chk: &mut Checker, ni: usize, reason: &'static str) {
        let (bad, _) = self.scan(chk, ni);
        let snap = self.snapshot(ni);
        self.rip(chk, ni);
        let mut keep: Vec<bool> = (0..snap.pieces.len()).map(|k| bad.binary_search(&k).is_err()).collect();
        // PCBR_S3_PLANETGT: a plane-mode net drops a via left with nothing of its own copper on it
        if self.pt_mode(ni) {
            self.pt_salvage_keep(ni, &snap.pieces, &mut keep);
        }
        let mut pt_vias = Vec::new();
        for (k, pc) in snap.pieces.into_iter().enumerate() {
            if keep[k] {
                if let Piece::Via { p, span, .. } = &pc {
                    if snap.pt_vias.contains(&(*p, *span)) {
                        pt_vias.push((*p, *span));
                    }
                }
                self.commit_piece(chk, ni, pc);
            }
        }
        self.rts[ni].keep = snap.keep;
        self.rts[ni].pt_vias = pt_vias;
        // (fixed vias never conflict: their joins stay)
        self.rts[ni].fv_join = snap.fv_join;
        self.rts[ni].complete = false;
        self.rts[ni].reason = reason;
    }

    /// PCBR_S3_ZPARTIAL: net ni has a zone and the switch is on.
    fn zp_on(&self, ni: usize) -> bool {
        self.zpartial && self.zp_zone.get(ni).copied().unwrap_or(false)
    }

    /// PCBR_S3_ZPARTIAL: a negotiation re-plan of net ni is about to start: its copper now (None: no zone, switch
    /// off, or strict).
    fn zp_snap(&self, ni: usize, strict: bool) -> Option<NetRt> {
        if !strict && self.zp_on(ni) {
            Some(self.snapshot(ni))
        } else {
            None
        }
    }

    /// PCBR_S3_ZPARTIAL, negotiation: the deadline cut net ni's re-plan short (OPEN `time`); its copper from before the
    /// re-plan comes back when that copper joins more of its pin groups. Conflicts are allowed here: strict mode (its
    /// salvage when out of time) leaves the net legal.
    fn zp_keep_time(&mut self, chk: &mut Checker, ni: usize, before: Option<NetRt>) {
        let Some(old) = before else { return };
        if self.rts[ni].complete || self.rts[ni].reason != "time" {
            return;
        }
        self.zp[0] += 1;
        if self.open_conn_rt(ni, &old) < self.open_connections(ni) {
            self.zp[1] += 1;
            self.restore(chk, ni, old);
        }
    }

    /// PCBR_S3_ZPARTIAL, strict mode: net ni (with a zone) was ripped from `old`, re-planned strictly and left open; its
    /// old copper minus the pieces that conflict now (salvage_net, legal) replaces the plan when it joins more of its
    /// pin groups.
    fn zp_keep_strict(&mut self, chk: &mut Checker, ni: usize, old: NetRt) {
        self.zp[2] += 1;
        let new = self.snapshot(ni);
        let oc_new = self.open_connections(ni);
        let why = self.rts[ni].reason;
        self.restore(chk, ni, old);
        self.salvage_net(chk, ni, why);
        if self.open_connections(ni) < oc_new {
            self.zp[3] += 1;
        } else {
            self.restore(chk, ni, new);
        }
    }

    /// PCBR_KEEP: rip net ni's conflicting pieces and the copper that no longer joins two pin groups;
    /// keep the rest committed and set the seed its next plan grows from. Nothing worth keeping: the
    /// net is ripped whole (no seed).
    /// PCBR_S3_STRICT_BIGLAST=<k> (0 = off): strict mode takes plane-mode nets and nets of >= k pin groups after all
    /// others. H07 base: the first strict batch held net 2 (606 groups), 246, 1, 294 (71 / 34 / 34 / 12 wall s, all
    /// failed); the batch's makespan ate the strict time and 194 nets were cut (`time`)
    fn strict_late(&self, ni: usize) -> bool {
        self.strict_biglast > 0 && (self.pt_mode(ni) || self.nets[ni].groups.len() >= self.strict_biglast)
    }

    /// Strict mode's rip-up of a conflicting net: whole, or with PCBR_S3_STRICTKEEP=<k> a net of >= k pin groups (not
    /// plane-mode) loses only its conflicting pieces and its strict plan grows from the rest (rip_keep). H07 base: the
    /// strict re-plan of net 2 (606 groups) took 383 searches and 69 wall s, and the 190 nets behind it got no turn
    fn strict_rip(&mut self, chk: &mut Checker, ni: usize) {
        if self.strict_keep > 0 && self.nets[ni].groups.len() >= self.strict_keep && !self.pt_mode(ni) {
            self.rip_keep(chk, ni);
        } else {
            self.rip(chk, ni);
        }
    }

    fn rip_keep(&mut self, chk: &mut Checker, ni: usize) {
        if self.seeds.len() < self.nets.len() {
            self.seeds.resize(self.nets.len(), None);
        }
        self.seeds[ni] = None;
        let (bad, _) = self.scan(chk, ni);
        let snap = self.snapshot(ni);
        self.tick(snap.pieces.len() as f64 * W_SCAN);
        self.rip(chk, ni);
        // an access stub (its segments all carry the stub's one lattice node) joins its pad to the
        // lattice only whole: a stub that lost a segment is dropped with the rest of it
        let stub_node = |pc: &Piece| -> Option<u32> {
            match pc {
                Piece::Seg { nodes, .. } if nodes.len() == 1 => Some(nodes[0]),
                _ => None,
            }
        };
        let mut broken: Vec<u32> = bad.iter().filter_map(|&k| stub_node(&snap.pieces[k])).collect();
        broken.sort_unstable();
        let pieces: Vec<Piece> = snap.pieces.into_iter().enumerate().filter(|(k, pc)| bad.binary_search(k).is_err() && stub_node(pc).map_or(true, |n| broken.binary_search(&n).is_err())).map(|(_, p)| p).collect();
        let groups = &self.nets[ni].groups;
        let (np, ng) = (pieces.len(), groups.len());
        if np == 0 || ng < 2 {
            return;
        }
        let mut par: Vec<usize> = (0..np + ng).collect();
        fn find(par: &mut [usize], mut a: usize) -> usize {
            while par[a] != a {
                par[a] = par[par[a]];
                a = par[a];
            }
            a
        }
        // (node, piece, the node is an end of the piece): pieces touch where a node is an end of at least
        // one of them (end to end, or a T onto the other's run); runs that only cross at interior nodes
        // do not touch in the output copper
        let mut occ: Vec<(u32, usize, bool, usize)> = Vec::new();
        for (k, pc) in pieces.iter().enumerate() {
            let ns = pc.nodes();
            for (i, &n) in ns.iter().enumerate() {
                occ.push((n, k, matches!(pc, Piece::Via { .. }) || i == 0 || i + 1 == ns.len(), i));
            }
        }
        occ.sort_unstable();
        let span_of = |occ: &[(u32, usize, bool, usize)], n: u32| -> (usize, usize) {
            let lo = occ.partition_point(|o| o.0 < n);
            (lo, lo + occ[lo..].partition_point(|o| o.0 == n))
        };
        let mut i = 0;
        while i < occ.len() {
            let (_, j) = span_of(&occ, occ[i].0);
            if let Some(e) = occ[i..j].iter().find(|o| o.2) {
                let ke = e.1;
                for o in &occ[i..j] {
                    let (ra, rb) = (find(&mut par, o.1), find(&mut par, ke));
                    par[ra] = rb;
                }
            }
            i = j;
        }
        // stub pieces by their lattice node
        let mut stubs: Vec<(u32, usize)> = pieces.iter().enumerate().filter_map(|(k, pc)| stub_node(pc).map(|n| (n, k))).collect();
        stubs.sort_unstable();
        for (gi, g) in groups.iter().enumerate() {
            for a in g.all_access() {
                let hit = if a.segs.is_empty() {
                    // on-pad access: a piece must end at the node (a run through it does not end in the pad)
                    let (lo, hi) = span_of(&occ, a.node);
                    occ[lo..hi].iter().find(|o| o.2).map(|o| o.1)
                } else {
                    // stub access: every segment of the stub must be kept
                    let lo = stubs.partition_point(|s| s.0 < a.node);
                    let at_node = &stubs[lo..lo + stubs[lo..].partition_point(|s| s.0 == a.node)];
                    let mut first = None;
                    for &(s0, s1) in &a.segs {
                        let k = at_node.iter().map(|s| s.1).find(|&k| matches!(&pieces[k], Piece::Seg { a: pa, b: pb, .. } if (s0, s1) == (*pa, *pb) || (s1, s0) == (*pa, *pb)));
                        match k {
                            Some(k) => {
                                first.get_or_insert(k);
                            }
                            None => {
                                first = None;
                                break;
                            }
                        }
                    }
                    first
                };
                if let Some(k) = hit {
                    let (ra, rb) = (find(&mut par, np + gi), find(&mut par, k));
                    par[ra] = rb;
                }
            }
        }
        // components in order of their first pin group; kept if they join >= 2 groups
        let mut cid = vec![usize::MAX; np + ng];
        let mut cgroups: Vec<Vec<usize>> = Vec::new();
        for gi in 0..ng {
            let r = find(&mut par, np + gi);
            if cid[r] == usize::MAX {
                cid[r] = cgroups.len();
                cgroups.push(Vec::new());
            }
            cgroups[cid[r]].push(gi);
        }
        let main = (0..cgroups.len()).filter(|&c| cgroups[c].len() >= 2).max_by_key(|&c| (cgroups[c].len(), std::cmp::Reverse(c)));
        let Some(main) = main else {
            return;
        };
        let mut seed = Seed { conn: vec![false; ng], ..Default::default() };
        let mut cmap = vec![usize::MAX; cgroups.len()];
        for (c, gs) in cgroups.iter().enumerate() {
            if c == main {
                for &g in gs {
                    seed.conn[g] = true;
                }
            } else if gs.len() >= 2 {
                cmap[c] = seed.comps.len();
                seed.comps.push((Vec::new(), gs.clone(), (i64::MAX, i64::MAX, i64::MIN, i64::MIN)));
            }
        }
        // dead ends (their far part was ripped): a run is cut back to its last contact (a pad, or another
        // kept piece's end; at its own ends also a T onto another run), a via or stub without contact at
        // one end is dropped; until nothing changes. Contacts the components were built from stay.
        let mut keepk: Vec<bool> = (0..np)
            .map(|k| {
                let c = cid[find(&mut par, k)];
                c != usize::MAX && (c == main || cmap[c] != usize::MAX)
            })
            .collect();
        let mut rng: Vec<(usize, usize)> = pieces.iter().map(|pc| (0, pc.nodes().len() - 1)).collect();
        let mut padn: Vec<u32> = groups.iter().flat_map(|g| g.acc.iter().filter(|a| a.segs.is_empty()).map(|a| a.node)).collect();
        padn.sort_unstable();
        padn.dedup();
        loop {
            let mut changed = false;
            for k in 0..np {
                if !keepk[k] {
                    continue;
                }
                // another kept piece holds node n (anywhere in its live range / at one of its live ends)
                let held = |n: u32, ends_only: bool, keepk: &[bool], rng: &[(usize, usize)]| -> bool {
                    let (lo, hi) = span_of(&occ, n);
                    occ[lo..hi].iter().any(|o| {
                        let (a, b) = rng[o.1];
                        o.1 != k && keepk[o.1] && o.3 >= a && o.3 <= b && (!ends_only || matches!(pieces[o.1], Piece::Via { .. }) || o.3 == a || o.3 == b)
                    })
                };
                let ns = pieces[k].nodes();
                let contact = |i: usize, end: bool, keepk: &[bool], rng: &[(usize, usize)]| padn.binary_search(&ns[i]).is_ok() || held(ns[i], !end, keepk, rng);
                match &pieces[k] {
                    Piece::Seg { .. } if ns.len() > 1 => {
                        let (lo, hi) = rng[k];
                        let first = (lo..=hi).find(|&i| contact(i, i == lo, &keepk, &rng));
                        let last = (lo..=hi).rev().find(|&i| contact(i, i == hi, &keepk, &rng));
                        match (first, last) {
                            (Some(a), Some(b)) if a < b => {
                                if (a, b) != (lo, hi) {
                                    rng[k] = (a, b);
                                    changed = true;
                                }
                            }
                            _ => {
                                keepk[k] = false;
                                changed = true;
                            }
                        }
                    }
                    _ => {
                        if (0..ns.len()).any(|i| !contact(i, true, &keepk, &rng)) {
                            keepk[k] = false;
                            changed = true;
                        }
                    }
                }
            }
            if !changed {
                break;
            }
        }
        let mut kept = Vec::new();
        for (k, pc) in pieces.into_iter().enumerate() {
            if !keepk[k] {
                continue;
            }
            let pc = match pc {
                Piece::Seg { layer, prof, nodes, .. } if nodes.len() > 1 && rng[k] != (0, nodes.len() - 1) => {
                    let (a, b) = rng[k];
                    Piece::Seg { layer, a: self.lat.node_pos(nodes[a]), b: self.lat.node_pos(nodes[b]), prof, nodes: nodes[a..=b].to_vec() }
                }
                pc => pc,
            };
            let c = cid[find(&mut par, k)];
            if let Piece::Via { p, span, .. } = &pc {
                seed.vias.push((*p, *span));
            }
            if c == main {
                seed.tree.extend_from_slice(pc.nodes());
            } else {
                let e = &mut seed.comps[cmap[c]];
                for &n in pc.nodes() {
                    let (x, y) = self.lat.xy_of(n);
                    e.2 = (e.2 .0.min(x as i64), e.2 .1.min(y as i64), e.2 .2.max(x as i64), e.2 .3.max(y as i64));
                }
                e.0.extend_from_slice(pc.nodes());
            }
            kept.push(pc);
        }
        for pc in kept {
            self.commit_piece(chk, ni, pc);
        }
        self.rts[ni].keep = snap.keep;
        self.rts[ni].complete = false;
        self.rts[ni].reason = "kept";
        self.seeds[ni] = Some(seed);
    }

    /// Nets left open: reroute strictly; failing that, route with conflicts against at most 3 nets,
    /// rip those, reroute them strictly; keep the change only if every net involved completes.
    fn repair(&mut self, chk: &mut Checker, rounds: usize) {
        self.bk_stage = 2;
        for _ in 0..rounds {
            let open: Vec<usize> = (0..self.nets.len()).filter(|&ni| !self.rts[ni].complete && self.rts[ni].reason != "no-access").collect();
            if open.is_empty() || self.out_of_time() {
                return;
            }
            let mut progress = false;
            for ni in open {
                if self.out_of_time() {
                    return;
                }
                let before = self.snapshot(ni);
                self.rip(chk, ni);
                if self.route_net(chk, ni, true, 0.0) {
                    progress = true;
                    continue;
                }
                // negotiated attempt: which nets block the cheapest route through others' copper?
                self.rip(chk, ni);
                let ok = self.route_net(chk, ni, false, 50.0);
                let (_, partners) = self.scan(chk, ni);
                self.rip(chk, ni);
                if !ok || partners.is_empty() || partners.len() > 3 {
                    self.restore(chk, ni, before);
                    continue;
                }
                let snaps: Vec<(usize, NetRt)> = partners.iter().map(|&p| (p, self.snapshot(p))).collect();
                for &p in &partners {
                    self.rip(chk, p);
                }
                // re-route the whole set strictly in several orders, vias at full and at a quarter price
                let mut set = vec![ni];
                set.extend_from_slice(&partners);
                let mut orders = vec![set.clone()];
                for i in 1..set.len() {
                    let mut o = set.clone();
                    o.swap(0, i);
                    orders.push(o);
                }
                let mut rev = set.clone();
                rev.reverse();
                if !orders.contains(&rev) {
                    orders.push(rev);
                }
                let mut solved = false;
                'ord: for order in &orders {
                    for vs in [1.0f32, 0.25] {
                        if self.out_of_time() {
                            break 'ord;
                        }
                        self.via_scale = vs;
                        let mut all = true;
                        for &x in order {
                            if !self.route_net(chk, x, true, 0.0) {
                                if std::env::var("PCBR_DEBUG").is_ok() {
                                    eprintln!("repair: open net {} order {:?} vias x{}: net {} fails ({})", self.nets[ni].net, order.iter().map(|&o| self.nets[o].net).collect::<Vec<_>>(), vs, self.nets[x].net, self.rts[x].reason);
                                }
                                all = false;
                                break;
                            }
                        }
                        if all {
                            solved = true;
                            break 'ord;
                        }
                        for &x in order {
                            self.rip(chk, x);
                        }
                    }
                }
                self.via_scale = 1.0;
                if solved {
                    progress = true;
                    continue;
                }
                // revert, then the recursive rip-up
                for &x in &set {
                    self.rip(chk, x);
                }
                for (p, s) in snaps {
                    self.restore(chk, p, s);
                }
                self.rip(chk, ni);
                if self.fix(chk, ni, 3) {
                    progress = true;
                    continue;
                }
                self.restore(chk, ni, before);
            }
            if !progress {
                return;
            }
        }
    }

    /// PCBR_S3_SFSWEEP=1 (design\H_STRICTFAIL_DESIGN_20261121.md B2.2 / B2.4, level 1): the strict retry sweep, called
    /// by attempt() with the repair deadline set. It runs to `t0 + SFS_SHARE x (repair deadline - t0)` with every search
    /// capped at SFS_CAP pops; the deadline and the cap are put back on every way out. On the work clock only.
    fn sf_sweep(&mut self, chk: &mut Checker) {
        let t0 = self.elapsed();
        let rep = self.deadline;
        let end = t0 + SFS_SHARE * (rep - t0);
        self.sfs_st[SF_CALLS] += 1;
        if end <= t0 {
            self.sfs_st[SF_NO_TIME] += 1;
            return;
        }
        self.deadline = end;
        let cap0 = self.sfs_cap.replace(SFS_CAP);
        self.sf_retry(chk);
        self.sfs_cap = cap0;
        self.deadline = rep;
        self.sfs_work += self.elapsed() - t0;
    }

    /// The sweep's list: nets not complete, reason `strict-fail`, no dead pin group (as to_routes' `walled` test), not
    /// plane-mode, not zp_on, board kind not Z; by (HPWL, net index) ascending.
    fn sf_list(&self, chk: &Checker) -> Vec<usize> {
        let mut v: Vec<usize> = (0..self.nets.len())
            .filter(|&ni| {
                let rt = &self.rts[ni];
                !rt.complete
                    && rt.reason == "strict-fail"
                    && !self.nets[ni].groups.iter().any(|g| g.dead)
                    && !self.pt_mode(ni)
                    && !self.zp_on(ni)
                    && chk.board.nets[self.nets[ni].net as usize].kind != 'Z'
            })
            .collect();
        v.sort_by_key(|&ni| (self.nets[ni].hp, ni));
        v
    }

    /// The retry pass (B2.4): up to SFS_PASSES passes over sf_list while the pass before completed a net. Per net: rip,
    /// a strict route; kept when complete or with fewer open connections than before, else its copper and reason back.
    /// Nets not reached in the first pass are counted (SF_SKIPPED). SF_OC0 / SF_OC1: the first list's open connections
    /// before / after the sweep.
    fn sf_retry(&mut self, chk: &mut Checker) {
        let first = self.sf_list(chk);
        self.sfs_st[SF_LIST] += first.len() as u64;
        self.sfs_st[SF_OC0] += first.iter().map(|&ni| self.open_connections(ni) as u64).sum::<u64>();
        let mut tried = vec![false; self.nets.len()];
        for pass in 0..SFS_PASSES {
            let list = if pass == 0 { first.clone() } else { self.sf_list(chk) };
            let mut done = 0usize;
            for (i, &ni) in list.iter().enumerate() {
                if self.out_of_time() {
                    if pass == 0 {
                        self.sfs_st[SF_SKIPPED] += (list.len() - i) as u64;
                    }
                    break;
                }
                self.sfs_st[SF_TRIED] += 1;
                if !tried[ni] {
                    tried[ni] = true;
                    self.sfs_st[SF_NETS] += 1;
                }
                let oc0 = self.open_connections(ni);
                let before = self.snapshot(ni);
                self.rip(chk, ni);
                if self.route_net(chk, ni, true, 0.0) {
                    done += 1;
                    self.sfs_st[SF_COMPLETED] += 1;
                    self.sfs_st[SF_CONN] += oc0 as u64;
                    continue;
                }
                let oc1 = self.open_connections(ni);
                if oc1 < oc0 {
                    self.sfs_st[SF_IMPROVED] += 1;
                    self.sfs_st[SF_CONN] += (oc0 - oc1) as u64;
                } else {
                    self.restore(chk, ni, before);
                }
            }
            if done == 0 {
                break;
            }
        }
        self.sfs_st[SF_OC1] += first.iter().map(|&ni| self.open_connections(ni) as u64).sum::<u64>();
    }

    /// Open connections of net ni (pin groups - 1 - joins made by its copper): pieces sharing a lattice
    /// node are joined; a group is on a piece through an access node inside its pad, or through its stub.
    fn open_connections(&self, ni: usize) -> usize {
        self.open_conn_rt(ni, &self.rts[ni])
    }

    /// open_connections of net ni if `rt` were its copper.
    fn open_conn_rt(&self, ni: usize, rt: &NetRt) -> usize {
        let groups = &self.nets[ni].groups;
        if rt.complete || groups.len() < 2 {
            return 0;
        }
        // PCBR_S3_PLANETGT: a plane-mode net counts with its plane root (P10)
        if self.pt_mode(ni) {
            return self.open_conn_geo(ni, rt);
        }
        let pieces = &rt.pieces;
        let np = pieces.len();
        let mut par: Vec<usize> = (0..np + groups.len()).collect();
        fn find(par: &mut [usize], mut a: usize) -> usize {
            while par[a] != a {
                par[a] = par[par[a]];
                a = par[a];
            }
            a
        }
        let mut at: HashMap<u32, usize> = HashMap::new();
        for (k, pc) in pieces.iter().enumerate() {
            for &n in pc.nodes() {
                if let Some(&o) = at.get(&n) {
                    let (ra, rb) = (find(&mut par, k), find(&mut par, o));
                    par[ra] = rb;
                } else {
                    at.insert(n, k);
                }
            }
        }
        for (gi, g) in groups.iter().enumerate() {
            for a in g.all_access() {
                let hit = if a.segs.is_empty() {
                    at.get(&a.node).copied()
                } else {
                    pieces.iter().position(|pc| matches!(pc, Piece::Seg { a: pa, b: pb, nodes, .. } if nodes.len() == 1 && nodes[0] == a.node && a.segs.iter().any(|&(s0, s1)| (s0, s1) == (*pa, *pb) || (s1, s0) == (*pa, *pb))))
                };
                if let Some(k) = hit {
                    let (ra, rb) = (find(&mut par, np + gi), find(&mut par, k));
                    par[ra] = rb;
                }
            }
        }
        let mut roots: Vec<usize> = (0..groups.len()).map(|gi| find(&mut par, np + gi)).collect();
        roots.sort_unstable();
        roots.dedup();
        roots.len() - 1
    }

    fn net_vias_wl(&self, ni: usize) -> (usize, f64) {
        let mut v = 0;
        let mut wl = 0.0;
        for pc in &self.rts[ni].pieces {
            match pc {
                Piece::Seg { a, b, .. } => wl += crate::length::seg_len(*a, *b),
                Piece::Via { .. } => v += 1,
            }
        }
        (v, wl)
    }

    /// Via reduction (strict, others fixed): re-route each net that has vias with vias forbidden, then
    /// at 4x the price; keep a result with fewer vias whose extra length is at most lambda_v per via saved.
    fn via_pass(&mut self, chk: &mut Checker) -> usize {
        self.bk_stage = 3;
        let lambda_nm = self.via_cost as f64 * self.lat.pitch as f64;
        // PCBR_S3_PLANETGT: not the plane-mode nets, whose vias are their joins (P17)
        let mut order: Vec<(usize, usize)> = (0..self.nets.len()).filter(|&ni| self.rts[ni].complete && !self.pt_mode(ni)).map(|ni| (ni, self.net_vias_wl(ni).0)).filter(|&(_, v)| v > 0).collect();
        order.sort_by_key(|&(ni, v)| (std::cmp::Reverse(v), ni));
        let mut saved = 0;
        for (ni, _) in order {
            if self.out_of_time() {
                break;
            }
            let (v0, wl0) = self.net_vias_wl(ni);
            let before = self.snapshot(ni);
            let mut best: Option<(usize, f64, NetRt)> = None;
            for vs in [f32::INFINITY, 4.0] {
                self.rip(chk, ni);
                self.via_scale = vs;
                let saved_vias = self.nets[ni].vias_ok;
                if vs.is_infinite() {
                    self.nets[ni].vias = false;
                }
                let ok = self.route_net(chk, ni, true, 0.0);
                self.nets[ni].vias = saved_vias;
                self.via_scale = 1.0;
                if ok {
                    let (v, wl) = self.net_vias_wl(ni);
                    if v < v0 && wl - wl0 <= lambda_nm * (v0 - v) as f64 && best.as_ref().map(|b| v < b.0 || (v == b.0 && wl < b.1)).unwrap_or(true) {
                        best = Some((v, wl, self.snapshot(ni)));
                    }
                }
                if best.as_ref().map(|b| b.0 == 0).unwrap_or(false) {
                    break;
                }
            }
            match best {
                Some((v, _, snap)) => {
                    saved += v0 - v;
                    self.restore(chk, ni, snap);
                }
                None => self.restore(chk, ni, before),
            }
        }
        self.bk_stage = 0;
        saved
    }

    /// One full S3 pass: negotiation, strict mode, repair, strict, via pass. Returns
    /// (iterations, nets in conflict after negotiation, vias saved).
    fn attempt(&mut self, chk: &mut Checker, planar: bool, seed: u64, limit: f64) -> (usize, usize, usize) {
        self.bk_attempt();
        // large boards leave strict mode and repair a share of the time
        self.limit = limit;
        let negfrac: f64 = std::env::var("PCBR_NEGFRAC").ok().and_then(|s| s.parse().ok()).unwrap_or(if self.big { 0.7 } else { 0.9 });
        self.deadline = limit * negfrac;
        // PCBR_MAXITER caps the negotiation (fixed-work replays for checker benchmarks)
        let max_iter = std::env::var("PCBR_MAXITER").ok().and_then(|s| s.parse().ok()).unwrap_or(40);
        // PCBR_S3_PLANETGT: every attempt starts from the set-up estimate of the planes
        if self.pt.cfg.on {
            self.pt_reset();
        }
        // PCBR_S3_LATEKEEP: the attempt starts with no S3 copper; no plan's work counts
        if self.lk.on {
            self.lk_reset();
        }
        let iters = self.negotiate(chk, max_iter, planar, seed);
        let cf = self.conflicting_nets(chk).len();
        if std::env::var_os("PCBR_NEGONLY").is_some() {
            // fixed-work benchmarks (thread scaling): negotiation only
            return (iters, cf, 0);
        }
        for ni in 0..self.nets.len() {
            self.nets[ni].vias = self.nets[ni].vias_ok;
        }
        self.deadline = limit * 0.9;
        // PCBR_S3_PLANETGT (P24): strict mode plans against the planes as the negotiated copper leaves them
        if self.pt.cfg.on {
            self.pt_refresh(chk);
        }
        self.strict(chk);
        // strict mode may run past the soft deadline; repair gets what is left
        self.deadline = limit * 0.95;
        // PCBR_S3_SFSWEEP=1: the strict-fail nets retried strictly first, in a share of repair's time
        if self.sfs {
            self.sf_sweep(chk);
        }
        self.repair(chk, 3);
        self.strict(chk);
        if self.wrepair {
            self.window_repair(chk);
        }
        // PCBR_S3_PLANETGT (P11): the plane joins checked on all copper, broken ones re-planned once
        if self.pt.cfg.on {
            let a = self.pt_verify(chk, true);
            self.pt.st.att.push(a);
        }
        let saved = self.via_pass(chk);
        (iters, cf, saved)
    }

    /// Buses: two-pin nets joining the same footprint pair, >= BUS_MIN of them; per bus the nets in pin
    /// order along the first footprint (projection of their pads there on the pads' principal axis).
    fn buses(&self, b: &Board) -> Vec<Vec<usize>> {
        const BUS_MIN: usize = 8;
        let mut by: std::collections::BTreeMap<(u32, u32), Vec<(usize, Pt)>> = std::collections::BTreeMap::new();
        for (ni, info) in self.nets.iter().enumerate() {
            if info.groups.len() != 2 || info.groups.iter().any(|g| g.pads.is_empty() || g.acc.is_empty()) {
                continue;
            }
            let fa = b.pads[info.groups[0].pads[0] as usize].fp as u32;
            let fb = b.pads[info.groups[1].pads[0] as usize].fp as u32;
            if fa == fb {
                continue;
            }
            let (k, pa) = if fa < fb { ((fa, fb), b.pads[info.groups[0].pads[0] as usize].pos) } else { ((fb, fa), b.pads[info.groups[1].pads[0] as usize].pos) };
            by.entry(k).or_default().push((ni, pa));
        }
        let mut out = Vec::new();
        for (_, v) in by {
            if v.len() < BUS_MIN {
                continue;
            }
            let n = v.len() as f64;
            let (cx, cy) = (v.iter().map(|p| p.1.x as f64).sum::<f64>() / n, v.iter().map(|p| p.1.y as f64).sum::<f64>() / n);
            let (mut sxx, mut syy, mut sxy) = (0.0, 0.0, 0.0);
            for (_, p) in &v {
                let (dx, dy) = (p.x as f64 - cx, p.y as f64 - cy);
                sxx += dx * dx;
                syy += dy * dy;
                sxy += dx * dy;
            }
            let ang = 0.5 * (2.0 * sxy).atan2(sxx - syy);
            let (ca, sa) = (ang.cos(), ang.sin());
            let mut w: Vec<(i64, usize)> = v.iter().map(|&(ni, p)| ((((p.x as f64 - cx) * ca + (p.y as f64 - cy) * sa) * 1e-3).round() as i64, ni)).collect();
            w.sort();
            out.push(w.into_iter().map(|(_, ni)| ni).collect());
        }
        out
    }

    /// PCBR_BUS (experiment): every bus is routed first, strictly and without vias, net after net in pin
    /// order (each one then runs along the one before), in both directions; the direction that completes
    /// more nets (then the shorter copper) is kept. Returns the complete bus nets; the others are ripped.
    fn bus_prepass(&mut self, chk: &mut Checker) -> Vec<usize> {
        let buses = self.buses(&chk.board);
        // PCBR_BUS=via: the pre-pass keeps each net's vias (fan-out from a one-layer connector row)
        let via_ok = std::env::var("PCBR_BUS").map(|v| v == "via").unwrap_or(false);
        let mut done = Vec::new();
        for bus in buses {
            let mut best: Option<(usize, i64, Vec<NetRt>)> = None;
            for dir in 0..2 {
                if self.out_of_time() {
                    break;
                }
                let order: Vec<usize> = if dir == 0 { bus.clone() } else { bus.iter().rev().copied().collect() };
                let mut ok = 0;
                let mut failed = Vec::new();
                for &ni in &order {
                    let v = self.nets[ni].vias;
                    self.nets[ni].vias = v && via_ok;
                    self.rip(chk, ni);
                    if self.route_net(chk, ni, true, 0.0) {
                        ok += 1;
                    } else {
                        self.rip(chk, ni);
                        failed.push(ni);
                    }
                    self.nets[ni].vias = v;
                }
                // the nets that failed, again from the other end of the bus
                for &ni in failed.iter().rev() {
                    let v = self.nets[ni].vias;
                    self.nets[ni].vias = v && via_ok;
                    if self.route_net(chk, ni, true, 0.0) {
                        ok += 1;
                    } else {
                        self.rip(chk, ni);
                    }
                    self.nets[ni].vias = v;
                }
                let wl: i64 = bus.iter().map(|&ni| self.net_vias_wl(ni).1 as i64).sum();
                if std::env::var("PCBR_DEBUG").is_ok() {
                    eprintln!("bus of {} nets (first net {}), direction {}: {} complete, copper {} mm", bus.len(), self.nets[bus[0]].net, dir, ok, wl / 1_000_000);
                }
                if best.as_ref().map(|b| ok > b.0 || (ok == b.0 && wl < b.1)).unwrap_or(true) {
                    best = Some((ok, wl, bus.iter().map(|&ni| self.snapshot(ni)).collect()));
                }
                for &ni in &bus {
                    self.rip(chk, ni);
                }
            }
            if let Some((_, _, snaps)) = best {
                for (&ni, s) in bus.iter().zip(snaps) {
                    if s.complete {
                        self.restore(chk, ni, s);
                        done.push(ni);
                    }
                }
            }
        }
        done
    }

    /// Component (root index) of every pin group of net ni over its committed copper (as open_connections).
    fn group_comps(&self, ni: usize) -> Vec<usize> {
        let groups = &self.nets[ni].groups;
        let pieces = &self.rts[ni].pieces;
        let np = pieces.len();
        // PCBR_S3_PLANETGT: with the plane root (P10)
        if self.pt_mode(ni) {
            return self.pt_comps(ni, &self.rts[ni], true)[np..np + groups.len()].to_vec();
        }
        let mut par: Vec<usize> = (0..np + groups.len()).collect();
        fn find(par: &mut [usize], mut a: usize) -> usize {
            while par[a] != a {
                par[a] = par[par[a]];
                a = par[a];
            }
            a
        }
        let mut at: HashMap<u32, usize> = HashMap::new();
        for (k, pc) in pieces.iter().enumerate() {
            for &n in pc.nodes() {
                if let Some(&o) = at.get(&n) {
                    let (ra, rb) = (find(&mut par, k), find(&mut par, o));
                    par[ra] = rb;
                } else {
                    at.insert(n, k);
                }
            }
        }
        for (gi, g) in groups.iter().enumerate() {
            for a in g.all_access() {
                let hit = if a.segs.is_empty() {
                    at.get(&a.node).copied()
                } else {
                    pieces.iter().position(|pc| matches!(pc, Piece::Seg { a: pa, b: pb, nodes, .. } if nodes.len() == 1 && nodes[0] == a.node && a.segs.iter().any(|&(s0, s1)| (s0, s1) == (*pa, *pb) || (s1, s0) == (*pa, *pb))))
                };
                if let Some(k) = hit {
                    let (ra, rb) = (find(&mut par, np + gi), find(&mut par, k));
                    par[ra] = rb;
                }
            }
        }
        (0..groups.len()).map(|gi| find(&mut par, np + gi)).collect()
    }

    /// PCBR_WREPAIR (experiment): an open net that repair left open gets a local negotiation. The nets
    /// with copper in the box of its pin groups outside its largest component (+ WR_MARGIN) are ripped
    /// with it (at most WR_MAX, most copper in the box first); the set is negotiated for WR_ROUNDS
    /// (conflicts allowed, present cost doubling, history on conflicting pieces), then its conflicting
    /// nets are routed strictly. Kept when no conflict is left and the set's open connections went down.
    fn window_repair(&mut self, chk: &mut Checker) {
        self.bk_stage = 3;
        const WR_MARGIN: i64 = 1_500_000;
        const WR_MAX: usize = 10;
        const WR_ROUNDS: usize = 8;
        let open: Vec<usize> = (0..self.nets.len()).filter(|&ni| !self.rts[ni].complete && self.rts[ni].reason != "no-access").collect();
        for ni in open {
            if self.out_of_time() {
                return;
            }
            if self.rts[ni].complete {
                continue;
            }
            // pin groups outside the largest component
            let comps = self.group_comps(ni);
            let mut size: HashMap<usize, usize> = HashMap::new();
            for &c in &comps {
                *size.entry(c).or_insert(0) += 1;
            }
            let main = comps.iter().copied().max_by_key(|&c| (size[&c], std::cmp::Reverse(c))).unwrap_or(0);
            let mut bx: Option<BBox> = None;
            for (gi, g) in self.nets[ni].groups.iter().enumerate() {
                if comps[gi] == main && size[&main] > 1 {
                    continue;
                }
                for &pid in &g.pads {
                    let p = chk.board.pads[pid as usize].pos;
                    let b1 = BBox { x0: p.x, y0: p.y, x1: p.x, y1: p.y };
                    bx = Some(match bx { None => b1, Some(b) => BBox { x0: b.x0.min(p.x), y0: b.y0.min(p.y), x1: b.x1.max(p.x), y1: b.y1.max(p.y) } });
                }
            }
            let Some(bx) = bx else { continue };
            let win = bx.inflate(WR_MARGIN);
            // nets with copper in the window, most pieces there first
            let mut cand: Vec<(usize, usize)> = Vec::new();
            for (x, rt) in self.rts.iter().enumerate() {
                if x == ni {
                    continue;
                }
                let k = rt.pieces.iter().filter(|pc| match pc {
                    Piece::Seg { a, b, .. } => win.overlaps(&BBox { x0: a.x.min(b.x), y0: a.y.min(b.y), x1: a.x.max(b.x), y1: a.y.max(b.y) }),
                    Piece::Via { p, .. } => win.overlaps(&BBox { x0: p.x, y0: p.y, x1: p.x, y1: p.y }),
                }).count();
                if k > 0 {
                    cand.push((x, k));
                }
            }
            cand.sort_by_key(|&(x, k)| (std::cmp::Reverse(k), x));
            let mut set = vec![ni];
            set.extend(cand.iter().take(WR_MAX - 1).map(|&(x, _)| x));
            let oc0: usize = set.iter().map(|&x| self.open_connections(x) + if self.rts[x].complete { 0 } else { 1 }).sum();
            let snaps: Vec<NetRt> = set.iter().map(|&x| self.snapshot(x)).collect();
            let mut pres = 2.0f32;
            for _round in 0..WR_ROUNDS {
                if self.out_of_time() {
                    break;
                }
                for &x in &set {
                    self.rip(chk, x);
                    self.route_net(chk, x, false, pres);
                }
                let mut any = false;
                for &x in &set {
                    let (bad, _) = self.scan(chk, x);
                    self.tick(self.rts[x].pieces.len() as f64 * W_SCAN);
                    if !bad.is_empty() {
                        any = true;
                    }
                    for k in bad {
                        for &n in self.rts[x].pieces[k].nodes() {
                            self.hist[n as usize] += self.hist_inc;
                        }
                    }
                }
                if !any && set.iter().all(|&x| self.rts[x].complete) {
                    break;
                }
                pres *= 2.0;
            }
            // strict: conflicting nets of the set, most conflicts first
            let mut cfs: Vec<(usize, usize)> = set.iter().map(|&x| (x, self.scan(chk, x).0.len())).filter(|&(_, n)| n > 0).collect();
            cfs.sort_by_key(|&(x, n)| (std::cmp::Reverse(n), x));
            for (x, _) in cfs {
                if !self.scan(chk, x).0.is_empty() {
                    self.rip(chk, x);
                    self.route_net(chk, x, true, 0.0);
                }
            }
            let clean = set.iter().all(|&x| self.scan(chk, x).0.is_empty());
            let oc1: usize = set.iter().map(|&x| self.open_connections(x) + if self.rts[x].complete { 0 } else { 1 }).sum();
            if std::env::var("PCBR_DEBUG").is_ok() {
                eprintln!("wrepair net {}: set {:?} open {} -> {} clean {}", self.nets[ni].net, set.iter().map(|&x| self.nets[x].net).collect::<Vec<_>>(), oc0, oc1, clean);
            }
            if clean && oc1 < oc0 {
                continue;
            }
            for &x in &set {
                self.rip(chk, x);
            }
            for (&x, s) in set.iter().zip(snaps) {
                self.restore(chk, x, s);
            }
        }
    }

    /// Smaller is better. Default (leak-free): (open nets, our own violations = 0 (strict mode leaves none),
    /// own cost WL + λ_v V in um, vias, WL in um).
    /// With PCBR_HUMAN_REF=1: (open nets, criterion-3 caps missed, relative excess in permille, vias, WL in um).
    fn score(&self) -> (usize, usize, i64, usize, i64) {
        let mut open = 0;
        let mut v = 0;
        let mut wl = 0.0;
        // PCBR_S3_PLANETGT (P16): the plane-site vias are joins, not via cost (0 with the switch off)
        let mut vp = 0usize;
        for ni in 0..self.nets.len() {
            if !self.rts[ni].complete {
                open += if self.score_oc { self.open_connections(ni).max(1) } else { 1 };
            }
            let (a, b) = self.net_vias_wl(ni);
            v += a;
            wl += b;
            if self.pt_mode(ni) {
                vp += self.rts[ni].pt_vias.len().min(a);
            }
        }
        let wl = wl.round() as i64;
        let Some((human_vias, human_wl)) = self.href else {
            let cost = ((wl as f64 + self.lambda_mm * 1e6 * (v - vp) as f64) / 1000.0).round() as i64;
            return (open, 0, cost, v, wl / 1000);
        };
        // caps of criterion 3 missed (0..2), then the relative excess over them (permille), then vias, WL
        let wl_ex = if human_wl > 0 { (wl - human_wl).max(0) } else { 0 };
        let v_ex = v.saturating_sub(human_vias);
        let fails = (wl_ex > 0) as usize + (v_ex > 0) as usize;
        let rel = (1000 * v_ex / human_vias.max(1)) as i64 + if human_wl > 0 { 1000 * wl_ex / human_wl } else { 0 };
        (open, fails, rel, v, wl / 1000)
    }

    /// PCBR_LENCAP=<file> (item 11 step 5; ITEM11_B.md A1, B's design): one line per group, `LENCAP <K> <net id> ...`.
    /// Each listed net of this run gets one strict plan with no S3 copper routed (only the fixed `--pre` copper): its
    /// length is solo_i. pre_i is the length of the net's fixed copper. The group ceiling is
    /// C = K x max_i(pre_i + solo_i) over the nets whose solo plan is complete, and each listed net's ceiling for its
    /// S3 path is C - pre_i (len_cap, pitches). The solo plans count on the work clock. Lines `lencap ...` on stderr.
    fn lencap_setup(&mut self, chk: &Checker, path: &str) -> Result<(), String> {
        let txt = std::fs::read_to_string(path).map_err(|e| e.to_string())?;
        let ni_of: HashMap<NetId, usize> = self.nets.iter().enumerate().map(|(ni, info)| (info.net, ni)).collect();
        let mut groups: Vec<(f64, Vec<usize>)> = Vec::new();
        for (k, ln) in txt.lines().enumerate() {
            let t: Vec<&str> = ln.split_whitespace().collect();
            if t.is_empty() || t[0].starts_with('#') {
                continue;
            }
            if t[0] != "LENCAP" || t.len() < 3 {
                return Err(format!("line {}: expected LENCAP <K> <net> ...", k + 1));
            }
            let kf: f64 = t[1].parse().map_err(|_| format!("line {}: bad K {}", k + 1, t[1]))?;
            if !(kf > 0.0) {
                return Err(format!("line {}: bad K {}", k + 1, t[1]));
            }
            let mut v = Vec::new();
            for s in &t[2..] {
                let n: NetId = s.parse().map_err(|_| format!("line {}: bad net {}", k + 1, s))?;
                if n as usize >= chk.board.nets.len() {
                    return Err(format!("line {}: no net {}", k + 1, n));
                }
                // nets outside this S3 call (PCBR_ONLY) are not routed here
                if let Some(&ni) = ni_of.get(&n) {
                    v.push(ni);
                }
            }
            groups.push((kf, v));
        }
        // fixed copper per listed net: every routed item at set-up is `--pre` copper (S3 owns none yet)
        let listed: std::collections::HashSet<NetId> = groups.iter().flat_map(|g| g.1.iter().map(|&ni| self.nets[ni].net)).collect();
        let mut pre: HashMap<NetId, f64> = HashMap::new();
        for (_, it) in chk.routed.iter() {
            if let RoutedGeom::Seg { a, b, .. } = it.geom {
                if listed.contains(&it.net) {
                    *pre.entry(it.net).or_insert(0.0) += crate::length::seg_len(a, b);
                }
            }
        }
        let pitch = self.lat.pitch as f64;
        let mut ceil = Vec::new();
        let mut ncap = 0usize;
        for (gi, (kf, nis)) in groups.iter().enumerate() {
            let mut best: Option<f64> = None;
            let mut ok = 0usize;
            let mut rows = Vec::new();
            for &ni in nis {
                let mut w = self.w0.take().expect("worker 0");
                let plan = self.plan_net(&mut w, chk, ni, true, 0.0);
                self.w0 = Some(w);
                self.tick(plan.work);
                if self.chku {
                    let sh = self.take_shared_excess();
                    self.xt += (plan.xs + sh) * self.wscale;
                }
                let net = self.nets[ni].net;
                let p = pre.get(&net).copied().unwrap_or(0.0);
                let solo = if plan.complete {
                    Some(plan.pieces.iter().map(|pc| match pc {
                        Piece::Seg { a, b, .. } => crate::length::seg_len(*a, *b),
                        Piece::Via { .. } => 0.0,
                    }).sum::<f64>())
                } else {
                    None
                };
                if let Some(s) = solo {
                    ok += 1;
                    best = Some(best.map_or(p + s, |x: f64| x.max(p + s)));
                }
                rows.push((ni, p, solo));
            }
            let Some(m) = best else {
                eprintln!("lencap group {} K {} nets {} solo 0: no ceiling", gi, kf, nis.len());
                ceil.push(format!("{}:-", gi));
                continue;
            };
            let c = kf * m;
            eprintln!("lencap group {} K {} C_nm {:.0} nets {} solo {}", gi, kf, c, nis.len(), ok);
            ceil.push(format!("{}:{:.0}", gi, c));
            for (ni, p, solo) in rows {
                let cap = ((c - p) / pitch).max(0.0) as f32;
                self.nets[ni].len_cap = Some(cap);
                ncap += 1;
                let net = self.nets[ni].net;
                eprintln!("lencap net {} {} pre_nm {:.0} solo_nm {} cap_nm {:.0}", net, chk.board.nets[net as usize].name, p, solo.map_or("-".to_string(), |s| format!("{:.0}", s)), c - p);
            }
        }
        self.lencap = true;
        self.lencap_stats.push(("lencap_groups".into(), groups.len().to_string()));
        self.lencap_stats.push(("lencap_nets".into(), ncap.to_string()));
        self.lencap_stats.push(("lencap_ceil_nm".into(), if ceil.is_empty() { "-".into() } else { ceil.join(",") }));
        Ok(())
    }

    fn reset(&mut self, chk: &mut Checker) {
        for ni in 0..self.nets.len() {
            self.rip(chk, ni);
            self.nets[ni].vias = self.nets[ni].vias_ok;
        }
        self.hist.iter_mut().for_each(|h| *h = 0.0);
        self.lam = std::env::var("PCBR_LAM0").ok().and_then(|s| s.parse().ok()).unwrap_or(1.0);
    }

    fn restore_all(&mut self, chk: &mut Checker, rts: Vec<NetRt>) {
        for ni in 0..self.nets.len() {
            self.rip(chk, ni);
        }
        for (ni, s) in rts.into_iter().enumerate() {
            self.restore(chk, ni, s);
        }
    }

    fn lock(&mut self, ni: usize, on: bool) {        for &id in &self.rts[ni].items {
            if (id as usize) < self.owner.len() {
                self.owner[id as usize] = if on { LOCKED } else { ni as u32 };
            }
        }
    }

    /// Recursive rip-up for a ripped net: route it strictly; else rip the (<= 3) nets that block its
    /// cheapest negotiated route, route it, lock it, and fix each blocker the same way (depth-1).
    /// Everything is undone on failure (the blockers get their old routes back).
    fn fix(&mut self, chk: &mut Checker, ni: usize, depth: usize) -> bool {
        for vs in [1.0f32, 0.25] {
            self.via_scale = vs;
            if self.route_net(chk, ni, true, 0.0) {
                self.via_scale = 1.0;
                return true;
            }
            self.rip(chk, ni);
        }
        self.via_scale = 1.0;
        if depth == 0 || self.out_of_time() {
            return false;
        }
        self.route_net(chk, ni, false, 50.0);
        let (_, partners) = self.scan(chk, ni);
        self.rip(chk, ni);
        if std::env::var("PCBR_DEBUG").is_ok() {
            eprintln!("fix net {} depth {}: blockers {:?}", self.nets[ni].net, depth, partners.iter().map(|&p| self.nets[p].net).collect::<Vec<_>>());
        }
        if partners.is_empty() || partners.len() > 3 {
            return false;
        }
        let snaps: Vec<(usize, NetRt)> = partners.iter().map(|&p| (p, self.snapshot(p))).collect();
        for &p in &partners {
            self.rip(chk, p);
        }
        if !self.route_net(chk, ni, true, 0.0) {
            self.rip(chk, ni);
            for (p, s) in snaps {
                self.restore(chk, p, s);
            }
            return false;
        }
        self.lock(ni, true);
        let mut done = Vec::new();
        let mut ok = true;
        for &p in &partners {
            if self.fix(chk, p, depth - 1) {
                self.lock(p, true);
                done.push(p);
            } else {
                ok = false;
                break;
            }
        }
        self.lock(ni, false);
        for &p in &done {
            self.lock(p, false);
        }
        if ok {
            return true;
        }
        self.rip(chk, ni);
        for &p in &partners {
            self.rip(chk, p);
        }
        for (p, s) in snaps {
            self.restore(chk, p, s);
        }
        false
    }

    // ------------------------------------------------------------------ output

    fn net_routes(&self, chk: &Checker, ni: usize, out: &mut Routes) {
        let info = &self.nets[ni];
        let rt = &self.rts[ni];
        let b = &chk.board;
        let mut segs: Vec<(LayerId, Pt, Pt, ProfId)> = Vec::new();
        let mut seen: HashSet<(LayerId, Pt, Pt)> = HashSet::new();
        let mut keep: HashSet<(LayerId, Pt)> = rt.keep.iter().copied().collect();
        for pc in &rt.pieces {
            match pc {
                Piece::Seg { layer, a, b: bb, prof, .. } => {
                    let (x, y) = if a <= bb { (*a, *bb) } else { (*bb, *a) };
                    if seen.insert((*layer, x, y)) {
                        segs.push((*layer, x, y, *prof));
                    }
                }
                Piece::Via { p, span, .. } => {
                    let sp = &b.spans[*span as usize];
                    for l in sp.top..=sp.bot {
                        keep.insert((l, *p));
                    }
                    if let Some(r) = chk.via_rule(info.net, *span, *p) {
                        let (dia, drill) = chk.via_pad_r(info.net, *span, *p, r);
                        out.vias.push(Via { net: info.net, span: *span, p: *p, dia, drill, flags: "-".into() });
                    }
                }
            }
        }
        // merge collinear segments through degree-2 points that are not kept
        let n = segs.len();
        let mut at: HashMap<(LayerId, Pt), Vec<usize>> = HashMap::new();
        for (i, s) in segs.iter().enumerate() {
            at.entry((s.0, s.1)).or_default().push(i);
            at.entry((s.0, s.2)).or_default().push(i);
        }
        let mut par: Vec<usize> = (0..n).collect();
        fn find(p: &mut Vec<usize>, i: usize) -> usize {
            let mut r = i;
            while p[r] != r {
                r = p[r];
            }
            let mut j = i;
            while p[j] != r {
                let nx = p[j];
                p[j] = r;
                j = nx;
            }
            r
        }
        let dir_from = |s: &(LayerId, Pt, Pt, ProfId), q: Pt| -> (i64, i64) {
            let o = if s.1 == q { s.2 } else { s.1 };
            ((o.x - q.x).signum(), (o.y - q.y).signum())
        };
        for (key, list) in &at {
            if list.len() != 2 || keep.contains(key) {
                continue;
            }
            let (i, j) = (list[0], list[1]);
            if segs[i].3 != segs[j].3 {
                continue;
            }
            let di = dir_from(&segs[i], key.1);
            let dj = dir_from(&segs[j], key.1);
            if di.0 == -dj.0 && di.1 == -dj.1 {
                let (ri, rj) = (find(&mut par, i), find(&mut par, j));
                if ri != rj {
                    par[ri] = rj;
                }
            }
        }
        let mut sets: HashMap<usize, Vec<usize>> = HashMap::new();
        for i in 0..n {
            let r = find(&mut par, i);
            sets.entry(r).or_default().push(i);
        }
        let mut keys: Vec<usize> = sets.keys().copied().collect();
        keys.sort();
        for k in keys {
            let mem = &sets[&k];
            let (l, prof) = (segs[mem[0]].0, segs[mem[0]].3);
            let mut cnt: HashMap<Pt, usize> = HashMap::new();
            for &i in mem {
                *cnt.entry(segs[i].1).or_insert(0) += 1;
                *cnt.entry(segs[i].2).or_insert(0) += 1;
            }
            let mut ends: Vec<Pt> = cnt.iter().filter(|(_, &c)| c == 1).map(|(p, _)| *p).collect();
            ends.sort();
            if ends.len() != 2 {
                // should not happen; write the members unmerged
                for &i in mem {
                    push_track(out, b, info, segs[i].0, segs[i].1, segs[i].2, segs[i].3);
                }
                continue;
            }
            push_track(out, b, info, l, ends[0], ends[1], prof);
        }
    }

    fn to_routes(&self, chk: &Checker) -> Routes {
        let mut r = Routes::new(chk.board.hash, "detail");
        // copper we did not create (fixed pre-routes) is passed through unchanged
        for (id, it) in chk.routed.iter() {
            if self.owner.get(id as usize).copied().unwrap_or(NO_OWNER) != NO_OWNER {
                continue;
            }
            match it.geom {
                RoutedGeom::Seg { layer, a, b } => r.tracks.push(Track { net: it.net, layer, pid: it.pid, width: it.size, flags: it.flags.clone(), a, b }),
                RoutedGeom::Via { span, p, .. } => r.vias.push(Via { net: it.net, span, p, dia: it.size, drill: it.drill, flags: it.flags.clone() }),
            }
        }
        for ni in 0..self.nets.len() {
            self.net_routes(chk, ni, &mut r);
            if !self.rts[ni].complete {
                // PCBR_S3_WALL: an open net with a dead pin group is `walled`, whatever its last plan said
                let reason = if self.nets[ni].groups.iter().any(|g| g.dead) {
                    "walled"
                } else if self.rts[ni].reason.is_empty() {
                    "open"
                } else {
                    self.rts[ni].reason
                };
                r.open.push((self.nets[ni].net, reason.to_string()));
            }
        }
        // LOPEN (12-06): the logged openings the checker holds (main.rs loads the --pre file's LOPEN lines) are written
        // back, so a RESERVE round's routes file carries the openings it was routed under (s3_rounds' lopen check);
        // a --pre file without LOPEN lines gives a routes file without them (the file as before)
        r.lopen = chk.openings().to_vec();
        r
    }
}

fn push_track(out: &mut Routes, b: &Board, info: &NetInfo, layer: LayerId, a: Pt, bq: Pt, prof: ProfId) {
    let neck = info.neck[layer as usize] == Some(prof) && info.prof[layer as usize] != Some(prof);
    out.tracks.push(Track { net: info.net, layer, pid: prof as i32, width: b.profiles[prof as usize].width, flags: if neck { "N".into() } else { "-".into() }, a, b: bq });
}

/// Route every net; returns the routes (tracks + OPEN records + STATs).
/// `--only` file (PCBR_ONLY until the CLI flag exists): one line per net, `ONLY <net> <pid> <pid> ...`
/// (at least 2 pads, ids as in board.pcbr); '#' lines and blank lines are skipped.
fn read_only(path: &str, b: &Board) -> Result<HashMap<NetId, Vec<PadId>>, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
    let mut m: HashMap<NetId, Vec<PadId>> = HashMap::new();
    for (k, ln) in text.lines().enumerate() {
        let t: Vec<&str> = ln.split_whitespace().collect();
        if t.is_empty() || t[0].starts_with('#') {
            continue;
        }
        let bad = || format!("{}:{}: expected ONLY <net> <pid> <pid> ...", path, k + 1);
        if t[0] != "ONLY" || t.len() < 4 {
            return Err(bad());
        }
        let net: NetId = t[1].parse().map_err(|_| bad())?;
        if net == 0 || net as usize >= b.nets.len() {
            return Err(format!("{}:{}: net {} not on the board", path, k + 1, net));
        }
        let e = m.entry(net).or_default();
        for s in &t[2..] {
            let pid: PadId = s.parse().map_err(|_| bad())?;
            let ok = b.pads.get(pid as usize).map(|p| p.net == net).unwrap_or(false);
            if !ok {
                return Err(format!("{}:{}: pad {} is not a pad of net {}", path, k + 1, pid, net));
            }
            if !e.contains(&pid) {
                e.push(pid);
            }
        }
    }
    Ok(m)
}

/// STAT open_conn_all's value (PCBR_OPEN_ALL=1): `<net id>:<count>` for every net with an open connection, ascending
/// net id, comma-joined (one token), `-` when none.
fn open_conn_all_text(per_net: &[(NetId, usize)]) -> String {
    let mut v: Vec<(NetId, usize)> = per_net.iter().copied().filter(|&(_, c)| c > 0).collect();
    v.sort();
    if v.is_empty() {
        return "-".to_string();
    }
    v.iter().map(|(n, c)| format!("{}:{}", n, c)).collect::<Vec<_>>().join(",")
}

pub fn run(chk: &mut Checker, opts: &StageOpts) -> Routes {
    // PCBR_S3_WALL=1 (default off): walled pin groups proven dead by a flood (Wall), never on a net with a zone;
    // PCBR_S3_FAILCAP (default unset)
    let wall = std::env::var("PCBR_S3_WALL").map(|s| s.trim() == "1").unwrap_or(false);
    run_x(chk, opts, wall, fail_cap_env())
}

/// PCBR_S3_WALL: a net WALL never floods: kind Z, or the owner of a ZONE.
fn zone_net(b: &Board, net: NetId) -> bool {
    b.nets.get(net as usize).map_or(false, |n| n.kind == 'Z') || b.zones.iter().any(|z| z.net == net)
}

/// `run` with PCBR_S3_WALL (`wall`) and PCBR_S3_FAILCAP (`fail_cap`) given (the tests set them without the env).
fn run_x(chk: &mut Checker, opts: &StageOpts, wall: bool, fail_cap: Option<usize>) -> Routes {
    // PCBR_S3_ZPARTIAL=1 (default off): a net with a zone keeps its copper when a re-plan would join fewer pin groups
    let zpartial = std::env::var("PCBR_S3_ZPARTIAL").map(|s| s.trim() == "1").unwrap_or(false);
    // PCBR_S3_PLANETGT=1 (default off), PCBR_S3_PT_FIRST, PCBR_S3_PT_SHARE_UM: a zone net may join a pin group by a via
    // into its plane (detail\pt.rs); PCBR_S3_LATEKEEP=1 with it: late negotiation re-plans of plane-mode nets not started
    // (detail\latekeep.rs)
    // PCBR_S3_SFSWEEP=1 (default off; exactly `1` after trimming, anything else off): the strict retry sweep (sf_sweep)
    let sfs = std::env::var("PCBR_S3_SFSWEEP").map(|s| s.trim() == "1").unwrap_or(false);
    // PCBR_S3_EARLYFAIL (1 / shadow / verify; default off): its one read (detail\ef.rs)
    run_xzpse(chk, opts, wall, fail_cap, zpartial, PtCfg::from_env(), sfs, EfCfg::from_env())
}

/// `run_x` with PCBR_S3_ZPARTIAL (`zpartial`) given (the tests set it without the env); PCBR_S3_PLANETGT off.
#[cfg_attr(not(test), allow(dead_code))]
fn run_xz(chk: &mut Checker, opts: &StageOpts, wall: bool, fail_cap: Option<usize>, zpartial: bool) -> Routes {
    run_xzp(chk, opts, wall, fail_cap, zpartial, PtCfg::default())
}

/// `run_xz` with the PCBR_S3_PLANETGT switch and its values (`pt`) given; PCBR_S3_SFSWEEP and PCBR_S3_EARLYFAIL off.
#[cfg_attr(not(test), allow(dead_code))]
fn run_xzp(chk: &mut Checker, opts: &StageOpts, wall: bool, fail_cap: Option<usize>, zpartial: bool, pt: PtCfg) -> Routes {
    run_xzpse(chk, opts, wall, fail_cap, zpartial, pt, false, EfCfg::default())
}

/// `run_xzp` with PCBR_S3_SFSWEEP (`sfs`) given; PCBR_S3_EARLYFAIL off.
#[cfg_attr(not(test), allow(dead_code))]
fn run_xzps(chk: &mut Checker, opts: &StageOpts, wall: bool, fail_cap: Option<usize>, zpartial: bool, pt: PtCfg, sfs: bool) -> Routes {
    run_xzpse(chk, opts, wall, fail_cap, zpartial, pt, sfs, EfCfg::default())
}

/// `run_xzp` with the PCBR_S3_EARLYFAIL switch and its probe points (`ef`) given; PCBR_S3_SFSWEEP off.
#[cfg_attr(not(test), allow(dead_code))]
#[allow(clippy::too_many_arguments)]
fn run_xzpe(chk: &mut Checker, opts: &StageOpts, wall: bool, fail_cap: Option<usize>, zpartial: bool, pt: PtCfg, ef: EfCfg) -> Routes {
    run_xzpse(chk, opts, wall, fail_cap, zpartial, pt, false, ef)
}

/// `run_xzps` with PCBR_S3_EARLYFAIL (`ef`) given (12-06 port of rung_h_earlyfail_1122 onto the SFSWEEP line).
#[allow(clippy::too_many_arguments)]
fn run_xzpse(chk: &mut Checker, opts: &StageOpts, wall: bool, fail_cap: Option<usize>, zpartial: bool, pt: PtCfg, sfs: bool, ef: EfCfg) -> Routes {
    let t0 = Instant::now();
    let limit = if opts.time_limit_s > 0.0 { opts.time_limit_s } else { 40.0 };
    if let Ok(v) = std::env::var("PCBR_PROBE_VIA") {
        // debug: "x,y,net[,dx,dy,n]" prints the via conflicts at a point (and a small grid around it)
        let f: Vec<i64> = v.split(',').filter_map(|s| s.trim().parse().ok()).collect();
        if f.len() >= 3 {
            let (step, n) = if f.len() >= 5 { (f[3], f[4]) } else { (0, 0) };
            for iy in -n..=n {
                for ix in -n..=n {
                    let p = Pt::new(f[0] + ix * step, f[1] + iy * step);
                    let c = chk.legal_via(0, 0, p, f[2] as NetId);
                    eprintln!("probe via net {} at ({},{}): static_ok {} {:?}", f[2], p.x, p.y, chk.via_static_ok(0, p, f[2] as NetId), c);
                }
            }
        }
    }
    let only = match std::env::var("PCBR_ONLY") {
        Ok(p) => match read_only(&p, &chk.board) {
            Ok(m) => Some(m),
            Err(e) => {
                eprintln!("pcbr: {}", e);
                std::process::exit(3);
            }
        },
        Err(_) => None,
    };
    // PCBR_S3_TIGHTQ=2 (experiment): the routed index in buckets of PCBR_IDX_SIDE nm (default 0.5 mm) instead of
    // 4 x max_clr (H15: max_clr 1.85 mm -> 7.4 mm buckets); query_tight2 reads only the cells within reach
    if tightq2() {
        let side = std::env::var("PCBR_IDX_SIDE").ok().and_then(|s| s.trim().parse::<i64>().ok()).filter(|&v| v >= 50_000).unwrap_or(500_000);
        chk.routed.reside(side);
    }
    let mut s3 = S3::new(chk, limit * 0.9, opts.threads, only.as_ref());
    let ef_note = s3.ef_setup(ef);
    s3.wall.on = wall;
    s3.wall.probed = vec![false; s3.nets.len()];
    s3.fail_cap = fail_cap;
    s3.sfs = sfs;
    s3.zpartial = zpartial;
    if zpartial {
        s3.zp_zone = s3.nets.iter().map(|n| zone_net(&chk.board, n.net)).collect();
    }
    if let Ok(p) = std::env::var("PCBR_LENCAP") {
        if let Err(e) = s3.lencap_setup(chk, &p) {
            eprintln!("pcbr: PCBR_LENCAP {}: {}", p, e);
            std::process::exit(3);
        }
    }
    // PCBR_S3_WALL: the eager probe, before the portfolio (only statics and fixed copper exist: every flood is exact)
    if s3.wall.on && s3.wall_final(&chk.board) {
        for ni in 0..s3.nets.len() {
            s3.probe_net(chk, ni, WALL_CAP0);
        }
    }
    // PCBR_S3_WALLONLY=<cap> (measurement, lane): every net's live pin groups flooded once at <cap> pops on the fixed
    // copper (statics + the --pre copper), then the routes file holds no copper, only the wall STATs (dead pin groups:
    // walled in before S3 routes anything). pipeline.py stops the board after S3 when the variable is set.
    if let Some(cap) = std::env::var("PCBR_S3_WALLONLY").ok().and_then(|s| s.trim().parse::<usize>().ok()).filter(|&c| c > 0) {
        for ni in 0..s3.nets.len() {
            s3.probe_net(chk, ni, cap);
        }
        let mut r = s3.to_routes(chk);
        r.stat("wallonly_cap", cap);
        r.stat("wallonly_final", s3.wall_final(&chk.board) as u8);
        r.stat("wall_groups_probed", s3.wall.floods);
        r.stat("wall_groups_dead", s3.wall.dead);
        r.stat("wall_dead_fixed", s3.wall.dead_fixed);
        r.stat("wall_dead_static", s3.wall.dead_static);
        for (i, l) in s3.wall.log.iter().enumerate() {
            r.stat(&format!("wall_{}", i), l);
        }
        return r;
    }
    // PCBR_S3_PLANETGT: the plane estimate on the fixed copper, the sites, plane mode per net (on the work clock)
    s3.pt.cfg = pt;
    if pt.on {
        s3.pt_setup(chk);
    }
    // PCBR_S3_LATEKEEP (with PCBR_S3_PLANETGT only, PtCfg::with_latekeep): a work record per net
    if pt.on && pt.latekeep {
        s3.lk_setup();
    }
    let t_setup = t0.elapsed().as_secs_f64();
    // restart portfolio: attempt 0 = plain negotiation, 1 = planar-first, then seeded variants, while time
    // allows. Restarts go on while the best result is open, or while they improve a complete one (with
    // PCBR_HUMAN_REF=1: until a result is complete inside the human's criterion-3 caps). The best attempt by
    // score() is kept
    let max_att: usize = std::env::var("PCBR_ATTEMPTS").ok().and_then(|s| s.parse().ok()).unwrap_or(8);
    let mut best: Option<((usize, usize, i64, usize, i64), Vec<NetRt>, usize, usize, usize, usize)> = None;
    let mut k = 0usize;
    let mut t_neg = 0.0;
    // phase 0: lattice access; phase 1 (only if nets stay open): off-lattice escape stubs for the
    // pin groups of the open nets, then the portfolio again
    let mut esc_added = 0usize;
    let mut cur_is_best = false;
    let long = limit > LONG_LIMIT_S && std::env::var_os("PCBR_SHORTPORT").is_none();
    let noesc = std::env::var("PCBR_NOESC").is_ok();
    // long limits: nets open after the plain attempt get their escape stubs before any further
    // attempt (phase 1 right away). Else whether the planar attempt ran first depended on how long the
    // plain one took (0567: planar 237 vias won on a fast machine, escapes 98 on a slower one)
    let mut esc_first = false;
    // PCBR_SEED0=<n> (P3 noise band, MERGED 2.7) sets the seed of attempt 0, the plain attempt, in either phase.
    // n = 0 keeps the deterministic net order as before and is the inert default. n > 0 maps to 1000 + n, a seed
    // space apart from the later attempts' seeds (j + 100 x phase, j < PCBR_ATTEMPTS). So seeds 1 and 2 differ
    // from each other and from every later attempt, and the later attempts keep their seeds.
    let seed0: u64 = match std::env::var("PCBR_SEED0").ok().and_then(|s| s.trim().parse::<u64>().ok()) {
        Some(n) if n > 0 => 1000 + n,
        _ => 0,
    };
    // P7: one STAT line per attempt (attempt_<k>), for the read-out of MERGED 2.4
    let mut att_log: Vec<String> = Vec::new();
    for phase in 0..2 {
        let mut j = 0usize;
        if phase == 1 {
            let open: Vec<usize> = match &best {
                Some(b) => (0..s3.nets.len()).filter(|&ni| !b.1[ni].complete).collect(),
                None => Vec::new(),
            };
            if open.is_empty() || noesc || s3.out_of_time() {
                break;
            }
            // PCBR_S3_ZPOCKET: the nets that got stubs (their pockets may open)
            let mut zp_re: Vec<usize> = Vec::new();
            for &ni in &open {
                let a = s3.augment_access(chk, ni);
                esc_added += a;
                if a > 0 {
                    zp_re.push(ni);
                }
            }
            if esc_added == 0 {
                if !esc_first {
                    break;
                }
                // no stubs: the portfolio goes on where phase 0 left it (the plain attempt is done)
                j = 1;
            }
            s3.reset(chk);
            // PCBR_S3_ZPOCKET (Fable §5 1): those nets are labelled anew on the fixed copper before the phase-1 attempts
            if s3.pt.cfg.on && s3.pt.cfg.zpocket != 0 && !zp_re.is_empty() {
                s3.zp_label_mut(chk, &zp_re);
            }
        }
        // further attempts while they fit in half (phase 0) / three quarters (phase 1) of the limit;
        // capped at 20 / 30 s on the short M1 limits, uncapped on the long multilayer ones
        let budget = if phase == 0 { if long { limit * 0.5 } else { (limit * 0.5).min(20.0) } } else if long { limit * 0.75 } else { (limit * 0.75).min(30.0) };
        loop {
            let ta = s3.elapsed();
            let (planar, seed) = match j {
                0 => (false, seed0),
                1 => (true, 0),
                _ => (j % 2 == 1, (j + 100 * phase) as u64),
            };
            let (iters, cf, saved) = s3.attempt(chk, planar, seed, limit);
            if k == 0 {
                t_neg = s3.elapsed();
            }
            let sc = s3.score();
            cur_is_best = best.as_ref().map(|b| sc < b.0).unwrap_or(true);
            if cur_is_best {
                best = Some((sc, s3.rts.clone(), iters, cf, saved, k));
            }
            k += 1;
            j += 1;
            let now = s3.elapsed();
            let dt = now - ta;
            // one token (no spaces): a STAT value is the third token of its line (routes.rs, pcbr_io.read_routes)
            att_log.push(format!("phase={},planar={},seed={},open={},vias={},wl_um={},work_s={:.3}", phase, planar as u8, seed, sc.0, sc.3, sc.4, dt));
            let good = match s3.href {
                // PCBR_HUMAN_REF=1 (measurement): complete and inside the human's criterion-3 caps
                Some(_) => sc.0 == 0 && sc.1 == 0,
                // own convergence: the best result is complete and this restart did not improve it
                None => best.as_ref().map(|b| b.0 .0 == 0).unwrap_or(false) && !cur_is_best,
            };
            if good || j >= max_att || now + dt * 1.3 > budget || s3.out_of_time() {
                break;
            }
            if phase == 0 && long && sc.0 > 0 && !noesc {
                esc_first = true;
                break;
            }
            s3.reset(chk);
        }
        if best.as_ref().map(|b| b.0 .0 == 0).unwrap_or(false) {
            break;
        }
    }
    let (_sc, best_rts, iters, cf_after_neg, vias_saved, best_k) = best.unwrap();
    if !cur_is_best {
        s3.restore_all(chk, best_rts);
    }
    // PCBR_S3_PLANETGT (P11 on the copper kept): a complete plane-mode net whose plane joins the final copper breaks
    // is open (no re-plan here)
    if s3.pt.cfg.on {
        s3.pt_verify(chk, false);
        s3.pt.st.final_dead = s3.pt_dead();
    }
    if std::env::var("PCBR_DEBUG").is_ok() {
        let b = &chk.board;
        for (ni, _) in s3.conflicting_nets(chk) {
            let (bad, partners) = s3.scan(chk, ni);
            let net = s3.nets[ni].net;
            let mut loc = Vec::new();
            for &k in bad.iter().take(3) {
                let id = s3.rts[ni].items[k];
                if let Some(it) = chk.routed.get(id) {
                    let cs = match it.geom {
                        RoutedGeom::Seg { layer, a, b: bb } => {
                            loc.push(format!("L{} ({},{})-({},{})", layer, a.x, a.y, bb.x, bb.y));
                            chk.legal_segment(it.pid.max(0) as ProfId, layer, a, bb, net)
                        }
                        RoutedGeom::Via { span, p, .. } => {
                            loc.push(format!("via ({},{})", p.x, p.y));
                            chk.legal_via(0, span, p, net)
                        }
                    };
                    loc.push(format!("{:?}", cs.iter().filter(|c| c.routed_id() != Some(id)).collect::<Vec<_>>()));
                }
            }
            let pn: Vec<String> = partners.iter().map(|&p| b.nets[s3.nets[p].net as usize].name.clone()).collect();
            eprintln!("conflict net {} {} with {:?}: {}", net, b.nets[net as usize].name, pn, loc.join(" "));
        }
    }
    if std::env::var("PCBR_DEBUG").is_ok() {
        let b = &chk.board;
        for (ni, info) in s3.nets.iter().enumerate() {
            if s3.rts[ni].complete {
                continue;
            }
            eprintln!("open net {} {} ({}) prof {:?} neck {:?} vias {}", info.net, b.nets[info.net as usize].name, s3.rts[ni].reason, info.prof, info.neck, info.vias);
            for g in &info.groups {
                let names: Vec<String> = g.pads.iter().map(|&p| format!("{}.{}@{},{}", b.fps[b.pads[p as usize].fp as usize].reference, b.pads[p as usize].num, b.pads[p as usize].pos.x, b.pads[p as usize].pos.y)).collect();
                let inner = g.acc.iter().filter(|a| a.segs.is_empty()).count();
                eprintln!("   group {:?}: access {} inside {} stub {}", names, g.acc.len(), inner, g.acc.len() - inner);
            }
        }
    }
    let mut r = s3.to_routes(chk);
    let wl = crate::length::total_length(&r).round() as i64;
    let nv = r.vias.len();
    let no = r.open.len();
    let routed = s3.nets.iter().enumerate().filter(|(ni, _)| s3.rts[*ni].complete).count();
    r.stat("nets_routed", routed);
    r.stat("nets_open", no);
    // pin-group connections the open nets still miss (salvaged copper joins part of a net)
    r.stat("open_connections", (0..s3.nets.len()).map(|ni| s3.open_connections(ni)).sum::<usize>());
    {
        // the nets with the most open connections (name:count, at most 8)
        let mut oc: Vec<(usize, usize)> = (0..s3.nets.len()).map(|ni| (s3.open_connections(ni), ni)).filter(|&(c, _)| c > 0).collect();
        oc.sort_by_key(|&(c, ni)| (std::cmp::Reverse(c), ni));
        // net names as FORMAT.md section 0 strings, so that a name with a space keeps the value one token
        let top: Vec<String> = oc.iter().take(8).map(|&(c, ni)| format!("{}:{}", encode_str(&chk.board.nets[s3.nets[ni].net as usize].name), c)).collect();
        r.stat("open_conn_top", if top.is_empty() { "-".to_string() } else { top.join(",") });
    }
    if std::env::var("PCBR_OPEN_ALL").is_ok_and(|v| v == "1") {
        // S3R (py\s3_rounds.py): every net with an open connection, `<net id>:<count>`, ascending net id, `-` when none
        let all: Vec<(NetId, usize)> = (0..s3.nets.len()).map(|ni| (s3.nets[ni].net, s3.open_connections(ni))).collect();
        r.stat("open_conn_all", open_conn_all_text(&all));
    }
    r.stat("wl_nm", wl);
    r.stat("vias", nv);
    r.stat("pitch_nm", s3.lat.pitch);
    r.stat("lambda_v_nm", (s3.lambda_mm * 1e6).round() as i64);
    r.stat("human_ref", if s3.href.is_some() { "1" } else if human_ref() { "missing" } else { "0" });
    r.stat("lattice_nodes", s3.lat.len());
    r.stat("iterations", iters);
    r.stat("vias_saved", vias_saved);
    r.stat("attempts", k);
    r.stat("best_attempt", best_k);
    for (i, a) in att_log.iter().enumerate() {
        r.stat(&format!("attempt_{}", i), a);
    }
    r.stat("escape_candidates", esc_added);
    r.stat("escape_first", esc_first as u8);
    r.stat("conflict_nets_after_negotiation", cf_after_neg);
    // PCBR_S3_LATEKEEP=1: its STATs (new keys; none without the switch)
    if s3.lk.on {
        s3.lk_stats(chk, &mut r);
    }
    if s3.batchkeep {
        // PCBR_S3_BATCHKEEP: the winning attempt's counters and its restored nets on the output copper (bk_stats), each
        // as _z (nets of kind Z) and _other (every other net)
        for (k, v) in s3.bk_stats(best_k) {
            r.stat(&k, v);
        }
    }
    let mut st = s3.stats;
    if let Some(w) = &s3.w0 {
        st.add(&w.st);
    }
    for w in &s3.pool {
        st.add(&w.st);
    }
    r.stat("threads", s3.threads);
    r.stat("batched", s3.batched as u8);
    r.stat("clock", "work");
    r.stat("seconds_work", format!("{:.3}", s3.elapsed()));
    r.stat("backstop", s3.backstop.load(Relaxed) as u8);
    if s3.wall_cap.is_finite() {
        // PCBR_S3_WALLCAP: a new key only with the cap set
        r.stat("wallcap", s3.capped.load(Relaxed) as u8);
    }
    if std::env::var_os("PCBR_S3_NEGSTALL").is_some() {
        r.stat("negstall_it", s3.negstall_it);
    }
    if s3.chku {
        // the excess clock (REVIEW_BACKSTOP.md step 3): units above the allowances, the excess clock, its grace and
        // the estimate without the grace (seconds_work = vt + scans + max(0, excess - grace))
        r.stat("chk_excess_units", st.segr[7] + st.xu_sh);
        r.stat("seconds_excess", format!("{:.3}", s3.xt));
        r.stat("seconds_grace", format!("{:.3}", s3.grace));
        r.stat("seconds_est", format!("{:.3}", s3.vt + s3.vt_scan.load(Relaxed) as f64 * 1e-9 + s3.xt));
    }
    if s3.lencap {
        // PCBR_LENCAP: the set-up's lines, then the plans repeated without the ceiling and the members whose final
        // copper came from such a plan (complete / open)
        for (k, v) in &s3.lencap_stats {
            r.stat(k, v);
        }
        r.stat("lencap_x", s3.lencap_x.load(Relaxed));
        let rel: Vec<usize> = (0..s3.nets.len()).filter(|&ni| s3.nets[ni].len_cap.is_some() && s3.rts[ni].released).collect();
        let names = |v: &[usize]| if v.is_empty() { "-".to_string() } else { v.iter().map(|&ni| encode_str(&chk.board.nets[s3.nets[ni].net as usize].name)).collect::<Vec<_>>().join(",") };
        let (rc, ro): (Vec<usize>, Vec<usize>) = rel.iter().partition(|&&ni| s3.rts[ni].complete);
        r.stat("lencap_released", rc.len());
        r.stat("lencap_released_nets", names(&rc));
        r.stat("lencap_released_open", ro.len());
        r.stat("lencap_released_open_nets", names(&ro));
    }
    if s3.switched > 0 || s3.auto {
        r.stat("switched_at", s3.switched);
    }
    for (k, v) in &s3.s2_stats {
        r.stat(k, v);
    }
    if s3.batched {
        r.stat("replans", s3.replans);
        r.stat("lambda_factor", format!("{:.3}", s3.lam));
    }
    r.stat("searches", st.searches);
    r.stat("pops", st.pops);
    r.stat("moves", st.moves);
    r.stat("move_evals", st.move_evals);
    r.stat("seconds_search", format!("{:.3}", st.t_search));
    r.stat("fail_searches", st.fail_searches);
    r.stat("clear_nodes", s3.clear.count());
    r.stat("clear_via_nodes", s3.clear_via.count());
    r.stat("clear_seg_moves", st.clear_seg);
    r.stat("clear_via_moves", st.clear_via);
    r.stat("via_reuse", st.via_reuse);
    if s3.xcheck > 0 {
        r.stat("xcheck_tests", st.xtests);
        r.stat("xcheck_bad", st.xbad);
    }
    // thread scaling: wall seconds per phase; par_slots - par_busy = idle worker-seconds inside
    // parallel regions (batch imbalance, small batches, thread start)
    let mut ph = s3.ph;
    ph[PH_SCAN] += s3.scan_ns.load(Relaxed) as f64 * 1e-9;
    ph[PH_PAR_BUSY] = s3.pool.iter().map(|w| w.st.t_plan).sum();
    for (k, v) in PH_NAMES.iter().zip(ph) {
        r.stat(&format!("seconds_ph_{}", k), format!("{:.3}", v));
    }
    r.stat("par_regions", s3.par_regions);
    if let Some(log) = &s3.batch_log {
        // makespan of the logged batches on T threads (batch order, next plan to the first free thread,
        // as plan_batch does); batch_sum = their one-thread time
        let sum: f64 = log.iter().flatten().sum();
        r.stat("batch_n", log.len());
        r.stat("batch_multi", log.iter().filter(|b| b.len() > 1).count());
        r.stat("batch_sum_s", format!("{:.3}", sum));
        for nt in [2usize, 4, 8, 16] {
            let mut mk = 0.0;
            for b in log {
                let mut free = vec![0.0f64; nt.min(b.len()).max(1)];
                for &t in b {
                    let k = (0..free.len()).min_by(|&i, &j| free[i].total_cmp(&free[j])).unwrap();
                    free[k] += t;
                }
                mk += free.iter().cloned().fold(0.0, f64::max);
            }
            r.stat(&format!("batch_makespan_{}", nt), format!("{:.3}", mk));
        }
        // the longest plan of every batch: no thread count goes below this
        let crit: f64 = log.iter().map(|b| b.iter().cloned().fold(0.0, f64::max)).sum();
        r.stat("batch_critical_s", format!("{:.3}", crit));
    }
    r.stat("segr_calls", st.segr[0]);
    r.stat("segr_cand", st.segr[1]);
    r.stat("segr_exact", st.segr[2]);
    r.stat("via_calls", st.segr[3]);
    r.stat("via_cand", st.segr[4]);
    r.stat("chk_seg_calls", st.segr[5]);
    r.stat("chk_via_calls", st.segr[6]);
    // Checker calls for static legality are a diagnostic on stderr, not a STAT line. The shared verdict caches
    // (sref / vref and the far-move caches) are filled by whichever thread asks first, so with --threads > 1
    // this count depends on the thread schedule (H07, 11-14: 20498561 vs 20451415 on byte-identical input with
    // identical routes). It is not on the work clock. detail.routes holds only schedule-independent values.
    eprintln!("pcbr detail: diag static_calls={} static_via_calls={} (thread-schedule dependent with --threads > 1)", st.statics, st.prof[4]);
    r.stat("heap_pushes", st.ast[0]);
    r.stat("hbox_evals", st.ast[1]);
    r.stat("search_ends", st.ast[2]);
    // PCBR_S3_PLANMEMO: only with the switch on (off: no STAT, the parent's lines)
    if s3.plan_memo {
        r.stat("s3_planmemo_workers", s3.pm_workers);
        r.stat("moves", st.moves);
    }
    if PROF.load(Relaxed) {
        // the tight query's bucket scan (PCBR_S3_TIGHTQ on; 0 off): entries read, cells read, bucket side, board max_clr
        r.stat("idx_scanned", crate::index::buckets::IDX_SCANNED.load(Relaxed));
        r.stat("idx_cells", crate::index::buckets::IDX_CELLS.load(Relaxed));
        r.stat("idx_side_nm", chk.routed.side());
        r.stat("idx_max_clr_nm", chk.board.max_clr);
        r.stat("prof_static_seg_s", format!("{:.3}", st.prof[0] as f64 * 1e-9));
        r.stat("prof_static_via_s", format!("{:.3}", st.prof[1] as f64 * 1e-9));
        r.stat("prof_routed_seg_s", format!("{:.3}", st.prof[2] as f64 * 1e-9));
        r.stat("prof_routed_via_s", format!("{:.3}", st.prof[3] as f64 * 1e-9));
    }
    r.stat("fail_pops", st.fail_pops);
    if s3.wall.on {
        let w = &s3.wall;
        r.stat("wall_groups_probed", w.floods);
        r.stat("wall_groups_dead", w.dead);
        r.stat("wall_nets_dead", s3.nets.iter().filter(|n| n.groups.iter().any(|g| g.dead)).count());
        r.stat("wall_dead_fixed", w.dead_fixed);
        r.stat("wall_dead_static", w.dead_static);
        r.stat("wall_pops", w.pops);
        r.stat("wall_work_s", format!("{:.3}", w.work_s));
        r.stat("wall_nets_zone_skipped", s3.nets.iter().filter(|n| zone_net(&chk.board, n.net)).count());
        for (i, l) in w.log.iter().enumerate() {
            r.stat(&format!("wall_{}", i), l);
        }
    }
    if s3.fail_cap.is_some() {
        r.stat("fail_cap_hits", st.cap_hits);
    }
    if s3.negfail > 0 {
        r.stat("negfail_stops", st.negfail_stops);
    }
    if s3.strictfail > 0 {
        r.stat("strictfail_stops", st.strictfail_stops);
    }
    if s3.zpartial {
        r.stat("zpartial_zone_nets", s3.zp_zone.iter().filter(|&&z| z).count());
        r.stat("zpartial_time_cut", s3.zp[0]);
        r.stat("zpartial_time_kept", s3.zp[1]);
        r.stat("zpartial_strict_open", s3.zp[2]);
        r.stat("zpartial_strict_kept", s3.zp[3]);
    }
    if s3.pt.cfg.on {
        s3.pt_stats(chk, &mut r, best_k);
        // the searches of the plane-mode plans (pt_plan) that found nothing, and their pops: part of fail_searches /
        // fail_pops, summed over the workers the same way
        r.stat("planetgt_fail_searches", st.pt_fail_searches);
        r.stat("planetgt_fail_pops", st.pt_fail_pops);
        // PCBR_S3_ZPOCKET: written only when it is on
        if s3.pt.cfg.zpocket != 0 {
            s3.zp_stats(chk, &mut r, &st);
        }
    }
    if s3.sfs {
        // PCBR_S3_SFSWEEP: the sweep's counters, summed over the attempts of the process (FORMAT.md Change 2026-11-21)
        let f = &s3.sfs_st;
        r.stat("sfsweep_calls", f[SF_CALLS]);
        r.stat("sfsweep_no_time", f[SF_NO_TIME]);
        r.stat("sfsweep_list", f[SF_LIST]);
        r.stat("sfsweep_nets_tried", f[SF_NETS]);
        r.stat("sfsweep_tried", f[SF_TRIED]);
        r.stat("sfsweep_completed", f[SF_COMPLETED]);
        r.stat("sfsweep_improved", f[SF_IMPROVED]);
        r.stat("sfsweep_conn", f[SF_CONN]);
        r.stat("sfsweep_oc_before", f[SF_OC0]);
        r.stat("sfsweep_oc_after", f[SF_OC1]);
        r.stat("sfsweep_skipped_time", f[SF_SKIPPED]);
        r.stat("sfsweep_work_s", format!("{:.3}", s3.sfs_work));
    }
    // PCBR_FILL_HOLEKO: its value and its reach on this board (check.rs holeko_reach: the largest hole-over-land
    // knockout excess in nm over the board's via padstacks and zone clearances, and the pairs above 0)
    if chk.holeko() != 0 {
        let (w, n) = chk.holeko_reach();
        r.stat("holeko", chk.holeko());
        r.stat("holeko_reach_nm", if w == i64::MIN { "-".to_string() } else { w.to_string() });
        r.stat("holeko_reach_pairs", n);
    }
    // PCBR_S3_EARLYFAIL: its STATs only when it is on (detail\ef.rs)
    s3.ef_stats(chk, &mut r, ef_note);
    r.stat("seconds_setup", format!("{:.3}", t_setup));
    r.stat("seconds_negotiation", format!("{:.3}", t_neg - t_setup));
    r.stat("seconds", format!("{:.3}", t0.elapsed().as_secs_f64()));
    r
}

#[cfg(test)]
mod tests {
    //! PCBR_S3_WALL / PCBR_S3_FAILCAP (G_DIRECTION_B 5.3) on the tiny board (10 x 8 mm, F.Cu + B.Cu, pitch 0.2 mm). The
    //! switches are passed to run_x, not set in the environment (tests run in parallel).
    use super::*;

    fn nm(v: f64) -> i64 {
        (v * 1e6).round() as i64
    }

    /// The tiny board with net 1 = `N1 <cls> <vcap> <kind>` (`net1`), net 2 = W (no pads: the owner of the fixed walls),
    /// and one F.Cu SMD pad of net 1 per (x, y, half width, half height) in mm, pad i on footprint i.
    fn wall_board(net1: &str, pads: &[(f64, f64, f64, f64)]) -> Board {
        let tiny = include_str!("../../examples/tiny/board.pcbr");
        let head = &tiny[..tiny.find("NET 1 ").unwrap()];
        let tail = &tiny[tiny.find("OUTLINE").unwrap()..];
        let mut s = format!("{}NET 1 {}\nNET 2 W 0 -1 S\n", head, net1);
        for (i, &(x, y, _, _)) in pads.iter().enumerate() {
            s += &format!("FP {} R{} {} {} 0 F 0\n", i, i + 1, nm(x), nm(y));
        }
        for (i, &(x, y, _, _)) in pads.iter().enumerate() {
            s += &format!("PAD {} {} 1 1 {} {} smd 0\n", i, i, nm(x), nm(y));
        }
        for (i, &(x, y, hw, hh)) in pads.iter().enumerate() {
            let (x0, y0, x1, y1) = (nm(x - hw), nm(y - hh), nm(x + hw), nm(y + hh));
            s += &format!("CU P {} 0 1 200000 250000 P 0 4 {} {} {} {} {} {} {} {}\n", i, x0, y0, x1, y0, x1, y1, x0, y1);
            s += &format!("MASK {} 0 P 50000 4 {} {} {} {} {} {} {} {}\n", i, x0, y0, x1, y0, x1, y1, x0, y1);
        }
        s += tail;
        Board::parse(&s).unwrap()
    }

    /// Fixed copper of net W on F.Cu: the rectangle (x0, y0)-(x1, y1) in mm, 0.2 mm wide; `gap`: without its right side.
    fn ring(b: &Board, (x0, y0, x1, y1): (f64, f64, f64, f64), gap: bool) -> Routes {
        let p = |x: f64, y: f64| Pt::new(nm(x), nm(y));
        let mut sides = vec![(p(x0, y0), p(x1, y0)), (p(x0, y1), p(x1, y1)), (p(x0, y0), p(x0, y1))];
        if !gap {
            sides.push((p(x1, y0), p(x1, y1)));
        }
        let mut r = Routes::new(b.hash, "pre");
        for (a, bq) in sides {
            r.tracks.push(Track { net: 2, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a, b: bq });
        }
        r
    }

    /// A checker with `pre` loaded as fixed copper (as `pcbr detail --pre`).
    fn checker(b: &Board, pre: &Routes) -> Checker {
        let mut chk = Checker::new(b.clone());
        chk.load_routes(pre);
        chk
    }

    fn stat<'a>(r: &'a Routes, k: &str) -> Option<&'a str> {
        r.stats.iter().find(|(a, _)| a == k).map(|(_, v)| v.as_str())
    }

    /// S3 with the switch on, as run_x sets it up (without the eager probe).
    fn s3_wall(chk: &Checker) -> S3 {
        let mut s3 = S3::new(chk, 36.0, 1, None);
        s3.wall.on = true;
        s3.wall.probed = vec![false; s3.nets.len()];
        s3
    }

    /// the tiny board's two pads (pads 0 and 1)
    const R1: (f64, f64, f64, f64) = (2.0, 4.0, 0.5, 0.3);
    const R2: (f64, f64, f64, f64) = (8.0, 4.0, 0.5, 0.3);
    /// a ring around R1: top and bottom 0.6 mm from its centre (within WALL_NEAR), the sides 1.1 mm
    const POCKET: (f64, f64, f64, f64) = (0.9, 3.4, 3.1, 4.6);

    /// probe_dead_pocket: R1 closed in by fixed copper, vias off. The set-up flood proves it dead, no search aims at it
    /// (no failed search in the whole run), the net ends `walled`, the wall's top and bottom count as fixed copper
    /// near it. Switch off: the same board ends open otherwise and writes none of the new STATs.
    #[test]
    fn probe_dead_pocket() {
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let r = run_x(&mut chk, &StageOpts::default(), true, None);
        assert_eq!(r.open, vec![(1, "walled".to_string())]);
        assert_eq!(stat(&r, "wall_groups_dead"), Some("1"));
        assert_eq!(stat(&r, "wall_nets_dead"), Some("1"));
        assert_eq!(stat(&r, "wall_dead_fixed"), Some("1"));
        assert_eq!(stat(&r, "wall_dead_static"), Some("0"));
        assert_eq!(stat(&r, "fail_searches"), Some("0"));
        assert!(stat(&r, "fail_cap_hits").is_none());
        let w0: Vec<&str> = stat(&r, "wall_0").unwrap().split(',').collect();
        assert_eq!((w0[0], w0[1], w0[3], w0[4]), ("1", "0", "2", "0"), "{:?}", w0);
        assert!(w0[2].parse::<usize>().unwrap() <= WALL_CAP0);
        assert!(stat(&r, "wall_1").is_none());
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let r0 = run_x(&mut chk, &StageOpts::default(), false, None);
        assert_eq!(r0.open.len(), 1);
        assert_ne!(r0.open[0].1, "walled");
        assert!(r0.stats.iter().all(|(k, _)| !k.starts_with("wall_") && k != "fail_cap_hits"), "{:?}", r0.stats);
        assert_ne!(stat(&r0, "fail_searches"), Some("0"));
    }

    /// zone_net_never_walled (the director 11-20): the dead pocket on a zone net (kind Z). WALL floods none of its
    /// groups: nothing probed or dead, the net is not `walled` and ends as in the switch-off run, and
    /// wall_nets_zone_skipped counts it. The signal-net pocket of probe_dead_pocket is still dead (wall_nets_zone_skipped 0).
    #[test]
    fn zone_net_never_walled() {
        let b = wall_board("N1 0 0 Z", &[R1, R2]);
        assert!(zone_net(&b, 1) && !zone_net(&b, 2));
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let r = run_x(&mut chk, &StageOpts::default(), true, None);
        assert_eq!(stat(&r, "wall_groups_probed"), Some("0"));
        assert_eq!(stat(&r, "wall_groups_dead"), Some("0"));
        assert_eq!(stat(&r, "wall_nets_zone_skipped"), Some("1"));
        assert!(stat(&r, "wall_0").is_none());
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let r0 = run_x(&mut chk, &StageOpts::default(), false, None);
        assert_eq!(r.open.len(), 1);
        assert_ne!(r.open[0].1, "walled");
        assert_eq!((&r.tracks, &r.vias, &r.open), (&r0.tracks, &r0.vias, &r0.open));
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let r = run_x(&mut chk, &StageOpts::default(), true, None);
        assert_eq!(r.open, vec![(1, "walled".to_string())]);
        assert_eq!(stat(&r, "wall_nets_zone_skipped"), Some("0"));
    }

    /// probe_alive: the same ring with a gap: nothing dead, the net is routed, and the routes are the switch-off run's.
    #[test]
    fn probe_alive() {
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let run = |wall: bool| {
            let mut chk = checker(&b, &ring(&b, POCKET, true));
            run_x(&mut chk, &StageOpts::default(), wall, None)
        };
        let (r1, r0) = (run(true), run(false));
        assert!(r1.open.is_empty(), "{:?}", r1.open);
        assert_eq!(stat(&r1, "wall_groups_dead"), Some("0"));
        assert!(!r1.tracks.is_empty());
        assert_eq!((&r1.tracks, &r1.vias, &r1.open), (&r0.tracks, &r0.vias, &r0.open));
    }

    /// probe_pocket_with_partner: two pads of net 1 in one pocket, a third outside. The two reach each other (the
    /// targets are every group, not the nearest), so neither is ever dead. The third cannot reach either: on this small
    /// board its flood runs empty with the larger cap, and it is the dead one.
    #[test]
    fn probe_pocket_with_partner() {
        let b = wall_board("N1 0 0 S", &[(1.5, 4.0, 0.3, 0.3), (3.5, 4.0, 0.3, 0.3), (8.0, 4.0, 0.3, 0.3)]);
        let pre = ring(&b, (0.6, 3.4, 4.4, 4.6), false);
        let mut chk = checker(&b, &pre);
        let mut s3 = s3_wall(&chk);
        assert_eq!(s3.nets[0].groups.len(), 3);
        assert_eq!(s3.probe_net(&mut chk, 0, WALL_CAP0), 0);
        assert_eq!(s3.probe_net(&mut chk, 0, WALL_CAP1), 1);
        for g in &s3.nets[0].groups {
            let outside = g.pads[0] == 2;
            assert_eq!((g.reach, g.dead), (!outside, outside), "{:?}", g.pads);
        }
        let mut chk = checker(&b, &pre);
        let r = run_x(&mut chk, &StageOpts::default(), true, None);
        for (k, v) in &r.stats {
            if k.strip_prefix("wall_").map_or(false, |s| s.parse::<usize>().is_ok()) {
                assert_eq!(v.split(',').nth(1), Some("2"), "{} {}", k, v);
            }
        }
    }

    /// The planar case: in a planar attempt (vias off for every net) a flood still uses the net's via permission. R1 is
    /// walled on F.Cu only: with vias allowed its flood leaves through a via and reaches R2; with vias forbidden it is
    /// dead. The net's planar setting is left as it was.
    #[test]
    fn probe_planar_uses_vias() {
        for (vcap, alive) in [("-1", true), ("0", false)] {
            let b = wall_board(&format!("N1 0 {} S", vcap), &[R1, R2]);
            let mut chk = checker(&b, &ring(&b, (0.8, 2.8, 4.6, 5.2), false));
            let mut s3 = s3_wall(&chk);
            for n in s3.nets.iter_mut() {
                n.vias = false;
            }
            let dead = s3.probe_net(&mut chk, 0, WALL_CAP1);
            let g = &s3.nets[0].groups[0];
            assert_eq!(g.pads, vec![0]);
            assert_eq!((g.reach, g.dead, dead), (alive, !alive, !alive as usize), "vcap {}", vcap);
            assert!(!s3.nets[0].vias);
        }
    }

    /// lazy_probe: a pocket larger than WALL_CAP0 nodes (static: no fixed copper within WALL_NEAR). Alive after the
    /// set-up flood (it stops at its cap); dead after the net's first `blocked` plan, whose search is the only one
    /// that fails in the whole run.
    #[test]
    fn lazy_probe() {
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let big = (0.6, 0.6, 5.4, 7.4);
        let mut chk = checker(&b, &ring(&b, big, false));
        let mut s3 = s3_wall(&chk);
        assert_eq!(s3.probe_net(&mut chk, 0, WALL_CAP0), 0);
        assert!(s3.nets[0].groups.iter().all(|g| !g.dead && !g.reach));
        let mut chk = checker(&b, &ring(&b, big, false));
        let r = run_x(&mut chk, &StageOpts::default(), true, None);
        assert_eq!(r.open, vec![(1, "walled".to_string())]);
        assert_eq!(stat(&r, "wall_groups_dead"), Some("1"));
        assert_eq!(stat(&r, "wall_dead_static"), Some("1"));
        assert_eq!(stat(&r, "wall_groups_probed"), Some("3"));
        assert_eq!(stat(&r, "fail_searches"), Some("1"));
        let w0: Vec<&str> = stat(&r, "wall_0").unwrap().split(',').collect();
        assert_eq!((w0[0], w0[1], w0[3]), ("1", "0", "0"));
        let pops: usize = w0[2].parse().unwrap();
        assert!(pops > WALL_CAP0 && pops <= WALL_CAP1, "{}", pops);
    }

    /// The fail cap: PCBR_S3_FAILCAP applies only to non-strict searches of nets whose board kind is not Z; unset,
    /// every search keeps 3 M pops. In a run (switch off) the walled pocket's searches stop at a cap of 5 pops for a
    /// signal net, not for a zone net; `fail_cap_hits` is written only when the cap is set.
    #[test]
    fn fail_cap() {
        assert_eq!(FAIL_CAP, 3_000_000);
        assert_eq!(fail_cap_of(None, false, 'S'), FAIL_CAP);
        assert_eq!(fail_cap_of(None, true, 'Z'), FAIL_CAP);
        assert_eq!(fail_cap_of(Some(1_000_000), false, 'S'), 1_000_000);
        assert_eq!(fail_cap_of(Some(1_000_000), false, 'X'), 1_000_000);
        assert_eq!(fail_cap_of(Some(1_000_000), true, 'S'), FAIL_CAP);
        assert_eq!(fail_cap_of(Some(1_000_000), false, 'Z'), FAIL_CAP);
        for (kind, hit) in [('S', true), ('Z', false)] {
            let b = wall_board(&format!("N1 0 0 {}", kind), &[R1, R2]);
            let mut chk = checker(&b, &ring(&b, POCKET, false));
            let r = run_x(&mut chk, &StageOpts::default(), false, Some(5));
            let n: u64 = stat(&r, "fail_cap_hits").unwrap().parse().unwrap();
            assert_eq!(n > 0, hit, "kind {} hits {}", kind, n);
            let mut chk = checker(&b, &ring(&b, POCKET, false));
            assert!(stat(&run_x(&mut chk, &StageOpts::default(), false, None), "fail_cap_hits").is_none());
        }
    }

    /// S3 on `chk` with PCBR_S3_ZPARTIAL as run_xz sets it up.
    fn s3_zp(chk: &Checker, on: bool) -> S3 {
        let mut s3 = S3::new(chk, 36.0, 1, None);
        s3.zpartial = on;
        if on {
            s3.zp_zone = s3.nets.iter().map(|n| zone_net(&chk.board, n.net)).collect();
        }
        s3
    }

    /// PCBR_S3_ZPARTIAL (the director 11-20), negotiation: a zone net whose re-plan the deadline cut short (here: nothing
    /// joined, OPEN `time`) gets its copper from before the re-plan back, which joined more of its pin groups. A signal
    /// net, the switch off, or a strict re-plan keep the cut plan. An old copper that joins no more stays out.
    #[test]
    fn zpartial_time_cut_keeps_copper() {
        for (kind, on, back) in [('Z', true, true), ('Z', false, false), ('S', true, false)] {
            let b = wall_board(&format!("N1 0 0 {}", kind), &[R1, R2]);
            let mut chk = Checker::new(b.clone());
            let mut s3 = s3_zp(&chk, on);
            assert!(s3.route_net(&mut chk, 0, false, 1.0));
            let routed = s3.snapshot(0);
            assert!(!routed.pieces.is_empty());
            let before = s3.zp_snap(0, false);
            assert_eq!(before.is_some(), back, "kind {} on {}", kind, on);
            assert!(s3.zp_snap(0, true).is_none());
            s3.rip(&mut chk, 0);
            s3.rts[0].complete = false;
            s3.rts[0].reason = "time";
            s3.zp_keep_time(&mut chk, 0, before);
            let rt = &s3.rts[0];
            assert_eq!((rt.complete, rt.reason, rt.pieces.len()), if back { (true, routed.reason, routed.pieces.len()) } else { (false, "time", 0) });
            assert_eq!(rt.items.len(), rt.pieces.len());
            assert_eq!(s3.zp, if back { [1, 1, 0, 0] } else { [0; 4] });
            assert_eq!(s3.open_connections(0), if back { 0 } else { 1 });
        }
        let b = wall_board("N1 0 0 Z", &[R1, R2]);
        let mut chk = Checker::new(b.clone());
        let mut s3 = s3_zp(&chk, true);
        let before = s3.zp_snap(0, false);
        s3.rts[0].reason = "time";
        s3.zp_keep_time(&mut chk, 0, before);
        assert_eq!((s3.zp, s3.rts[0].reason), ([1, 0, 0, 0], "time"));
    }

    /// PCBR_S3_ZPARTIAL, strict mode: a zone net ripped from its copper and left open by its strict re-plan gets that
    /// copper minus the pieces that conflict now (none here: all of it, reason the plan's) when it joins more of its pin
    /// groups; an old copper that joins no more leaves the plan's copper in place.
    #[test]
    fn zpartial_strict_keeps_salvage() {
        let b = wall_board("N1 0 0 Z", &[R1, R2]);
        let mut chk = Checker::new(b.clone());
        let mut s3 = s3_zp(&chk, true);
        assert!(s3.route_net(&mut chk, 0, false, 1.0));
        let old = s3.snapshot(0);
        s3.rip(&mut chk, 0);
        s3.rts[0].reason = "strict-fail";
        assert_eq!(s3.open_connections(0), 1);
        s3.zp_keep_strict(&mut chk, 0, old.clone());
        assert_eq!(s3.zp, [0, 0, 1, 1]);
        let rt = &s3.rts[0];
        assert_eq!((rt.complete, rt.reason, rt.pieces.len(), rt.items.len()), (false, "strict-fail", old.pieces.len(), old.pieces.len()));
        assert_eq!(s3.open_connections(0), 0);
        let cur = s3.snapshot(0);
        s3.zp_keep_strict(&mut chk, 0, NetRt::default());
        assert_eq!(s3.zp, [0, 0, 2, 1]);
        let rt = &s3.rts[0];
        assert_eq!((rt.complete, rt.reason, rt.pieces.len(), rt.items.len()), (false, "strict-fail", cur.pieces.len(), cur.pieces.len()));
    }

    /// PCBR_S3_ZPARTIAL in a run without a deadline cut (the pocket open, and closed with R1 unreachable): the same copper
    /// and OPEN records as the switch-off run; the zpartial_* STATs only with the switch on.
    #[test]
    fn zpartial_run_same_without_cuts() {
        for gap in [true, false] {
            let b = wall_board("N1 0 0 Z", &[R1, R2]);
            let run = |zp: bool| {
                let mut chk = checker(&b, &ring(&b, POCKET, gap));
                run_xz(&mut chk, &StageOpts::default(), false, None, zp)
            };
            let (r1, r0) = (run(true), run(false));
            assert_eq!((&r1.tracks, &r1.vias, &r1.open), (&r0.tracks, &r0.vias, &r0.open), "gap {}", gap);
            assert_eq!(r1.open.is_empty(), gap);
            assert_eq!(stat(&r1, "zpartial_zone_nets"), Some("1"));
            assert_eq!(stat(&r1, "zpartial_time_cut"), Some("0"));
            assert!(r0.stats.iter().all(|(k, _)| !k.starts_with("zpartial_")), "{:?}", r0.stats);
        }
    }

    // PCBR_OPEN_ALL (rung G switch 4, S3R)
    #[test]
    fn open_conn_all_text_sorted() {
        assert_eq!(open_conn_all_text(&[]), "-");
        assert_eq!(open_conn_all_text(&[(5, 0), (2, 0)]), "-");
        assert_eq!(open_conn_all_text(&[(12, 3), (2, 1), (7, 0), (5, 2)]), "2:1,5:2,12:3");
    }

    /// 10 x 8 mm, 2 layers. N1: two F.Cu pads (routable). N2 (vcap 0): an F.Cu pad and a B.Cu pad (1 open connection).
    /// N3 (vcap 0): two F.Cu pads and a B.Cu pad (the F.Cu pair joins; 1 open connection).
    fn board_text() -> String {
        let mut s = String::from(
            "PCBR 1\nBOARD oca\nSOURCE hand-written\nRULE min_clearance 200000\nRULE min_track_width 200000\n\
             RULE hole_clearance 250000\nRULE hole_to_hole 250000\nRULE copper_edge_clearance 300000\nRULE mask_to_copper 0\n\
             RULE via_mask_margin -1\nRULE eps 0\nLAYER 0 0 F.Cu signal S\nLAYER 1 2 B.Cu signal S\nSPAN 0 0 1 through\n\
             CLASS 0 Default\nPROFILE 0 0 200000 200000\nTRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1\n\
             VIARULE 0 0 0 600000 300000 200000 250000 250000 300000\nREGION 0 I * board\n\
             NET 0 % 0 0 X\nNET 1 N1 0 -1 S\nNET 2 N2 0 0 S\nNET 3 N3 0 0 S\n",
        );
        let pads = [(1, 2_000_000, 4_000_000, 0), (1, 8_000_000, 4_000_000, 0), (2, 2_000_000, 1_500_000, 0), (2, 8_000_000, 1_500_000, 1),
                    (3, 2_000_000, 6_500_000, 0), (3, 5_000_000, 6_500_000, 0), (3, 8_000_000, 6_500_000, 1)];
        for (i, &(_, x, y, l)) in pads.iter().enumerate() {
            s += &format!("FP {} P{} {} {} 0 {} 0\n", i, i, x, y, if l == 0 { "F" } else { "B" });
        }
        for (i, &(n, x, y, l)) in pads.iter().enumerate() {
            s += &format!("PAD {} {} 1 {} {} {} smd {}\nCU P {} {} {} 200000 250000 C {} {} 300000\nMASK {} {} C {} {} 350000\n",
                          i, i, n, x, y, l, i, l, n, x, y, i, l, x, y);
        }
        s + "OUTLINE 1 4 0 0 10000000 0 10000000 8000000 0 8000000\nEDGE 0 K 0 0 10000000 0 50000\n\
             EDGE 1 K 10000000 0 10000000 8000000 50000\nEDGE 2 K 10000000 8000000 0 8000000 50000\n\
             EDGE 3 K 0 8000000 0 0 50000\nEND\n"
    }

    /// PCBR_S3_FIXJOIN (12-06, RESERVE KEEP): net 1's two pads joined by a fixed track of net 1 are one pin group; the
    /// same track as net 2's copper, or no copper, leaves them two.
    #[test]
    fn fixjoin_merges_groups_joined_by_fixed_copper() {
        let b = Board::parse(&board_text()).unwrap();
        let p1: Vec<PadId> = b.net_pads[1].clone();
        let g0 = pin_groups(&b, &p1);
        assert_eq!(g0.len(), 2);
        assert_eq!(join_by_fixed(&Checker::new(b.clone()), 1, g0.clone()), g0);
        let mut pre = Routes::new(b.hash, "pre");
        pre.tracks.push(Track { net: 1, layer: 0, pid: 0, width: 200_000, flags: "F".into(), a: Pt::new(2_000_000, 4_000_000), b: Pt::new(8_000_000, 4_000_000) });
        let mut chk = Checker::new(b.clone());
        chk.load_routes(&pre);
        let g1 = join_by_fixed(&chk, 1, g0.clone());
        assert_eq!(g1.len(), 1);
        assert_eq!(g1[0].len(), 2);
        let mut pre2 = pre.clone();
        pre2.tracks[0].net = 2;
        let mut chk2 = Checker::new(b.clone());
        chk2.load_routes(&pre2);
        assert_eq!(join_by_fixed(&chk2, 1, g0.clone()).len(), 2);
    }

    /// LOPEN (12-06, box4 RSVH1: no LOPEN line came out of S3, so every RESERVE round with a gain was refused as
    /// lopen-changed): the --pre file's LOPEN records come out of S3 as they went in, written as the pre file wrote them;
    /// a pre file without LOPEN gives none.
    #[test]
    fn lopen_passes_through_s3() {
        let b = Board::parse(&board_text()).unwrap();
        let opts = StageOpts { threads: 1, time_limit_s: 5.0, pre: None };
        let mut pre = Routes::new(b.hash, "pre");
        pre.lopen = vec![(1, Some(BBox { x0: 1_000_000, y0: 1_000_000, x1: 9_000_000, y1: 2_000_000 })), (0, None)];
        let mut chk = Checker::new(b.clone());
        let _ = chk.check_routes(&pre);
        let out = run(&mut chk, &opts);
        assert_eq!(out.lopen, pre.lopen);
        let lines = |r: &Routes| r.to_text().lines().filter(|l| l.starts_with("LOPEN ")).map(String::from).collect::<Vec<_>>();
        assert_eq!(lines(&out), vec!["LOPEN 1 1000000,1000000,9000000,2000000".to_string(), "LOPEN 0 -".to_string()]);
        assert_eq!(lines(&out), lines(&pre));
        let mut chk0 = Checker::new(b.clone());
        let _ = chk0.check_routes(&Routes::new(b.hash, "pre"));
        let out0 = run(&mut chk0, &opts);
        assert!(out0.lopen.is_empty() && lines(&out0).is_empty());
    }

    /// PCBR_DRCFIX (holes_co_located, the BALL ladder's H06 rows): net 1 = an escape slot (S1e's tiny SMD pad of a
    /// via-in-pad footprint, on F.Cu at a fixed via of the net) and an SMD pad on B.Cu. With the switch S3 goes down
    /// through the fixed via and drills nothing at its centre; fixed + S3 copper has no co-located pair.
    #[test]
    fn drcfix_s3_reuses_fixed_via() {
        let head = &board_text()[..board_text().find("NET 0 ").unwrap()];
        let s = format!(
            "{}NET 0 % 0 0 X\nNET 1 N1 0 -1 S\nNET 2 W 0 -1 S\nFP 0 ESCSLOT 4000000 4000000 0 F 1\nFP 1 P1 8000000 4000000 0 B 0\n\
             PAD 0 0 1 1 4000000 4000000 smd 0\nCU P 0 0 1 0 0 C 4000000 4000000 1000\n\
             PAD 1 1 1 1 8000000 4000000 smd 1\nCU P 1 1 1 200000 250000 C 8000000 4000000 300000\nMASK 1 1 C 8000000 4000000 350000\n\
             OUTLINE 1 4 0 0 10000000 0 10000000 8000000 0 8000000\nEDGE 0 K 0 0 10000000 0 50000\n\
             EDGE 1 K 10000000 0 10000000 8000000 50000\nEDGE 2 K 10000000 8000000 0 8000000 50000\n\
             EDGE 3 K 0 8000000 0 0 50000\nEND\n",
            head
        );
        let b = Board::parse(&s).unwrap();
        let x = Pt::new(4_000_000, 4_000_000);
        let mut pre = Routes::new(b.hash, "pre");
        pre.vias.push(Via { net: 1, span: 0, p: x, dia: 600_000, drill: 300_000, flags: "F".into() });
        // a fixed ring of net W on F.Cu 0.6 mm around the slot: the net leaves it only down, and only at the slot
        let q = |dx: i64, dy: i64| Pt::new(4_000_000 + dx, 4_000_000 + dy);
        let d = 600_000;
        for (a, e) in [(q(-d, -d), q(d, -d)), (q(d, -d), q(d, d)), (q(d, d), q(-d, d)), (q(-d, d), q(-d, -d))] {
            pre.tracks.push(Track { net: 2, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a, b: e });
        }
        let opts = StageOpts { threads: 1, time_limit_s: 5.0, pre: None };
        let route = |on: bool| {
            let mut chk = Checker::new(b.clone());
            chk.set_drcfix(on);
            chk.load_routes(&pre);
            let out = run(&mut chk, &opts);
            let mut all = out.clone();
            all.tracks.retain(|t| !t.flags.contains('F') && t.net == 1);
            all.vias.retain(|v| !v.flags.contains('F'));
            let own_at_x = all.vias.iter().filter(|v| v.p == x).count();
            all.vias.extend(pre.vias.iter().cloned());
            let mut c2 = Checker::new(b.clone());
            c2.set_drcfix(true);
            let co = c2.check_routes(&all).into_iter().filter(|v| v.rel == "holes_co_located").count();
            (out, own_at_x, co)
        };
        let (on, at_x, co) = route(true);
        let (off, at_x_off, co_off) = route(false);
        let own = |r: &Routes| r.vias.iter().filter(|v| !v.flags.contains('F')).count();
        assert!(on.open.is_empty() && at_x == 0 && co == 0 && own(&on) == 0, "on: open {:?} vias {:?} | off: vias {:?} at_x {} co {}", on.open, on.vias, off.vias, at_x_off, co_off);
        // the switch-off router drills a second via at the fixed one (the ladder's rows)
        assert!(at_x_off >= 1 && co_off >= 1, "off: vias {:?} at_x {} co {}", off.vias, at_x_off, co_off);
    }

    /// PCBR_DRCFIX, the ladder's H19 row (/FPGA-DDR3L/CK1_N: an S3 via 117 um from S1e's fixed escape via of the net):
    /// the slot and its fixed via sit off the S3 lattice, so no path goes through the via (reuse needs its exact centre),
    /// and inside a ring of net W the only way down is a via of S3's own. Off, S3 drills it one lattice step from the
    /// fixed via (closer than hole-to-hole: `pcbr check` reports hole_to_hole); with the switch no via of the net comes
    /// within hole-to-hole of the fixed one (here the net then stays open).
    #[test]
    fn drcfix_s3_no_hole_to_hole_with_fixed_via() {
        let head = &board_text()[..board_text().find("NET 0 ").unwrap()];
        let (x0, y0) = (4_037_000i64, 4_000_000i64);
        // single-pad nets 3..5 with centres on the 0.1 mm grid: the lattice origin's residue stays the grid's
        let mut s = format!(
            "{}NET 0 % 0 0 X\nNET 1 N1 0 -1 S\nNET 2 W 0 -1 S\nNET 3 A 0 -1 S\nNET 4 B 0 -1 S\nNET 5 C 0 -1 S\n\
             FP 0 ESCSLOT {} {} 0 F 1\nFP 1 P1 8000000 4000000 0 B 0\n\
             PAD 0 0 1 1 {} {} smd 0\nCU P 0 0 1 0 0 C {} {} 1000\n\
             PAD 1 1 1 1 8000000 4000000 smd 1\nCU P 1 1 1 200000 250000 C 8000000 4000000 300000\nMASK 1 1 C 8000000 4000000 350000\n",
            head, x0, y0, x0, y0, x0, y0
        );
        for (i, (n, x, y)) in [(3, 1_000_000, 1_000_000), (4, 9_000_000, 7_000_000), (5, 1_000_000, 7_000_000)].into_iter().enumerate() {
            let k = i + 2;
            s += &format!("FP {} X{} {} {} 0 F 0\nPAD {} {} 1 {} {} {} smd 0\nCU P {} 0 {} 200000 250000 C {} {} 300000\nMASK {} 0 C {} {} 350000\n", k, k, x, y, k, k, n, x, y, k, n, x, y, k, x, y);
        }
        s += "OUTLINE 1 4 0 0 10000000 0 10000000 8000000 0 8000000\nEDGE 0 K 0 0 10000000 0 50000\n\
              EDGE 1 K 10000000 0 10000000 8000000 50000\nEDGE 2 K 10000000 8000000 0 8000000 50000\n\
              EDGE 3 K 0 8000000 0 0 50000\nEND\n";
        let b = Board::parse(&s).unwrap();
        let x = Pt::new(x0, y0);
        let mut pre = Routes::new(b.hash, "pre");
        pre.vias.push(Via { net: 1, span: 0, p: x, dia: 600_000, drill: 300_000, flags: "F".into() });
        // a fixed ring of net W on F.Cu 1.4 mm around the slot: inside, room for a via 0.55 - 0.8 mm from the centre
        let q = |dx: i64, dy: i64| Pt::new(x0 + dx, y0 + dy);
        let d = 1_400_000;
        for (a, e) in [(q(-d, -d), q(d, -d)), (q(d, -d), q(d, d)), (q(d, d), q(-d, d)), (q(-d, d), q(-d, -d))] {
            pre.tracks.push(Track { net: 2, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a, b: e });
        }
        let opts = StageOpts { threads: 1, time_limit_s: 5.0, pre: None };
        let near = |p: Pt| ((p.x - x0) as f64).hypot((p.y - y0) as f64) < 550_000.0;
        let route = |on: bool| {
            let mut chk = Checker::new(b.clone());
            chk.set_drcfix(on);
            chk.load_routes(&pre);
            assert!(!S3::new(&chk, 36.0, 1, None).lat.on_lattice(x));
            let out = run(&mut chk, &opts);
            let mut all = out.clone();
            all.tracks.retain(|t| !t.flags.contains('F') && t.net == 1);
            all.vias.retain(|v| !v.flags.contains('F'));
            let n_near = all.vias.iter().filter(|v| v.net == 1 && near(v.p)).count();
            all.vias.extend(pre.vias.iter().cloned());
            let mut c2 = Checker::new(b.clone());
            c2.set_drcfix(true);
            let h2h = c2.check_routes(&all).into_iter().filter(|v| v.rel == "hole_to_hole").count();
            (out, n_near, h2h)
        };
        let (on, near_on, h_on) = route(true);
        assert!(on.open.is_empty() && near_on == 0 && h_on == 0, "on: vias {:?} open {:?}", on.vias, on.open);
        assert_eq!(on.vias.iter().filter(|v| !v.flags.contains('F')).count(), 1, "{:?}", on.vias);
        // (switch off, S3's conflict scan also refuses that copper at the end, here with the same result; the search
        // itself no longer offers the via)
        let (off, _, h_off) = route(false);
        assert_eq!(h_off, 0, "{:?}", off.vias);
    }

    /// PCBR_OPEN_ALL=1 adds one STAT line right after open_conn_top, `<net>:<count>` ascending, summing to
    /// open_connections; without it there is no such line; copper, OPEN records and the other STAT keys are the same.
    #[test]
    fn open_conn_all_stat() {
        let b = Board::parse(&board_text()).unwrap();
        let opts = StageOpts { threads: 1, time_limit_s: 5.0, pre: None };
        let off = run(&mut Checker::new(b.clone()), &opts);
        std::env::set_var("PCBR_OPEN_ALL", "1");
        let on = run(&mut Checker::new(b), &opts);
        std::env::remove_var("PCBR_OPEN_ALL");
        let get = |r: &Routes, k: &str| r.stats.iter().filter(|(kk, _)| kk == k).map(|(_, v)| v.clone()).collect::<Vec<_>>();
        assert!(get(&off, "open_conn_all").is_empty());
        assert_eq!(get(&on, "open_conn_all"), vec!["2:1,3:1".to_string()], "{:?}", on.open);
        let sum: usize = get(&on, "open_conn_all")[0].split(',').map(|t| t.split(':').nth(1).unwrap().parse::<usize>().unwrap()).sum();
        assert_eq!(get(&on, "open_connections"), vec![sum.to_string()]);
        let i = on.stats.iter().position(|(k, _)| k == "open_conn_top").unwrap();
        assert_eq!(on.stats[i + 1].0, "open_conn_all");
        assert_eq!((&on.tracks, &on.vias, &on.open), (&off.tracks, &off.vias, &off.open));
        let keys = |r: &Routes| r.stats.iter().map(|(k, _)| k.clone()).filter(|k| k != "open_conn_all").collect::<Vec<_>>();
        assert_eq!(keys(&on), keys(&off));
    }

    // ---- PCBR_S3_PLANETGT (design\H_PLANETGT_DESIGN_20261120.md §7 (a)-(e), §9.5; review (f)-(o)). The switch is passed
    // to run_xzp / set on S3, never through the environment.

    const PT_ON: PtCfg = PtCfg { on: true, first: true, share_nm: pt::PT_SHARE_NM, latekeep: false, zpocket: 0 };

    fn mm(x: f64, y: f64) -> Pt {
        Pt::new(nm(x), nm(y))
    }

    fn rect(x0: f64, y0: f64, x1: f64, y1: f64) -> Vec<(f64, f64)> {
        vec![(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    }

    /// FORMAT polygon: `<rings> <n> x y ...` (mm in, nm out).
    fn poly_txt(rings: &[Vec<(f64, f64)>]) -> String {
        let mut s = format!("{}", rings.len());
        for r in rings {
            s += &format!(" {}", r.len());
            for &(x, y) in r {
                s += &format!(" {} {}", nm(x), nm(y));
            }
        }
        s
    }

    /// ZONE + ZPOLY (the whole board) of net `net` on `layers`, clearance `clr` mm, min width 0.25 mm.
    fn zone_txt(zid: usize, net: u32, layers: &str, clr: f64) -> String {
        format!("ZONE {} {} {} 0 {} 250000 solid 250000 250000 2\nZPOLY {} {}\n", zid, net, layers, nm(clr), zid, poly_txt(&[rect(0.0, 0.0, 20.0, 12.0)]))
    }

    fn fill_txt(zid: usize, layer: usize, rings: &[Vec<(f64, f64)>]) -> String {
        format!("FILL {} {} {}\n", zid, layer, poly_txt(rings))
    }

    /// GND's default plane: zone 0 on In1.Cu (clearance 0.2 mm), one FILL 0.5 mm inside the board edge.
    fn gnd_plane() -> String {
        zone_txt(0, 1, "1", 0.2) + &fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5)])
    }

    /// 20 x 12 mm; F.Cu (S), In1.Cu (P), with `two` In2.Cu (P), B.Cu (S); one through span; rules, class, profile and via
    /// rule (0.6 / 0.3 mm) as board_text. Nets: 1 GND (kind Z), 2 W (no pads: fixed copper), 3 S1, 4 VCC (kind Z, no pads).
    /// `pads`: (footprint, net, x, y, radius mm, through-hole): SMD discs on F.Cu, through-hole discs on every layer with
    /// a drill of half the pad; footprints in `vip` allow via-in-pad. `extra`: ZONE / FILL / THERMAL / KEEPOUT records.
    fn plane_board(two: bool, pads: &[(usize, u32, f64, f64, f64, bool)], vip: &[usize], extra: &str) -> Board {
        let nl = if two { 4 } else { 3 };
        let lb = nl - 1;
        let mut s = String::from(
            "PCBR 1\nBOARD plane\nSOURCE hand-written\nRULE min_clearance 200000\nRULE min_track_width 200000\n\
             RULE hole_clearance 250000\nRULE hole_to_hole 250000\nRULE copper_edge_clearance 300000\nRULE mask_to_copper 0\n\
             RULE via_mask_margin -1\nRULE eps 0\nLAYER 0 0 F.Cu signal S\nLAYER 1 1 In1.Cu power P\n",
        );
        if two {
            s += "LAYER 2 2 In2.Cu power P\n";
        }
        s += &format!("LAYER {} 31 B.Cu signal S\nSPAN 0 0 {} through\n", lb, lb);
        s += "CLASS 0 Default\nPROFILE 0 0 200000 200000\nTRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1\n\
              VIARULE 0 0 0 600000 300000 200000 250000 250000 300000\nREGION 0 I * board\n\
              NET 0 % 0 0 X\nNET 1 GND 0 -1 Z\nNET 2 W 0 -1 S\nNET 3 S1 0 -1 S\nNET 4 VCC 0 -1 Z\n";
        let nfp = pads.iter().map(|p| p.0 + 1).max().unwrap_or(0);
        for f in 0..nfp {
            let p = pads.iter().find(|p| p.0 == f).unwrap();
            s += &format!("FP {} U{} {} {} 0 F {}\n", f, f, nm(p.2), nm(p.3), vip.contains(&f) as u8);
        }
        for (i, &(f, n, x, y, _, th)) in pads.iter().enumerate() {
            s += &format!("PAD {} {} {} {} {} {} {} {}\n", i, f, i + 1, n, nm(x), nm(y), if th { "pth" } else { "smd" }, if th { "*" } else { "0" });
        }
        let mut nh = 0;
        for (i, &(_, n, x, y, r, th)) in pads.iter().enumerate() {
            let layers: Vec<usize> = if th { (0..nl).collect() } else { vec![0] };
            for l in layers {
                s += &format!("CU P {} {} {} 200000 250000 C {} {} {}\n", i, l, n, nm(x), nm(y), nm(r));
            }
            s += &format!("MASK {} 0 C {} {} {}\n", i, nm(x), nm(y), nm(r) + 50_000);
            if th {
                s += &format!("HOLE {} {} {} 1 0 {} 250000 250000 C {} {} {}\n", nh, i, n, lb, nm(x), nm(y), nm(r / 2.0));
                nh += 1;
            }
        }
        s += extra;
        s += "OUTLINE 1 4 0 0 20000000 0 20000000 12000000 0 12000000\nEDGE 0 K 0 0 20000000 0 50000\n\
              EDGE 1 K 20000000 0 20000000 12000000 50000\nEDGE 2 K 20000000 12000000 0 12000000 50000\n\
              EDGE 3 K 0 12000000 0 0 50000\nEND\n";
        Board::parse(&s).unwrap()
    }

    /// Fixed copper: tracks (net, layer, a, b) 0.2 mm wide and vias (net, x, y) of the via rule (0.6 / 0.3 mm).
    fn pre_cu(b: &Board, tracks: &[(u32, u8, (f64, f64), (f64, f64))], vias: &[(u32, f64, f64)]) -> Routes {
        let mut r = Routes::new(b.hash, "pre");
        for &(net, layer, a, bq) in tracks {
            r.tracks.push(Track { net, layer, pid: 0, width: 200_000, flags: "-".into(), a: mm(a.0, a.1), b: mm(bq.0, bq.1) });
        }
        for &(net, x, y) in vias {
            r.vias.push(Via { net, span: 0, p: mm(x, y), dia: 600_000, drill: 300_000, flags: "-".into() });
        }
        r
    }

    /// A wall of net W at x (mm) across the board on both signal layers: no track crosses it.
    fn wall_x(x: f64, lb: u8) -> Vec<(u32, u8, (f64, f64), (f64, f64))> {
        vec![(2, 0, (x, 0.2), (x, 11.8)), (2, lb, (x, 0.2), (x, 11.8))]
    }

    /// A closed square ring of net W (half side h mm) around (x, y) on `layers`.
    fn ring_w(x: f64, y: f64, h: f64, layers: &[u8]) -> Vec<(u32, u8, (f64, f64), (f64, f64))> {
        let c = [(x - h, y - h), (x + h, y - h), (x + h, y + h), (x - h, y + h)];
        let mut v = Vec::new();
        for &l in layers {
            for k in 0..4 {
                v.push((2, l, c[k], c[(k + 1) % 4]));
            }
        }
        v
    }

    fn run_pt(b: &Board, pre: &Routes, pt: PtCfg) -> Routes {
        let mut chk = checker(b, pre);
        run_xzp(&mut chk, &StageOpts { threads: 1, time_limit_s: 10.0, pre: None }, false, None, false, pt)
    }

    /// S3 with the switch on and its set-up done, as run_xzp does it.
    fn s3_pt(chk: &Checker, pt: PtCfg) -> S3 {
        let mut s3 = S3::new(chk, 36.0, 1, None);
        s3.pt.cfg = pt;
        s3.pt_setup(chk);
        s3
    }

    fn ni_of(s3: &S3, net: u32) -> usize {
        s3.nets.iter().position(|n| n.net == net).unwrap()
    }

    fn gi_of(s3: &S3, ni: usize, pad: u32) -> usize {
        s3.nets[ni].groups.iter().position(|g| g.pads.contains(&pad)).unwrap()
    }

    fn dist_mm(a: Pt, b: Pt) -> f64 {
        ((a.x - b.x) as f64).hypot((a.y - b.y) as f64) / 1e6
    }

    fn gnd_vias(r: &Routes) -> Vec<Pt> {
        r.vias.iter().filter(|v| v.net == 1).map(|v| v.p).collect()
    }

    /// (a), (g): two balls a wall keeps apart each join the plane by a via: complete with 2 vias at two points, each via
    /// piece carrying both signal-layer nodes. Off: the net stays open and no planetgt_ STAT is written.
    #[test]
    fn planetgt_two_balls_by_plane_vias() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let pre = pre_cu(&b, &wall_x(10.0, 2), &[]);
        let on = run_pt(&b, &pre, PT_ON);
        assert!(on.open.is_empty(), "{:?}", on.open);
        let v = gnd_vias(&on);
        assert_eq!(v.len(), 2, "{:?}", v);
        assert_ne!(v[0], v[1]);
        assert!(v.iter().any(|&p| dist_mm(p, mm(5.0, 6.0)) < 3.0) && v.iter().any(|&p| dist_mm(p, mm(15.0, 6.0)) < 3.0), "{:?}", v);
        assert_eq!(stat(&on, "planetgt_mode_nets"), Some("1"));
        assert_eq!(stat(&on, "planetgt_vias"), Some("2"));
        assert_eq!(stat(&on, "planetgt_groups_via"), Some("2"));
        assert_eq!(stat(&on, "planetgt_groups_open"), Some("0"));
        assert_eq!(stat(&on, "planetgt_vias_dead_final"), Some("0"));
        let off = run_pt(&b, &pre, PtCfg::default());
        assert_eq!(off.open.len(), 1, "{:?}", off.open);
        assert!(off.stats.iter().all(|(k, _)| !k.starts_with("planetgt_")), "{:?}", off.stats);
        // the via piece of a site carries the node on every routing layer of its span (P3)
        let mut chk = checker(&b, &pre);
        let mut s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        assert!(s3.route_net(&mut chk, g, false, 1.0));
        assert_eq!(s3.rts[g].pt_vias.len(), 2);
        for pc in &s3.rts[g].pieces {
            if let Piece::Via { p, nodes, .. } = pc {
                assert_eq!(nodes.len(), 2);
                assert!(nodes.iter().all(|&n| s3.lat.node_pos(n) == *p));
            }
        }
    }

    /// (e): without a plane the switch changes nothing; off, no planetgt_ STAT.
    #[test]
    fn planetgt_off_and_planeless_unchanged() {
        let b = wall_board("N1 0 -1 Z", &[R1, R2]);
        let pre = ring(&b, POCKET, true);
        let (on, off) = (run_pt(&b, &pre, PT_ON), run_pt(&b, &pre, PtCfg::default()));
        assert_eq!((&on.tracks, &on.vias, &on.open), (&off.tracks, &off.vias, &off.open));
        assert_eq!(stat(&on, "planetgt_nets"), Some("0"));
        assert!(off.stats.iter().all(|(k, _)| !k.starts_with("planetgt_")));
        let mut chk = checker(&b, &pre);
        let r0 = run_xz(&mut chk, &StageOpts { threads: 1, time_limit_s: 10.0, pre: None }, false, None, false);
        assert_eq!((&r0.tracks, &r0.vias, &r0.open), (&off.tracks, &off.vias, &off.open));
    }

    /// (b): no site where a fixed foreign via cuts the plane, none in an island without an anchor (P(n) is the body of the
    /// through-hole anchor); the ball still gets sites in the main body.
    #[test]
    fn planetgt_no_site_in_cut_or_island() {
        let fill = fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5), rect(3.0, 3.0, 8.0, 9.0)]) + &fill_txt(0, 1, &[rect(4.2, 5.2, 5.8, 6.8)]);
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.5, true)], &[], &(zone_txt(0, 1, "1", 0.2) + &fill));
        let chk = checker(&b, &pre_cu(&b, &[], &[(2, 2.2, 6.0)]));
        let s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        let pn = &s3.pt.nets[g];
        assert!(pn.mode && !pn.noanchor);
        assert_eq!(s3.pt.cell_at(&s3.lat, 1, 1, mm(5.0, 6.0)).map(|c| (c.0, c.3)), Some((true, false)), "the island is not P(n)");
        assert_eq!(s3.pt.cell_at(&s3.lat, 1, 1, mm(2.2, 6.0)).map(|c| c.2), Some(false), "the foreign via knocks the plane out");
        let ball = gi_of(&s3, g, 0);
        assert!(!pn.gsites[ball].is_empty());
        for &si in &pn.gsites[ball] {
            let s = &pn.sites[si as usize];
            let p = (s.p.x as f64 / 1e6, s.p.y as f64 / 1e6);
            assert!(!(p.0 > 4.0 && p.0 < 6.0 && p.1 > 5.0 && p.1 < 7.0), "site in the island {:?}", p);
            assert!(dist_mm(s.p, mm(2.2, 6.0)) >= 0.3 + 0.2 + 0.124, "site in the via's cut {:?}", p);
            let c = s3.pt.cell_at(&s3.lat, 1, 1, s.p).unwrap();
            assert!(c.1 && c.3, "{:?} {:?}", p, c);
        }
    }

    /// (c): a through-hole pad in the fill is an anchor; its group is on the plane and gets no via near it.
    #[test]
    fn planetgt_th_anchor_joined() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.5, true)], &[], &gnd_plane());
        let pre = pre_cu(&b, &wall_x(10.0, 2), &[]);
        let r = run_pt(&b, &pre, PT_ON);
        assert!(r.open.is_empty(), "{:?}", r.open);
        let v = gnd_vias(&r);
        assert_eq!(v.len(), 1, "{:?}", v);
        assert!(v[0].x < nm(10.0));
        assert_eq!(stat(&r, "planetgt_groups_joined"), Some("1"));
    }

    /// (d): strict mode leaves out a site whose via conflicts with routed copper; negotiation prices it.
    #[test]
    fn planetgt_strict_drops_conflicting_site() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false), (2, 3, 1.5, 2.0, 0.3, false), (3, 3, 1.5, 10.0, 0.3, false)], &[], &gnd_plane());
        let mut chk = checker(&b, &Routes::new(b.hash, "pre"));
        let mut s3 = s3_pt(&chk, PT_ON);
        let (g, s1) = (ni_of(&s3, 1), ni_of(&s3, 3));
        let ng = s3.nets[g].groups.len();
        let si = s3.pt.nets[g].gsites[gi_of(&s3, g, 0)][0] as usize;
        let p = s3.pt.nets[g].sites[si].p;
        s3.commit_piece(&mut chk, s1, Piece::Seg { layer: 0, a: Pt::new(p.x - 1_000_000, p.y), b: Pt::new(p.x + 1_000_000, p.y), prof: 0, nodes: Vec::new() });
        let nsites = s3.pt.nets[g].sites.len();
        for strict in [false, true] {
            let (mut buf, mut tmp, mut cnt) = (Vec::new(), Vec::new(), [0u64; 8]);
            let mut cache = vec![None; ng];
            let mut sc = vec![None; nsites];
            let (mut src, mut tgt, mut hb) = (Vec::new(), Vec::new(), Vec::new());
            s3.pt_endpoints(&mut buf, &mut tmp, &mut cnt, &chk, g, &vec![false; ng], &vec![true; ng], strict, 2.0, &mut cache, &mut sc, &[], &vec![false; nsites], 1.5, &mut src, &mut tgt, &mut hb, Uc(None));
            let mine: Vec<&Endpoint> = src.iter().filter(|e| e.tag == pt::PLANE_BIT | si as u32).collect();
            if strict {
                assert!(mine.is_empty());
                assert!(src.iter().any(|e| e.tag & pt::PLANE_BIT != 0), "other sites stay");
            } else {
                assert!(!mine.is_empty() && mine.iter().all(|e| e.cost >= 2.0), "{:?}", mine);
            }
        }
    }

    /// (f), (g): two groups 0.6 mm apart, each joining the plane by its own site (PT_SHARE 5 mm): no two of the net's vias
    /// within hole-to-hole, none at one point; the own-via filter itself.
    #[test]
    fn planetgt_sites_respect_hole_to_hole() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.12, false), (1, 1, 5.6, 6.0, 0.12, false)], &[], &gnd_plane());
        let pre = Routes::new(b.hash, "pre");
        let r = run_pt(&b, &pre, PtCfg { share_nm: 5_000_000, ..PT_ON });
        assert!(r.open.is_empty(), "{:?}", r.open);
        let v = gnd_vias(&r);
        assert!(!v.is_empty());
        for i in 0..v.len() {
            for j in i + 1..v.len() {
                assert!(dist_mm(v[i], v[j]) >= 0.55 - 1e-9, "{:?} {:?}", v[i], v[j]);
            }
        }
        let chk = checker(&b, &pre);
        let q = mm(5.0, 7.0);
        let own = [(q, 0 as SpanId, 150_000i64, 250_000i64)];
        assert!(pt::pt_h2h(&chk, 1, 0, mm(5.4, 7.0), &own));
        assert!(!pt::pt_h2h(&chk, 1, 0, mm(5.6, 7.0), &own));
    }

    /// (h): a group walled in on both signal layers over a hole in the plane reaches nothing: the net is open with reason
    /// not `no-access`, one open connection, the other groups on the plane.
    #[test]
    fn planetgt_unreachable_group_open() {
        let fill = fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5), rect(8.6, 1.6, 11.4, 4.4)]);
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false), (2, 1, 10.0, 3.0, 0.3, false)], &[], &(zone_txt(0, 1, "1", 0.2) + &fill));
        let pre = pre_cu(&b, &ring_w(10.0, 3.0, 0.8, &[0, 2]), &[]);
        let r = run_pt(&b, &pre, PT_ON);
        assert_eq!(r.open.len(), 1, "{:?}", r.open);
        assert_ne!(r.open[0].1, "no-access");
        assert_eq!(stat(&r, "open_connections"), Some("1"));
        assert_eq!(stat(&r, "planetgt_groups_open"), Some("1"));
        assert!(gnd_vias(&r).len() >= 2);
        // the walled group's searches fail inside the plane-mode plans (STAT planetgt_fail_searches, H-int)
        assert_ne!(stat(&r, "planetgt_fail_searches"), Some("0"));
        assert_ne!(stat(&r, "planetgt_fail_pops"), Some("0"));
    }

    /// (i), P1: with no live site and no group on the plane, a strict plan joins the balls by track as a forest and is not
    /// complete (reason strict-fail, never no-access); negotiation: blocked.
    #[test]
    fn planetgt_never_complete_off_plane() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 8.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let chk = checker(&b, &Routes::new(b.hash, "pre"));
        let mut s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        assert!(s3.pt_mode(g));
        let n = s3.pt.nets[g].live.len();
        s3.pt.nets[g].live = vec![false; n];
        for (strict, why) in [(true, "strict-fail"), (false, "blocked")] {
            let mut w = s3.w0.take().unwrap();
            let plan = s3.plan_net(&mut w, &chk, g, strict, 1.0);
            s3.w0 = Some(w);
            assert_eq!((plan.complete, plan.reason), (false, why));
            assert!(!plan.pieces.is_empty() && plan.pt_vias.is_empty());
            assert_eq!(s3.open_conn_geo(g, &plan), 0);
        }
    }

    /// (j), P6: a zone with clearance 0 is cut around a foreign via by the via's clearance (0.2 mm).
    #[test]
    fn planetgt_cut_uses_item_clearance() {
        let plane = zone_txt(0, 1, "1", 0.0) + &fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5)]);
        let b = plane_board(false, &[(0, 1, 3.0, 3.0, 0.3, false), (1, 1, 17.0, 9.0, 0.3, false)], &[], &plane);
        let chk = checker(&b, &pre_cu(&b, &[], &[(2, 10.0, 6.0)]));
        let s3 = s3_pt(&chk, PT_ON);
        let c = |x: f64| s3.pt.cell_at(&s3.lat, 1, 1, mm(x, 6.0)).unwrap();
        assert!(!c(10.4).2, "inside land + via clearance");
        assert!(c(10.6).2 && !c(10.6).1, "live, not core");
        assert!(c(10.8).1);
    }

    /// (k), P7: bodies on two layers with no common anchor are not one plane (P(n) = the largest); a fixed via of the net
    /// through both joins them.
    #[test]
    fn planetgt_two_layers_join_only_by_anchor() {
        let planes = zone_txt(0, 1, "1,2", 0.2) + &fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5)]) + &fill_txt(0, 2, &[rect(0.5, 0.5, 9.5, 11.5)]);
        let b = plane_board(true, &[(0, 1, 3.0, 3.0, 0.3, false), (1, 1, 17.0, 9.0, 0.3, false)], &[], &planes);
        for (vias, joined) in [(vec![], false), (vec![(1u32, 5.0, 6.0)], true)] {
            let chk = checker(&b, &pre_cu(&b, &[], &vias));
            let s3 = s3_pt(&chk, PT_ON);
            assert_eq!(s3.pt.cell_at(&s3.lat, 1, 1, mm(7.0, 8.0)).map(|c| c.3), Some(true));
            assert_eq!(s3.pt.cell_at(&s3.lat, 1, 2, mm(7.0, 8.0)).map(|c| c.3), Some(joined), "vias {:?}", vias);
            assert_eq!(s3.pt.nets[ni_of(&s3, 1)].noanchor, !joined);
        }
    }

    /// (l), P8: a through-hole pad in a thermal gap is an anchor through an avail spoke's test point, not without one.
    #[test]
    fn planetgt_thermal_spoke_anchor() {
        let fill = zone_txt(0, 1, "1", 0.2) + &fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5), rect(14.25, 5.25, 15.75, 6.75)]);
        let th = |avail: u8| {
            let mut s = String::from("THERMAL 1 0 1 250000 250000 2 4");
            for (dx, dy) in [(1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)] {
                s += &format!(" {} {} {} {} {} {} {}", nm(15.0), nm(6.0), nm(15.0 + 0.625 * dx), nm(6.0 + 0.625 * dy), nm(15.0 + 0.9 * dx), nm(6.0 + 0.9 * dy), avail);
            }
            s + "\n"
        };
        for (extra, joined) in [(String::new(), false), (th(1), true), (th(0), false)] {
            let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.5, true)], &[], &(fill.clone() + &extra));
            let chk = checker(&b, &Routes::new(b.hash, "pre"));
            let s3 = s3_pt(&chk, PT_ON);
            let g = ni_of(&s3, 1);
            assert_eq!(s3.pt.nets[g].joined0[gi_of(&s3, g, 1)], joined, "{}", extra);
        }
    }

    /// (m), P9: a served ball (fixed stub + via of the net) whose via is in the body starts on the plane and gets no
    /// copper; with its via in a hole of the fill it is an ordinary group and gets a site via.
    #[test]
    fn planetgt_served_ball() {
        let pads = [(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)];
        let mut tracks = wall_x(10.0, 2);
        tracks.push((1, 0, (5.0, 6.0), (5.0, 7.4)));
        for (hole, joined) in [(false, true), (true, false)] {
            let mut rings = vec![rect(0.5, 0.5, 19.5, 11.5)];
            if hole {
                rings.push(rect(4.2, 6.6, 5.8, 8.2));
            }
            let b = plane_board(false, &pads, &[], &(zone_txt(0, 1, "1", 0.2) + &fill_txt(0, 1, &rings)));
            let pre = pre_cu(&b, &tracks, &[(1, 5.0, 7.4)]);
            let r = run_pt(&b, &pre, PT_ON);
            assert!(r.open.is_empty(), "hole {} {:?}", hole, r.open);
            let new: Vec<Pt> = gnd_vias(&r).into_iter().filter(|&p| p != mm(5.0, 7.4)).collect();
            let near_a = new.iter().filter(|&&p| p.x < nm(10.0)).count();
            assert_eq!(near_a, if joined { 0 } else { 1 }, "hole {} {:?}", hole, new);
            assert_eq!(stat(&r, "planetgt_served"), Some(if joined { "1,1" } else { "1,0" }));
            assert_eq!(stat(&r, "planetgt_fixed_vias_off_body"), Some(if joined { "0" } else { "1" }));
            if joined {
                assert!(r.tracks.iter().filter(|t| t.net == 1).all(|t| t.a.x > nm(10.0) || (t.a, t.b) == (mm(5.0, 6.0), mm(5.0, 7.4))));
            }
        }
    }

    /// (n), P10, P11: foreign copper committed after the set-up that cuts a site via off its plane: the verify marks the
    /// via dead and the net open (strict-fail), one open connection by the plane-aware count.
    #[test]
    fn planetgt_verify_marks_cut_via() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let mut chk = checker(&b, &pre_cu(&b, &wall_x(10.0, 2), &[]));
        let mut s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        assert!(s3.route_net(&mut chk, g, false, 1.0));
        assert_eq!(s3.pt_verify(&mut chk, false), [0, 0, 0, 0]);
        assert!(s3.rts[g].complete);
        let (p, _) = s3.rts[g].pt_vias[0];
        let (x, y) = (p.x as f64 / 1e6, p.y as f64 / 1e6);
        for (_, l, a, bq) in ring_w(x, y, 1.0, &[1]) {
            chk.add_segment(0, l, mm(a.0, a.1), mm(bq.0, bq.1), 2, "-");
        }
        let a = s3.pt_verify(&mut chk, false);
        assert_eq!((a[0], a[1]), (1, 1));
        assert_eq!(s3.pt_dead(), 1);
        assert_eq!((s3.rts[g].complete, s3.rts[g].reason), (false, "strict-fail"));
        assert_eq!(s3.open_connections(g), 1);
    }

    /// (o), P5, P17: with vias off for the attempt (planar) the sites are still offered; the via pass skips the net.
    #[test]
    fn planetgt_planar_and_via_pass() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let mut chk = checker(&b, &pre_cu(&b, &wall_x(10.0, 2), &[]));
        let mut s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        for n in s3.nets.iter_mut() {
            n.vias = false;
        }
        assert!(s3.route_net(&mut chk, g, false, 1.0));
        assert_eq!(s3.rts[g].pt_vias.len(), 2);
        for n in s3.nets.iter_mut() {
            n.vias = n.vias_ok;
        }
        let before = s3.rts[g].pieces.len();
        assert_eq!(s3.via_pass(&mut chk), 0);
        assert_eq!((s3.rts[g].pieces.len(), s3.rts[g].pt_vias.len()), (before, 2));
    }

    /// P12: no lattice position may hold a via (a no-via keepout with one hole at a dogbone centre, off the lattice): the
    /// ball joins the plane through that centre; its neighbour joins the ball by track.
    #[test]
    fn planetgt_offlattice_dogbone() {
        let q = (4.75, 5.75);
        let ko = format!("KEEPOUT 0 V * {}\n", poly_txt(&[rect(0.5, 0.5, 19.5, 11.5), rect(q.0 - 0.32, q.1 - 0.32, q.0 + 0.32, q.1 + 0.32)]));
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.15, false), (0, 1, 5.5, 6.0, 0.15, false)], &[0], &(gnd_plane() + &ko));
        let pre = Routes::new(b.hash, "pre");
        let chk = checker(&b, &pre);
        let s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        assert!(!s3.lat.on_lattice(mm(q.0, q.1)));
        let pn = &s3.pt.nets[g];
        assert!(pn.sites.iter().all(|s| s.off && s.p == mm(q.0, q.1)), "{:?}", pn.sites.iter().map(|s| s.p).collect::<Vec<_>>());
        assert!(!pn.sites.is_empty());
        let r = run_pt(&b, &pre, PT_ON);
        assert!(r.open.is_empty(), "{:?}", r.open);
        assert_eq!(gnd_vias(&r), vec![mm(q.0, q.1)]);
        assert_eq!(stat(&r, "planetgt_groups_offlattice_only"), Some("1"));
    }

    /// P15: a via that would cut another plane's neck (VCC on In2: two areas joined by a 0.8 mm strip) is no site.
    #[test]
    fn planetgt_neck_filter() {
        let neck = vec![(0.5, 0.5), (9.0, 0.5), (9.0, 5.6), (11.0, 5.6), (11.0, 0.5), (19.5, 0.5), (19.5, 11.5), (11.0, 11.5), (11.0, 6.4), (9.0, 6.4), (9.0, 11.5), (0.5, 11.5)];
        let planes = gnd_plane() + &zone_txt(1, 4, "2", 0.2) + &fill_txt(1, 2, &[neck]);
        let b = plane_board(true, &[(0, 1, 10.0, 6.0, 0.3, false), (1, 1, 3.0, 3.0, 0.3, false)], &[], &planes);
        let chk = checker(&b, &Routes::new(b.hash, "pre"));
        let s3 = s3_pt(&chk, PT_ON);
        let all = b.spans[0].layers();
        assert!(!s3.pt_neck_ok(1, mm(10.0, 6.0), all, 600_000, 200_000, 300_000, 250_000));
        assert!(s3.pt_neck_ok(1, mm(5.0, 6.0), all, 600_000, 200_000, 300_000, 250_000));
        assert!(s3.pt_neck_ok(1, mm(10.0, 9.5), all, 600_000, 200_000, 300_000, 250_000));
        assert!(s3.pt_neck_ok(4, mm(10.0, 6.0), all, 600_000, 200_000, 300_000, 250_000), "its own plane");
        assert!(s3.pt.st.neck > 0);
        let g = ni_of(&s3, 1);
        let pn = &s3.pt.nets[g];
        for &si in &pn.gsites[gi_of(&s3, g, 0)] {
            let p = pn.sites[si as usize].p;
            assert!(!((p.y - nm(6.0)).abs() < 250_000 && p.x > nm(9.2) && p.x < nm(10.8)), "site on the neck {:?}", p);
        }
    }

    // ---- PCBR_FILL_HOLEKO (design\H_FILL_CALIBRATION.md §3.1, §4): set on the checker (set_holeko), never through the
    // environment.

    /// H15's case: GND's plane on In1.Cu (zone clearance and min width 127 um: rho 62.5 um; pitch 200 um), a wall of
    /// fixed vias of net W across it at x = 12 mm, 0.8 mm apart (y = 0.4 + 0.8 k), padstack dia / drill with clearance
    /// `clr` and hole clearance `hclr` (VIARULE), RULE hole_clearance 250 um, `vflash` = the wall vias' copper layers
    /// (None: all). GND: a through-hole pad at (3, 6) mm (an anchor of the left side) and an SMD pad at (17, 6) mm served
    /// by a fixed GND via at (17, 7) mm.
    fn holeko_board(dia: i64, drill: i64, clr: i64, hclr: i64, vflash: Option<u64>) -> (Board, Routes) {
        let mut s = format!(
            "PCBR 1\nBOARD holeko\nSOURCE hand-written\nRULE min_clearance 127000\nRULE min_track_width 127000\n\
             RULE hole_clearance 250000\nRULE hole_to_hole 250000\nRULE copper_edge_clearance 300000\nRULE mask_to_copper 0\n\
             RULE via_mask_margin -1\nRULE eps 0\nLAYER 0 0 F.Cu signal S\nLAYER 1 1 In1.Cu power P\nLAYER 2 31 B.Cu signal S\n\
             SPAN 0 0 2 through\nCLASS 0 Default\nPROFILE 0 0 200000 200000\nTRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1\n\
             VIARULE 0 0 0 {} {} {} {} 250000 300000\nREGION 0 I * board\nNET 0 % 0 0 X\nNET 1 GND 0 -1 Z\nNET 2 W 0 -1 S\n\
             FP 0 U0 {} {} 0 F 0\nFP 1 U1 {} {} 0 F 0\nPAD 0 0 1 1 {} {} pth *\nPAD 1 1 1 1 {} {} smd 0\n",
            dia, drill, clr, hclr, nm(3.0), nm(6.0), nm(17.0), nm(6.0), nm(3.0), nm(6.0), nm(17.0), nm(6.0)
        );
        for l in 0..3 {
            s += &format!("CU P 0 {} 1 200000 250000 C {} {} 500000\n", l, nm(3.0), nm(6.0));
        }
        s += &format!("MASK 0 0 C {} {} 550000\nHOLE 0 0 1 1 0 2 250000 250000 C {} {} 250000\n", nm(3.0), nm(6.0), nm(3.0), nm(6.0));
        s += &format!("CU P 1 0 1 200000 250000 C {} {} 300000\nMASK 1 0 C {} {} 350000\n", nm(17.0), nm(6.0), nm(17.0), nm(6.0));
        s += "ZONE 0 1 1 0 127000 127000 solid 250000 250000 2\n";
        s += &format!("ZPOLY 0 {}\n", poly_txt(&[rect(0.0, 0.0, 20.0, 12.0)]));
        s += &fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5)]);
        s += "OUTLINE 1 4 0 0 20000000 0 20000000 12000000 0 12000000\nEDGE 0 K 0 0 20000000 0 50000\n\
              EDGE 1 K 20000000 0 20000000 12000000 50000\nEDGE 2 K 20000000 12000000 0 12000000 50000\n\
              EDGE 3 K 0 12000000 0 0 50000\nEND\n";
        let b = Board::parse(&s).unwrap();
        let mut r = Routes::new(b.hash, "pre");
        for k in 0..15 {
            r.vias.push(Via { net: 2, span: 0, p: mm(12.0, 0.4 + 0.8 * k as f64), dia, drill, flags: "-".into() });
        }
        if let Some(m) = vflash {
            r.vflash = (0..r.vias.len()).map(|i| (i, m)).collect();
        }
        r.vias.push(Via { net: 1, span: 0, p: mm(17.0, 7.0), dia, drill, flags: "-".into() });
        r.tracks.push(Track { net: 1, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a: mm(17.0, 6.0), b: mm(17.0, 7.0) });
        (b, r)
    }

    /// S3 set up (PLANETGT on) on `pre` with PCBR_FILL_HOLEKO value `hk`.
    fn s3_hk(b: &Board, pre: &Routes, hk: u8) -> (Checker, S3) {
        let mut chk = checker(b, pre);
        chk.set_holeko(hk);
        let s3 = s3_pt(&chk, PT_ON);
        (chk, s3)
    }

    /// The brief's neck: two other-net 400/200 um vias 0.8 mm apart, hole clearance 250 um (H15: land knockout 327 um,
    /// hole knockout 350 um). Off, the cell between them (400 um from both) is core (threshold 327 + 62.5 = 389.5 um) and
    /// the plane is one body; with 1 and 2 (412.5 / 418.5 um) it is not, the wall splits the plane, the right side leaves
    /// P(n) (the through-hole anchor's body), and the set-up read-out counts the served SMD group off the plane, its via
    /// anchor lost and the 15 wall vias grown. Live (the knockout itself, 327 / 350 / 356 um) stays in all three.
    #[test]
    fn holeko_neck_closed_by_hole() {
        let (b, pre) = holeko_board(400_000, 200_000, 127_000, 127_000, None);
        for hk in 0..3u8 {
            let (_, s3) = s3_hk(&b, &pre, hk);
            let c = s3.pt.cell_at(&s3.lat, 1, 1, mm(12.0, 6.4)).unwrap();
            assert_eq!((c.0, c.1, c.2), (true, hk == 0, true), "the neck cell, hk {}", hk);
            assert_eq!(s3.pt.cell_at(&s3.lat, 1, 1, mm(5.0, 6.0)).map(|c| c.3), Some(true), "hk {}", hk);
            assert_eq!(s3.pt.cell_at(&s3.lat, 1, 1, mm(15.0, 6.0)).map(|c| c.3), Some(hk == 0), "the far side, hk {}", hk);
            let g = ni_of(&s3, 1);
            assert_eq!(s3.pt.nets[g].joined0[gi_of(&s3, g, 1)], hk == 0, "the served group, hk {}", hk);
            match (&s3.pt.hkd, hk) {
                (None, 0) => {}
                (Some(d), 1 | 2) => {
                    assert_eq!((d.vias_grown, d.rasters_grown), (15, 1), "hk {}", hk);
                    assert_eq!((d.groups_unjoined, d.groups_joined, d.anchors_lost, d.anchors_gained), (1, 0, 1, 0), "hk {}", hk);
                    assert!(d.cells_lost > 0 && d.cells_new == 0, "{:?}", d);
                    assert_eq!(d.off[1], 2, "both groups on the plane off");
                    assert_eq!(d.nets.len(), 1);
                    assert_eq!((d.nets[0].1, d.nets[0].2), (1, 1));
                }
                (d, _) => panic!("hk {} read-out {:?}", hk, d),
            }
        }
        // the fill model's radius of the same via (the site filters' via_ko): land 327, hole 350, + 6 um
        assert_eq!([0u8, 1, 2].map(|hk| pt::via_ko(hk, 200_000, 127_000, 100_000, 127_000, 250_000, 127_000)), [327_000, 350_000, 356_000]);
        assert_eq!([0u8, 1, 2].map(|hk| pt::via_ko(hk, 300_000, 200_000, 150_000, 250_000, 250_000, 200_000)), [500_000, 500_000, 506_000]);
    }

    /// A via with no land on the plane layer (VFLASH: F.Cu and B.Cu only) is cut by its hole whatever the switch: 350 um,
    /// so the neck is closed off and with 1, and the cut and bodies are the same bits; with 2 its cut grows by 6 um.
    #[test]
    fn holeko_no_land_via_unchanged() {
        let (b, pre) = holeko_board(400_000, 200_000, 127_000, 127_000, Some(0b101));
        let (_, s0) = s3_hk(&b, &pre, 0);
        let (_, s1) = s3_hk(&b, &pre, 1);
        assert_eq!(s0.pt.cell_at(&s0.lat, 1, 1, mm(12.0, 6.4)).map(|c| c.1), Some(false));
        assert_eq!(s0.pt.raster_bits(), s1.pt.raster_bits());
        let d = s1.pt.hkd.as_ref().unwrap();
        assert_eq!((d.vias_grown, d.groups_unjoined, d.anchors_lost, d.sites_lost, d.cells_lost, d.cells_new), (0, 0, 0, 0, 0, 0), "{:?}", d);
        assert!(d.nets.is_empty());
    }

    /// Where the land term dominates (H07 / H37's kind; here 600/300 um vias, clearance 200, hole clearance 250 um: land
    /// 500 um > hole 400 um) value 1 cuts the same bits: the set-up's rasters, groups, sites and work clock, and a whole
    /// S3 run (copper, open list, every STAT but the holeko_ read-out and the wall-clock seconds) are the switch-off
    /// ones. Value 2 does change them (its 6 um margin).
    #[test]
    fn holeko_land_dominates_identical() {
        let (b, pre) = holeko_board(600_000, 300_000, 200_000, 250_000, None);
        let (_, s0) = s3_hk(&b, &pre, 0);
        let (_, s1) = s3_hk(&b, &pre, 1);
        assert_eq!(s0.pt.raster_bits(), s1.pt.raster_bits());
        let g = ni_of(&s0, 1);
        let (p0, p1) = (&s0.pt.nets[g], &s1.pt.nets[g]);
        assert_eq!((&p0.joined0, &p0.gsites, p0.mode), (&p1.joined0, &p1.gsites, p1.mode));
        assert_eq!(p0.sites.iter().map(|s| (s.p, s.span)).collect::<Vec<_>>(), p1.sites.iter().map(|s| (s.p, s.span)).collect::<Vec<_>>());
        assert_eq!(s0.vt, s1.vt, "the read-out's own set-up is off the work clock");
        let d = s1.pt.hkd.as_ref().unwrap();
        assert_eq!((d.vias_grown, d.groups_unjoined, d.groups_joined, d.anchors_lost, d.sites_lost, d.sites_new, d.cells_lost, d.cells_new), (0, 0, 0, 0, 0, 0, 0, 0), "{:?}", d);
        // whole runs: the plane board's two balls across a track wall (the PLANETGT sites' own 600/300 um vias too)
        let b2 = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let pre2 = pre_cu(&b2, &wall_x(10.0, 2), &[(2, 12.0, 3.0)]);
        let run = |hk: u8| {
            let mut chk = checker(&b2, &pre2);
            chk.set_holeko(hk);
            run_xzp(&mut chk, &StageOpts { threads: 1, time_limit_s: 10.0, pre: None }, false, None, false, PT_ON)
        };
        let keep = |r: &Routes| r.stats.iter().filter(|(k, _)| !k.starts_with("holeko") && !k.contains("seconds")).cloned().collect::<Vec<_>>();
        let (r0, r1, r2) = (run(0), run(1), run(2));
        assert_eq!((&r0.tracks, &r0.vias, &r0.open), (&r1.tracks, &r1.vias, &r1.open));
        assert_eq!(keep(&r0), keep(&r1));
        assert!(r0.stats.iter().all(|(k, _)| !k.starts_with("holeko")));
        assert_eq!(stat(&r1, "holeko"), Some("1"));
        assert_eq!(stat(&r1, "holeko_groups_unjoined"), Some("0"));
        assert_eq!(stat(&r1, "holeko_reach_pairs"), Some("0"));
        assert_eq!(stat(&r2, "holeko"), Some("2"));
        let (_, s2) = s3_hk(&b, &pre, 2);
        assert_ne!(s0.pt.raster_bits(), s2.pt.raster_bits());
    }

    /// P14: PCBR_S3_PT_FIRST on puts the plane-mode net first whatever its half-perimeter; off, the old key exactly. Both
    /// orders route the board.
    #[test]
    fn planetgt_pt_first_order() {
        let pads = [(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false), (2, 3, 2.0, 2.0, 0.3, false), (3, 3, 4.0, 2.0, 0.3, false)];
        let b = plane_board(false, &pads, &[], &gnd_plane());
        let pre = pre_cu(&b, &wall_x(10.0, 2), &[]);
        for first in [true, false] {
            let cfg = PtCfg { first, ..PT_ON };
            let chk = checker(&b, &pre);
            let s3 = s3_pt(&chk, cfg);
            let (g, s1) = (ni_of(&s3, 1), ni_of(&s3, 3));
            assert!(s3.nets[g].hp > s3.nets[s1].hp && !s3.nets[g].plane);
            assert_eq!(s3.order_key(g) < s3.order_key(s1), first);
            if !first {
                for ni in [g, s1] {
                    assert_eq!(s3.order_key(ni), (!s3.nets[ni].plane, s3.nets[ni].hp, ni));
                }
            }
            let r = run_pt(&b, &pre, cfg);
            assert!(r.open.is_empty(), "first {} {:?}", first, r.open);
        }
    }

    /// The three environment values (from_env reads them through parse).
    #[test]
    fn planetgt_cfg_parse() {
        assert_eq!(PtCfg::parse(None, None, None), PtCfg::default());
        assert!(!PtCfg::default().on && PtCfg::default().first && PtCfg::default().share_nm == 300_000);
        for v in ["0", "", "true", "yes", "2"] {
            assert!(!PtCfg::parse(Some(v), None, None).on, "{}", v);
        }
        assert!(PtCfg::parse(Some("1"), None, None).on && PtCfg::parse(Some(" 1 "), None, None).on);
        assert!(!PtCfg::parse(Some("1"), Some("0"), None).first && PtCfg::parse(Some("1"), Some("1"), None).first && PtCfg::parse(Some("1"), Some(""), None).first);
        assert_eq!(PtCfg::parse(Some("1"), None, Some("1500")).share_nm, 1_500_000);
        assert_eq!(PtCfg::parse(Some("1"), None, Some("0")).share_nm, 0);
        for v in ["-5", "x", "1.5"] {
            assert_eq!(PtCfg::parse(Some("1"), None, Some(v)).share_nm, 300_000, "{}", v);
        }
    }

    /// PLANETGT STATs (the ladder's read-out 11-21: a value read as two lines): every planetgt_ STAT is one token on one
    /// line of the routes text; the set-up's work-clock charge and its wall time have their own keys.
    #[test]
    fn planetgt_stats_one_line() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let on = run_pt(&b, &pre_cu(&b, &wall_x(10.0, 2), &[]), PT_ON);
        let pts: Vec<&(String, String)> = on.stats.iter().filter(|(k, _)| k.starts_with("planetgt_")).collect();
        assert!(pts.len() > 20, "{:?}", pts);
        assert!(pts.iter().all(|(_, v)| !v.is_empty() && !v.chars().any(|c| c.is_whitespace() || c.is_control())), "{:?}", pts);
        let text = on.to_text();
        assert!(text.lines().all(|l| l.split(' ').next().map_or(false, |t| !t.is_empty() && t.chars().all(|c| c.is_ascii_uppercase() || c == '-'))), "{}", text);
        assert_eq!(text.lines().filter(|l| l.starts_with("STAT planetgt_")).count(), pts.len());
        assert!(stat(&on, "planetgt_setup_work_s").is_some() && stat(&on, "planetgt_setup_seconds").is_some() && stat(&on, "planetgt_setup_s").is_none());
        // the plane-mode plans' failing searches: part of fail_searches / fail_pops
        let n = |k: &str| stat(&on, k).and_then(|v| v.parse::<u64>().ok()).unwrap();
        assert!(n("planetgt_fail_searches") <= n("fail_searches") && n("planetgt_fail_pops") <= n("fail_pops"));
        assert_eq!(pt::stat1_text("24\n21099"), "24_21099");
        assert_eq!(pt::stat1_text("a b\r\tc"), "a_b__c");
        assert_eq!(pt::stat1_text(""), "-");
    }

    // ---- PCBR_S3_ZPOCKET (design\H_ZPOCKET_SEED_FABLE.md, the director's ruling 11-21). The switch is passed to
    // run_xzp / set on S3, never through the environment.

    const ZP1: PtCfg = PtCfg { zpocket: 1, ..PT_ON };
    const ZP2: PtCfg = PtCfg { zpocket: 2, ..PT_ON };

    /// The pocket board: GND balls 0 (3, 6) and 1 (17, 6) in the open plane; balls 2, 3, 4 at (9, 6), (10, 6), (11, 6)
    /// over a hole of the plane (7.6-12.4 x 3.6-8.4: no site near them inside it). `single`: ball 5 at (5, 10) over a
    /// second hole (3.8-6.2 x 8.8-11.2). Every ball on its own footprint (one pin group each).
    fn zp_board(single: bool) -> Board {
        let mut pads = vec![(0, 1, 3.0, 6.0, 0.3, false), (1, 1, 17.0, 6.0, 0.3, false), (2, 1, 9.0, 6.0, 0.3, false), (3, 1, 10.0, 6.0, 0.3, false), (4, 1, 11.0, 6.0, 0.3, false)];
        let mut rings = vec![rect(0.5, 0.5, 19.5, 11.5), rect(7.6, 3.6, 12.4, 8.4)];
        if single {
            pads.push((5, 1, 5.0, 10.0, 0.3, false));
            rings.push(rect(3.8, 8.8, 6.2, 11.2));
        }
        plane_board(false, &pads, &[], &(zone_txt(0, 1, "1", 0.2) + &fill_txt(0, 1, &rings)))
    }

    /// The walls: a ring of net W (half side 2 mm) round balls 2-4 on `layers` (`gap`: without its right side), and with
    /// `single` a closed ring (half side 0.8 mm) round ball 5 on both signal layers.
    fn zp_pre(b: &Board, layers: &[u8], gap: bool, single: bool) -> Routes {
        let mut t: Vec<(u32, u8, (f64, f64), (f64, f64))> = ring_w(10.0, 6.0, 2.0, layers).into_iter().filter(|s| !(gap && s.2 .0 == 12.0 && s.3 .0 == 12.0)).collect();
        if single {
            t.extend(ring_w(5.0, 10.0, 0.8, &[0, 2]));
        }
        pre_cu(b, &t, &[])
    }

    /// (pockets of net 1 as (soft, pads of their groups), ascending)
    fn zp_pockets(s3: &S3) -> Vec<(bool, Vec<u32>)> {
        let g = ni_of(s3, 1);
        let mut v: Vec<(bool, Vec<u32>)> = s3.pt.zp.pockets.iter().filter(|p| p.ni == g).map(|p| (p.soft, p.groups.iter().map(|&gi| s3.nets[g].groups[gi].pads[0]).collect())).collect();
        v.sort();
        v
    }

    /// The value as from_env reads it: `1` / `2` trimmed, anything else off; the default and parse keep it off.
    #[test]
    fn zpocket_cfg_parse() {
        assert_eq!(PtCfg::zpocket_of(None), 0);
        assert_eq!((PtCfg::zpocket_of(Some("1")), PtCfg::zpocket_of(Some(" 2 "))), (1, 2));
        for v in ["0", "", "true", "3", "01", "1.0", "-1", "on"] {
            assert_eq!(PtCfg::zpocket_of(Some(v)), 0, "{}", v);
        }
        assert_eq!(PtCfg::default().zpocket, 0);
        assert_eq!(PtCfg::parse(Some("1"), None, None).zpocket, 0);
    }

    /// The closure (Fable §2) on a synthetic walled board: the three balls a ring closes on both signal layers over a
    /// plane hole are one true pocket and nothing else is; with a gap in the ring, or with the plane under them (sites
    /// inside), no pocket; with the ring on F.Cu only a via leaves it: no true pocket, one soft pocket of the three. The
    /// lone ball in its own closed ring is a true pocket of one group. Off: nothing labelled.
    #[test]
    fn zpocket_closure_labels() {
        let b = zp_board(false);
        let lab = |b: &Board, pre: &Routes, cfg: PtCfg| {
            let chk = checker(b, pre);
            let s3 = s3_pt(&chk, cfg);
            (zp_pockets(&s3), s3.pt.zp.probed, s3.pt.zp.capped)
        };
        let (p, probed, capped) = lab(&b, &zp_pre(&b, &[0, 2], false, false), ZP1);
        assert_eq!(p, vec![(false, vec![2, 3, 4])]);
        assert!(probed >= 1 && capped == 0, "{} {}", probed, capped);
        assert_eq!(lab(&b, &zp_pre(&b, &[0, 2], true, false), ZP1).0, vec![]);
        assert_eq!(lab(&b, &zp_pre(&b, &[0], false, false), ZP1).0, vec![(true, vec![2, 3, 4])]);
        let open = plane_board(false, &[(0, 1, 3.0, 6.0, 0.3, false), (1, 1, 17.0, 6.0, 0.3, false), (2, 1, 9.0, 6.0, 0.3, false), (3, 1, 10.0, 6.0, 0.3, false), (4, 1, 11.0, 6.0, 0.3, false)], &[], &gnd_plane());
        assert_eq!(lab(&open, &zp_pre(&open, &[0, 2], false, false), ZP1).0, vec![], "sites inside the ring");
        let b1 = zp_board(true);
        assert_eq!(lab(&b1, &zp_pre(&b1, &[0, 2], false, true), ZP1).0, vec![(false, vec![2, 3, 4]), (false, vec![5])]);
        // labels per group, the net's pocket list; the switch off labels nothing and runs no search
        let chk = checker(&b1, &zp_pre(&b1, &[0, 2], false, true));
        let s3 = s3_pt(&chk, ZP1);
        let g = ni_of(&s3, 1);
        let pn = &s3.pt.nets[g];
        assert_eq!(pn.zpk.len(), 2);
        for pad in 0..6u32 {
            let gi = gi_of(&s3, g, pad);
            assert_eq!(pn.zp[gi] != pt::NOZP, pad >= 2, "pad {}", pad);
        }
        let s0 = s3_pt(&chk, PT_ON);
        assert!(s0.pt.zp.pockets.is_empty() && s0.pt.zp.runs == 0 && s0.pt.zp.probed == 0);
        assert!(s0.pt.nets.iter().all(|pn| pn.zp.is_empty() && pn.zpk.is_empty()));
    }

    /// The seed rule: the fewest access candidates, ties to the lowest group index, never a connected group.
    #[test]
    fn zpocket_seed_rule() {
        let b = zp_board(false);
        let chk = checker(&b, &zp_pre(&b, &[0, 2], false, false));
        let mut s3 = s3_pt(&chk, ZP1);
        let g = ni_of(&s3, 1);
        let ng = s3.nets[g].groups.len();
        let pg = s3.pt.zp.pockets[0].groups.clone();
        let rule = |s3: &S3, conn: &[bool]| {
            let mut best: Option<usize> = None;
            for &x in &pg {
                if !conn[x] && best.map_or(true, |b0| s3.nets[g].groups[x].acc.len() < s3.nets[g].groups[b0].acc.len()) {
                    best = Some(x);
                }
            }
            best
        };
        let mut conn = vec![false; ng];
        assert_eq!(s3.zpocket_seeds(g, 0, &conn), rule(&s3, &conn));
        let first = s3.zpocket_seeds(g, 0, &conn).unwrap();
        conn[first] = true;
        let second = s3.zpocket_seeds(g, 0, &conn).unwrap();
        assert_ne!(first, second);
        assert_eq!(Some(second), rule(&s3, &conn));
        // one group with fewer access candidates wins whatever its index; equal counts go to the lowest index
        assert!(pg.iter().all(|&x| s3.nets[g].groups[x].acc.len() > 1));
        let last = *pg.last().unwrap();
        s3.nets[g].groups[last].acc.truncate(1);
        assert_eq!(s3.zpocket_seeds(g, 0, &vec![false; ng]), Some(last));
        for &x in &pg {
            s3.nets[g].groups[x].acc.truncate(1);
        }
        assert_eq!(s3.zpocket_seeds(g, 0, &vec![false; ng]), Some(pg[0]));
        conn = vec![true; ng];
        assert_eq!(s3.zpocket_seeds(g, 0, &conn), None);
    }

    /// Required (the director 11-21): a seeded net never reports complete and stays on the re-plan list (detail.rs
    /// negotiate_x: `!complete && reason != "no-access"`), in negotiation and in strict mode, also after pt_verify. The
    /// plan joins the three pocket balls to each other (one island) with no failed search; the switch-off plan of the
    /// same net fails searches before its forest seed.
    #[test]
    fn zpocket_seeded_net_never_complete() {
        let b = zp_board(false);
        let pre = zp_pre(&b, &[0, 2], false, false);
        for (strict, why) in [(false, "blocked"), (true, "strict-fail")] {
            let chk = checker(&b, &pre);
            let mut s3 = s3_pt(&chk, ZP1);
            let g = ni_of(&s3, 1);
            let mut w = s3.w0.take().unwrap();
            let f0 = w.st.pt_fail_searches;
            let plan = s3.plan_net(&mut w, &chk, g, strict, 1.0);
            let fails = w.st.pt_fail_searches - f0;
            s3.w0 = Some(w);
            assert_eq!((plan.complete, plan.reason), (false, why));
            assert_eq!(fails, 0, "no failed search with the seed");
            assert_eq!(s3.pt.zp.pockets[0].marks.load(Relaxed), 1);
            let c = s3.pt_comps(g, &plan, false);
            let np = plan.pieces.len();
            let roots: Vec<usize> = [2u32, 3, 4].iter().map(|&pad| c[np + gi_of(&s3, g, pad)]).collect();
            assert!(roots.iter().all(|&r0| r0 == roots[0]), "the pocket balls are one island {:?}", roots);
            assert_eq!(s3.open_conn_geo(g, &plan), 1, "the island is the one open connection");
            // the switch off: the same plan fails searches first
            let mut s0 = s3_pt(&chk, PT_ON);
            let mut w = s0.w0.take().unwrap();
            let p0 = s0.plan_net(&mut w, &chk, g, strict, 1.0);
            assert!(w.st.pt_fail_searches > 0 && !p0.complete);
            s0.w0 = Some(w);
        }
        let mut chk = checker(&b, &pre);
        let mut s3 = s3_pt(&chk, ZP1);
        let g = ni_of(&s3, 1);
        for strict in [false, true] {
            assert!(!s3.route_net(&mut chk, g, strict, 1.0));
            assert!(!s3.rts[g].complete && s3.rts[g].reason != "no-access", "{:?}", s3.rts[g].reason);
        }
        s3.pt_verify(&mut chk, true);
        assert!(!s3.rts[g].complete && s3.rts[g].reason != "no-access", "{:?}", s3.rts[g].reason);
        assert_eq!(s3.open_connections(g), 1);
        // a pocket one of whose groups is connected at the plan's start is not seeded
        let n0 = s3.pt.zp.pockets[0].marks.load(Relaxed);
        let gi = gi_of(&s3, g, 3);
        s3.pt.nets[g].joined[gi] = true;
        let mut w = s3.w0.take().unwrap();
        let _ = s3.plan_net(&mut w, &chk, g, false, 1.0);
        s3.w0 = Some(w);
        assert_eq!(s3.pt.zp.pockets[0].marks.load(Relaxed), n0);
        assert_eq!(s3.pt.zp.skip_conn.load(Relaxed), 1);
    }

    /// A whole run: the STATs (one token each, only with the switch), the pocket seeded and joined (2 joins, 3 groups),
    /// fewer failed plane-mode searches than the switch-off run, GND open in both; the lone ball's pocket of one group is
    /// seeded too and costs no failed search.
    #[test]
    fn zpocket_run_stats() {
        let b = zp_board(true);
        let pre = zp_pre(&b, &[0, 2], false, true);
        let on = run_pt(&b, &pre, ZP1);
        let off = run_pt(&b, &pre, PT_ON);
        let n = |r: &Routes, k: &str| stat(r, k).and_then(|v| v.parse::<u64>().ok()).unwrap_or_else(|| panic!("{} {:?}", k, stat(r, k)));
        assert_eq!(stat(&on, "zpocket_mode"), Some("1"));
        assert_eq!(stat(&on, "zpocket_pockets"), Some("2"));
        assert_eq!(stat(&on, "zpocket_groups"), Some("1:1,3:1"));
        assert_eq!(stat(&on, "zpocket_pocket_groups"), Some("4"));
        assert_eq!(stat(&on, "zpocket_seeded"), Some("2"));
        assert_eq!(stat(&on, "zpocket_joins"), Some("2"));
        assert_eq!(stat(&on, "zpocket_joined"), Some("3"));
        assert_eq!(stat(&on, "zpocket_soft_pockets"), Some("0"));
        assert_eq!(stat(&on, "zpocket_capped"), Some("0"));
        assert_eq!(stat(&on, "zpocket_fail_searches"), Some("0"));
        assert!(n(&on, "zpocket_probed") >= 2 && n(&on, "zpocket_probe_pops") > 0 && n(&on, "zpocket_seed_marks") >= 2);
        assert!(n(&on, "planetgt_fail_searches") < n(&off, "planetgt_fail_searches"), "{:?} {:?}", stat(&on, "planetgt_fail_searches"), stat(&off, "planetgt_fail_searches"));
        assert_eq!(on.open.len(), 1);
        assert_eq!(on.open[0].0, 1);
        assert_ne!(on.open[0].1, "no-access");
        assert_eq!(n(&on, "open_connections"), 2, "the island of three and the lone ball");
        let zs: Vec<&(String, String)> = on.stats.iter().filter(|(k, _)| k.starts_with("zpocket_")).collect();
        assert!(zs.len() > 30, "{:?}", zs);
        assert!(zs.iter().all(|(_, v)| !v.is_empty() && !v.chars().any(|c| c.is_whitespace() || c.is_control())), "{:?}", zs);
        assert!(stat(&on, "zpocket_top").unwrap().starts_with("t:GND:3:2:"), "{:?}", stat(&on, "zpocket_top"));
        assert!(off.stats.iter().all(|(k, _)| !k.starts_with("zpocket_")), "{:?}", off.stats);
    }

    /// Off identity in the router: with the switch off the run is PLANETGT's (copper and every STAT key); on with no
    /// pocket the copper is the off copper (only the clock may differ) and the only new keys are zpocket_ ones.
    #[test]
    fn zpocket_off_and_no_pocket_identity() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let pre = pre_cu(&b, &wall_x(10.0, 2), &[]);
        let off = run_pt(&b, &pre, PT_ON);
        let zero = run_pt(&b, &pre, PtCfg { zpocket: 0, ..PT_ON });
        assert_eq!((&off.tracks, &off.vias, &off.open), (&zero.tracks, &zero.vias, &zero.open));
        let keys = |r: &Routes| r.stats.iter().map(|(k, _)| k.clone()).filter(|k| !k.starts_with("zpocket_")).collect::<Vec<_>>();
        assert_eq!(keys(&off), keys(&zero));
        let on = run_pt(&b, &pre, ZP1);
        assert_eq!((&off.tracks, &off.vias, &off.open), (&on.tracks, &on.vias, &on.open));
        assert_eq!(keys(&off), keys(&on));
        assert_eq!(stat(&on, "zpocket_pockets"), Some("0"));
        // ZPOCKET without PLANETGT: nothing runs, no STAT
        let mut chk = checker(&b, &pre);
        let r = run_xzp(&mut chk, &StageOpts { threads: 1, time_limit_s: 10.0, pre: None }, false, None, false, PtCfg { zpocket: 1, ..PtCfg::default() });
        let mut chk = checker(&b, &pre);
        let r0 = run_xzp(&mut chk, &StageOpts { threads: 1, time_limit_s: 10.0, pre: None }, false, None, false, PtCfg::default());
        assert_eq!((&r.tracks, &r.vias, &r.open), (&r0.tracks, &r0.vias, &r0.open));
        assert!(r.stats.iter().all(|(k, _)| !k.starts_with("zpocket_") && !k.starts_with("planetgt_")));
    }

    /// Soft pockets (the ring on F.Cu only: a via leaves it): counted under =1, never seeded there; under =2 seeded only
    /// when the plan cannot complete anyway (review 丙-1, decided per plan): it seeded a true pocket (the lone ball), or a
    /// group of the net not connected has no access. The lone ball's pocket skipped because its group is connected at
    /// the plan's start: no soft seed either. Ball 0 without access but joined at the set-up (fix review 乙-1): no soft
    /// seed, and the plan completes as under =1.
    #[test]
    fn zpocket_soft_tier() {
        // (lone ball, switch, the lone ball connected at the start, ball 0 without access: 0 no, 1 yes, 2 yes and joined)
        // -> (soft seeds, true seeds, plan complete)
        let marks = |single: bool, cfg: PtCfg, lone_conn: bool, no_acc: u8| {
            let b = zp_board(single);
            let chk = checker(&b, &zp_pre(&b, &[0], false, single));
            let mut s3 = s3_pt(&chk, cfg);
            let g = ni_of(&s3, 1);
            let soft: Vec<usize> = (0..s3.pt.zp.pockets.len()).filter(|&k| s3.pt.zp.pockets[k].soft).collect();
            assert_eq!(soft.len(), 1);
            if lone_conn {
                let gi = gi_of(&s3, g, 5);
                s3.pt.nets[g].joined[gi] = true;
            }
            if no_acc > 0 {
                let gi = gi_of(&s3, g, 0);
                s3.nets[g].groups[gi].acc.clear();
                if no_acc == 2 {
                    s3.pt.nets[g].joined[gi] = true;
                }
            }
            let mut w = s3.w0.take().unwrap();
            let plan = s3.plan_net(&mut w, &chk, g, false, 1.0);
            s3.w0 = Some(w);
            assert!(lone_conn || !plan.complete || !single);
            let tm: u64 = s3.pt.zp.pockets.iter().filter(|p| !p.soft).map(|p| p.marks.load(Relaxed)).sum();
            (s3.pt.zp.pockets[soft[0]].marks.load(Relaxed), tm, plan.complete)
        };
        assert_eq!(marks(true, ZP1, false, 0), (0, 1, false));
        assert_eq!(marks(true, ZP2, false, 0), (1, 1, false));
        assert_eq!(marks(false, ZP2, false, 0), (0, 0, true));
        assert_eq!(marks(true, ZP2, true, 0), (0, 0, true), "the true pocket skipped: no soft seed");
        assert_eq!(marks(false, ZP2, false, 1), (1, 0, false), "a group without access");
        assert_eq!(marks(false, ZP1, false, 2), (0, 0, true), "a joined group without access, =1");
        assert_eq!(marks(false, ZP2, false, 2), (0, 0, true), "a joined group without access: no soft seed, complete");
    }

    /// Labelling waits while wall_final does not hold (S2 could still open a zone-less plane) and then labels every net,
    /// whatever subset it is asked for; a re-labelling of one net keeps no stale pocket of it.
    #[test]
    fn zpocket_label_waits_for_wall_final() {
        // In2.Cu a plane layer with no zone, S2 still to come (as an auto board before its switch): the set-up waits
        let b2 = plane_board(true, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let chk2 = checker(&b2, &Routes::new(b2.hash, "pre"));
        let mut s2 = S3::new(&chk2, 36.0, 1, None);
        s2.use_s2 = true;
        assert!(s2.gd.is_none() && !s2.wall_final(&chk2.board));
        s2.pt.cfg = ZP1;
        s2.pt_setup(&chk2);
        assert!(s2.pt_mode(ni_of(&s2, 1)));
        assert!(s2.pt.zp.pending && s2.pt.zp.waits == 1 && s2.pt.zp.runs == 0 && s2.pt.zp.probed == 0);
        // pending: the next labelling (here asked for no net) labels every net
        let b = zp_board(false);
        let chk = checker(&b, &zp_pre(&b, &[0, 2], false, false));
        let mut s3 = s3_pt(&chk, ZP1);
        assert_eq!(zp_pockets(&s3), vec![(false, vec![2, 3, 4])]);
        for p in s3.pt.nets.iter_mut() {
            p.zp.clear();
            p.zpk.clear();
        }
        s3.pt.zp.pockets.clear();
        s3.pt.zp.pending = true;
        s3.zp_label(&chk, &[]);
        assert!(!s3.pt.zp.pending);
        assert_eq!(zp_pockets(&s3), vec![(false, vec![2, 3, 4])]);
        // a re-labelling of the net replaces its pocket (no duplicate), its seeds counted as prior
        let g = ni_of(&s3, 1);
        s3.pt.zp.pockets[0].marks.store(3, Relaxed);
        s3.zp_label(&chk, &[g]);
        assert_eq!(zp_pockets(&s3), vec![(false, vec![2, 3, 4])]);
        assert_eq!((s3.pt.zp.pockets.len(), s3.pt.nets[g].zpk.clone(), s3.pt.zp.prior_marks), (1, vec![0], 3));
    }

    /// EARLYFAIL merge rules 1 and 2 (design H_S3RBUDGET_FABLE.md §3.6 item 2; detail\ef.rs): ZPOCKET's closures are not
    /// hooked, as WALL's floods are not (their labels read the search's reached set), and they are the only searches
    /// with Spec::via_chain, so no hooked search runs with it. With PCBR_S3_EARLYFAIL on, shadow and verify (probe
    /// points 16 / 32 / 64) a labelling finds the switch-off labelling's pockets with the same closure searches and
    /// pops, makes no hooked search (no EARLYFAIL counter moves) and leaves the worker's chain flag off.
    #[test]
    fn zpocket_closures_not_hooked() {
        let b = zp_board(true);
        let chk = checker(&b, &zp_pre(&b, &[0, 2], false, true));
        let label = |mode: EfMode| {
            let mut s3 = s3_pt(&chk, ZP1);
            s3.ef = mode;
            s3.ef_trig = [16, 32, 64];
            for p in s3.pt.nets.iter_mut() {
                p.zp.clear();
                p.zpk.clear();
            }
            s3.pt.zp.pockets.clear();
            s3.pt.zp.pending = true;
            let (probed, pops) = (s3.pt.zp.probed, s3.pt.zp.pops);
            s3.zp_label(&chk, &[]);
            let w = s3.w0.as_ref().unwrap();
            assert_eq!((w.efs.searches, w.efs.triggers, w.efs.floods, w.st.ef_nodes, w.st.ef_extra_ps), (0, 0, 0, 0, 0), "{:?}", mode);
            assert!(w.ef_last.is_none() && !w.chain, "{:?}", mode);
            (zp_pockets(&s3), s3.pt.zp.probed - probed, s3.pt.zp.pops - pops, s3.pt.zp.capped, s3.pt.zp.regrow)
        };
        let off = label(EfMode::Off);
        assert!(!off.0.is_empty() && off.1 >= 2 && off.2 > 0, "{:?}", off);
        for mode in [EfMode::On, EfMode::Shadow, EfMode::Verify] {
            assert_eq!(label(mode), off, "{:?}", mode);
        }
    }

    /// Required (the coordinator 11-21, after PTFAST's flood on H11): a group reachable only from a site's via barrel,
    /// on another layer than the site's ends, is no pocket. A site of ball 0 keeps only its B.Cu end (outside the ring)
    /// and gets its via inside the ring: the three balls on F.Cu reach the barrel, not the end. The same site with its
    /// via left outside: the pocket stays.
    #[test]
    fn zpocket_site_barrel_is_outside() {
        let b = zp_board(false);
        let chk = checker(&b, &zp_pre(&b, &[0, 2], false, false));
        for (inside, want) in [(false, vec![(false, vec![2u32, 3, 4])]), (true, vec![])] {
            let mut s3 = s3_pt(&chk, ZP1);
            assert_eq!(zp_pockets(&s3), vec![(false, vec![2, 3, 4])]);
            let g = ni_of(&s3, 1);
            let ga = gi_of(&s3, g, 0);
            let pn = &s3.pt.nets[g];
            let mut s = pn.sites[pn.gsites[ga][0] as usize].clone();
            s.ends.retain(|e| s3.lat.layer_of(e.node) == 2);
            assert!(!s.ends.is_empty() && s.ends.iter().all(|e| dist_mm(s3.lat.node_pos(e.node), mm(10.0, 6.0)) > 3.0), "{:?}", s);
            if inside {
                s.p = mm(10.0, 7.2);
            }
            let pn = &mut s3.pt.nets[g];
            pn.gsites[ga].push(pn.sites.len() as u32);
            pn.sites.push(s);
            pn.live.push(true);
            s3.zp_label(&chk, &[g]);
            assert_eq!(zp_pockets(&s3), want, "via inside {}", inside);
        }
    }

    /// The net's own copper (zp_copper, zp_outside): an orphan fixed GND via inside the ring is outside (no pocket); a
    /// fixed GND track and via from ball 3 that stay inside the ring are ball 3's copper, its sources (the pocket stays,
    /// two components counted as the group's); the same copper led out of the ring on B.Cu takes the pocket open.
    #[test]
    fn zpocket_own_copper() {
        let b = zp_board(false);
        let ring = zp_pre(&b, &[0, 2], false, false);
        let gnd = |tracks: &[(u8, (f64, f64), (f64, f64))], vias: &[(f64, f64)]| {
            let mut pre = ring.clone();
            for &(l, a, q) in tracks {
                pre.tracks.push(Track { net: 1, layer: l, pid: 0, width: 200_000, flags: "-".into(), a: mm(a.0, a.1), b: mm(q.0, q.1) });
            }
            for &(x, y) in vias {
                pre.vias.push(Via { net: 1, span: 0, p: mm(x, y), dia: 600_000, drill: 300_000, flags: "-".into() });
            }
            let chk = checker(&b, &pre);
            let s3 = s3_pt(&chk, ZP1);
            (zp_pockets(&s3), s3.pt.zp.cu_out, s3.pt.zp.cu_grp)
        };
        assert_eq!(gnd(&[], &[]), (vec![(false, vec![2, 3, 4])], 0, 0));
        assert_eq!(gnd(&[], &[(10.0, 7.2)]), (vec![], 1, 0), "orphan via");
        let own = [(0u8, (10.0, 6.0), (10.0, 7.2))];
        assert_eq!(gnd(&own, &[(10.0, 7.2)]), (vec![(false, vec![2, 3, 4])], 0, 1), "ball 3's copper");
        let out = [(0u8, (10.0, 6.0), (10.0, 7.2)), (2u8, (10.0, 7.2), (10.0, 10.5))];
        assert_eq!(gnd(&out, &[(10.0, 7.2)]).0, vec![], "led out on B.Cu");
    }

    /// Required (review 甲-1, 丙-4): the switch-time labelling with the net's S3 copper in place, on a board with a
    /// checker-type rule (hole_to_hole 1.6 mm for every hole, nbits != 0). GND ball 2 (10, 6) in a ring of W on F.Cu only
    /// (half side 1.4 mm) over a hole of the plane: at the set-up only its soft pocket (a via leaves the ring). Four S3
    /// vias of GND round the ring put every via point inside it within the rule's hole-to-hole of one of them. Labelled
    /// with that copper in place (9d96657 at the switch) the net's own vias are hard to its via moves (legal_via,
    /// count_routed): a true pocket that no plan (the net ripped) sees. The switch lifts the copper while it labels:
    /// the set-up's labels again, and the items, their ids, the free list, the owners (locked here), the NetRt, the
    /// seed slot and hist are as before.
    #[test]
    fn zpocket_switch_label_lifts_own_copper() {
        let extra = zone_txt(0, 1, "1", 0.2) + &fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5), rect(8.2, 4.2, 11.8, 7.8)]) + "CRULE 0 hole_to_hole * 1600000 - - zp_h2h\n";
        let b = plane_board(false, &[(0, 1, 3.0, 6.0, 0.3, false), (1, 1, 17.0, 6.0, 0.3, false), (2, 1, 10.0, 6.0, 0.3, false)], &[], &extra);
        assert!(b.nbits != 0);
        let mut chk = checker(&b, &pre_cu(&b, &ring_w(10.0, 6.0, 1.4, &[0]), &[]));
        let mut s3 = s3_pt(&chk, ZP1);
        assert_eq!(zp_pockets(&s3), vec![(true, vec![2])], "set-up");
        let g = ni_of(&s3, 1);
        for (x, y) in [(8.0, 6.0), (12.0, 6.0), (10.0, 4.0), (10.0, 8.0)] {
            s3.commit_piece(&mut chk, g, Piece::Via { p: mm(x, y), span: 0, nodes: Vec::new() });
        }
        s3.commit_piece(&mut chk, g, Piece::Seg { layer: 2, a: mm(12.0, 6.0), b: mm(14.0, 6.0), prof: 0, nodes: Vec::new() });
        assert_eq!(s3.rts[g].items.len(), 5);
        s3.lock(g, true);
        s3.seeds = vec![None; s3.nets.len()];
        s3.seeds[g] = Some(Seed::default());
        s3.rts[g].reason = "blocked";
        let relabel = |s3: &mut S3| {
            for p in s3.pt.nets.iter_mut() {
                p.zp.clear();
                p.zpk.clear();
            }
            s3.pt.zp.pockets.clear();
            s3.pt.zp.pending = true;
        };
        // 9d96657 at the switch: labelled with the net's own copper in place
        relabel(&mut s3);
        s3.zp_label(&chk, &[]);
        assert_eq!(zp_pockets(&s3), vec![(false, vec![2])], "own vias hard: a false true pocket");
        // a free list not empty and out of id order before the lift (fix review 丙-1: zp_drop asserts the ids came back)
        let tmp: Vec<ItemId> = (0..3).map(|k| chk.add_segment(0, 2, mm(1.0, 1.0 + k as f64 * 0.5), mm(2.0, 1.0 + k as f64 * 0.5), 3, "-")).collect();
        for k in [0usize, 2, 1] {
            assert!(chk.remove(tmp[k]).is_some());
        }
        // the switch
        let items =|chk: &Checker| chk.routed.iter().map(|(id, it)| (id, it.clone(), chk.via_flash(id))).collect::<Vec<_>>();
        let (it0, bound0) = (items(&chk), chk.routed.id_bound());
        let (rt0, owner0, hist0) = (format!("{:?}", s3.rts[g]), s3.owner.clone(), s3.hist.clone());
        relabel(&mut s3);
        s3.switch_big(&mut chk, 1);
        assert!(!s3.pt.zp.pending);
        assert_eq!(zp_pockets(&s3), vec![(true, vec![2])], "the switch labels as the set-up did");
        assert_eq!(items(&chk), it0);
        assert_eq!(format!("{:?}", s3.rts[g]), rt0);
        assert_eq!(s3.owner, owner0);
        assert!(s3.rts[g].items.iter().all(|&id| s3.owner[id as usize] == LOCKED));
        assert_eq!(s3.hist, hist0);
        assert!(s3.seeds[g].is_some());
        // the routed index's free list as before: the next items take the freed ids, last freed first, then a new one
        assert_eq!(chk.routed.id_bound(), bound0);
        let next: Vec<ItemId> = (0..4).map(|_| chk.add_segment(0, 2, mm(1.0, 1.0), mm(2.0, 1.0), 3, "-")).collect();
        assert_eq!(next[..3], [tmp[1], tmp[2], tmp[0]]);
        assert_eq!(next[3] as usize, bound0);
    }

    /// The two-span board (review 甲-2): F.Cu, In1.Cu (signal), In2.Cu (GND plane), B.Cu; the class has a via rule for
    /// the micro span F.Cu-In1 and the buried span In1-B.Cu only. GND: through-hole balls 0 (3, 6) and 1 (17, 6) in the
    /// plane, SMD ball 2 (10, 6) over a hole of the plane (7.6-12.4 x 3.6-8.4: no site near it inside). In1 round ball 2
    /// is a no-track no-via keepout but for two via-sized squares round u (10, 6.8) and v (11, 6.8) and a channel
    /// between them (In1 holds a via only at u and v).
    fn zp_span_board() -> Board {
        let mut s = String::from(
            "PCBR 1\nBOARD spans\nSOURCE hand-written\nRULE min_clearance 200000\nRULE min_track_width 200000\n\
             RULE hole_clearance 250000\nRULE hole_to_hole 250000\nRULE copper_edge_clearance 300000\nRULE mask_to_copper 0\n\
             RULE via_mask_margin -1\nRULE eps 0\nLAYER 0 0 F.Cu signal S\nLAYER 1 1 In1.Cu signal S\nLAYER 2 2 In2.Cu power P\n\
             LAYER 3 31 B.Cu signal S\nSPAN 0 0 3 through\nSPAN 1 0 1 micro\nSPAN 2 1 3 buried\n\
             CLASS 0 Default\nPROFILE 0 0 200000 200000\nTRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1\n\
             VIARULE 0 1 0 600000 300000 200000 250000 250000 300000\nVIARULE 0 2 0 600000 300000 200000 250000 250000 300000\n\
             REGION 0 I * board\nNET 0 % 0 0 X\nNET 1 GND 0 -1 Z\nNET 2 W 0 -1 S\n",
        );
        let pads = [(3.0, 6.0, 0.5, true), (17.0, 6.0, 0.5, true), (10.0, 6.0, 0.3, false)];
        for (i, &(x, y, _, _)) in pads.iter().enumerate() {
            s += &format!("FP {} U{} {} {} 0 F 0\n", i, i, nm(x), nm(y));
        }
        for (i, &(x, y, _, th)) in pads.iter().enumerate() {
            s += &format!("PAD {} {} 1 1 {} {} {} {}\n", i, i, nm(x), nm(y), if th { "pth" } else { "smd" }, if th { "*" } else { "0" });
        }
        let mut nh = 0;
        for (i, &(x, y, r, th)) in pads.iter().enumerate() {
            for l in if th { 0..4 } else { 0..1 } {
                s += &format!("CU P {} {} 1 200000 250000 C {} {} {}\n", i, l, nm(x), nm(y), nm(r));
            }
            s += &format!("MASK {} 0 C {} {} {}\n", i, nm(x), nm(y), nm(r) + 50_000);
            if th {
                s += &format!("HOLE {} {} 1 1 0 3 250000 250000 C {} {} {}\n", nh, i, nm(x), nm(y), nm(r / 2.0));
                nh += 1;
            }
        }
        s += &format!("ZONE 0 1 2 0 200000 250000 solid 250000 250000 2\nZPOLY 0 {}\n", poly_txt(&[rect(0.0, 0.0, 20.0, 12.0)]));
        s += &fill_txt(0, 2, &[rect(0.5, 0.5, 19.5, 11.5), rect(7.6, 3.6, 12.4, 8.4)]);
        let hole = vec![(9.68, 6.48), (10.32, 6.48), (10.32, 6.68), (10.68, 6.68), (10.68, 6.48), (11.32, 6.48), (11.32, 7.12), (10.68, 7.12), (10.68, 6.92), (10.32, 6.92), (10.32, 7.12), (9.68, 7.12)];
        s += &format!("KEEPOUT 0 TV 1 {}\n", poly_txt(&[rect(7.9, 3.9, 12.1, 8.1), hole]));
        s += "OUTLINE 1 4 0 0 20000000 0 20000000 12000000 0 12000000\nEDGE 0 K 0 0 20000000 0 50000\n\
              EDGE 1 K 20000000 0 20000000 12000000 50000\nEDGE 2 K 20000000 12000000 0 12000000 50000\n\
              EDGE 3 K 0 12000000 0 0 50000\nEND\n";
        Board::parse(&s).unwrap()
    }

    /// Required (review 甲-2): on the two-span board with ball 2 in a ring of W on F.Cu (half side 1.8 mm) and a W track
    /// on B.Cu 0.5 mm right of v (no buried via at v), a plan's search from ball 0 reaches ball 2 without chained vias:
    /// B.Cu, the buried via at u, the channel, the micro via at v (a via, lattice moves, a via). The closure's first
    /// search from ball 2 (the true tier, every other group outside) reaches In1 at u first by the micro via there, so
    /// without chained vias it takes no buried via at u and runs empty below the cap: 9d96657's closure labels a true
    /// pocket that plans enter. With them it reaches B.Cu, and zp_label labels only the soft pocket (the ring closes
    /// F.Cu).
    #[test]
    fn zpocket_two_spans_chain() {
        let b = zp_span_board();
        assert_eq!(b.spans.len(), 3);
        let mut walls = ring_w(10.0, 6.0, 1.8, &[0]);
        walls.push((2, 3, (11.5, 5.0), (11.5, 8.5)));
        let chk = checker(&b, &pre_cu(&b, &walls, &[]));
        let mut s3 = s3_pt(&chk, ZP1);
        let g = ni_of(&s3, 1);
        assert!(s3.pt_mode(g) && s3.nets[g].vias);
        assert_eq!(zp_pockets(&s3), vec![(true, vec![2])], "only the soft pocket");
        let ng = s3.nets[g].groups.len();
        let (g0, g2) = (gi_of(&s3, g, 0), gi_of(&s3, g, 2));
        let inside = |p: Pt| p.x > nm(7.6) && p.x < nm(12.4) && p.y > nm(3.6) && p.y < nm(8.4);
        assert!(s3.pt.nets[g].sites.iter().all(|s| !inside(s.p)), "no site over the plane hole");
        let mut w = s3.w0.take().unwrap();
        let mut ep: Vec<Vec<Endpoint>> = vec![Vec::new(); ng];
        for gi in 0..ng {
            s3.group_endpoints(&mut w.buf, &mut w.st.segr, &chk, g, gi, false, PRES0, &mut ep[gi], Uc(None));
        }
        assert!(ep.iter().all(|e| !e.is_empty()));
        let full = (0i64, 0i64, s3.lat.nx as i64 - 1, s3.lat.ny as i64 - 1);
        w.nocap = true;
        // a plan's search, outside -> ball 2, no chained vias: its layer changes are at u and v
        let f = s3.search(&mut w, &chk, g, &[], &ep[g0], &ep[g2], &[], false, PRES0, full, 0, Uc(None), FAIL_CAP, false).expect("ball 0 -> ball 2");
        let mut at: Vec<Pt> = f.nodes.windows(2).filter(|p| s3.lat.layer_of(p[0]) != s3.lat.layer_of(p[1])).map(|p| s3.lat.node_pos(p[0])).collect();
        at.sort_by_key(|p| (p.x, p.y));
        at.dedup();
        assert_eq!(at, vec![mm(10.0, 6.8), mm(11.0, 6.8)], "{:?}", at);
        // the closure's first search from ball 2 (zp_closure, true tier), without and with chained vias
        let lab: Vec<u8> = (0..ng).map(|gi| if gi == g2 { 0 } else { 1 }).collect();
        let sites = s3.zp_site_targets(g);
        let mut targets = Vec::new();
        s3.zp_outside(g, &lab, &vec![false; ng], &ep, &[], &sites, &mut targets);
        let mut res = Vec::new();
        for chain in [false, true] {
            w.chain = chain;
            let p0 = w.astar.total_pops;
            let f = s3.search(&mut w, &chk, g, &[], &ep[g2], &targets, &[], false, PRES0, full, 0, Uc(None), 300_000, false);
            res.push((f.is_some(), w.astar.total_pops - p0 <= 300_000));
        }
        assert_eq!(res, vec![(false, true), (true, true)]);
        (w.nocap, w.chain) = (false, false);
        s3.w0 = Some(w);
    }

    // ---- PCBR_S3_PLANETGT with PCBR_DRCFIX (H-int). Both switches are set on S3 / the checker, never through the
    // environment.

    /// A plane site where a fixed via of the net already has its drill is not offered with DRCFIX (a site via there would
    /// be a second, co-located drill); without DRCFIX the site stays (PLANETGT alone). With both on the net completes and
    /// fixed + S3 copper has no co-located pair.
    #[test]
    fn drcfix_planetgt_no_site_on_fixed_via() {
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let pre0 = pre_cu(&b, &wall_x(10.0, 2), &[]);
        let chk0 = checker(&b, &pre0);
        let s0 = s3_pt(&chk0, PT_ON);
        let g = ni_of(&s0, 1);
        let ga = gi_of(&s0, g, 0);
        let q = s0.pt.nets[g].sites[s0.pt.nets[g].gsites[ga][0] as usize].p;
        // an orphan fixed via of GND at the ball's nearest site
        let mut pre = pre0.clone();
        pre.vias.push(Via { net: 1, span: 0, p: q, dia: 600_000, drill: 300_000, flags: "F".into() });
        let sites_at = |on: bool| {
            let mut chk = checker(&b, &pre);
            chk.set_drcfix(on);
            let s3 = s3_pt(&chk, PT_ON);
            let pn = &s3.pt.nets[ni_of(&s3, 1)];
            assert!(!pn.sites.is_empty());
            // (at its centre, and, H19, within hole-to-hole: 0.25 mm + the two drill radii)
            (pn.sites.iter().filter(|s| s.p == q).count(), pn.sites.iter().filter(|s| dist_mm(s.p, q) < 0.55).count())
        };
        assert!(sites_at(false).0 >= 1, "PLANETGT alone keeps the site");
        assert_eq!(sites_at(true), (0, 0));
        let mut chk = checker(&b, &pre);
        chk.set_drcfix(true);
        let r = run_xzp(&mut chk, &StageOpts { threads: 1, time_limit_s: 10.0, pre: None }, false, None, false, PT_ON);
        assert!(r.open.is_empty(), "{:?}", r.open);
        let mut all = r.clone();
        all.tracks.retain(|t| !t.flags.contains('F'));
        all.vias.retain(|v| !v.flags.contains('F'));
        all.tracks.extend(pre.tracks.iter().cloned());
        all.vias.extend(pre.vias.iter().cloned());
        let mut c2 = Checker::new(b.clone());
        c2.set_drcfix(true);
        let rows = c2.check_routes(&all);
        assert_eq!(rows.iter().filter(|v| v.rel == "holes_co_located" || v.rel == "hole_to_hole").count(), 0, "{:?} {:?}", r.vias, rows);
    }

    /// The plane-aware count of a plane-mode net sees a layer change through a fixed via of the net (plan_path places no
    /// via piece there under DRCFIX): two balls joined on F.Cu - B.Cu - F.Cu through two fixed vias in holes of the plane
    /// are one component with the joins, two without.
    #[test]
    fn drcfix_planetgt_fixed_via_joins_count() {
        let fill = fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5), rect(6.0, 5.0, 8.0, 7.0), rect(12.0, 5.0, 14.0, 7.0)]);
        let b = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &(zone_txt(0, 1, "1", 0.2) + &fill));
        let lat_pt = |s3: &S3, x: f64| s3.lat.pos(s3.lat.floor_ix(nm(x)) as u32, s3.lat.floor_iy(nm(6.0)) as u32);
        let mut chk = checker(&b, &Routes::new(b.hash, "pre"));
        chk.set_drcfix(true);
        let probe = s3_pt(&chk, PT_ON);
        let (v1, v2) = (lat_pt(&probe, 7.0), lat_pt(&probe, 13.0));
        let mut pre = Routes::new(b.hash, "pre");
        for p in [v1, v2] {
            pre.vias.push(Via { net: 1, span: 0, p, dia: 600_000, drill: 300_000, flags: "F".into() });
        }
        let mut chk = checker(&b, &pre);
        chk.set_drcfix(true);
        let s3 = s3_pt(&chk, PT_ON);
        let g = ni_of(&s3, 1);
        assert!(s3.pt_mode(g) && !s3.pt_on_plane(g, v1, 0) && !s3.pt_on_plane(g, v2, 0));
        let lat = &s3.lat;
        let node = |l: LayerId, p: Pt| lat.node(l, lat.floor_ix(p.x) as u32, lat.floor_iy(p.y) as u32);
        let acc = |pad: u32| s3.nets[g].groups[gi_of(&s3, g, pad)].acc.iter().find(|a| a.segs.is_empty()).unwrap().node;
        let (a, z) = (acc(0), acc(1));
        let seg = |l: LayerId, n0: u32, n1: u32| Piece::Seg { layer: l, a: lat.node_pos(n0), b: lat.node_pos(n1), prof: 0, nodes: vec![n0, n1] };
        let mut rt = NetRt { complete: true, ..NetRt::default() };
        rt.pieces = vec![seg(0, a, node(0, v1)), seg(2, node(2, v1), node(2, v2)), seg(0, node(0, v2), z)];
        assert_eq!(s3.open_conn_geo(g, &rt), 1);
        rt.fv_join = vec![(v1, 0, node(0, v1), node(2, v1)), (v2, 0, node(2, v2), node(0, v2))];
        assert_eq!(s3.open_conn_geo(g, &rt), 0);
        assert_eq!(s3.pt_comps(g, &rt, true).len(), rt.pieces.len() + 2 + 1 + 2);
    }

    // ---- PCBR_S3_SFSWEEP=1, level 1 (UNTIL part C; design\H_STRICTFAIL_DESIGN_20261121.md B9: T1-T8, T11, T12). The
    // switch is passed to run_xzps / set on S3, never through the environment.

    /// S3 with the sweep on and the repair deadline of a 40 s limit set, as attempt() leaves it before the sweep.
    fn s3_sf(chk: &Checker) -> S3 {
        let mut s3 = S3::new(chk, 36.0, 1, None);
        s3.sfs = true;
        s3.deadline = 40.0 * 0.95;
        s3
    }

    fn sf_out(s3: &S3, chk: &Checker) -> (Vec<Track>, Vec<Via>, Vec<(NetId, String)>) {
        let r = s3.to_routes(chk);
        (r.tracks, r.vias, r.open)
    }

    /// T8: no conflict and no LOCKED item.
    fn sf_legal(s3: &S3, chk: &Checker) -> bool {
        s3.conflicting_nets(chk).is_empty() && s3.owner.iter().all(|&o| o != LOCKED)
    }

    /// R1, R2 and a third pad below R2 (8, 6.5)
    const R3: (f64, f64, f64, f64) = (8.0, 6.5, 0.5, 0.3);

    /// T2, T11: net 1 fails strictly while fixed copper closes R1 in (vias off); the copper then goes (the blocker is
    /// ripped). The sweep completes the net: sfsweep_completed 1, conn 1; the cap and the repair deadline are back.
    #[test]
    fn sfsweep_retry_completes_freed_net() {
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let ids: Vec<ItemId> = chk.routed.iter().map(|(id, _)| id).collect();
        let mut s3 = s3_sf(&chk);
        assert!(!s3.route_net(&mut chk, 0, true, 0.0));
        assert_eq!((s3.rts[0].complete, s3.rts[0].reason, s3.open_connections(0)), (false, "strict-fail", 1));
        for id in ids {
            chk.remove(id);
        }
        assert!(sf_legal(&s3, &chk));
        s3.sf_sweep(&mut chk);
        assert!(s3.rts[0].complete && s3.open_connections(0) == 0 && !s3.rts[0].pieces.is_empty());
        let f = s3.sfs_st;
        assert_eq!((f[SF_CALLS], f[SF_NO_TIME], f[SF_LIST], f[SF_NETS], f[SF_TRIED]), (1, 0, 1, 1, 1));
        assert_eq!((f[SF_COMPLETED], f[SF_IMPROVED], f[SF_CONN], f[SF_SKIPPED], f[SF_OC0], f[SF_OC1]), (1, 0, 1, 0, 1, 0));
        assert!(s3.sfs_work > 0.0);
        assert_eq!((s3.sfs_cap, s3.deadline), (None, 40.0 * 0.95));
        assert!(sf_legal(&s3, &chk));
    }

    /// T3: a 3-pin net, R1 closed in: the retry joins R2 and R3 (one open connection fewer), the net stays open with
    /// the plan's reason `strict-fail` and is kept: sfsweep_improved 1, conn 1; no second pass (nothing completed).
    #[test]
    fn sfsweep_keep_if_better() {
        let b = wall_board("N1 0 0 S", &[R1, R2, R3]);
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let mut s3 = s3_sf(&chk);
        assert_eq!(s3.nets[0].groups.len(), 3);
        s3.rts[0].reason = "strict-fail";
        assert_eq!(s3.open_connections(0), 2);
        s3.sf_sweep(&mut chk);
        assert_eq!((s3.rts[0].complete, s3.rts[0].reason, s3.open_connections(0)), (false, "strict-fail", 1));
        assert!(!s3.rts[0].pieces.is_empty());
        let f = s3.sfs_st;
        assert_eq!((f[SF_TRIED], f[SF_NETS], f[SF_COMPLETED], f[SF_IMPROVED], f[SF_CONN], f[SF_OC0], f[SF_OC1]), (1, 1, 0, 1, 1, 2, 1));
        assert_eq!((s3.sfs_cap, s3.deadline), (None, 40.0 * 0.95));
        assert!(sf_legal(&s3, &chk));
    }

    /// T4: the same net after its own strict route (R2 - R3 joined, R1 not): the retry joins no more, so the net gets
    /// its copper back piece for piece with reason `strict-fail`; the routes are as before the sweep.
    #[test]
    fn sfsweep_no_gain_restores() {
        let b = wall_board("N1 0 0 S", &[R1, R2, R3]);
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let mut s3 = s3_sf(&chk);
        assert!(!s3.route_net(&mut chk, 0, true, 0.0));
        assert_eq!((s3.rts[0].reason, s3.open_connections(0)), ("strict-fail", 1));
        let (pieces0, n0, out0) = (format!("{:?}", s3.rts[0].pieces), s3.rts[0].items.len(), sf_out(&s3, &chk));
        s3.sf_sweep(&mut chk);
        assert_eq!((format!("{:?}", s3.rts[0].pieces), s3.rts[0].items.len(), s3.rts[0].reason), (pieces0, n0, "strict-fail"));
        assert_eq!(sf_out(&s3, &chk), out0);
        let f = s3.sfs_st;
        assert_eq!((f[SF_TRIED], f[SF_COMPLETED], f[SF_IMPROVED], f[SF_CONN], f[SF_OC0], f[SF_OC1]), (1, 0, 0, 0, 1, 1));
        assert!(sf_legal(&s3, &chk));
    }

    /// T5, T11: with the repair deadline already passed the sweep changes nothing (sfsweep_no_time 1, the deadline as
    /// it was); with a deadline that ends after the first net of the list (board_text's N2, N3, both `strict-fail`, by
    /// HPWL then index: N2 first), N3 is counted as not reached and left untouched.
    #[test]
    fn sfsweep_budget() {
        let b = Board::parse(&board_text()).unwrap();
        let mut chk = Checker::new(b.clone());
        let mut s3 = s3_sf(&chk);
        let (n2, n3) = (ni_of(&s3, 2), ni_of(&s3, 3));
        for ni in [n2, n3] {
            s3.rts[ni].reason = "strict-fail";
        }
        assert_eq!(s3.sf_list(&chk), vec![n2, n3]);
        let out0 = sf_out(&s3, &chk);
        let t0 = s3.elapsed();
        s3.deadline = t0;
        s3.sf_sweep(&mut chk);
        let f = s3.sfs_st;
        assert_eq!((f[SF_CALLS], f[SF_NO_TIME], f[SF_LIST], f[SF_TRIED]), (1, 1, 0, 0));
        assert_eq!((s3.sfs_cap, s3.deadline, s3.sfs_work), (None, t0, 0.0));
        assert_eq!(sf_out(&s3, &chk), out0);
        s3.deadline = t0 + 2e-12;
        s3.sf_sweep(&mut chk);
        let f = s3.sfs_st;
        assert_eq!((f[SF_CALLS], f[SF_NO_TIME], f[SF_LIST], f[SF_TRIED], f[SF_SKIPPED]), (2, 1, 2, 1, 1), "{:?}", f);
        assert!(s3.elapsed() > t0 + 1e-12);
        assert_eq!((s3.sfs_cap, s3.deadline), (None, t0 + 2e-12));
        assert_eq!((s3.rts[n3].reason, s3.rts[n3].pieces.len(), s3.rts[n3].items.len()), ("strict-fail", 0, 0));
        assert!(sf_legal(&s3, &chk));
    }

    /// T6: a net with a dead pin group (WALL's flood) is not in the list; the same net without the flag is.
    #[test]
    fn sfsweep_list_skips_dead_group() {
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let mut chk = checker(&b, &ring(&b, POCKET, false));
        let mut s3 = s3_wall(&chk);
        assert_eq!(s3.probe_net(&mut chk, 0, WALL_CAP0), 1);
        s3.rts[0].reason = "strict-fail";
        assert!(s3.sf_list(&chk).is_empty());
        s3.sfs = true;
        s3.deadline = 40.0 * 0.95;
        s3.sf_sweep(&mut chk);
        assert_eq!((s3.sfs_st[SF_LIST], s3.sfs_st[SF_TRIED], s3.rts[0].reason), (0, 0, "strict-fail"));
        for g in s3.nets[0].groups.iter_mut() {
            g.dead = false;
        }
        assert_eq!(s3.sf_list(&chk), vec![0]);
    }

    /// T7: zone nets (kind Z), zp_on nets and plane-mode nets are never in the list; other reasons are not either.
    #[test]
    fn sfsweep_list_skips_zone_and_plane_nets() {
        let bz = wall_board("N1 0 0 Z", &[R1, R2]);
        let chk = Checker::new(bz.clone());
        let mut s3 = s3_sf(&chk);
        s3.rts[0].reason = "strict-fail";
        assert!(s3.sf_list(&chk).is_empty());
        let b = wall_board("N1 0 0 S", &[R1, R2]);
        let chk = Checker::new(b.clone());
        let mut s3 = s3_sf(&chk);
        for r in ["time", "open", "", "blocked", "no-access", "walled", "kept"] {
            s3.rts[0].reason = r;
            assert!(s3.sf_list(&chk).is_empty(), "{}", r);
        }
        s3.rts[0].reason = "strict-fail";
        assert_eq!(s3.sf_list(&chk), vec![0]);
        s3.zpartial = true;
        s3.zp_zone = vec![true; s3.nets.len()];
        assert!(s3.zp_on(0) && s3.sf_list(&chk).is_empty());
        s3.zp_zone = vec![false; s3.nets.len()];
        assert_eq!(s3.sf_list(&chk), vec![0]);
        s3.pt.cfg = PT_ON;
        s3.pt.nets = vec![pt::PtNet::default(); s3.nets.len()];
        s3.pt.nets[0].mode = true;
        assert!(s3.pt_mode(0) && s3.sf_list(&chk).is_empty());
        s3.pt.nets[0].mode = false;
        assert_eq!(s3.sf_list(&chk), vec![0]);
        s3.rts[0].complete = true;
        assert!(s3.sf_list(&chk).is_empty());
    }

    /// T8: board_text's three nets routed strictly (N1 complete, N2 / N3 left open): no conflict and no LOCKED item
    /// before the sweep, and none after it.
    #[test]
    fn sfsweep_legal_after() {
        let b = Board::parse(&board_text()).unwrap();
        let mut chk = Checker::new(b);
        let mut s3 = s3_sf(&chk);
        for ni in 0..s3.nets.len() {
            s3.route_net(&mut chk, ni, true, 0.0);
        }
        for ni in 0..s3.nets.len() {
            if !s3.rts[ni].complete {
                s3.rts[ni].reason = "strict-fail";
            }
        }
        assert!(s3.rts[ni_of(&s3, 1)].complete && s3.sf_list(&chk).len() == 2);
        assert!(sf_legal(&s3, &chk));
        let oc0: usize = (0..s3.nets.len()).map(|ni| s3.open_connections(ni)).sum();
        s3.sf_sweep(&mut chk);
        assert!(sf_legal(&s3, &chk));
        let oc1: usize = (0..s3.nets.len()).map(|ni| s3.open_connections(ni)).sum();
        let f = s3.sfs_st;
        assert!(oc1 <= oc0 && f[SF_OC0] - f[SF_OC1] == f[SF_CONN] && f[SF_TRIED] >= 2, "{:?}", f);
        assert_eq!((s3.sfs_cap, s3.deadline), (None, 40.0 * 0.95));
    }

    /// T1: off (run_xzps(.., false)) is run_xzp on the test boards: the same copper, OPEN records and STAT lines (timing
    /// lines aside), no sfsweep_ line. On, where the list is empty, the same copper and OPEN records and every off STAT
    /// key plus the sfsweep_ lines.
    #[test]
    fn sfsweep_off_is_run_xzp() {
        let opts = StageOpts { threads: 1, time_limit_s: 5.0, pre: None };
        let tiny = wall_board("N1 0 0 S", &[R1, R2]);
        let gnd = plane_board(false, &[(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false)], &[], &gnd_plane());
        let bt = Board::parse(&board_text()).unwrap();
        let cases: Vec<(Board, Routes, PtCfg)> = vec![
            (tiny.clone(), ring(&tiny, POCKET, false), PtCfg::default()),
            (tiny.clone(), ring(&tiny, POCKET, true), PtCfg::default()),
            (bt.clone(), Routes::new(bt.hash, "pre"), PtCfg::default()),
            (gnd.clone(), pre_cu(&gnd, &wall_x(10.0, 2), &[]), PT_ON),
        ];
        // (open_conn_all: open_conn_all_stat sets PCBR_OPEN_ALL for the whole test process while the tests run in parallel)
        let timing = |k: &str| k.contains("seconds") || k == "open_conn_all";
        let stats = |r: &Routes| r.stats.iter().filter(|(k, _)| !timing(k)).cloned().collect::<Vec<_>>();
        for (i, (b, pre, pt)) in cases.into_iter().enumerate() {
            let r0 = run_xzp(&mut checker(&b, &pre), &opts, false, None, false, pt);
            let r1 = run_xzps(&mut checker(&b, &pre), &opts, false, None, false, pt, false);
            let r2 = run_xzps(&mut checker(&b, &pre), &opts, false, None, false, pt, true);
            assert_eq!((&r1.tracks, &r1.vias, &r1.open), (&r0.tracks, &r0.vias, &r0.open), "case {}", i);
            assert_eq!(stats(&r1), stats(&r0), "case {}", i);
            assert!(r0.stats.iter().all(|(k, _)| !k.starts_with("sfsweep_")), "case {}", i);
            assert_eq!(stat(&r2, "sfsweep_list"), Some("0"), "case {}: {:?}", i, r2.open);
            assert!(stat(&r2, "sfsweep_calls").unwrap().parse::<u64>().unwrap() >= 1);
            assert_eq!((&r2.tracks, &r2.vias, &r2.open), (&r0.tracks, &r0.vias, &r0.open), "case {}", i);
            let keys = |r: &Routes| r.stats.iter().map(|(k, _)| k.clone()).filter(|k| !k.starts_with("sfsweep_") && !timing(k)).collect::<Vec<_>>();
            assert_eq!(keys(&r2), keys(&r0), "case {}", i);
            let sk: Vec<&str> = r2.stats.iter().map(|(k, _)| k.as_str()).filter(|k| k.starts_with("sfsweep_")).collect();
            assert_eq!(sk, ["sfsweep_calls", "sfsweep_no_time", "sfsweep_list", "sfsweep_nets_tried", "sfsweep_tried", "sfsweep_completed",
                            "sfsweep_improved", "sfsweep_conn", "sfsweep_oc_before", "sfsweep_oc_after", "sfsweep_skipped_time", "sfsweep_work_s"]);
            let i_sf = r2.stats.iter().position(|(k, _)| k == "sfsweep_calls").unwrap();
            assert_eq!(r2.stats[i_sf + 12].0, "seconds_setup");
        }
    }

    /// board_text's rules; nets A (1), B (2) with vias off, W (3) without pads. A's pads at (1, 3) and (9, 3), B's at
    /// (1, 5) and (9, 5), on F.Cu; fixed copper of W at x = 5 across the board but for a 1 mm gap at y = 4 that one
    /// track passes, not two. Negotiation leaves A and B in conflict there; strict mode gives the gap to one of them.
    fn gap_board() -> (Board, Routes) {
        let head = &board_text()[..board_text().find("NET 0 ").unwrap()];
        let mut s = format!("{}NET 0 % 0 0 X\nNET 1 A 0 0 S\nNET 2 B 0 0 S\nNET 3 W 0 -1 S\n", head);
        let pads = [(1u32, 1.0, 3.0), (1, 9.0, 3.0), (2, 1.0, 5.0), (2, 9.0, 5.0)];
        for (i, &(_, x, y)) in pads.iter().enumerate() {
            s += &format!("FP {} P{} {} {} 0 F 0\n", i, i, nm(x), nm(y));
        }
        for (i, &(n, x, y)) in pads.iter().enumerate() {
            s += &format!("PAD {} {} 1 {} {} {} smd 0\nCU P {} 0 {} 200000 250000 C {} {} 300000\nMASK {} 0 C {} {} 350000\n",
                          i, i, n, nm(x), nm(y), i, n, nm(x), nm(y), i, nm(x), nm(y));
        }
        s += "OUTLINE 1 4 0 0 10000000 0 10000000 8000000 0 8000000\nEDGE 0 K 0 0 10000000 0 50000\n\
              EDGE 1 K 10000000 0 10000000 8000000 50000\nEDGE 2 K 10000000 8000000 0 8000000 50000\n\
              EDGE 3 K 0 8000000 0 0 50000\nEND\n";
        let b = Board::parse(&s).unwrap();
        let pre = pre_cu(&b, &[(3, 0, (5.0, 0.2), (5.0, 3.5)), (3, 0, (5.0, 4.5), (5.0, 7.8))], &[]);
        (b, pre)
    }

    /// T12: with the switch on, 1 and 4 threads give the same routes and the same sweep counters (the sweep runs on the
    /// calling thread). On gap_board the run's first strict() leaves one of A / B `strict-fail`: the sweep tries it and
    /// gives its copper back (the gap is taken); the run ends with that one net open and no conflict.
    #[test]
    fn sfsweep_threads_same() {
        let (b, pre) = gap_board();
        let run = |threads: usize, sfs: bool| {
            run_xzps(&mut checker(&b, &pre), &StageOpts { threads, time_limit_s: 5.0, pre: None }, false, None, false, PtCfg::default(), sfs)
        };
        let (r1, r4) = (run(1, true), run(4, true));
        assert_eq!((&r1.tracks, &r1.vias, &r1.open), (&r4.tracks, &r4.vias, &r4.open));
        let sf = |r: &Routes| r.stats.iter().filter(|(k, _)| k.starts_with("sfsweep_") && k != "sfsweep_work_s").cloned().collect::<Vec<_>>();
        assert_eq!(sf(&r1), sf(&r4));
        let n = |k: &str| stat(&r1, k).unwrap().parse::<u64>().unwrap();
        assert!(n("sfsweep_calls") >= 1 && n("sfsweep_list") >= 1 && n("sfsweep_tried") >= 1, "{:?} open {:?}", sf(&r1), r1.open);
        assert_eq!((n("sfsweep_completed"), n("sfsweep_improved"), n("sfsweep_conn")), (0, 0, 0));
        assert_eq!(n("sfsweep_oc_before"), n("sfsweep_oc_after"));
        assert_eq!(r1.open.len(), 1, "{:?}", r1.open);
        assert!(stat(&run(1, false), "sfsweep_calls").is_none());
    }

    // ---- PCBR_S3_LATEKEEP (detail\latekeep.rs). Set through PtCfg (run_xzp / s3_lk), never through the environment.

    const PT_LK: PtCfg = PtCfg { latekeep: true, ..PT_ON };

    /// planetgt_unreachable_group_open's board (a GND ball walled in over a hole of the plane) with a two-pin net S1 (3)
    /// along the top edge.
    fn lk_board() -> (Board, Routes) {
        let fill = fill_txt(0, 1, &[rect(0.5, 0.5, 19.5, 11.5), rect(8.6, 1.6, 11.4, 4.4)]);
        let pads = [(0, 1, 5.0, 6.0, 0.3, false), (1, 1, 15.0, 6.0, 0.3, false), (2, 1, 10.0, 3.0, 0.3, false), (3, 3, 2.0, 10.5, 0.3, false), (4, 3, 18.0, 10.5, 0.3, false)];
        let b = plane_board(false, &pads, &[], &(zone_txt(0, 1, "1", 0.2) + &fill));
        let pre = pre_cu(&b, &ring_w(10.0, 3.0, 0.8, &[0, 2]), &[]);
        (b, pre)
    }

    /// S3 as run_xzp sets it up: PLANETGT's set-up, then LATEKEEP's records when both are on.
    fn s3_lk(chk: &Checker, pt: PtCfg) -> S3 {
        let mut s3 = s3_pt(chk, pt);
        if pt.on && pt.latekeep {
            s3.lk_setup();
        }
        s3
    }

    #[test]
    fn latekeep_cfg_parse() {
        let on = PtCfg::parse(Some("1"), None, None);
        assert!(!on.latekeep && !PtCfg::default().latekeep);
        assert!(on.with_latekeep(Some("1")).latekeep && on.with_latekeep(Some(" 1 ")).latekeep);
        for v in [None, Some("0"), Some(""), Some("true"), Some("2"), Some("01"), Some("yes")] {
            assert!(!on.with_latekeep(v).latekeep, "{:?}", v);
        }
        // alone (PLANETGT unset or not 1) it stays off
        for pt in [None, Some("0"), Some("")] {
            assert!(!PtCfg::parse(pt, None, None).with_latekeep(Some("1")).latekeep, "{:?}", pt);
        }
        // the other values as without it
        let c = PtCfg::parse(Some("1"), Some("0"), Some("1500")).with_latekeep(Some("1"));
        assert_eq!((c.on, c.first, c.share_nm, c.latekeep), (true, false, 1_500_000, true));
        assert_eq!(PtCfg::parse(Some("1"), Some("0"), Some("1500")).with_latekeep(None), PtCfg::parse(Some("1"), Some("0"), Some("1500")));
    }

    /// PTFAST2's part 4 test (ptfast_late_replan_keeps_copper) under PCBR_S3_LATEKEEP, on all three paths of route_many
    /// (sequential, speculative, batched). GND planned once in negotiation, then a pass with less time left than that
    /// plan's work: without the switch (PLANETGT alone) the net is ripped, its plan cut by the deadline (OPEN time) and more
    /// of it open; with it the pass leaves the net and its copper as they were (latekeep_kept 1, the two balls with a
    /// plane-site via counted, the call with its work and time left, the pass's kept work for the switch test). Another via
    /// permission than the kept plan's, strict passes and passes outside negotiation always re-plan.
    #[test]
    fn latekeep_late_replan_keeps_copper() {
        let (b, pre) = lk_board();
        for path in 0..3 {
            for cfg in [PT_ON, PT_LK] {
                let mut chk = checker(&b, &pre);
                let mut s3 = s3_lk(&chk, cfg);
                assert_eq!(s3.lk.on, cfg.latekeep);
                s3.batched = path > 0;
                s3.spec = path == 1;
                let g = ni_of(&s3, 1);
                s3.in_negotiate = true;
                s3.rip(&mut chk, g);
                s3.route_net(&mut chk, g, false, 1.0);
                let (items, reason, open) = (s3.rts[g].items.clone(), s3.rts[g].reason, s3.open_connections(g));
                assert_eq!((reason, open), ("blocked", 1), "{} {:?}", path, cfg);
                assert!(!items.is_empty());
                if cfg.latekeep {
                    assert!(s3.lk.work[g] > 1e-6, "{}", s3.lk.work[g]);
                } else {
                    assert!(s3.lk.work.is_empty() && s3.lk.per_net.is_empty());
                }
                s3.deadline = s3.elapsed() + 1e-9;
                assert!(!s3.out_of_time());
                assert_eq!(s3.lk_late(g, false), cfg.latekeep);
                assert!(!s3.lk_late(g, true), "strict passes never keep");
                s3.route_many(&mut chk, &[g], false, 2.0);
                if cfg.latekeep {
                    assert_eq!(s3.lk.kept, 1, "{}", path);
                    assert_eq!((&s3.rts[g].items, s3.rts[g].reason, s3.open_connections(g)), (&items, "blocked", 1), "{}", path);
                    // 丙6: the pass counts the kept net's recorded work
                    assert_eq!(s3.lk.pass_work, s3.lk.work[g]);
                    let mut r = Routes::new(b.hash, "t");
                    s3.lk_stats(&chk, &mut r);
                    let keys: Vec<&str> = r.stats.iter().map(|(k, _)| k.as_str()).collect();
                    assert_eq!(keys, ["latekeep_kept", "latekeep_nets", "latekeep_groups", "latekeep_groups_s3", "latekeep_defer_committed", "latekeep_calls", "latekeep_ratio_min", "latekeep_net_0"]);
                    let mut kinds = s3.pt_group_kinds(g);
                    kinds.sort_unstable();
                    assert_eq!(kinds, vec![1, 1, 3]);
                    assert_eq!((stat(&r, "latekeep_kept"), stat(&r, "latekeep_nets"), stat(&r, "latekeep_groups"), stat(&r, "latekeep_groups_s3")), (Some("1"), Some("1"), Some("2"), Some("2")));
                    assert_eq!((stat(&r, "latekeep_defer_committed"), stat(&r, "latekeep_net_0")), (Some("0"), Some("GND:1,2,2")));
                    // 丙9: the call with its work and the time left (work / left far above 1 here)
                    let c: Vec<&str> = stat(&r, "latekeep_calls").unwrap().split(':').collect();
                    assert_eq!((c.len(), c[0], c[1]), (4, "GND", "k"), "{:?}", c);
                    assert!(c[2].parse::<f64>().unwrap() >= 0.0 && c[3].parse::<f64>().unwrap() >= 0.0, "{:?}", c);
                    assert!(stat(&r, "latekeep_ratio_min").unwrap().parse::<f64>().unwrap() > 1.0, "{:?}", stat(&r, "latekeep_ratio_min"));
                    // 丙5: another via permission than the plan's: planned again
                    s3.nets[g].vias = !s3.nets[g].vias;
                    assert!(!s3.lk_late(g, false));
                    s3.nets[g].vias = !s3.nets[g].vias;
                    assert!(s3.lk_late(g, false));
                    // a strict pass in negotiation re-plans (on the work clock)
                    let t = s3.elapsed();
                    s3.route_many(&mut chk, &[g], true, 0.0);
                    assert_eq!(s3.lk.kept, 1, "{}", path);
                    assert!(s3.elapsed() > t, "{}", path);
                } else {
                    assert_eq!(s3.lk.kept, 0);
                    assert_eq!(s3.rts[g].reason, "time", "{}", path);
                    assert!(s3.open_connections(g) > open, "{} {}", path, s3.open_connections(g));
                }
                // outside negotiation (strict mode, repair, the fix) never
                s3.rip(&mut chk, g);
                s3.deadline = 1e9;
                s3.route_net(&mut chk, g, false, 1.0);
                s3.deadline = s3.elapsed() + 1e-9;
                assert_eq!(s3.lk_late(g, false), cfg.latekeep);
                s3.in_negotiate = false;
                assert!(!s3.lk_late(g, false) && !s3.lk_late(g, true));
            }
        }
    }

    /// LATEKEEP acts on plane-mode nets only: the two-pin signal net S1 records no work and is planned again by a late
    /// negotiation pass, even with a work record forced. Review 丙1's commit-instead-of-replan test (lk_commit_late): only
    /// a plane-mode net with a record, in negotiation, not strict, when the larger of its record and the plan in hand's work
    /// exceeds the time left; a new attempt clears the records; off never.
    #[test]
    fn latekeep_never_non_plane() {
        let (b, pre) = lk_board();
        let mut chk = checker(&b, &pre);
        let mut s3 = s3_lk(&chk, PT_LK);
        let (g, s1) = (ni_of(&s3, 1), ni_of(&s3, 3));
        assert!(s3.pt_mode(g) && !s3.pt_mode(s1));
        s3.in_negotiate = true;
        s3.rip(&mut chk, s1);
        assert!(s3.route_net(&mut chk, s1, false, 1.0));
        assert!(!s3.rts[s1].pieces.is_empty());
        assert_eq!(s3.lk.work[s1], 0.0, "no record for a net not in plane mode");
        s3.lk.work[s1] = 1e9;
        s3.deadline = s3.elapsed() + 1e-9;
        assert!(!s3.lk_late(s1, false));
        let t = s3.elapsed();
        s3.route_many(&mut chk, &[s1], false, 2.0);
        assert_eq!(s3.lk.kept, 0);
        assert!(s3.elapsed() > t, "S1 planned again");
        // 丙1: a ripped plane-mode net whose plan in hand hits fresh copper commits it when there is no time for another
        // plan (its record or the plan in hand's work); never for S1, in strict mode, outside negotiation, with time left
        s3.deadline = 1e9;
        s3.rip(&mut chk, g);
        s3.route_net(&mut chk, g, false, 1.0);
        assert!(s3.lk.work[g] > 0.0);
        s3.rip(&mut chk, g);
        let none = NetRt::default();
        assert!(!s3.lk_commit_late(g, false, &none), "time left");
        s3.deadline = s3.elapsed() + 1e-9;
        assert!(!s3.lk_late(g, false), "no copper: nothing to keep");
        assert!(!s3.lk_commit_late(g, true, &none) && !s3.lk_commit_late(s1, false, &none));
        assert_eq!(s3.lk.committed, 0);
        assert!(s3.lk_commit_late(g, false, &none));
        assert_eq!((s3.lk.committed, s3.lk.kept), (1, 0));
        let big = NetRt { work: 1e9, ..NetRt::default() };
        s3.deadline = s3.elapsed() + 1.0;
        assert!(s3.lk.work[g] < 1.0 && !s3.lk_commit_late(g, false, &none) && s3.lk_commit_late(g, false, &big), "the plan in hand's work counts");
        s3.in_negotiate = false;
        assert!(!s3.lk_commit_late(g, false, &big));
        s3.in_negotiate = true;
        // the attempt's start clears every record: then no net commits early
        s3.lk_reset();
        assert!(s3.lk.work.iter().all(|&w| w == 0.0) && s3.lk.pass_work == 0.0);
        assert!(!s3.lk_commit_late(g, false, &big));
        assert_eq!(s3.lk.committed, 2);
        // off: never
        let chk0 = checker(&b, &pre);
        let mut s0 = s3_lk(&chk0, PT_ON);
        s0.in_negotiate = true;
        s0.deadline = s0.elapsed() + 1e-9;
        assert!(!s0.lk_commit_late(ni_of(&s0, 1), false, &big) && !s0.lk_late(ni_of(&s0, 1), false));
    }

    /// Off identity on the run: LATEKEEP on a board where nothing is late gives the PLANETGT-only run (copper, OPEN, every
    /// STAT but the wall-clock seconds) plus the latekeep_ keys with nothing kept; PLANETGT alone and LATEKEEP without
    /// PLANETGT write no latekeep_ key, the latter is the plain run.
    #[test]
    fn latekeep_off_identity() {
        let (b, pre) = lk_board();
        let det = |r: &Routes| r.stats.iter().filter(|(k, _)| !k.contains("seconds") || k == "seconds_work").cloned().collect::<Vec<_>>();
        let not_lk = |r: &Routes| det(r).into_iter().filter(|(k, _)| !k.starts_with("latekeep_")).collect::<Vec<_>>();
        let (on, pt) = (run_pt(&b, &pre, PT_LK), run_pt(&b, &pre, PT_ON));
        assert_eq!((&on.tracks, &on.vias, &on.open), (&pt.tracks, &pt.vias, &pt.open));
        assert_eq!(not_lk(&on), det(&pt));
        assert_eq!((stat(&on, "latekeep_kept"), stat(&on, "latekeep_nets"), stat(&on, "latekeep_groups")), (Some("0"), Some("0"), Some("0")));
        assert_eq!((stat(&on, "latekeep_defer_committed"), stat(&on, "latekeep_calls"), stat(&on, "latekeep_ratio_min")), (Some("0"), Some("-"), Some("-")));
        assert_eq!(on.stats.iter().filter(|(k, _)| k.starts_with("latekeep_")).count(), 7);
        // next to conflict_nets_after_negotiation
        let i = on.stats.iter().position(|(k, _)| k == "conflict_nets_after_negotiation").unwrap();
        assert_eq!(on.stats[i + 1].0, "latekeep_kept");
        assert!(pt.stats.iter().all(|(k, _)| !k.starts_with("latekeep_")));
        let (alone, plain) = (run_pt(&b, &pre, PtCfg { latekeep: true, ..PtCfg::default() }), run_pt(&b, &pre, PtCfg::default()));
        assert_eq!((&alone.tracks, &alone.vias, &alone.open), (&plain.tracks, &plain.vias, &plain.open));
        assert_eq!(det(&alone), det(&plain));
        assert!(alone.stats.iter().all(|(k, _)| !k.starts_with("latekeep_") && !k.starts_with("planetgt_")));
    }
}
