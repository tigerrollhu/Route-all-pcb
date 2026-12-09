//! Exact rule checker, relations 1-7 of ARCH 搂1.2 (8 thermal = M3, 9 dangling = S5, 10 = length.rs).
//! Owner: B. The pub API below is frozen for C and D (API.md); internals may change.
use crate::board::*;
use crate::geom::{shape_ge, shapes_touch, BBox, Pt, Shape};
use crate::index::{ItemId, RoutedGeom, RoutedIndex, RoutedItem, StaticIndex};
use crate::routes::{is_octilinear, Routes};

/// Which relation an obstacle conflict violates.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Rel {
    Clearance,
    HoleClearance,
    HoleToHole,
    Edge,
    Mask,
    Keepout,
    /// PCBR_DRCFIX=1: KiCad's holes_co_located (two drills at one centre; via-via only when their layer sets share
    /// two copper layers or more, so stacked µvias on adjacent spans stay legal). Never produced with the switch off.
    Colocated,
}

/// The layers of a layer set, ascending.
#[inline]
fn layers_of(m: LayerSet) -> impl Iterator<Item = LayerId> {
    (0..64u32).filter(move |&l| m & (1u64 << l) != 0).map(|l| l as LayerId)
}

/// PCBR_DRCFIX=1 (rung H): holes_co_located, too_many_vias, graphic mask apertures owned per KiCad item, S3 / S5 via
/// reuse at a same-net via, S5's dead-end trim. Unset or any other value: off, every stage as at b4776a4. Read by
/// `Checker::new`; stages ask `Checker::drcfix`.
pub fn drcfix_env() -> bool {
    std::env::var("PCBR_DRCFIX").map(|s| s.trim() == "1").unwrap_or(false)
}

/// PCBR_DRCFIX_CN=1 (rung H drcfix2; acts only where the dead-end trim runs: `pcbr opt` under PCBR_DRCFIX=1, and
/// `pcbr deadend`): the trim (opt/deadend.rs) joins two items that are not zone fills as KiCad 7+'s CN_VISITOR does,
/// when their copper shapes touch on a shared connection layer, not by KiCad 6's anchors (a track over a ball it
/// crosses between its ends, the centre just outside the track: H22's U3 row 10). Unset or any other value: off, the
/// trim as at 9e5c0a1. Read by `Checker::new`; the trim asks `Checker::drcfix_cn`.
pub fn drcfix_cn_env() -> bool {
    std::env::var("PCBR_DRCFIX_CN").map(|s| s.trim() == "1").unwrap_or(false)
}

/// PCBR_FILL_HOLEKO (rung H; design\H_FILL_CALIBRATION.md §3.1, §4): the zone-fill model's knockout of a routed via
/// with a land on the layer. Unset or any other value (0): its land only, as at 467263b. `1`: also its hole by the hole
/// clearance, as KiCad's filler knocks out both: one circle of radius max(land r + max(zone clr, clr), drill r +
/// max(zone clr, hclr, hole clearance)), so where the land term is the larger nothing changes. `2`: 1, and every
/// routed knockout (tracks and vias, every branch) grows by HOLEKO_MARGIN_NM. Read by `Checker::new`; the fill model
/// (`Checker::fill_cut`: fill_obstacles, knocked_out, thermal_status' spoke knockouts, detail\pt.rs raster_cut and the
/// PLANETGT site filters) asks `Checker::holeko`.
pub fn holeko_env() -> u8 {
    match std::env::var("PCBR_FILL_HOLEKO").map(|s| s.trim().to_string()).as_deref() {
        Ok("1") => 1,
        Ok("2") => 2,
        _ => 0,
    }
}

/// PCBR_FILL_HOLEKO=2: KiCad's fill reaches this much beyond the model's knockout circle (nm). KiCad grows every
/// knockout by its extra clearance, 0.5 um (measured +498 to +500 nm at the tangent point on all 24 pours of
/// H_FILL_CALIBRATION §3.1), and polygonises it ERROR_OUTSIDE at the board's max error, 5 um (ARC_HIGH_DEF; every
/// calibrated board), so between its vertices the knockout polygon lies up to 5 um outside the circle. 0.5 + 5 = 5.5
/// um, rounded up to the 6 um the calibration validated (its "+ hole knockout + 6 um" row: 0 violations, no stricter
/// point). Truth strict: the model's core threshold then sits at or beyond KiCad's eroded fill everywhere.
pub const HOLEKO_MARGIN_NM: i64 = 6_000;

/// Non-geometric rule failures.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum RuleKind {
    /// no TRACKRULE row for (class, layer)
    NoTrackRule,
    /// width outside the applicable row's window (also: neck-down profile outside its region)
    Width,
    /// no VIARULE row for (class, span): span not allowed for this net
    NoViaRule,
    /// net has vcap 0
    ViaForbidden,
    /// via land on same-net pad copper of a footprint without vip (VIPNOFIT: and not the grant of `Board::vip_grant`,
    /// a via centred on that pad of a footprint with a VIPIN record, with its padstack)
    ViaInPad,
    /// core point outside the board outline
    OutsideBoard,
    /// not 0/45/90 degrees, or zero length
    NotOctilinear,
    /// layer is not a routable signal layer
    LayerRole,
    /// via diameter, drill or annular ring below the board minimum (relation 6)
    ViaSize,
    /// layer rule P3 relation 1 (LAYERS_MERGED.md §3 P3, SIGNOFF_LB.md D1): a track of a signal net (no zone of
    /// its own on the layer) on a plane of class K, R1, R2 or R3, outside a logged opening (routes `LOPEN`)
    ClosedPlane,
    /// layer rule P3 relation 2: a track of a rule class on a layer its class ban forbids (board `LBAN`)
    ClassBan,
}

/// One conflicting item returned by `legal_segment` / `legal_via`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Conflict {
    /// static obstacle (Board::statics index): hard, never negotiable
    Static(StaticId, Rel),
    /// routed copper of another net (or a hole-to-hole hit of any net): negotiable in S3
    Routed(ItemId, Rel),
    /// rule failure: hard
    Rule(RuleKind),
}

impl Conflict {
    /// Static or rule conflict: the move is illegal whatever is ripped up.
    pub fn is_hard(&self) -> bool {
        !matches!(self, Conflict::Routed(..))
    }
    pub fn routed_id(&self) -> Option<ItemId> {
        match self {
            Conflict::Routed(id, _) => Some(*id),
            _ => None,
        }
    }
}

/// Relation 8 state of one THERMAL record (`Checker::thermal_status`).
#[derive(Clone, Debug)]
pub struct ThermalStat {
    /// index into `Board::thermals`
    pub idx: usize,
    /// spokes the bare fill holds
    pub avail: u32,
    /// of those, spokes no foreign routed copper cuts
    pub alive: u32,
    /// same-net tracks leaving the pad through the gap (KiCad's DRC counts them as spokes)
    pub manual: u32,
    /// spokes KiCad's DRC counts from the fill: `alive` when that reaches the minimum, else the runs of the pad
    /// outline (gap/2) inside the added strips of any pad of the zone and layer, joined to the zone
    pub fill: u32,
    /// runs on strips cut off from the zone (an island touching only this pad: KiCad's "ignored" spokes)
    pub island: u32,
    /// routed items that cut a spoke
    pub killers: Vec<ItemId>,
    /// bit i = spoke i alive
    pub alive_mask: u32,
    /// per spoke: smallest free copper run left by the knockouts (nm; spoke width when none, -1 = not available)
    pub free_w: Vec<i64>,
}

/// One violation found by `check_routes` (file-level labels: T<i>, V<j>, PAD<pid>, HOLE<hid>, ...).
#[derive(Clone, Debug)]
pub struct Violation {
    pub rel: &'static str,
    pub a: String,
    pub b: String,
    pub layer: i32,
}

/// Board + static index + routed copper. Shared read-only (&self) during a routing batch,
/// mutated (&mut self) only to commit or rip items.
pub struct Checker {
    pub board: Board,
    pub stat: StaticIndex,
    pub routed: RoutedIndex,
    /// custom-rule term masks of routed items (index = ItemId; FORMAT.md Change 2026-11-14b)
    rmask: Vec<TMask>,
    /// layers where a routed via has copper (index = ItemId; u64::MAX = every span layer; routes VFLASH)
    vflash: Vec<LayerSet>,
    /// board outline accelerator (the outline is fixed once the board is read)
    og: Option<OutlineGrid>,
    /// layer rule P3 (merged layer records, FORMAT.md Change 2026-11-14i; all empty without them): the layers of
    /// class K, R1, R2, R3; per net the layers where it has a zone; per rule class the layers its bans forbid
    closed: LayerSet,
    zone_layers: Vec<LayerSet>,
    ban_layers: Vec<LayerSet>,
    /// logged openings of reserve planes (routes `LOPEN`): layer and region, None = the whole layer
    openings: Vec<(LayerId, Option<BBox>)>,
    /// PCBR_DRCFIX=1 (`drcfix_env` at construction; `set_drcfix` in tests)
    drcfix: bool,
    /// PCBR_DRCFIX_CN=1 (`drcfix_cn_env` at construction; `set_drcfix_cn` in tests)
    drcfix_cn: bool,
    /// DRCFIX: a graphic mask aperture item no static copper claims belongs to the first routed net that reaches it
    /// (KiCad's first-come owner) inside `check_routes`; everywhere else (the routers' legality tests, which S3 caches
    /// as static verdicts) no routed copper may reach it
    gm_firstcome: bool,
    /// DRCFIX (H12): the area regions of checker-type rule terms (empty: no area-conditioned rule). With them, the
    /// term masks of vias and pad holes are resolved per layer for clearance and hole clearance (`via_tml`)
    area_rids: Vec<RegionId>,
    /// DRCFIX + area: per-layer term masks of routed vias near an area (index ItemId, then layer; empty = the item mask)
    rmask_l: Vec<Box<[TMask]>>,
    /// DRCFIX + area: per-layer term masks of Hole statics near an area (index static id, then layer; empty = smask)
    hmask_l: Vec<Box<[TMask]>>,
    /// PCBR_FILL_HOLEKO (`holeko_env` at construction; `set_holeko` in tests): 0 off, 1 hole knockout, 2 + margin
    holeko: u8,
    /// PCBR_S3_VIAMIN=1 (`viamin_env` at construction; `set_viamin` in tests): a new via gets the VIAMIN padstack
    /// where its land lies wholly inside a BGA region with one (`via_pad_r`)
    viamin: bool,
}

/// PCBR_S3_VIAMIN=1 (stripped; default off; 12-07): a NEW via of a router stage (S3's search and output, PLANETGT's
/// site vias, `add_via`, `legal_via`, `via_static_ok`) whose land lies wholly inside a BGA package region with a VIAMIN
/// record for its class and span (S0's PCBR_BGA_MINVIA=1, the board's own minimum through via) gets that padstack
/// (`Board::via_min`), as S1e's escape vias already do; clearances stay the VIARULE row's. Vias read from a routes file
/// keep their own padstack. Off: every via as before.
pub fn viamin_env() -> bool {
    std::env::var("PCBR_S3_VIAMIN").map(|s| s.trim() == "1").unwrap_or(false)
}

#[inline]
fn ceil_half(d: i64) -> i64 {
    (d + 1) / 2
}

thread_local! {
    /// reusable id buffers of the static queries (a stack, so nested checks get their own)
    static SCRATCH: std::cell::RefCell<Vec<Vec<u32>>> = const { std::cell::RefCell::new(Vec::new()) };
}

thread_local! {
    /// checker work units executed on this thread (REVIEW_BACKSTOP step 3; C's interface in API.md, 2026-11-15)
    static UNITS: std::cell::Cell<u64> = const { std::cell::Cell::new(0) };
}
/// PCBR_CHKUNITS=1 (read once): the counter counts; else it stays 0 and nothing else changes
static UNITS_ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
pub fn chk_units_on() -> bool {
    *UNITS_ON.get_or_init(|| std::env::var("PCBR_CHKUNITS").is_ok_and(|s| s == "1"))
}
/// PCBR_CHKBB=1 (read once; default off, 12-08): the routed part of seg_conflicts_y / via_conflicts_y (legal_segment,
/// legal_via, routed_segment, routed_via: every custom-rule board's checks) reads RoutedIndex::query_bb, the bucket ids
/// whose own bbox meets the query box, instead of every id of the buckets; same conflicts in the same order, same units.
/// Why: buckets are 4 x max_clr (H01 / H02 / H06 / H13 2 mm, H12 4 mm) while q is the shape's bbox + max_clr, so most ids
/// of the buckets were taken one by one through clr_pair / typ_pair and the exact test only to pass (lane 12-08 PROF:
/// routed checks 60-70 % of S3 on H02 / H06).
static CHKBB_ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
pub fn chkbb_on() -> bool {
    *CHKBB_ON.get_or_init(|| std::env::var("PCBR_CHKBB").is_ok_and(|s| s.trim() == "1"))
}
/// one unit = one candidate of a static or routed index query, or UNIT_VERTS polygon vertices of a `shape_ge`
pub const UNIT_VERTS: usize = 16;
/// this thread's running unit count (never reset; read differences on the same thread)
pub fn chk_units() -> u64 {
    UNITS.with(|u| u.get())
}
/// `f` with this thread's counter cell: a caller that reads the count around every checker call (S3's excess clock)
/// takes the cell once instead of one thread_local lookup per read
pub fn with_units<R>(f: impl FnOnce(&std::cell::Cell<u64>) -> R) -> R {
    UNITS.with(|u| f(u))
}
/// Adds to this thread's count (with PCBR_CHKUNITS=1). A thread_local access is an emutls call on windows-gnu, so the
/// checker counts each call into a local (`Units`) and adds once.
#[inline]
pub(crate) fn units_add(n: u64) {
    if chk_units_on() {
        UNITS.with(|u| u.set(u.get() + n))
    }
}
/// a call's units, added to the thread's count once when the call returns
struct Units(u64);
impl Drop for Units {
    #[inline]
    fn drop(&mut self) {
        if self.0 != 0 {
            units_add(self.0);
        }
    }
}
/// vertices of a polygon shape (all rings), 0 for circle and capsule
#[inline]
pub(crate) fn nv(s: &Shape) -> usize {
    match s {
        Shape::Poly { pts, .. } => pts.len(),
        Shape::General { poly, .. } => poly.rings.iter().map(|r| r.len()).sum(),
        _ => 0,
    }
}
#[inline]
fn sgu(un: &mut u64, x: &Shape, y: &Shape, t: i64) -> bool {
    *un += ((nv(x) + nv(y)) / UNIT_VERTS) as u64;
    shape_ge(x, y, t)
}

fn scratch_take() -> Vec<u32> {
    match SCRATCH.with(|s| s.borrow_mut().pop()) {
        Some(mut v) => {
            v.clear();
            v
        }
        None => Vec::with_capacity(64),
    }
}

fn scratch_put(v: Vec<u32>) {
    SCRATCH.with(|s| {
        let mut s = s.borrow_mut();
        if s.len() < 8 {
            s.push(v);
        }
    });
}

/// Closed segment pq meets the closed box [x0, x1] x [y0, y1] (exact: box overlap and the box corners not all
/// strictly on one side of the line).
fn seg_meets_box(p: Pt, q: Pt, x0: i64, y0: i64, x1: i64, y1: i64) -> bool {
    if p.x.max(q.x) < x0 || p.x.min(q.x) > x1 || p.y.max(q.y) < y0 || p.y.min(q.y) > y1 {
        return false;
    }
    let mut pos = false;
    let mut neg = false;
    for c in [Pt::new(x0, y0), Pt::new(x1, y0), Pt::new(x1, y1), Pt::new(x0, y1)] {
        let o = crate::geom::poly::orient(p, q, c);
        if o >= 0 {
            pos = true;
        }
        if o <= 0 {
            neg = true;
        }
    }
    pos && neg
}

/// Point-in-outline accelerator (`Board::inside_outline`): a closed grid cell that no outline edge touches holds
/// no boundary point, so the answer is the same everywhere in it and is stored; other cells ask the board.
struct OutlineGrid {
    x0: i64,
    y0: i64,
    w: i64,
    h: i64,
    g: i64,
    /// 0 = ask the board, 1 = inside, 2 = outside
    cells: Vec<u8>,
}

impl OutlineGrid {
    const G: i64 = 128;

    fn build(b: &Board) -> Option<OutlineGrid> {
        if b.outline.is_empty() {
            return None;
        }
        let mut bb = BBox::EMPTY;
        for o in &b.outline {
            bb = bb.union(&o.bbox());
        }
        let (w, h) = (bb.x1 - bb.x0, bb.y1 - bb.y0);
        let g = Self::G;
        // cells at least 1 nm wide: the cell bounds then strictly increase and an edge only meets cells in its
        // box's index range plus one on each side
        if w < g || h < g {
            return None;
        }
        let mut og = OutlineGrid { x0: bb.x0, y0: bb.y0, w, h, g, cells: vec![0u8; (g * g) as usize] };
        let mut touched = vec![false; (g * g) as usize];
        for o in &b.outline {
            for (p, q) in o.edges() {
                let (ix0, iy0) = og.cell(Pt::new(p.x.min(q.x), p.y.min(q.y)));
                let (ix1, iy1) = og.cell(Pt::new(p.x.max(q.x), p.y.max(q.y)));
                // neighbours too: cells share their boundary lines
                for iy in (iy0 - 1).max(0)..=(iy1 + 1).min(g - 1) {
                    for ix in (ix0 - 1).max(0)..=(ix1 + 1).min(g - 1) {
                        let k = (iy * g + ix) as usize;
                        if !touched[k] && seg_meets_box(p, q, og.bx(ix), og.by(iy), og.bx(ix + 1), og.by(iy + 1)) {
                            touched[k] = true;
                        }
                    }
                }
            }
        }
        for iy in 0..g {
            for ix in 0..g {
                let k = (iy * g + ix) as usize;
                if !touched[k] {
                    og.cells[k] = if b.inside_outline(Pt::new(og.bx(ix), og.by(iy))) { 1 } else { 2 };
                }
            }
        }
        Some(og)
    }

    #[inline]
    fn bx(&self, i: i64) -> i64 {
        self.x0 + ((self.w as i128 * i as i128) / self.g as i128) as i64
    }

    #[inline]
    fn by(&self, i: i64) -> i64 {
        self.y0 + ((self.h as i128 * i as i128) / self.g as i128) as i64
    }

    /// Cell holding p (p inside the box): bx(ix) <= p.x <= bx(ix + 1), same for y.
    #[inline]
    fn cell(&self, p: Pt) -> (i64, i64) {
        let ix = (((p.x - self.x0) as i128 * self.g as i128) / self.w as i128) as i64;
        let iy = (((p.y - self.y0) as i128 * self.g as i128) / self.h as i128) as i64;
        (ix.clamp(0, self.g - 1), iy.clamp(0, self.g - 1))
    }

    /// 1 inside, 2 outside, 0 = ask the board.
    #[inline]
    fn get(&self, p: Pt) -> u8 {
        if p.x < self.x0 || p.y < self.y0 || p.x > self.x0 + self.w || p.y > self.y0 + self.h {
            return 2; // outside every outline polygon's box
        }
        let (ix, iy) = self.cell(p);
        self.cells[(iy * self.g + ix) as usize]
    }
}

/// An added spoke strip: centre, test point, half width, alive (joined to the zone).
type Strip = (Pt, Pt, i64, bool);

/// Spoke strips whose box meets `bb`.
fn near_strips(strips: &[Strip], bb: &BBox) -> Vec<Strip> {
    strips.iter().copied().filter(|&(a, b, hw, _)| BBox::of_seg(a, b).inflate(hw + 1).overlaps(bb)).collect()
}

/// Is p in the opening (radius rho) of the fill: does some disc of radius rho holding p clear every knockout and lie
/// outside every thermal relief or inside one spoke strip? Centres sampled on 6 rings x 24 directions around p.
fn opened(p: Pt, rho: f64, kos: &[(Shape, i64)], rel: &[(Shape, i64)], strips: &[Strip]) -> bool {
    if rho <= 0.0 {
        return true;
    }
    let r = rho.ceil() as i64;
    let ok = |q: Pt| {
        let d = Shape::Circle { c: q, r: 0 };
        kos.iter().all(|(s, c)| shape_ge(&d, s, c + r))
            && (rel.iter().all(|(s, c)| shape_ge(&d, s, c + r)) || strips.iter().any(|&(a, b, hw, _)| spoke_holds(a, b, hw - r, q)))
    };
    if ok(p) {
        return true;
    }
    for ring in 1..=6 {
        let rr = rho * ring as f64 / 6.0;
        for k in 0..24 {
            let a = k as f64 * std::f64::consts::TAU / 24.0;
            if ok(Pt::new(p.x + (rr * a.cos()).round() as i64, p.y + (rr * a.sin()).round() as i64)) {
                return true;
            }
        }
    }
    false
}

/// Interval of lateral coordinates `l` at axial position `s` covered by the capsule (a, b, r) in spoke coordinates.
fn capsule_cut(a: (f64, f64), b: (f64, f64), r: f64, s: f64) -> Option<(f64, f64)> {
    let mut lo = f64::INFINITY;
    let mut hi = f64::NEG_INFINITY;
    let n = 32;
    let mut taus: Vec<f64> = (0..=n).map(|i| i as f64 / n as f64).collect();
    if (b.0 - a.0).abs() > 1e-9 {
        let t = (s - a.0) / (b.0 - a.0);
        if (0.0..=1.0).contains(&t) {
            taus.push(t);
        }
    }
    for t in taus {
        let (qs, ql) = (a.0 + t * (b.0 - a.0), a.1 + t * (b.1 - a.1));
        let ds = s - qs;
        if ds.abs() <= r {
            let h = (r * r - ds * ds).sqrt();
            lo = lo.min(ql - h);
            hi = hi.max(ql + h);
        }
    }
    if lo <= hi {
        Some((lo, hi))
    } else {
        None
    }
}

/// Smallest, over cross-sections of the spoke m->t (width w), of its largest run of copper left by the knockouts.
fn spoke_free_width(m: Pt, t: Pt, w: f64, ks: &[(Pt, Pt, f64)]) -> f64 {
    let (dx, dy) = ((t.x - m.x) as f64, (t.y - m.y) as f64);
    let len = (dx * dx + dy * dy).sqrt();
    if len < 1.0 {
        return w;
    }
    let (ux, uy) = (dx / len, dy / len);
    let loc = |p: Pt| {
        let (px, py) = ((p.x - m.x) as f64, (p.y - m.y) as f64);
        (px * ux + py * uy, -px * uy + py * ux)
    };
    let segs: Vec<((f64, f64), (f64, f64), f64)> = ks.iter().map(|&(a, b, r)| (loc(a), loc(b), r)).collect();
    let n = 24;
    let mut worst = w;
    for i in 0..=n {
        let s = len * i as f64 / n as f64;
        let mut iv: Vec<(f64, f64)> = segs.iter().filter_map(|&(a, b, r)| capsule_cut(a, b, r, s)).collect();
        iv.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap_or(std::cmp::Ordering::Equal));
        let (mut best, mut cur) = (0.0f64, -w / 2.0);
        for (lo, hi) in iv {
            if hi <= cur {
                continue;
            }
            if lo > cur {
                best = best.max(lo.min(w / 2.0) - cur);
            }
            cur = cur.max(hi);
            if cur >= w / 2.0 {
                break;
            }
        }
        if cur < w / 2.0 {
            best = best.max(w / 2.0 - cur);
        }
        worst = worst.min(best);
    }
    worst
}

fn rel_name(r: Rel) -> &'static str {
    match r {
        Rel::Clearance => "clearance",
        Rel::HoleClearance => "hole_clearance",
        Rel::HoleToHole => "hole_to_hole",
        Rel::Edge => "copper_edge_clearance",
        Rel::Mask => "solder_mask_bridge",
        Rel::Keepout => "keepout",
        Rel::Colocated => "holes_co_located",
    }
}

fn rule_name(r: RuleKind) -> &'static str {
    match r {
        RuleKind::NoTrackRule => "no_track_rule",
        RuleKind::Width => "track_width",
        RuleKind::NoViaRule => "via_span_not_allowed",
        RuleKind::ViaForbidden => "via_forbidden",
        RuleKind::ViaInPad => "via_in_pad",
        RuleKind::OutsideBoard => "outside_board",
        RuleKind::NotOctilinear => "not_octilinear",
        RuleKind::LayerRole => "layer_role",
        RuleKind::ViaSize => "via_size",
        RuleKind::ClosedPlane => "closed_plane",
        RuleKind::ClassBan => "class_ban",
    }
}

/// Conflicts are unique per (item, relation): KiCad reports copper and hole clearance of one pair separately
/// (`check_routes` counts both); the frozen API returns one conflict per item (`one_per_item`).
fn push(out: &mut Vec<Conflict>, c: Conflict) {
    if !out.iter().any(|o| *o == c) {
        out.push(c);
    }
}

fn one_per_item(mut out: Vec<Conflict>) -> Vec<Conflict> {
    let key = |x: &Conflict| match x {
        Conflict::Static(s, _) => (0u8, *s),
        Conflict::Routed(i, _) => (1u8, *i),
        Conflict::Rule(k) => (2u8, *k as u32),
    };
    let mut seen: Vec<(u8, u32)> = Vec::with_capacity(out.len());
    out.retain(|c| {
        let k = key(c);
        if seen.contains(&k) {
            false
        } else {
            seen.push(k);
            true
        }
    });
    out
}

/// Relation switches after the board's DRC severities, plus the epsilon in force.
struct Eff {
    clr: bool,
    hole: bool,
    h2h: bool,
    edge: bool,
    mask: bool,
    keepout: bool,
    eps: i64,
}

impl Eff {
    /// Rule value if the relation is an error, else the physical minimum 0 (no overlap).
    #[inline]
    fn v(&self, on: bool, value: i64) -> i64 {
        if on {
            value
        } else {
            0
        }
    }
}

/// Resolved clearances of a track about to be tested or inserted.
struct SegCtx {
    own: i64,
    hclr: i64,
    eclr: i64,
}

impl Checker {
    pub fn new(board: Board) -> Checker {
        let stat = StaticIndex::build(&board);
        let side = (4 * board.max_clr).max(500_000);
        let mut routed = RoutedIndex::new(board.extent.inflate(1_000_000), board.layers.len(), side);
        routed.set_pc_max(board.pair_clr.iter().map(|p| p.clr).max().unwrap_or(0));
        let og = OutlineGrid::build(&board);
        let closed = board
            .layer_roles
            .iter()
            .enumerate()
            .filter(|(_, r)| matches!(r.class, LayerClass::K | LayerClass::R1 | LayerClass::R2 | LayerClass::R3))
            .fold(0 as LayerSet, |m, (l, _)| m | layer_bit(l as LayerId));
        let mut zone_layers = vec![0 as LayerSet; board.nets.len()];
        if closed != 0 {
            for z in &board.zones {
                if let Some(m) = zone_layers.get_mut(z.net as usize) {
                    *m |= z.layers;
                }
            }
        }
        let mut ban_layers = vec![0 as LayerSet; board.classes.len()];
        for b in &board.class_bans {
            for &c in &b.classes {
                if let Some(m) = ban_layers.get_mut(c as usize) {
                    *m |= b.layers;
                }
            }
        }
        let mut c = Checker {
            board,
            stat,
            routed,
            rmask: Vec::new(),
            vflash: Vec::new(),
            og,
            closed,
            zone_layers,
            ban_layers,
            openings: Vec::new(),
            drcfix: drcfix_env(),
            drcfix_cn: drcfix_cn_env(),
            gm_firstcome: false,
            area_rids: Vec::new(),
            rmask_l: Vec::new(),
            hmask_l: Vec::new(),
            holeko: holeko_env(),
            viamin: viamin_env(),
        };
        if c.drcfix {
            c.area_setup();
        }
        c
    }

    /// PCBR_FILL_HOLEKO's value for this checker (0 off, 1, 2).
    pub fn holeko(&self) -> u8 {
        self.holeko
    }

    /// Tests: PCBR_FILL_HOLEKO without the environment.
    pub fn set_holeko(&mut self, v: u8) {
        self.holeko = v;
    }

    /// PCBR_S3_VIAMIN is on for this checker.
    pub fn viamin(&self) -> bool {
        self.viamin
    }

    /// Tests: PCBR_S3_VIAMIN without the environment.
    pub fn set_viamin(&mut self, v: bool) {
        self.viamin = v;
    }

    /// The padstack (dia, drill) a NEW via of `net` on `span` at `p` gets, its VIARULE row being `r`: the row's, or
    /// under PCBR_S3_VIAMIN the VIAMIN record's when the via's land lies wholly inside a BGA region with one for the
    /// net's class and span (`Board::via_min`). Off: (r.dia, r.drill), nothing else read.
    #[inline]
    pub fn via_pad_r(&self, net: NetId, span: SpanId, p: Pt, r: &ViaRule) -> (i64, i64) {
        if self.viamin && !self.board.via_mins.is_empty() {
            if let Some(m) = self.board.via_min(self.board.nets[net as usize].cls, span, p) {
                return m;
            }
        }
        (r.dia, r.drill)
    }

    /// The zone-fill model's knockout of routed item `id` (`it`) on the layer with bit `lb` for a zone of clearance
    /// `zclr` under PCBR_FILL_HOLEKO value `hk`: (shape, clearance, grown), None when it cuts nothing there. A track or
    /// a via with a land on the layer: its copper by max(zone clr, item clr); a via without one: its hole by max(zone
    /// clr, item hclr, hole clearance) (KiCad's filler; check.rs at 467263b, hk 0). hk >= 1: a via with a land is cut
    /// by the larger of its two concentric circles, the land's and the hole's (as the land shape with the clearance
    /// that makes its radius the larger one; `grown` = the hole's was larger); hk 2: every clearance + HOLEKO_MARGIN_NM.
    #[inline]
    pub fn fill_cut(&self, id: ItemId, it: &RoutedItem, lb: LayerSet, zclr: i64, hk: u8) -> Option<(Shape, i64, bool)> {
        let hc = self.board.rules.hole_clearance;
        let (s, mut c, grown) = match it.geom {
            RoutedGeom::Via { drill_r, .. } if self.vf(id) & lb != 0 => {
                let c = zclr.max(it.clr);
                if hk != 0 {
                    // the hole's knockout, as a clearance of the (concentric) land circle
                    let ch = drill_r + zclr.max(it.hclr).max(hc) - it.r;
                    (it.shape(), c.max(ch), ch > c)
                } else {
                    (it.shape(), c, false)
                }
            }
            RoutedGeom::Via { .. } => match it.drill_shape() {
                Some(h) => (h, zclr.max(it.hclr).max(hc), false),
                None => return None,
            },
            RoutedGeom::Seg { .. } => (it.shape(), zclr.max(it.clr), false),
        };
        if hk == 2 {
            c += HOLEKO_MARGIN_NM;
        }
        Some((s, c, grown))
    }

    /// PCBR_FILL_HOLEKO's reach on this board (STAT holeko_reach): over every via padstack the board uses or may use
    /// (VIARULE rows with their clearances, VIAMIN padstacks with their class rows', the routed vias now) and every zone
    /// with a fill, the largest (drill r + max(zone clr, hclr, hole clearance)) - (land r + max(zone clr, clr)) in nm,
    /// and how many (padstack, zone clearance) pairs have it above 0 (only those change under value 1).
    pub fn holeko_reach(&self) -> (i64, usize) {
        let bd = &self.board;
        let hc = bd.rules.hole_clearance;
        let mut types: Vec<(i64, i64, i64, i64)> = Vec::new();
        for r in &bd.via_rules {
            types.push((ceil_half(r.dia), ceil_half(r.drill), r.clr, r.hclr));
            for m in bd.via_mins.iter().filter(|m| m.cls == r.cls && m.span == r.span) {
                types.push((ceil_half(m.dia), ceil_half(m.drill), r.clr, r.hclr));
            }
        }
        for (_, it) in self.routed.iter() {
            if let RoutedGeom::Via { drill_r, .. } = it.geom {
                types.push((it.r, drill_r, it.clr, it.hclr));
            }
        }
        types.sort_unstable();
        types.dedup();
        let mut zc: Vec<i64> = bd.zones.iter().filter(|z| !z.fills.is_empty()).map(|z| z.clr).collect();
        zc.sort_unstable();
        zc.dedup();
        let (mut worst, mut n) = (i64::MIN, 0usize);
        for &(rl, rd, clr, hclr) in &types {
            for &z in &zc {
                let d = (rd + z.max(hclr).max(hc)) - (rl + z.max(clr));
                worst = worst.max(d);
                n += (d > 0) as usize;
            }
        }
        (worst, n)
    }

    /// PCBR_DRCFIX=1 is on for this checker.
    pub fn drcfix(&self) -> bool {
        self.drcfix
    }

    /// Tests: the switch without the environment.
    pub fn set_drcfix(&mut self, on: bool) {
        self.drcfix = on;
        if on && self.area_rids.is_empty() {
            self.area_setup();
        }
    }

    /// PCBR_DRCFIX_CN=1 is on for this checker (the dead-end trim's joins).
    pub fn drcfix_cn(&self) -> bool {
        self.drcfix_cn
    }

    /// Tests: the CN switch without the environment.
    pub fn set_drcfix_cn(&mut self, on: bool) {
        self.drcfix_cn = on;
    }

    /// DRCFIX (H12): the area regions of the rule terms and the per-layer masks of the Hole statics and routed vias
    /// near them.
    fn area_setup(&mut self) {
        let bd = &self.board;
        if !bd.has_area_terms() {
            return;
        }
        let mut rids: Vec<RegionId> = bd
            .cterms
            .iter()
            .filter(|t| t.bit.is_some())
            .flat_map(|t| t.a.lits.iter().chain(t.b.lits.iter()))
            .filter_map(|l| match *l {
                Lit::Region(r, _) if r != 0 => Some(r),
                _ => None,
            })
            .collect();
        rids.sort_unstable();
        rids.dedup();
        self.area_rids = rids;
        let eps = self.area_eps();
        let nl = self.board.layers.len() as LayerId;
        let mut hm: Vec<Box<[TMask]>> = vec![Box::default(); self.board.statics.len()];
        for (sid, s) in self.board.statics.iter().enumerate() {
            let StaticKind::Hole { hid, .. } = s.kind else { continue };
            let bd = &self.board;
            let h = &bd.holes[hid as usize];
            // (the pad's copper may reach an area its hole does not)
            let mut bb = s.shape.bbox();
            if h.pad >= 0 {
                for &c in &bd.pads[h.pad as usize].cu {
                    bb = bb.union(&bd.statics[c as usize].shape.bbox());
                }
            }
            if !self.near_area(&bb) {
                continue;
            }
            // the pad's item on layer L: its copper there (that static's mask, already per layer), else its hole
            hm[sid] = (0..nl)
                .map(|l| {
                    if s.layers & layer_bit(l) == 0 {
                        return bd.smask[sid];
                    }
                    if h.pad >= 0 {
                        let p = h.pad as PadId;
                        if let Some(&c) = bd.pads[p as usize].cu.iter().find(|&&c| bd.statics[c as usize].layers & layer_bit(l) != 0) {
                            return bd.smask[c as usize];
                        }
                        return bd.item_tmask_on(Some(s.cls), bd.kind_of_pad(p), s.layers, l, &[&s.shape], eps);
                    }
                    bd.item_tmask_on(Some(s.cls), 0, s.layers, l, &[&s.shape], eps)
                })
                .collect();
        }
        self.hmask_l = hm;
        let ids: Vec<ItemId> = self.routed.iter().map(|(id, _)| id).collect();
        for id in ids {
            let m = self.vf(id);
            self.set_vf(id, m);
        }
    }

    /// DRCFIX: area-conditioned rules resolved per layer for vias and pad holes.
    #[inline]
    fn lyr(&self) -> bool {
        self.drcfix && !self.area_rids.is_empty()
    }

    /// KiCad's DRC epsilon, by which it deflates a rule area before colliding an item with it.
    fn area_eps(&self) -> i64 {
        self.board.rules.kicad_eps.max(self.board.rules.eps).max(0)
    }

    /// Some area region's bounding box overlaps `bb` (else every per-layer mask equals the item mask).
    fn near_area(&self, bb: &BBox) -> bool {
        self.area_rids.iter().any(|&r| self.board.regions[r as usize].bboxes.iter().any(|b| b.overlaps(bb)))
    }

    /// DRCFIX (H12): per-layer term masks of a via of class `cls` (span layers `lm`, copper on `fl`, centre `p`,
    /// land / drill radii `r` / `dr`): on L its shape is the land where it has copper, else its hole (KiCad's via
    /// shape on L). Empty when no area is near (then the item mask holds on every layer).
    #[allow(clippy::too_many_arguments)]
    fn via_tml(&self, cls: ClassId, lm: LayerSet, fl: LayerSet, p: Pt, r: i64, dr: i64) -> Box<[TMask]> {
        let land = Shape::Circle { c: p, r };
        if !self.lyr() || self.board.nbits == 0 || !self.near_area(&land.bbox()) {
            return Box::default();
        }
        let hole = Shape::Circle { c: p, r: dr };
        let eps = self.area_eps();
        (0..self.board.layers.len() as LayerId)
            .map(|l| {
                let s = if fl & layer_bit(l) != 0 { &land } else { &hole };
                self.board.item_tmask_on(Some(cls), KIND_VIA, lm, l, &[s], eps)
            })
            .collect()
    }

    /// Per-layer masks of routed item `id` (empty: its item mask on every layer).
    #[inline]
    fn rml(&self, id: ItemId) -> &[TMask] {
        if !self.lyr() {
            return &[];
        }
        self.rmask_l.get(id as usize).map(|b| &**b).unwrap_or(&[])
    }

    /// Per-layer masks of static `sid` (Hole statics near an area; empty: smask on every layer).
    #[inline]
    fn sml(&self, sid: u32) -> &[TMask] {
        if !self.lyr() {
            return &[];
        }
        self.hmask_l.get(sid as usize).map(|b| &**b).unwrap_or(&[])
    }

    /// DRCFIX: two drill centres KiCad's holes_co_located calls one (closer than its DRC epsilon, or equal).
    #[inline]
    fn coloc_pt(&self, a: Pt, b: Pt) -> bool {
        let e = self.board.rules.kicad_eps.max(0) as i128;
        let (dx, dy) = ((a.x - b.x) as i128, (a.y - b.y) as i128);
        a == b || dx * dx + dy * dy < e * e
    }

    /// DRCFIX (S3 / S5 via reuse): how a new via of `net` on `span` at `p`, joining layers l1 and l2, meets the routed
    /// vias of the same net whose drill KiCad calls co-located with its own (`cands`: the vias to test, None = query the
    /// routed index). Some(true): one of them is centred exactly at `p` and has copper on l1 and l2 (the path uses it,
    /// and no new via is placed); Some(false): one shares two copper layers with the span and does not serve
    /// (holes_co_located); None: none, or only stacked ones sharing fewer than two layers (legal).
    pub fn coloc_same_net(&self, net: NetId, span: SpanId, p: Pt, l1: LayerId, l2: LayerId, cands: Option<&[ItemId]>) -> Option<bool> {
        let sp = &self.board.spans[span as usize];
        let mut buf = Vec::new();
        let ids: &[ItemId] = match cands {
            Some(c) => c,
            None => {
                let q = BBox::of_pt(p).inflate(self.board.rules.kicad_eps.max(0) + 1);
                let mut tmp = Vec::new();
                for l in sp.top..=sp.bot {
                    // (query clears its output)
                    self.routed.query(l, &q, &mut tmp);
                    buf.extend_from_slice(&tmp);
                }
                buf.sort_unstable();
                buf.dedup();
                &buf
            }
        };
        let (lo, hi) = (l1.min(l2), l1.max(l2));
        let mut blocked = false;
        for &id in ids {
            let Some(it) = self.routed.get(id) else { continue };
            let RoutedGeom::Via { p: q, top, bot, .. } = it.geom else { continue };
            if it.net != net || !self.coloc_pt(q, p) {
                continue;
            }
            let (a, b) = (top.max(sp.top), bot.min(sp.bot));
            if q == p && top <= lo && bot >= hi && self.vf(id) & layer_bit(l1) != 0 && self.vf(id) & layer_bit(l2) != 0 {
                return Some(true);
            }
            if b >= a && b - a >= 1 {
                blocked = true;
            }
        }
        if blocked { Some(false) } else { None }
    }

    /// DRCFIX (S3 via legality; the ladder's H19 hole_to_hole, CK1_N: an S3 via 117 um from S1e's fixed escape via of
    /// the net): a new via of `net` on `span` at `p` (its VIARULE padstack) is closer than hole-to-hole to one of the
    /// routed vias `cands` of its own net. The routed-via hole-to-hole test of via_conflicts_x (the one `pcbr check`
    /// reports, any net: KiCad's hole_to_hole), which S3's routed-copper query skips for the planned net's own copper.
    /// Equal and co-located centres are not hole_to_hole (stacked, or coloc_same_net's holes_co_located). Hole
    /// clearance stays net-exempt, as in via_conflicts_x and KiCad's copper-clearance test.
    pub fn same_net_h2h(&self, net: NetId, span: SpanId, p: Pt, cands: &[ItemId]) -> bool {
        let bd = &self.board;
        if cands.is_empty() || (span as usize) >= bd.spans.len() {
            return false;
        }
        let (rule, dia, drill) = self.via_params(net, span, p, None);
        let ru = &bd.rules;
        let h2h = rule.as_ref().map_or(ru.hole_to_hole, |r| r.h2h);
        let ef = self.eff(false);
        let sp = &bd.spans[span as usize];
        let land = Shape::Circle { c: p, r: ceil_half(dia) };
        let hole = Shape::Circle { c: p, r: ceil_half(drill) };
        let reach = if ef.mask && ru.vias_untented { 2 * ru.via_mask_margin + ru.mask_min_web.max(0) } else { 0 };
        let q = land.bbox().inflate(bd.max_clr + 1 + reach);
        let vfl = sp.layers();
        let mut tm = None;
        for &id in cands {
            let Some(it) = self.routed.get(id) else { continue };
            let RoutedGeom::Via { p: op, top, bot, .. } = it.geom else { continue };
            if !same_net(net, it.net) || bot < sp.top || top > sp.bot || !q.overlaps(&it.bbox()) {
                continue;
            }
            if op == p || (self.drcfix && self.coloc_pt(op, p)) {
                continue;
            }
            let tm = *tm.get_or_insert_with(|| self.via_tmask(net, span, &land));
            let om = self.rm(id);
            let mut olm = 0u64;
            for l in top..=bot {
                olm |= layer_bit(l);
            }
            let both = vfl & self.vf(id) & olm;
            let shared = if both != 0 { both.trailing_zeros() as LayerId } else { (top.max(sp.top)) as LayerId };
            let h2v = self.typ_pair(CType::HoleToHole, shared, tm, om, h2h.max(it.h2h), ru.hole_to_hole);
            let ohole = it.drill_shape().unwrap();
            if !shape_ge(&hole, &ohole, ef.v(ef.h2h, h2v) - ef.eps) {
                return true;
            }
        }
        false
    }

    /// Layer rule P3: adds logged openings of reserve planes (routes `LOPEN`: layer, region or None for the whole
    /// layer). A signal track inside one is not a relation-1 conflict.
    pub fn add_openings(&mut self, v: &[(LayerId, Option<BBox>)]) {
        for &o in v {
            if !self.openings.contains(&o) {
                self.openings.push(o);
            }
        }
    }

    /// The logged openings (`add_openings`, routes `LOPEN`), for stages that write their own routes files.
    pub fn openings(&self) -> &[(LayerId, Option<BBox>)] {
        &self.openings
    }

    /// The segment a..b on `layer` lies inside the layer's logged openings: a whole-layer record, both ends in one
    /// closed region, or (12-06) an octilinear segment the union of the layer's regions covers, walked region to region
    /// (from each point the region that holds it and reaches farthest along the segment). S3 merges a straight run's
    /// lattice steps across adjacent regions into one segment (box4 RSVH2: 6 boards' RESERVE rounds refused for one such
    /// track each); a segment of another angle still needs both ends in one region.
    fn in_opening(&self, layer: LayerId, a: Pt, b: Pt) -> bool {
        let inside = |r: &BBox, p: Pt| p.x >= r.x0 && p.x <= r.x1 && p.y >= r.y0 && p.y <= r.y1;
        let mut boxes: Vec<&BBox> = Vec::new();
        for (l, r) in &self.openings {
            if *l != layer {
                continue;
            }
            match r {
                None => return true,
                Some(r) => {
                    if inside(r, a) && inside(r, b) {
                        return true;
                    }
                    boxes.push(r);
                }
            }
        }
        let (dx, dy) = (b.x - a.x, b.y - a.y);
        if boxes.is_empty() || (dx == 0 && dy == 0) || (dx != 0 && dy != 0 && dx.abs() != dy.abs()) {
            return false;
        }
        let (sx, sy) = (dx.signum(), dy.signum());
        let n = dx.abs().max(dy.abs());
        let mut k = 0i64;
        while k < n {
            let p = Pt::new(a.x + sx * k, a.y + sy * k);
            let mut best = 0i64;
            for r in &boxes {
                if !inside(r, p) {
                    continue;
                }
                let mut lim = n - k;
                if sx > 0 {
                    lim = lim.min(r.x1 - p.x);
                } else if sx < 0 {
                    lim = lim.min(p.x - r.x0);
                }
                if sy > 0 {
                    lim = lim.min(r.y1 - p.y);
                } else if sy < 0 {
                    lim = lim.min(p.y - r.y0);
                }
                best = best.max(lim);
            }
            if best <= 0 {
                return false;
            }
            k += best;
        }
        true
    }

    /// `Board::inside_outline` through the outline grid.
    #[inline]
    fn inside_outline(&self, p: Pt) -> bool {
        if let Some(g) = &self.og {
            match g.get(p) {
                1 => return true,
                2 => return false,
                _ => {}
            }
        }
        self.board.inside_outline(p)
    }

    // ------------------------------------------------------------------ custom-rule resolution (ARCH A8)

    fn seg_tmask(&self, net: NetId, layer: LayerId, shape: &Shape) -> TMask {
        if self.board.nbits == 0 {
            return (0, 0);
        }
        self.board.item_tmask(Some(self.board.nets[net as usize].cls), KIND_TRACK, layer_bit(layer), &[shape])
    }

    fn via_tmask(&self, net: NetId, span: SpanId, land: &Shape) -> TMask {
        if self.board.nbits == 0 {
            return (0, 0);
        }
        let lm = self.board.spans[span as usize].layers();
        self.board.item_tmask(Some(self.board.nets[net as usize].cls), KIND_VIA, lm, &[land])
    }

    #[inline]
    fn rm(&self, id: ItemId) -> TMask {
        self.rmask.get(id as usize).copied().unwrap_or((0, 0))
    }

    /// Layers where routed via `id` has copper.
    #[inline]
    fn vf(&self, id: ItemId) -> LayerSet {
        self.vflash.get(id as usize).copied().unwrap_or(u64::MAX)
    }

    /// Layers where routed via `id` has copper (routes `VFLASH`; all layers when not recorded).
    pub fn via_flash(&self, id: ItemId) -> LayerSet {
        self.vf(id)
    }

    fn set_vf(&mut self, id: ItemId, m: LayerSet) {
        let i = id as usize;
        if self.vflash.len() <= i {
            self.vflash.resize(i + 1, u64::MAX);
        }
        self.vflash[i] = m;
        // DRCFIX (H12): a via's per-layer masks follow its copper layers
        if self.lyr() {
            let tml = match self.routed.get(id) {
                Some(it) => match it.geom {
                    RoutedGeom::Via { top, bot, p, drill_r, .. } => {
                        let lm = (top..=bot).fold(0 as LayerSet, |a, l| a | layer_bit(l));
                        self.via_tml(it.cls, lm, m & lm, p, it.r, drill_r)
                    }
                    RoutedGeom::Seg { .. } => Box::default(),
                },
                None => Box::default(),
            };
            if self.rmask_l.len() <= i {
                self.rmask_l.resize(i + 1, Box::default());
            }
            self.rmask_l[i] = tml;
        }
    }

    fn set_rm(&mut self, id: ItemId, m: TMask) {
        let i = id as usize;
        if self.rmask.len() <= i {
            self.rmask.resize(i + 1, (0, 0));
        }
        self.rmask[i] = m;
        // (a reused id: its per-layer masks, if a via, come with set_vf)
        if let Some(v) = self.rmask_l.get_mut(i) {
            *v = Box::default();
        }
    }

    /// Copper-copper clearance of a pair on `layer`: winning custom rule, else `implicit` (搂1.4 formula).
    #[inline]
    fn clr_pair(&self, layer: LayerId, ma: TMask, mb: TMask, implicit: i64, ca: ClassId, cb: ClassId) -> i64 {
        let bd = &self.board;
        match bd.pair_rule(CType::Clearance, layer as usize, ma, mb) {
            None => implicit,
            Some(Some(v)) => v,
            Some(None) => bd.classes[ca as usize].nc_clr.max(bd.classes[cb as usize].nc_clr).max(bd.rules.min_clearance),
        }
    }

    /// Hole clearance, edge clearance, hole-to-hole of a pair: winning rule, else `implicit`; an opt-only match gives `board`.
    #[inline]
    fn typ_pair(&self, t: CType, layer: LayerId, ma: TMask, mb: TMask, implicit: i64, board: i64) -> i64 {
        match self.board.pair_rule(t, layer as usize, ma, mb) {
            None => implicit,
            Some(Some(v)) => v,
            Some(None) => board,
        }
    }

    // ------------------------------------------------------------------ frozen API

    /// All conflicts of a track segment a-b of profile `profile` on `layer` for net `net`
    /// against static obstacles, routed copper of other nets and the rules. Empty = legal.
    pub fn legal_segment(&self, profile: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId) -> Vec<Conflict> {
        let p = &self.board.profiles[profile as usize];
        let mut out = Vec::new();
        self.seg_conflicts(net, layer, a, b, p.width, p.clr, None, true, &mut out);
        one_per_item(out)
    }

    /// All conflicts of a via of net `net` on span `span` at `p`; padstack from VIARULE (class of `profile`'s net, span, region).
    pub fn legal_via(&self, profile: ProfId, span: SpanId, p: Pt, net: NetId) -> Vec<Conflict> {
        let _ = profile; // the padstack is a function of (net class, span, region); profile kept for API symmetry
        let mut out = Vec::new();
        self.via_conflicts(net, span, p, None, None, true, &mut out);
        one_per_item(out)
    }

    // ------------------------------------------------------------------ helpers for C and D

    /// Static obstacles and rules only (no routed copper): the legal-move cache bit of ARCH 搂1.4.
    pub fn segment_static_ok(&self, profile: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId) -> bool {
        let p = &self.board.profiles[profile as usize];
        let mut out = Vec::new();
        // stops at the first conflict: empty iff the full list is empty
        self.seg_conflicts_x(net, layer, a, b, p.width, p.clr, None, false, false, true, &mut out);
        out.is_empty()
    }

    /// Static obstacles and rules only, for a via (the per-(profile, span) via bit).
    pub fn via_static_ok(&self, span: SpanId, p: Pt, net: NetId) -> bool {
        let mut out = Vec::new();
        self.via_conflicts_x(net, span, p, None, None, false, false, true, &mut out);
        out.is_empty()
    }

    /// Padstack (dia, drill, clearances) a via of `net` on `span` at `p` gets.
    pub fn via_rule(&self, net: NetId, span: SpanId, p: Pt) -> Option<&ViaRule> {
        self.board.via_rule(self.board.nets[net as usize].cls, span, p)
    }

    /// The TRACKRULE row that applies to segment a-b of width `width` (to choose pid_opt / pid_neck).
    pub fn track_rule_at(&self, net: NetId, layer: LayerId, a: Pt, b: Pt, width: i64) -> Option<&TrackRule> {
        let cls = self.board.nets[net as usize].cls;
        self.board.track_rule(cls, layer, &Shape::Capsule { a, b, r: ceil_half(width) })
    }

    /// Commit a routed segment (no legality test here). Returns its id in the routed index.
    pub fn add_segment(&mut self, profile: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId, flags: &str) -> ItemId {
        let p = self.board.profiles[profile as usize].clone();
        self.add_segment_raw(profile as i32, p.width, p.clr, layer, a, b, net, flags)
    }

    /// S5 under PCBR_S5_KEEPNECK=1: commit a segment with the width written in the routes file (a plane neck-down
    /// stub is narrower than its profile) and the profile's clearance floor, as `load_routes` does. The same call
    /// as `add_segment` when `width` is the profile width.
    pub fn add_segment_w(&mut self, profile: ProfId, width: i64, layer: LayerId, a: Pt, b: Pt, net: NetId, flags: &str) -> ItemId {
        let p = &self.board.profiles[profile as usize];
        let (w, clr) = (if width > 0 { width } else { p.width }, p.clr);
        self.add_segment_raw(profile as i32, w, clr, layer, a, b, net, flags)
    }

    /// S5 under PCBR_S5_KEEPNECK=1: the VFLASH mask of a loaded via, as `load_routes` sets it.
    pub fn set_via_flash(&mut self, id: ItemId, m: LayerSet) {
        self.set_vf(id, m);
    }

    /// Commit a via with the VIARULE padstack. None if the span is not allowed for the net's class.
    pub fn add_via(&mut self, span: SpanId, p: Pt, net: NetId, flags: &str) -> Option<ItemId> {
        let r = self.via_rule(net, span, p)?.clone();
        let (dia, drill) = self.via_pad_r(net, span, p, &r);
        Some(self.add_via_raw(span, p, net, dia, drill, flags))
    }

    /// PE1 (pair escapes, VIAMIN): commit a via with an explicit padstack (`Board::via_min`). None if the span is
    /// not allowed for the net's class.
    pub fn add_via_pad(&mut self, span: SpanId, p: Pt, net: NetId, dia: i64, drill: i64, flags: &str) -> Option<ItemId> {
        self.via_rule(net, span, p)?;
        Some(self.add_via_raw(span, p, net, dia, drill, flags))
    }

    /// PE1 (pair escapes, VIAMIN): all conflicts of a via with an explicit padstack (clearances from the VIARULE row).
    pub fn legal_via_pad(&self, span: SpanId, p: Pt, net: NetId, dia: i64, drill: i64) -> Vec<Conflict> {
        let mut out = Vec::new();
        self.via_conflicts(net, span, p, Some((dia, drill)), None, true, &mut out);
        one_per_item(out)
    }

    pub fn remove(&mut self, id: ItemId) -> Option<RoutedItem> {
        self.routed.remove(id)
    }

    /// Current routed copper as a routes file.
    pub fn to_routes(&self, stage: &str) -> Routes {
        let mut r = Routes::new(self.board.hash, stage);
        for (id, it) in self.routed.iter() {
            if matches!(it.geom, RoutedGeom::Via { .. }) && self.vf(id) != u64::MAX {
                r.vflash.push((r.vias.len(), self.vf(id)));
            }
            match it.geom {
                RoutedGeom::Seg { layer, a, b } => r.tracks.push(crate::routes::Track {
                    net: it.net,
                    layer,
                    pid: it.pid,
                    width: it.size,
                    flags: it.flags.clone(),
                    a,
                    b,
                }),
                RoutedGeom::Via { span, p, .. } => r.vias.push(crate::routes::Via {
                    net: it.net,
                    span,
                    p,
                    dia: it.size,
                    drill: it.drill,
                    flags: it.flags.clone(),
                }),
            }
        }
        r.lopen = self.openings.clone();
        r
    }

    /// Load every item of `routes` into the routed index and report each violation once
    /// (calibration M0a, sign-off pre-check). Pairs of routed items are reported once.
    /// Insert every item of `routes` into the routed index without testing (ids of its tracks and vias in file order).
    pub fn load_routes(&mut self, routes: &Routes) -> (Vec<ItemId>, Vec<ItemId>) {
        let mut ids_t = Vec::with_capacity(routes.tracks.len());
        for t in &routes.tracks {
            let floor = if t.pid >= 0 { self.board.profiles.get(t.pid as usize).map(|p| p.clr).unwrap_or(0) } else { 0 };
            ids_t.push(self.add_segment_raw(t.pid, t.width, floor, t.layer, t.a, t.b, t.net, &t.flags));
        }
        let mut ids_v = Vec::with_capacity(routes.vias.len());
        for v in &routes.vias {
            ids_v.push(self.add_via_raw(v.span, v.p, v.net, v.dia, v.drill, &v.flags));
        }
        for &(vi, m) in &routes.vflash {
            if let Some(&id) = ids_v.get(vi) {
                self.set_vf(id, m);
            }
        }
        self.add_openings(&routes.lopen);
        (ids_t, ids_v)
    }

    pub fn check_routes(&mut self, routes: &Routes) -> Vec<Violation> {
        // DRCFIX: KiCad's first-come owner of unclaimed graphic mask apertures holds inside this check only
        let fc = self.gm_firstcome;
        self.gm_firstcome = self.drcfix;
        let v = self.check_routes_x(routes);
        self.gm_firstcome = fc;
        v
    }

    fn check_routes_x(&mut self, routes: &Routes) -> Vec<Violation> {
        let (ids_t, ids_v) = self.load_routes(routes);
        let mut label = std::collections::HashMap::new();
        for (i, id) in ids_t.iter().enumerate() {
            label.insert(*id, format!("T{}", i));
        }
        for (i, id) in ids_v.iter().enumerate() {
            label.insert(*id, format!("V{}", i));
        }
        let mut viol = Vec::new();
        let mut out = Vec::new();
        for (i, t) in routes.tracks.iter().enumerate() {
            out.clear();
            let floor = if t.pid >= 0 { self.board.profiles.get(t.pid as usize).map(|p| p.clr).unwrap_or(0) } else { 0 };
            self.seg_conflicts_x(t.net, t.layer, t.a, t.b, t.width, floor, Some(ids_t[i]), true, t.flags.contains('H'), false, &mut out);
            self.report(&out, ids_t[i], &label, t.layer as i32, &mut viol);
        }
        for (i, v) in routes.vias.iter().enumerate() {
            out.clear();
            self.via_conflicts_x(v.net, v.span, v.p, Some((v.dia, v.drill)), Some(ids_v[i]), true, v.flags.contains('H'), false, &mut out);
            self.report(&out, ids_v[i], &label, -1, &mut viol);
            // a via-via mask bridge counts once per mask layer it bridges on (KiCad: F.Mask and B.Mask apart)
            for c in &out {
                if let Conflict::Routed(o, Rel::Mask) = *c {
                    if o > ids_v[i] {
                        let n = self.via_pair_mask_layers(ids_v[i], o).count_ones();
                        for _ in 1..n {
                            viol.push(Violation { rel: rel_name(Rel::Mask), a: label[&ids_v[i]].clone(), b: label[&o].clone(), layer: -1 });
                        }
                    }
                }
            }
        }
        if self.drcfix {
            viol.extend(self.too_many_vias(routes));
        }
        // relation 8: KiCad 9 reports starved_thermal when the fill holds 1..min-1 spokes and the manual spokes do not
        // make up the rest (no fill spoke at all = unconnected, not starved, whatever the tracks)
        if self.board.rules.sev.thermal {
            for st in self.thermal_status() {
                let th = &self.board.thermals[st.idx];
                // KiCad: skip when no run at all, or when the joined runs reach the minimum; else add the manual
                // spokes, and with none of either count the island runs ("connected to dead copper")
                if st.fill + st.island == 0 || st.fill >= th.min_spokes {
                    continue;
                }
                let mut n = st.fill + st.manual;
                if n == 0 {
                    n = st.island;
                }
                if n < th.min_spokes {
                    viol.push(Violation { rel: "starved_thermal", a: format!("PAD{}", th.pid), b: format!("ZONE{}", th.zone), layer: th.layer as i32 });
                }
            }
        }
        viol
    }

    /// Relation 8 (thermal spokes, ARCH 搂1.2; FORMAT.md item 22). Per THERMAL record: the spokes the bare fill holds
    /// (`avail`) and those the routed copper of other nets leaves alive. A spoke dies when the fill knockout of a
    /// foreign track or via (its copper grown by max(zone clearance, item clearance); a via's hole where it has no
    /// copper, grown by the hole clearance) touches the spoke between the counting crossing `m` and the test point `t`
    /// (KiCad drops a spoke whose test point the knockouts reach and cuts it with them; its DRC counts the spokes
    /// crossing the pad outline grown by gap/2). Same-net tracks with one end within gap/2 of the pad copper and the
    /// other beyond the gap count as spokes, as in KiCad's DRC. Zone fill stays KiCad's at sign-off: this is the
    /// router's prediction, conservative where a knockout only narrows a spoke.
    pub fn thermal_status(&self) -> Vec<ThermalStat> {
        let bd = &self.board;
        let mut res = Vec::with_capacity(bd.thermals.len());
        let mut ids = Vec::new();
        let mut reliefs: std::collections::HashMap<(u32, LayerId), Vec<usize>> = std::collections::HashMap::new();
        for (idx, th) in bd.thermals.iter().enumerate() {
            reliefs.entry((th.zone, th.layer)).or_default().push(idx);
        }
        let none_r: Vec<usize> = Vec::new();
        let mut added: Vec<u32> = Vec::with_capacity(bd.thermals.len());
        let (mut kos, mut rel) = (Vec::new(), Vec::new());
        for (idx, th) in bd.thermals.iter().enumerate() {
            let mut added_mask = 0u32;
            let Some(z) = bd.zones.get(th.zone as usize) else {
                added.push(0);
                continue;
            };
            let lb = layer_bit(th.layer);
            let r = ceil_half(th.spoke_w);
            let mut st = ThermalStat { idx, avail: 0, alive: 0, manual: 0, fill: 0, island: 0, killers: Vec::new(), alive_mask: 0, free_w: vec![-1; th.spokes.len()] };
            // ZONE_FILLER's test areas are opened by rho = min width / 2 - epsilon (1 碌m)
            let rho = z.min_width as f64 / 2.0 - 1_000.0;
            for (si, sp) in th.spokes.iter().enumerate() {
                if !sp.avail {
                    continue;
                }
                st.avail += 1;
                let corr = Shape::Capsule { a: sp.m, b: sp.t, r };
                let q = corr.bbox().inflate(bd.max_clr + 1 + if self.holeko == 2 { HOLEKO_MARGIN_NM } else { 0 });
                self.routed.query(th.layer, &q, &mut ids);
                // knockouts reaching the corridor: (core a, core b, radius incl. clearance)
                let mut ks: Vec<(Pt, Pt, f64)> = Vec::new();
                let mut kid: Vec<ItemId> = Vec::new();
                for &id in &ids {
                    let Some(it) = self.routed.get(id) else { continue };
                    if it.net == z.net && z.net != 0 {
                        continue;
                    }
                    let Some((s, c, _)) = self.fill_cut(id, it, lb, z.clr, self.holeko) else { continue };
                    if shape_ge(&corr, &s, c) {
                        continue;
                    }
                    let core = match s {
                        Shape::Circle { c: p, r } => (p, p, r),
                        Shape::Capsule { a, b, r } => (a, b, r),
                        _ => continue,
                    };
                    ks.push((core.0, core.1, (core.2 + c) as f64));
                    kid.push(id);
                }
                // KiCad cuts the spoke with the knockouts and prunes fill narrower than the zone's minimum width:
                // the spoke survives while every cross-section between m and t keeps a free run >= min width
                let fw = if ks.is_empty() { th.spoke_w as f64 } else { spoke_free_width(sp.m, sp.t, th.spoke_w as f64, &ks) };
                st.free_w[si] = fw.round() as i64;
                // ZONE_FILLER adds a spoke only if its test point t lies in the fill minus the knockouts after a
                // min-width opening (radius rho): some disc of radius rho holding t must clear the knockouts and the
                // thermal reliefs (sampled). Mutual spokes skip that test (ZONE_FILLER adds them whatever the fill);
                // without routed knockouts near the spoke the bare fill (`avail`) has decided.
                // (static knockouts and other reliefs are in `avail` already: only the routed knockouts and this
                // pad's relief are tested here)
                let t_blocked = !sp.mutual && !ks.is_empty() && {
                    self.fill_obstacles(z, th.layer, sp.t, 2 * rho.ceil() as i64, &[idx], false, &mut kos, &mut rel);
                    !opened(sp.t, rho, &kos, &rel, &[])
                };
                if !t_blocked {
                    added_mask |= 1 << si.min(31);
                }
                let dead = fw < (z.min_width as f64 - 10_000.0) || t_blocked;
                if dead {
                    for id in kid {
                        if !st.killers.contains(&id) {
                            st.killers.push(id);
                        }
                    }
                }
                if !dead {
                    st.alive += 1;
                    st.alive_mask |= 1 << si.min(31);
                }
            }
            added.push(added_mask);
            res.push(st);
        }
        // The fill near the pads: every ADDED spoke strip (cut later by the knockouts, but a cut spoke's stub stays
        // fill, joined to the pad's other spokes at its centre), pruned to the minimum width.
        // Manual spokes, as KiCad 9's DRC counts them: every track connected to the pad, on ANY layer, with one end
        // inside the pad outline grown by gap/2 on the record's layer and the other end inside that layer's fill
        // (predicted by `in_fill`). A through pad's track on one layer therefore counts on every plane it reaches.
        let mut strips: std::collections::HashMap<(u32, LayerId), Vec<Strip>> = std::collections::HashMap::new();
        for st in &res {
            let th = &bd.thermals[st.idx];
            for (si, sp) in th.spokes.iter().enumerate() {
                if sp.avail && added[st.idx] >> si.min(31) & 1 == 1 {
                    let alive = st.alive_mask >> si.min(31) & 1 == 1;
                    strips.entry((th.zone, th.layer)).or_default().push((sp.c, sp.t, ceil_half(th.spoke_w), alive));
                }
            }
        }
        let none_s: Vec<Strip> = Vec::new();
        let dbg_pid: Option<PadId> = std::env::var("PCBR_TH_PAD").ok().and_then(|s| s.parse().ok());
        for st in res.iter_mut() {
            let th = &bd.thermals[st.idx];
            let Some(z) = bd.zones.get(th.zone as usize) else { continue };
            if z.net == 0 {
                continue;
            }
            let lb = layer_bit(th.layer);
            let pad = &bd.pads[th.pid as usize];
            let cu_l: Vec<&Shape> = pad.cu.iter().map(|&s| &bd.statics[s as usize]).filter(|s| s.layers & lb != 0).map(|s| &s.shape).collect();
            if cu_l.is_empty() {
                continue;
            }
            let inside = |p: Pt| cu_l.iter().any(|s| !shape_ge(&Shape::Circle { c: p, r: 0 }, s, th.gap / 2));
            let key = (th.zone, th.layer);
            let ss = strips.get(&key).unwrap_or(&none_s);
            let rr = reliefs.get(&key).unwrap_or(&none_r);
            st.fill = st.alive;
            if st.alive < th.min_spokes {
                if let Some(c) = th.spokes.first().map(|s| s.c) {
                    let (conn, isl) = self.outline_runs(z, th.layer, c, &cu_l, th.gap / 2, ss, rr);
                    // with an alive spoke of its own every strip over the pad joins the zone through the centre
                    if st.alive > 0 {
                        st.fill = conn + isl;
                    } else {
                        st.fill = conn;
                        st.island = isl;
                    }
                }
            }
            let mut seen: Vec<ItemId> = Vec::new();
            // tracks connect to the pad on its connection layers only (an SMD pad on "*.Cu": the first)
            let cl = pad.conn_layers();
            for &sid in &pad.cu {
                let s = &bd.statics[sid as usize];
                let bb = s.shape.bbox().inflate(1);
                for l2 in 0..bd.layers.len() as LayerId {
                    if s.layers & cl & layer_bit(l2) == 0 {
                        continue;
                    }
                    self.routed.query(l2, &bb, &mut ids);
                    for &id in &ids {
                        if seen.contains(&id) {
                            continue;
                        }
                        let Some(it) = self.routed.get(id) else { continue };
                        let RoutedGeom::Seg { a, b, .. } = it.geom else { continue };
                        if it.net != z.net || shape_ge(&it.shape(), &s.shape, 0) {
                            continue;
                        }
                        seen.push(id);
                        let far = if inside(a) {
                            Some(b)
                        } else if inside(b) {
                            Some(a)
                        } else {
                            None
                        };
                        let fill_e = far.map(|e| self.in_fill(z, th.layer, e, ss, rr));
                        if dbg_pid == Some(th.pid) {
                            eprintln!(
                                "THDBG pad {} layer {} item {} seg {:?}-{:?} on {} far {:?} in_fill {:?} knocked {:?}",
                                th.pid, th.layer, id, a, b, l2, far, fill_e, far.map(|e| self.knocked_out(z, th.layer, e))
                            );
                        }
                        if fill_e == Some(true) {
                            st.manual += 1;
                        }
                    }
                }
            }
        }
        res
    }

    /// Prediction of "point e lies in zone z's fill on `layer`" (relation 8's manual spokes): e inside the zone
    /// outline and inside the fill after ZONE_FILLER's min-width pruning, i.e. some disc of radius min width/2 holding
    /// e lies in (zone - thermal reliefs) or in an added spoke strip, clear of the knockouts.
    fn in_fill(&self, z: &Zone, layer: LayerId, e: Pt, strips: &[Strip], reliefs: &[usize]) -> bool {
        if !z.outline.is_empty() && !z.outline.iter().any(|o| o.contains(e)) {
            return false;
        }
        if self.knocked_out(z, layer, e) {
            return false;
        }
        let rho = z.min_width as f64 / 2.0 - 1_000.0;
        let (mut kos, mut rel) = (Vec::new(), Vec::new());
        self.fill_obstacles(z, layer, e, 2 * rho.ceil().max(0.0) as i64, reliefs, true, &mut kos, &mut rel);
        let near = near_strips(strips, &BBox::of_pt(e).inflate(2 * rho.ceil().max(0.0) as i64 + 1));
        opened(e, rho, &kos, &rel, &near)
    }

    /// Fill obstacles within `reach` of p, as (shape, clearance) a fill disc must clear: the knockouts (see
    /// `knocked_out`) into `kos`, the thermal reliefs (pad copper of `reliefs`' records, clearance = their gap) into `rel`.
    #[allow(clippy::too_many_arguments)]
    fn fill_obstacles(
        &self,
        z: &Zone,
        layer: LayerId,
        p: Pt,
        reach: i64,
        reliefs: &[usize],
        statics: bool,
        kos: &mut Vec<(Shape, i64)>,
        rel: &mut Vec<(Shape, i64)>,
    ) {
        let bd = &self.board;
        kos.clear();
        rel.clear();
        let lb = layer_bit(layer);
        let q = BBox::of_pt(p).inflate(reach + bd.max_clr.max(z.clr) + 1);
        let mut ids = Vec::new();
        if statics {
            self.stat.query(layer, &q, &mut ids);
        }
        for sid in ids {
            let s = &bd.statics[sid as usize];
            let c = match s.kind {
                StaticKind::Copper { owner, clr, .. } => {
                    if matches!(owner, CuOwner::Zone(_)) || (s.net == z.net && z.net != 0) {
                        continue;
                    }
                    z.clr.max(clr)
                }
                StaticKind::Hole { hclr, .. } => {
                    if s.net == z.net && z.net != 0 {
                        continue;
                    }
                    z.clr.max(hclr).max(bd.rules.hole_clearance)
                }
                StaticKind::Edge { .. } => z.clr.max(bd.rules.copper_edge_clearance),
                _ => continue,
            };
            kos.push((s.shape.clone(), c));
        }
        let mut rids = Vec::new();
        let qr = if self.holeko == 2 { q.inflate(HOLEKO_MARGIN_NM) } else { q };
        self.routed.query(layer, &qr, &mut rids);
        for id in rids {
            let Some(it) = self.routed.get(id) else { continue };
            if it.net == z.net && z.net != 0 {
                continue;
            }
            if let Some((s, c, _)) = self.fill_cut(id, it, lb, z.clr, self.holeko) {
                kos.push((s, c));
            }
        }
        for &k in reliefs {
            let th = &bd.thermals[k];
            for &sid in &bd.pads[th.pid as usize].cu {
                let s = &bd.statics[sid as usize];
                if s.layers & lb != 0 && s.shape.bbox().inflate(th.gap + reach + 1).overlaps(&BBox::of_pt(p)) {
                    rel.push((s.shape.clone(), th.gap));
                }
            }
        }
        if statics {
            // rule areas without zone fill (KEEPOUT flag Z) cut the fill, spokes included
            for k in &bd.keepouts {
                if k.flags.contains('Z') && k.layers & lb != 0 && k.poly.bbox().inflate(reach + 1).overlaps(&BBox::of_pt(p)) {
                    kos.push((Shape::General { poly: k.poly.clone(), r: 0 }, 0));
                }
            }
        }
    }

    /// KiCad 9's DRC spoke count of one thermal pad: the runs of its outline grown by `half_gap` (720 rays from the
    /// shape centre `c`) that lie in the fill, here the added spoke strips of every pad of the zone and layer minus
    /// the knockouts, after the min-width pruning. A neighbour's strip crossing this relief counts, as in KiCad; an
    /// outline wholly in the fill counts 0. Returns (runs touching an alive strip, runs on dead strips only).
    #[allow(clippy::too_many_arguments)]
    fn outline_runs(&self, z: &Zone, layer: LayerId, c: Pt, cu: &[&Shape], half_gap: i64, strips: &[Strip], reliefs: &[usize]) -> (u32, u32) {
        let mut bb = BBox::EMPTY;
        for s in cu {
            bb = bb.union(&s.bbox());
        }
        let bb = bb.inflate(half_gap + 2);
        let near = near_strips(strips, &bb);
        if near.is_empty() {
            return (0, 0);
        }
        let rho = z.min_width as f64 / 2.0 - 1_000.0;
        let (mut kos, mut rel) = (Vec::new(), Vec::new());
        let rmax = ((bb.x1 - bb.x0) as f64).hypot((bb.y1 - bb.y0) as f64);
        const N: usize = 720;
        let mut cov = [false; N];
        let mut live = [false; N];
        for (k, cv) in cov.iter_mut().enumerate() {
            let a = k as f64 * std::f64::consts::TAU / N as f64;
            let (dx, dy) = (a.cos(), a.sin());
            let at = |r: f64| Pt::new(c.x + (r * dx).round() as i64, c.y + (r * dy).round() as i64);
            // the ray leaves the grown pad once: smallest r with dist(at(r), pad) >= half_gap
            let (mut lo, mut hi) = (0.0f64, rmax);
            for _ in 0..22 {
                let mid = 0.5 * (lo + hi);
                let q = Shape::Circle { c: at(mid), r: 0 };
                if cu.iter().all(|s| shape_ge(&q, s, half_gap)) {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            let q = at(hi);
            *cv = near.iter().any(|&(a, b, hw, _)| spoke_holds(a, b, hw, q)) && !self.knocked_out(z, layer, q) && {
                self.fill_obstacles(z, layer, q, 2 * rho.ceil().max(0.0) as i64, reliefs, true, &mut kos, &mut rel);
                opened(q, rho, &kos, &rel, &near)
            };
            live[k] = *cv && near.iter().any(|&(a, b, hw, al)| al && spoke_holds(a, b, hw, q));
        }
        let n_in = cov.iter().filter(|&&v| v).count();
        if n_in == 0 || n_in == N {
            return (0, 0);
        }
        // walk each run from its first sample
        let (mut conn, mut isl) = (0u32, 0u32);
        for k in 0..N {
            if cov[k] && !cov[(k + N - 1) % N] {
                let mut j = k;
                let mut any_live = false;
                while cov[j % N] && j < k + N {
                    any_live |= live[j % N];
                    j += 1;
                }
                if any_live {
                    conn += 1;
                } else {
                    isl += 1;
                }
            }
        }
        (conn, isl)
    }

    /// Net that owns free pad p now: the net of the lowest-id routed item whose copper touches the pad's copper
    /// (KiCad 9: the first net to collide with a free pad uses it; FORMAT.md Change 2026-11-14f item 25).
    fn free_pad_owner(&self, p: PadId) -> Option<NetId> {
        let bd = &self.board;
        let mut best: Option<(ItemId, NetId)> = None;
        let mut ids = Vec::new();
        for &sid in &bd.pads[p as usize].cu {
            let s = &bd.statics[sid as usize];
            for l in 0..bd.layers.len() as LayerId {
                if s.layers & layer_bit(l) == 0 {
                    continue;
                }
                self.routed.query(l, &s.shape.bbox().inflate(1), &mut ids);
                for &id in &ids {
                    let Some(it) = self.routed.get(id) else { continue };
                    let land = !matches!(it.geom, RoutedGeom::Via { .. }) || self.vf(id) & layer_bit(l) != 0;
                    if land && !shape_ge(&it.shape(), &s.shape, 1) && best.is_none_or(|(b, _)| id < b) {
                        best = Some((id, it.net));
                    }
                }
            }
        }
        best.map(|b| b.1)
    }

    /// Is copper of `net` with shape `shape` exempt from the copper clearance to free pad p's copper `pad_shape`?
    /// Only when it touches the pad and the pad is unowned or this net's (KiCad 9 H06: a track 1 µm short of a free
    /// pad is a clearance error, a via in a free pad is not, though its hole still breaks the hole clearance).
    fn free_pad_ok(&self, p: PadId, net: NetId, shape: &Shape, pad_shape: &Shape) -> bool {
        !shape_ge(shape, pad_shape, 1) && self.free_pad_owner(p).is_none_or(|o| o == net)
    }

    /// A16 B2: the outer copper layers (bits) on which an untented via of span top..=bot has a solder-mask aperture;
    /// 0 when the board's vias are tented (`RULE via_mask_margin` -1 or absent).
    fn via_aperture_layers(&self, top: LayerId, bot: LayerId) -> LayerSet {
        if !self.board.rules.vias_untented || self.board.layers.is_empty() {
            return 0;
        }
        let last = self.board.layers.len() as LayerId - 1;
        (if top == 0 { layer_bit(0) } else { 0 }) | (if bot == last { layer_bit(last) } else { 0 })
    }

    /// The aperture of an untented via (pad radius `r`): its pad circle grown by `via_mask_margin` (KiCad 9).
    fn via_aperture(&self, p: Pt, r: i64) -> Shape {
        Shape::Circle { c: p, r: r + self.board.rules.via_mask_margin }
    }

    /// The mask layers on which two routed vias bridge (B2's three tests in `via_conflicts_x`, per layer): KiCad
    /// reports a via-via solder_mask_bridge once per such layer. 0 when either item is not a via.
    fn via_pair_mask_layers(&self, a: ItemId, b: ItemId) -> LayerSet {
        let (Some(ia), Some(ib)) = (self.routed.get(a), self.routed.get(b)) else { return 0 };
        let (&RoutedGeom::Via { p: pa, top: ta, bot: ba, .. }, &RoutedGeom::Via { p: pb, top: tb, bot: bb, .. }) = (&ia.geom, &ib.geom) else {
            return 0;
        };
        let span = |t: LayerId, b: LayerId| (t..=b).fold(0u64, |m, l| m | layer_bit(l));
        let (fa, fb) = (self.vf(a) & span(ta, ba), self.vf(b) & span(tb, bb));
        let (apa, apb) = (self.via_aperture_layers(ta, ba), self.via_aperture_layers(tb, bb));
        let (sa, sb) = (self.via_aperture(pa, ia.r), self.via_aperture(pb, ib.r));
        let (m, web) = (self.board.rules.mask_to_copper, self.board.rules.mask_min_web);
        let mut l = 0;
        if !shape_ge(&sa, &ib.shape(), m) {
            l |= apa & fb;
        }
        if !shape_ge(&ia.shape(), &sb, m) {
            l |= apb & fa;
        }
        if !shape_ge(&sa, &sb, web) {
            l |= apa & apb;
        }
        l
    }

    /// Mask relation exemption for copper of `net` near aperture `sid`: a pad aperture exempts its own net > 0; a free
    /// pad's aperture exempts its owner (anyone while unowned); a graphic aperture (GMASK) exempts no one when it exposes
    /// netless static copper, else it belongs to the static net it exposes, else to the lowest-id routed item that
    /// reaches it, else to whoever reaches it first.
    fn mask_exempt(&self, sid: StaticId, net: NetId) -> bool {
        let mut un = Units(0);
        let bd = &self.board;
        let s = &bd.statics[sid as usize];
        let StaticKind::Mask { pad } = s.kind else { return false };
        if pad == GMASK_PAD && self.drcfix {
            return self.gm_exempt(sid, net, &mut un.0);
        }
        if pad == GMASK_PAD {
            if bd.gmask_netless.binary_search(&sid).is_ok() {
                return false;
            }
            if s.net != 0 {
                return s.net == net;
            }
            let mut best: Option<(ItemId, NetId)> = None;
            let mut ids = Vec::new();
            for l in 0..bd.layers.len() as LayerId {
                if s.layers & layer_bit(l) == 0 {
                    continue;
                }
                self.routed.query(l, &s.shape.bbox().inflate(bd.rules.mask_to_copper + 1), &mut ids); un.0 += ids.len() as u64;
                for &id in &ids {
                    let Some(it) = self.routed.get(id) else { continue };
                    let land = !matches!(it.geom, RoutedGeom::Via { .. }) || self.vf(id) & layer_bit(l) != 0;
                    if land && !sgu(&mut un.0, &it.shape(), &s.shape, bd.rules.mask_to_copper) && best.is_none_or(|(b, _)| id < b) {
                        best = Some((id, it.net));
                    }
                }
            }
            return best.is_none_or(|(_, o)| o == net);
        }
        if bd.is_free_pad(pad) {
            return self.free_pad_owner(pad).is_none_or(|o| o == net);
        }
        net != 0 && net == s.net
    }

    /// Pushes the mask conflict with aperture `sid`; DRCFIX: once per KiCad mask item (one item's glyphs or outline
    /// pieces are one aperture to KiCad, reported once per copper item).
    fn push_mask(&self, out: &mut Vec<Conflict>, sid: StaticId) {
        if self.drcfix {
            let bd = &self.board;
            let gm = |s: StaticId| matches!(bd.statics[s as usize].kind, StaticKind::Mask { pad } if pad == GMASK_PAD);
            if gm(sid) {
                let g = self.gm_item_of(sid);
                if out.iter().any(|o| matches!(*o, Conflict::Static(s2, Rel::Mask) if gm(s2) && self.gm_item_of(s2) == g)) {
                    return;
                }
            }
        }
        push(out, Conflict::Static(sid, Rel::Mask));
    }

    /// DRCFIX: the KiCad mask item (`Board::gm_items`) of GMASK record `sid`.
    #[inline]
    fn gm_item_of(&self, sid: StaticId) -> u32 {
        let bd = &self.board;
        bd.gm_group.get((sid - bd.gm_first) as usize).copied().unwrap_or(u32::MAX)
    }

    /// DRCFIX mask exemption of copper of `net` reaching GMASK record `sid`, per KiCad item (checkMaskAperture keys
    /// its owner by the mask item, and the DRC visits tracks and vias before pads): an item whose static copper is
    /// netless or of two nets exempts no one; an item with static copper of one net exempts that net; an unclaimed
    /// item belongs, inside `check_routes`, to the lowest-id routed item that reaches any of its records, and outside
    /// it (the routers' legality, whose verdicts S3 caches as static) to no one.
    fn gm_exempt(&self, sid: StaticId, net: NetId, un: &mut u64) -> bool {
        let bd = &self.board;
        let Some(g) = bd.gm_items.get(self.gm_item_of(sid) as usize) else { return false };
        if g.contested() {
            return false;
        }
        let c = g.claim();
        if c != 0 {
            return c == net;
        }
        if !self.gm_firstcome {
            return false;
        }
        let m = bd.rules.mask_to_copper;
        let mut best: Option<(ItemId, NetId)> = None;
        let mut ids = Vec::new();
        for &rs in &g.recs {
            let s = &bd.statics[rs as usize];
            self.routed.query(g.layer, &s.shape.bbox().inflate(m + 1), &mut ids);
            *un += ids.len() as u64;
            for &id in &ids {
                if best.is_some_and(|(b, _)| id >= b) {
                    continue;
                }
                let Some(it) = self.routed.get(id) else { continue };
                let land = !matches!(it.geom, RoutedGeom::Via { .. }) || self.vf(id) & layer_bit(g.layer) != 0;
                if land && !sgu(un, &it.shape(), &s.shape, m) {
                    best = Some((id, it.net));
                }
            }
        }
        best.is_none_or(|(_, o)| o == net)
    }

    /// DRCFIX: KiCad's too_many_vias (DRC_TEST_PROVIDER_MATCHED_LENGTH::checkViaCounts). Each via takes the `via_count`
    /// rule EvalRules gives it (`Board::via_count_rule`); per (rule, net) the vias are counted, and a count above the
    /// rule's max is one violation (a = the first via over the max, b = NET<net>). Every via of the file counts, fixed
    /// and human copper included, as in KiCad.
    fn too_many_vias(&self, routes: &Routes) -> Vec<Violation> {
        let bd = &self.board;
        if !bd.rules.sev_of("sev_too_many_vias") {
            return Vec::new();
        }
        let mut per: std::collections::BTreeMap<(usize, NetId), Vec<usize>> = std::collections::BTreeMap::new();
        for (i, v) in routes.vias.iter().enumerate() {
            let (Some(sp), Some(n)) = (bd.spans.get(v.span as usize), bd.nets.get(v.net as usize)) else { continue };
            let land = Shape::Circle { c: v.p, r: ceil_half(v.dia) };
            if let Some(k) = bd.via_count_rule(n.cls, sp.layers(), sp.top, &land) {
                per.entry((k, v.net)).or_default().push(i);
            }
        }
        let mut out = Vec::new();
        for ((k, net), vs) in per {
            if let Some(m) = bd.crules[k].max {
                if (vs.len() as i64) > m {
                    out.push(Violation { rel: "too_many_vias", a: format!("V{}", vs[m.max(0) as usize]), b: format!("NET{}", net), layer: -1 });
                }
            }
        }
        out
    }

    /// Point e lies in a fill knockout of zone z on `layer`: other-net copper (zone fills aside) grown by
    /// max(zone clearance, item clearance), other-net holes, the board edge, foreign routed copper or unflashed via holes.
    fn knocked_out(&self, z: &Zone, layer: LayerId, e: Pt) -> bool {
        let bd = &self.board;
        let lb = layer_bit(layer);
        if bd.keepouts.iter().any(|k| k.flags.contains('Z') && k.layers & lb != 0 && k.poly.contains(e)) {
            return true;
        }
        let pt = Shape::Circle { c: e, r: 0 };
        let q = BBox::of_pt(e).inflate(bd.max_clr.max(z.clr) + 1);
        let mut ids = Vec::new();
        self.stat.query(layer, &q, &mut ids);
        for sid in ids {
            let s = &bd.statics[sid as usize];
            let c = match s.kind {
                StaticKind::Copper { owner, clr, .. } => {
                    if matches!(owner, CuOwner::Zone(_)) || (s.net == z.net && z.net != 0) {
                        continue;
                    }
                    z.clr.max(clr)
                }
                StaticKind::Hole { hclr, .. } => {
                    if s.net == z.net && z.net != 0 {
                        continue;
                    }
                    z.clr.max(hclr).max(bd.rules.hole_clearance)
                }
                StaticKind::Edge { .. } => z.clr.max(bd.rules.copper_edge_clearance),
                _ => continue,
            };
            if !shape_ge(&pt, &s.shape, c) {
                return true;
            }
        }
        let mut rids = Vec::new();
        let qr = if self.holeko == 2 { q.inflate(HOLEKO_MARGIN_NM) } else { q };
        self.routed.query(layer, &qr, &mut rids);
        for id in rids {
            let Some(it) = self.routed.get(id) else { continue };
            if it.net == z.net && z.net != 0 {
                continue;
            }
            let Some((s, c, _)) = self.fill_cut(id, it, lb, z.clr, self.holeko) else { continue };
            if !shape_ge(&pt, &s, c) {
                return true;
            }
        }
        false
    }

    // ------------------------------------------------------------------ internals

    fn report(&self, out: &[Conflict], me: ItemId, label: &std::collections::HashMap<ItemId, String>, layer: i32, viol: &mut Vec<Violation>) {
        let a = label.get(&me).cloned().unwrap_or_default();
        for c in out {
            match *c {
                Conflict::Routed(o, rel) => {
                    if o > me {
                        viol.push(Violation { rel: rel_name(rel), a: a.clone(), b: label.get(&o).cloned().unwrap_or_default(), layer });
                    }
                }
                Conflict::Static(sid, rel) => {
                    let s = &self.board.statics[sid as usize];
                    let b = match s.kind {
                        StaticKind::Copper { owner: CuOwner::Pad(p), .. } => format!("PAD{}", p),
                        StaticKind::Copper { owner: CuOwner::Graphic(f), .. } => format!("GR{}:{}", f, sid),
                        StaticKind::Copper { owner: CuOwner::Zone(z), .. } => format!("ZONE{}:{}", z, sid),
                        StaticKind::Hole { hid, .. } => format!("HOLE{}", hid),
                        StaticKind::Mask { pad } if pad == GMASK_PAD => format!("GMASK{}", sid),
                        StaticKind::Mask { pad } => format!("MASK{}", pad),
                        StaticKind::Edge { eid } => format!("EDGE{}", eid),
                        StaticKind::Keepout { kid, .. } => format!("KO{}", kid),
                    };
                    viol.push(Violation { rel: rel_name(rel), a: a.clone(), b, layer });
                }
                Conflict::Rule(k) => viol.push(Violation { rel: rule_name(k), a: a.clone(), b: "-".into(), layer }),
            }
        }
    }

    /// `drc_window`: judge the width by KiCad's DRC window (human copper) instead of the router window.
    #[allow(clippy::too_many_arguments)]
    fn seg_ctx(&self, net: NetId, layer: LayerId, shape: &Shape, width: i64, clr_floor: i64, drc_window: bool, tm: TMask, out: &mut Vec<Conflict>) -> SegCtx {
        let cls = self.board.nets[net as usize].cls;
        // custom track_width rule (FORMAT.md Change 2026-11-14b): replaces the DRC window bound it sets
        let (rlo, rhi) = self.board.item_rule(CType::TrackWidth, layer as usize, tm);
        if self.board.rules.sev.width && (rlo.is_some_and(|m| width < m) || rhi.is_some_and(|m| width > m)) {
            push(out, Conflict::Rule(RuleKind::Width));
        }
        match self.board.track_rule(cls, layer, shape) {
            Some(r) => {
                let (lo, hi) = if drc_window { (rlo.unwrap_or(r.dw_min), rhi.unwrap_or(r.dw_max)) } else { (r.w_min, r.w_max) };
                // the router window always applies to our copper; the DRC window only if track_width is an error
                if (width < lo || width > hi) && (!drc_window || self.board.rules.sev.width) {
                    push(out, Conflict::Rule(RuleKind::Width));
                }
                SegCtx { own: clr_floor.max(r.clr), hclr: r.hclr, eclr: r.eclr }
            }
            None => {
                push(out, Conflict::Rule(RuleKind::NoTrackRule));
                let ru = &self.board.rules;
                SegCtx { own: clr_floor.max(ru.min_clearance), hclr: ru.hole_clearance, eclr: ru.copper_edge_clearance }
            }
        }
    }

    fn add_segment_raw(&mut self, pid: i32, width: i64, clr_floor: i64, layer: LayerId, a: Pt, b: Pt, net: NetId, flags: &str) -> ItemId {
        let r = ceil_half(width);
        let shape = Shape::Capsule { a, b, r };
        let mut sink = Vec::new();
        let tm = self.seg_tmask(net, layer, &shape);
        let ctx = self.seg_ctx(net, layer, &shape, width, clr_floor, flags.contains('H'), tm, &mut sink);
        let item = RoutedItem {
            net,
            cls: self.board.nets[net as usize].cls,
            geom: RoutedGeom::Seg { layer, a, b },
            r,
            clr: ctx.own,
            hclr: ctx.hclr,
            h2h: 0,
            pid,
            flags: if flags.is_empty() { "-".into() } else { flags.into() },
            size: width,
            drill: 0,
        };
        let id = self.routed.insert(item);
        self.set_rm(id, tm);
        id
    }

    fn via_params(&self, net: NetId, span: SpanId, p: Pt, padstack: Option<(i64, i64)>) -> (Option<ViaRule>, i64, i64) {
        let rule = self.via_rule(net, span, p).cloned();
        let (dia, drill) = match (padstack, &rule) {
            (Some(ps), _) => ps,
            (None, Some(r)) => self.via_pad_r(net, span, p, r),
            (None, None) => (self.board.rules.min_via_diameter, self.board.rules.min_through_drill),
        };
        (rule, dia, drill)
    }

    fn add_via_raw(&mut self, span: SpanId, p: Pt, net: NetId, dia: i64, drill: i64, flags: &str) -> ItemId {
        let (rule, _, _) = self.via_params(net, span, p, Some((dia, drill)));
        let ru = &self.board.rules;
        let (clr, hclr, h2h) = match &rule {
            Some(r) => (r.clr, r.hclr, r.h2h),
            None => (ru.min_clearance, ru.hole_clearance, ru.hole_to_hole),
        };
        let sp = &self.board.spans[span as usize];
        let item = RoutedItem {
            net,
            cls: self.board.nets[net as usize].cls,
            geom: RoutedGeom::Via { span, top: sp.top, bot: sp.bot, p, drill_r: ceil_half(drill) },
            r: ceil_half(dia),
            clr,
            hclr,
            h2h,
            pid: -1,
            flags: if flags.is_empty() { "-".into() } else { flags.into() },
            size: dia,
            drill,
        };
        let tm = self.via_tmask(net, span, &Shape::Circle { c: p, r: ceil_half(dia) });
        let id = self.routed.insert(item);
        self.set_rm(id, tm);
        self.set_vf(id, u64::MAX);
        id
    }

    #[allow(clippy::too_many_arguments)]
    fn seg_conflicts(&self, net: NetId, layer: LayerId, a: Pt, b: Pt, width: i64, clr_floor: i64, skip: Option<ItemId>, with_routed: bool, out: &mut Vec<Conflict>) {
        self.seg_conflicts_x(net, layer, a, b, width, clr_floor, skip, with_routed, false, false, out)
    }

    #[allow(clippy::too_many_arguments)]
    /// `any_angle` = human copper (flag H): any angle allowed, width judged by the DRC window.
    /// `first`: stop at the first conflict (callers that only ask whether the list is empty).
    fn seg_conflicts_x(&self, net: NetId, layer: LayerId, a: Pt, b: Pt, width: i64, clr_floor: i64, skip: Option<ItemId>, with_routed: bool, any_angle: bool, first: bool, out: &mut Vec<Conflict>) {
        self.seg_conflicts_y(net, layer, a, b, width, clr_floor, skip, with_routed, any_angle, first, true, out)
    }

    /// The Routed entries of `legal_segment`, in its order, without its static and rule tests (`statics` false in
    /// seg_conflicts_y; the routed part reads none of their results). For S3's searches on custom-rule boards
    /// (PCBR_S3_TIGHTQ), whose static verdicts are cached apart and which read only the Routed entries.
    pub fn routed_segment(&self, profile: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId) -> Vec<Conflict> {
        let p = &self.board.profiles[profile as usize];
        let mut out = Vec::new();
        self.seg_conflicts_y(net, layer, a, b, p.width, p.clr, None, true, false, false, false, &mut out);
        one_per_item(out)
    }

    /// seg_conflicts_x; `statics` false skips the static items and the rule tests (the routed part is the same).
    #[allow(clippy::too_many_arguments)]
    fn seg_conflicts_y(&self, net: NetId, layer: LayerId, a: Pt, b: Pt, width: i64, clr_floor: i64, skip: Option<ItemId>, with_routed: bool, any_angle: bool, first: bool, statics: bool, out: &mut Vec<Conflict>) {
        let mut un = Units(0);
        let bd = &self.board;
        if (layer as usize) >= bd.layers.len() {
            push(out, Conflict::Rule(RuleKind::LayerRole));
            return;
        }
        let r = ceil_half(width);
        let shape = Shape::Capsule { a, b, r };
        if statics && !is_octilinear(a, b) && !any_angle {
            push(out, Conflict::Rule(RuleKind::NotOctilinear));
        }
        if statics && bd.layers[layer as usize].role == 'N' {
            push(out, Conflict::Rule(RuleKind::LayerRole));
        }
        // layer rule P3 (inert without the merged records). Relation 1 is our own routing rule, so the human's
        // copper (any_angle, flag H) is not held to it; relation 2 is a DRC rule of the board and holds for all.
        let lb = layer_bit(layer);
        if statics && self.closed & lb != 0 && !any_angle && self.zone_layers.get(net as usize).map_or(0, |&m| m) & lb == 0 && !self.in_opening(layer, a, b) {
            push(out, Conflict::Rule(RuleKind::ClosedPlane));
        }
        if statics && self.ban_layers.get(bd.nets[net as usize].cls as usize).map_or(0, |&m| m) & lb != 0 {
            push(out, Conflict::Rule(RuleKind::ClassBan));
        }
        let tm = if let Some(id) = skip { self.rm(id) } else { self.seg_tmask(net, layer, &shape) };
        let ctx = self.seg_ctx(net, layer, &shape, width, clr_floor, any_angle, tm, out);
        if statics && !(self.inside_outline(a) && self.inside_outline(b)) {
            push(out, Conflict::Rule(RuleKind::OutsideBoard));
        }
        if first && !out.is_empty() {
            return;
        }
        let cls = bd.nets[net as usize].cls;
        let ef = self.eff(any_angle);
        let eps = ef.eps;
        let ru = &bd.rules;
        let q: BBox = shape.bbox().inflate(bd.max_clr + 1);
        let mut ids = scratch_take();
        if statics {
            self.stat.query(layer, &q, &mut ids);
            un.0 += ids.len() as u64;
        }
        for &sid in ids.iter() {
            if first && !out.is_empty() {
                break;
            }
            let s = &bd.statics[sid as usize];
            let sm = bd.smask[sid as usize];
            let (t, rel) = match s.kind {
                StaticKind::Copper { owner, clr, .. } => {
                    if same_net(net, s.net) || bd.nettie_exempt(net, s) {
                        continue;
                    }
                    if let CuOwner::Pad(p) = owner {
                        if bd.is_free_pad(p) && self.free_pad_ok(p, net, &shape, &s.shape) {
                            continue;
                        }
                    }
                    let v = self.clr_pair(layer, tm, sm, ctx.own.max(clr).max(bd.pair_clearance(cls, s.cls, layer)), cls, s.cls);
                    (ef.v(ef.clr, v) - eps, Rel::Clearance)
                }
                StaticKind::Hole { hclr, .. } => {
                    if same_net(net, s.net) {
                        continue;
                    }
                    // DRCFIX (H12): the pad hole's item on this layer
                    let sm = self.sml(sid).get(layer as usize).copied().unwrap_or(sm);
                    let v = self.typ_pair(CType::HoleClearance, layer, tm, sm, ctx.hclr.max(hclr), ru.hole_clearance);
                    (ef.v(ef.hole, v) - eps, Rel::HoleClearance)
                }
                StaticKind::Mask { .. } => {
                    // KiCad's mask test exempts only a shared net > 0: a no-net track in a no-net pad's aperture
                    // bridges (TinyFPGA J3-G); free pads and graphic apertures belong to the first net (mask_exempt)
                    if !ef.mask {
                        continue;
                    }
                    // the distance test first: the exemption reads routed copper (GMASK owner, free pad owner) and costs
                    // far more; the result is the same (C, H37 11-15: 61.5M exemption calls -> 4.0M, S3 1024 -> 538 s)
                    if sgu(&mut un.0, &shape, &s.shape, bd.rules.mask_to_copper) || self.mask_exempt(sid, net) {
                        continue;
                    }
                    // A16 B1: KiCad's solder-mask test is strict at mask_to_copper (+ the aperture's expansion, already
                    // in the aperture) with no DRC epsilon, for our copper and human copper alike
                    (bd.rules.mask_to_copper, Rel::Mask)
                }
                StaticKind::Edge { .. } => {
                    let v = self.typ_pair(CType::EdgeClearance, layer, tm, sm, ctx.eclr, ru.copper_edge_clearance);
                    (ef.v(ef.edge, v) - eps, Rel::Edge)
                }
                StaticKind::Keepout { no_tracks, .. } => {
                    if !no_tracks || !ef.keepout {
                        continue;
                    }
                    (0, Rel::Keepout)
                }
            };
            if !sgu(&mut un.0, &shape, &s.shape, t) {
                if rel == Rel::Mask {
                    self.push_mask(out, sid);
                } else {
                    push(out, Conflict::Static(sid, rel));
                }
            }
        }
        scratch_put(ids);
        if !with_routed || (first && !out.is_empty()) {
            return;
        }
        let mut rids = Vec::new();
        // A16 B2: untented vias' mask apertures reach their margin beyond the via pad
        let ap_layer = ef.mask && self.via_aperture_layers(0, bd.layers.len() as LayerId - 1) & layer_bit(layer) != 0;
        let qr = if ap_layer { q.inflate(ru.via_mask_margin) } else { q };
        if chkbb_on() {
            un.0 += self.routed.query_bb(layer, &qr, &mut rids);
        } else {
            self.routed.query(layer, &qr, &mut rids);
            un.0 += rids.len() as u64;
        }
        for id in rids {
            if Some(id) == skip {
                continue;
            }
            let Some(it) = self.routed.get(id) else { continue };
            // a foreign untented via's aperture on this outer layer bridges to this track within mask_to_copper (KiCad
            // exempts only a shared net > 0)
            if ap_layer && !(net != 0 && net == it.net) {
                if let RoutedGeom::Via { top, bot, p, .. } = it.geom {
                    if self.via_aperture_layers(top, bot) & layer_bit(layer) != 0 && !sgu(&mut un.0, &shape, &self.via_aperture(p, it.r), ru.mask_to_copper) {
                        push(out, Conflict::Routed(id, Rel::Mask));
                    }
                }
            }
            if same_net(net, it.net) {
                continue;
            }
            // (DRCFIX, H12: a via's masks on this layer)
            let om = self.rml(id).get(layer as usize).copied().unwrap_or_else(|| self.rm(id));
            // a via without copper on this layer is only a hole here (KiCad: hole_clearance only)
            let land_here = !matches!(it.geom, RoutedGeom::Via { .. }) || self.vf(id) & layer_bit(layer) != 0;
            if land_here {
                let v = self.clr_pair(layer, tm, om, ctx.own.max(it.clr).max(bd.pair_clearance(cls, it.cls, layer)), cls, it.cls);
                let t = ef.v(ef.clr, v) - eps;
                if !sgu(&mut un.0, &shape, &it.shape(), t) {
                    push(out, Conflict::Routed(id, Rel::Clearance));
                }
            }
            // KiCad reports hole clearance besides copper clearance for the same pair (iMX8MP, TinyFPGA)
            if let Some(d) = it.drill_shape() {
                let hv = self.typ_pair(CType::HoleClearance, layer, tm, om, ctx.hclr.max(it.hclr), ru.hole_clearance);
                if !sgu(&mut un.0, &shape, &d, ef.v(ef.hole, hv) - eps) {
                    push(out, Conflict::Routed(id, Rel::HoleClearance));
                }
            }
        }
    }

    /// Effective relation switches and epsilon (FORMAT.md Change 2026-11-14): a relation whose
    /// DRC severity is not "error" keeps only its physical minimum (no overlap); the mask relation
    /// and keepouts are then skipped. Human copper is judged with KiCad's own epsilon.
    fn eff(&self, human: bool) -> Eff {
        let ru = &self.board.rules;
        let s = &ru.sev;
        Eff {
            clr: s.clearance,
            hole: s.hole_clearance,
            h2h: s.hole_to_hole,
            edge: s.edge,
            mask: s.mask,
            keepout: s.keepout,
            eps: if human { ru.eps.max(ru.kicad_eps) } else { ru.eps },
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn via_conflicts(&self, net: NetId, span: SpanId, p: Pt, padstack: Option<(i64, i64)>, skip: Option<ItemId>, with_routed: bool, out: &mut Vec<Conflict>) {
        self.via_conflicts_x(net, span, p, padstack, skip, with_routed, false, false, out)
    }

    /// `human` = human copper (flag H): via-in-pad (router policy) not applied, KiCad epsilon.
    /// `first`: stop at the first conflict (callers that only ask whether the list is empty).
    #[allow(clippy::too_many_arguments)]
    fn via_conflicts_x(&self, net: NetId, span: SpanId, p: Pt, padstack: Option<(i64, i64)>, skip: Option<ItemId>, with_routed: bool, human: bool, first: bool, out: &mut Vec<Conflict>) {
        self.via_conflicts_y(net, span, p, padstack, skip, with_routed, human, first, true, out)
    }

    /// The Routed entries of `legal_via`, in its order, without its static items, outline and size tests (`statics`
    /// false in via_conflicts_y; the routed part reads none of their results). For S3's searches on custom-rule boards
    /// (PCBR_S3_TIGHTQ), whose static via verdicts are cached apart.
    pub fn routed_via(&self, span: SpanId, p: Pt, net: NetId) -> Vec<Conflict> {
        let mut out = Vec::new();
        self.via_conflicts_y(net, span, p, None, None, true, false, false, false, &mut out);
        one_per_item(out)
    }

    /// via_conflicts_x; `statics` false skips the static items and the outline / size tests (the routed part is the same).
    #[allow(clippy::too_many_arguments)]
    fn via_conflicts_y(&self, net: NetId, span: SpanId, p: Pt, padstack: Option<(i64, i64)>, skip: Option<ItemId>, with_routed: bool, human: bool, first: bool, statics: bool, out: &mut Vec<Conflict>) {
        let mut un = Units(0);
        let bd = &self.board;
        let ef = self.eff(human);
        let n = &bd.nets[net as usize];
        if n.vcap == 0 && !human {
            push(out, Conflict::Rule(RuleKind::ViaForbidden));
        }
        if (span as usize) >= bd.spans.len() {
            push(out, Conflict::Rule(RuleKind::NoViaRule));
            return;
        }
        let (rule, dia, drill) = self.via_params(net, span, p, padstack);
        let ru = &bd.rules;
        let (clr, hclr, h2h, eclr) = match &rule {
            Some(r) => (r.clr, r.hclr, r.h2h, r.eclr),
            None => {
                push(out, Conflict::Rule(RuleKind::NoViaRule));
                (ru.min_clearance, ru.hole_clearance, ru.hole_to_hole, ru.copper_edge_clearance)
            }
        };
        if statics && !self.inside_outline(p) {
            push(out, Conflict::Rule(RuleKind::OutsideBoard));
        }
        let sp = &bd.spans[span as usize];
        let land = Shape::Circle { c: p, r: ceil_half(dia) };
        let hole = Shape::Circle { c: p, r: ceil_half(drill) };
        let tm = if let Some(id) = skip { self.rm(id) } else { self.via_tmask(net, span, &land) };
        let (min_d, min_dr) = if sp.kind == SpanKind::Micro { (ru.min_uvia_diameter, ru.min_uvia_drill) } else { (ru.min_via_diameter, ru.min_through_drill) };
        // custom via_diameter / hole_size / annular_width rules replace the board minimums (no layer clause)
        let nla = bd.layers.len();
        let (dlo, dhi) = bd.item_rule(CType::ViaDiameter, nla, tm);
        let (hlo, hhi) = bd.item_rule(CType::HoleSize, nla, tm);
        let (alo, ahi) = bd.item_rule(CType::Annular, nla, tm);
        let ann = (dia - drill) / 2;
        let bad_d = dia < dlo.unwrap_or(min_d) || dhi.is_some_and(|m| dia > m);
        let bad_h = drill < hlo.unwrap_or(min_dr) || hhi.is_some_and(|m| drill > m);
        let bad_a = ann < alo.unwrap_or(ru.min_annular) || ahi.is_some_and(|m| ann > m);
        if statics && ((ru.sev.via_dia && bad_d) || (ru.sev.drill && bad_h) || (ru.sev.annular && bad_a)) {
            push(out, Conflict::Rule(RuleKind::ViaSize));
        }
        let eps = ef.eps;
        let cls = n.cls;
        let nl = bd.layers.len() as LayerId;
        // layers where this via has copper (human vias with unused layers removed: routes VFLASH)
        let vfl = if let Some(id) = skip { self.vf(id) } else { u64::MAX } & sp.layers();
        if first && !out.is_empty() {
            return;
        }
        // DRCFIX (H12): this via's term masks per layer for clearance and hole clearance (KiCad resolves those on the
        // constraint's layer; hole_to_hole, edge clearance and the size rules keep the item mask); empty off or with no
        // area near: `tm` on every layer, as before
        let tml_new;
        let tml: &[TMask] = match skip {
            _ if !self.lyr() => &[],
            Some(id) => self.rml(id),
            None => {
                tml_new = self.via_tml(cls, sp.layers(), vfl, p, ceil_half(dia), ceil_half(drill));
                &tml_new
            }
        };
        let tm_at = |l: LayerId| tml.get(l as usize).copied().unwrap_or(tm);
        // A16 B2: an untented via has a mask aperture on each outer layer its span reaches (its pad grown by
        // via_mask_margin). Foreign copper within mask_to_copper of it bridges, and so does a foreign aperture closer
        // than the mask web (strictly; web 0 = overlapping apertures).
        let apl = if ef.mask { self.via_aperture_layers(sp.top, sp.bot) } else { 0 };
        let ap = self.via_aperture(p, ceil_half(dia));
        let web = ru.mask_min_web;
        let reach = if ef.mask && ru.vias_untented { 2 * ru.via_mask_margin + web.max(0) } else { 0 };
        let q = land.bbox().inflate(bd.max_clr + 1 + reach);
        // statics on any span layer, ascending and once each (= per-layer queries + sort + dedup)
        let mut ids = scratch_take();
        if statics {
            self.stat.query_layers(sp.layers(), &q, &mut ids);
            un.0 += ids.len() as u64;
        }
        // (pad, layer) pairs this via's aperture already bridges (pad copper statics precede mask statics)
        let mut ap_pads: Vec<(PadId, LayerSet)> = Vec::new();
        for &sid in ids.iter() {
            if first && !out.is_empty() {
                break;
            }
            let s = &bd.statics[sid as usize];
            let sm = bd.smask[sid as usize];
            // the pair's layer: first layer the static shares with the span
            let first_layer = (s.layers & sp.layers()).trailing_zeros().min(nl as u32 - 1) as LayerId;
            match s.kind {
                StaticKind::Copper { owner, clr: sclr, hclr: shclr } => {
                    // B2: pad and graphic copper of another net (shared net > 0 exempt) within mask_to_copper of the
                    // aperture; a free pad this net may take, and net-tie copper, are exempt
                    if apl & s.layers != 0 && !(net != 0 && net == s.net) && !matches!(owner, CuOwner::Zone(_)) && !bd.nettie_exempt(net, s) {
                        let free = matches!(owner, CuOwner::Pad(fp) if bd.is_free_pad(fp) && self.free_pad_owner(fp).is_none_or(|o| o == net));
                        if !free && !sgu(&mut un.0, &ap, &s.shape, ru.mask_to_copper) {
                            // KiCad reports a (via, pad) pair once per mask layer: one entry per pad and layer, and the
                            // pad's own aperture below adds none
                            let key = match owner { CuOwner::Pad(pid) => Some((pid, s.layers)), _ => None };
                            if key.is_none_or(|k| !ap_pads.contains(&k)) {
                                ap_pads.extend(key);
                                push(out, Conflict::Static(sid, Rel::Mask));
                            }
                        }
                    }
                    if same_net(net, s.net) {
                        if let CuOwner::Pad(pid) = owner {
                            let outer = first_layer == 0 || first_layer == nl - 1;
                            let fp = bd.pads[pid as usize].fp;
                            // VIPNOFIT (FORMAT.md Change 2026-11-22): or the via is centred on this pad of a footprint
                            // with a VIPIN record and has its padstack (Board::vip_grant; false without VIPIN records)
                            if !human && outer && !bd.fps[fp as usize].vip && shapes_touch(&land, &s.shape)
                                && !bd.vip_grant(pid, &s.shape, cls, span, p, dia, drill) {
                                push(out, Conflict::Rule(RuleKind::ViaInPad));
                            }
                        }
                        continue;
                    }
                    // a via in a free pad takes it (no copper clearance) but its hole still counts
                    let free_ok = matches!(owner, CuOwner::Pad(p) if bd.is_free_pad(p) && vfl & s.layers != 0 && self.free_pad_ok(p, net, &land, &s.shape));
                    let v = self.clr_pair(first_layer, tm_at(first_layer), sm, clr.max(sclr).max(bd.pair_clearance(cls, s.cls, first_layer)), cls, s.cls);
                    let hv = self.typ_pair(CType::HoleClearance, first_layer, tm_at(first_layer), sm, hclr.max(shclr), ru.hole_clearance);
                    if !free_ok && vfl & s.layers != 0 && !bd.nettie_exempt(net, s) && !sgu(&mut un.0, &land, &s.shape, ef.v(ef.clr, v) - eps) {
                        push(out, Conflict::Static(sid, Rel::Clearance));
                    }
                    if !sgu(&mut un.0, &hole, &s.shape, ef.v(ef.hole, hv) - eps) {
                        push(out, Conflict::Static(sid, Rel::HoleClearance));
                    }
                }
                StaticKind::Hole { h2h: sh2h, hclr: shclr, .. } => {
                    // co-located drills are KiCad's separate holes_co_located check, not hole_to_hole
                    let mut coloc = matches!(s.shape, Shape::Circle { c, .. } if c == p);
                    // DRCFIX: and that check reports them (a via at a round pad / NPTH drill's centre, any net)
                    if self.drcfix && matches!(s.shape, Shape::Circle { c, .. } if self.coloc_pt(c, p)) {
                        if bd.rules.sev_of("sev_holes_co_located") {
                            push(out, Conflict::Static(sid, Rel::Colocated));
                        }
                        coloc = true;
                    }
                    let h2v = self.typ_pair(CType::HoleToHole, first_layer, tm, sm, h2h.max(sh2h), ru.hole_to_hole);
                    let mut hv = self.typ_pair(CType::HoleClearance, first_layer, tm, sm, hclr.max(shclr), ru.hole_clearance);
                    // DRCFIX (H12): this via's land on each of its copper layers against the pad hole's item there
                    let hsl = self.sml(sid);
                    if !(tml.is_empty() && hsl.is_empty()) && vfl & s.layers != 0 {
                        hv = layers_of(vfl & s.layers)
                            .map(|l| self.typ_pair(CType::HoleClearance, l, tm_at(l), hsl.get(l as usize).copied().unwrap_or(sm), hclr.max(shclr), ru.hole_clearance))
                            .max()
                            .unwrap_or(hv);
                    }
                    if !coloc && !sgu(&mut un.0, &hole, &s.shape, ef.v(ef.h2h, h2v) - eps) {
                        push(out, Conflict::Static(sid, Rel::HoleToHole));
                    } else if vfl != 0 && !same_net(net, s.net) && !sgu(&mut un.0, &land, &s.shape, ef.v(ef.hole, hv) - eps) {
                        push(out, Conflict::Static(sid, Rel::HoleClearance));
                    }
                }
                StaticKind::Mask { pad } => {
                    // B1: strict at mask_to_copper, no epsilon; B2: this via's own aperture against the foreign one at
                    // the mask web
                    if ef.mask && !ap_pads.contains(&(pad, s.layers)) {
                        let copper = vfl & s.layers != 0 && !sgu(&mut un.0, &land, &s.shape, ru.mask_to_copper);
                        let apertures = apl & s.layers != 0 && !sgu(&mut un.0, &ap, &s.shape, web);
                        // the exemption only where a distance test fails (same result, see seg_conflicts_x)
                        if (copper || apertures) && !self.mask_exempt(sid, net) {
                            self.push_mask(out, sid);
                        }
                    }
                }
                StaticKind::Edge { .. } => {
                    let v = self.typ_pair(CType::EdgeClearance, first_layer, tm, sm, eclr, ru.copper_edge_clearance);
                    if !sgu(&mut un.0, if vfl != 0 { &land } else { &hole }, &s.shape, ef.v(ef.edge, v) - eps) {
                        push(out, Conflict::Static(sid, Rel::Edge));
                    }
                }
                StaticKind::Keepout { no_vias, .. } => {
                    if ef.keepout && no_vias && !sgu(&mut un.0, &land, &s.shape, 0) {
                        push(out, Conflict::Static(sid, Rel::Keepout));
                    }
                }
            }
        }
        scratch_put(ids);
        if !with_routed {
            return;
        }
        let mut rids = Vec::new();
        let mut tmp = Vec::new();
        let bb = chkbb_on();
        for l in sp.top..=sp.bot {
            if bb {
                un.0 += self.routed.query_bb(l, &q, &mut rids);
            } else {
                self.routed.query(l, &q, &mut tmp);
                un.0 += tmp.len() as u64;
                rids.extend_from_slice(&tmp);
            }
        }
        rids.sort_unstable();
        rids.dedup();
        for id in rids {
            if Some(id) == skip {
                continue;
            }
            let Some(it) = self.routed.get(id) else { continue };
            let same = same_net(net, it.net);
            let om = self.rm(id);
            // B2 exempts only a shared net > 0 (KiCad's mask test)
            let mask_same = net != 0 && net == it.net;
            match it.geom {
                RoutedGeom::Seg { layer, .. } => {
                    if apl & layer_bit(layer) != 0 && !mask_same && !sgu(&mut un.0, &ap, &it.shape(), ru.mask_to_copper) {
                        push(out, Conflict::Routed(id, Rel::Mask));
                    }
                    if same {
                        continue;
                    }
                    let v = self.clr_pair(layer, tm_at(layer), om, clr.max(it.clr).max(bd.pair_clearance(cls, it.cls, layer)), cls, it.cls);
                    let hv = self.typ_pair(CType::HoleClearance, layer, tm_at(layer), om, hclr.max(it.hclr), ru.hole_clearance);
                    if vfl & layer_bit(layer) != 0 && !sgu(&mut un.0, &land, &it.shape(), ef.v(ef.clr, v) - eps) {
                        push(out, Conflict::Routed(id, Rel::Clearance));
                    }
                    if !sgu(&mut un.0, &hole, &it.shape(), ef.v(ef.hole, hv) - eps) {
                        push(out, Conflict::Routed(id, Rel::HoleClearance));
                    }
                }
                RoutedGeom::Via { p: op, top, bot, .. } => {
                    // same centre: stacked 碌vias, or co-located drills (KiCad holes_co_located, not hole_to_hole)
                    let mut stacked = op == p;
                    // DRCFIX: KiCad reports the co-located pair when the two layer sets share two copper layers or more
                    // (testHoleAgainstHole: fewer is no issue, so stacked µvias on adjacent spans stay legal); any net
                    if self.drcfix && self.coloc_pt(op, p) {
                        stacked = true;
                        let (lo, hi) = (top.max(sp.top), bot.min(sp.bot));
                        // (an error unless the board's KiCad severity says otherwise; KiCad's default is a warning, S0
                        // writes the project's value under the switch)
                        if hi >= lo && hi - lo >= 1 && bd.rules.sev_of("sev_holes_co_located") {
                            push(out, Conflict::Routed(id, Rel::Colocated));
                        }
                    }
                    let mut olm = 0u64;
                    for l in top..=bot {
                        olm |= layer_bit(l);
                    }
                    let ofl = self.vf(id) & olm;
                    let both = vfl & ofl;
                    let shared = if both != 0 { both.trailing_zeros() as LayerId } else { (top.max(sp.top)) as LayerId };
                    let ohole = it.drill_shape().unwrap();
                    // B2: my aperture against its pad, its aperture against my pad, the two apertures at the web
                    if ef.mask && ru.vias_untented && !mask_same {
                        let oapl = self.via_aperture_layers(top, bot);
                        let oap = self.via_aperture(op, it.r);
                        let m = ru.mask_to_copper;
                        if (apl & ofl != 0 && !sgu(&mut un.0, &ap, &it.shape(), m)) || (oapl & vfl != 0 && !sgu(&mut un.0, &land, &oap, m)) || (apl & oapl != 0 && !sgu(&mut un.0, &ap, &oap, web)) {
                            push(out, Conflict::Routed(id, Rel::Mask));
                        }
                    }
                    let h2v = self.typ_pair(CType::HoleToHole, shared, tm, om, h2h.max(it.h2h), ru.hole_to_hole);
                    if !stacked && !sgu(&mut un.0, &hole, &ohole, ef.v(ef.h2h, h2v) - eps) {
                        push(out, Conflict::Routed(id, Rel::HoleToHole));
                        continue;
                    }
                    if same {
                        continue;
                    }
                    let mut v = self.clr_pair(shared, tm, om, clr.max(it.clr).max(bd.pair_clearance(cls, it.cls, shared)), cls, it.cls);
                    let mut hv = self.typ_pair(CType::HoleClearance, shared, tm, om, hclr.max(it.hclr), ru.hole_clearance);
                    // DRCFIX (H12): both vias' masks on each layer where the pair meets (copper-copper: both have
                    // copper; hole clearance: one's hole against the other's copper)
                    let oml = self.rml(id);
                    if !(tml.is_empty() && oml.is_empty()) {
                        let om_at = |l: LayerId| oml.get(l as usize).copied().unwrap_or(om);
                        v = layers_of(both)
                            .map(|l| self.clr_pair(l, tm_at(l), om_at(l), clr.max(it.clr).max(bd.pair_clearance(cls, it.cls, l)), cls, it.cls))
                            .max()
                            .unwrap_or(v);
                        hv = layers_of((ofl & sp.layers()) | (vfl & olm))
                            .map(|l| self.typ_pair(CType::HoleClearance, l, tm_at(l), om_at(l), hclr.max(it.hclr), ru.hole_clearance))
                            .max()
                            .unwrap_or(hv);
                    }
                    let ht = ef.v(ef.hole, hv) - eps;
                    if both != 0 && !sgu(&mut un.0, &land, &it.shape(), ef.v(ef.clr, v) - eps) {
                        push(out, Conflict::Routed(id, Rel::Clearance));
                    }
                    if (ofl & sp.layers() != 0 && !sgu(&mut un.0, &hole, &it.shape(), ht)) || (vfl & olm != 0 && !sgu(&mut un.0, &land, &ohole, ht)) {
                        push(out, Conflict::Routed(id, Rel::HoleClearance));
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::routes::Via;

    /// The FORMAT.md tiny board with untented vias (`via_mask_margin` = `margin`) and a second net.
    fn tiny_untented(margin: i64) -> Board {
        let t = include_str!("../../examples/tiny/board.pcbr")
            .replace("RULE via_mask_margin -1", &format!("RULE via_mask_margin {}\nRULE mask_min_web 0", margin))
            .replace("NET 1 N1 0 -1 S", "NET 1 N1 0 -1 S\nNET 2 N2 0 -1 S\nNET 3 N3 0 -1 S");
        Board::parse(&t).unwrap()
    }
    fn via(net: NetId, x: i64, y: i64) -> Via {
        Via { net, span: 0, p: Pt::new(x, y), dia: 600_000, drill: 300_000, flags: "-".into() }
    }
    fn mask_viols(b: Board, vias: Vec<Via>) -> Vec<Violation> {
        let mut r = Routes::new(b.hash, "test");
        r.vias = vias;
        Checker::new(b).check_routes(&r).into_iter().filter(|v| v.rel == "solder_mask_bridge").collect()
    }

    /// A16 B2, KiCad 9 on 0544/0545 (via_mask_margin 0.2 mm, mask web 0): two untented through vias of different nets
    /// whose apertures overlap bridge once on F.Mask and once on B.Mask, though their copper clears; apertures that only
    /// touch do not bridge (strict), and tented vias never do.
    #[test]
    fn untented_via_apertures_bridge_per_mask_layer() {
        // copper gap 0.3 mm >= clearance 0.2; apertures r 0.5 at 0.9 mm pitch overlap by 0.1
        let v = mask_viols(tiny_untented(200_000), vec![via(2, 5_000_000, 6_500_000), via(3, 5_900_000, 6_500_000)]);
        assert_eq!(v.len(), 2, "{:?}", v);
        assert!(v.iter().all(|x| x.a == "V0" && x.b == "V1"));
        assert!(mask_viols(tiny_untented(200_000), vec![via(2, 5_000_000, 6_500_000), via(3, 6_000_000, 6_500_000)]).is_empty());
        assert!(mask_viols(tiny_untented(-1), vec![via(2, 5_000_000, 6_500_000), via(3, 5_900_000, 6_500_000)]).is_empty());
        // same net: no bridge
        assert!(mask_viols(tiny_untented(200_000), vec![via(2, 5_000_000, 6_500_000), via(2, 5_900_000, 6_500_000)]).is_empty());
    }

    /// A16 B2: an untented via whose aperture reaches a foreign SMD pad (its copper and its aperture) is one
    /// solder_mask_bridge per (via, pad, mask layer), as KiCad reports it (0544: +3V3 via against U3.1, once).
    #[test]
    fn untented_via_against_pad_once() {
        // R1's pad spans y 3.7..4.3 mm (mask 4.35); via copper 4.5.. clears the pad by 0.2 mm, its aperture (r 0.55)
        // reaches 4.25 and overlaps the pad copper and the pad's aperture
        let v = mask_viols(tiny_untented(250_000), vec![via(2, 2_000_000, 4_800_000)]);
        assert_eq!(v.len(), 1, "{:?}", v);
        assert_eq!(v[0].b, "PAD0");
        assert!(mask_viols(tiny_untented(-1), vec![via(2, 2_000_000, 4_800_000)]).is_empty());
    }

    /// PCBR_S3_VIAMIN (12-07): inside a BGA region with a VIAMIN record a NEW via gets that padstack (`via_pad_r`,
    /// `add_via`, `legal_via`); a land crossing the region's edge, a via outside it, or the switch off: the VIARULE row's.
    #[test]
    fn viamin_new_vias_take_the_min_padstack() {
        let s = include_str!("../../examples/tiny/board.pcbr")
            .replace("NET 1 N1 0 -1 S", "NET 1 N1 0 -1 S\nNET 2 N2 0 -1 S")
            .replace("REGION 0 I * board", "REGION 0 I * board\nREGION 1 E * array:U9\nRPOLY 1 1 4 3000000 1000000 \
                      7000000 1000000 7000000 7000000 3000000 7000000\nVIAMIN 0 0 1 350000 150000");
        let b = Board::parse(&s).unwrap();
        let (inside, edge, outside) = (Pt::new(5_000_000, 6_000_000), Pt::new(3_100_000, 6_000_000), Pt::new(1_500_000, 6_000_000));
        let mut c = Checker::new(b);
        c.set_viamin(false);
        let r = c.via_rule(1, 0, inside).unwrap().clone();
        assert_eq!(c.via_pad_r(1, 0, inside, &r), (600_000, 300_000), "off: the row's");
        c.set_viamin(true);
        assert_eq!(c.via_pad_r(1, 0, inside, &r), (350_000, 150_000), "on, inside: VIAMIN");
        assert_eq!(c.via_pad_r(1, 0, edge, &r), (600_000, 300_000), "on, land crosses the region edge: the row's");
        assert_eq!(c.via_pad_r(1, 0, outside, &r), (600_000, 300_000), "on, outside: the row's");
        // add_via commits the min padstack inside the region
        c.add_via(0, inside, 2, "-").unwrap();
        let rr = c.to_routes("t");
        assert_eq!((rr.vias[0].dia, rr.vias[0].drill), (350_000, 150_000));
        // 0.6 mm from it: a min via of net 1 clears (0.175 + 0.175 + 0.2 = 0.55), the row's 0.6 mm via does not (0.675)
        let q = Pt::new(5_600_000, 6_000_000);
        assert!(c.legal_via(0, 0, q, 1).is_empty(), "on: legal");
        c.set_viamin(false);
        assert!(!c.legal_via(0, 0, q, 1).is_empty(), "off: the row's padstack conflicts");
    }

    /// PCBR_DRCFIX: the tiny board with nets 2 and 3, `pre` records before `NET 0`, `post` records before `OUTLINE`.
    fn tiny_fix(pre: &str, post: &str) -> Board {
        let s = include_str!("../../examples/tiny/board.pcbr")
            .replace("NET 1 N1 0 -1 S", "NET 1 N1 0 -1 S\nNET 2 N2 0 -1 S\nNET 3 N3 0 -1 S")
            .replace("NET 0 % 0 0 X", &format!("{}NET 0 % 0 0 X", pre))
            .replace("OUTLINE", &format!("{}OUTLINE", post));
        Board::parse(&s).unwrap()
    }
    fn viols_of(b: &Board, r: &Routes, on: bool, rel: &str) -> Vec<(String, String)> {
        let mut c = Checker::new(b.clone());
        c.set_drcfix(on);
        c.check_routes(r).into_iter().filter(|v| v.rel == rel).map(|v| (v.a, v.b)).collect()
    }
    fn trk(net: NetId, a: (f64, f64), b: (f64, f64)) -> crate::routes::Track {
        let p = |q: (f64, f64)| Pt::new((q.0 * 1e6) as i64, (q.1 * 1e6) as i64);
        crate::routes::Track { net, layer: 0, pid: 0, width: 200_000, flags: "-".into(), a: p(a), b: p(b) }
    }
    /// GMASK record: the rectangle (x0, y0)-(x1, y1) in mm on F.Mask, board level, item `item` (None: no field)
    fn gmask(x0: f64, y0: f64, x1: f64, y1: f64, item: Option<u32>) -> String {
        let n = |v: f64| (v * 1e6) as i64;
        format!("GMASK -1 0 P 0 4 {} {} {} {} {} {} {} {}{}\n", n(x0), n(y0), n(x1), n(y0), n(x1), n(y1), n(x0), n(y1),
                item.map_or(String::new(), |i| format!(" {}", i)))
    }

    /// DRCFIX holes_co_located: two vias of one net at one centre, and two of different nets, are each one pair (KiCad
    /// testHoleAgainstHole); a via at a round hole's centre is one too. Switch off: none.
    #[test]
    fn drcfix_holes_co_located() {
        let b = tiny_fix("", "HOLE 0 -1 0 0 0 1 250000 250000 C 8000000 6500000 400000\n");
        let mut r = Routes::new(b.hash, "test");
        r.vias = vec![via(2, 5_000_000, 6_000_000), via(2, 5_000_000, 6_000_000), via(3, 3_000_000, 6_000_000), via(2, 3_000_000, 6_000_000), via(3, 8_000_000, 6_500_000)];
        assert_eq!(viols_of(&b, &r, true, "holes_co_located"), vec![("V0".into(), "V1".into()), ("V2".into(), "V3".into()), ("V4".into(), "HOLE0".into())]);
        assert!(viols_of(&b, &r, false, "holes_co_located").is_empty());
        // the routers: a second via of the net there is illegal, and the one standing serves (S3 / S5 reuse it)
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        let _ = c.add_via(0, Pt::new(5_000_000, 6_000_000), 2, "F");
        assert!(c.legal_via(0, 0, Pt::new(5_000_000, 6_000_000), 2).iter().any(|x| matches!(x, Conflict::Routed(_, Rel::Colocated))));
        assert_eq!(c.coloc_same_net(2, 0, Pt::new(5_000_000, 6_000_000), 0, 1, None), Some(true));
        assert_eq!(c.coloc_same_net(3, 0, Pt::new(5_000_000, 6_000_000), 0, 1, None), None);
        assert_eq!(c.coloc_same_net(2, 0, Pt::new(5_000_100, 6_000_000), 0, 1, None), None);
        c.set_drcfix(false);
        assert!(!c.legal_via(0, 0, Pt::new(5_000_000, 6_000_000), 2).iter().any(|x| matches!(x, Conflict::Routed(_, Rel::Colocated))));
    }

    /// DRCFIX, the ladder's H19 row (CK1_N: S1e's fixed escape via and an S3 via of the net 117 um apart): `pcbr check`
    /// reports the pair as hole_to_hole whatever the switch (KiCad checks hole_to_hole for any nets); same_net_h2h, S3's
    /// test of a new via against the net's fixed vias, holds there, and not at the via's centre or 1 mm away.
    #[test]
    fn drcfix_same_net_hole_to_hole() {
        let b = tiny_fix("", "");
        let mut r = Routes::new(b.hash, "test");
        let mut fixed = via(2, 5_000_000, 6_000_000);
        fixed.flags = "F".into();
        r.vias = vec![fixed, via(2, 5_100_000, 6_060_000)];
        for on in [false, true] {
            assert_eq!(viols_of(&b, &r, on, "hole_to_hole"), vec![("V0".to_string(), "V1".to_string())], "drcfix {}", on);
        }
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        let id = c.add_via(0, Pt::new(5_000_000, 6_000_000), 2, "F").unwrap();
        assert!(c.same_net_h2h(2, 0, Pt::new(5_100_000, 6_060_000), &[id]));
        assert!(!c.same_net_h2h(2, 0, Pt::new(5_000_000, 6_000_000), &[id]));
        assert!(!c.same_net_h2h(2, 0, Pt::new(6_000_000, 6_000_000), &[id]));
        assert!(!c.same_net_h2h(3, 0, Pt::new(5_100_000, 6_060_000), &[id]), "another net's via is the routed query's");
        // the full legality test (S5's) agrees
        assert!(c.legal_via(0, 0, Pt::new(5_100_000, 6_060_000), 2).iter().any(|x| matches!(x, Conflict::Routed(_, Rel::HoleToHole))));
    }

    /// DRCFIX, the ladder's H12 row (/Video/V3P3's via 0.08 mm from R203's B.Cu pad under ADV7535_AREA's 0.075 mm rule,
    /// an F.Cu-only area): an area literal holds for a through via only on the layers where the area is and the via's
    /// land reaches into it, so on B.Cu the netclass clearance stands. Tiny board: clearance 0.2 mm, area rule 0.1 mm,
    /// a net-2 via 0.15 mm from a net-3 B.Cu pad (and, on its other side, a net-3 B.Cu track).
    #[test]
    fn drcfix_area_rule_per_layer() {
        let rect = |x0: i64, y0: i64, x1: i64, y1: i64| format!("1 4 {x0} {y0} {x1} {y0} {x1} {y1} {x0} {y1}");
        let pre = |layers: &str, x0: i64| {
            format!("REGION 1 I {layers} area\nRPOLY 1 {}\nCRULE 0 clearance * 100000 - - area\nCTERM 0 * R1 * *\n", rect(x0, 5_500_000, 7_000_000, 6_500_000))
        };
        // R3's pad on B.Cu only, x 4.7..5.3
        let pad = "FP 2 R3 5000000 6000000 0 B 0\nPAD 2 2 1 3 5000000 6000000 smd 1\nCU P 2 1 3 200000 250000 P 0 4 4700000 5700000 5300000 5700000 5300000 6300000 4700000 6300000\n";
        let p = Pt::new(5_750_000, 6_000_000);
        let mut r = Routes::new(0, "test");
        r.vias = vec![via(2, p.x, p.y)];
        // a B.Cu track of net 3 0.15 mm below the via (y 5.35..5.55), clear of the touching area's corner (6.05, 5.5)
        let (ta, tb) = (Pt::new(5_400_000, 5_450_000), Pt::new(5_950_000, 5_450_000));
        r.tracks = vec![crate::routes::Track { net: 3, layer: 1, pid: 0, width: 200_000, flags: "-".into(), a: ta, b: tb }];
        // (area layers, area x0, rows with DRCFIX off, rows with it on)
        let cases = [
            // F.Cu-only area the via's land reaches into by 0.15 mm (H12): off, the area's 0.1 mm on B.Cu too; on, 0.2
            ("0", 5_900_000, 0, 2),
            // an area on both layers: 0.1 mm on B.Cu either way
            ("*", 5_900_000, 0, 0),
            // an area on both layers the land only touches (x 6.05): KiCad's deflated area misses it
            ("*", 6_050_000, 0, 2),
        ];
        for (layers, x0, n_off, n_on) in cases {
            let b = tiny_fix(&pre(layers, x0), pad);
            r.source = b.hash;
            let off = viols_of(&b, &r, false, "clearance");
            let on = viols_of(&b, &r, true, "clearance");
            assert_eq!(off.len(), n_off, "area {} x0 {}: off {:?}", layers, x0, off);
            assert_eq!(on.len(), n_on, "area {} x0 {}: on {:?}", layers, x0, on);
            if n_on == 2 {
                assert!(on.iter().all(|(a, _)| a == "V0" || a == "T0"), "{:?}", on);
                assert!(on.iter().any(|(a, bb)| (a == "V0" && bb == "PAD2") || (a == "PAD2" && bb == "V0")), "{:?}", on);
            }
            // the routers' legality (S3's legal_via, S5's legal_segment) resolves the same way
            for on_ in [false, true] {
                let mut c = Checker::new(b.clone());
                c.set_drcfix(on_);
                let lv = c.legal_via(0, 0, p, 2);
                let want = (if on_ { n_on } else { n_off }) > 0;
                assert_eq!(lv.iter().any(|x| matches!(x, Conflict::Static(_, Rel::Clearance))), want, "legal_via area {} x0 {} on {}: {:?}", layers, x0, on_, lv);
                let _ = c.add_via(0, p, 2, "-");
                let ls = c.legal_segment(0, 1, ta, tb, 3);
                assert_eq!(ls.iter().any(|x| matches!(x, Conflict::Routed(_, Rel::Clearance))), want, "legal_segment area {} x0 {} on {}: {:?}", layers, x0, on_, ls);
            }
        }
        // without the area rule nothing changes with the switch, and a board without area literals keeps no per-layer masks
        let b = tiny_fix("", pad);
        r.source = b.hash;
        assert_eq!(viols_of(&b, &r, false, "clearance"), viols_of(&b, &r, true, "clearance"));
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        assert!(!c.lyr());
    }

    /// DRCFIX: stacked µvias of one net on spans sharing one copper layer are no co-located pair; a through via with a
    /// µvia (two layers shared) is, and the µvia does not serve a move between layers it lacks.
    #[test]
    fn drcfix_stacked_microvias_legal() {
        let s = include_str!("../../examples/tiny/board.pcbr")
            .replace(
                "LAYER 0 0 F.Cu signal S\nLAYER 1 2 B.Cu signal S\nSPAN 0 0 1 through",
                "LAYER 0 0 F.Cu signal S\nLAYER 1 4 In1.Cu signal S\nLAYER 2 6 In2.Cu signal S\nLAYER 3 2 B.Cu signal S\nSPAN 0 0 3 through\nSPAN 1 0 1 micro\nSPAN 2 1 2 buried",
            )
            .replace("VIARULE 0 0 0 600000 300000 200000 250000 250000 300000", "VIARULE 0 0 0 600000 300000 200000 250000 250000 300000\nVIARULE 0 1 0 300000 150000 200000 250000 250000 300000\nVIARULE 0 2 0 300000 150000 200000 250000 250000 300000");
        let b = Board::parse(&s).unwrap();
        let v = |span: u32, dia: i64, drill: i64| Via { net: 1, span, p: Pt::new(5_000_000, 6_000_000), dia, drill, flags: "-".into() };
        let mut r = Routes::new(b.hash, "test");
        r.vias = vec![v(1, 300_000, 150_000), v(2, 300_000, 150_000)];
        assert!(viols_of(&b, &r, true, "holes_co_located").is_empty());
        r.vias = vec![v(0, 600_000, 300_000), v(2, 300_000, 150_000)];
        assert_eq!(viols_of(&b, &r, true, "holes_co_located").len(), 1);
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        let _ = c.add_via(1, Pt::new(5_000_000, 6_000_000), 1, "F");
        assert_eq!(c.coloc_same_net(1, 1, Pt::new(5_000_000, 6_000_000), 0, 1, None), Some(true));
        // a through via there shares layers 0-1 with the µvia, which joins only 0 and 1
        assert_eq!(c.coloc_same_net(1, 0, Pt::new(5_000_000, 6_000_000), 0, 3, None), Some(false));
        // a buried 1-2 via stacked on it shares one layer: legal
        assert_eq!(c.coloc_same_net(1, 2, Pt::new(5_000_000, 6_000_000), 1, 2, None), None);
    }

    /// DRCFIX too_many_vias: per (via_count rule, net), the vias over the rule's max (KiCad checkViaCounts); the
    /// highest k matching rule decides a via's rule; a rule whose term does not hold for vias (!Kvia) is skipped.
    #[test]
    fn drcfix_too_many_vias() {
        let land = Shape::Circle { c: Pt::new(5_000_000, 6_000_000), r: 300_000 };
        let mut r = Routes::new(0, "test");
        r.vias = vec![via(2, 3_000_000, 6_000_000), via(3, 4_500_000, 6_000_000), via(2, 6_000_000, 6_000_000), via(2, 7_500_000, 6_000_000)];
        // rule 1 (max 5) is the later one: nothing over
        let b = tiny_fix("CRULE 0 via_count * - - 1 vc1\nCTERM 0 0 * * *\nCRULE 1 via_count * - - 5 vc5\nCTERM 1 0 * * *\n", "");
        assert_eq!(b.via_count_rule(0, b.spans[0].layers(), 0, &land), Some(1));
        r.source = b.hash;
        assert!(viols_of(&b, &r, true, "too_many_vias").is_empty());
        // rule 1 for non-vias only: rule 0 (max 1) holds, net 2's second via is the first over
        let b0 = tiny_fix("CRULE 0 via_count * - - 1 vc1\nCTERM 0 0 * * *\nCRULE 1 via_count * - - 5 vc5\nCTERM 1 0 !Kvia * *\n", "");
        assert_eq!(b0.via_count_rule(0, b0.spans[0].layers(), 0, &land), Some(0));
        r.source = b0.hash;
        assert_eq!(viols_of(&b0, &r, true, "too_many_vias"), vec![("V2".into(), "NET2".into())]);
        assert!(viols_of(&b0, &r, false, "too_many_vias").is_empty());
        // max 0 (H37's FE_100Z_Diff_Vias): every net with a via
        let bz = tiny_fix("CRULE 0 via_count * 0 0 0 vc0\nCTERM 0 0 * * *\n", "");
        r.source = bz.hash;
        assert_eq!(viols_of(&bz, &r, true, "too_many_vias"), vec![("V0".into(), "NET2".into()), ("V1".into(), "NET3".into())]);
    }

    /// DRCFIX graphic mask apertures per KiCad item: two glyphs of one item reached by two nets are one bridge (the
    /// second net's), which the per-record model of 11-14 misses; two items are none; one copper item crossing both
    /// glyphs of an item is one bridge; the routers' legality keeps routed copper off an unclaimed item.
    #[test]
    fn drcfix_gmask_items_first_come() {
        let mut r = Routes::new(0, "test");
        r.tracks = vec![trk(2, (3.25, 5.5), (3.25, 7.0)), trk(3, (6.75, 5.5), (6.75, 7.0))];
        for (items, on, want) in [((Some(0), Some(0)), true, 1), ((Some(0), Some(0)), false, 0), ((Some(0), Some(1)), true, 0), ((None, None), true, 1)] {
            let b = tiny_fix("", &(gmask(3.0, 6.0, 3.5, 6.5, items.0) + &gmask(6.5, 6.0, 7.0, 6.5, items.1)));
            r.source = b.hash;
            let v = viols_of(&b, &r, on, "solder_mask_bridge");
            assert_eq!(v.len(), want, "items {:?} on {}: {:?}", items, on, v);
            if want == 1 {
                assert_eq!(v[0].0, "T1");
            }
        }
        let b = tiny_fix("", &(gmask(3.0, 6.0, 3.5, 6.5, Some(0)) + &gmask(6.5, 6.0, 7.0, 6.5, Some(0))));
        r.source = b.hash;
        r.tracks.push(trk(3, (2.8, 6.25), (7.2, 6.25)));
        let v = viols_of(&b, &r, true, "solder_mask_bridge");
        assert_eq!(v.iter().filter(|x| x.0 == "T2").count(), 1, "{:?}", v);
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        let crossing = |c: &Checker| c.legal_segment(0, 0, Pt::new(3_250_000, 5_500_000), Pt::new(3_250_000, 7_000_000), 2).iter().any(|x| matches!(x, Conflict::Static(_, Rel::Mask)));
        assert!(crossing(&c));
        c.set_drcfix(false);
        assert!(!crossing(&c));
    }

    /// DRCFIX: an item whose static copper is of two nets bridges any routed copper reaching it (KiCad visits tracks
    /// first, so the pads of the other net become the bridge); an item of one net's pad exempts only that net, on
    /// every record of the item. Switch off (per record): the pad's net owns the record over it, the far record is
    /// first-come.
    #[test]
    fn drcfix_gmask_items_claimed_and_contested() {
        // claimed: item 7 = a record over pad 0 (net 1) and a far one
        let post = gmask(1.4, 3.6, 2.6, 4.4, Some(7)) + &gmask(4.5, 6.0, 5.5, 6.5, Some(7));
        let b = tiny_fix("", &post);
        let mut r = Routes::new(b.hash, "test");
        r.tracks = vec![trk(2, (5.0, 5.5), (5.0, 7.0))];
        let mut c = Checker::new(b.clone());
        c.set_drcfix(true);
        let all = c.check_routes(&r);
        assert_eq!(viols_of(&b, &r, true, "solder_mask_bridge").len(), 1, "{:?} items {:?} group {:?} first {}", all, b.gm_items, b.gm_group, b.gm_first);
        assert!(viols_of(&b, &r, false, "solder_mask_bridge").is_empty());
        r.tracks = vec![trk(1, (5.0, 5.5), (5.0, 7.0))];
        assert!(viols_of(&b, &r, true, "solder_mask_bridge").is_empty());
        // contested: pad 1 on net 2, item 5 over both pads; net 1's track from pad 0 reaches its record
        let s = include_str!("../../examples/tiny/board.pcbr")
            .replace("NET 1 N1 0 -1 S", "NET 1 N1 0 -1 S\nNET 2 N2 0 -1 S")
            .replace("PAD 1 1 1 1 ", "PAD 1 1 1 2 ")
            .replace("CU P 1 0 1 ", "CU P 1 0 2 ")
            .replace("OUTLINE", &(gmask(1.4, 3.6, 2.6, 4.4, Some(5)) + &gmask(7.4, 3.6, 8.6, 4.4, Some(5)) + "OUTLINE"));
        let b = Board::parse(&s).unwrap();
        assert!(b.gm_items[0].contested(), "{:?}", b.gm_items);
        let mut r = Routes::new(b.hash, "test");
        r.tracks = vec![trk(1, (2.0, 4.0), (2.0, 6.0))];
        assert_eq!(viols_of(&b, &r, true, "solder_mask_bridge").len(), 1);
        assert!(viols_of(&b, &r, false, "solder_mask_bridge").is_empty());
    }

    /// Layer rule P3 (LAYERS_MERGED.md §3 P3 "Done", SIGNOFF_LB.md D1): four tracks, one on a kept plane, one on a
    /// reserve plane inside a logged opening, one of a banned class on its banned routing layer, one on an empty
    /// plane, give exactly two violations (closed_plane, class_ban); a zone net's track on its own plane gives none.
    /// Without the merged records: none. The routes file's LOPEN record round-trips.
    #[test]
    fn layer_rule_relations() {
        let tiny = include_str!("../../examples/tiny/board.pcbr");
        let base = tiny
            .replace(
                "LAYER 0 0 F.Cu signal S\nLAYER 1 2 B.Cu signal S\nSPAN 0 0 1 through",
                "LAYER 0 0 F.Cu signal S\nLAYER 1 4 In1.Cu power P\nLAYER 2 6 In2.Cu power P\nLAYER 3 8 In3.Cu power P\nLAYER 4 10 In4.Cu signal S\nLAYER 5 2 B.Cu signal S\nSPAN 0 0 5 through",
            )
            .replace("CLASS 0 Default", "CLASS 0 Default\nCLASS 1 FAST")
            .replace("PROFILE 0 0 200000 200000", "PROFILE 0 0 200000 200000\nPROFILE 1 1 200000 200000")
            .replace("TRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1", "TRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1\nTRACKRULE 1 * 0 200000 200000 200000 250000 300000 0 -1")
            .replace("NET 1 N1 0 -1 S", "NET 1 N1 0 -1 S\nNET 2 A 0 -1 S\nNET 3 B 1 -1 S\nCRULE 0 disallow 4 - - - ban track\nCTERM 0 1 * * *")
            .replace("OUTLINE", "ZONE 0 1 1 0 200000 200000 solid 300000 250000 2\nZPOLY 0 1 4 0 0 10000000 0 10000000 8000000 0 8000000\nOUTLINE");
        let recs = "LBOARD 0 2\nLCLASS 0 S outer - 0 0 0 0 - - -\nLCLASS 1 K 3 K1 950000 950000 1 1 - - CGS\nLCLASS 2 R1 3 - 900000 900000 1 1 - - CGS\nLCLASS 3 E 2 - 0 0 0 0 - power_empty -\nLCLASS 4 S 2 - 0 0 0 0 - - -\nLCLASS 5 S outer - 0 0 0 0 - - -\nLBAN 0 4 1\nEND";
        let merged = Board::parse(&base.replace("END", recs)).unwrap();
        let plain = Board::parse(&base).unwrap();
        let tr = |net: NetId, layer: LayerId, pid: i32| crate::routes::Track { net, layer, pid, width: 200_000, flags: "-".into(), a: Pt::new(3_000_000, 2_000_000), b: Pt::new(6_000_000, 2_000_000) };
        let mut r = Routes::new(merged.hash, "test");
        // the four of P3's "Done", then N1's track on In1, where N1 has a zone: not a signal track there
        let mut t4 = tr(1, 1, 0);
        (t4.a, t4.b) = (Pt::new(3_000_000, 6_000_000), Pt::new(6_000_000, 6_000_000));
        r.tracks = vec![tr(2, 1, 0), tr(2, 2, 0), tr(3, 4, 1), tr(2, 3, 0), t4];
        r.lopen = vec![(2, Some(BBox { x0: 2_500_000, y0: 1_500_000, x1: 6_500_000, y1: 2_500_000 }))];
        let r = Routes::parse(&r.to_text()).unwrap();
        assert_eq!(r.lopen.len(), 1);
        let v = Checker::new(merged.clone()).check_routes(&r);
        let mut rels: Vec<(String, String)> = v.iter().map(|x| (x.rel.to_string(), x.a.to_string())).collect();
        rels.sort();
        assert_eq!(rels, vec![("class_ban".to_string(), "T2".to_string()), ("closed_plane".to_string(), "T0".to_string())], "{:?}", v);
        // the same reserve-plane track outside the opening is closed too
        let mut r2 = r.clone();
        r2.lopen.clear();
        assert_eq!(Checker::new(merged).check_routes(&r2).iter().filter(|x| x.rel == "closed_plane").count(), 2);
        // interim roles (no records): nothing
        let mut r3 = r.clone();
        r3.source = plain.hash;
        assert!(Checker::new(plain).check_routes(&r3).is_empty());
    }

    /// in_opening (12-06): an octilinear segment the union of a layer's regions covers is inside, though its ends lie in
    /// two regions; a gap, another layer, a point in no region, or a non-octilinear segment across regions is not; a
    /// whole-layer record always is.
    #[test]
    fn in_opening_union() {
        let tiny = include_str!("../../examples/tiny/board.pcbr");
        let mut c = Checker::new(Board::parse(tiny).unwrap());
        let bx = |x0: i64, y0: i64, x1: i64, y1: i64| Some(BBox { x0, y0, x1, y1 });
        c.add_openings(&[(1, bx(0, 0, 5_000, 5_000)), (1, bx(5_000, 0, 9_000, 5_000)), (1, bx(4_000, 4_000, 12_000, 9_000))]);
        let p = |x: i64, y: i64| Pt::new(x, y);
        assert!(c.in_opening(1, p(1_000, 1_000), p(4_000, 4_000)));
        assert!(c.in_opening(1, p(1_000, 1_000), p(8_000, 1_000)));
        assert!(c.in_opening(1, p(8_000, 1_000), p(1_000, 1_000)));
        assert!(c.in_opening(1, p(1_000, 1_000), p(8_000, 8_000)));
        assert!(c.in_opening(1, p(8_000, 8_000), p(1_000, 1_000)));
        assert!(!c.in_opening(1, p(1_000, 1_000), p(10_000, 1_000)));
        assert!(!c.in_opening(2, p(1_000, 1_000), p(2_000, 1_000)));
        assert!(!c.in_opening(1, p(1_000, 1_000), p(8_000, 3_000)));
        assert!(!c.in_opening(1, p(20_000, 1_000), p(20_000, 1_000)));
        assert!(c.in_opening(1, p(3_000, 3_000), p(3_000, 3_000)));
        c.add_openings(&[(2, None)]);
        assert!(c.in_opening(2, p(-5, 0), p(99_999, 7)));
    }

    /// PCBR_FILL_HOLEKO (design\H_FILL_CALIBRATION.md §3.1, H15's padstack): a 400/200 um via of another net (clearance
    /// and hole clearance 127 um, RULE hole_clearance 250 um) in a zone of clearance 127 um on B.Cu. Its land knockout
    /// reaches 200 + 127 = 327 um, its hole's 100 + 250 = 350 um: the fill model cuts 327 um off (as at 467263b), 350 um
    /// with 1, 356 um with 2. The same via without a land on B.Cu is cut by its hole, 350 um, with 0 and 1. The tiny
    /// board's own 600/300 um via (clearance 200, hole clearance 250 um): land 500 um > hole 400 um, the same cut with 0
    /// and 1. A track: the same with 0 and 1, 6 um more with 2.
    #[test]
    fn holeko_fill_cut_and_knockout() {
        let fill = "ZONE 0 1 1 0 127000 127000 solid 300000 250000 2\nZPOLY 0 1 4 0 0 10000000 0 10000000 8000000 0 8000000\n\
                    FILL 0 1 1 4 500000 500000 9500000 500000 9500000 7500000 500000 7500000\nOUTLINE";
        let tiny = include_str!("../../examples/tiny/board.pcbr").replace("NET 1 N1 0 -1 S", "NET 1 N1 0 -1 S\nNET 2 N2 0 -1 S").replace("OUTLINE", fill);
        let small = tiny.replace("VIARULE 0 0 0 600000 300000 200000 250000 250000 300000", "VIARULE 0 0 0 400000 200000 127000 127000 250000 300000");
        let (y, lb) = (4_000_000, layer_bit(1));
        // (board text, padstack, cut of the landed via per value 0 / 1 / 2, cut of the unflashed via per value)
        for (txt, (dia, drill), land, hole) in [
            (&small, (400_000, 200_000), [327_000, 350_000, 356_000], [350_000, 350_000, 356_000]),
            (&tiny, (600_000, 300_000), [500_000, 500_000, 506_000], [400_000, 400_000, 406_000]),
        ] {
            let b = Board::parse(txt).unwrap();
            let mut r = Routes::new(b.hash, "test");
            let v = |x: i64| Via { net: 2, span: 0, p: Pt::new(x, y), dia, drill, flags: "-".into() };
            r.vias = vec![v(3_000_000), v(7_000_000)];
            r.tracks = vec![crate::routes::Track { net: 2, layer: 1, pid: 0, width: 200_000, flags: "-".into(), a: Pt::new(5_000_000, 1_000_000), b: Pt::new(5_000_000, 2_000_000) }];
            // the second via: copper on F.Cu only (VFLASH), no land on the zone's layer
            r.vflash = vec![(1, layer_bit(0))];
            let z = b.zones[0].clone();
            let mut c = Checker::new(b);
            let (it, iv) = c.load_routes(&r);
            for hk in 0..3u8 {
                c.set_holeko(hk);
                let k = hk as usize;
                for (i, x, cut) in [(0usize, 3_000_000, land[k]), (1, 7_000_000, hole[k])] {
                    assert!(c.knocked_out(&z, 1, Pt::new(x + cut - 1_000, y)), "hk {} via {} dia {} just inside {}", hk, i, dia, cut);
                    assert!(!c.knocked_out(&z, 1, Pt::new(x + cut + 1_000, y)), "hk {} via {} dia {} just outside {}", hk, i, dia, cut);
                    let id = iv[i];
                    let (s, cl, g) = c.fill_cut(id, c.routed.get(id).unwrap(), lb, z.clr, hk).unwrap();
                    let rad = match s {
                        Shape::Circle { r, .. } => r,
                        _ => panic!("{:?}", s),
                    };
                    assert_eq!(rad + cl, cut, "hk {} via {} dia {}", hk, i, dia);
                    assert_eq!(g, hk >= 1 && i == 0 && dia == 400_000, "hk {} via {} dia {}", hk, i, dia);
                }
                let (_, cl, g) = c.fill_cut(it[0], c.routed.get(it[0]).unwrap(), lb, z.clr, hk).unwrap();
                assert_eq!((cl, g), (if hk == 2 { 206_000 } else { 200_000 }, false));
            }
        }
    }
}