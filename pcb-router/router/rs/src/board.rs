//! Board model, rule tables and the `board.pcbr` reader (FORMAT.md §1). Owner: B.
use crate::geom::dist::{core_cmp, enclosed_in, Core};
use crate::geom::poly::{is_convex_ccw, make_ccw};
use crate::geom::{BBox, PolyH, Pt, Shape, COORD_LIMIT};
use std::collections::HashMap;

pub type LayerId = u8;
/// Bit l set = copper layer l.
pub type LayerSet = u64;
pub type NetId = u32;
pub type ClassId = u32;
pub type ProfId = u32;
pub type SpanId = u32;
pub type RegionId = u32;
pub type PadId = u32;
/// `StaticKind::Mask { pad }` of a graphic mask aperture (GMASK), which belongs to no pad
pub const GMASK_PAD: PadId = PadId::MAX;
pub type FpId = u32;
pub type StaticId = u32;

pub const FORMAT_MAJOR: i64 = 1;

#[inline]
pub fn layer_bit(l: LayerId) -> LayerSet {
    1u64 << l
}

/// Same net = equal net ids, net 0 included (KiCad skips clearance between two no-net items;
/// measured on PCBWorld 0032, FORMAT.md Change 2026-11-14).
#[inline]
pub fn same_net(a: NetId, b: NetId) -> bool {
    a == b
}

/// Which relations are errors in the board's DRC severities (RULE sev_<type>: 2 error, 1 warning, 0 ignore).
#[derive(Clone, Debug)]
pub struct Sev {
    pub clearance: bool,
    pub hole_clearance: bool,
    pub hole_to_hole: bool,
    pub edge: bool,
    pub mask: bool,
    pub width: bool,
    pub via_dia: bool,
    pub drill: bool,
    pub annular: bool,
    pub keepout: bool,
    /// starved_thermal (relation 8)
    pub thermal: bool,
}

impl Default for Sev {
    fn default() -> Self {
        Sev { clearance: true, hole_clearance: true, hole_to_hole: true, edge: true, mask: true, width: true, via_dia: true, drill: true, annular: true, keepout: true, thermal: true }
    }
}

#[derive(Clone, Debug, Default)]
pub struct Rules {
    pub min_clearance: i64,
    pub min_track_width: i64,
    pub min_via_diameter: i64,
    pub min_through_drill: i64,
    pub min_uvia_diameter: i64,
    pub min_uvia_drill: i64,
    pub min_annular: i64,
    pub copper_edge_clearance: i64,
    pub hole_clearance: i64,
    pub hole_to_hole: i64,
    pub mask_to_copper: i64,
    pub via_mask_margin: i64,
    /// vias have mask apertures: the board has `RULE via_mask_margin` >= 0 (A16 B2; a board without the line is tented)
    pub vias_untented: bool,
    /// KiCad's solder mask minimum web (`RULE mask_min_web`): two apertures of different nets closer than this bridge
    pub mask_min_web: i64,
    pub eps: i64,
    /// KiCad's own DRC epsilon (used for human copper, flag H)
    pub kicad_eps: i64,
    pub human_vias: i64,
    pub human_wl: i64,
    /// relation severities from RULE sev_* (default: all errors)
    pub sev: Sev,
    /// every RULE line, including keys not listed above
    pub all: Vec<(String, i64)>,
}

impl Rules {
    /// RULE `key` is an error (absent: yes).
    pub fn sev_of(&self, key: &str) -> bool {
        self.all.iter().rev().find(|(k, _)| k == key).map(|(_, v)| *v >= 2).unwrap_or(true)
    }
    fn resolve_sev(&mut self) {
        self.sev = Sev {
            clearance: self.sev_of("sev_clearance"),
            hole_clearance: self.sev_of("sev_hole_clearance"),
            hole_to_hole: self.sev_of("sev_hole_to_hole"),
            edge: self.sev_of("sev_copper_edge_clearance"),
            mask: self.sev_of("sev_solder_mask_bridge"),
            width: self.sev_of("sev_track_width"),
            via_dia: self.sev_of("sev_via_diameter"),
            drill: self.sev_of("sev_drill_out_of_range"),
            annular: self.sev_of("sev_annular_width"),
            keepout: self.sev_of("sev_items_not_allowed"),
            thermal: self.sev_of("sev_starved_thermal"),
        };
    }
}

#[derive(Clone, Debug)]
pub struct Layer {
    pub kicad_id: i32,
    pub name: String,
    pub ltype: String,
    /// 'S' signal, 'P' plane, 'N' never route
    pub role: char,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SpanKind {
    Through,
    Blind,
    Buried,
    Micro,
}

impl SpanKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            SpanKind::Through => "through",
            SpanKind::Blind => "blind",
            SpanKind::Buried => "buried",
            SpanKind::Micro => "micro",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Span {
    pub top: LayerId,
    pub bot: LayerId,
    pub kind: SpanKind,
}

impl Span {
    pub fn layers(&self) -> LayerSet {
        let mut m = 0;
        for l in self.top..=self.bot {
            m |= layer_bit(l);
        }
        m
    }
}

#[derive(Clone, Debug)]
pub struct Class {
    pub name: String,
    /// clearance of the KiCad net class (CLASS appended field, FORMAT.md Change 2026-11-14b); RULE min_clearance if absent
    pub nc_clr: i64,
}

/// Constraint types of custom DRU rules the checker resolves (FORMAT.md Change 2026-11-14b).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CType {
    Clearance = 0,
    HoleClearance = 1,
    EdgeClearance = 2,
    HoleToHole = 3,
    TrackWidth = 4,
    ViaDiameter = 5,
    HoleSize = 6,
    Annular = 7,
    /// carried for length.rs / S1, ignored by the checker
    Other = 8,
}
pub const N_CTYPE: usize = 8;

impl CType {
    pub fn parse(s: &str) -> CType {
        match s {
            "clearance" => CType::Clearance,
            "hole_clearance" => CType::HoleClearance,
            "edge_clearance" => CType::EdgeClearance,
            "hole_to_hole" => CType::HoleToHole,
            "track_width" => CType::TrackWidth,
            "via_diameter" => CType::ViaDiameter,
            "hole_size" => CType::HoleSize,
            "annular_width" => CType::Annular,
            _ => CType::Other,
        }
    }
}

/// Item kinds for `K<kind>` literals (bit set; a pad carries PAD plus its attribute bit).
pub const KIND_TRACK: u32 = 1;
pub const KIND_VIA: u32 = 2;
pub const KIND_PAD: u32 = 4;
pub const KIND_ZONE: u32 = 8;
pub const KIND_SMD: u32 = 16;
pub const KIND_PTH: u32 = 32;
pub const KIND_NPTH: u32 = 64;
pub const KIND_GRAPHIC: u32 = 128;
pub const KIND_EDGE: u32 = 256;

#[derive(Clone, Debug)]
pub enum Lit {
    /// item touches region (negated if .1)
    Region(RegionId, bool),
    /// item kind bit (negated if .1)
    Kind(u32, bool),
}

/// One side of a condition term: class set (None = any item, also items without a class) and literals.
#[derive(Clone, Debug)]
pub struct CPart {
    pub cls: Option<Vec<ClassId>>,
    pub lits: Vec<Lit>,
}

impl CPart {
    fn any() -> CPart {
        CPart { cls: None, lits: Vec::new() }
    }
    pub fn is_any(&self) -> bool {
        self.cls.is_none() && self.lits.is_empty()
    }
}

#[derive(Clone, Debug)]
pub struct CTerm {
    pub rule: usize,
    pub a: CPart,
    pub b: CPart,
    /// bit in the item term masks (checker types only)
    pub bit: Option<u8>,
}

/// One (rule, constraint) of the board's .kicad_dru (`CRULE`), k = file order.
#[derive(Clone, Debug)]
pub struct CRule {
    pub typ: CType,
    pub tname: String,
    pub layers: LayerSet,
    pub min: Option<i64>,
    pub opt: Option<i64>,
    pub max: Option<i64>,
    pub name: String,
    /// the constraint's arguments after the name (FORMAT.md item 19a, decoded), e.g. `within_diff_pairs`
    pub args: Vec<String>,
    pub terms: Vec<usize>,
    /// union of the term bits of this rule
    pub tmask: u128,
    /// term bits whose B part is `* *` (usable for single-item constraints)
    pub tmask_single: u128,
}

/// One condition term of a length-type DRU rule (`LRULE`, FORMAT.md Change 2026-11-14d item 20).
/// An item matches rule `k` iff its net is in `nets`, its layer in `layers` and, with `from_to`,
/// it lies on a KiCad from-to path between pads matching the two patterns.
#[derive(Clone, Debug)]
pub struct LRule {
    pub k: usize,
    pub typ: String,
    pub layers: LayerSet,
    pub min: Option<i64>,
    pub max: Option<i64>,
    pub opt: Option<i64>,
    pub name: String,
    pub from_to: Option<(String, String)>,
    /// sorted net ids
    pub nets: Vec<NetId>,
}

/// One KiCad thermal spoke (FORMAT.md Change 2026-11-14e item 22): centre `c` (pad shape position), crossing `m`
/// of the spoke axis with the pad outline grown by gap/2 (where KiCad's DRC counts spokes), test point `t` (end of
/// the spoke box); `avail` = the bare fill (no tracks, no vias) holds the spoke. `mutual` (derived at load): another
/// spoke of the same zone and layer holds `t` and this spoke holds its test point, so ZONE_FILLER adds both whatever
/// the fill around `t` (two thermal pads facing each other, e.g. diagonal BGA neighbours).
#[derive(Clone, Debug)]
pub struct Spoke {
    pub c: Pt,
    pub m: Pt,
    pub t: Pt,
    pub avail: bool,
    pub mutual: bool,
}

/// KiCad's spoke polygon (c + side, c - side, t - side, t, t + side) holds p (half width hw); edges count as inside.
pub fn spoke_holds(c: Pt, t: Pt, hw: i64, p: Pt) -> bool {
    let (dx, dy) = ((t.x - c.x) as f64, (t.y - c.y) as f64);
    let l2 = dx * dx + dy * dy;
    if l2 <= 0.0 {
        return false;
    }
    let u = ((p.x - c.x) as f64 * dx + (p.y - c.y) as f64 * dy) / l2;
    let v = ((p.x - c.x) as f64 * dy - (p.y - c.y) as f64 * dx).abs() / l2.sqrt();
    u >= -1e-9 && u <= 1.0 + 1e-9 && v <= hw as f64 + 1.0
}

/// Thermal relief of pad `pid` to zone `zone` on `layer` (`THERMAL`).
#[derive(Clone, Debug)]
pub struct Thermal {
    pub pid: PadId,
    pub zone: u32,
    pub layer: LayerId,
    pub gap: i64,
    pub spoke_w: i64,
    pub min_spokes: u32,
    pub spokes: Vec<Spoke>,
}

/// Term masks of one item: bit t of `.0` = the A part of term t holds for the item, `.1` = its B part holds.
pub type TMask = (u128, u128);

/// Track profile = (rule class, width, own copper clearance). FORMAT.md §1.4.
#[derive(Clone, Debug)]
pub struct Profile {
    pub cls: ClassId,
    pub width: i64,
    pub clr: i64,
}

#[derive(Clone, Debug)]
pub struct TrackRule {
    pub cls: ClassId,
    pub layers: LayerSet,
    pub region: RegionId,
    pub w_min: i64,
    pub w_max: i64,
    pub clr: i64,
    pub hclr: i64,
    pub eclr: i64,
    pub pid_opt: i32,
    pub pid_neck: i32,
    /// KiCad DRC width window (appended fields, FORMAT.md Change 2026-11-14); used for human copper (flag H)
    pub dw_min: i64,
    pub dw_max: i64,
}

#[derive(Clone, Debug)]
pub struct ViaRule {
    pub cls: ClassId,
    pub span: SpanId,
    pub region: RegionId,
    pub dia: i64,
    pub drill: i64,
    pub clr: i64,
    pub hclr: i64,
    pub h2h: i64,
    pub eclr: i64,
}

/// FORMAT.md Change 2026-11-15a item 36 (S0's PCBR_BGA_MINVIA=1): inside BGA package region `region`, class `cls`'s
/// escape vias on span `span` may use the padstack `dia` / `drill` instead of the class's VIARULE padstack.
#[derive(Clone, Debug)]
pub struct ViaMin {
    pub cls: ClassId,
    pub span: SpanId,
    pub region: RegionId,
    pub dia: i64,
    pub drill: i64,
}

/// FORMAT.md Change 2026-11-22 (rung H VIPNOFIT, S0's PCBR_VIP=nofit): footprint `fp` is on the router's no-fit
/// list (VIP_NOFIT_RULE_20261120.md sections 1-5); a via of class `cls` on span `span` (the through span) centred on a
/// same-net pad of `fp` (within VIPIN_CENTRE_NM) with exactly this padstack may stand in that pad.
#[derive(Clone, Debug)]
pub struct VipIn {
    pub fp: FpId,
    pub cls: ClassId,
    pub span: SpanId,
    pub dia: i64,
    pub drill: i64,
}

/// VIPIN's centring window (nm): the via centre within 2 um of the centre of the pad's copper (`write_plan`'s snap)
pub const VIPIN_CENTRE_NM: i64 = 2_000;

#[derive(Clone, Debug)]
pub struct PairClr {
    pub a: ClassId,
    pub b: ClassId,
    pub layers: LayerSet,
    pub clr: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RegionMode {
    Intersects,
    Enclosed,
}

#[derive(Clone, Debug)]
pub struct Region {
    pub mode: RegionMode,
    pub layers: LayerSet,
    pub name: String,
    pub polys: Vec<PolyH>,
    pub bboxes: Vec<BBox>,
    /// Per poly, the cell grid of region_matches' exact fast path (None under 24 vertices, or all None when
    /// PCBR_RGRID=0).
    pub grids: Vec<Option<RGrid>>,
}

#[derive(Clone, Debug)]
pub struct Net {
    pub name: String,
    pub cls: ClassId,
    /// max via objects, -1 unlimited, 0 forbidden
    pub vcap: i32,
    /// 'S' signal, 'Z' zone net, 'X' no-net
    pub kind: char,
}

#[derive(Clone, Debug)]
pub struct Footprint {
    pub reference: String,
    pub pos: Pt,
    pub rot_mdeg: i64,
    pub side: char,
    pub vip: bool,
    /// net-tie footprint (FP appended field, FORMAT.md Change 2026-11-14b item 14): its copper graphics need no
    /// copper clearance to items of its pads' nets (hole clearance still applies)
    pub nettie: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PadAttr {
    Smd,
    Pth,
    Npth,
    Conn,
}

#[derive(Clone, Debug)]
pub struct Pad {
    pub fp: FpId,
    pub num: String,
    pub net: NetId,
    pub pos: Pt,
    pub attr: PadAttr,
    pub layers: LayerSet,
    /// static ids of this pad's copper (all layers)
    pub cu: Vec<StaticId>,
    /// KiCad pad-to-die length, nm (`DIE` record, FORMAT.md item 28; 0 when absent). KiCad 9 adds it to every
    /// matched length the pad counts in.
    pub die: i64,
}

impl Pad {
    /// Copper layers on which KiCad's connectivity joins items to this pad: every layer of a plated through-hole
    /// pad; an SMD, connector or NPTH pad only on the first copper layer of its set (KiCad `CN_LIST::Add` gives such
    /// a pad one layer, `CuStack().front()`). Its copper stays on every layer of `layers` for clearance. PW-679 0551
    /// J10.2 / J10.3 (smd, "*.Cu"): S3's B.Cu tracks end inside them, and KiCad leaves them unconnected.
    pub fn conn_layers(&self) -> LayerSet {
        match self.attr {
            PadAttr::Pth => self.layers,
            _ => self.layers & self.layers.wrapping_neg(),
        }
    }
}

#[derive(Clone, Debug)]
pub struct Hole {
    pub pad: i32,
    pub net: NetId,
    pub plated: bool,
    pub ltop: LayerId,
    pub lbot: LayerId,
    pub hclr: i64,
    pub h2h: i64,
    pub shape: Shape,
}

#[derive(Clone, Debug)]
pub struct Keepout {
    pub no_tracks: bool,
    pub no_vias: bool,
    pub flags: String,
    pub layers: LayerSet,
    pub poly: PolyH,
}

/// `s` (box `sb`) shares a point with the polygon `poly` (holes cut out): a core point of `s` inside it, a vertex of
/// it inside `s`, or an edge of it touching `s`; edges outside `sb` are skipped (fills have many).
fn shape_touches_poly(s: &Shape, sb: &BBox, poly: &crate::geom::poly::PolyH) -> bool {
    if poly.rings.is_empty() || !poly.bbox().overlaps(sb) {
        return false;
    }
    if s.core_points().iter().any(|&p| poly.contains(p)) {
        return true;
    }
    for ring in &poly.rings {
        let n = ring.len();
        for i in 0..n {
            let (a, b) = (ring[i], ring[(i + 1) % n]);
            let eb = BBox::of_seg(a, b);
            if !eb.overlaps(sb) {
                continue;
            }
            if crate::geom::shapes_touch(s, &Shape::Capsule { a, b, r: 0 }) {
                return true;
            }
        }
        // the fill piece lies inside the shape
        if let Some(&v) = ring.first() {
            if sb.overlaps(&BBox::of_pt(v)) && crate::geom::shapes_touch(s, &Shape::Circle { c: v, r: 0 }) {
                return true;
            }
        }
    }
    false
}

/// PCBR_DRCFIX: one KiCad item on F.Mask / B.Mask drawn as graphic apertures (`Board::gm_items`).
#[derive(Clone, Debug, Default)]
pub struct GmItem {
    /// outer copper layer it faces
    pub layer: LayerId,
    /// its GMASK records (static ids, ascending)
    pub recs: Vec<StaticId>,
    /// union of the records' boxes
    pub bbox: BBox,
    /// distinct nets of the static copper (pads, graphics; no zone, no free pad) within mask_to_copper of any record,
    /// ascending; 0 = netless copper
    pub nets: Vec<NetId>,
}

impl GmItem {
    /// Netless static copper or static copper of two nets: KiCad's first-come owner leaves every other item that
    /// reaches the aperture a bridge, so any routed copper that reaches it is one.
    pub fn contested(&self) -> bool {
        self.nets.len() >= 2 || self.nets.first() == Some(&0)
    }
    /// The one net of its static copper (0 = none).
    pub fn claim(&self) -> NetId {
        if self.nets.len() == 1 {
            self.nets[0]
        } else {
            0
        }
    }
}

#[derive(Clone, Debug)]
pub struct Zone {
    pub net: NetId,
    pub layers: LayerSet,
    pub prio: i64,
    pub clr: i64,
    pub min_width: i64,
    pub connect: String,
    pub th_gap: i64,
    pub th_spoke: i64,
    pub min_spokes: i64,
    pub outline: Vec<PolyH>,
    pub fills: Vec<(LayerId, PolyH)>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CuOwner {
    Pad(PadId),
    /// copper graphic/text; footprint id or -1
    Graphic(i32),
    /// zone fill copper as saved (calibration boards only, FORMAT.md Change 2026-11-14b item 11)
    Zone(u32),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StaticKind {
    Copper { owner: CuOwner, clr: i64, hclr: i64 },
    Hole { hid: u32, hclr: i64, h2h: i64 },
    Mask { pad: PadId },
    Edge { eid: u32 },
    Keepout { kid: u32, no_tracks: bool, no_vias: bool },
}

/// One static obstacle primitive, indexed by layer in index::StaticIndex.
#[derive(Clone, Debug)]
pub struct StaticItem {
    pub kind: StaticKind,
    pub net: NetId,
    pub cls: ClassId,
    pub layers: LayerSet,
    pub shape: Shape,
}

/// `PAIRGEO <dpid> <layer> <wP> <wN> <gap>` (FORMAT item 29): diff pair `dp`'s human track widths (as drawn) and
/// raw coupled gap on `layer`; -1 = none (no track of that net there, or no coupled piece)
#[derive(Clone, Copy, Debug)]
pub struct PairGeo {
    pub dp: usize,
    pub layer: LayerId,
    pub wp: i64,
    pub wn: i64,
    pub gap: i64,
}

/// Merged copper-layer role class of one layer (LCLASS, FORMAT.md Change 2026-11-14i; LAYERS_MERGED.md 1.4).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LayerClass {
    /// routing layer
    S,
    /// kept plane: never opened
    K,
    /// reserve plane on rung 1, 2, 3
    R1,
    R2,
    R3,
    /// empty plane (typed power, no zone): behaves as a zone-less role-P layer does today
    E,
}

impl LayerClass {
    pub fn parse(s: &str) -> Option<LayerClass> {
        Some(match s {
            "S" => LayerClass::S,
            "K" => LayerClass::K,
            "R1" => LayerClass::R1,
            "R2" => LayerClass::R2,
            "R3" => LayerClass::R3,
            "E" => LayerClass::E,
            _ => return None,
        })
    }
}

/// One LCLASS record: the merged rule's facts of a copper layer (shares in parts per million of the board area).
#[derive(Clone, Debug)]
pub struct LayerRole {
    pub class: LayerClass,
    /// step that decided the role: outer, 1a, 1b, 2, 3, 4, human
    pub step: String,
    /// keep tests met (K1..K5)
    pub keep: Vec<String>,
    pub cov_ppm: i64,
    pub gshare_ppm: i64,
    pub nzones: u32,
    pub nnets2: u32,
    /// adjacent planes with copper: (layer, dielectric thickness nm or -1, ground plane)
    pub adj: Vec<(LayerId, i64, bool)>,
    pub flags: Vec<String>,
    /// C: c(l) >= 0.75, G: the ground net holds the largest share, S: its share >= 0.85, H: home copper of another net
    pub marks: String,
}

/// One LBAN record: rule classes that may not have copper on `layers` (CRULE `crule`, a `disallow track` row).
#[derive(Clone, Debug)]
pub struct ClassBan {
    pub crule: usize,
    pub layers: LayerSet,
    pub classes: Vec<ClassId>,
}

#[derive(Clone, Debug, Default)]
pub struct Board {
    pub name: String,
    pub source: String,
    /// FNV-1a 64 of the file bytes (routes SOURCE field)
    pub hash: u64,
    pub rules: Rules,
    pub layers: Vec<Layer>,
    pub spans: Vec<Span>,
    pub classes: Vec<Class>,
    pub profiles: Vec<Profile>,
    pub track_rules: Vec<TrackRule>,
    pub via_rules: Vec<ViaRule>,
    /// VIAMIN records (none unless S0 ran with PCBR_BGA_MINVIA=1); only PE1's escape vias read them (`via_min`)
    pub via_mins: Vec<ViaMin>,
    /// VIPIN records (none unless S0 ran with PCBR_VIP=nofit and the board has a listed package); only the via-in-pad
    /// test (`check.rs`, `vip_grant`) and the realiser's VIAIN vias read them
    pub vip_ins: Vec<VipIn>,
    pub pair_clr: Vec<PairClr>,
    pub regions: Vec<Region>,
    pub nets: Vec<Net>,
    pub fps: Vec<Footprint>,
    pub pads: Vec<Pad>,
    pub holes: Vec<Hole>,
    pub outline: Vec<PolyH>,
    pub edges: Vec<Shape>,
    pub keepouts: Vec<Keepout>,
    pub zones: Vec<Zone>,
    pub diff_pairs: Vec<(NetId, NetId)>,
    /// the human's pair geometry (PAIRGEO, FORMAT item 29, ARCH A15), file order
    pub pair_geo: Vec<PairGeo>,
    /// length-type DRU rule terms (LRULE), file order
    pub lrules: Vec<LRule>,
    /// thermal reliefs (THERMAL), relation 8
    pub thermals: Vec<Thermal>,
    /// KiCad free pads (FREEPAD, sorted): the first net whose copper touches one owns it (`is_free_pad`)
    pub free_pads: Vec<PadId>,
    /// graphic mask apertures (GMASK): (footprint id or -1, static id of the aperture); the aperture's static net is
    /// the net of the static copper it exposes (0 = none: the first routed net to reach it claims it)
    pub gmasks: Vec<(i32, StaticId)>,
    /// static ids (ascending) of the graphic apertures that expose netless static copper: they belong to no net, so
    /// copper of any net that reaches one is a mask bridge
    pub gmask_netless: Vec<StaticId>,
    /// PCBR_DRCFIX (check.rs): the mask items KiCad's solder-mask test owns as one aperture each (a text's glyphs, a
    /// polygon's outlines: several GMASK records). Records are grouped by their item field (FORMAT.md Change
    /// 2026-11-21), else by owner footprint and layer. `gm_group[i]` = the item of the i-th GMASK record, whose static
    /// id is `gm_first + i`. Built for every board; only DRCFIX reads them.
    pub gm_items: Vec<GmItem>,
    pub gm_group: Vec<u32>,
    pub gm_first: StaticId,
    /// all static obstacle primitives (pad copper, graphics, holes, mask apertures, edges, keepouts)
    pub statics: Vec<StaticItem>,
    /// pads of each net
    pub net_pads: Vec<Vec<PadId>>,
    /// nets of each footprint's pads (sorted; used for net-tie footprints)
    pub fp_nets: Vec<Vec<NetId>>,
    /// track rule indices per class, via rule indices per class
    pub track_rules_of: Vec<Vec<usize>>,
    pub via_rules_of: Vec<Vec<usize>>,
    /// custom DRU rules (CRULE, file order) and their condition terms (CTERM)
    pub crules: Vec<CRule>,
    pub cterms: Vec<CTerm>,
    /// number of term bits in use (0 = no checker-type custom rule: pair model of §1.4)
    pub nbits: u32,
    /// per checker type, per layer (index nl = "any layer", for via constraints): rule indices, highest k first
    pub cr_by: Vec<Vec<Vec<usize>>>,
    /// per checker type, per layer: union of the term bits of those rules
    pub cr_any: Vec<Vec<u128>>,
    /// term masks of every static item (index = StaticId)
    pub smask: Vec<TMask>,
    /// largest clearance value in the file (query inflation)
    pub max_clr: i64,
    /// extent of outline, pads and edges
    pub extent: BBox,
    pub unknown_records: usize,
    /// merged copper-layer roles (FORMAT.md Change 2026-11-14i; PCBR_ROLES=merged on a board with an inner copper
    /// layer): one LCLASS per layer, or empty (interim roles). No stage reads them yet.
    pub layer_roles: Vec<LayerRole>,
    /// LBOARD: the ground net (0 = none) and the reserve's opening order
    pub roles_g: NetId,
    pub reserve_order: Vec<LayerId>,
    /// LSHARE: (layer, net, share ppm, home copper)
    pub layer_shares: Vec<(LayerId, NetId, i64, bool)>,
    /// LBAN
    pub class_bans: Vec<ClassBan>,
    /// PROTECT: nets that are never necked (sorted)
    pub protected_nets: Vec<NetId>,
}

pub fn fnv1a64(bytes: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in bytes {
        h ^= *b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

/// Percent-decoding of FORMAT.md §0 strings.
pub fn decode_str(tok: &str) -> String {
    if tok == "%" {
        return String::new();
    }
    let b = tok.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            let h = std::str::from_utf8(&b[i + 1..i + 3]).ok().and_then(|s| u8::from_str_radix(s, 16).ok());
            if let Some(v) = h {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Percent-encoding of FORMAT.md §0 strings.
pub fn encode_str(s: &str) -> String {
    if s.is_empty() {
        return "%".to_string();
    }
    let mut o = String::with_capacity(s.len());
    for &c in s.as_bytes() {
        if (0x21..=0x7E).contains(&c) && c != b'%' {
            o.push(c as char);
        } else {
            o.push_str(&format!("%{:02X}", c));
        }
    }
    o
}

struct Cur<'a> {
    toks: Vec<&'a str>,
    i: usize,
    line: usize,
}

impl<'a> Cur<'a> {
    fn err<T>(&self, msg: &str) -> Result<T, String> {
        Err(format!("line {}: {}: {}", self.line, msg, self.toks.join(" ").chars().take(160).collect::<String>()))
    }
    fn tok(&mut self) -> Result<&'a str, String> {
        if self.i >= self.toks.len() {
            return self.err("missing field");
        }
        let t = self.toks[self.i];
        self.i += 1;
        Ok(t)
    }
    fn int(&mut self) -> Result<i64, String> {
        let t = self.tok()?;
        match t.parse::<i64>() {
            Ok(v) => Ok(v),
            Err(_) => self.err(&format!("bad integer '{}'", t)),
        }
    }
    fn coord(&mut self) -> Result<i64, String> {
        let v = self.int()?;
        if v.abs() > COORD_LIMIT {
            return self.err("coordinate beyond 2^30 nm");
        }
        Ok(v)
    }
    fn pt(&mut self) -> Result<Pt, String> {
        let x = self.coord()?;
        let y = self.coord()?;
        Ok(Pt::new(x, y))
    }
    fn s(&mut self) -> Result<String, String> {
        Ok(decode_str(self.tok()?))
    }
    fn id(&mut self, expect: usize) -> Result<usize, String> {
        let v = self.int()?;
        if v != expect as i64 {
            return self.err(&format!("id {} out of order, expected {}", v, expect));
        }
        Ok(expect)
    }
    fn refid(&mut self, n: usize, what: &str) -> Result<usize, String> {
        let v = self.int()?;
        if v < 0 || v as usize >= n {
            return self.err(&format!("undefined {} id {}", what, v));
        }
        Ok(v as usize)
    }
    fn opt_int(&mut self) -> Result<Option<i64>, String> {
        if self.i >= self.toks.len() {
            return Ok(None);
        }
        Ok(Some(self.int()?))
    }
    /// integer or `-` (absent)
    fn int_or_dash(&mut self) -> Result<Option<i64>, String> {
        if self.i < self.toks.len() && self.toks[self.i] == "-" {
            self.i += 1;
            return Ok(None);
        }
        Ok(Some(self.int()?))
    }
    /// id >= 0 whose range is checked at END (forward references allowed)
    fn later_id(&mut self, what: &str) -> Result<usize, String> {
        let v = self.int()?;
        if v < 0 {
            return self.err(&format!("negative {} id", what));
        }
        Ok(v as usize)
    }
    /// condition part `<cls> <lits>` of a CTERM (FORMAT.md Change 2026-11-14b item 10)
    fn cpart(&mut self) -> Result<CPart, String> {
        let ct = self.tok()?;
        let cls = if ct == "*" {
            None
        } else {
            let mut v = Vec::new();
            for p in ct.split(',') {
                match p.parse::<u32>() {
                    Ok(c) => v.push(c),
                    Err(_) => return self.err(&format!("bad class list '{}'", ct)),
                }
            }
            v.sort_unstable();
            v.dedup();
            Some(v)
        };
        let lt = self.tok()?;
        let mut lits = Vec::new();
        if lt != "*" {
            for p in lt.split(',') {
                let (neg, body) = match p.strip_prefix('!') {
                    Some(r) => (true, r),
                    None => (false, p),
                };
                if let Some(r) = body.strip_prefix('R') {
                    match r.parse::<u32>() {
                        Ok(rid) => lits.push(Lit::Region(rid, neg)),
                        Err(_) => return self.err(&format!("bad region literal '{}'", p)),
                    }
                } else if let Some(k) = body.strip_prefix('K') {
                    let bit = match k {
                        "track" => KIND_TRACK,
                        "via" => KIND_VIA,
                        "pad" => KIND_PAD,
                        "zone" => KIND_ZONE,
                        "smd" => KIND_SMD,
                        "pth" => KIND_PTH,
                        "npth" => KIND_NPTH,
                        _ => return self.err(&format!("unknown kind literal '{}'", p)),
                    };
                    lits.push(Lit::Kind(bit, neg));
                } else {
                    return self.err(&format!("unknown literal '{}'", p));
                }
            }
        }
        Ok(CPart { cls, lits })
    }
    fn layerset(&mut self, nl: usize) -> Result<LayerSet, String> {
        let t = self.tok()?;
        if t == "-" {
            return Ok(0);
        }
        if t == "*" {
            return Ok(if nl >= 64 { u64::MAX } else { (1u64 << nl) - 1 });
        }
        let mut m = 0u64;
        for p in t.split(',') {
            match p.parse::<usize>() {
                Ok(l) if l < nl => m |= 1u64 << l,
                _ => return self.err(&format!("bad layer set '{}'", t)),
            }
        }
        Ok(m)
    }
    fn layer(&mut self, nl: usize) -> Result<LayerId, String> {
        Ok(self.refid(nl, "layer")? as LayerId)
    }
    fn poly(&mut self) -> Result<PolyH, String> {
        let nr = self.int()?;
        if nr < 1 {
            return self.err("polygon without rings");
        }
        let mut rings = Vec::with_capacity(nr as usize);
        for _ in 0..nr {
            let n = self.int()?;
            if n < 3 {
                return self.err("ring with < 3 vertices");
            }
            let mut r = Vec::with_capacity(n as usize);
            for _ in 0..n {
                r.push(self.pt()?);
            }
            rings.push(r);
        }
        let mut p = PolyH::new(rings);
        p.normalize();
        Ok(p)
    }
    fn shape(&mut self) -> Result<Shape, String> {
        let k = self.tok()?;
        match k {
            "C" => {
                let c = self.pt()?;
                let r = self.int()?;
                Ok(Shape::Circle { c, r })
            }
            "K" => {
                let a = self.pt()?;
                let b = self.pt()?;
                let r = self.int()?;
                Ok(Shape::Capsule { a, b, r })
            }
            "P" => {
                let r = self.int()?;
                let n = self.int()?;
                if n < 3 {
                    return self.err("P with < 3 vertices");
                }
                let mut pts = Vec::with_capacity(n as usize);
                for _ in 0..n {
                    pts.push(self.pt()?);
                }
                make_ccw(&mut pts);
                if is_convex_ccw(&pts) {
                    Ok(Shape::Poly { pts, r })
                } else {
                    // not convex: keep it exact as a general polygon
                    Ok(Shape::General { poly: PolyH::new(vec![pts]), r })
                }
            }
            "G" => {
                let r = self.int()?;
                let poly = self.poly()?;
                Ok(Shape::General { poly, r })
            }
            _ => self.err(&format!("unknown shape '{}'", k)),
        }
    }
}

impl Board {
    pub fn read(path: &str) -> Result<Board, String> {
        let bytes = std::fs::read(path).map_err(|e| format!("{}: {}", path, e))?;
        let text = String::from_utf8(bytes.clone()).map_err(|_| format!("{}: not ASCII/UTF-8", path))?;
        let mut b = Board::parse(&text)?;
        b.hash = fnv1a64(&bytes);
        Ok(b)
    }

    pub fn parse(text: &str) -> Result<Board, String> {
        let mut b = Board::default();
        let mut seen_header = false;
        let mut seen_end = false;
        let mut cu_lines: Vec<(CuOwner, LayerId, NetId, i64, i64, Shape)> = Vec::new();
        let mut masks: Vec<(PadId, LayerId, Shape)> = Vec::new();
        let mut gmasks: Vec<(i32, LayerId, Shape)> = Vec::new();
        // GMASK item fields (FORMAT.md Change 2026-11-21; -1 when absent)
        let mut gm_items: Vec<i64> = Vec::new();
        for (ln, raw) in text.lines().enumerate() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            if seen_end {
                return Err(format!("line {}: content after END", ln + 1));
            }
            let toks: Vec<&str> = line.split_ascii_whitespace().collect();
            let mut c = Cur { toks, i: 1, line: ln + 1 };
            let kw = c.toks[0];
            if !seen_header {
                if kw != "PCBR" {
                    return Err("not a board.pcbr file (first record must be PCBR)".into());
                }
                let v = c.int()?;
                if v != FORMAT_MAJOR {
                    return Err(format!("unsupported board.pcbr major version {}", v));
                }
                seen_header = true;
                continue;
            }
            let nl = b.layers.len();
            match kw {
                "BOARD" => b.name = c.s()?,
                "SOURCE" => b.source = c.s()?,
                "RULE" => {
                    let k = c.s()?;
                    let v = c.int()?;
                    let r = &mut b.rules;
                    match k.as_str() {
                        "min_clearance" => r.min_clearance = v,
                        "min_track_width" => r.min_track_width = v,
                        "min_via_diameter" => r.min_via_diameter = v,
                        "min_through_drill" => r.min_through_drill = v,
                        "min_uvia_diameter" => r.min_uvia_diameter = v,
                        "min_uvia_drill" => r.min_uvia_drill = v,
                        "min_annular" => r.min_annular = v,
                        "copper_edge_clearance" => r.copper_edge_clearance = v,
                        "hole_clearance" => r.hole_clearance = v,
                        "hole_to_hole" => r.hole_to_hole = v,
                        "mask_to_copper" => r.mask_to_copper = v,
                        "via_mask_margin" => {
                            r.via_mask_margin = v;
                            r.vias_untented = v >= 0;
                        }
                        "mask_min_web" => r.mask_min_web = v,
                        "eps" => r.eps = v,
                        "kicad_eps" => r.kicad_eps = v,
                        "human_vias" => r.human_vias = v,
                        "human_wl" => r.human_wl = v,
                        _ => {}
                    }
                    r.all.push((k, v));
                }
                "LAYER" => {
                    c.id(nl)?;
                    if nl >= 64 {
                        return c.err("more than 64 copper layers");
                    }
                    let kicad_id = c.int()? as i32;
                    let name = c.s()?;
                    let ltype = c.s()?;
                    let role = c.tok()?.chars().next().unwrap_or('S');
                    b.layers.push(Layer { kicad_id, name, ltype, role });
                }
                "SPAN" => {
                    c.id(b.spans.len())?;
                    let top = c.layer(nl)?;
                    let bot = c.layer(nl)?;
                    if top >= bot {
                        return c.err("span top must be < bot");
                    }
                    let kind = match c.tok()? {
                        "through" => SpanKind::Through,
                        "blind" => SpanKind::Blind,
                        "buried" => SpanKind::Buried,
                        "micro" => SpanKind::Micro,
                        _ => return c.err("bad span kind"),
                    };
                    if b.spans.is_empty() && (top != 0 || bot as usize != nl - 1) {
                        return c.err("SPAN 0 must be the through span");
                    }
                    b.spans.push(Span { top, bot, kind });
                }
                "CLASS" => {
                    c.id(b.classes.len())?;
                    let name = c.s()?;
                    let nc_clr = c.opt_int()?.unwrap_or(-1);
                    b.classes.push(Class { name, nc_clr });
                }
                "CRULE" => {
                    c.id(b.crules.len())?;
                    let tname = c.tok()?.to_string();
                    let layers = c.layerset(nl)?;
                    let min = c.int_or_dash()?;
                    let opt = c.int_or_dash()?;
                    let max = c.int_or_dash()?;
                    let name = c.s()?;
                    let mut args = Vec::new();
                    while c.i < c.toks.len() {
                        args.push(c.s()?);
                    }
                    b.crules.push(CRule { typ: CType::parse(&tname), tname, layers, min, opt, max, name, args, terms: Vec::new(), tmask: 0, tmask_single: 0 });
                }
                "CTERM" => {
                    let k = c.refid(b.crules.len(), "crule")?;
                    let a = c.cpart()?;
                    let bp = c.cpart()?;
                    b.crules[k].terms.push(b.cterms.len());
                    b.cterms.push(CTerm { rule: k, a, b: bp, bit: None });
                }
                "PROFILE" => {
                    c.id(b.profiles.len())?;
                    let cls = c.refid(b.classes.len(), "class")? as ClassId;
                    let width = c.int()?;
                    let clr = c.int()?;
                    b.profiles.push(Profile { cls, width, clr });
                }
                "TRACKRULE" => {
                    let cls = c.refid(b.classes.len(), "class")? as ClassId;
                    let layers = c.layerset(nl)?;
                    let region = c.later_id("region")? as RegionId;
                    let w_min = c.int()?;
                    let w_max = c.int()?;
                    let clr = c.int()?;
                    let hclr = c.int()?;
                    let eclr = c.int()?;
                    let pid_opt = c.int()? as i32;
                    let pid_neck = c.int()? as i32;
                    if pid_opt >= b.profiles.len() as i32 || pid_neck >= b.profiles.len() as i32 {
                        return c.err("undefined profile");
                    }
                    let dw_min = c.opt_int()?.unwrap_or(b.rules.min_track_width);
                    let dw_max = c.opt_int()?.unwrap_or(i64::MAX);
                    b.track_rules.push(TrackRule { cls, layers, region, w_min, w_max, clr, hclr, eclr, pid_opt, pid_neck, dw_min, dw_max });
                }
                "VIARULE" => {
                    let cls = c.refid(b.classes.len(), "class")? as ClassId;
                    let span = c.refid(b.spans.len(), "span")? as SpanId;
                    let region = c.later_id("region")? as RegionId;
                    let dia = c.int()?;
                    let drill = c.int()?;
                    let clr = c.int()?;
                    let hclr = c.int()?;
                    let h2h = c.int()?;
                    let eclr = c.int()?;
                    b.via_rules.push(ViaRule { cls, span, region, dia, drill, clr, hclr, h2h, eclr });
                }
                "VIAMIN" => {
                    let cls = c.refid(b.classes.len(), "class")? as ClassId;
                    let span = c.refid(b.spans.len(), "span")? as SpanId;
                    let region = c.later_id("region")? as RegionId;
                    let dia = c.int()?;
                    let drill = c.int()?;
                    b.via_mins.push(ViaMin { cls, span, region, dia, drill });
                }
                "VIPIN" => {
                    let fp = c.later_id("footprint")? as FpId;
                    let cls = c.refid(b.classes.len(), "class")? as ClassId;
                    let span = c.refid(b.spans.len(), "span")? as SpanId;
                    let dia = c.int()?;
                    let drill = c.int()?;
                    b.vip_ins.push(VipIn { fp, cls, span, dia, drill });
                }
                "PAIRCLR" => {
                    let a = c.refid(b.classes.len(), "class")? as ClassId;
                    let bb = c.refid(b.classes.len(), "class")? as ClassId;
                    let layers = c.layerset(nl)?;
                    let clr = c.int()?;
                    b.pair_clr.push(PairClr { a, b: bb, layers, clr });
                }
                "REGION" => {
                    c.id(b.regions.len())?;
                    let mode = match c.tok()? {
                        "I" => RegionMode::Intersects,
                        "E" => RegionMode::Enclosed,
                        _ => return c.err("region mode must be I or E"),
                    };
                    let layers = c.layerset(nl)?;
                    let name = c.s()?;
                    b.regions.push(Region { mode, layers, name, polys: Vec::new(), bboxes: Vec::new(), grids: Vec::new() });
                }
                "RPOLY" => {
                    let rid = c.refid(b.regions.len(), "region")?;
                    let p = c.poly()?;
                    b.regions[rid].bboxes.push(p.bbox());
                    b.regions[rid].polys.push(p);
                }
                "NET" => {
                    c.id(b.nets.len())?;
                    let name = c.s()?;
                    let cls = c.refid(b.classes.len(), "class")? as ClassId;
                    let vcap = c.int()? as i32;
                    let kind = c.tok()?.chars().next().unwrap_or('S');
                    b.nets.push(Net { name, cls, vcap, kind });
                }
                "FP" => {
                    c.id(b.fps.len())?;
                    let reference = c.s()?;
                    let pos = c.pt()?;
                    let rot_mdeg = c.int()?;
                    let side = c.tok()?.chars().next().unwrap_or('F');
                    let vip = c.int()? != 0;
                    let nettie = c.opt_int()?.unwrap_or(0) != 0;
                    b.fps.push(Footprint { reference, pos, rot_mdeg, side, vip, nettie });
                }
                "PAD" => {
                    c.id(b.pads.len())?;
                    let fp = c.refid(b.fps.len(), "footprint")? as FpId;
                    let num = c.s()?;
                    let net = c.refid(b.nets.len(), "net")? as NetId;
                    let pos = c.pt()?;
                    let attr = match c.tok()? {
                        "smd" => PadAttr::Smd,
                        "pth" => PadAttr::Pth,
                        "npth" => PadAttr::Npth,
                        "conn" => PadAttr::Conn,
                        _ => return c.err("bad pad attr"),
                    };
                    let layers = c.layerset(nl)?;
                    b.pads.push(Pad { fp, num, net, pos, attr, layers, cu: Vec::new(), die: 0 });
                }
                "DIE" => {
                    let pid = c.refid(b.pads.len(), "pad")?;
                    b.pads[pid].die = c.int()?;
                }
                "CU" => {
                    let owner = match c.tok()? {
                        "P" => CuOwner::Pad(c.refid(b.pads.len(), "pad")? as PadId),
                        "G" => CuOwner::Graphic(c.int()? as i32),
                        "Z" => CuOwner::Zone(c.refid(b.zones.len(), "zone")? as u32),
                        _ => return c.err("CU owner must be P, G or Z"),
                    };
                    let layer = c.layer(nl)?;
                    let net = c.refid(b.nets.len(), "net")? as NetId;
                    let clr = c.int()?;
                    let hclr = c.int()?;
                    let shape = c.shape()?;
                    cu_lines.push((owner, layer, net, clr, hclr, shape));
                }
                "MASK" => {
                    let pid = c.refid(b.pads.len(), "pad")? as PadId;
                    let layer = c.layer(nl)?;
                    let shape = c.shape()?;
                    masks.push((pid, layer, shape));
                }
                "FREEPAD" => {
                    let pid = c.refid(b.pads.len(), "pad")? as PadId;
                    b.free_pads.push(pid);
                }
                "GMASK" => {
                    let fid = c.int()? as i32;
                    let layer = c.layer(nl)?;
                    let shape = c.shape()?;
                    gmasks.push((fid, layer, shape));
                    // appended item field (a trailing token that is no integer is ignored, as any trailing token)
                    gm_items.push(c.toks.get(c.i).and_then(|t| t.parse::<i64>().ok()).unwrap_or(-1));
                }
                "HOLE" => {
                    c.id(b.holes.len())?;
                    let pad = c.int()? as i32;
                    let net = c.refid(b.nets.len(), "net")? as NetId;
                    let plated = c.int()? != 0;
                    let ltop = c.layer(nl)?;
                    let lbot = c.layer(nl)?;
                    let hclr = c.int()?;
                    let h2h = c.int()?;
                    let shape = c.shape()?;
                    b.holes.push(Hole { pad, net, plated, ltop, lbot, hclr, h2h, shape });
                }
                "OUTLINE" => {
                    let p = c.poly()?;
                    b.outline.push(p);
                }
                "EDGE" => {
                    c.id(b.edges.len())?;
                    let s = c.shape()?;
                    b.edges.push(s);
                }
                "KEEPOUT" => {
                    c.id(b.keepouts.len())?;
                    let flags = c.tok()?.to_string();
                    let layers = c.layerset(nl)?;
                    let poly = c.poly()?;
                    b.keepouts.push(Keepout {
                        no_tracks: flags.contains('T'),
                        no_vias: flags.contains('V'),
                        flags,
                        layers,
                        poly,
                    });
                }
                "ZONE" => {
                    c.id(b.zones.len())?;
                    let net = c.refid(b.nets.len(), "net")? as NetId;
                    let layers = c.layerset(nl)?;
                    let prio = c.int()?;
                    let clr = c.int()?;
                    let min_width = c.int()?;
                    let connect = c.tok()?.to_string();
                    let th_gap = c.int()?;
                    let th_spoke = c.int()?;
                    let min_spokes = c.int()?;
                    b.zones.push(Zone { net, layers, prio, clr, min_width, connect, th_gap, th_spoke, min_spokes, outline: Vec::new(), fills: Vec::new() });
                }
                "ZPOLY" => {
                    let z = c.refid(b.zones.len(), "zone")?;
                    let p = c.poly()?;
                    b.zones[z].outline.push(p);
                }
                "FILL" => {
                    let z = c.refid(b.zones.len(), "zone")?;
                    let l = c.layer(nl)?;
                    let p = c.poly()?;
                    b.zones[z].fills.push((l, p));
                }
                "DIFFPAIR" => {
                    c.id(b.diff_pairs.len())?;
                    let p = c.refid(b.nets.len(), "net")? as NetId;
                    let n = c.refid(b.nets.len(), "net")? as NetId;
                    b.diff_pairs.push((p, n));
                }
                "PAIRGEO" => {
                    let dp = c.refid(b.diff_pairs.len(), "diff pair")?;
                    let layer = c.layer(nl)?;
                    let (wp, wn, gap) = (c.int()?, c.int()?, c.int()?);
                    b.pair_geo.push(PairGeo { dp, layer, wp, wn, gap });
                }
                "LRULE" => {
                    let k = c.int()? as usize;
                    let typ = c.tok()?.to_string();
                    let layers = c.layerset(nl)?;
                    let min = c.int_or_dash()?;
                    let max = c.int_or_dash()?;
                    let opt = c.int_or_dash()?;
                    let name = c.s()?;
                    let f = c.tok()?;
                    let from = if f == "-" { None } else { Some(decode_str(f)) };
                    let t = c.tok()?;
                    let to = if t == "-" { None } else { Some(decode_str(t)) };
                    let from_to = match (from, to) {
                        (Some(a), Some(z)) => Some((a, z)),
                        (None, None) => None,
                        _ => return c.err("LRULE needs both from and to, or neither"),
                    };
                    let n = c.int()?;
                    let mut nets = Vec::with_capacity(n.max(0) as usize);
                    for _ in 0..n {
                        nets.push(c.refid(b.nets.len(), "net")? as NetId);
                    }
                    nets.sort_unstable();
                    b.lrules.push(LRule { k, typ, layers, min, max, opt, name, from_to, nets });
                }
                "THERMAL" => {
                    let pid = c.refid(b.pads.len(), "pad")? as PadId;
                    let zone = c.refid(b.zones.len(), "zone")? as u32;
                    let layer = c.layer(nl)?;
                    let gap = c.int()?;
                    let spoke_w = c.int()?;
                    let min_spokes = c.int()? as u32;
                    let n = c.int()?;
                    let mut spokes = Vec::with_capacity(n.max(0) as usize);
                    for _ in 0..n {
                        let cc = c.pt()?;
                        let m = c.pt()?;
                        let t = c.pt()?;
                        let avail = c.int()? != 0;
                        spokes.push(Spoke { c: cc, m, t, avail, mutual: false });
                    }
                    b.thermals.push(Thermal { pid, zone, layer, gap, spoke_w, min_spokes, spokes });
                }
                // FORMAT.md Change 2026-11-14i: merged copper-layer roles
                "LBOARD" => {
                    b.roles_g = c.refid(b.nets.len(), "net")? as NetId;
                    let t = c.tok()?;
                    b.reserve_order.clear();
                    if t != "-" {
                        for p in t.split(',') {
                            match p.parse::<usize>() {
                                Ok(l) if l < nl => b.reserve_order.push(l as LayerId),
                                _ => return c.err(&format!("bad layer list '{}'", t)),
                            }
                        }
                    }
                }
                "LCLASS" => {
                    c.id(b.layer_roles.len())?;
                    if b.layer_roles.len() >= nl {
                        return c.err("more LCLASS records than copper layers");
                    }
                    let ct = c.tok()?;
                    let class = match LayerClass::parse(ct) {
                        Some(x) => x,
                        None => return c.err(&format!("bad layer class '{}'", ct)),
                    };
                    let step = c.tok()?.to_string();
                    let kt = c.tok()?;
                    let keep: Vec<String> = if kt == "-" { Vec::new() } else { kt.split(',').map(|s| s.to_string()).collect() };
                    let cov_ppm = c.int()?;
                    let gshare_ppm = c.int()?;
                    let nzones = c.int()? as u32;
                    let nnets2 = c.int()? as u32;
                    let at = c.tok()?;
                    let mut adj = Vec::new();
                    if at != "-" {
                        for p in at.split(',') {
                            let v: Vec<&str> = p.split(':').collect();
                            let parsed = if v.len() == 3 {
                                match (v[0].parse::<usize>(), v[1].parse::<i64>(), v[2].parse::<u8>()) {
                                    (Ok(l), Ok(t), Ok(g)) if l < nl && g <= 1 => Some((l as LayerId, t, g == 1)),
                                    _ => None,
                                }
                            } else {
                                None
                            };
                            match parsed {
                                Some(x) => adj.push(x),
                                None => return c.err(&format!("bad adjacency '{}'", p)),
                            }
                        }
                    }
                    let ft = c.tok()?;
                    let flags: Vec<String> = if ft == "-" { Vec::new() } else { ft.split(',').map(|s| s.to_string()).collect() };
                    let mt = c.tok()?;
                    let marks = if mt == "-" { String::new() } else { mt.to_string() };
                    b.layer_roles.push(LayerRole { class, step, keep, cov_ppm, gshare_ppm, nzones, nnets2, adj, flags, marks });
                }
                "LSHARE" => {
                    let layer = c.layer(nl)?;
                    let net = c.refid(b.nets.len(), "net")? as NetId;
                    let ppm = c.int()?;
                    let home = c.int()? != 0;
                    b.layer_shares.push((layer, net, ppm, home));
                }
                "LBAN" => {
                    let crule = c.refid(b.crules.len(), "crule")?;
                    let layers = c.layerset(nl)?;
                    let t = c.tok()?;
                    let mut classes = Vec::new();
                    if t != "-" {
                        for p in t.split(',') {
                            match p.parse::<usize>() {
                                Ok(k) if k < b.classes.len() => classes.push(k as ClassId),
                                _ => return c.err(&format!("bad class list '{}'", t)),
                            }
                        }
                    }
                    b.class_bans.push(ClassBan { crule, layers, classes });
                }
                "PROTECT" => {
                    let n = c.int()?;
                    b.protected_nets.clear();
                    for _ in 0..n {
                        b.protected_nets.push(c.refid(b.nets.len(), "net")? as NetId);
                    }
                    b.protected_nets.sort_unstable();
                }
                "END" => seen_end = true,
                _ => b.unknown_records += 1,
            }
        }
        if !seen_end {
            return Err("truncated board.pcbr (no END)".into());
        }
        if b.layers.is_empty() || b.spans.is_empty() || b.classes.is_empty() || b.nets.is_empty() {
            return Err("board.pcbr needs LAYER, SPAN 0, CLASS 0 and NET 0".into());
        }
        if b.regions.is_empty() {
            b.regions.push(Region { mode: RegionMode::Intersects, layers: u64::MAX, name: "board".into(), polys: vec![], bboxes: vec![], grids: vec![] });
        }
        if !b.layer_roles.is_empty() && b.layer_roles.len() != b.layers.len() {
            return Err(format!("{} LCLASS records for {} copper layers", b.layer_roles.len(), b.layers.len()));
        }
        b.free_pads.sort_unstable();
        b.free_pads.dedup();
        if std::env::var("PCBR_RGRID").map(|s| s.trim() != "0").unwrap_or(true) {
            for r in b.regions.iter_mut() {
                r.grids = r.polys.iter().zip(&r.bboxes).map(|(p, pb)| RGrid::build(p, pb)).collect();
            }
        }
        b.finish(cu_lines, masks, gmasks, gm_items)?;
        b.mark_mutual_spokes();
        Ok(b)
    }

    /// ZONE_FILLER's second spoke test: a spoke whose test point lies in another spoke of the zone and layer that
    /// holds its own test point in return is added whatever the fill (both directions, KiCad issue 13316).
    fn mark_mutual_spokes(&mut self) {
        let mut groups: HashMap<(u32, LayerId), Vec<(usize, usize)>> = HashMap::new();
        for (k, th) in self.thermals.iter().enumerate() {
            for si in 0..th.spokes.len() {
                groups.entry((th.zone, th.layer)).or_default().push((k, si));
            }
        }
        let mut hits = Vec::new();
        for list in groups.values() {
            // bucket test points on a coarse grid; a spoke is at most a few mm long
            let cell = 2_000_000i64;
            let mut grid: HashMap<(i64, i64), Vec<usize>> = HashMap::new();
            for (i, &(k, si)) in list.iter().enumerate() {
                let t = self.thermals[k].spokes[si].t;
                grid.entry((t.x.div_euclid(cell), t.y.div_euclid(cell))).or_default().push(i);
            }
            for &(k, si) in list {
                let th = &self.thermals[k];
                let sp = &th.spokes[si];
                let hw = (th.spoke_w + 1) / 2;
                let bb = BBox::of_seg(sp.c, sp.t).inflate(hw + 1);
                'outer: for gx in bb.x0.div_euclid(cell)..=bb.x1.div_euclid(cell) {
                    for gy in bb.y0.div_euclid(cell)..=bb.y1.div_euclid(cell) {
                        let Some(v) = grid.get(&(gx, gy)) else { continue };
                        for &j in v {
                            let (k2, s2) = list[j];
                            if k2 == k {
                                continue;
                            }
                            let th2 = &self.thermals[k2];
                            let o = &th2.spokes[s2];
                            // o's test point in this spoke and this spoke's test point in o
                            if spoke_holds(sp.c, sp.t, hw, o.t) && spoke_holds(o.c, o.t, (th2.spoke_w + 1) / 2, sp.t) {
                                hits.push((k, si));
                                break 'outer;
                            }
                        }
                    }
                }
            }
        }
        for (k, si) in hits {
            self.thermals[k].spokes[si].mutual = true;
        }
    }

    fn finish(
        &mut self,
        cu_lines: Vec<(CuOwner, LayerId, NetId, i64, i64, Shape)>,
        masks: Vec<(PadId, LayerId, Shape)>,
        gmasks: Vec<(i32, LayerId, Shape)>,
        gm_items: Vec<i64>,
    ) -> Result<(), String> {
        self.rules.resolve_sev();
        let nl = self.layers.len();
        let all: LayerSet = if nl >= 64 { u64::MAX } else { (1u64 << nl) - 1 };
        let mut max_clr = self.rules.mask_to_copper.max(self.rules.min_clearance).max(self.rules.hole_clearance);
        max_clr = max_clr.max(self.rules.hole_to_hole).max(self.rules.copper_edge_clearance);
        let net_cls = |n: NetId, nets: &Vec<Net>| nets[n as usize].cls;
        for (owner, layer, net, clr, hclr, shape) in cu_lines {
            max_clr = max_clr.max(clr).max(hclr);
            let sid = self.statics.len() as StaticId;
            if let CuOwner::Pad(p) = owner {
                self.pads[p as usize].cu.push(sid);
            }
            self.statics.push(StaticItem { kind: StaticKind::Copper { owner, clr, hclr }, net, cls: net_cls(net, &self.nets), layers: layer_bit(layer), shape });
        }
        for (hid, h) in self.holes.iter().enumerate() {
            max_clr = max_clr.max(h.hclr).max(h.h2h);
            let mut lm = 0;
            for l in h.ltop..=h.lbot {
                lm |= layer_bit(l);
            }
            self.statics.push(StaticItem {
                kind: StaticKind::Hole { hid: hid as u32, hclr: h.hclr, h2h: h.h2h },
                net: h.net,
                cls: net_cls(h.net, &self.nets),
                layers: lm,
                shape: h.shape.clone(),
            });
        }
        for (pid, layer, shape) in masks {
            let net = self.pads[pid as usize].net;
            self.statics.push(StaticItem { kind: StaticKind::Mask { pad: pid }, net, cls: net_cls(net, &self.nets), layers: layer_bit(layer), shape });
        }
        // graphic apertures: KiCad's mask test lets the first net that reaches an aperture own it; static copper the
        // aperture exposes comes first here (lowest such net; 0 = unclaimed until routed copper reaches it)
        let first_g = self.statics.len();
        // DRCFIX: KiCad items of the records (item field, else owner and layer), in first-appearance order
        self.gm_first = first_g as StaticId;
        let mut gkey: std::collections::HashMap<(bool, i64, LayerId), u32> = std::collections::HashMap::new();
        for (i, (fid, layer, _)) in gmasks.iter().enumerate() {
            let it = gm_items.get(i).copied().unwrap_or(-1);
            let key = if it >= 0 { (true, it, *layer) } else { (false, *fid as i64, *layer) };
            let n = gkey.len() as u32;
            let g = *gkey.entry(key).or_insert(n);
            if g as usize == self.gm_items.len() {
                self.gm_items.push(GmItem { layer: *layer, recs: Vec::new(), bbox: BBox::EMPTY, nets: Vec::new() });
            }
            self.gm_group.push(g);
        }
        for (fid, layer, shape) in gmasks {
            let sid = self.statics.len() as StaticId;
            self.gmasks.push((fid, sid));
            self.statics.push(StaticItem { kind: StaticKind::Mask { pad: GMASK_PAD }, net: 0, cls: 0, layers: layer_bit(layer), shape });
        }
        // netless (net 0) static copper the aperture exposes owns it outright: KiCad then flags copper of every net
        // that reaches it (A's kicad-cli probe of H23, API.md 2026-11-14)
        // DRCFIX items: the zone fills (FILL records) each record overlaps also expose copper (KiCad's mask test sees the
        // fills; H37's 'NM' text and footprint 587's polygon over GND), as their zones' nets
        let fill_nets: Vec<Vec<NetId>> = (first_g..self.statics.len())
            .map(|gi| {
                let g = &self.statics[gi];
                let gb = g.shape.bbox();
                let mut v: Vec<NetId> = Vec::new();
                for z in &self.zones {
                    if v.contains(&z.net) {
                        continue;
                    }
                    if z.fills.iter().any(|(l, poly)| g.layers & layer_bit(*l) != 0 && shape_touches_poly(&g.shape, &gb, poly)) {
                        v.push(z.net);
                    }
                }
                v
            })
            .collect();
        for gi in first_g..self.statics.len() {
            let (lm, gshape) = (self.statics[gi].layers, self.statics[gi].shape.clone());
            let mut claim: NetId = 0;
            let mut netless = false;
            let mut item_nets: Vec<NetId> = fill_nets[gi - first_g].clone();
            for s in &self.statics[..first_g] {
                if let StaticKind::Copper { owner, .. } = s.kind {
                    if matches!(owner, CuOwner::Zone(_)) || s.layers & lm == 0 {
                        continue;
                    }
                    if let CuOwner::Pad(p) = owner {
                        if self.free_pads.binary_search(&p).is_ok() {
                            continue;
                        }
                    }
                    let far = crate::geom::shape_ge(&gshape, &s.shape, self.rules.mask_to_copper);
                    // DRCFIX items: copper the aperture overlaps or touches counts too (shape_ge holds for any two
                    // radius-0 polygons at mask_to_copper 0, the usual value: an aperture over a rectangular pad)
                    if (!far || (gshape.bbox().overlaps(&s.shape.bbox()) && crate::geom::shapes_touch(&gshape, &s.shape))) && !item_nets.contains(&s.net) {
                        item_nets.push(s.net);
                    }
                    if far {
                        continue;
                    }
                    if s.net == 0 {
                        netless = true;
                    } else if claim == 0 || s.net < claim {
                        claim = s.net;
                    }
                }
            }
            if netless {
                self.gmask_netless.push(gi as StaticId);
                claim = 0;
            }
            self.statics[gi].net = claim;
            self.statics[gi].cls = net_cls(claim, &self.nets);
            let item = &mut self.gm_items[self.gm_group[gi - first_g] as usize];
            item.recs.push(gi as StaticId);
            item.bbox = item.bbox.union(&gshape.bbox());
            for n in item_nets {
                if let Err(k) = item.nets.binary_search(&n) {
                    item.nets.insert(k, n);
                }
            }
        }
        for (eid, e) in self.edges.iter().enumerate() {
            self.statics.push(StaticItem { kind: StaticKind::Edge { eid: eid as u32 }, net: 0, cls: 0, layers: all, shape: e.clone() });
        }
        for (kid, k) in self.keepouts.iter().enumerate() {
            if !(k.no_tracks || k.no_vias) {
                continue;
            }
            self.statics.push(StaticItem {
                kind: StaticKind::Keepout { kid: kid as u32, no_tracks: k.no_tracks, no_vias: k.no_vias },
                net: 0,
                cls: 0,
                layers: k.layers,
                shape: Shape::General { poly: k.poly.clone(), r: 0 },
            });
        }
        for r in &self.track_rules {
            max_clr = max_clr.max(r.clr).max(r.hclr).max(r.eclr);
        }
        for r in &self.via_rules {
            max_clr = max_clr.max(r.clr).max(r.hclr).max(r.h2h).max(r.eclr);
        }
        for p in &self.pair_clr {
            max_clr = max_clr.max(p.clr);
        }
        for p in &self.profiles {
            max_clr = max_clr.max(p.clr);
        }
        // deferred reference checks (FORMAT.md Change 2026-11-14b item 12)
        for r in &self.track_rules {
            if r.region as usize >= self.regions.len() {
                return Err(format!("TRACKRULE references undefined region {}", r.region));
            }
        }
        for r in &self.via_rules {
            if r.region as usize >= self.regions.len() {
                return Err(format!("VIARULE references undefined region {}", r.region));
            }
        }
        for r in &self.vip_ins {
            if r.fp as usize >= self.fps.len() {
                return Err(format!("VIPIN references undefined footprint {}", r.fp));
            }
        }
        let floor = self.rules.min_clearance;
        for c in self.classes.iter_mut() {
            if c.nc_clr < 0 {
                c.nc_clr = floor;
            }
            max_clr = max_clr.max(c.nc_clr);
        }
        self.compile_rules()?;
        for r in &self.crules {
            if matches!(r.typ, CType::Clearance | CType::HoleClearance | CType::EdgeClearance | CType::HoleToHole) {
                max_clr = max_clr.max(r.min.unwrap_or(0)).max(r.opt.unwrap_or(0));
            }
        }
        self.max_clr = max_clr;
        self.static_masks();
        self.net_pads = vec![Vec::new(); self.nets.len()];
        self.fp_nets = vec![Vec::new(); self.fps.len()];
        for (pid, p) in self.pads.iter().enumerate() {
            self.net_pads[p.net as usize].push(pid as PadId);
            self.fp_nets[p.fp as usize].push(p.net);
        }
        for v in self.fp_nets.iter_mut() {
            v.sort_unstable();
            v.dedup();
        }
        self.track_rules_of = vec![Vec::new(); self.classes.len()];
        for (i, r) in self.track_rules.iter().enumerate() {
            self.track_rules_of[r.cls as usize].push(i);
        }
        self.via_rules_of = vec![Vec::new(); self.classes.len()];
        for (i, r) in self.via_rules.iter().enumerate() {
            self.via_rules_of[r.cls as usize].push(i);
        }
        let mut ext = BBox::EMPTY;
        for o in &self.outline {
            ext = ext.union(&o.bbox());
        }
        for s in &self.statics {
            if !matches!(s.kind, StaticKind::Keepout { .. }) {
                ext = ext.union(&s.shape.bbox());
            }
        }
        self.extent = ext;
        Ok(())
    }

    /// Validate CTERMs, give unconditional rules an always-true term, number the term bits of
    /// checker-type rules and build the per-(type, layer) lookup lists (highest k first).
    fn compile_rules(&mut self) -> Result<(), String> {
        let nl = self.layers.len();
        for t in &self.cterms {
            for part in [&t.a, &t.b] {
                if let Some(cs) = &part.cls {
                    if let Some(&c) = cs.iter().find(|&&c| c as usize >= self.classes.len()) {
                        return Err(format!("CTERM {} references undefined class {}", t.rule, c));
                    }
                }
                for l in &part.lits {
                    if let Lit::Region(r, _) = l {
                        if *r as usize >= self.regions.len() {
                            return Err(format!("CTERM {} references undefined region {}", t.rule, r));
                        }
                    }
                }
            }
        }
        for k in 0..self.crules.len() {
            if self.crules[k].terms.is_empty() {
                self.crules[k].terms.push(self.cterms.len());
                self.cterms.push(CTerm { rule: k, a: CPart::any(), b: CPart::any(), bit: None });
            }
        }
        let mut nb = 0u32;
        for ti in 0..self.cterms.len() {
            let r = self.cterms[ti].rule;
            if self.crules[r].typ == CType::Other {
                continue;
            }
            if nb >= 128 {
                return Err("more than 128 condition terms in checker-type custom rules".into());
            }
            self.cterms[ti].bit = Some(nb as u8);
            let m = 1u128 << nb;
            self.crules[r].tmask |= m;
            if self.cterms[ti].b.is_any() {
                self.crules[r].tmask_single |= m;
            }
            nb += 1;
        }
        self.nbits = nb;
        self.cr_by = vec![vec![Vec::new(); nl + 1]; N_CTYPE];
        self.cr_any = vec![vec![0u128; nl + 1]; N_CTYPE];
        for (ri, r) in self.crules.iter().enumerate().rev() {
            if r.typ == CType::Other {
                continue;
            }
            let t = r.typ as usize;
            for l in 0..nl {
                if r.layers & layer_bit(l as LayerId) != 0 {
                    self.cr_by[t][l].push(ri);
                    self.cr_any[t][l] |= r.tmask;
                }
            }
            self.cr_by[t][nl].push(ri);
            self.cr_any[t][nl] |= r.tmask;
        }
        Ok(())
    }

    fn part_holds(&self, p: &CPart, cls: Option<ClassId>, kinds: u32, layers: LayerSet, shapes: &[&Shape], rc: &mut Vec<(RegionId, bool)>) -> bool {
        self.part_holds_x(p, cls, kinds, layers, shapes, None, rc)
    }

    /// `on` = Some((L, eps)): region literals judged on layer L only (`region_matches_on`).
    #[allow(clippy::too_many_arguments)]
    fn part_holds_x(&self, p: &CPart, cls: Option<ClassId>, kinds: u32, layers: LayerSet, shapes: &[&Shape], on: Option<(LayerId, i64)>, rc: &mut Vec<(RegionId, bool)>) -> bool {
        if let Some(cs) = &p.cls {
            match cls {
                Some(c) if cs.binary_search(&c).is_ok() => {}
                _ => return false,
            }
        }
        for l in &p.lits {
            let v = match *l {
                Lit::Kind(bit, neg) => (kinds & bit != 0) != neg,
                Lit::Region(rid, neg) => {
                    let hit = match rc.iter().find(|(r, _)| *r == rid) {
                        Some(&(_, h)) => h,
                        None => {
                            let h = rid == 0
                                || match on {
                                    None => shapes.iter().any(|s| self.region_matches(rid, layers, s)),
                                    Some((l, eps)) => layers & layer_bit(l) != 0 && shapes.iter().any(|s| self.region_matches_on(rid, l, s, eps)),
                                };
                            rc.push((rid, h));
                            h
                        }
                    };
                    hit != neg
                }
            };
            if !v {
                return false;
            }
        }
        true
    }

    /// Term masks of one item (FORMAT.md Change 2026-11-14b item 10): `cls` its rule class (None for
    /// Edge.Cuts), `kinds` KIND_* bits, `layers` its layer set, `shapes` its copper (all pieces).
    pub fn item_tmask(&self, cls: Option<ClassId>, kinds: u32, layers: LayerSet, shapes: &[&Shape]) -> TMask {
        if self.nbits == 0 {
            return (0, 0);
        }
        let mut rc = Vec::new();
        let (mut a, mut b) = (0u128, 0u128);
        for t in &self.cterms {
            let Some(bit) = t.bit else { continue };
            if self.part_holds(&t.a, cls, kinds, layers, shapes, &mut rc) {
                a |= 1u128 << bit;
            }
            if self.part_holds(&t.b, cls, kinds, layers, shapes, &mut rc) {
                b |= 1u128 << bit;
            }
        }
        (a, b)
    }

    /// PCBR_DRCFIX (H12, KiCad's intersectsArea on the constraint's layer): term masks of a multi-layer item (via,
    /// pad hole) for a pair rule resolved on `layer`: an area literal holds only when the region is on `layer`, the item
    /// is too (`layers`), and the item's shape there (`shapes`) reaches into the region by more than `eps`
    /// (`region_matches_on`); the other literals as in item_tmask.
    pub fn item_tmask_on(&self, cls: Option<ClassId>, kinds: u32, layers: LayerSet, layer: LayerId, shapes: &[&Shape], eps: i64) -> TMask {
        if self.nbits == 0 {
            return (0, 0);
        }
        let mut rc = Vec::new();
        let (mut a, mut b) = (0u128, 0u128);
        for t in &self.cterms {
            let Some(bit) = t.bit else { continue };
            if self.part_holds_x(&t.a, cls, kinds, layers, shapes, Some((layer, eps)), &mut rc) {
                a |= 1u128 << bit;
            }
            if self.part_holds_x(&t.b, cls, kinds, layers, shapes, Some((layer, eps)), &mut rc) {
                b |= 1u128 << bit;
            }
        }
        (a, b)
    }

    /// The board has checker-type rules with an area literal (a region other than the board): the only case where
    /// item_tmask_on differs from item_tmask.
    pub fn has_area_terms(&self) -> bool {
        self.nbits > 0
            && self.cterms.iter().any(|t| t.bit.is_some() && [&t.a, &t.b].iter().any(|p| p.lits.iter().any(|l| matches!(l, Lit::Region(r, _) if *r != 0))))
    }

    /// Custom-rule decision for a pair on `layer` (nl = any layer): None = no rule of type `t` matches
    /// (implicit values apply); Some(Some(v)) = the winning rule's min; Some(None) = matched, no min.
    pub fn pair_rule(&self, t: CType, layer: usize, a: TMask, b: TMask) -> Option<Option<i64>> {
        if self.nbits == 0 {
            return None;
        }
        let tm = (a.0 & b.1) | (b.0 & a.1);
        let ti = t as usize;
        if tm & self.cr_any[ti][layer] == 0 {
            return None;
        }
        let mut matched = false;
        for &ri in &self.cr_by[ti][layer] {
            let r = &self.crules[ri];
            if tm & r.tmask != 0 {
                matched = true;
                if let Some(m) = r.min {
                    return Some(Some(m));
                }
            }
        }
        if matched {
            Some(None)
        } else {
            None
        }
    }

    /// Single-item constraint (track_width, via_diameter, hole_size, annular_width): (min, max) of the
    /// highest-k matching rules that have them; `layer` = nl ignores the layer clause.
    pub fn item_rule(&self, t: CType, layer: usize, a: TMask) -> (Option<i64>, Option<i64>) {
        if self.nbits == 0 {
            return (None, None);
        }
        let ti = t as usize;
        let (mut lo, mut hi) = (None, None);
        if a.0 & self.cr_any[ti][layer] == 0 {
            return (lo, hi);
        }
        for &ri in &self.cr_by[ti][layer] {
            let r = &self.crules[ri];
            if a.0 & r.tmask_single != 0 {
                if lo.is_none() {
                    lo = r.min;
                }
                if hi.is_none() {
                    hi = r.max;
                }
                if lo.is_some() && hi.is_some() {
                    break;
                }
            }
        }
        (lo, hi)
    }

    /// PCBR_DRCFIX (check.rs too_many_vias): the `via_count` CRULE that KiCad's EvalRules gives a via of class `cls`
    /// (span layers `layers`, top layer `top`, land `land`): the highest k whose layer clause holds the via's layer
    /// (KiCad evaluates the via on `GetLayer()`, its top layer) and one of whose terms with a `* *` B part holds for
    /// the via. None: no such rule (KiCad then counts the via under no rule).
    pub fn via_count_rule(&self, cls: ClassId, layers: LayerSet, top: LayerId, land: &Shape) -> Option<usize> {
        let mut rc = Vec::new();
        for k in (0..self.crules.len()).rev() {
            let r = &self.crules[k];
            if r.tname != "via_count" || r.layers & layer_bit(top) == 0 {
                continue;
            }
            let hit = r.terms.iter().any(|&ti| {
                let t = &self.cterms[ti];
                t.b.is_any() && self.part_holds(&t.a, Some(cls), KIND_VIA, layers, &[land], &mut rc)
            });
            if hit {
                return Some(k);
            }
        }
        None
    }

    pub fn kind_of_pad(&self, p: PadId) -> u32 {
        KIND_PAD
            | match self.pads[p as usize].attr {
                PadAttr::Smd => KIND_SMD,
                PadAttr::Pth => KIND_PTH,
                PadAttr::Npth => KIND_NPTH,
                PadAttr::Conn => 0,
            }
    }

    /// Term masks of the static items; one item = a pad on one layer, a zone's fill on one layer,
    /// a graphic primitive, a pad hole (tested with its pad's copper), an edge primitive.
    fn static_masks(&mut self) {
        self.smask = vec![(0, 0); self.statics.len()];
        if self.nbits == 0 {
            return;
        }
        let mut groups: std::collections::HashMap<(u8, u32, LayerSet), Vec<usize>> = std::collections::HashMap::new();
        for (sid, s) in self.statics.iter().enumerate() {
            let key = match s.kind {
                StaticKind::Copper { owner: CuOwner::Pad(p), .. } => (0u8, p, s.layers),
                StaticKind::Copper { owner: CuOwner::Zone(z), .. } => (1u8, z, s.layers),
                StaticKind::Copper { owner: CuOwner::Graphic(_), .. } => (2u8, sid as u32, s.layers),
                StaticKind::Hole { hid, .. } => (3u8, hid, s.layers),
                StaticKind::Edge { eid } => (4u8, eid, s.layers),
                _ => continue,
            };
            groups.entry(key).or_default().push(sid);
        }
        let mut out: Vec<(Vec<usize>, TMask)> = Vec::with_capacity(groups.len());
        for ((kind, id, layers), members) in groups {
            let s0 = &self.statics[members[0]];
            let m = match kind {
                0 => {
                    let shapes: Vec<&Shape> = members.iter().map(|&i| &self.statics[i].shape).collect();
                    self.item_tmask(Some(s0.cls), self.kind_of_pad(id), layers, &shapes)
                }
                1 => {
                    let shapes: Vec<&Shape> = members.iter().map(|&i| &self.statics[i].shape).collect();
                    self.item_tmask(Some(s0.cls), KIND_ZONE, layers, &shapes)
                }
                2 => self.item_tmask(Some(s0.cls), KIND_GRAPHIC, layers, &[&s0.shape]),
                3 => {
                    let h = &self.holes[id as usize];
                    if h.pad >= 0 {
                        let p = h.pad as PadId;
                        let cu: Vec<&Shape> = self.pads[p as usize].cu.iter().map(|&c| &self.statics[c as usize].shape).collect();
                        let shapes = if cu.is_empty() { vec![&s0.shape] } else { cu };
                        self.item_tmask(Some(s0.cls), self.kind_of_pad(p), layers, &shapes)
                    } else {
                        self.item_tmask(Some(s0.cls), 0, layers, &[&s0.shape])
                    }
                }
                _ => self.item_tmask(None, KIND_EDGE, layers, &[&s0.shape]),
            };
            out.push((members, m));
        }
        for (members, m) in out {
            for i in members {
                self.smask[i] = m;
            }
        }
    }

    /// Copper of a net-tie footprint's graphic needs no copper clearance to items of the tied nets.
    #[inline]
    pub fn nettie_exempt(&self, net: NetId, s: &StaticItem) -> bool {
        match s.kind {
            StaticKind::Copper { owner: CuOwner::Graphic(f), .. } if f >= 0 => {
                let f = f as usize;
                self.fps[f].nettie && self.fp_nets[f].binary_search(&net).is_ok()
            }
            _ => false,
        }
    }

    /// Does region `rid` match an item of shape `s` on the layers `lm`? (FORMAT.md §1.5)
    pub fn region_matches(&self, rid: RegionId, lm: LayerSet, s: &Shape) -> bool {
        if rid == 0 {
            return true;
        }
        let r = &self.regions[rid as usize];
        if r.layers & lm == 0 {
            return false;
        }
        let bb = s.bbox();
        for (pi, (p, pb)) in r.polys.iter().zip(&r.bboxes).enumerate() {
            if !pb.overlaps(&bb) {
                continue;
            }
            if let Some(Some(g)) = r.grids.get(pi) {
                match g.query(&bb) {
                    1 => return true,
                    2 => continue,
                    _ => {}
                }
            }
            crate::check::units_add(1 + (p.rings.iter().map(|r| r.len()).sum::<usize>() / crate::check::UNIT_VERTS) as u64);
            let hit = match r.mode {
                RegionMode::Intersects => !core_cmp(&s.core(), &Core::General(p), s.radius(), true),
                RegionMode::Enclosed => enclosed_in(s, p),
            };
            if hit {
                return true;
            }
        }
        false
    }

    /// PCBR_DRCFIX (`item_tmask_on`): region `rid` on layer `l` against an item's shape `s` there. KiCad collides the
    /// shape with the area outline deflated by its DRC epsilon, so touching (or reaching in by `eps` or less) is no
    /// match: Intersects = the core is closer than radius - eps to the area (a shape with no radius beyond eps, a
    /// sharp polygon, keeps region_matches' touch test on the layer); Enclosed as in region_matches on the layer.
    pub fn region_matches_on(&self, rid: RegionId, l: LayerId, s: &Shape, eps: i64) -> bool {
        if rid == 0 {
            return true;
        }
        let r = &self.regions[rid as usize];
        if r.layers & layer_bit(l) == 0 {
            return false;
        }
        let rad = s.radius();
        if r.mode == RegionMode::Enclosed || rad <= eps.max(0) {
            return self.region_matches(rid, layer_bit(l), s);
        }
        let bb = s.bbox();
        for (p, pb) in r.polys.iter().zip(&r.bboxes) {
            if !pb.overlaps(&bb) {
                continue;
            }
            crate::check::units_add(1 + (p.rings.iter().map(|r| r.len()).sum::<usize>() / crate::check::UNIT_VERTS) as u64);
            // dist(core, area) < rad - eps (core inside the area: distance 0)
            if !core_cmp(&s.core(), &Core::General(p), rad - eps.max(0), false) {
                return true;
            }
        }
        false
    }

    /// Applicable TRACKRULE for a track of class `cls` with shape `s` on `layer` (highest matching region).
    pub fn track_rule(&self, cls: ClassId, layer: LayerId, s: &Shape) -> Option<&TrackRule> {
        let mut best: Option<&TrackRule> = None;
        for &i in &self.track_rules_of[cls as usize] {
            let r = &self.track_rules[i];
            if r.layers & layer_bit(layer) == 0 {
                continue;
            }
            if let Some(b) = best {
                if b.region >= r.region {
                    continue;
                }
            }
            if self.region_matches(r.region, layer_bit(layer), s) {
                best = Some(r);
            }
        }
        best
    }

    /// Applicable VIARULE for a via of class `cls` on span `sid` at `p` (land disc of the region-0 row decides matching).
    pub fn via_rule(&self, cls: ClassId, sid: SpanId, p: Pt) -> Option<&ViaRule> {
        let lm = self.spans[sid as usize].layers();
        let base = self.via_rules_of[cls as usize].iter().map(|&i| &self.via_rules[i]).find(|r| r.span == sid && r.region == 0)?;
        let land = Shape::Circle { c: p, r: (base.dia + 1) / 2 };
        let mut best = base;
        for &i in &self.via_rules_of[cls as usize] {
            let r = &self.via_rules[i];
            if r.span != sid || r.region <= best.region {
                continue;
            }
            if self.region_matches(r.region, lm, &land) {
                best = r;
            }
        }
        Some(best)
    }

    /// Profile to route net `net` with on `layer` outside every special region (region-0 row), if routable.
    pub fn default_profile(&self, net: NetId, layer: LayerId) -> Option<ProfId> {
        let cls = self.nets[net as usize].cls;
        self.track_rules_of[cls as usize]
            .iter()
            .map(|&i| &self.track_rules[i])
            .find(|r| r.region == 0 && r.layers & layer_bit(layer) != 0 && r.pid_opt >= 0)
            .map(|r| r.pid_opt as ProfId)
    }

    /// PE1, M3 (CROSS_PAIR_ESC_A_on_B.md): the VIAMIN padstack (dia, drill) of class `cls` on span `sid` for a via at
    /// `p` whose land (at that padstack) lies in the record's BGA region (the judge's exemption: wholly inside, at
    /// least the minimum), when it is smaller than the VIARULE padstack there. None without VIAMIN records.
    pub fn via_min(&self, cls: ClassId, sid: SpanId, p: Pt) -> Option<(i64, i64)> {
        if self.via_mins.is_empty() {
            return None;
        }
        let r = self.via_rule(cls, sid, p)?;
        let lm = self.spans[sid as usize].layers();
        self.via_mins
            .iter()
            .filter(|m| m.cls == cls && m.span == sid && (m.region as usize) < self.regions.len() && (m.dia < r.dia || m.drill < r.drill))
            .find(|m| self.region_matches(m.region, lm, &Shape::Circle { c: p, r: (m.dia + 1) / 2 }))
            .map(|m| (m.dia.min(r.dia), m.drill.min(r.drill)))
    }

    /// VIPNOFIT (FORMAT.md Change 2026-11-22): footprint `fp`'s VIPIN padstack (dia, drill) for class `cls` on span
    /// `sid`. None without such a record.
    pub fn vip_in(&self, fp: FpId, cls: ClassId, sid: SpanId) -> Option<(i64, i64)> {
        self.vip_ins.iter().find(|r| r.fp == fp && r.cls == cls && r.span == sid).map(|r| (r.dia, r.drill))
    }

    /// VIPNOFIT: footprint `fp` has a VIPIN record (it is on the router's no-fit list)
    pub fn fp_nofit(&self, fp: FpId) -> bool {
        self.vip_ins.iter().any(|r| r.fp == fp)
    }

    /// VIPNOFIT, the grant (the director's ruling 11-22, H_VIPNOFIT_ROUTER_FABLE.md section 10): a via of net class
    /// `cls` on span `sid` at `p` with padstack (`dia`, `drill`) may touch the same-net copper static `s` of pad `pid`
    /// when the pad's footprint has a VIPIN record for (`cls`, `sid`) with exactly that padstack and `p` lies within
    /// VIPIN_CENTRE_NM of the centre of that copper (its bounding box's centre). Every other same-net pad contact is
    /// left to the via-in-pad test as before. False on a board without VIPIN records.
    #[allow(clippy::too_many_arguments)]
    pub fn vip_grant(&self, pid: PadId, s: &Shape, cls: ClassId, sid: SpanId, p: Pt, dia: i64, drill: i64) -> bool {
        if self.vip_ins.is_empty() {
            return false;
        }
        let fp = self.pads[pid as usize].fp;
        if self.vip_in(fp, cls, sid) != Some((dia, drill)) {
            return false;
        }
        let bb = s.bbox();
        let (cx, cy) = ((bb.x0 + bb.x1) as i128, (bb.y0 + bb.y1) as i128);
        let (dx, dy) = (2 * p.x as i128 - cx, 2 * p.y as i128 - cy);
        let w = 2 * VIPIN_CENTRE_NM as i128;
        dx * dx + dy * dy <= w * w
    }

    /// PE1 (pair escapes, REVIEW_PAIR_ESC_B.md §2.2): the neck profile of class `cls` on `layer` inside the BGA region
    /// of footprint `fp_ref` (S0's TRACKRULE row whose region is `array:<ref>` and whose pid_neck >= 0), if any.
    pub fn array_neck(&self, cls: ClassId, layer: LayerId, fp_ref: &str) -> Option<ProfId> {
        let name = format!("array:{}", fp_ref);
        self.track_rules_of.get(cls as usize)?.iter().map(|&i| &self.track_rules[i]).find(|r| r.region != 0 && r.layers & layer_bit(layer) != 0 && r.pid_neck >= 0 && self.regions.get(r.region as usize).is_some_and(|g| g.name == name)).map(|r| r.pid_neck as ProfId)
    }

    /// Explicit pair clearance between two classes on a layer (0 if none).
    pub fn pair_clearance(&self, a: ClassId, b: ClassId, layer: LayerId) -> i64 {
        let mut v = 0;
        for p in &self.pair_clr {
            if ((p.a == a && p.b == b) || (p.a == b && p.b == a)) && p.layers & layer_bit(layer) != 0 {
                v = v.max(p.clr);
            }
        }
        v
    }

    /// Point inside the board outline (true if the file has no OUTLINE).
    /// KiCad free pad (FREEPAD): pin type 'free', no real net.
    pub fn is_free_pad(&self, p: PadId) -> bool {
        self.free_pads.binary_search(&p).is_ok()
    }

    pub fn inside_outline(&self, p: Pt) -> bool {
        self.outline.is_empty() || self.outline.iter().any(|o| o.contains(p))
    }

    /// Routable layers (role 'S').
    pub fn signal_layers(&self) -> Vec<LayerId> {
        (0..self.layers.len()).filter(|&l| self.layers[l].role == 'S').map(|l| l as LayerId).collect()
    }

    pub fn net_by_name(&self, name: &str) -> Option<NetId> {
        self.nets.iter().position(|n| n.name == name).map(|i| i as NetId)
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    fn pad(attr: PadAttr, layers: LayerSet) -> Pad {
        Pad { fp: 0, num: "1".into(), net: 1, pos: Pt::new(0, 0), attr, layers, cu: Vec::new(), die: 0 }
    }

    /// KiCad `CN_LIST::Add`: a plated through-hole pad connects on all its layers; an SMD, connector or NPTH pad on
    /// the first copper layer of its set only (PW-679 0551 J10.2 smd "*.Cu", 0279 J1 connect "*.Cu", 0422 SMA_E1:
    /// GND tracks on B.Cu end inside them and KiCad leaves them unconnected; the human boards connect them on F.Cu).
    #[test]
    fn pad_conn_layers_as_kicad() {
        let all4 = 0b1111;
        assert_eq!(pad(PadAttr::Pth, all4).conn_layers(), all4);
        assert_eq!(pad(PadAttr::Smd, all4).conn_layers(), 0b0001);
        assert_eq!(pad(PadAttr::Conn, 0b1001).conn_layers(), 0b0001);
        assert_eq!(pad(PadAttr::Npth, 0b1001).conn_layers(), 0b0001);
        // a B.Cu-only SMD pad keeps B.Cu
        assert_eq!(pad(PadAttr::Smd, 0b1000).conn_layers(), 0b1000);
        assert_eq!(pad(PadAttr::Smd, 0).conn_layers(), 0);
    }

    /// RGrid answers only where both exact region tests (Intersects, Enclosed) give that answer: a 40-vertex star
    /// with a square hole, against circles, capsules and grown squares.
    #[test]
    fn rgrid_is_exact() {
        let mut outer = Vec::new();
        for k in 0..40 {
            let a = k as f64 * std::f64::consts::TAU / 40.0;
            let r = if k % 2 == 0 { 5_000_000.0 } else { 2_500_000.0 };
            outer.push(Pt::new((r * a.cos()) as i64, (r * a.sin()) as i64));
        }
        let hole = vec![Pt::new(-600_000, -600_000), Pt::new(600_000, -600_000), Pt::new(600_000, 600_000), Pt::new(-600_000, 600_000)];
        let mut p = PolyH::new(vec![outer, hole]);
        p.normalize();
        let g = RGrid::build(&p, &p.bbox()).unwrap();
        let mut x: u64 = 0x9E37_79B9_7F4A_7C15;
        let mut next = |m: i64| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            (x % m as u64) as i64
        };
        let (mut n1, mut n2) = (0, 0);
        for i in 0..30_000 {
            let c = Pt::new(next(12_000_000) - 6_000_000, next(12_000_000) - 6_000_000);
            let r = next(150_000);
            let s = match i % 3 {
                0 => Shape::Circle { c, r },
                1 => Shape::Capsule { a: c, b: Pt::new(c.x + next(400_000) - 200_000, c.y + next(400_000) - 200_000), r },
                _ => {
                    let h = 1 + next(100_000);
                    Shape::Poly { pts: vec![Pt::new(c.x - h, c.y - h), Pt::new(c.x + h, c.y - h), Pt::new(c.x + h, c.y + h), Pt::new(c.x - h, c.y + h)], r }
                }
            };
            let hit = !core_cmp(&s.core(), &Core::General(&p), s.radius(), true);
            let enc = enclosed_in(&s, &p);
            match g.query(&s.bbox()) {
                1 => {
                    assert!(hit && enc, "{:?}", s);
                    n1 += 1;
                }
                2 => {
                    assert!(!hit && !enc, "{:?}", s);
                    n2 += 1;
                }
                _ => {}
            }
        }
        assert!(n1 > 1000 && n2 > 1000, "{} {}", n1, n2);
    }

    /// FORMAT.md Change 2026-11-14i: the merged layer-role records parse; a file without them reads as before.
    #[test]
    fn layer_role_records() {
        let base = "PCBR 1\nBOARD t\nSOURCE t\nLAYER 0 0 F.Cu signal S\nLAYER 1 4 In1.Cu power P\nLAYER 2 6 In2.Cu signal S\nLAYER 3 2 B.Cu signal S\nSPAN 0 0 3 through\nCLASS 0 Default\nCLASS 1 FAST\nCRULE 0 disallow 1,2 - - - ban track\nCTERM 0 1 * * *\nNET 0 % 0 0 X\nNET 1 GND 0 -1 Z\nNET 2 A 1 -1 S\n";
        let recs = "LBOARD 1 -\nLCLASS 0 S outer - 950000 900000 1 1 1:101600:1 - CGS\nLCLASS 1 K 2 K2,K3 950000 950000 1 1 - - CGS\nLCLASS 2 S 2 - 10000 0 0 0 1:120000:1 - -\nLCLASS 3 S outer - 0 0 0 0 - no_plane_neighbour -\nLSHARE 1 1 950000 0\nLBAN 0 1,2 1\nPROTECT 1 2\n";
        let b = Board::parse(&format!("{}{}END\n", base, recs)).unwrap();
        assert_eq!(b.unknown_records, 0);
        assert_eq!(b.layer_roles.len(), 4);
        assert_eq!(b.layer_roles[1].class, LayerClass::K);
        assert_eq!(b.layer_roles[1].keep, vec!["K2".to_string(), "K3".to_string()]);
        assert_eq!(b.layer_roles[0].adj, vec![(1, 101600, true)]);
        assert_eq!(b.layer_roles[3].flags, vec!["no_plane_neighbour".to_string()]);
        assert_eq!(b.roles_g, 1);
        assert!(b.reserve_order.is_empty());
        assert_eq!(b.layer_shares, vec![(1, 1, 950000, false)]);
        assert_eq!(b.class_bans.len(), 1);
        assert_eq!((b.class_bans[0].crule, b.class_bans[0].layers, b.class_bans[0].classes.clone()), (0, 0b0110, vec![1]));
        assert_eq!(b.protected_nets, vec![2]);
        let plain = Board::parse(&format!("{}END\n", base)).unwrap();
        assert!(plain.layer_roles.is_empty() && plain.class_bans.is_empty() && plain.protected_nets.is_empty());
        // one LCLASS per copper layer, or none
        let short = recs.replace("LCLASS 3 S outer - 0 0 0 0 - no_plane_neighbour -\n", "");
        assert!(Board::parse(&format!("{}{}END\n", base, short)).is_err());
    }
}

/// Cell grid over a region polygon (C's design, results\M2). Cell 0 = an edge's box (1 nm grown) touches the
/// closed cell, 1 = the whole closed cell is inside the polygon, 2 = outside. A shape whose box is covered by cells
/// of one pure kind is inside (or outside) with no edge near it, so region_matches gets the exact answer.
#[derive(Clone, Debug)]
pub struct RGrid {
    x0: i64,
    y0: i64,
    cw: i64,
    ch: i64,
    g: usize,
    c: Vec<u8>,
}

impl RGrid {
    pub fn build(p: &PolyH, pb: &BBox) -> Option<RGrid> {
        let nv: usize = p.rings.iter().map(|r| r.len()).sum();
        if nv < 24 {
            return None;
        }
        let g: usize = std::env::var("PCBR_RGRID_N").ok().and_then(|s| s.parse().ok()).unwrap_or(256);
        let gi = g as i64;
        let cw = (pb.x1 - pb.x0).max(1) / gi + 1;
        let ch = (pb.y1 - pb.y0).max(1) / gi + 1;
        let mut gr = RGrid { x0: pb.x0, y0: pb.y0, cw, ch, g, c: vec![3u8; g * g] };
        for (a, b) in p.edges() {
            let (i0, j0) = gr.cell(a.x.min(b.x) - 1, a.y.min(b.y) - 1);
            let (i1, j1) = gr.cell(a.x.max(b.x) + 1, a.y.max(b.y) + 1);
            for j in j0..=j1 {
                for i in i0..=i1 {
                    gr.c[j * g + i] = 0;
                }
            }
        }
        for j in 0..g {
            for i in 0..g {
                let k = j * g + i;
                if gr.c[k] == 0 {
                    continue;
                }
                let ctr = Pt { x: gr.x0 + i as i64 * cw + cw / 2, y: gr.y0 + j as i64 * ch + ch / 2 };
                gr.c[k] = if p.contains(ctr) { 1 } else { 2 };
            }
        }
        Some(gr)
    }
    #[inline]
    fn cell(&self, x: i64, y: i64) -> (usize, usize) {
        let gi = self.g as i64;
        (((x - self.x0).div_euclid(self.cw)).clamp(0, gi - 1) as usize, ((y - self.y0).div_euclid(self.ch)).clamp(0, gi - 1) as usize)
    }
    /// 1 = box inside, 2 = box outside (no edge near), 0 = ask the exact test.
    #[inline]
    pub fn query(&self, bb: &BBox) -> u8 {
        let gi = self.g as i64;
        if bb.x0 < self.x0 || bb.y0 < self.y0 || bb.x1 >= self.x0 + self.cw * gi || bb.y1 >= self.y0 + self.ch * gi {
            return 0;
        }
        let (i0, j0) = self.cell(bb.x0, bb.y0);
        let (i1, j1) = self.cell(bb.x1, bb.y1);
        let first = self.c[j0 * self.g + i0];
        if first == 0 {
            return 0;
        }
        for j in j0..=j1 {
            for i in i0..=i1 {
                if self.c[j * self.g + i] != first {
                    return 0;
                }
            }
        }
        first
    }
}
