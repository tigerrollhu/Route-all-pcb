//! PCBR_S3_PLANETGT=1 (rung H; design\H_PLANETGT_DESIGN_20261120.md, its §9 binding, with the P-numbered amendments of
//! design\H_PLANETGT_REVIEW_FABLE.md): a zone net (board kind Z) may connect a pin group by a via into the main body of
//! its own plane instead of by a track to another pin.
//!
//! The plane estimate: per (net, role-P layer) a raster on the S3 lattice grid of the bare-board fill (FILL records),
//! cut by every other net's copper with the checker's fill model (check.rs fill_obstacles; P6): a cell is `core` when
//! its centre is at least rho = min width / 2 inside a fill piece and at least clearance + rho from every cutter, `live`
//! when it is in the fill and outside every knockout. Bodies are 4-connected components of core cells; a live cell off
//! the core belongs to the body of the nearest core cell within rho + one pitch. Anchors (through-hole pads by their
//! thermal spokes or their copper, fixed vias by their land; P8) and the net's fixed copper (opt::topo::NetTopo; P18)
//! join bodies across layers; P(n) is the cluster with the most anchors, else the cluster of the largest body (P7).
//! A plane site is a (position, span) whose via lands where the cell and its neighbours within M_RES cells are core
//! cells of P(n) (P11), statically legal, in no other pin group's pad, cutting no other net's neck and no thermal spoke
//! (P15); it is a source on every routing layer of its span (P3), or for a dogbone centre off the lattice (P12) on the
//! layers where its stub to a lattice node is legal. Off: nothing here runs and every caller's path is the old one.
use super::*;
use crate::geom::PolyH;
use crate::opt::topo::NetTopo;
use std::collections::BTreeMap;

/// tag bit of a plane-site source (P2): the low bits are the index into the net's site table
pub(super) const PLANE_BIT: u32 = 1 << 30;
/// a plane-mode net has fewer pin groups than this, so that its group tags stay below PLANE_BIT (P2)
pub(super) const PT_MAX_GROUPS: usize = 1 << 14;
/// sites lie within this distance of the group's box (§2.5); a group with none looks once up to R_SITE_WIDE (P23)
const R_SITE: i64 = 2_500_000;
const R_SITE_WIDE: i64 = 5_000_000;
/// the K sites of a group: the best two per octant (P23)
const K_PER_OCT: usize = 2;
/// accuracy slack of the site test, in cells (§2.6 a, P11)
const M_RES: i64 = 1;
/// PT_SHARE (P5, §9.4 2): a plane-mode net joins its own copper by track only where that is this much nearer than its
/// nearest usable site
pub(super) const PT_SHARE_NM: i64 = 300_000;
/// at most this many candidate positions of one group get the static tests (bounds the set-up)
const PT_TESTS: usize = 400;
/// first search window of a plane-mode net: the wanted groups' boxes and their sites, plus this (P13)
const PT_LOCAL_NM: i64 = 2_000_000;
/// work clock of the estimate (P19): per raster cell touched, per static checker call of the site generation
const W_PT_CELL: f64 = 4.0e-9;
const W_PT_STATIC: f64 = 3.0e-6;
/// dogbone centres (P12) only for pads whose footprint has another pad within this distance (a ball pitch)
const DOGBONE_MAX: i64 = 1_500_000;
const NOLAB: u32 = u32::MAX;
/// PCBR_S3_ZPOCKET (design\H_ZPOCKET_SEED_FABLE.md §2): pops cap of one pocket search (FAIL_CAP / 10); a component
/// whose search goes over it is open
const ZP_CAP: usize = 300_000;
/// one labelling's searches together: at most this many pops and this share of the time limit on the work clock (the
/// groups not searched by then are in no pocket)
const ZP_BUDGET_POPS: u64 = 20_000_000;
const ZP_BUDGET_FRAC: f64 = 0.05;
/// PCBR_S3_ZPOCKET=2: soft pockets of this many groups or more are seeded
const ZP_SOFT_MIN: usize = 3;
/// a group in no pocket
pub(super) const NOZP: u32 = u32::MAX;

/// The switch and its two values (§9.2 P14, §9.4 2).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct PtCfg {
    /// PCBR_S3_PLANETGT=1
    pub on: bool,
    /// PCBR_S3_PT_FIRST (unset or 1 = on, 0 = off): plane-mode nets sort first in the negotiation order (P14)
    pub first: bool,
    /// PCBR_S3_PT_SHARE_UM (integer um; default PT_SHARE_NM): the premium on a track join, nm (P5)
    pub share_nm: i64,
    /// PCBR_S3_LATEKEEP=1 with PCBR_S3_PLANETGT=1 (false whenever `on` is): detail\latekeep.rs
    pub latekeep: bool,
    /// PCBR_S3_ZPOCKET (design\H_ZPOCKET_SEED_FABLE.md, the director's ruling 11-21; acts only with `on`): 0 off, 1 the
    /// true pockets of the plane-mode nets start every plan as forest seeds, 2 also the soft pockets of ZP_SOFT_MIN
    /// groups or more on nets that cannot complete anyway (zp_label, pt_plan)
    pub zpocket: u8,
}

impl Default for PtCfg {
    fn default() -> Self {
        PtCfg { on: false, first: true, share_nm: PT_SHARE_NM, latekeep: false, zpocket: 0 }
    }
}

impl PtCfg {
    pub fn from_env() -> PtCfg {
        let v = |k: &str| std::env::var(k).ok();
        PtCfg { zpocket: PtCfg::zpocket_of(v("PCBR_S3_ZPOCKET").as_deref()), ..PtCfg::parse(v("PCBR_S3_PLANETGT").as_deref(), v("PCBR_S3_PT_FIRST").as_deref(), v("PCBR_S3_PT_SHARE_UM").as_deref()) }.with_latekeep(v("PCBR_S3_LATEKEEP").as_deref())
    }

    /// PCBR_S3_ZPOCKET as from_env reads it (None = unset): `1` or `2` (trimmed), anything else 0 = off.
    pub fn zpocket_of(v: Option<&str>) -> u8 {
        match v.map(str::trim) {
            Some("1") => 1,
            Some("2") => 2,
            _ => 0,
        }
    }

    /// The three values as from_env reads them (None = unset): on iff `1`; first unless `0`; share an integer >= 0 in um.
    pub fn parse(on: Option<&str>, first: Option<&str>, share_um: Option<&str>) -> PtCfg {
        PtCfg {
            on: on.map_or(false, |s| s.trim() == "1"),
            first: first.map_or(true, |s| s.trim() != "0"),
            share_nm: share_um.and_then(|s| s.trim().parse::<i64>().ok()).filter(|&v| v >= 0).map_or(PT_SHARE_NM, |v| v * 1000),
            latekeep: false,
            zpocket: 0,
        }
    }

    /// PCBR_S3_LATEKEEP as from_env reads it: on iff `1` (trimmed) and PCBR_S3_PLANETGT is on (it acts on plane-mode
    /// nets only, so alone it changes nothing).
    pub fn with_latekeep(self, latekeep: Option<&str>) -> PtCfg {
        PtCfg { latekeep: self.on && latekeep.map_or(false, |s| s.trim() == "1"), ..self }
    }
}

#[derive(Clone, Debug, Default)]
pub(super) struct Bits(Vec<u64>);

impl Bits {
    fn new(n: usize) -> Bits {
        Bits(vec![0; n.div_ceil(64)])
    }
    #[inline]
    fn get(&self, i: usize) -> bool {
        self.0.get(i >> 6).map_or(false, |w| (w >> (i & 63)) & 1 == 1)
    }
    #[inline]
    fn set(&mut self, i: usize) {
        self.0[i >> 6] |= 1u64 << (i & 63);
    }
    fn count(&self) -> usize {
        self.0.iter().map(|w| w.count_ones() as usize).sum()
    }
}

/// The part of a raster the estimate recomputes on new copper.
#[derive(Clone, Debug, Default)]
pub(super) struct RDyn {
    core: Bits,
    live: Bits,
    /// core cells / live cells of a body of P(n)
    pcore: Bits,
    pfill: Bits,
    ncore: usize,
    npcore: usize,
}

/// One (net, plane layer): the cells of the lattice grid window over the net's FILL pieces there.
#[derive(Clone, Debug)]
pub(super) struct Raster {
    net: NetId,
    layer: LayerId,
    ix0: i64,
    iy0: i64,
    w: i64,
    h: i64,
    /// the largest zone clearance and min width / 2 - 1 um over the net's zones with a FILL on the layer (P6, per zone)
    clr: i64,
    rho: i64,
    fill: Bits,
    deep: Bits,
    d: RDyn,
}

impl Raster {
    #[inline]
    fn at(&self, ix: i64, iy: i64) -> Option<usize> {
        let (x, y) = (ix - self.ix0, iy - self.iy0);
        if x < 0 || y < 0 || x >= self.w || y >= self.h {
            None
        } else {
            Some((y * self.w + x) as usize)
        }
    }
    fn n(&self) -> usize {
        (self.w * self.h) as usize
    }
    fn win(&self) -> (i64, i64, i64, i64) {
        (self.ix0, self.iy0, self.ix0 + self.w - 1, self.iy0 + self.h - 1)
    }
}

/// A plane site (P3): via position and span, the group it was made for, its lattice cell, and its source ends (one per
/// routing layer of the span; an off-lattice site's ends carry the stub from the via to the node).
#[derive(Clone, Debug)]
pub(super) struct Site {
    pub p: Pt,
    pub span: SpanId,
    pub lm: LayerSet,
    pub off: bool,
    pub cell: (i64, i64),
    pub ends: Vec<Access>,
}

#[derive(Clone, Debug)]
enum Anchor {
    /// a through-hole pad; per layer with THERMAL records of the net's zones: the test points of its avail spokes
    Pad { pid: PadId, th: Vec<(LayerId, Vec<Pt>)> },
    /// a fixed via of the net: centre, land radius, layers with a land
    Via { p: Pt, r: i64, layers: LayerSet },
}

/// Per S3 net (default for every net that is not a kind-Z net with fill on a plane layer).
#[derive(Clone, Debug, Default)]
pub(super) struct PtNet {
    pub rasters: Vec<usize>,
    /// P(n) exists under the current estimate
    pub has_plane: bool,
    /// plane mode (P1), decided once at set-up
    pub mode: bool,
    /// per group: on the plane through its fixed copper (§2.4), current estimate
    pub joined: Vec<bool>,
    pub sites: Vec<Site>,
    pub gsites: Vec<Vec<u32>>,
    /// per site: the site test holds under the current estimate (P11)
    pub live: Vec<bool>,
    pub noanchor: bool,
    anchors: Vec<(Anchor, usize)>,
    /// per group: the fixed-copper components of its pads
    gcomp: Vec<Vec<usize>>,
    /// per group: 0 has sites or not asked, 1 no body of P(n) within reach, 2 bodies but no core site, 3 core but every
    /// candidate failed the static / own / neck / spoke tests (P20)
    pub nosite: Vec<u8>,
    /// per group: an SMD pad of it has fixed copper of the net (S1e's served balls, S1p's anchors; P20 planetgt_served)
    pub fixed_grp: Vec<bool>,
    /// per group: on the plane at set-up
    pub joined0: Vec<bool>,
    /// land radius of the net's class per span (region-0 VIARULE, 0 = none): the weak test of P10
    land: Vec<i64>,
    /// fixed vias of the net that touch no body of P(n) under the current estimate (P20, read at set-up)
    via_off: usize,
    /// PCBR_FILL_HOLEKO only (empty otherwise): per anchor, on P(n) under the current estimate
    anchor_on: Vec<bool>,
    /// PCBR_S3_ZPOCKET: per group its pocket (index into PlaneGt.zp.pockets) or NOZP; empty when the net has none
    pub zp: Vec<u32>,
    /// PCBR_S3_ZPOCKET: the net's pockets, ascending
    pub zpk: Vec<usize>,
}

/// PCBR_S3_ZPOCKET: one pocket of a plane-mode net (zp_label): pin groups that only reach each other.
#[derive(Debug, Default)]
pub(super) struct ZPocket {
    pub ni: usize,
    /// the groups, ascending
    pub groups: Vec<usize>,
    /// their access counts when labelled (pt_plan skips a pocket one of whose groups has other access now)
    pub acc_n: Vec<usize>,
    /// pops of the search that ran empty
    pub pops: u64,
    /// soft: closed only with vias off (a via leaves it); true pocket otherwise
    pub soft: bool,
    /// plans that seeded it
    pub marks: AtomicU64,
}

/// PCBR_S3_ZPOCKET state and counters (Default: no pocket; off, nothing here is ever filled).
#[derive(Debug, Default)]
pub(super) struct ZpState {
    pub pockets: Vec<ZPocket>,
    /// labellings run; labellings put off because wall_final did not hold (made at the switch: `pending`)
    pub runs: usize,
    pub waits: usize,
    pub pending: bool,
    /// nets labelled (summed over the labellings)
    pub nets: usize,
    /// searches (groups probed), their pops, work-clock and wall seconds
    pub probed: u64,
    pub pops: u64,
    pub work_s: f64,
    pub wall_s: f64,
    /// searches over ZP_CAP (true tier, soft tier); searches run again because the closure took in groups the last one
    /// reached (zp_closure); labellings stopped by the budget
    pub capped: u64,
    pub soft_capped: u64,
    pub regrow: u64,
    pub budget_hit: u64,
    /// components of the labelled nets' own copper on the board (zp_copper): counted outside at their labelling's first
    /// true-tier search (zp_outside), and the others (sources of the groups they touch)
    pub cu_out: u64,
    pub cu_grp: u64,
    /// seeds of the pockets a re-labelling replaced
    pub prior_marks: u64,
    /// pocket uses pt_plan skipped: a group of it connected at the plan's start / with other access than when labelled
    pub skip_conn: AtomicU64,
    pub skip_acc: AtomicU64,
}

/// Counters of one labelling (zp_label / zp_closure).
#[derive(Default)]
struct ZpRun {
    u0: f64,
    work_cap: f64,
    probed: u64,
    pops: u64,
    capped: u64,
    soft_capped: u64,
    regrow: u64,
    budget_hit: bool,
    cu_out: u64,
    cu_grp: u64,
}

/// The checker a labelling works on (zp_label_x): read only (the set-up: no S3 copper on the board), or writable (the
/// switch, phase 1: a labelled net's S3 copper is lifted for its closures, review 甲-1).
pub(super) enum ZpChk<'a> {
    Ro(&'a Checker),
    Rw(&'a mut Checker),
}

impl ZpChk<'_> {
    fn get(&self) -> &Checker {
        match self {
            ZpChk::Ro(c) => c,
            ZpChk::Rw(c) => c,
        }
    }
}

/// What zp_lift took off the board: the net's NetRt, its PCBR_KEEP seed slot, the owner of each of its items.
pub(super) struct ZpHeld {
    rt: NetRt,
    seed: Option<Option<Seed>>,
    owner: Vec<u32>,
}

#[derive(Clone, Debug, Default)]
pub(super) struct PtStats {
    /// the set-up's charge on the work clock (STAT planetgt_setup_work_s)
    pub setup_s: f64,
    /// the set-up's wall time (STAT planetgt_setup_seconds)
    pub setup_wall_s: f64,
    pub neck: usize,
    pub spoke: usize,
    pub fixed_vias_off: usize,
    /// per attempt: P11's dead vias before / after the re-plans, re-plans, re-plans kept
    pub att: Vec<[usize; 4]>,
    pub final_dead: usize,
}

/// PCBR_S3_PLANETGT state of S3 (Default: off, empty).
#[derive(Default)]
pub(super) struct PlaneGt {
    pub cfg: PtCfg,
    pub nets: Vec<PtNet>,
    rasters: Vec<Raster>,
    /// raster ids per board layer (the neck test)
    by_layer: Vec<Vec<usize>>,
    /// avail thermal spokes: (layer, m, t, half width, zone clearance, net), and a 1 mm bucket grid over them
    spokes: Vec<(LayerId, Pt, Pt, i64, i64, NetId)>,
    spoke_grid: HashMap<(LayerId, i64, i64), Vec<u32>>,
    spoke_hw: i64,
    /// span layer masks
    span_lm: Vec<LayerSet>,
    /// the set-up estimate of the plane-mode nets' rasters (restored at the start of every attempt)
    base: Vec<Option<RDyn>>,
    pub st: PtStats,
    /// PCBR_S3_ZPOCKET: pockets and counters (empty with the switch off)
    pub zp: ZpState,
    /// PCBR_FILL_HOLEKO's value (check.rs `Checker::holeko`, set by pt_setup) and the board's hole clearance: the fill
    /// model of raster_cut and of the site filters (pt_neck_ok, pt_spoke_ok)
    hk: u8,
    hc: i64,
    /// PCBR_FILL_HOLEKO, set-up only: the vias whose hole knockout was the larger cut on some raster, and the rasters
    /// with one
    grown: Option<(Vec<ItemId>, usize)>,
    /// PCBR_FILL_HOLEKO: this set-up keeps what the read-out compares (per-anchor anchor_on)
    diag: bool,
    /// PCBR_FILL_HOLEKO: the set-up read-out against the switch-off cut (STAT holeko_*)
    pub(super) hkd: Option<HkDiag>,
}

/// PCBR_FILL_HOLEKO's set-up read-out: the switch-off set-up, off the work clock, against the one S3 runs with.
#[derive(Clone, Debug, Default)]
pub(super) struct HkDiag {
    /// vias whose hole knockout is the larger cut on some raster (distinct), rasters with one
    pub vias_grown: usize,
    pub rasters_grown: usize,
    /// summed over the candidate nets: groups on the plane off and not on / on and not off; anchors (through-hole pads,
    /// fixed vias) on P(n) off and not on / on and not off; sites (position, span) off and not on / on and not off;
    /// groups with a site off and none on; site cells (P11's 3x3 core of P(n), per raster) off and not on / on and not off
    pub groups_unjoined: usize,
    pub groups_joined: usize,
    pub anchors_lost: usize,
    pub anchors_gained: usize,
    pub sites_lost: usize,
    pub sites_new: usize,
    pub groups_siteless: usize,
    pub cells_lost: usize,
    pub cells_new: usize,
    /// the off set-up's planetgt_* counts: mode nets, groups joined, sites, fixed vias off the body, core cells of P(n);
    /// this set-up's core cells of P(n)
    pub off: [usize; 5],
    pub on_pcore: usize,
    /// per net with a change: (name, groups unjoined, anchors lost, sites lost, site cells lost)
    pub nets: Vec<(String, usize, usize, usize, usize)>,
    /// the off set-up's wall time
    pub wall_s: f64,
}

/// The fill knockout radius of a via (land radius rl, copper clearance vclr; drill radius rd, hole clearance hclr) in a
/// zone of clearance zc, as check.rs `Checker::fill_cut` cuts a via with a land on the layer: rl + max(zc, vclr);
/// PCBR_FILL_HOLEKO (`hk`) >= 1: the larger of that and rd + max(zc, hclr, hole clearance hc); 2: + HOLEKO_MARGIN_NM.
#[inline]
pub(super) fn via_ko(hk: u8, rl: i64, vclr: i64, rd: i64, hclr: i64, hc: i64, zc: i64) -> i64 {
    let land = rl + zc.max(vclr);
    if hk == 0 {
        return land;
    }
    let k = land.max(rd + zc.max(hclr).max(hc));
    if hk == 2 {
        k + crate::check::HOLEKO_MARGIN_NM
    } else {
        k
    }
}

impl PlaneGt {
    /// Tests and diagnostics: the cell of net `net`'s raster on `layer` nearest to p: (in the fill, core, live, in P(n)).
    #[cfg(test)]
    pub fn cell_at(&self, lat: &Lattice, net: NetId, layer: LayerId, p: Pt) -> Option<(bool, bool, bool, bool)> {
        let ra = self.rasters.iter().find(|r| r.net == net && r.layer == layer)?;
        let i = ra.at(lat.floor_ix(p.x + lat.pitch / 2), lat.floor_iy(p.y + lat.pitch / 2))?;
        Some((ra.fill.get(i), ra.d.core.get(i), ra.d.live.get(i), ra.d.pfill.get(i)))
    }

    /// Tests: every raster's cut and bodies (core, live, pcore, pfill words), in raster order.
    #[cfg(test)]
    pub fn raster_bits(&self) -> Vec<[Vec<u64>; 4]> {
        self.rasters.iter().map(|r| [r.d.core.0.clone(), r.d.live.0.clone(), r.d.pcore.0.clone(), r.d.pfill.0.clone()]).collect()
    }
}

const SPOKE_CELL: i64 = 1_000_000;

/// One STAT of the switch as one line and one token (FORMAT.md `STAT <key> <value>`; readers split on whitespace and
/// read line by line): any whitespace or control character in the value becomes '_'.
fn stat1(r: &mut Routes, k: &str, v: impl ToString) {
    let v: String = v.to_string().chars().map(|c| if c.is_whitespace() || c.is_control() { '_' } else { c }).collect();
    r.stat(k, if v.is_empty() { "-".to_string() } else { v });
}

/// Tests: stat1's value of `v`.
#[cfg(test)]
pub(super) fn stat1_text(v: &str) -> String {
    let mut r = Routes::new(0, "t");
    stat1(&mut r, "k", v);
    r.stats[0].1.clone()
}

#[inline]
fn ceil_div(a: i64, p: i64) -> i64 {
    -((-a).div_euclid(p))
}

#[inline]
fn dseg(c: Pt, a: Pt, b: Pt) -> f64 {
    let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
    let (px, py) = ((c.x - a.x) as f64, (c.y - a.y) as f64);
    let l2 = dx * dx + dy * dy;
    let t = if l2 > 0.0 { ((px * dx + py * dy) / l2).clamp(0.0, 1.0) } else { 0.0 };
    (px - t * dx).hypot(py - t * dy)
}

/// Every cell of the window (lattice coordinates, inclusive) whose centre lies within t of the segment a-b (a == b: a
/// disc): f(ix, iy, distance). Returns the cells tested (work clock).
fn cells_near_seg(lat: &Lattice, win: (i64, i64, i64, i64), a: Pt, b: Pt, t: f64, f: &mut dyn FnMut(i64, i64, f64)) -> u64 {
    let p = lat.pitch;
    let ti = t.ceil() as i64 + 1;
    let x0 = lat.floor_ix(a.x.min(b.x) - ti).max(win.0);
    let x1 = (lat.floor_ix(a.x.max(b.x) + ti) + 1).min(win.2);
    let y0 = lat.floor_iy(a.y.min(b.y) - ti).max(win.1);
    let y1 = (lat.floor_iy(a.y.max(b.y) + ti) + 1).min(win.3);
    if x0 > x1 || y0 > y1 {
        return 0;
    }
    let mut test = |ix: i64, iy: i64| {
        let d = dseg(lat.pos(ix as u32, iy as u32), a, b);
        if d <= t {
            f(ix, iy, d);
        }
    };
    let cells = (x1 - x0 + 1) * (y1 - y0 + 1);
    if cells <= 4096 {
        for iy in y0..=y1 {
            for ix in x0..=x1 {
                test(ix, iy);
            }
        }
        return cells as u64;
    }
    // long segments: per row (steep) or per column (flat) only the cells of the capsule's cross-section
    let mut n = 0u64;
    let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
    let len = dx.hypot(dy);
    if dy.abs() >= dx.abs() {
        let half = t * len / dy.abs();
        let (lo, hi) = (a.y.min(b.y) as f64, a.y.max(b.y) as f64);
        for iy in y0..=y1 {
            let y = (lat.origin.y + iy * p) as f64;
            let yc = y.clamp(lo, hi);
            let xc = a.x as f64 + (yc - a.y as f64) * dx / dy;
            let c0 = lat.floor_ix((xc - half) as i64 - p).max(x0);
            let c1 = (lat.floor_ix((xc + half) as i64 + p) + 1).min(x1);
            for ix in c0..=c1 {
                test(ix, iy);
                n += 1;
            }
        }
    } else {
        let half = t * len / dx.abs();
        let (lo, hi) = (a.x.min(b.x) as f64, a.x.max(b.x) as f64);
        for ix in x0..=x1 {
            let x = (lat.origin.x + ix * p) as f64;
            let xc = x.clamp(lo, hi);
            let yc = a.y as f64 + (xc - a.x as f64) * dy / dx;
            let c0 = lat.floor_iy((yc - half) as i64 - p).max(y0);
            let c1 = (lat.floor_iy((yc + half) as i64 + p) + 1).min(y1);
            for iy in c0..=c1 {
                test(ix, iy);
                n += 1;
            }
        }
    }
    n
}

/// One FILL piece into a raster's static bits: the cells whose centre the piece holds (scanline, even-odd over its
/// rings) into `fill`, those of them at least rho from every edge of the piece into `deep`. Two same-net pieces that only
/// abut read as two (the strip along the seam is not deep): the safe side. Returns the cells touched.
fn raster_piece(lat: &Lattice, ra: &mut Raster, poly: &PolyH) -> u64 {
    let p = lat.pitch;
    let bb = poly.bbox();
    if bb.is_empty() {
        return 0;
    }
    let px0 = lat.floor_ix(bb.x0).max(ra.ix0);
    let px1 = (lat.floor_ix(bb.x1) + 1).min(ra.ix0 + ra.w - 1);
    let py0 = lat.floor_iy(bb.y0).max(ra.iy0);
    let py1 = (lat.floor_iy(bb.y1) + 1).min(ra.iy0 + ra.h - 1);
    if px0 > px1 || py0 > py1 {
        return 0;
    }
    let (pw, ph) = ((px1 - px0 + 1) as usize, (py1 - py0 + 1) as usize);
    let mut rows: Vec<Vec<f64>> = vec![Vec::new(); ph];
    for (a, b) in poly.edges() {
        if a.y == b.y {
            continue;
        }
        // the edge crosses row y when y lies in [min y, max y)
        let (lo, hi) = (a.y.min(b.y), a.y.max(b.y));
        let r0 = ceil_div(lo - lat.origin.y, p).max(py0);
        let r1 = (ceil_div(hi - lat.origin.y, p) - 1).min(py1);
        for iy in r0..=r1 {
            let y = lat.origin.y + iy * p;
            let x = a.x as f64 + (y - a.y) as f64 * (b.x - a.x) as f64 / (b.y - a.y) as f64;
            rows[(iy - py0) as usize].push(x);
        }
    }
    let mut pf = vec![false; pw * ph];
    let mut units = (pw * ph) as u64;
    for (ry, xs) in rows.iter_mut().enumerate() {
        xs.sort_by(|u, v| u.total_cmp(v));
        for pr in xs.chunks_exact(2) {
            let c0 = ((pr[0] - lat.origin.x as f64) / p as f64).ceil() as i64;
            let c1 = ((pr[1] - lat.origin.x as f64) / p as f64).floor() as i64;
            for ix in c0.max(px0)..=c1.min(px1) {
                pf[ry * pw + (ix - px0) as usize] = true;
            }
        }
    }
    let mut near = vec![false; pw * ph];
    if ra.rho > 0 {
        let rho = ra.rho as f64;
        let win = (px0, py0, px1, py1);
        for (a, b) in poly.edges() {
            units += cells_near_seg(lat, win, a, b, rho, &mut |ix, iy, d| {
                if d < rho {
                    near[(iy - py0) as usize * pw + (ix - px0) as usize] = true;
                }
            });
        }
    }
    for ry in 0..ph {
        for rx in 0..pw {
            let k = ry * pw + rx;
            if pf[k] {
                let i = ((py0 + ry as i64 - ra.iy0) * ra.w + (px0 + rx as i64 - ra.ix0)) as usize;
                ra.fill.set(i);
                if !near[k] {
                    ra.deep.set(i);
                }
            }
        }
    }
    units
}

/// The cutters of a raster (P6, check.rs fill_obstacles): every routed item of another net with copper or a hole on its
/// layer. A cell within (radius + clearance) of a cutter is knocked out (not live), within (radius + clearance + rho) not
/// core. Copper: clearance max(zone clr, item clr); a via with no land on the layer: its hole, max(zone clr, item hclr,
/// hole clearance). PCBR_FILL_HOLEKO value `hk` (check.rs `Checker::fill_cut`): 1, a via with a land is cut by the larger
/// of its land's and its hole's knockout; 2, every cut also grows by HOLEKO_MARGIN_NM. `grown` (set-up only) gets the
/// vias whose hole knockout was the larger. Returns the cells touched.
fn raster_cut(lat: &Lattice, chk: &Checker, ra: &mut Raster, ids: &mut Vec<ItemId>, hk: u8, mut grown: Option<&mut Vec<ItemId>>) -> u64 {
    let b = &chk.board;
    let n = ra.n();
    let (mut ko, mut near) = (Bits::new(n), Bits::new(n));
    let lb = layer_bit(ra.layer);
    let win = ra.win();
    let (p0, p1) = (lat.pos(win.0 as u32, win.1 as u32), lat.pos(win.2 as u32, win.3 as u32));
    let reach = b.max_clr.max(ra.clr).max(b.rules.hole_clearance) + ra.rho + lat.pitch + 1 + if hk == 2 { crate::check::HOLEKO_MARGIN_NM } else { 0 };
    let q = BBox { x0: p0.x, y0: p0.y, x1: p1.x, y1: p1.y }.inflate(reach);
    chk.routed.query(ra.layer, &q, ids);
    let mut units = n as u64;
    let (ix0, iy0, w, rho, zclr, rnet) = (ra.ix0, ra.iy0, ra.w, ra.rho, ra.clr, ra.net);
    for &id in ids.iter() {
        let Some(it) = chk.routed.get(id) else { continue };
        if it.net == rnet && rnet != 0 {
            continue;
        }
        let Some((s, c, g)) = chk.fill_cut(id, it, lb, zclr, hk) else { continue };
        if g {
            if let Some(v) = grown.as_mut() {
                v.push(id);
            }
        }
        let (a, bq, rad) = match s {
            Shape::Circle { c, r } => (c, c, r),
            Shape::Capsule { a, b, r } => (a, b, r),
            _ => continue,
        };
        let t1 = (rad + c) as f64;
        let t2 = t1 + rho as f64;
        units += cells_near_seg(lat, win, a, bq, t2, &mut |ix, iy, d| {
            let i = ((iy - iy0) * w + (ix - ix0)) as usize;
            if d < t2 {
                near.set(i);
            }
            if d < t1 {
                ko.set(i);
            }
        });
    }
    let (mut core, mut live) = (Bits::new(n), Bits::new(n));
    for k in 0..core.0.len() {
        core.0[k] = ra.deep.0[k] & !near.0[k];
        live.0[k] = ra.fill.0[k] & !ko.0[k];
    }
    ra.d.ncore = core.count();
    ra.d.core = core;
    ra.d.live = live;
    units
}

/// Bodies of a raster: 4-connected components of core cells (labels 0..); a live cell off the core gets the label of
/// the nearest core cell within rho + one pitch (P6). Returns (label per cell, core cells per label, cells touched).
fn raster_label(lat: &Lattice, ra: &Raster) -> (Vec<u32>, Vec<usize>, u64) {
    let (w, h) = (ra.w as usize, ra.h as usize);
    let n = w * h;
    let mut lab = vec![NOLAB; n];
    let mut size: Vec<usize> = Vec::new();
    let mut st: Vec<usize> = Vec::new();
    for i0 in 0..n {
        if lab[i0] != NOLAB || !ra.d.core.get(i0) {
            continue;
        }
        let l = size.len() as u32;
        size.push(0);
        lab[i0] = l;
        st.push(i0);
        while let Some(i) = st.pop() {
            size[l as usize] += 1;
            let (x, y) = (i % w, i / w);
            let mut nb = [usize::MAX; 4];
            if x > 0 {
                nb[0] = i - 1;
            }
            if x + 1 < w {
                nb[1] = i + 1;
            }
            if y > 0 {
                nb[2] = i - w;
            }
            if y + 1 < h {
                nb[3] = i + w;
            }
            for j in nb {
                if j != usize::MAX && lab[j] == NOLAB && ra.d.core.get(j) {
                    lab[j] = l;
                    st.push(j);
                }
            }
        }
    }
    let p = lat.pitch;
    let reach = ra.rho + p;
    let rc = reach / p + 1;
    let r2 = reach as i128 * reach as i128;
    let mut units = n as u64;
    let mut att: Vec<(usize, u32)> = Vec::new();
    for i in 0..n {
        if !ra.d.live.get(i) || ra.d.core.get(i) {
            continue;
        }
        let (x, y) = ((i % w) as i64, (i / w) as i64);
        let mut best: Option<(i128, u32)> = None;
        for dy in -rc..=rc {
            for dx in -rc..=rc {
                let (xx, yy) = (x + dx, y + dy);
                if xx < 0 || yy < 0 || xx >= w as i64 || yy >= h as i64 {
                    continue;
                }
                units += 1;
                let d2 = (dx * dx + dy * dy) as i128 * (p as i128 * p as i128);
                if d2 > r2 {
                    continue;
                }
                let j = yy as usize * w + xx as usize;
                if ra.d.core.get(j) && best.map_or(true, |b| (d2, lab[j]) < b) {
                    best = Some((d2, lab[j]));
                }
            }
        }
        if let Some((_, l)) = best {
            att.push((i, l));
        }
    }
    for (i, l) in att {
        lab[i] = l;
    }
    (lab, size, units)
}

struct Uf(Vec<usize>);

impl Uf {
    fn find(&mut self, a: usize) -> usize {
        let mut r = a;
        while self.0[r] != r {
            r = self.0[r];
        }
        let mut x = a;
        while self.0[x] != r {
            let nx = self.0[x];
            self.0[x] = r;
            x = nx;
        }
        r
    }
    fn union(&mut self, a: usize, b: usize) {
        let (ra, rb) = (self.find(a), self.find(b));
        if ra != rb {
            self.0[ra] = rb;
        }
    }
}

/// The site cell and its neighbours within M_RES cells are core cells of P(n) on this raster (P11).
fn core3(ra: &Raster, (ix, iy): (i64, i64)) -> bool {
    for dy in -M_RES..=M_RES {
        for dx in -M_RES..=M_RES {
            match ra.at(ix + dx, iy + dy) {
                Some(i) if ra.d.pcore.get(i) => {}
                _ => return false,
            }
        }
    }
    true
}

/// PCBR_S3_ZPOCKET: the lattice nodes on layer l next to copper of radius r round point p (within r + one pitch of p,
/// inside the grid), into `out`. Nothing for a layer the lattice does not have.
pub(super) fn zp_near(lat: &Lattice, l: LayerId, p: Pt, r: i64, out: &mut Vec<u32>) {
    if l >= lat.nl {
        return;
    }
    let d = r.max(0) + lat.pitch;
    for iy in lat.floor_iy(p.y - d)..=lat.floor_iy(p.y + d) {
        for ix in lat.floor_ix(p.x - d)..=lat.floor_ix(p.x + d) {
            if !lat.valid(ix, iy) {
                continue;
            }
            let q = lat.pos(ix as u32, iy as u32);
            if ((q.x - p.x) as f64).hypot((q.y - p.y) as f64) <= d as f64 {
                out.push(lat.node(l, ix as u32, iy as u32));
            }
        }
    }
}

/// PCBR_S3_ZPOCKET: is an own-copper component touching groups `gs` outside (zp_outside)? Yes when it touches no group,
/// a group labelled open, or a group not asked (no access or no endpoint) that is not skipped.
pub(super) fn zp_cu_outside(gs: &[usize], lab: &[u8], skip: &[bool]) -> bool {
    gs.is_empty() || gs.iter().any(|&g| lab[g] == 1 || (lab[g] == 3 && !skip[g]))
}

/// Own-net hole-to-hole of a via (net, span, p) against the plan's vias (the test of via_eval_x).
pub(super) fn pt_h2h(chk: &Checker, net: NetId, span: SpanId, p: Pt, own_vias: &[(Pt, SpanId, i64, i64)]) -> bool {
    if own_vias.is_empty() {
        return false;
    }
    let bd = &chk.board;
    let Some(rule) = chk.via_rule(net, span, p) else { return false };
    let r1 = ceil_half(chk.via_pad_r(net, span, p, rule).1);
    let sp = &bd.spans[span as usize];
    for &(q, s2, r2, h2) in own_vias {
        let t = rule.h2h.max(h2) - bd.rules.eps + r1 + r2;
        if t <= 0 || (p.x - q.x).abs() >= t || (p.y - q.y).abs() >= t {
            continue;
        }
        let o = &bd.spans[s2 as usize];
        if q == p && (o.bot == sp.top || o.top == sp.bot) {
            continue;
        }
        let (dx, dy) = ((p.x - q.x) as i128, (p.y - q.y) as i128);
        if dx * dx + dy * dy < (t as i128) * (t as i128) {
            return true;
        }
    }
    false
}

/// Price of a site in one plan (routed copper is constant while a net is planned): the via's routed conflicts (the
/// code of via_eval_x, both branches; None = hard, e.g. a fixed own-net via within hole-to-hole) and per end its stub's.
pub(super) type SitePrice = Option<(u16, Vec<Option<u16>>)>;

impl S3 {
    /// The switch is on and net ni is in plane mode (P1).
    #[inline]
    pub(super) fn pt_mode(&self, ni: usize) -> bool {
        self.pt.cfg.on && self.pt.nets.get(ni).map_or(false, |p| p.mode)
    }

    /// P14: net ni sorts as a plane net does (plane mode and PCBR_S3_PT_FIRST not 0).
    #[inline]
    pub(super) fn pt_first(&self, ni: usize) -> bool {
        self.pt.cfg.first && self.pt_mode(ni)
    }

    /// The negotiation sort key of net ni (plane nets first; P14 adds the plane-mode nets).
    pub(super) fn order_key(&self, ni: usize) -> (bool, i64, usize) {
        (!(self.nets[ni].plane || self.pt_first(ni)), self.nets[ni].hp, ni)
    }

    /// P10's weak test: a via of net ni at p on `span` touches a body of P(n) (its land holds a live cell of P(n), or the
    /// nearest cell when the land holds no cell centre).
    pub(super) fn pt_on_plane(&self, ni: usize, p: Pt, span: SpanId) -> bool {
        let Some(pn) = self.pt.nets.get(ni) else { return false };
        if !pn.has_plane {
            return false;
        }
        let lm = self.pt.span_lm.get(span as usize).copied().unwrap_or(0);
        let r = pn.land.get(span as usize).copied().unwrap_or(0);
        if r <= 0 {
            return false;
        }
        let t = (r as f64).max(self.lat.pitch as f64 * 0.71);
        for &ri in &pn.rasters {
            let ra = &self.pt.rasters[ri];
            if lm & layer_bit(ra.layer) == 0 {
                continue;
            }
            let mut hit = false;
            cells_near_seg(&self.lat, ra.win(), p, p, t, &mut |ix, iy, _| {
                if let Some(i) = ra.at(ix, iy) {
                    if ra.d.pfill.get(i) {
                        hit = true;
                    }
                }
            });
            if hit {
                return true;
            }
        }
        false
    }

    /// The site test (P11) of site s of net ni under the current estimate.
    fn pt_site_ok(&self, ni: usize, s: &Site) -> bool {
        let pn = &self.pt.nets[ni];
        pn.rasters.iter().any(|&ri| {
            let ra = &self.pt.rasters[ri];
            s.lm & layer_bit(ra.layer) != 0 && core3(ra, s.cell)
        })
    }

    /// Bodies an anchor touches (weak test, P8), as global labels (offs[k] + label of raster k).
    fn pt_touch(&self, chk: &Checker, rs: &[usize], labs: &[Vec<u32>], offs: &[u32], a: &Anchor) -> (Vec<u32>, u64) {
        let lat = &self.lat;
        let p = lat.pitch;
        let b = &chk.board;
        let mut out: Vec<u32> = Vec::new();
        let mut units = 0u64;
        for (k, &ri) in rs.iter().enumerate() {
            let ra = &self.pt.rasters[ri];
            let lb = layer_bit(ra.layer);
            let mut add = |i: usize| {
                let l = labs[k][i];
                if l != NOLAB {
                    let g = offs[k] + l;
                    if !out.contains(&g) {
                        out.push(g);
                    }
                }
            };
            match a {
                Anchor::Via { p: c, r, layers } => {
                    if layers & lb == 0 {
                        continue;
                    }
                    let t = (*r as f64).max(p as f64 * 0.71);
                    units += cells_near_seg(lat, ra.win(), *c, *c, t, &mut |ix, iy, _| {
                        if let Some(i) = ra.at(ix, iy) {
                            add(i);
                        }
                    });
                }
                Anchor::Pad { pid, th } => {
                    if let Some((_, ts)) = th.iter().find(|x| x.0 == ra.layer) {
                        // thermal: a live cell of the body within one pitch of a spoke's test point
                        for &t in ts {
                            units += cells_near_seg(lat, ra.win(), t, t, p as f64, &mut |ix, iy, _| {
                                if let Some(i) = ra.at(ix, iy) {
                                    add(i);
                                }
                            });
                        }
                    } else {
                        // solid: the pad copper on the layer overlaps a live cell of the body
                        for &sid in &b.pads[*pid as usize].cu {
                            let s = &b.statics[sid as usize];
                            if s.layers & lb == 0 {
                                continue;
                            }
                            let bb = s.shape.bbox().inflate(p / 2 + 1);
                            let (x0, y0) = (lat.floor_ix(bb.x0).max(ra.ix0), lat.floor_iy(bb.y0).max(ra.iy0));
                            let (x1, y1) = ((lat.floor_ix(bb.x1) + 1).min(ra.ix0 + ra.w - 1), (lat.floor_iy(bb.y1) + 1).min(ra.iy0 + ra.h - 1));
                            for iy in y0..=y1 {
                                for ix in x0..=x1 {
                                    units += 1;
                                    let c = lat.pos(ix as u32, iy as u32);
                                    if !shape_ge(&Shape::Circle { c, r: 0 }, &s.shape, p / 2 + 1) {
                                        add(ra.at(ix, iy).unwrap());
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        (out, units)
    }

    /// The estimate of net ni on the committed copper (P6, P7, P8, P18): its rasters' cuts and bodies, P(n), the groups
    /// on the plane and the live bits of its sites. Returns the cells touched.
    fn pt_estimate_net(&mut self, chk: &Checker, ni: usize, ids: &mut Vec<ItemId>) -> u64 {
        let rs = self.pt.nets[ni].rasters.clone();
        let mut units = 0u64;
        let hk = self.pt.hk;
        let mut gv = self.pt.grown.take();
        for &ri in &rs {
            let n0 = gv.as_ref().map_or(0, |g| g.0.len());
            units += raster_cut(&self.lat, chk, &mut self.pt.rasters[ri], ids, hk, gv.as_mut().map(|g| &mut g.0));
            if let Some(g) = gv.as_mut() {
                g.1 += (g.0.len() > n0) as usize;
            }
        }
        self.pt.grown = gv;
        let mut labs: Vec<Vec<u32>> = Vec::with_capacity(rs.len());
        let mut offs: Vec<u32> = Vec::with_capacity(rs.len());
        let mut sizes: Vec<usize> = Vec::new();
        for &ri in &rs {
            let (l, s, u) = raster_label(&self.lat, &self.pt.rasters[ri]);
            units += u;
            offs.push(sizes.len() as u32);
            sizes.extend(s);
            labs.push(l);
        }
        let nl = sizes.len();
        let mut uf = Uf((0..nl).collect());
        let anchors = self.pt.nets[ni].anchors.clone();
        let mut atouch: Vec<Option<u32>> = vec![None; anchors.len()];
        let mut comp_lab: HashMap<usize, u32> = HashMap::new();
        for (ai, (a, comp)) in anchors.iter().enumerate() {
            let (t, u) = self.pt_touch(chk, &rs, &labs, &offs, a);
            units += u;
            let Some(&f) = t.first() else { continue };
            for &x in &t[1..] {
                uf.union(f as usize, x as usize);
            }
            atouch[ai] = Some(f);
            // anchors joined by the net's fixed copper join their bodies
            match comp_lab.get(comp) {
                Some(&c) => uf.union(c as usize, f as usize),
                None => {
                    comp_lab.insert(*comp, f);
                }
            }
        }
        let mut acnt = vec![0usize; nl];
        let mut ccnt = vec![0usize; nl];
        for f in atouch.iter().flatten() {
            let r = uf.find(*f as usize);
            acnt[r] += 1;
        }
        for l in 0..nl {
            let r = uf.find(l);
            ccnt[r] += sizes[l];
        }
        let any_anchor = acnt.iter().any(|&c| c > 0);
        let proot: Option<usize> = if nl == 0 {
            None
        } else if any_anchor {
            (0..nl).filter(|&l| uf.0[l] == l).max_by_key(|&l| (acnt[l], ccnt[l], std::cmp::Reverse(l)))
        } else {
            (0..nl).max_by_key(|&l| (sizes[l], std::cmp::Reverse(l))).map(|l| uf.find(l))
        };
        for (k, &ri) in rs.iter().enumerate() {
            let n = self.pt.rasters[ri].n();
            let (mut pc, mut pf) = (Bits::new(n), Bits::new(n));
            let mut npc = 0usize;
            if let Some(pr) = proot {
                for i in 0..n {
                    let l = labs[k][i];
                    if l != NOLAB && uf.find((offs[k] + l) as usize) == pr {
                        pf.set(i);
                        if self.pt.rasters[ri].d.core.get(i) {
                            pc.set(i);
                            npc += 1;
                        }
                    }
                }
            }
            units += n as u64;
            let ra = &mut self.pt.rasters[ri];
            ra.d.pcore = pc;
            ra.d.pfill = pf;
            ra.d.npcore = npc;
        }
        // groups on the plane: their fixed copper reaches an anchor of P(n) (§2.4, P18)
        let mut reached: HashSet<usize> = HashSet::new();
        let mut via_on = 0usize;
        if let Some(pr) = proot {
            for (ai, f) in atouch.iter().enumerate() {
                if let Some(f) = f {
                    if uf.find(*f as usize) == pr {
                        reached.insert(anchors[ai].1);
                        via_on += matches!(anchors[ai].0, Anchor::Via { .. }) as usize;
                    }
                }
            }
        }
        // PCBR_FILL_HOLEKO (its set-up read-out only): per anchor, on P(n)
        let anchor_on: Vec<bool> = if self.pt.diag { atouch.iter().map(|f| f.is_some_and(|f| Some(uf.find(f as usize)) == proot)).collect() } else { Vec::new() };
        {
            let pn = &mut self.pt.nets[ni];
            pn.anchor_on = anchor_on;
            pn.has_plane = proot.is_some();
            pn.noanchor = !any_anchor;
            pn.via_off = anchors.iter().filter(|a| matches!(a.0, Anchor::Via { .. })).count() - via_on;
            let has = pn.has_plane;
            pn.joined = pn.gcomp.iter().map(|cs| has && cs.iter().any(|c| reached.contains(c))).collect();
        }
        let live: Vec<bool> = self.pt.nets[ni].sites.iter().map(|s| self.pt_site_ok(ni, s)).collect();
        self.pt.nets[ni].live = live;
        units
    }

    /// The other nets' necks (P15): a via at q with land diameter `dia` and copper clearance `vclr` (drill `drill`, hole
    /// clearance `hclr`: PCBR_FILL_HOLEKO's cut, via_ko) on the layers `lm`.
    /// Per raster of another net on such a layer whose core the via's cut disc reaches: the ring of cells just outside
    /// the disc must be all core or one arc of core cells; two arcs or more = the via would split that plane locally.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn pt_neck_ok(&self, net: NetId, q: Pt, lm: LayerSet, dia: i64, vclr: i64, drill: i64, hclr: i64) -> bool {
        let lat = &self.lat;
        let p = lat.pitch as f64;
        for (l, rl) in self.pt.by_layer.iter().enumerate() {
            if lm & layer_bit(l as LayerId) == 0 {
                continue;
            }
            for &ri in rl {
                let ra = &self.pt.rasters[ri];
                if ra.net == net {
                    continue;
                }
                let rr = (via_ko(self.pt.hk, ceil_half(dia), vclr, ceil_half(drill), hclr, self.pt.hc, ra.clr) + ra.rho) as f64;
                let mut hit = false;
                let mut ring: Vec<(f64, bool)> = Vec::new();
                cells_near_seg(lat, ra.win(), q, q, rr + 1.5 * p, &mut |ix, iy, d| {
                    let Some(i) = ra.at(ix, iy) else { return };
                    let c = ra.d.core.get(i);
                    if d < rr {
                        hit |= c;
                    } else {
                        let pp = lat.pos(ix as u32, iy as u32);
                        ring.push((((pp.y - q.y) as f64).atan2((pp.x - q.x) as f64), c));
                    }
                });
                if !hit || ring.is_empty() {
                    continue;
                }
                ring.sort_by(|a, b| a.0.total_cmp(&b.0));
                let m = ring.len();
                let arcs = (0..m).filter(|&k| ring[k].1 && !ring[(k + m - 1) % m].1).count();
                if arcs >= 2 {
                    return false;
                }
            }
        }
        true
    }

    /// The spoke filter (P15): the via's cut on a layer of `lm` (land grown by max(zone clr, via clr); PCBR_FILL_HOLEKO:
    /// via_ko with its drill and hole clearance) touches no avail spoke corridor m-t of another net's THERMAL record
    /// (relation 8; the rule S1e keeps, escape.rs).
    #[allow(clippy::too_many_arguments)]
    fn pt_spoke_ok(&self, net: NetId, q: Pt, lm: LayerSet, dia: i64, vclr: i64, drill: i64, hclr: i64, max_clr: i64) -> bool {
        if self.pt.spokes.is_empty() {
            return true;
        }
        let rl = ceil_half(dia);
        let (hk, rd, hc) = (self.pt.hk, ceil_half(drill), self.pt.hc);
        let reach = if hk == 0 {
            rl + max_clr.max(vclr) + self.pt.spoke_hw + 1
        } else {
            rl.max(rd) + max_clr.max(vclr).max(hclr).max(hc) + self.pt.spoke_hw + 1 + if hk == 2 { crate::check::HOLEKO_MARGIN_NM } else { 0 }
        };
        let (c0, c1) = ((q.x - reach).div_euclid(SPOKE_CELL), (q.x + reach).div_euclid(SPOKE_CELL));
        let (r0, r1) = ((q.y - reach).div_euclid(SPOKE_CELL), (q.y + reach).div_euclid(SPOKE_CELL));
        for l in 0..64 as LayerId {
            if lm & layer_bit(l) == 0 {
                continue;
            }
            for cy in r0..=r1 {
                for cx in c0..=c1 {
                    let Some(v) = self.pt.spoke_grid.get(&(l, cx, cy)) else { continue };
                    for &k in v {
                        let (_, m, t, hw, zc, sn) = self.pt.spokes[k as usize];
                        if sn == net {
                            continue;
                        }
                        if dseg(q, m, t) < (via_ko(hk, rl, vclr, rd, hclr, hc, zc) + hw) as f64 {
                            return false;
                        }
                    }
                }
            }
        }
        true
    }

    /// The static sites of group gi of plane net ni (§2.5 with P3, P11, P12, P15, P23): candidates are the lattice cells
    /// within R_SITE of the group's box and the dogbone centres of its pads; the K kept are the nearest two per octant
    /// (octile distance to the group's box) that pass the site test, the span rule, the own-pad test, the static test,
    /// the neck and spoke filters, and have at least one source end. None within R_SITE: once up to R_SITE_WIDE.
    /// Returns (sites, nosite reason, static calls, neck rejects, spoke rejects).
    #[allow(clippy::too_many_arguments)]
    fn pt_gen_sites(&self, chk: &Checker, ni: usize, gi: usize, padgrid: &HashMap<(i64, i64), Vec<(StaticId, usize)>>, fp_pads: &HashMap<FpId, Vec<PadId>>, vcache: &mut HashMap<(SpanId, u32), bool>) -> (Vec<Site>, u8, u64, usize, usize) {
        let b = &chk.board;
        let lat = &self.lat;
        let p = lat.pitch;
        let info = &self.nets[ni];
        let net = info.net;
        let g = &info.groups[gi];
        let pn = &self.pt.nets[ni];
        let bx = g.bx;
        let (cx2, cy2) = (bx.0 + bx.2, bx.1 + bx.3);
        let vmask: LayerSet = info.vlayers.iter().fold(0, |m, &l| m | layer_bit(l));
        let mut spans: Vec<(SpanId, LayerSet)> = (0..b.spans.len()).map(|s| (s as SpanId, self.pt.span_lm[s])).collect();
        spans.sort_by_key(|&(s, m)| (m.count_ones(), s));
        let octant = |ix: i64, iy: i64| -> usize {
            let (dx, dy) = ((2 * ix - cx2) as f64, (2 * iy - cy2) as f64);
            ((dy.atan2(dx) / std::f64::consts::FRAC_PI_4).floor() as i64).rem_euclid(8) as usize
        };
        let dist = |ix: i64, iy: i64| -> i64 {
            let dx = (bx.0 - ix).max(ix - bx.2).max(0);
            let dy = (bx.1 - iy).max(iy - bx.3).max(0);
            dx.max(dy) * 5 + dx.min(dy) * 2
        };
        // per cell: the plane layers (rasters of P(n)) where the site test holds, and whether a body is there at all
        let layer_mask = |cell: (i64, i64)| -> (LayerSet, bool) {
            let mut m = 0;
            let mut body = false;
            for &ri in &pn.rasters {
                let ra = &self.pt.rasters[ri];
                if let Some(i) = ra.at(cell.0, cell.1) {
                    body |= ra.d.pfill.get(i);
                }
                if core3(ra, cell) {
                    m |= layer_bit(ra.layer);
                }
            }
            (m, body)
        };
        let (mut statics, mut nneck, mut nspoke) = (0u64, 0usize, 0usize);
        let (mut seen_body, mut seen_core) = (false, false);
        let mut out: Vec<Site> = Vec::new();
        let mut per_oct = [0usize; 8];
        let mut tests = 0usize;
        for (pass, rad) in [R_SITE, R_SITE_WIDE].into_iter().enumerate() {
            let rc = rad / p + 1;
            let r_done = R_SITE / p + 1;
            // (distance, octant, ix, iy, off-lattice point, plane layers)
            let mut cands: Vec<(i64, usize, i64, i64, Option<Pt>, LayerSet)> = Vec::new();
            for iy in (bx.1 - rc).max(0)..=(bx.3 + rc).min(lat.ny as i64 - 1) {
                for ix in (bx.0 - rc).max(0)..=(bx.2 + rc).min(lat.nx as i64 - 1) {
                    let cheb = (bx.0 - ix).max(ix - bx.2).max(0).max((bx.1 - iy).max(iy - bx.3).max(0));
                    if pass == 1 && cheb <= r_done {
                        continue;
                    }
                    let (m, body) = layer_mask((ix, iy));
                    seen_body |= body;
                    if m == 0 {
                        continue;
                    }
                    seen_core = true;
                    cands.push((dist(ix, iy), octant(ix, iy), ix, iy, None, m));
                }
            }
            if pass == 0 {
                // P12: the four dogbone centres of each pad on its footprint's grid (off the lattice only)
                for &pid in &g.pads {
                    let pad = &b.pads[pid as usize];
                    if pad.attr == PadAttr::Pth {
                        continue;
                    }
                    let Some(list) = fp_pads.get(&pad.fp) else { continue };
                    let nn = list.iter().filter(|&&o| o != pid).map(|&o| b.pads[o as usize].pos).min_by_key(|o| ((o.x - pad.pos.x) as i128 * (o.x - pad.pos.x) as i128 + (o.y - pad.pos.y) as i128 * (o.y - pad.pos.y) as i128, o.x, o.y));
                    let Some(o) = nn else { continue };
                    let (dx, dy) = (o.x - pad.pos.x, o.y - pad.pos.y);
                    if (dx as f64).hypot(dy as f64) > DOGBONE_MAX as f64 {
                        continue;
                    }
                    for (sa, sb) in [(1i64, 1i64), (1, -1), (-1, 1), (-1, -1)] {
                        // pos + (sa u + sb v) / 2 with u = (dx, dy), v = (-dy, dx)
                        let q = Pt::new(pad.pos.x + (sa * dx - sb * dy) / 2, pad.pos.y + (sa * dy + sb * dx) / 2);
                        if lat.on_lattice(q) {
                            continue;
                        }
                        let cell = (lat.floor_ix(q.x + p / 2), lat.floor_iy(q.y + p / 2));
                        if !lat.valid(cell.0, cell.1) {
                            continue;
                        }
                        let (m, body) = layer_mask(cell);
                        seen_body |= body;
                        if m == 0 {
                            continue;
                        }
                        seen_core = true;
                        cands.push((dist(cell.0, cell.1), octant(cell.0, cell.1), cell.0, cell.1, Some(q), m));
                    }
                }
            }
            cands.sort();
            cands.dedup();
            for (_, oct, ix, iy, off, m) in cands {
                if per_oct[oct] >= K_PER_OCT {
                    continue;
                }
                if tests >= PT_TESTS {
                    break;
                }
                tests += 1;
                let q = off.unwrap_or_else(|| lat.pos(ix as u32, iy as u32));
                // the smallest span with a via rule that covers a routing layer of the net and a plane layer passing the test
                let Some(&(span, lm)) = spans.iter().find(|&&(s, lm)| lm & vmask != 0 && lm & m != 0 && chk.via_rule(net, s, q).is_some()) else { continue };
                let rule = chk.via_rule(net, span, q).unwrap();
                let (vdia, vdrill) = chk.via_pad_r(net, span, q, rule);   // PCBR_S3_VIAMIN (off: the row's)
                let land = Shape::Circle { c: q, r: ceil_half(vdia) };
                // (own) not in another pin group's pad of the net
                let lb = land.bbox();
                let mut own_hit = false;
                'pg: for gy in lb.y0.div_euclid(SPOKE_CELL)..=lb.y1.div_euclid(SPOKE_CELL) {
                    for gx in lb.x0.div_euclid(SPOKE_CELL)..=lb.x1.div_euclid(SPOKE_CELL) {
                        let Some(v) = padgrid.get(&(gx, gy)) else { continue };
                        for &(sid, og) in v {
                            if og != gi && b.statics[sid as usize].layers & lm != 0 && !shape_ge(&land, &b.statics[sid as usize].shape, 0) {
                                own_hit = true;
                                break 'pg;
                            }
                        }
                    }
                }
                if own_hit {
                    continue;
                }
                // static legality (no via-in-pad unless allowed, no static conflict)
                let ok = if off.is_none() {
                    let xy = (iy as u32) * lat.nx + ix as u32;
                    *vcache.entry((span, xy)).or_insert_with(|| {
                        statics += 1;
                        chk.via_static_ok(span, q, net)
                    })
                } else {
                    statics += 1;
                    chk.via_static_ok(span, q, net)
                };
                if !ok {
                    continue;
                }
                // PCBR_DRCFIX (with this switch): no site where a fixed via of the net already has a drill that KiCad
                // calls co-located (holes_co_located): the site via would stack a second drill on it. Not offered
                // rather than reused (a fixed via that touches P(n) is an anchor: the group its copper reaches is on
                // the plane already, §2.4)
                let fv = self.fvias.get(ni).map(|v| v.as_slice()).unwrap_or(&[]);
                if !fv.is_empty() {
                    let sp = &b.spans[span as usize];
                    // (and, H19, none closer than hole-to-hole to one: KiCad's hole_to_hole whatever the nets)
                    if chk.coloc_same_net(net, span, q, sp.top, sp.bot, Some(fv)).is_some() || chk.same_net_h2h(net, span, q, fv) {
                        continue;
                    }
                }
                if !self.pt_neck_ok(net, q, lm, vdia, rule.clr, vdrill, rule.hclr) {
                    nneck += 1;
                    continue;
                }
                if !self.pt_spoke_ok(net, q, lm, vdia, rule.clr, vdrill, rule.hclr, b.max_clr) {
                    nspoke += 1;
                    continue;
                }
                let mut ends: Vec<Access> = Vec::new();
                for &l in &info.vlayers {
                    if lm & layer_bit(l) == 0 {
                        continue;
                    }
                    let profs: Vec<ProfId> = [info.prof[l as usize], info.neck[l as usize]].iter().flatten().copied().collect();
                    let Some(&p0) = profs.first() else { continue };
                    if off.is_none() {
                        ends.push(Access { node: lat.node(l, ix as u32, iy as u32), cost: 0.0, segs: Vec::new(), prof: p0 });
                        continue;
                    }
                    // the stub from the dogbone centre to one of the four lattice nodes around it, cheapest legal first
                    let mut opts: Vec<(f32, u32, Vec<(Pt, Pt)>, ProfId)> = Vec::new();
                    let (fx, fy) = (lat.floor_ix(q.x), lat.floor_iy(q.y));
                    for (nx, ny) in [(fx, fy), (fx + 1, fy), (fx, fy + 1), (fx + 1, fy + 1)] {
                        if !lat.valid(nx, ny) {
                            continue;
                        }
                        let np = lat.pos(nx as u32, ny as u32);
                        for (pk, &pf) in profs.iter().enumerate() {
                            for diag_first in [false, true] {
                                let segs = dogleg(q, np, diag_first);
                                if segs.is_empty() {
                                    continue;
                                }
                                let len: f64 = segs.iter().map(|&(a, bq)| crate::length::seg_len(a, bq)).sum();
                                let cost = (len / p as f64) as f32 + 0.2 + if segs.len() > 1 { 0.3 } else { 0.0 } + pk as f32 * 1e-3;
                                opts.push((cost, lat.node(l, nx as u32, ny as u32), segs, pf));
                            }
                        }
                    }
                    opts.sort_by(|a, bb| a.0.total_cmp(&bb.0).then(a.1.cmp(&bb.1)));
                    for (cost, node, segs, pf) in opts {
                        statics += segs.len() as u64;
                        if segs.iter().all(|&(a, bq)| chk.segment_static_ok(pf, l, a, bq, net)) {
                            ends.push(Access { node, cost, segs, prof: pf });
                            break;
                        }
                    }
                }
                if ends.is_empty() {
                    continue;
                }
                per_oct[oct] += 1;
                out.push(Site { p: q, span, lm, off: off.is_some(), cell: (ix, iy), ends });
            }
            if !out.is_empty() {
                break;
            }
        }
        let why = if !out.is_empty() {
            0
        } else if !seen_body {
            1
        } else if !seen_core {
            2
        } else {
            3
        };
        (out, why, statics, nneck, nspoke)
    }

    /// PCBR_S3_PLANETGT set-up (once per run, fixed copper only): rasters, anchors, the estimate, sites, plane mode.
    /// On the work clock by cells touched and static calls (P19). Only kind-Z nets this S3 run routes are planned for
    /// (S3R's rounds route no zone net: nothing is rastered there). PCBR_FILL_HOLEKO on: first the same set-up with the
    /// switch-off cut, off the work clock (S3's clock and state afterwards are as if it had not run), kept only for the
    /// read-out (pt_hk_diag, STAT holeko_*); then the set-up S3 runs with, under the switch's cut.
    pub(super) fn pt_setup(&mut self, chk: &Checker) {
        let hk = chk.holeko();
        if hk == 0 {
            self.pt_setup_cut(chk, 0, false);
            return;
        }
        let t = std::time::Instant::now();
        let (cfg, vt) = (self.pt.cfg, self.vt);
        self.pt_setup_cut(chk, 0, true);
        let off = std::mem::replace(&mut self.pt, PlaneGt { cfg, ..PlaneGt::default() });
        self.vt = vt;
        let wall_s = t.elapsed().as_secs_f64();
        self.pt.grown = Some((Vec::new(), 0));
        self.pt_setup_cut(chk, hk, true);
        let grown = self.pt.grown.take().unwrap_or_default();
        let d = self.pt_hk_diag(chk, &off, grown, wall_s);
        self.pt.hkd = Some(d);
    }

    /// pt_setup under PCBR_FILL_HOLEKO cut `hk`; `diag`: keep what the switch's read-out compares (anchor_on).
    fn pt_setup_cut(&mut self, chk: &Checker, hk: u8, diag: bool) {
        let t_setup = std::time::Instant::now();
        let b = &chk.board;
        self.pt.hk = hk;
        self.pt.hc = b.rules.hole_clearance;
        self.pt.diag = diag;
        let lat = self.lat.clone();
        let nn = self.nets.len();
        self.pt.nets = vec![PtNet::default(); nn];
        self.pt.by_layer = vec![Vec::new(); b.layers.len()];
        self.pt.span_lm = b.spans.iter().map(|s| s.layers()).collect();
        let mut units = 0u64;
        let mut statics = 0u64;
        // (net, plane layer) -> zones with a FILL there (role P only: v1 has no signal-layer pours, §2.1)
        let mut pairs: BTreeMap<(NetId, LayerId), Vec<usize>> = BTreeMap::new();
        for (zi, z) in b.zones.iter().enumerate() {
            if z.net == 0 {
                continue;
            }
            for (l, _) in &z.fills {
                if b.layers.get(*l as usize).map_or(false, |la| la.role == 'P') {
                    let e = pairs.entry((z.net, *l)).or_default();
                    if !e.contains(&zi) {
                        e.push(zi);
                    }
                }
            }
        }
        let cand: Vec<usize> = (0..nn).filter(|&ni| b.nets[self.nets[ni].net as usize].kind == 'Z' && pairs.range((self.nets[ni].net, 0)..=(self.nets[ni].net, LayerId::MAX)).next().is_some()).collect();
        if cand.is_empty() {
            return;
        }
        let ni_of: HashMap<NetId, usize> = cand.iter().map(|&ni| (self.nets[ni].net, ni)).collect();
        // rasters: the candidates' own, and every other net's (the neck test reads them, P15)
        for (&(net, l), zs) in &pairs {
            let mut bb = BBox::EMPTY;
            let (mut clr, mut mw) = (0i64, 0i64);
            for &zi in zs {
                let z = &b.zones[zi];
                clr = clr.max(z.clr);
                mw = mw.max(z.min_width);
                for (fl, poly) in &z.fills {
                    if *fl == l {
                        bb = bb.union(&poly.bbox());
                    }
                }
            }
            if bb.is_empty() {
                continue;
            }
            let ix0 = lat.floor_ix(bb.x0).max(0);
            let iy0 = lat.floor_iy(bb.y0).max(0);
            let ix1 = (lat.floor_ix(bb.x1) + 1).min(lat.nx as i64 - 1);
            let iy1 = (lat.floor_iy(bb.y1) + 1).min(lat.ny as i64 - 1);
            if ix0 > ix1 || iy0 > iy1 {
                continue;
            }
            let (w, h) = (ix1 - ix0 + 1, iy1 - iy0 + 1);
            let n = (w * h) as usize;
            let mut ra = Raster { net, layer: l, ix0, iy0, w, h, clr, rho: (mw / 2 - 1_000).max(0), fill: Bits::new(n), deep: Bits::new(n), d: RDyn::default() };
            for &zi in zs {
                for (fl, poly) in &b.zones[zi].fills {
                    if *fl == l {
                        units += raster_piece(&lat, &mut ra, poly);
                    }
                }
            }
            let ri = self.pt.rasters.len();
            self.pt.by_layer[l as usize].push(ri);
            if let Some(&ni) = ni_of.get(&net) {
                self.pt.nets[ni].rasters.push(ri);
            }
            self.pt.rasters.push(ra);
        }
        let mut ids: Vec<ItemId> = Vec::new();
        for ri in 0..self.pt.rasters.len() {
            if !ni_of.contains_key(&self.pt.rasters[ri].net) {
                let n0 = self.pt.grown.as_ref().map_or(0, |g| g.0.len());
                units += raster_cut(&lat, chk, &mut self.pt.rasters[ri], &mut ids, hk, self.pt.grown.as_mut().map(|g| &mut g.0));
                if let Some(g) = self.pt.grown.as_mut() {
                    g.1 += (g.0.len() > n0) as usize;
                }
            }
        }
        // avail thermal spokes (P15) and the THERMAL records of the candidates' pads (P8)
        let mut th_of: HashMap<PadId, Vec<usize>> = HashMap::new();
        for (k, th) in b.thermals.iter().enumerate() {
            let Some(z) = b.zones.get(th.zone as usize) else { continue };
            th_of.entry(th.pid).or_default().push(k);
            if z.net == 0 {
                continue;
            }
            let hw = ceil_half(th.spoke_w);
            for sp in th.spokes.iter().filter(|s| s.avail) {
                let id = self.pt.spokes.len() as u32;
                self.pt.spokes.push((th.layer, sp.m, sp.t, hw, z.clr, z.net));
                self.pt.spoke_hw = self.pt.spoke_hw.max(hw);
                let bb = BBox::of_seg(sp.m, sp.t);
                for cy in bb.y0.div_euclid(SPOKE_CELL)..=bb.y1.div_euclid(SPOKE_CELL) {
                    for cx in bb.x0.div_euclid(SPOKE_CELL)..=bb.x1.div_euclid(SPOKE_CELL) {
                        self.pt.spoke_grid.entry((th.layer, cx, cy)).or_default().push(id);
                    }
                }
            }
        }
        // the candidates' fixed copper: anchors and components (P8, P18)
        let mut fixed: HashMap<NetId, Vec<ItemId>> = HashMap::new();
        for (id, it) in chk.routed.iter() {
            if ni_of.contains_key(&it.net) && self.owner.get(id as usize).copied().unwrap_or(NO_OWNER) == NO_OWNER {
                fixed.entry(it.net).or_default().push(id);
            }
        }
        for &ni in &cand {
            let net = self.nets[ni].net;
            let ids_n = fixed.remove(&net).unwrap_or_default();
            units += 8 * (ids_n.len() as u64 + 1);
            let t = NetTopo::build(chk, net, &ids_n, &[]);
            let (nlab, plab) = t.labels();
            let pad_ix: HashMap<PadId, usize> = t.pads.iter().enumerate().map(|(i, &pp)| (pp, i)).collect();
            let rl: LayerSet = self.pt.nets[ni].rasters.iter().fold(0, |m, &ri| m | layer_bit(self.pt.rasters[ri].layer));
            let mut anchors: Vec<(Anchor, usize)> = Vec::new();
            for &pid in &b.net_pads[net as usize] {
                let pad = &b.pads[pid as usize];
                if pad.attr != PadAttr::Pth || pad.layers & rl == 0 {
                    continue;
                }
                let Some(&k) = pad_ix.get(&pid) else { continue };
                let mut th: Vec<(LayerId, Vec<Pt>)> = Vec::new();
                for &tk in th_of.get(&pid).map(|v| v.as_slice()).unwrap_or(&[]) {
                    let tr = &b.thermals[tk];
                    if b.zones.get(tr.zone as usize).map_or(true, |z| z.net != net) {
                        continue;
                    }
                    let ts: Vec<Pt> = tr.spokes.iter().filter(|s| s.avail).map(|s| s.t).collect();
                    match th.iter_mut().find(|x| x.0 == tr.layer) {
                        Some(e) => e.1.extend(ts),
                        None => th.push((tr.layer, ts)),
                    }
                }
                anchors.push((Anchor::Pad { pid, th }, plab[k]));
            }
            for v in &t.vias {
                let Some(it) = chk.routed.get(v.id) else { continue };
                let mut layers: LayerSet = 0;
                for l in v.top..=v.bot {
                    layers |= layer_bit(l);
                }
                layers &= chk.via_flash(v.id);
                if layers & rl == 0 {
                    continue;
                }
                let Some(&n0) = t.node_of.get(&(v.top, v.p)) else { continue };
                anchors.push((Anchor::Via { p: v.p, r: it.r, layers }, nlab[n0]));
            }
            let touched: HashSet<PadId> = t.node_pads.iter().flatten().copied().collect();
            let groups = &self.nets[ni].groups;
            let gcomp: Vec<Vec<usize>> = groups
                .iter()
                .map(|g| {
                    let mut v: Vec<usize> = g.pads.iter().filter_map(|pp| pad_ix.get(pp).map(|&k| plab[k])).collect();
                    v.sort_unstable();
                    v.dedup();
                    v
                })
                .collect();
            let fixed_grp: Vec<bool> = groups.iter().map(|g| g.pads.iter().any(|pp| touched.contains(pp) && b.pads[*pp as usize].attr != PadAttr::Pth)).collect();
            let cls = self.nets[ni].cls;
            let land: Vec<i64> = (0..b.spans.len()).map(|s| b.via_rules_of[cls as usize].iter().map(|&i| &b.via_rules[i]).find(|r| r.span == s as SpanId && r.region == 0).map_or(0, |r| ceil_half(r.dia))).collect();
            let pn = &mut self.pt.nets[ni];
            pn.anchors = anchors;
            pn.gcomp = gcomp;
            pn.fixed_grp = fixed_grp;
            pn.land = land;
        }
        // the estimate on the fixed copper
        for &ni in &cand {
            units += self.pt_estimate_net(chk, ni, &mut ids);
        }
        // fixed vias of the plane nets that touch no body of P(n) at set-up (P20)
        self.pt.st.fixed_vias_off = cand.iter().map(|&ni| self.pt.nets[ni].via_off).sum();
        // sites (static) and plane mode (P1, decided once here)
        let mut fp_pads: HashMap<FpId, Vec<PadId>> = HashMap::new();
        for &ni in &cand {
            for g in &self.nets[ni].groups {
                for &pid in &g.pads {
                    fp_pads.entry(b.pads[pid as usize].fp).or_default();
                }
            }
        }
        for (pid, pad) in b.pads.iter().enumerate() {
            if let Some(v) = fp_pads.get_mut(&pad.fp) {
                v.push(pid as PadId);
            }
        }
        for &ni in &cand {
            let ng = self.nets[ni].groups.len();
            if !self.pt.nets[ni].has_plane {
                continue;
            }
            let mut sites: Vec<Site> = Vec::new();
            let mut gsites: Vec<Vec<u32>> = vec![Vec::new(); ng];
            let mut nosite = vec![0u8; ng];
            if self.nets[ni].vias_ok && ng < PT_MAX_GROUPS {
                // the net's pads by 1 mm cell (the own-pad test)
                let mut padgrid: HashMap<(i64, i64), Vec<(StaticId, usize)>> = HashMap::new();
                for (gi, g) in self.nets[ni].groups.iter().enumerate() {
                    for &pid in &g.pads {
                        for &sid in &b.pads[pid as usize].cu {
                            let bb = b.statics[sid as usize].shape.bbox();
                            for cy in bb.y0.div_euclid(SPOKE_CELL)..=bb.y1.div_euclid(SPOKE_CELL) {
                                for cx in bb.x0.div_euclid(SPOKE_CELL)..=bb.x1.div_euclid(SPOKE_CELL) {
                                    padgrid.entry((cx, cy)).or_default().push((sid, gi));
                                }
                            }
                        }
                    }
                }
                let mut vcache: HashMap<(SpanId, u32), bool> = HashMap::new();
                for gi in 0..ng {
                    if self.pt.nets[ni].joined[gi] || self.nets[ni].groups[gi].acc.is_empty() {
                        continue;
                    }
                    let (ss, why, st, nk, sk) = self.pt_gen_sites(chk, ni, gi, &padgrid, &fp_pads, &mut vcache);
                    statics += st;
                    self.pt.st.neck += nk;
                    self.pt.st.spoke += sk;
                    for s in ss {
                        gsites[gi].push(sites.len() as u32);
                        sites.push(s);
                    }
                    nosite[gi] = why;
                }
                units += vcache.len() as u64;
            }
            let pn = &mut self.pt.nets[ni];
            pn.live = vec![true; sites.len()];
            pn.sites = sites;
            pn.gsites = gsites;
            pn.nosite = nosite;
            pn.joined0 = pn.joined.clone();
            pn.mode = ng < PT_MAX_GROUPS && (pn.joined.iter().any(|&j| j) || !pn.sites.is_empty());
        }
        // the set-up estimate, restored at the start of every attempt
        self.pt.base = (0..self.pt.rasters.len()).map(|_| None).collect();
        for ni in 0..nn {
            if self.pt_mode(ni) {
                for &ri in &self.pt.nets[ni].rasters {
                    self.pt.base[ri] = Some(self.pt.rasters[ri].d.clone());
                }
            }
        }
        let s = units as f64 * W_PT_CELL + statics as f64 * W_PT_STATIC;
        self.tick(s);
        self.pt.st.setup_s = s * self.wscale;
        self.pt.st.setup_wall_s = t_setup.elapsed().as_secs_f64();
        // PCBR_S3_ZPOCKET: the pockets of the plane-mode nets on the fixed copper (off: nothing runs)
        if self.pt.cfg.zpocket != 0 && !(diag && hk == 0) {   // v2 merge: not in PCBR_FILL_HOLEKO's read-out pass (pt_setup)
            self.zp_detect(chk);
        }
    }

    /// PCBR_FILL_HOLEKO's read-out (STAT holeko_*): this set-up (the switch's cut) against `off`, the same set-up with the
    /// switch-off cut. Both build the same rasters, anchors and groups in the same order; only cuts differ.
    fn pt_hk_diag(&self, chk: &Checker, off: &PlaneGt, grown: (Vec<ItemId>, usize), wall_s: f64) -> HkDiag {
        let b = &chk.board;
        let mut d = HkDiag { rasters_grown: grown.1, wall_s, ..HkDiag::default() };
        let mut gv = grown.0;
        gv.sort_unstable();
        gv.dedup();
        d.vias_grown = gv.len();
        // site cells of a raster: P11's test (core3 on P(n)) per cell of the window
        let cells = |ra: &Raster| -> Bits {
            let mut m = Bits::new(ra.n());
            for y in 0..ra.h {
                for x in 0..ra.w {
                    if core3(ra, (ra.ix0 + x, ra.iy0 + y)) {
                        m.set((y * ra.w + x) as usize);
                    }
                }
            }
            m
        };
        for ni in 0..self.pt.nets.len().min(off.nets.len()) {
            let (a, o) = (&self.pt.nets[ni], &off.nets[ni]);
            if a.rasters.is_empty() && o.rasters.is_empty() {
                continue;
            }
            let jg = |p: &PtNet, g: usize| p.joined.get(g).copied().unwrap_or(false);
            let ng = a.joined.len().max(o.joined.len());
            let unj = (0..ng).filter(|&g| jg(o, g) && !jg(a, g)).count();
            d.groups_joined += (0..ng).filter(|&g| jg(a, g) && !jg(o, g)).count();
            let ag = |p: &PtNet, k: usize| p.anchor_on.get(k).copied().unwrap_or(false);
            let na = a.anchor_on.len().max(o.anchor_on.len());
            let alost = (0..na).filter(|&k| ag(o, k) && !ag(a, k)).count();
            d.anchors_gained += (0..na).filter(|&k| ag(a, k) && !ag(o, k)).count();
            let key = |s: &Site| (s.p.x, s.p.y, s.span);
            let sa: HashSet<(i64, i64, SpanId)> = a.sites.iter().map(key).collect();
            let so: HashSet<(i64, i64, SpanId)> = o.sites.iter().map(key).collect();
            let slost = so.difference(&sa).count();
            d.sites_new += sa.difference(&so).count();
            let gs = |p: &PtNet, g: usize| p.gsites.get(g).map_or(false, |v| !v.is_empty());
            d.groups_siteless += (0..a.gsites.len().max(o.gsites.len())).filter(|&g| gs(o, g) && !gs(a, g)).count();
            let mut clost = 0usize;
            for (&ri, &ro) in a.rasters.iter().zip(o.rasters.iter()) {
                let (ca, co) = (cells(&self.pt.rasters[ri]), cells(&off.rasters[ro]));
                for (wa, wo) in ca.0.iter().zip(co.0.iter()) {
                    clost += (wo & !wa).count_ones() as usize;
                    d.cells_new += (wa & !wo).count_ones() as usize;
                }
            }
            d.groups_unjoined += unj;
            d.anchors_lost += alost;
            d.sites_lost += slost;
            d.cells_lost += clost;
            if unj + alost + slost + clost > 0 {
                d.nets.push((b.nets[self.nets[ni].net as usize].name.clone(), unj, alost, slost, clost));
            }
        }
        // the off set-up's planetgt_* counts (as pt_stats reads them)
        let pm: Vec<usize> = (0..off.nets.len()).filter(|&ni| off.cfg.on && off.nets[ni].mode).collect();
        d.off = [
            pm.len(),
            pm.iter().map(|&ni| off.nets[ni].joined0.iter().filter(|&&j| j).count()).sum(),
            pm.iter().map(|&ni| off.nets[ni].sites.len()).sum(),
            off.st.fixed_vias_off,
            off.nets.iter().flat_map(|p| p.rasters.iter()).map(|&ri| off.rasters[ri].d.npcore).sum(),
        ];
        d.on_pcore = self.pt.nets.iter().flat_map(|p| p.rasters.iter()).map(|&ri| self.pt.rasters[ri].d.npcore).sum();
        d.nets.sort_by_key(|n| (std::cmp::Reverse(n.1 + n.2), std::cmp::Reverse(n.3 + n.4)));
        d
    }

    /// The set-up estimate back (start of every attempt): rasters, groups on the plane, live sites.
    pub(super) fn pt_reset(&mut self) {
        for ri in 0..self.pt.base.len() {
            if let Some(d) = &self.pt.base[ri] {
                self.pt.rasters[ri].d = d.clone();
            }
        }
        for pn in self.pt.nets.iter_mut() {
            if pn.mode {
                pn.joined = pn.joined0.clone();
                pn.live = vec![true; pn.sites.len()];
                pn.has_plane = true;
            }
        }
    }

    /// The estimate of the plane-mode nets `list` on the committed copper (P11, P24), on the work clock.
    pub(super) fn pt_refresh_nets(&mut self, chk: &Checker, list: &[usize]) {
        let mut ids = Vec::new();
        let mut units = 0u64;
        for &ni in list {
            units += self.pt_estimate_net(chk, ni, &mut ids);
        }
        self.tick(units as f64 * W_PT_CELL);
    }

    pub(super) fn pt_refresh(&mut self, chk: &Checker) {
        let list: Vec<usize> = (0..self.nets.len()).filter(|&ni| self.pt_mode(ni)).collect();
        self.pt_refresh_nets(chk, &list);
    }

    /// Plane-site vias of plane-mode nets that touch no body of P(n) now.
    pub(super) fn pt_dead(&self) -> usize {
        (0..self.nets.len()).filter(|&ni| self.pt_mode(ni)).map(|ni| self.rts[ni].pt_vias.iter().filter(|&&(p, s)| !self.pt_on_plane(ni, p, s)).count()).sum()
    }

    /// P11: the estimate on all committed copper; a complete plane-mode net whose plane-aware open count is now above 0
    /// is open (reason strict-fail); with `replan`, while time is left, each of them in net order is re-planned once in
    /// strict mode with the live sites, and whichever of old and new joins more of its groups is kept (a kept re-plan
    /// refreshes the other plane-mode nets, whose planes its vias cut). Returns [dead vias before, after, re-plans, kept].
    pub(super) fn pt_verify(&mut self, chk: &mut Checker, replan: bool) -> [usize; 4] {
        self.pt_refresh(chk);
        let dead0 = self.pt_dead();
        let mark = |s3: &mut S3| -> Vec<usize> {
            let mut v = Vec::new();
            for ni in 0..s3.nets.len() {
                if s3.pt_mode(ni) && s3.rts[ni].complete && s3.nets[ni].groups.len() >= 2 && s3.open_conn_geo(ni, &s3.rts[ni]) > 0 {
                    s3.rts[ni].complete = false;
                    s3.rts[ni].reason = "strict-fail";
                    v.push(ni);
                }
            }
            v
        };
        let list = mark(self);
        let (mut nr, mut nk) = (0usize, 0usize);
        if replan && !list.is_empty() {
            for ni in list {
                if self.out_of_time() {
                    break;
                }
                let old = self.snapshot(ni);
                let oc_old = self.open_conn_rt(ni, &old);
                self.rip(chk, ni);
                self.route_net(chk, ni, true, 0.0);
                nr += 1;
                if self.open_connections(ni) < oc_old {
                    nk += 1;
                    let others: Vec<usize> = (0..self.nets.len()).filter(|&m| m != ni && self.pt_mode(m)).collect();
                    self.pt_refresh_nets(chk, &others);
                } else {
                    self.restore(chk, ni, old);
                }
            }
            mark(self);
        }
        [dead0, self.pt_dead(), nr, nk]
    }

    /// P13: the first search window of a plane-mode net (the wanted groups' boxes and their live sites + PT_LOCAL_NM),
    /// then the stages of every net.
    pub(super) fn pt_stages(&self, ni: usize, conn: &[bool], want: &[bool], stages: &[(u8, (i64, i64, i64, i64))]) -> Vec<(u8, (i64, i64, i64, i64))> {
        let lat = &self.lat;
        let pn = &self.pt.nets[ni];
        let mut bx = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
        for (gi, g) in self.nets[ni].groups.iter().enumerate() {
            if conn[gi] || !want[gi] || g.acc.is_empty() {
                continue;
            }
            bx = (bx.0.min(g.bx.0), bx.1.min(g.bx.1), bx.2.max(g.bx.2), bx.3.max(g.bx.3));
            for &si in &pn.gsites[gi] {
                if pn.live[si as usize] {
                    let c = pn.sites[si as usize].cell;
                    bx = (bx.0.min(c.0), bx.1.min(c.1), bx.2.max(c.0), bx.3.max(c.1));
                }
            }
        }
        let Some(&(g0, w0)) = stages.first() else { return stages.to_vec() };
        if bx.0 > bx.2 {
            return stages.to_vec();
        }
        let m = PT_LOCAL_NM / lat.pitch + 1;
        // inside the first stage's window, with its guide mode
        let local = ((bx.0 - m).max(w0.0), (bx.1 - m).max(w0.1), (bx.2 + m).min(w0.2), (bx.3 + m).min(w0.3));
        if local.0 > local.2 || local.1 > local.3 || local == w0 {
            return stages.to_vec();
        }
        let mut v = vec![(g0, local)];
        v.extend_from_slice(stages);
        v
    }

    /// Endpoints of a plane-mode net (P1-P5): as `endpoints`, every source of the net's own copper (connected groups'
    /// access stubs; the caller adds the tree) costs `share` more, and the live sites of the wanted unconnected groups
    /// (not banned, clear of the plan's own vias by hole-to-hole) are sources too, priced by their conflicts only
    /// (+ hist at the landing node in negotiation, P22; strict: a site with a conflict is left out).
    #[allow(clippy::too_many_arguments)]
    pub(super) fn pt_endpoints(&self, buf: &mut Vec<ItemId>, tmp: &mut Vec<ItemId>, cnt: &mut SegCnt, chk: &Checker, ni: usize, conn: &[bool], want: &[bool], strict: bool, pres: f32, cache: &mut [Option<Vec<Endpoint>>], scache: &mut [Option<SitePrice>], own_vias: &[(Pt, SpanId, i64, i64)], banned: &[bool], share: f32, sources: &mut Vec<Endpoint>, targets: &mut Vec<Endpoint>, hboxes: &mut Vec<(i64, i64, i64, i64)>, uc: Uc) {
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
                sources.extend(eps.iter().map(|e| Endpoint { node: e.node, cost: e.cost + share, tag: e.tag }));
            } else {
                targets.extend_from_slice(eps);
                hboxes.push(g.bx);
            }
        }
        // P5: sites whenever the net may have vias at all (also in a planar attempt or the via pass)
        if !info.vias_ok {
            return;
        }
        let pn = &self.pt.nets[ni];
        for gi in 0..info.groups.len() {
            if conn[gi] || !want[gi] || info.groups[gi].acc.is_empty() {
                continue;
            }
            for &si in &pn.gsites[gi] {
                let si = si as usize;
                if !pn.live[si] || banned[si] {
                    continue;
                }
                let s = &pn.sites[si];
                if pt_h2h(chk, info.net, s.span, s.p, own_vias) {
                    continue;
                }
                if scache[si].is_none() {
                    scache[si] = Some(self.pt_site_price(buf, tmp, cnt, chk, ni, s, uc));
                }
                let Some((nv, ns)) = scache[si].as_ref().unwrap() else { continue };
                if strict && *nv > 0 {
                    continue;
                }
                for (k, e) in s.ends.iter().enumerate() {
                    let Some(n2) = ns[k] else { continue };
                    let n = *nv + n2;
                    if strict && n > 0 {
                        continue;
                    }
                    let h = if strict { 0.0 } else { self.hist[e.node as usize] };
                    sources.push(Endpoint { node: e.node, cost: e.cost + pres * n as f32 + h, tag: PLANE_BIT | si as u32 });
                }
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub(super) fn pt_site_price(&self, buf: &mut Vec<ItemId>, tmp: &mut Vec<ItemId>, cnt: &mut SegCnt, chk: &Checker, ni: usize, s: &Site, uc: Uc) -> SitePrice {
        let info = &self.nets[ni];
        let nv = if chk.board.nbits != 0 {
            cnt[6] += 1;
            let u0 = uc.t0();
            let cs = chk.legal_via(0, s.span, s.p, info.net);
            cnt[7] += uc.excess(u0, U_FREE_VIA);
            if cs.iter().any(|c| c.is_hard()) {
                return None;
            }
            count_routed(chk, &self.owner, &cs, info.net)?
        } else {
            via_routed(chk, &self.owner, buf, tmp, cnt, info.net, info.cls, s.span, s.p)?
        };
        let ns = s
            .ends
            .iter()
            .map(|e| {
                if e.segs.is_empty() {
                    return Some(0);
                }
                let l = self.lat.layer_of(e.node);
                let geo = (if info.prof[l as usize] == Some(e.prof) { info.geo[l as usize] } else { info.geo_neck[l as usize] })?;
                stub_conf(chk, &self.owner, buf, cnt, info.net, info.cls, l, &e.segs, &geo, e.prof, uc).ok()
            })
            .collect();
        Some((nv, ns))
    }

    /// P3: a layer change of a found path within hole-to-hole of its own site via (the site via is no via of the
    /// search, so the search could not see it).
    pub(super) fn pt_path_hits_site(&self, chk: &Checker, ni: usize, si: usize, f: &Found) -> bool {
        let s = &self.pt.nets[ni].sites[si];
        let net = self.nets[ni].net;
        let lat = &self.lat;
        let Some(rule) = chk.via_rule(net, s.span, s.p) else { return false };
        let own = [(s.p, s.span, ceil_half(chk.via_pad_r(net, s.span, s.p, rule).1), rule.h2h)];
        f.nodes.windows(2).any(|w| {
            let (l1, l2) = (lat.layer_of(w[0]), lat.layer_of(w[1]));
            l1 != l2 && self.span_of[l1 as usize][l2 as usize].map_or(false, |sp| pt_h2h(chk, net, sp, lat.node_pos(w[0]), &own))
        })
    }

    /// The site via of a found path (P3): the via piece first (every end node of an on-lattice site; an off-lattice
    /// site joins the tree only through the end its path used), its hole for the plan's own vias, its record.
    pub(super) fn pt_push_site(&self, chk: &Checker, ni: usize, si: usize, f: &Found, plan: &mut NetRt, own_vias: &mut Vec<(Pt, SpanId, i64, i64)>, tree: &mut Vec<u32>) {
        let s = &self.pt.nets[ni].sites[si];
        let lat = &self.lat;
        let nodes: Vec<u32> = if s.off { vec![f.nodes[0]] } else { s.ends.iter().map(|e| e.node).collect() };
        for &n in &nodes {
            plan.keep.push((lat.layer_of(n), s.p));
        }
        plan.pieces.push(Piece::Via { p: s.p, span: s.span, nodes: nodes.clone() });
        if let Some(r) = chk.via_rule(self.nets[ni].net, s.span, s.p) {
            own_vias.push((s.p, s.span, ceil_half(chk.via_pad_r(self.nets[ni].net, s.span, s.p, r).1), r.h2h));
        }
        plan.pt_vias.push((s.p, s.span));
        tree.extend_from_slice(&nodes);
    }

    /// Salvage of a plane-mode net (§9.2 note): a kept via piece whose every other piece at its nodes is gone (and none
    /// of whose nodes is an on-pad access node) is dropped too.
    pub(super) fn pt_salvage_keep(&self, ni: usize, pieces: &[Piece], keep: &mut [bool]) {
        let padn: HashSet<u32> = self.nets[ni].groups.iter().flat_map(|g| g.all_access().filter(|a| a.segs.is_empty()).map(|a| a.node)).collect();
        for k in 0..pieces.len() {
            if !keep[k] {
                continue;
            }
            let Piece::Via { nodes, .. } = &pieces[k] else { continue };
            let (mut had, mut has) = (false, false);
            for (j, pc) in pieces.iter().enumerate() {
                if j == k || !pc.nodes().iter().any(|n| nodes.contains(n)) {
                    continue;
                }
                if keep[j] {
                    has = true;
                    break;
                }
                had = true;
            }
            if had && !has && !nodes.iter().any(|n| padn.contains(n)) {
                keep[k] = false;
            }
        }
    }

    /// STATs of the switch (§5, P20, §9), written only when it is on. `best_k`: the attempt kept.
    pub(super) fn pt_stats(&self, chk: &Checker, r: &mut Routes, best_k: usize) {
        let b = &chk.board;
        let pm: Vec<usize> = (0..self.nets.len()).filter(|&ni| self.pt_mode(ni)).collect();
        let with_plane: Vec<usize> = (0..self.pt.nets.len()).filter(|&ni| !self.pt.nets[ni].rasters.is_empty() && (self.pt.nets[ni].has_plane || self.pt.nets[ni].mode)).collect();
        stat1(r, "planetgt_nets", with_plane.len());
        stat1(r, "planetgt_mode_nets", pm.len());
        stat1(r, "planetgt_noanchor_nets", pm.iter().filter(|&&ni| self.pt.nets[ni].noanchor).count());
        let groups: usize = pm.iter().map(|&ni| self.nets[ni].groups.len()).sum();
        stat1(r, "planetgt_groups", groups);
        stat1(r, "planetgt_groups_joined", pm.iter().map(|&ni| self.pt.nets[ni].joined0.iter().filter(|&&j| j).count()).sum::<usize>());
        stat1(r, "planetgt_groups_sites", pm.iter().map(|&ni| self.pt.nets[ni].gsites.iter().filter(|v| !v.is_empty()).count()).sum::<usize>());
        stat1(r, "planetgt_groups_offlattice_only", pm.iter().map(|&ni| { let pn = &self.pt.nets[ni]; pn.gsites.iter().filter(|v| !v.is_empty() && v.iter().all(|&s| pn.sites[s as usize].off)).count() }).sum::<usize>());
        stat1(r, "planetgt_sites", pm.iter().map(|&ni| self.pt.nets[ni].sites.len()).sum::<usize>());
        let mut why = [0usize; 4];
        for &ni in &with_plane {
            for &w in &self.pt.nets[ni].nosite {
                why[w as usize] += 1;
            }
        }
        stat1(r, "planetgt_nosite", format!("nobody:{},margin:{},static:{}", why[1], why[2], why[3]));
        stat1(r, "planetgt_site_neck", self.pt.st.neck);
        stat1(r, "planetgt_site_spoke", self.pt.st.spoke);
        let (mut sv, mut sj) = (0usize, 0usize);
        for &ni in &with_plane {
            let pn = &self.pt.nets[ni];
            for (gi, &f) in pn.fixed_grp.iter().enumerate() {
                if f {
                    sv += 1;
                    if pn.joined0.get(gi).copied().unwrap_or(false) {
                        sj += 1;
                    }
                }
            }
        }
        stat1(r, "planetgt_served", format!("{},{}", sv, sj));
        stat1(r, "planetgt_fixed_vias_off_body", self.pt.st.fixed_vias_off);
        let bodies: Vec<String> = with_plane
            .iter()
            .take(64)
            .map(|&ni| {
                let pn = &self.pt.nets[ni];
                let (pc, c) = pn.rasters.iter().fold((0usize, 0usize), |a, &ri| {
                    let d: &RDyn = match self.pt.base.get(ri) {
                        Some(Some(x)) => x,
                        _ => &self.pt.rasters[ri].d,
                    };
                    (a.0 + d.npcore, a.1 + d.ncore)
                });
                format!("{}:{}/{}", self.nets[ni].net, pc, c)
            })
            .collect();
        stat1(r, "planetgt_bodies", if bodies.is_empty() { "-".to_string() } else { bodies.join(",") });
        // the final copper: plane-site vias, and per group how it is joined (P20)
        let mut nvias = 0usize;
        let mut rows: Vec<(usize, usize, [usize; 4])> = Vec::new();
        let (mut gvia, mut gtrack, mut gopen) = (0usize, 0usize, 0usize);
        for &ni in &pm {
            let rt = &self.rts[ni];
            nvias += rt.pt_vias.len();
            let k = self.pt_group_kinds(ni);
            let mut c = [0usize; 4];
            for &x in &k {
                c[x as usize] += 1;
            }
            gvia += c[1];
            gtrack += c[2];
            gopen += c[3];
            rows.push((self.nets[ni].groups.len(), ni, c));
        }
        stat1(r, "planetgt_vias", nvias);
        stat1(r, "planetgt_groups_via", gvia);
        stat1(r, "planetgt_groups_track", gtrack);
        stat1(r, "planetgt_groups_open", gopen);
        let a = self.pt.st.att.get(best_k).copied().unwrap_or([0; 4]);
        stat1(r, "planetgt_vias_dead_pre", a[0]);
        stat1(r, "planetgt_vias_dead", a[1]);
        stat1(r, "planetgt_vias_dead_final", self.pt.st.final_dead);
        stat1(r, "planetgt_replans", a[2]);
        stat1(r, "planetgt_replans_kept", a[3]);
        // the set-up's charge on S3's work clock (deterministic: cells touched and static calls, P19), and its wall time
        stat1(r, "planetgt_setup_work_s", format!("{:.3}", self.pt.st.setup_s));
        stat1(r, "planetgt_setup_seconds", format!("{:.3}", self.pt.st.setup_wall_s));
        rows.sort_by_key(|&(n, ni, _)| (std::cmp::Reverse(n), ni));
        for (i, (n, ni, c)) in rows.iter().take(8).enumerate() {
            stat1(r, &format!("planetgt_net_{}", i), format!("{}:{},{},{},{},{}", encode_str(&b.nets[self.nets[*ni].net as usize].name), n, c[0], c[1], c[2], c[3]));
        }
        // PCBR_FILL_HOLEKO's set-up read-out: what the switch's cut changes against the switch-off cut (pt_hk_diag)
        if let Some(d) = &self.pt.hkd {
            stat1(r, "holeko_vias_grown", d.vias_grown);
            stat1(r, "holeko_rasters_grown", d.rasters_grown);
            stat1(r, "holeko_groups_unjoined", d.groups_unjoined);
            stat1(r, "holeko_groups_joined", d.groups_joined);
            stat1(r, "holeko_anchors_lost", d.anchors_lost);
            stat1(r, "holeko_anchors_gained", d.anchors_gained);
            stat1(r, "holeko_sites_lost", d.sites_lost);
            stat1(r, "holeko_sites_new", d.sites_new);
            stat1(r, "holeko_groups_siteless", d.groups_siteless);
            stat1(r, "holeko_site_cells_lost", d.cells_lost);
            stat1(r, "holeko_site_cells_new", d.cells_new);
            // the switch-off set-up's planetgt_mode_nets, planetgt_groups_joined, planetgt_sites,
            // planetgt_fixed_vias_off_body and core cells of P(n) (the switch's own are the planetgt_* lines above)
            stat1(r, "holeko_off_planetgt", format!("mode:{},joined:{},sites:{},vias_off:{},pcore:{}", d.off[0], d.off[1], d.off[2], d.off[3], d.off[4]));
            stat1(r, "holeko_on_pcore", d.on_pcore);
            for (i, n) in d.nets.iter().take(8).enumerate() {
                stat1(r, &format!("holeko_net_{}", i), format!("{}:{},{},{},{}", encode_str(&n.0), n.1, n.2, n.3, n.4));
            }
            stat1(r, "holeko_diag_seconds", format!("{:.3}", d.wall_s));
        }
    }

    /// How each group of plane-mode net ni is joined in its copper now: 0 on the plane through its fixed copper, 1 by a
    /// plane-site via of its component, 2 by tracks to copper on the plane, 3 not on the plane.
    pub(super) fn pt_group_kinds(&self, ni: usize) -> Vec<u8> {
        let groups = &self.nets[ni].groups;
        let rt = &self.rts[ni];
        let comps = self.pt_comps(ni, rt, false);
        let pn = &self.pt.nets[ni];
        let np = rt.pieces.len();
        let mut via_c: HashSet<usize> = HashSet::new();
        let mut on_c: HashSet<usize> = HashSet::new();
        for (k, pc) in rt.pieces.iter().enumerate() {
            if let Piece::Via { p, span, .. } = pc {
                if self.pt_on_plane(ni, *p, *span) {
                    on_c.insert(comps[k]);
                    if rt.pt_vias.contains(&(*p, *span)) {
                        via_c.insert(comps[k]);
                    }
                }
            }
        }
        for gi in 0..groups.len() {
            if pn.joined.get(gi).copied().unwrap_or(false) {
                on_c.insert(comps[np + gi]);
            }
        }
        // PCBR_DRCFIX: a layer change through a fixed via of the net on the plane (fv_join; none without the switch)
        let ng = groups.len();
        for (j, &(p, span, _, _)) in rt.fv_join.iter().enumerate() {
            if self.pt_on_plane(ni, p, span) {
                on_c.insert(comps[np + ng + 1 + j]);
            }
        }
        (0..groups.len())
            .map(|gi| {
                let c = comps[np + gi];
                if pn.joined.get(gi).copied().unwrap_or(false) {
                    0
                } else if via_c.contains(&c) {
                    1
                } else if on_c.contains(&c) {
                    2
                } else {
                    3
                }
            })
            .collect()
    }

    /// Components of the pieces and pin groups of `rt` as copper of net ni (the joins of open_conn_rt: pieces sharing a
    /// lattice node, a group through an access node in its pad or through its stub), index k < np a piece, np + gi a
    /// group; with `root` (P10) one more index np + ng, the plane root, which every via piece touching a body of P(n)
    /// (weak test) and every group on the plane through its fixed copper joins.
    pub(super) fn pt_comps(&self, ni: usize, rt: &NetRt, root: bool) -> Vec<usize> {
        let groups = &self.nets[ni].groups;
        let pieces = &rt.pieces;
        let (np, ng) = (pieces.len(), groups.len());
        // PCBR_DRCFIX: index np + ng + 1 + j, the j-th layer change through a fixed via of the net (rt.fv_join), joined
        // as the via piece it stands for would be (after the pieces); none without that switch
        let nj = rt.fv_join.len();
        let mut uf = Uf((0..np + ng + 1 + nj).collect());
        let mut at: HashMap<u32, usize> = HashMap::new();
        for (k, pc) in pieces.iter().enumerate() {
            for &n in pc.nodes() {
                match at.get(&n) {
                    Some(&o) => uf.union(k, o),
                    None => {
                        at.insert(n, k);
                    }
                }
            }
        }
        for (j, &(_, _, a, b)) in rt.fv_join.iter().enumerate() {
            let k = np + ng + 1 + j;
            for n in [a, b] {
                match at.get(&n) {
                    Some(&o) => uf.union(k, o),
                    None => {
                        at.insert(n, k);
                    }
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
                    uf.union(np + gi, k);
                }
            }
        }
        if root {
            let pn = &self.pt.nets[ni];
            for (k, pc) in pieces.iter().enumerate() {
                if let Piece::Via { p, span, .. } = pc {
                    if self.pt_on_plane(ni, *p, *span) {
                        uf.union(k, np + ng);
                    }
                }
            }
            for gi in 0..ng {
                if pn.joined.get(gi).copied().unwrap_or(false) {
                    uf.union(np + gi, np + ng);
                }
            }
            for (j, &(p, span, _, _)) in rt.fv_join.iter().enumerate() {
                if self.pt_on_plane(ni, p, span) {
                    uf.union(np + ng + 1 + j, np + ng);
                }
            }
        }
        (0..np + ng + 1 + nj).map(|i| uf.find(i)).collect()
    }

    /// P10: open connections of plane-mode net ni if `rt` were its copper, with the plane root (whatever rt.complete
    /// says): distinct components among its pin groups - 1.
    pub(super) fn open_conn_geo(&self, ni: usize, rt: &NetRt) -> usize {
        let ng = self.nets[ni].groups.len();
        if ng < 2 {
            return 0;
        }
        let np = rt.pieces.len();
        let c = self.pt_comps(ni, rt, true);
        let mut roots: Vec<usize> = c[np..np + ng].to_vec();
        roots.sort_unstable();
        roots.dedup();
        roots.len() - 1
    }

    /// The plan of a plane-mode net (P1-P5, P13; plan_net_x for every other net): the copper on the plane (groups on
    /// the plane through their fixed copper, then everything planned) is the tree; each search joins an unconnected
    /// group either to that copper (its sources cost PT_SHARE more) or to a live plane site of a wanted group (P5). A
    /// group nothing reaches starts a forest as in plan_net_x. No PCBR_KEEP seeds (rip_keep skips these nets, P17).
    pub(super) fn pt_plan(&self, w: &mut Worker, chk: &Checker, ni: usize, strict: bool, pres: f32, uc: Uc) -> NetRt {
        let mut plan = NetRt::default();
        let mut own_vias: Vec<(Pt, SpanId, i64, i64)> = Vec::new();
        let info = &self.nets[ni];
        let pn = &self.pt.nets[ni];
        let ng = info.groups.len();
        let lat = &self.lat;
        let mut conn: Vec<bool> = (0..ng).map(|g| pn.joined.get(g).copied().unwrap_or(false)).collect();
        let mut failed = false;
        // PCBR_S3_ZPOCKET (design\H_ZPOCKET_SEED_FABLE.md §1, §3; the director's ruling 11-21): every pocket of the net none
        // of whose groups is connected now starts the plan as one forest seed (zpocket_seeds), before the gdist set-up so
        // that its mates rank near it and join it by short searches. A seed is a failure, as the forest seed below is:
        // `failed` and the reason, so the net never reports complete. Off, or a net without pockets: nothing here runs.
        if self.pt.cfg.zpocket != 0 && self.forest && !pn.zpk.is_empty() {
            // the true pockets first; then, with PCBR_S3_ZPOCKET=2, the soft ones of ZP_SOFT_MIN groups or more, only when
            // this plan cannot complete anyway: it has just seeded a true pocket, or a group of the net not connected has
            // no access (review 丙-1: decided per plan, since a true pocket can be skipped here; fix review 乙-1: a
            // connected group without access, joined at set-up, never stops the plan)
            let mut seeded_true = false;
            for soft in [false, true] {
                if soft && !(self.pt.cfg.zpocket == 2 && (seeded_true || info.groups.iter().enumerate().any(|(g, x)| !conn[g] && x.acc.is_empty()))) {
                    break;
                }
                for &pk in &pn.zpk {
                    let p = &self.pt.zp.pockets[pk];
                    if p.soft != soft || (soft && p.groups.len() < ZP_SOFT_MIN) {
                        continue;
                    }
                    if p.groups.iter().any(|&g| conn[g]) {
                        self.pt.zp.skip_conn.fetch_add(1, Relaxed);
                        continue;
                    }
                    if p.groups.iter().zip(&p.acc_n).any(|(&g, &n)| info.groups[g].acc.len() != n) {
                        self.pt.zp.skip_acc.fetch_add(1, Relaxed);
                        continue;
                    }
                    let Some(g) = self.zpocket_seeds(ni, pk, &conn) else { continue };
                    conn[g] = true;
                    failed = true;
                    seeded_true |= !soft;
                    p.marks.fetch_add(1, Relaxed);
                }
            }
            if failed {
                plan.reason = if strict { "strict-fail" } else { "blocked" };
            }
        }
        let mut tree: Vec<u32> = Vec::new();
        let full = (0i64, 0i64, lat.nx as i64 - 1, lat.ny as i64 - 1);
        // P13: nearest-targets also when the board runs without (max_targets 0)
        let mt = if self.max_targets > 0 { self.max_targets } else { MAX_TARGETS };
        let many = ng > mt + 1;
        let share = (self.pt.cfg.share_nm as f64 / lat.pitch as f64) as f32;
        let bdist = |bx: &(i64, i64, i64, i64), x: i64, y: i64| -> i64 {
            let dx = (bx.0 - x).max(x - bx.2).max(0);
            let dy = (bx.1 - y).max(y - bx.3).max(0);
            dx.max(dy) * 5 + dx.min(dy) * 2
        };
        let update_dist = |gdist: &mut Vec<i64>, conn: &[bool], nodes: &mut dyn Iterator<Item = u32>| {
            for n in nodes {
                let (x, y) = lat.xy_of(n);
                for (gi, g) in info.groups.iter().enumerate() {
                    if !conn[gi] && !g.acc.is_empty() {
                        let d = bdist(&g.bx, x as i64, y as i64);
                        if d < gdist[gi] {
                            gdist[gi] = d;
                        }
                    }
                }
            }
        };
        let mut gdist: Vec<i64> = vec![i64::MAX; ng];
        if many {
            // distance of a group to its nearest live site, then to the groups on the plane
            for gi in 0..ng {
                if conn[gi] || info.groups[gi].acc.is_empty() {
                    continue;
                }
                for &si in &pn.gsites[gi] {
                    if pn.live[si as usize] {
                        let c = pn.sites[si as usize].cell;
                        gdist[gi] = gdist[gi].min(bdist(&info.groups[gi].bx, c.0, c.1));
                    }
                }
            }
            let joined_nodes: Vec<u32> = (0..ng).filter(|&g| conn[g]).flat_map(|g| info.groups[g].acc.iter().map(|a| a.node)).collect();
            update_dist(&mut gdist, &conn, &mut joined_nodes.into_iter());
        }
        let all_groups = vec![true; ng];
        let mut ep_cache: Vec<Option<Vec<Endpoint>>> = vec![None; ng];
        let mut sp_cache: Vec<Option<SitePrice>> = vec![None; pn.sites.len()];
        let mut banned = vec![false; pn.sites.len()];
        let ok = loop {
            if conn.iter().all(|&c| c) {
                break !failed;
            }
            if self.plan_out_of_time(w) {
                plan.reason = "time";
                break false;
            }
            let want: Vec<bool> = if many {
                let mut cand: Vec<(i64, usize)> = (0..ng).filter(|&g| !conn[g] && !info.groups[g].acc.is_empty()).map(|g| (gdist[g], g)).collect();
                cand.sort_unstable();
                let mut v = vec![false; ng];
                for &(_, g) in cand.iter().take(mt) {
                    v[g] = true;
                }
                v
            } else {
                all_groups.clone()
            };
            let marg = (info.hp / 2).max(5_000_000);
            let win = (
                lat.floor_ix(info.bbox.x0 - marg).max(0),
                lat.floor_iy(info.bbox.y0 - marg).max(0),
                (lat.floor_ix(info.bbox.x1 + marg) + 1).min(lat.nx as i64 - 1),
                (lat.floor_iy(info.bbox.y1 + marg) + 1).min(lat.ny as i64 - 1),
            );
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
                sources.clear();
                sources.extend(tree.iter().map(|&n| Endpoint { node: n, cost: share, tag: TREE_TAG }));
                targets.clear();
                hboxes.clear();
                let wv = if pass == 0 { &want } else { &all_groups };
                self.pt_endpoints(&mut w.buf, &mut w.tmp, &mut w.st.segr, chk, ni, &conn, wv, strict, pres, &mut ep_cache, &mut sp_cache, &own_vias, &banned, share, &mut sources, &mut targets, &mut hboxes, uc);
                if targets.is_empty() || sources.is_empty() {
                    if pass == 0 && many {
                        continue;
                    }
                    break;
                }
                let kind = chk.board.nets[info.net as usize].kind;
                let cap = fail_cap_of(self.fail_cap, strict, kind);
                // PCBR_S3_ZPOCKET: this pass aims at a group of a true (bit 1) / soft (bit 2) pocket (STATs zpocket_fail_*)
                let zp_t: u8 = if self.pt.cfg.zpocket != 0 && !pn.zp.is_empty() {
                    (0..ng).filter(|&g| wv[g] && !conn[g] && pn.zp[g] != NOZP).fold(0u8, |a, g| a | if self.pt.zp.pockets[pn.zp[g] as usize].soft { 2 } else { 1 })
                } else {
                    0
                };
                for &(gs, wn) in &self.pt_stages(ni, &conn, wv, &stages) {
                    let (f0, p0) = (w.st.fail_searches, w.st.fail_pops);
                    found = self.search(w, chk, ni, &own_vias, &sources, &targets, &hboxes, strict, pres, wn, gs, uc, cap, true);
                    // STAT planetgt_fail_searches / planetgt_fail_pops: this plan's share of fail_searches / fail_pops
                    w.st.pt_fail_searches += w.st.fail_searches - f0;
                    w.st.pt_fail_pops += w.st.fail_pops - p0;
                    if zp_t != 0 && found.is_none() {
                        let dp = w.st.fail_pops - p0;
                        for (t, bit) in [(0usize, 1u8), (1, 2)] {
                            if zp_t & bit != 0 {
                                w.st.zp_fail[3 * t] += 1;
                                w.st.zp_fail[3 * t + 1] += dp;
                                w.st.zp_fail[3 * t + 2] += (dp > cap as u64) as u64;
                            }
                        }
                    }
                    if found.is_some() {
                        break;
                    }
                }
                if found.is_some() || !many {
                    break;
                }
            }
            let Some(f) = found else {
                // P1: never `no-access` in plane mode (a no-access net would leave every later pass)
                if !failed {
                    plan.reason = if strict { "strict-fail" } else { "blocked" };
                }
                if targets.is_empty() {
                    // only groups without access are left
                    w.st.fails_noaccess += 1;
                    break false;
                }
                // forest (as plan_net_x): nothing reaches the groups left from the plane; a new tree at the hardest
                let fseed = if self.forest { (0..ng).filter(|&g| !conn[g] && !info.groups[g].acc.is_empty()).min_by_key(|&g| info.groups[g].acc.len()) } else { None };
                let Some(g) = fseed else { break false };
                failed = true;
                conn[g] = true;
                if many {
                    let acc_nodes: Vec<u32> = info.groups[g].acc.iter().map(|a| a.node).collect();
                    update_dist(&mut gdist, &conn, &mut acc_nodes.into_iter());
                }
                continue;
            };
            let src: Option<&Access> = if f.src_tag == TREE_TAG {
                None
            } else if f.src_tag & PLANE_BIT != 0 {
                let si = (f.src_tag & !PLANE_BIT) as usize;
                // P3: a layer change of the path within hole-to-hole of its own site via; that site is off for this plan
                if self.pt_path_hits_site(chk, ni, si, &f) {
                    banned[si] = true;
                    continue;
                }
                self.pt_push_site(chk, ni, si, &f, &mut plan, &mut own_vias, &mut tree);
                pn.sites[si].ends.iter().find(|e| e.node == f.nodes[0])
            } else {
                Some(info.groups[(f.src_tag >> 16) as usize].access((f.src_tag & 0xffff) as usize))
            };
            let tg = (f.tgt_tag >> 16) as usize;
            let tgt = info.groups[tg].access((f.tgt_tag & 0xffff) as usize);
            self.plan_path(chk, ni, &mut plan, &mut own_vias, &f, src, Some(tgt));
            tree.extend_from_slice(&f.nodes);
            conn[tg] = true;
            if many {
                update_dist(&mut gdist, &conn, &mut f.nodes.iter().copied());
            }
        };
        // P1: complete = every group connected and no forest seed
        plan.complete = ok;
        if ok {
            plan.reason = "";
        }
        plan
    }

    // ------------------------------------------------------------------ PCBR_S3_ZPOCKET: pockets of the plane-mode nets

    /// PCBR_S3_ZPOCKET: THE SEED RULE (design\H_ZPOCKET_SEED_FABLE.md §3, the director's ruling 11-21): the one group of
    /// pocket pk of net ni that starts a plan as its forest seed, none of the pocket's groups being connected then. The
    /// group with the fewest access candidates, ties to the lowest group index: the group today's forest rule (pt_plan,
    /// `min_by_key`, which keeps the first minimum) would seed in that pocket. None if no group of it has access.
    pub(super) fn zpocket_seeds(&self, ni: usize, pk: usize, conn: &[bool]) -> Option<usize> {
        let info = &self.nets[ni];
        self.pt.zp.pockets[pk].groups.iter().copied().filter(|&g| !conn[g] && !info.groups[g].acc.is_empty()).min_by_key(|&g| info.groups[g].acc.len())
    }

    /// PCBR_S3_ZPOCKET: the labels of every plane-mode net at the set-up (fixed copper only).
    pub(super) fn zp_detect(&mut self, chk: &Checker) {
        let all: Vec<usize> = (0..self.nets.len()).collect();
        self.zp_label(chk, &all);
    }

    /// PCBR_S3_ZPOCKET labels of the nets `nets` on a board without their S3 copper (the set-up; tests).
    pub(super) fn zp_label(&mut self, chk: &Checker, nets: &[usize]) {
        self.zp_label_x(ZpChk::Ro(chk), nets);
    }

    /// PCBR_S3_ZPOCKET labels of the nets `nets` on a board that may hold their S3 copper (the switch, phase 1): each
    /// labelled net with S3 copper is lifted off the board for its closures and put back exactly (zp_lift, zp_drop).
    pub(super) fn zp_label_mut(&mut self, chk: &mut Checker, nets: &[usize]) {
        self.zp_label_x(ZpChk::Rw(chk), nets);
    }

    /// PCBR_S3_ZPOCKET labels of the nets `nets` that are in plane mode with two groups or more (design\
    /// H_ZPOCKET_SEED_FABLE.md §2, §5; the director's ruling 11-21). Their pockets are made anew; every other net keeps
    /// its own. Per net two tiers of zp_closure: the true pockets with the net's via permission (`vias_ok`), then the
    /// soft ones with vias off, among the groups the first tier left open. Only while wall_final holds, as WALL's
    /// floods (S2 may still open layers to the nets); otherwise the labelling waits for the switch (`pending`), and the
    /// first labelling after the wait labels every net. On worker 0 and the work clock, not counted as searches or
    /// failed searches. A net's own S3 copper is off the board while it is labelled (`ck` writable; review 甲-1: a plan
    /// runs with the net ripped, and on a board with checker-type rules the net's own vias are hard to its via moves
    /// within hole-to-hole); other nets' S3 copper stays, passable as in negotiation.
    fn zp_label_x(&mut self, mut ck: ZpChk, nets: &[usize]) {
        if !self.wall_final(&ck.get().board) {
            self.pt.zp.pending = true;
            self.pt.zp.waits += 1;
            return;
        }
        let all: Vec<usize>;
        let nets = if self.pt.zp.pending {
            all = (0..self.nets.len()).collect();
            &all[..]
        } else {
            nets
        };
        self.pt.zp.pending = false;
        let list: Vec<usize> = nets.iter().copied().filter(|&ni| self.pt_mode(ni) && self.nets[ni].groups.len() >= 2).collect();
        self.pt.zp.runs += 1;
        self.pt.zp.nets += list.len();
        if list.is_empty() {
            return;
        }
        let t0 = std::time::Instant::now();
        let mut w = self.w0.take().expect("worker 0");
        let (u0, x0) = (work_s(&w.st), w.st.segr[7]);
        let c0 = (w.st.searches, w.st.fail_searches, w.st.fail_pops);
        let (nocap, chain) = (w.nocap, w.chain);
        w.nocap = true;
        // review 甲-2: a via also from a node a via reached, so that the closure (pocket -> outside) reaches whatever a
        // plan (outside -> pocket) reaches. With one span a second via at the same point reaches no layer the first
        // could not: left off there (the searches stay those of 9d96657)
        w.chain = ck.get().board.spans.len() > 1;
        let mut run = ZpRun { u0, work_cap: ZP_BUDGET_FRAC * self.limit / self.wscale.max(1e-9), ..ZpRun::default() };
        let mut found: Vec<(usize, Vec<usize>, u64, bool)> = Vec::new();
        for &ni in &list {
            let held = match &mut ck {
                ZpChk::Rw(c) if !self.rts[ni].items.is_empty() => Some(self.zp_lift(c, ni)),
                _ => None,
            };
            let chk = ck.get();
            let vias0 = self.nets[ni].vias;
            let ng = self.nets[ni].groups.len();
            let mut skip = vec![false; ng];
            let cu = self.zp_copper(chk, ni);
            let sites = self.zp_site_targets(ni);
            for hard in [true, false] {
                self.nets[ni].vias = hard && self.nets[ni].vias_ok;
                let ps = if self.chku { crate::check::with_units(|c| self.zp_closure(&mut w, chk, ni, &skip, &cu, &sites, hard, &mut run, Uc(Some(c)))) } else { self.zp_closure(&mut w, chk, ni, &skip, &cu, &sites, hard, &mut run, Uc(None)) };
                for (g, pops) in ps {
                    for &x in &g {
                        skip[x] = true;
                    }
                    found.push((ni, g, pops, !hard));
                }
            }
            self.nets[ni].vias = vias0;
            if let (Some(h), ZpChk::Rw(c)) = (held, &mut ck) {
                self.zp_drop(c, ni, h);
            }
        }
        (w.nocap, w.chain) = (nocap, chain);
        (w.st.searches, w.st.fail_searches, w.st.fail_pops) = c0;
        let work = work_s(&w.st) - u0;
        let xs = (w.st.segr[7] - x0) as f64 * W_U;
        self.w0 = Some(w);
        self.tick(work);
        if self.chku {
            let sh = self.take_shared_excess();
            self.xt += (xs + sh) * self.wscale;
        }
        let zp = &mut self.pt.zp;
        zp.probed += run.probed;
        zp.pops += run.pops;
        zp.capped += run.capped;
        zp.soft_capped += run.soft_capped;
        zp.regrow += run.regrow;
        zp.budget_hit += run.budget_hit as u64;
        zp.cu_out += run.cu_out;
        zp.cu_grp += run.cu_grp;
        zp.work_s += work * self.wscale;
        zp.wall_s += t0.elapsed().as_secs_f64();
        // the pockets: the other nets' kept, these nets' new ones; in net, tier, first-group order
        let redo: HashSet<usize> = list.iter().copied().collect();
        let mut pockets: Vec<ZPocket> = Vec::new();
        for p in std::mem::take(&mut zp.pockets) {
            if redo.contains(&p.ni) {
                zp.prior_marks += p.marks.load(Relaxed);
            } else {
                pockets.push(p);
            }
        }
        for (ni, groups, pops, soft) in found {
            let acc_n = groups.iter().map(|&g| self.nets[ni].groups[g].acc.len()).collect();
            pockets.push(ZPocket { ni, groups, acc_n, pops, soft, marks: AtomicU64::new(0) });
        }
        pockets.sort_by_key(|p| (p.ni, p.soft, p.groups[0]));
        for pn in self.pt.nets.iter_mut() {
            pn.zp.clear();
            pn.zpk.clear();
        }
        for (pk, p) in pockets.iter().enumerate() {
            let ng = self.nets[p.ni].groups.len();
            let pn = &mut self.pt.nets[p.ni];
            if pn.zp.is_empty() {
                pn.zp = vec![NOZP; ng];
            }
            for &g in &p.groups {
                pn.zp[g] = pk as u32;
            }
            pn.zpk.push(pk);
        }
        self.pt.zp.pockets = pockets;
        // PCBR_ZPOCKET_DUMP (diagnostic, read only with the switch on): per group of the nets just labelled its pads,
        // whether it was on the plane at set-up, its access and site counts and its pocket (t true / s soft / - none),
        // on stderr
        if std::env::var_os("PCBR_ZPOCKET_DUMP").is_some() {
            let b = &ck.get().board;
            for &ni in &list {
                let pn = &self.pt.nets[ni];
                let name = encode_str(&b.nets[self.nets[ni].net as usize].name);
                for (gi, g) in self.nets[ni].groups.iter().enumerate() {
                    let pk = pn.zp.get(gi).copied().unwrap_or(NOZP);
                    let t = if pk == NOZP { "-" } else if self.pt.zp.pockets[pk as usize].soft { "s" } else { "t" };
                    let pads: Vec<String> = g.pads.iter().map(|&p| { let pad = &b.pads[p as usize]; encode_str(&format!("{}.{}", b.fps[pad.fp as usize].reference, pad.num)) }).collect();
                    eprintln!("ZPDUMP {} {} j0={} acc={} sites={} zp={} pads={}", name, gi, pn.joined0.get(gi).copied().unwrap_or(false) as u8, g.acc.len(), pn.gsites.get(gi).map_or(0, |v| v.len()), t, pads.join(","));
                }
            }
            eprintln!("ZPDUMP end labelling={} nets={} probed={} pops={} capped={} budget_hit={}", self.pt.zp.runs, list.len(), self.pt.zp.probed, self.pt.zp.pops, self.pt.zp.capped, self.pt.zp.budget_hit);
        }
    }

    /// PCBR_S3_ZPOCKET (review 甲-1): net ni's S3 copper off the board for its closures, the board a plan of it sees
    /// (route_net plans a ripped net; probe_net rips for its floods for the same reason). zp_drop puts it back.
    pub(super) fn zp_lift(&mut self, chk: &mut Checker, ni: usize) -> ZpHeld {
        let rt = self.snapshot(ni);
        let seed = self.seeds.get(ni).cloned();
        let owner = rt.items.iter().map(|&id| self.owner.get(id as usize).copied().unwrap_or(NO_OWNER)).collect();
        self.rip(chk, ni);
        ZpHeld { rt, seed, owner }
    }

    /// PCBR_S3_ZPOCKET (review 甲-1): what zp_lift took, back exactly. rip freed the items' ids in item order and the
    /// routed index hands out the last freed id first, so the pieces committed in reverse order get their old ids back
    /// (nothing is added to or removed from the board in between: the closures only read it), with the same item
    /// contents and rule masks (functions of the piece); the free list ends as it was. Then the old owners (a LOCKED
    /// net stays locked), the whole NetRt and the seed slot. Neither the move caches nor pres / hist are touched by a
    /// rip or a commit. Only the items' entries inside their index buckets move to the bucket's end; the checker sorts
    /// every query and S3's replicas (seg_routed_x, via_routed) do not depend on that order.
    pub(super) fn zp_drop(&mut self, chk: &mut Checker, ni: usize, h: ZpHeld) {
        let ZpHeld { mut rt, seed, owner } = h;
        for pc in rt.pieces.iter().rev() {
            self.commit_piece(chk, ni, pc.clone());
        }
        let back = std::mem::take(&mut self.rts[ni]);
        // fix review 丙-1: the ids came back (LIFO free list, one item per piece); checked in tests and debug builds
        if cfg!(test) || cfg!(debug_assertions) {
            assert!(back.items.iter().rev().eq(rt.items.iter()), "zp_drop: ids {:?} for {:?}", back.items, rt.items);
        }
        rt.pieces = back.pieces.into_iter().rev().collect();
        rt.items = back.items.into_iter().rev().collect();
        for (&id, &o) in rt.items.iter().zip(&owner) {
            self.owner[id as usize] = o;
        }
        self.rts[ni] = rt;
        if let (Some(s), Some(slot)) = (seed, self.seeds.get_mut(ni)) {
            *slot = s;
        }
    }

    /// One tier of the pocket labels of plane-mode net ni (design\H_ZPOCKET_SEED_FABLE.md §2): `S3::search` as
    /// probe_groups calls it (negotiation legality, whole board, no guide, no length cap, no heuristic box; vias as
    /// zp_label set nets[ni].vias: the net's `vias_ok` in the true tier, also in a planar attempt), at most ZP_CAP pops.
    /// Sources: the component's groups' endpoints as group_endpoints gives them on the copper now, and the nodes of the
    /// net's own copper that touches them and no group outside (zp_copper). Targets: the outside, zp_outside (the one
    /// place it is defined). The groups not labelled yet are no targets: the search runs through them. One search per
    /// group not labelled yet, then the closure: while a search runs empty below the cap having reached groups not in
    /// the component (an endpoint or a copper node of theirs), they join the component's sources and it searches again
    /// (`regrow`); a search that runs empty below the cap and reaches no new group labels the component a pocket. One
    /// that reaches a target or passes the cap labels the component and every group it reached open (better to miss a
    /// pocket than to label one wrongly). `skip`: groups left out (the true pockets, in the soft tier). `sites`: the
    /// net's site targets (zp_site_targets). Returns the pockets (ascending groups, the last search's pops).
    #[allow(clippy::too_many_arguments)]
    fn zp_closure(&self, w: &mut Worker, chk: &Checker, ni: usize, skip: &[bool], cu: &[(Vec<usize>, Vec<u32>)], sites: &[Endpoint], hard: bool, run: &mut ZpRun, uc: Uc) -> Vec<(Vec<usize>, u64)> {
        let info = &self.nets[ni];
        let pn = &self.pt.nets[ni];
        let ng = info.groups.len();
        let lat = &self.lat;
        let full = (0i64, 0i64, lat.nx as i64 - 1, lat.ny as i64 - 1);
        let mut ep: Vec<Vec<Endpoint>> = vec![Vec::new(); ng];
        for gi in 0..ng {
            if !skip[gi] && !info.groups[gi].acc.is_empty() {
                self.group_endpoints(&mut w.buf, &mut w.st.segr, chk, ni, gi, false, PRES0, &mut ep[gi], uc);
            }
        }
        // 0 not labelled, 1 open (on the plane through its fixed copper at set-up, or reaches a target), 2 pocket, 3 not
        // asked (skipped, no access, no endpoint)
        let mut lab: Vec<u8> = (0..ng).map(|gi| if ep[gi].is_empty() { 3 } else if pn.joined0.get(gi).copied().unwrap_or(false) { 1 } else { 0 }).collect();
        // per group the own-copper components that touch it (sources of its component unless they lie outside)
        let mut cu_of: Vec<Vec<usize>> = vec![Vec::new(); ng];
        for (k, (gs, _)) in cu.iter().enumerate() {
            for &g in gs {
                cu_of[g].push(k);
            }
        }
        let mut out = Vec::new();
        let (mut targets, mut src) = (Vec::new(), Vec::new());
        let mut first = true;
        'groups: for gi in 0..ng {
            if lab[gi] != 0 {
                continue;
            }
            let mut mem = vec![gi];
            let mut inm = vec![false; ng];
            inm[gi] = true;
            loop {
                if run.pops >= ZP_BUDGET_POPS || (work_s(&w.st) - run.u0) > run.work_cap {
                    run.budget_hit = true;
                    break 'groups;
                }
                targets.clear();
                let n_out = self.zp_outside(ni, &lab, skip, &ep, cu, sites, &mut targets);
                if first && hard {
                    run.cu_out += n_out as u64;
                    run.cu_grp += (cu.len() - n_out) as u64;
                    first = false;
                }
                src.clear();
                for &m in &mem {
                    src.extend_from_slice(&ep[m]);
                    for &k in &cu_of[m] {
                        if !zp_cu_outside(&cu[k].0, &lab, skip) {
                            src.extend(cu[k].1.iter().map(|&n| Endpoint { node: n, cost: 0.0, tag: ((m as u32) << 16) | 0xffff }));
                        }
                    }
                }
                let p0 = w.astar.total_pops;
                // EARLYFAIL merge rule 1 (as 0005a49): the closure reads the search's reached set, which an early end
                // would cut short: never hooked
                let f = self.search(w, chk, ni, &[], &src, &targets, &[], false, PRES0, full, 0, uc, ZP_CAP, false);
                let dp = w.astar.total_pops - p0;
                run.probed += 1;
                run.pops += dp;
                // the groups not labelled yet, outside the component, that the search reached
                let grown: Vec<usize> = (0..ng)
                    .filter(|&k| lab[k] == 0 && !inm[k] && (ep[k].iter().any(|e| w.astar.reached(e.node)) || cu_of[k].iter().any(|&c| !zp_cu_outside(&cu[c].0, &lab, skip) && cu[c].1.iter().any(|&n| w.astar.reached(n)))))
                    .collect();
                let empty = f.is_none() && dp <= ZP_CAP as u64;
                if !empty {
                    if f.is_none() {
                        if hard {
                            run.capped += 1;
                        } else {
                            run.soft_capped += 1;
                        }
                    }
                    for &k in mem.iter().chain(&grown) {
                        lab[k] = 1;
                    }
                    break;
                }
                if grown.is_empty() {
                    for &k in &mem {
                        lab[k] = 2;
                    }
                    mem.sort_unstable();
                    out.push((mem, dp));
                    break;
                }
                run.regrow += 1;
                for k in grown {
                    inm[k] = true;
                    mem.push(k);
                }
            }
        }
        out
    }

    /// PCBR_S3_ZPOCKET: the site part of zp_outside for plane-mode net ni, made once per net and labelling (review 丙-2;
    /// the sites do not change while a net is labelled): every site of the net, live or not, its end nodes, then the
    /// lattice nodes next to its via's land (the class's land radius of its span, zp_near) on every layer of its span
    /// (the barrel; its end list may name fewer layers).
    pub(super) fn zp_site_targets(&self, ni: usize) -> Vec<Endpoint> {
        let lat = &self.lat;
        let pn = &self.pt.nets[ni];
        let mut targets = Vec::new();
        let mut near = Vec::new();
        for (si, s) in pn.sites.iter().enumerate() {
            let tag = PLANE_BIT | si as u32;
            targets.extend(s.ends.iter().map(|e| Endpoint { node: e.node, cost: 0.0, tag }));
            let lm = self.pt.span_lm.get(s.span as usize).copied().unwrap_or(0);
            let land = pn.land.get(s.span as usize).copied().unwrap_or(0);
            near.clear();
            for l in 0..lat.nl {
                if lm & layer_bit(l) != 0 {
                    zp_near(lat, l, s.p, land, &mut near);
                }
            }
            targets.extend(near.iter().map(|&n| Endpoint { node: n, cost: 0.0, tag }));
        }
        targets
    }

    /// PCBR_S3_ZPOCKET: the outside of plane-mode net ni for one pocket search, the one place it is defined (the
    /// coordinator's PTFAST warning 11-21: anything a plan could use as a source), into `targets`, in this order:
    /// - `sites`: every site of the net (zp_site_targets);
    /// - every group labelled open (lab 1: on the plane at set-up, or found open): its endpoints and every access node;
    /// - the net's own copper on the board (zp_copper: fixed vias and tracks; S3's copper only where zp_label_x did not
    ///   lift it) that touches no group, or a group labelled open, or a group not asked that is not skipped
    ///   (zp_cu_outside): all its nodes.
    /// Own copper touching only groups not labelled yet (or pockets, or skipped groups) is theirs: sources of their
    /// component (zp_closure), not outside. Returns the number of own-copper components counted outside.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn zp_outside(&self, ni: usize, lab: &[u8], skip: &[bool], ep: &[Vec<Endpoint>], cu: &[(Vec<usize>, Vec<u32>)], sites: &[Endpoint], targets: &mut Vec<Endpoint>) -> usize {
        targets.extend_from_slice(sites);
        for (gk, g) in self.nets[ni].groups.iter().enumerate() {
            if lab[gk] == 1 {
                let tag = (gk as u32) << 16;
                targets.extend_from_slice(&ep[gk]);
                targets.extend(g.all_access().map(|a| Endpoint { node: a.node, cost: 0.0, tag }));
            }
        }
        let mut n_out = 0usize;
        for (gs, nodes) in cu {
            if zp_cu_outside(gs, lab, skip) {
                n_out += 1;
                targets.extend(nodes.iter().map(|&n| Endpoint { node: n, cost: 0.0, tag: 0xffff }));
            }
        }
        n_out
    }

    /// PCBR_S3_ZPOCKET: the own copper of net ni on the board now, every track and via of the net in the checker (fixed,
    /// or S3's committed copper) joined as opt::topo::NetTopo joins it: per component the groups whose pads it touches
    /// (ascending) and its lattice nodes (ascending, zp_near: a via's next to its land on every layer of it, a track's
    /// next to its copper at points at most a pitch apart along it).
    pub(super) fn zp_copper(&self, chk: &Checker, ni: usize) -> Vec<(Vec<usize>, Vec<u32>)> {
        let info = &self.nets[ni];
        let lat = &self.lat;
        let ids: Vec<ItemId> = chk.routed.iter().filter(|(_, it)| it.net == info.net).map(|(id, _)| id).collect();
        if ids.is_empty() {
            return Vec::new();
        }
        let t = NetTopo::build(chk, info.net, &ids, &[]);
        let (nlab, plab) = t.labels();
        let mut grp_of: HashMap<PadId, usize> = HashMap::new();
        for (gi, g) in info.groups.iter().enumerate() {
            for &p in &g.pads {
                grp_of.insert(p, gi);
            }
        }
        let mut comps: BTreeMap<usize, (Vec<usize>, Vec<u32>)> = BTreeMap::new();
        for (si, s) in t.segs.iter().enumerate() {
            let e = &mut comps.entry(nlab[t.seg_nodes[si].0]).or_default().1;
            let (dx, dy) = (s.b.x - s.a.x, s.b.y - s.a.y);
            let n = (((dx as f64).hypot(dy as f64) / lat.pitch as f64).ceil() as i64).max(1);
            for k in 0..=n {
                zp_near(lat, s.layer, Pt::new(s.a.x + dx * k / n, s.a.y + dy * k / n), s.width / 2, e);
            }
        }
        for v in &t.vias {
            let Some(&n0) = t.node_of.get(&(v.top, v.p)) else { continue };
            let r = chk.routed.get(v.id).map_or(0, |it| it.r);
            let e = &mut comps.entry(nlab[n0]).or_default().1;
            for l in v.top..=v.bot {
                zp_near(lat, l, v.p, r, e);
            }
        }
        for (k, &pid) in t.pads.iter().enumerate() {
            if let (Some(c), Some(&gi)) = (comps.get_mut(&plab[k]), grp_of.get(&pid)) {
                c.0.push(gi);
            }
        }
        comps
            .into_values()
            .filter(|c| !c.1.is_empty())
            .map(|(mut g, mut n)| {
                g.sort_unstable();
                g.dedup();
                n.sort_unstable();
                n.dedup();
                (g, n)
            })
            .collect()
    }

    /// STATs of PCBR_S3_ZPOCKET (written only when it is on, after planetgt_fail_searches / planetgt_fail_pops). `st`:
    /// the workers' counters summed.
    pub(super) fn zp_stats(&self, chk: &Checker, r: &mut Routes, st: &WStats) {
        let b = &chk.board;
        let zp = &self.pt.zp;
        stat1(r, "zpocket_mode", self.pt.cfg.zpocket);
        stat1(r, "zpocket_labellings", zp.runs);
        stat1(r, "zpocket_label_waits", zp.waits);
        stat1(r, "zpocket_label_pending", zp.pending as u8);
        stat1(r, "zpocket_label_nets", zp.nets);
        // the probe's cost (against the failed searches it saves: planetgt_fail_searches, planetgt_fail_pops)
        stat1(r, "zpocket_probed", zp.probed);
        stat1(r, "zpocket_probe_pops", zp.pops);
        stat1(r, "zpocket_probe_work_s", format!("{:.3}", zp.work_s));
        stat1(r, "zpocket_probe_seconds", format!("{:.3}", zp.wall_s));
        stat1(r, "zpocket_capped", zp.capped);
        stat1(r, "zpocket_soft_capped", zp.soft_capped);
        stat1(r, "zpocket_regrow", zp.regrow);
        stat1(r, "zpocket_budget_hit", zp.budget_hit);
        stat1(r, "zpocket_copper_outside", zp.cu_out);
        stat1(r, "zpocket_copper_group", zp.cu_grp);
        // the final copper's components (pt_comps without the plane root), per net with a pocket
        let mut comps: HashMap<usize, Vec<usize>> = HashMap::new();
        for p in &zp.pockets {
            comps.entry(p.ni).or_insert_with(|| self.pt_comps(p.ni, &self.rts[p.ni], false));
        }
        let mut rows: Vec<(usize, usize, usize)> = Vec::new();
        for (soft, pre) in [(false, "zpocket_"), (true, "zpocket_soft_")] {
            let ks: Vec<usize> = (0..zp.pockets.len()).filter(|&k| zp.pockets[k].soft == soft).collect();
            let mut hist: BTreeMap<usize, usize> = BTreeMap::new();
            let (mut joined, mut joins) = (0usize, 0usize);
            for &k in &ks {
                let p = &zp.pockets[k];
                *hist.entry(p.groups.len()).or_default() += 1;
                let c = &comps[&p.ni];
                let np = self.rts[p.ni].pieces.len();
                let roots: Vec<usize> = p.groups.iter().map(|&g| c[np + g]).collect();
                let mut u = roots.clone();
                u.sort_unstable();
                u.dedup();
                let j = roots.len() - u.len();
                joins += j;
                joined += roots.iter().filter(|&&x| roots.iter().filter(|&&y| y == x).count() >= 2).count();
                rows.push((p.groups.len(), k, j));
            }
            stat1(r, &format!("{}pockets", pre), ks.len());
            stat1(r, &format!("{}groups", pre), if hist.is_empty() { "-".to_string() } else { hist.iter().map(|(n, c)| format!("{}:{}", n, c)).collect::<Vec<_>>().join(",") });
            stat1(r, &format!("{}pocket_groups", pre), ks.iter().map(|&k| zp.pockets[k].groups.len()).sum::<usize>());
            stat1(r, &format!("{}seeded", pre), ks.iter().filter(|&&k| zp.pockets[k].marks.load(Relaxed) > 0).count());
            stat1(r, &format!("{}joined", pre), joined);
            stat1(r, &format!("{}joins", pre), joins);
            let t = if soft { 3 } else { 0 };
            stat1(r, &format!("{}fail_searches", pre), st.zp_fail[t]);
            stat1(r, &format!("{}fail_pops", pre), st.zp_fail[t + 1]);
            stat1(r, &format!("{}fail_cap", pre), st.zp_fail[t + 2]);
        }
        stat1(r, "zpocket_seed_marks", zp.prior_marks + zp.pockets.iter().map(|p| p.marks.load(Relaxed)).sum::<u64>());
        stat1(r, "zpocket_skip_conn", zp.skip_conn.load(Relaxed));
        stat1(r, "zpocket_skip_acc", zp.skip_acc.load(Relaxed));
        // the largest pockets: tier (t / s), net, groups, joins in the final copper, seeds, the first group's first pad,
        // the pops of the search that closed it
        rows.sort_by_key(|&(n, k, _)| (std::cmp::Reverse(n), k));
        let top: Vec<String> = rows
            .iter()
            .take(16)
            .map(|&(n, k, j)| {
                let p = &zp.pockets[k];
                let pad = &b.pads[self.nets[p.ni].groups[p.groups[0]].pads[0] as usize];
                let at = format!("{}.{}", b.fps[pad.fp as usize].reference, pad.num);
                format!("{}:{}:{}:{}:{}:{}:{}", if p.soft { "s" } else { "t" }, encode_str(&b.nets[self.nets[p.ni].net as usize].name), n, j, p.marks.load(Relaxed), encode_str(&at), p.pops)
            })
            .collect();
        stat1(r, "zpocket_top", if top.is_empty() { "-".to_string() } else { top.join(",") });
    }
}
