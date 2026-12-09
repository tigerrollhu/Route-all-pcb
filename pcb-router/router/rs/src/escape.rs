//! S1 pin-array escape, realisation half (ARCH §2.5 as amended by A2, A9, A10). Owner: E.
//!
//! `py\plan_escape.py` decides, per array, the via stacks and sites (ring peel + per-layer max-flow, A9)
//! and writes an escape plan; this module turns the plan into exact, checker-legal copper:
//!   1. via objects (stacked µvias = several objects at one centre) and dogbone stubs, committed as fixed
//!      items (flags `F`; the escape via padstack of A10(2) is applied to the in-memory VIARULE rows first);
//!   2. one escape track per signal pin, from its via centre (or its pad centre) to a lattice node just
//!      outside the array box, on one of the layers its stack reaches. Tracks are found by negotiated
//!      congestion (PathFinder) over an array-local octilinear lattice whose pitch divides the half ball
//!      pitch, so the gate midlines and the dogbone sites are lattice nodes (§2.5 items 1-2); C's `Astar`
//!      does the searches, every move is tested exactly against the checker (statics, rules, fixed copper:
//!      hard; other escape tracks of the array: negotiable). What still conflicts after the iteration
//!      limit is ripped up and re-searched strictly; a pin that finds nothing is reported failed (σ).
//!   Widths: the class's opt profile; the neck-down profile of the applicable TRACKRULE row only where the
//!   opt profile is illegal (§2.5 item 3), flags `FN`.
//!   An escape ends at a node from which one outward move of its profile is legal against statics and fixed
//!   copper (the hand-over guarantee S3 asked for, API.md C -> E note).
//!
//! Plan file (text, FORMAT.md §0 lexical rules, nm, board frame, written by plan_escape.py):
//! ```text
//! PCBR-ESCPLAN 1
//! SOURCE <hash>                                      FNV-1a 64 of board.pcbr (16 hex digits) or 0
//! VIAPAD <cid> <sid> <dia> <drill>                   escape via padstack: every VIARULE row (cid, sid) gets min(dia), min(drill)
//! ARRAY <aid> <fid> <x0> <y0> <x1> <y1> <ox> <oy> <pitch> <layers> [<px> <py>]
//!                                                    box the escapes must leave; lattice through (ox, oy) with this pitch;
//!                                                    escape layers (comma list); ball pitch (informational)
//! LCOST <aid> <layer> <cost>                         extra start cost on that layer, lattice pitch units (role-P layers)
//! AVIAPAD <aid> <cid> <sid> <dia> <drill>            this array's via padstack for (cid, sid): the VIARULE rows get
//!                                                    min(dia), min(drill) while the array is realised (BGA minimum via)
//! VIA  <aid> <vid> <net> <x> <y> <sids>              one site: via objects on these spans, same centre
//! VIAIN <aid> <vid> <dia> <drill>                    rung H VIPNOFIT (after that VIA line, listed arrays only): via vid
//!                                                    stands on its own ball of a footprint with a VIPIN board record; its
//!                                                    through-span object takes this padstack (0 0: class padstacks). The
//!                                                    ARRAY report line then ends in `vip_vias=<n> vip_vias_ok=<n>`, the
//!                                                    routes get STAT vip_nofit_vias_planned / vip_nofit_vias
//! PREVIA <aid> <vid> <net> <x> <y>                   a via of the copper so far (--pre) reused as site vid (rung H switch 1,
//!                                                    PCBR_S1E_SEE: the planner saw that copper); nothing is added or removed:
//!                                                    the site stands when the routed copper holds a via of that net with
//!                                                    that centre, else it fails (its plane pins are NOESC)
//! STUB <aid> <vid> <eid> <net> <layer> <x1> <y1> <x2> <y2>   one segment of a pin-to-site stub (vid/eid -1 = none)
//! PLANE <aid> <vid> <pad>                            plane pin served by via vid (stub given by STUB records with eid -1)
//! ESC  <aid> <eid> <vid> <net> <pad> <x> <y> <pref> <layers> [<ex> <ey>]
//!                                                    escape start (via or pad centre), preferred layer, allowed layers,
//!                                                    exit point of the pin in the planning max-flow (soft target)
//! DZONE <aid> <x0> <y0> <x1> <y1> <a1> <a2> <cside>  rung H, PCBR_S1E_DEST (written only under the switch): pass Z's
//!                                                    box (the array box grown per side by a multiple of the pitch),
//!                                                    corridor lengths of a first / second-class end (0 = no pass Z),
//!                                                    SIDE's cost of an end off the facing arc (nm of path, 0 = off)
//! DSIDE <aid> <eid> <tx> <ty>                        SIDE: the nearest pad outside the array of the escape's net
//! END
//! ```
//! Without DZONE / DSIDE records the realiser is today's, byte for byte. With them (design H_DEST_DESIGN_20261121.md
//! Part C): SIDE follows each search of an escape with a DSIDE record whose end is off the facing arc by one bounded
//! search over the arc (`search_side`, D3); pass Z (`zone_pass`, D1) extends the final escapes outward on its own
//! lattice. The report then gets per routed
//! escape `DEND <aid> <eid> <pad> zone1|zone2|legacy <side> on|off|none ok|cut <why> <x> <y> <cx> <cy> <band>` (end
//! class, slot side, facing arc, corridor audit, why a ring end stayed, the end, the corridor's far end and band) and
//! the ARRAY line the DEST tokens (`zone_*`, `side_*`, `audit_cut`, `ring_why`; `work=` stays today's clock).
//! Report (`--report`): `ARRAY <aid> k=v ...` per array, `ESC <aid> <eid> ok|fail <layer|reason> <len_nm>` per escape,
//! `VIA <aid> <vid> ok|fail` (PREVIA sites too), `RESULT ...` last. An array with PREVIA records also gets
//! `pre_vias=<n> pre_vias_ok=<n>` at the end of its ARRAY line, and the routes `STAT pre_vias` / `STAT pre_vias_ok`
//! (only when some array has one).
//! Routes written by `main` carry, after the T/V records, the hand-over records of the C -> E note (API.md):
//! `ARRAY <fid> <x0> <y0> <x1> <y1> <px> <py>`, `SLOT <pid> <net> <layer> <x> <y> <fid> <side N|E|S|W> <order>`,
//! `SERVED <pid>`, `NOESC <pid> <reason>` (readers that do not know them skip them, FORMAT.md §0).
use crate::astar::{Astar, Endpoint, Found, Oracle, Spec};
use crate::board::{Board, LayerId, NetId, ProfId, SpanId};
use crate::check::{Checker, Conflict};
use crate::geom::{BBox, Pt};
use crate::index::{ItemId, RoutedGeom};
use crate::lattice::Lattice;
use crate::routes::Routes;
use crate::StageOpts;
use std::collections::HashMap;
use std::fmt::Write as _;
use std::time::Instant;

const NONE: u32 = u32::MAX;
/// shared static legality: legal for every net / legal for nobody / (1 + n) legal only for net n
const S_FREE: u32 = 0;
const S_HARD: u32 = u32::MAX;
/// longest straight piece (lattice moves) committed during negotiation
const NEG_RUN: usize = 6;
/// cost per lattice pitch of ending away from the planned exit (0 = off; env PCBR_ESC_EXITW)
/// A* heuristic weight (env PCBR_ESC_HW, default 1.0: plain A*)
fn hweight() -> f32 {
    std::env::var("PCBR_ESC_HW").ok().and_then(|v| v.parse().ok()).unwrap_or(1.0)
}

fn exit_w() -> f32 {
    std::env::var("PCBR_ESC_EXITW").ok().and_then(|v| v.parse().ok()).unwrap_or(0.0)
}

// ---------------------------------------------------------------------------------------------- plan

#[derive(Clone, Debug)]
pub struct PVia {
    pub vid: i64,
    pub net: NetId,
    pub p: Pt,
    pub spans: Vec<SpanId>,
    /// PREVIA: a via of the copper so far, reused (no spans; looked up, never added or removed)
    pub pre: bool,
    /// VIAIN (rung H VIPNOFIT, FORMAT.md Change 2026-11-22): the via stands on its own ball of a footprint with a
    /// VIPIN record; its through-span object takes this padstack ((0, 0): class padstacks). None = as before.
    pub pad: Option<(i64, i64)>,
}

#[derive(Clone, Debug)]
pub struct PStub {
    pub vid: i64,
    pub eid: i64,
    pub net: NetId,
    pub layer: LayerId,
    pub a: Pt,
    pub b: Pt,
}

#[derive(Clone, Debug)]
pub struct PEsc {
    pub eid: i64,
    pub vid: i64,
    pub net: NetId,
    pub pad: i64,
    pub p: Pt,
    pub pref: LayerId,
    pub layers: Vec<LayerId>,
    /// exit point of this pin in the planning max-flow (soft target, ARCH §2.5 item 1)
    pub exit: Option<Pt>,
}

#[derive(Clone, Debug)]
pub struct PArray {
    pub aid: i64,
    pub fid: i64,
    pub bx: (i64, i64, i64, i64),
    pub o: Pt,
    pub pitch: i64,
    pub layers: Vec<LayerId>,
    pub ball_pitch: (i64, i64),
    pub lcost: Vec<(LayerId, f32)>,
    /// AVIAPAD (PCBR_BGA_MINVIA in the planner): (class, span, dia, drill) for this array's vias only
    pub aviapads: Vec<(u32, SpanId, i64, i64)>,
    pub vias: Vec<PVia>,
    pub stubs: Vec<PStub>,
    pub planes: Vec<(i64, i64)>,
    pub escs: Vec<PEsc>,
    /// DZONE (rung H, PCBR_S1E_DEST): the end zone of pass Z and SIDE's cost; None = today's realiser exactly
    pub dzone: Option<PZone>,
    /// DSIDE: per escape id, the centre of its net's nearest pad outside the array (SIDE's facing arc)
    pub dside: HashMap<i64, Pt>,
}

/// DZONE record (PCBR_S1E_DEST, design H_DEST_DESIGN_20261121.md Part C): pass Z's lattice box (the array box grown by
/// each side's depth, a multiple of the lattice pitch, at least one pitch), the corridor lengths of a first- and a
/// second-class end (a1, a2, nm; 0 = pass Z off, the mask `side`) and SIDE's cost of ending off the facing arc (cside,
/// nm of path; 0 = SIDE off, the mask `zone`).
#[derive(Clone, Debug, PartialEq)]
pub struct PZone {
    pub bx: (i64, i64, i64, i64),
    pub a1: i64,
    pub a2: i64,
    pub cside: i64,
}

#[derive(Clone, Debug, Default)]
pub struct Plan {
    pub source: u64,
    pub viapads: Vec<(u32, SpanId, i64, i64)>,
    pub arrays: Vec<PArray>,
}

fn layer_list(tok: &str) -> Result<Vec<LayerId>, String> {
    let mut v = Vec::new();
    if tok == "-" {
        return Ok(v);
    }
    for p in tok.split(',') {
        v.push(p.parse::<LayerId>().map_err(|_| format!("bad layer list {}", tok))?);
    }
    Ok(v)
}

pub fn parse_plan(text: &str) -> Result<Plan, String> {
    let mut plan = Plan::default();
    let mut aidx: HashMap<i64, usize> = HashMap::new();
    let mut ended = false;
    let mut header = false;
    for (ln, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let t: Vec<&str> = line.split_whitespace().collect();
        let err = |m: &str| format!("plan line {}: {}", ln + 1, m);
        let int = |i: usize| -> Result<i64, String> { t.get(i).ok_or_else(|| err("missing field"))?.parse::<i64>().map_err(|_| err("bad integer")) };
        let need = |n: usize| -> Result<(), String> {
            if t.len() < n {
                Err(err("too few fields"))
            } else {
                Ok(())
            }
        };
        let arr = |i: usize, aidx: &HashMap<i64, usize>| -> Result<usize, String> { aidx.get(&int(i)?).copied().ok_or_else(|| err("unknown array")) };
        match t[0] {
            "PCBR-ESCPLAN" => {
                need(2)?;
                if t[1] != "1" {
                    return Err(err("unknown plan major"));
                }
                header = true;
            }
            "SOURCE" => {
                need(2)?;
                plan.source = u64::from_str_radix(t[1], 16).map_err(|_| err("bad hash"))?;
            }
            "VIAPAD" => {
                need(5)?;
                plan.viapads.push((int(1)? as u32, int(2)? as SpanId, int(3)?, int(4)?));
            }
            "ARRAY" => {
                need(11)?;
                let bp = if t.len() >= 13 { (int(11)?, int(12)?) } else { (0, 0) };
                let a = PArray {
                    aid: int(1)?,
                    fid: int(2)?,
                    bx: (int(3)?, int(4)?, int(5)?, int(6)?),
                    o: Pt::new(int(7)?, int(8)?),
                    pitch: int(9)?,
                    layers: layer_list(t[10]).map_err(|e| err(&e))?,
                    ball_pitch: bp,
                    lcost: Vec::new(),
                    aviapads: Vec::new(),
                    vias: Vec::new(),
                    stubs: Vec::new(),
                    planes: Vec::new(),
                    escs: Vec::new(),
                    dzone: None,
                    dside: HashMap::new(),
                };
                if a.pitch <= 0 {
                    return Err(err("pitch <= 0"));
                }
                aidx.insert(a.aid, plan.arrays.len());
                plan.arrays.push(a);
            }
            "LCOST" => {
                need(4)?;
                let ai = arr(1, &aidx)?;
                let c: f32 = t[3].parse().map_err(|_| err("bad cost"))?;
                plan.arrays[ai].lcost.push((int(2)? as LayerId, c));
            }
            "AVIAPAD" => {
                need(6)?;
                let ai = arr(1, &aidx)?;
                plan.arrays[ai].aviapads.push((int(2)? as u32, int(3)? as SpanId, int(4)?, int(5)?));
            }
            "VIA" => {
                need(7)?;
                let ai = arr(1, &aidx)?;
                let spans = t[6].split(',').map(|s| s.parse::<SpanId>()).collect::<Result<Vec<_>, _>>().map_err(|_| err("bad span list"))?;
                plan.arrays[ai].vias.push(PVia { vid: int(2)?, net: int(3)? as NetId, p: Pt::new(int(4)?, int(5)?), spans, pre: false, pad: None });
            }
            "PREVIA" => {
                need(6)?;
                let ai = arr(1, &aidx)?;
                plan.arrays[ai].vias.push(PVia { vid: int(2)?, net: int(3)? as NetId, p: Pt::new(int(4)?, int(5)?), spans: Vec::new(), pre: true, pad: None });
            }
            "VIAIN" => {
                // VIPNOFIT: after the VIA line of an in-pad via of a listed array
                need(5)?;
                let ai = arr(1, &aidx)?;
                let (vid, dia, drill) = (int(2)?, int(3)?, int(4)?);
                if dia < 0 || drill < 0 || (dia == 0) != (drill == 0) || (dia > 0 && drill >= dia) {
                    return Err(err("bad VIAIN padstack"));
                }
                let v = plan.arrays[ai].vias.iter_mut().rev().find(|v| v.vid == vid && !v.pre).ok_or_else(|| err("VIAIN of an unknown via"))?;
                v.pad = Some((dia, drill));
            }
            "STUB" => {
                need(10)?;
                let ai = arr(1, &aidx)?;
                plan.arrays[ai].stubs.push(PStub {
                    vid: int(2)?,
                    eid: int(3)?,
                    net: int(4)? as NetId,
                    layer: int(5)? as LayerId,
                    a: Pt::new(int(6)?, int(7)?),
                    b: Pt::new(int(8)?, int(9)?),
                });
            }
            "PLANE" => {
                need(4)?;
                let ai = arr(1, &aidx)?;
                plan.arrays[ai].planes.push((int(2)?, int(3)?));
            }
            "DZONE" => {
                need(9)?;
                let ai = arr(1, &aidx)?;
                let z = PZone { bx: (int(2)?, int(3)?, int(4)?, int(5)?), a1: int(6)?, a2: int(7)?, cside: int(8)? };
                if z.a1 < 0 || z.a2 < 0 || z.cside < 0 || z.bx.0 > z.bx.2 || z.bx.1 > z.bx.3 {
                    return Err(err("bad DZONE"));
                }
                plan.arrays[ai].dzone = Some(z);
            }
            "DSIDE" => {
                need(5)?;
                let ai = arr(1, &aidx)?;
                plan.arrays[ai].dside.insert(int(2)?, Pt::new(int(3)?, int(4)?));
            }
            "ESC" => {
                need(10)?;
                let ai = arr(1, &aidx)?;
                plan.arrays[ai].escs.push(PEsc {
                    eid: int(2)?,
                    vid: int(3)?,
                    net: int(4)? as NetId,
                    pad: int(5)?,
                    p: Pt::new(int(6)?, int(7)?),
                    pref: int(8)? as LayerId,
                    layers: layer_list(t[9]).map_err(|e| err(&e))?,
                    exit: if t.len() >= 12 { Some(Pt::new(int(10)?, int(11)?)) } else { None },
                });
            }
            "END" => {
                ended = true;
                break;
            }
            _ => {} // unknown keywords are skipped (FORMAT.md §0)
        }
    }
    if !header {
        return Err("plan: missing PCBR-ESCPLAN header".into());
    }
    if !ended {
        return Err("plan: missing END (truncated)".into());
    }
    Ok(plan)
}

pub fn read_plan(path: &str) -> Result<Plan, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
    parse_plan(&text)
}

// ---------------------------------------------------------------------------------------------- helpers

fn dbg(s: &str) {
    if std::env::var_os("PCBR_ESC_DEBUG").is_some() {
        eprintln!("escape: {}", s);
    }
}

/// Escape via padstack (A10(2)): shrink the in-memory VIARULE rows of (class, span). The written via records carry
/// the padstack they were placed with, which is what `pcbr check` tests (and the board minima, relation 6).
fn apply_viapads(chk: &mut Checker, plan: &Plan) {
    for &(cid, sid, dia, drill) in &plan.viapads {
        for r in chk.board.via_rules.iter_mut() {
            if r.cls == cid && r.span == sid {
                r.dia = r.dia.min(dia);
                r.drill = r.drill.min(drill);
            }
        }
    }
}

/// BGA minimum via (AVIAPAD, user rule 11-14): shrink the in-memory VIARULE rows of (class, span) for one array's
/// realisation; returns the old (row index, dia, drill) so that `restore_rows` puts them back before the next array.
/// The vias already placed keep the padstack they were placed with (their records carry it).
fn apply_array_viapads(chk: &mut Checker, arr: &PArray) -> Vec<(usize, i64, i64)> {
    let mut saved = Vec::new();
    for &(cid, sid, dia, drill) in &arr.aviapads {
        for (i, r) in chk.board.via_rules.iter_mut().enumerate() {
            if r.cls == cid && r.span == sid && (dia < r.dia || drill < r.drill) {
                saved.push((i, r.dia, r.drill));
                r.dia = r.dia.min(dia);
                r.drill = r.drill.min(drill);
            }
        }
    }
    saved
}

fn restore_rows(chk: &mut Checker, saved: &[(usize, i64, i64)]) {
    for &(i, dia, drill) in saved.iter().rev() {
        chk.board.via_rules[i].dia = dia;
        chk.board.via_rules[i].drill = drill;
    }
}

fn is_octi(a: Pt, b: Pt) -> bool {
    a != b && (a.x == b.x || a.y == b.y || (b.x - a.x).abs() == (b.y - a.y).abs())
}

/// Euclidean distance between segments a-b and c-d (f64; nm coordinates <= 2^30).
fn seg_seg_dist(a: Pt, b: Pt, c: Pt, d: Pt) -> f64 {
    fn pt_seg(p: (f64, f64), a: (f64, f64), b: (f64, f64)) -> f64 {
        let (dx, dy) = (b.0 - a.0, b.1 - a.1);
        let l2 = dx * dx + dy * dy;
        let t = if l2 > 0.0 { (((p.0 - a.0) * dx + (p.1 - a.1) * dy) / l2).clamp(0.0, 1.0) } else { 0.0 };
        let (qx, qy) = (a.0 + t * dx, a.1 + t * dy);
        ((p.0 - qx).powi(2) + (p.1 - qy).powi(2)).sqrt()
    }
    let f = |p: Pt| (p.x as f64, p.y as f64);
    let (a, b, c, d) = (f(a), f(b), f(c), f(d));
    // proper crossing -> 0
    let cross = |o: (f64, f64), p: (f64, f64), q: (f64, f64)| (p.0 - o.0) * (q.1 - o.1) - (p.1 - o.1) * (q.0 - o.0);
    let (d1, d2, d3, d4) = (cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d));
    if ((d1 > 0.0 && d2 < 0.0) || (d1 < 0.0 && d2 > 0.0)) && ((d3 > 0.0 && d4 < 0.0) || (d3 < 0.0 && d4 > 0.0)) {
        return 0.0;
    }
    pt_seg(a, c, d).min(pt_seg(b, c, d)).min(pt_seg(c, a, b)).min(pt_seg(d, a, b))
}

/// Negotiable escape copper of the array being routed, bucketed on a coarse grid (the oracle's hot path does not
/// touch the checker's index): entries (item, escape, a, b, half width, own clearance) per layer and cell.
struct NegGrid {
    o: Pt,
    cell: i64,
    nx: usize,
    ny: usize,
    reach: i64,
    cells: Vec<Vec<(ItemId, u32, Pt, Pt, i64, i64)>>,
}

impl NegGrid {
    fn new(lat: &Lattice, reach: i64) -> NegGrid {
        let cell = (lat.pitch * 4).max(reach);
        let nx = ((lat.nx as i64 * lat.pitch) / cell + 2) as usize;
        let ny = ((lat.ny as i64 * lat.pitch) / cell + 2) as usize;
        NegGrid { o: lat.origin, cell, nx, ny, reach, cells: vec![Vec::new(); nx * ny * lat.nl as usize] }
    }
    fn range(&self, bb: &BBox) -> (usize, usize, usize, usize) {
        let cx = |x: i64| (((x - self.o.x).max(0) / self.cell) as usize).min(self.nx - 1);
        let cy = |y: i64| (((y - self.o.y).max(0) / self.cell) as usize).min(self.ny - 1);
        (cx(bb.x0), cy(bb.y0), cx(bb.x1), cy(bb.y1))
    }
    fn insert(&mut self, li: usize, id: ItemId, esc: u32, a: Pt, b: Pt, r: i64, clr: i64) {
        let bb = BBox::of_seg(a, b).inflate(r + self.reach);
        let (x0, y0, x1, y1) = self.range(&bb);
        for y in y0..=y1 {
            for x in x0..=x1 {
                self.cells[(li * self.ny + y) * self.nx + x].push((id, esc, a, b, r, clr));
            }
        }
    }
    fn remove(&mut self, li: usize, id: ItemId, a: Pt, b: Pt, r: i64) {
        let bb = BBox::of_seg(a, b).inflate(r + self.reach);
        let (x0, y0, x1, y1) = self.range(&bb);
        for y in y0..=y1 {
            for x in x0..=x1 {
                self.cells[(li * self.ny + y) * self.nx + x].retain(|e| e.0 != id);
            }
        }
    }
}

fn seg_len(a: Pt, b: Pt) -> i64 {
    (((b.x - a.x) as f64).powi(2) + ((b.y - a.y) as f64).powi(2)).sqrt().round() as i64
}

/// Hard conflict (statics, rules, routed copper that is not a negotiable escape track) or the number of
/// distinct other escapes it touches.
fn classify(conf: &[Conflict], esc_of: &[u32], me: u32) -> Option<u16> {
    let mut others: [u32; 8] = [NONE; 8];
    let mut n = 0usize;
    let mut extra = 0u16;
    for c in conf {
        match c {
            Conflict::Routed(id, _) => {
                let o = esc_of.get(*id as usize).copied().unwrap_or(NONE);
                if o == NONE {
                    return None;
                }
                if o == me {
                    continue;
                }
                if !others[..n].contains(&o) {
                    if n < 8 {
                        others[n] = o;
                        n += 1;
                    } else {
                        extra += 1;
                    }
                }
            }
            _ => return None,
        }
    }
    Some(n as u16 + extra)
}

/// Profile choice for a fixed segment (stubs, access stubs): opt if legal, else the row's neck profile.
fn seg_eval(chk: &Checker, net: NetId, layer: LayerId, opt: ProfId, a: Pt, b: Pt, esc_of: &[u32], me: u32) -> Option<(ProfId, u16)> {
    let c = chk.legal_segment(opt, layer, a, b, net);
    if let Some(n) = classify(&c, esc_of, me) {
        return Some((opt, n));
    }
    let w = chk.board.profiles[opt as usize].width;
    let neck = chk.track_rule_at(net, layer, a, b, w).map(|r| r.pid_neck).unwrap_or(-1);
    if neck >= 0 && neck as ProfId != opt {
        let c = chk.legal_segment(neck as ProfId, layer, a, b, net);
        if let Some(n) = classify(&c, esc_of, me) {
            return Some((neck as ProfId, n));
        }
    }
    None
}

// ---------------------------------------------------------------------------------------------- static cache

/// Static legality of lattice moves, computed once per (profile, node, direction) for all escapes of an array:
/// fixed copper does not change while an array is negotiated. The test runs with a probe net of the same class
/// that has no copper near the array, so every item counts; a move whose only conflicts belong to net n is
/// legal for n alone (its own pad, via or stub).
struct StaticCache {
    map: HashMap<u64, u32>,
    neck: HashMap<u64, i32>,
    /// probe net per class (None: the class has no such net, the escape's own cache is used)
    probe: HashMap<u32, Option<NetId>>,
    calls: u64,
}

impl StaticCache {
    fn new() -> StaticCache {
        StaticCache { map: HashMap::new(), neck: HashMap::new(), probe: HashMap::new(), calls: 0 }
    }

    fn probe_net(&mut self, chk: &Checker, cls: u32, around: &BBox) -> Option<NetId> {
        if let Some(p) = self.probe.get(&cls) {
            return *p;
        }
        let far = around.inflate(5_000_000);
        let bd = &chk.board;
        let mut has_routed = vec![false; bd.nets.len()];
        for (_, it) in chk.routed.iter() {
            if (it.net as usize) < has_routed.len() {
                has_routed[it.net as usize] = true;
            }
        }
        let mut found = None;
        for (n, net) in bd.nets.iter().enumerate().skip(1) {
            if net.cls != cls || has_routed[n] || bd.net_pads[n].is_empty() {
                continue;
            }
            let all_far = bd.net_pads[n].iter().all(|&p| {
                let q = bd.pads[p as usize].pos;
                q.x < far.x0 || q.x > far.x1 || q.y < far.y0 || q.y > far.y1
            });
            if all_far {
                found = Some(n as NetId);
                break;
            }
        }
        self.probe.insert(cls, found);
        found
    }

    /// owner state of a move for profile `prof` tested with net `probe` (fixed copper only; negotiable escape
    /// copper is skipped).
    fn eval(&mut self, chk: &Checker, prof: ProfId, layer: LayerId, a: Pt, b: Pt, probe: NetId, esc_of: &[u32]) -> u32 {
        self.calls += 1;
        let c = chk.legal_segment(prof, layer, a, b, probe);
        let mut owner: Option<NetId> = None;
        for x in &c {
            let n = match x {
                Conflict::Rule(_) => return S_HARD,
                Conflict::Static(sid, _) => chk.board.statics[*sid as usize].net,
                Conflict::Routed(id, _) => {
                    if esc_of.get(*id as usize).copied().unwrap_or(NONE) != NONE {
                        continue;
                    }
                    match chk.routed.get(*id) {
                        Some(it) => it.net,
                        None => continue,
                    }
                }
            };
            if n == 0 {
                return S_HARD;
            }
            match owner {
                None => owner = Some(n),
                Some(o) if o == n => {}
                Some(_) => return S_HARD,
            }
        }
        match owner {
            None => S_FREE,
            Some(n) => n + 1,
        }
    }
}

// ---------------------------------------------------------------------------------------------- oracle

struct Orc<'a> {
    chk: &'a Checker,
    lat: &'a Lattice,
    layers: &'a [LayerId],
    opt: &'a [Option<ProfId>],
    net: NetId,
    probe: Option<NetId>,
    me: u32,
    esc_of: &'a [u32],
    sc: &'a mut StaticCache,
    /// per-escape cache when the class has no probe net: key -> 0 unknown, 1 hard, 2 neck, 3 opt
    own: &'a mut HashMap<u64, u8>,
    grid: &'a NegGrid,
    /// thermal spokes kept free (relation 8): (local layer, c, t, half width, zone clearance)
    blocked: &'a [(usize, Pt, Pt, i64, i64)],
    /// escapes that may not be crossed (hard)
    forbid: &'a [usize],
    exact: u64,
    /// pass Z (PCBR_S1E_DEST): `lat` is the zone lattice; moves only into the halo, width by clearance (D2)
    zone: Option<&'a ZoneGeo>,
}

/// Pass Z's view of its lattice `lat2` (same origin residue and pitch as today's `lat`): today's lattice sits at
/// (offx, offy) with size (nx, ny); the halo is every lat2 node outside it.
#[derive(Clone, Copy, Debug)]
struct ZoneGeo {
    offx: u32,
    offy: u32,
    nx: u32,
    ny: u32,
    nx2: u32,
    ny2: u32,
    /// a move ending this many lattice steps or fewer from the border of lat2 takes the board profile only (D2: 0.2 mm)
    near: u32,
}

impl ZoneGeo {
    #[inline]
    fn halo_xy(&self, ix: u32, iy: u32) -> bool {
        ix < self.offx || iy < self.offy || ix >= self.offx + self.nx || iy >= self.offy + self.ny
    }
    #[inline]
    fn border_dist(&self, ix: u32, iy: u32) -> u32 {
        ix.min(self.nx2 - 1 - ix).min(iy).min(self.ny2 - 1 - iy)
    }
}

impl Orc<'_> {
    fn ok_for_me(&self, st: u32) -> bool {
        st == S_FREE || (st != S_HARD && st - 1 == self.net)
    }

    /// static choice of profile for a move: Some(profile) or None (hard)
    /// neck-down profile of the TRACKRULE row that applies to this move (-1: none)
    fn neck_of(&mut self, nk: u64, opt: ProfId, layer: LayerId, a: Pt, b: Pt) -> i64 {
        let key = ((opt as u64) << 40) | nk;
        if let Some(&n) = self.sc.neck.get(&key) {
            return n as i64;
        }
        let w = self.chk.board.profiles[opt as usize].width;
        let n = self.chk.track_rule_at(self.net, layer, a, b, w).map(|r| r.pid_neck).unwrap_or(-1);
        let n = if n >= 0 && n as ProfId != opt { n } else { -1 };
        self.sc.neck.insert(key, n);
        n as i64
    }

    /// is profile p statically legal for this escape's net on the move (statics, rules, fixed copper)?
    fn legal_static(&mut self, p: ProfId, nk: u64, layer: LayerId, a: Pt, b: Pt) -> bool {
        let key = ((p as u64) << 40) | nk;
        if let Some(probe) = self.probe {
            let st = match self.sc.map.get(&key) {
                Some(&s) => s,
                None => {
                    let s = self.sc.eval(self.chk, p, layer, a, b, probe, self.esc_of);
                    self.sc.map.insert(key, s);
                    s
                }
            };
            self.ok_for_me(st)
        } else {
            match self.own.get(&key).copied() {
                Some(v) => v == 3,
                None => {
                    self.sc.calls += 1;
                    let c = self.chk.legal_segment(p, layer, a, b, self.net);
                    let ok = classify(&c, self.esc_of, self.me).is_some();
                    self.own.insert(key, if ok { 3 } else { 1 });
                    ok
                }
            }
        }
    }

    /// static choice of profile for a move: the row's neck-down profile where the row has one (A10(1): neck-down
    /// inside the array), else the opt profile; None = hard
    fn static_prof(&mut self, from: u32, k: usize, layer: LayerId, opt: ProfId, a: Pt, b: Pt) -> Option<ProfId> {
        let nk = ((from as u64) << 3) | k as u64;
        let neck = self.neck_of(nk, opt, layer, a, b);
        if neck >= 0 && self.legal_static(neck as ProfId, nk, layer, a, b) {
            return Some(neck as ProfId);
        }
        if self.legal_static(opt, nk, layer, a, b) {
            return Some(opt);
        }
        None
    }

    /// conflicts with other escapes' tracks (negotiable copper)
    fn dyn_conf(&mut self, li: usize, prof: ProfId, a: Pt, b: Pt) -> Option<u16> {
        // other escapes' tracks: capsule distance against max(own clearances) (the implicit pair value, FORMAT.md
        // §1.4); committed copper is re-tested exactly by conflicts_of, so a custom-rule pair is still caught there
        let pr = &self.chk.board.profiles[prof as usize];
        let (pc, r) = (pr.clr, (pr.width + 1) / 2);
        let g = self.grid;
        let bb = BBox::of_seg(a, b).inflate(r);
        let (x0, y0, x1, y1) = g.range(&bb);
        let mut others: [u32; 8] = [NONE; 8];
        let mut n = 0usize;
        for y in y0..=y1 {
            for x in x0..=x1 {
                for &(_, o, c, d, ir, iclr) in &g.cells[(li * g.ny + y) * g.nx + x] {
                    if o == self.me || others[..n].contains(&o) {
                        continue;
                    }
                    self.exact += 1;
                    let need = (pc.max(iclr) + r + ir) as f64;
                    if seg_seg_dist(a, b, c, d) < need - 0.5 {
                        if !self.forbid.is_empty() && self.forbid.contains(&(o as usize)) {
                            return None;
                        }
                        if n < 8 {
                            others[n] = o;
                            n += 1;
                        }
                    }
                }
            }
        }
        Some(n as u16)
    }

    /// thermal spokes kept free (relation 8): is a track of profile p on a-b clear of them?
    fn spokes_free(&self, li: usize, p: ProfId, a: Pt, b: Pt) -> bool {
        let pr = &self.chk.board.profiles[p as usize];
        for &(bl, c, t, hw, zc) in self.blocked {
            if bl == li && seg_seg_dist(a, b, c, t) < ((pr.width + 1) / 2 + pr.clr.max(zc) + hw) as f64 {
                return false;
            }
        }
        true
    }

    /// Pass Z (D2): the profile of a move by clearance. The board profile when it is statically legal and clear of the
    /// other extensions; else the row's neck profile when that is statically legal (with its conflicts); else the board
    /// profile with its conflicts; else hard. A move that ends within `near` steps of lat2's border takes the board
    /// profile only, so every extension arrives at board width. Moves end in the halo only.
    fn seg_zone(&mut self, z: &ZoneGeo, from: u32, to: u32, k: usize) -> Option<(u32, u16)> {
        let (tx, ty) = self.lat.xy_of(to);
        if !z.halo_xy(tx, ty) {
            return None;
        }
        let li = self.lat.layer_of(from) as usize;
        let layer = self.layers[li];
        let opt = self.opt[li]?;
        let a = self.lat.node_pos(from);
        let b = self.lat.node_pos(to);
        let nk = ((from as u64) << 3) | k as u64;
        let opt_ok = self.legal_static(opt, nk, layer, a, b) && self.spokes_free(li, opt, a, b);
        if z.border_dist(tx, ty) <= z.near {
            if !opt_ok {
                return None;
            }
            let n = self.dyn_conf(li, opt, a, b)?;
            return Some((opt, n));
        }
        let n_opt = if opt_ok { Some(self.dyn_conf(li, opt, a, b)?) } else { None };
        if n_opt == Some(0) {
            return Some((opt, 0));
        }
        let neck = self.neck_of(nk, opt, layer, a, b);
        if neck >= 0 && self.legal_static(neck as ProfId, nk, layer, a, b) && self.spokes_free(li, neck as ProfId, a, b) {
            let n = self.dyn_conf(li, neck as ProfId, a, b)?;
            return Some((neck as ProfId, n));
        }
        n_opt.map(|n| (opt, n))
    }
}

impl Oracle for Orc<'_> {
    fn seg(&mut self, from: u32, to: u32, k: usize) -> Option<(u32, u16)> {
        if let Some(z) = self.zone {
            let z = *z;
            return self.seg_zone(&z, from, to, k);
        }
        let li = self.lat.layer_of(from) as usize;
        let layer = self.layers[li];
        let opt = self.opt[li]?;
        let a = self.lat.node_pos(from);
        let b = self.lat.node_pos(to);
        let p = self.static_prof(from, k, layer, opt, a, b)?;
        if !self.blocked.is_empty() {
            let pr = &self.chk.board.profiles[p as usize];
            // the fill knockout of a track: its copper grown by max(zone clearance, its own clearance)
            for &(bl, c, t, hw, zc) in self.blocked {
                if bl == li && seg_seg_dist(a, b, c, t) < ((pr.width + 1) / 2 + pr.clr.max(zc) + hw) as f64 {
                    return None;
                }
            }
        }
        let n = self.dyn_conf(li, p, a, b)?;
        Some((p, n))
    }
    fn via(&mut self, _from: u32, _to: u32) -> Option<u16> {
        None
    }
}

// ---------------------------------------------------------------------------------------------- per array

struct Cand {
    li: usize,
    node: u32,
    cost: f32,
    segs: Vec<(Pt, Pt, ProfId)>,
}

struct Esc {
    pi: usize,
    /// local layer of the committed path
    li: usize,
    /// last committed search result (re-committed with maximal runs at the end)
    path: Option<Found>,
    exit: Option<Pt>,
    net: NetId,
    lis: Vec<usize>,
    pref_li: usize,
    cands: Vec<Cand>,
    opt: Vec<Option<ProfId>>,
    items: Vec<ItemId>,
    /// lattice nodes covered by each item (for history costs)
    item_nodes: Vec<Vec<u32>>,
    routed: bool,
    failed: Option<&'static str>,
    layer: Option<LayerId>,
    end: Option<(u32, Pt)>,
    len: i64,
    trivial: bool,
    own: HashMap<u64, u8>,
    /// SIDE (PCBR_S1E_DEST): the DSIDE target of this escape (its net's nearest pad outside the array)
    side_t: Option<Pt>,
}

#[derive(Default, Clone, Debug)]
pub struct ArrayStat {
    pub aid: i64,
    pub escapes: usize,
    pub ok: usize,
    pub failed: usize,
    pub vias_planned: usize,
    pub vias_placed: usize,
    pub via_objects: usize,
    pub stubs_failed: usize,
    pub iters: usize,
    pub searches: usize,
    /// failed pins closed by the local repair
    pub repaired: usize,
    pub static_calls: u64,
    pub exact_calls: u64,
    pub seconds: f64,
    pub nodes: usize,
    /// work units used (see WORK_PER_S) and whether the wall-clock backstop ended a phase
    pub work: u64,
    pub wall_stop: bool,
    /// PREVIA sites of the plan, and those that stand in the copper so far and kept a stub (PCBR_S1E_SEE)
    pub pre_vias: usize,
    pub pre_vias_ok: usize,
    /// VIPNOFIT: VIAIN vias of the plan, and those that stand (reported only when the array has VIAIN records)
    pub vip_vias: usize,
    pub vip_vias_ok: usize,
    /// DEST (a DZONE record): zone1, zone2, ring ends, side on / off / none, audit cuts, peeled, thermal
    pub dest: Option<[usize; 9]>,
    /// DEST: pass Z's own work units (not in `work`)
    pub zone_work: u64,
    /// A* pops of today's searches (reported only with a DZONE record: SIDE's flood guard)
    pub pops: u64,
}

/// PREVIA (PCBR_S1E_SEE): does the routed copper (the --pre copper and what this run committed) hold a via of `net`
/// centred at `p`? The reused via is S1p's own (or an earlier kept array's); it is never added here.
fn pre_via_at(chk: &Checker, net: NetId, p: Pt) -> bool {
    let mut ids = Vec::new();
    for l in 0..chk.board.layers.len() {
        chk.routed.query(l as LayerId, &BBox::of_pt(p), &mut ids);
        for &id in &ids {
            if let Some(it) = chk.routed.get(id) {
                if it.net == net && matches!(it.geom, RoutedGeom::Via { p: q, .. } if q == p) {
                    return true;
                }
            }
        }
    }
    false
}

/// Work units: one exact oracle call, or STATIC_WORK per static profile call; WORK_PER_S of them take about one
/// second on the PC. Negotiation and local repair stop on work, not wall time, so the copper of a plan does not
/// depend on the machine's speed or load; wall time is only a backstop (twice the stage limit).
const STATIC_WORK: u64 = 130;
const WORK_PER_S: f64 = 1.35e7;

/// Hand-over records for S2/S3 (API.md, C -> E note).
#[derive(Default, Clone, Debug)]
pub struct Handover {
    pub lines: Vec<String>,
}

fn set_esc(esc_of: &mut Vec<u32>, id: ItemId, v: u32) {
    let i = id as usize;
    if esc_of.len() <= i {
        esc_of.resize(i + 1, NONE);
    }
    esc_of[i] = v;
}

/// Lattice nodes within reach of `p` on local layer `li` that an octilinear 1-2 segment access path joins legally.
#[allow(clippy::too_many_arguments)]
fn access(chk: &Checker, lat: &Lattice, li: usize, layer: LayerId, net: NetId, opt: ProfId, p: Pt, esc_of: &[u32]) -> Vec<Cand> {
    let g = lat.pitch;
    let fx = lat.floor_ix(p.x);
    let fy = lat.floor_iy(p.y);
    let mut out = Vec::new();
    if lat.on_lattice(p) {
        if lat.valid(fx, fy) {
            out.push(Cand { li, node: lat.node(li as LayerId, fx as u32, fy as u32), cost: 0.0, segs: Vec::new() });
        }
        return out;
    }
    for dy in -1..=2i64 {
        for dx in -1..=2i64 {
            let (ix, iy) = (fx + dx, fy + dy);
            if !lat.valid(ix, iy) {
                continue;
            }
            let q = lat.pos(ix as u32, iy as u32);
            let (ddx, ddy) = (q.x - p.x, q.y - p.y);
            let mut paths: Vec<Vec<Pt>> = Vec::new();
            if ddx == 0 || ddy == 0 || ddx.abs() == ddy.abs() {
                paths.push(vec![p, q]);
            } else {
                let m = ddx.abs().min(ddy.abs());
                paths.push(vec![p, Pt::new(p.x + ddx.signum() * m, p.y + ddy.signum() * m), q]);
                paths.push(vec![p, Pt::new(q.x - ddx.signum() * m, q.y - ddy.signum() * m), q]);
            }
            for path in paths {
                let mut segs = Vec::new();
                let mut ok = true;
                let mut len = 0i64;
                for w in path.windows(2) {
                    if w[0] == w[1] {
                        continue;
                    }
                    if !is_octi(w[0], w[1]) {
                        ok = false;
                        break;
                    }
                    match seg_eval(chk, net, layer, opt, w[0], w[1], esc_of, NONE) {
                        Some((pid, _)) => segs.push((w[0], w[1], pid)),
                        None => {
                            ok = false;
                            break;
                        }
                    }
                    len += seg_len(w[0], w[1]);
                }
                if ok {
                    out.push(Cand { li, node: lat.node(li as LayerId, ix as u32, iy as u32), cost: len as f32 / g as f32, segs });
                    break;
                }
            }
        }
    }
    out
}

#[allow(clippy::too_many_arguments)]
fn commit(chk: &mut Checker, lat: &Lattice, layers: &[LayerId], e: &mut Esc, ei: u32, f: &Found, esc_of: &mut Vec<u32>, max_run: usize, grid: &mut NegGrid) {
    let c = &e.cands[f.src_tag as usize];
    let layer = layers[c.li];
    let opt = e.opt[c.li].unwrap_or(0);
    e.li = c.li;
    let flags = |p: ProfId| if p == opt { "F" } else { "FN" };
    let mut len = 0i64;
    for &(a, b, p) in &c.segs {
        let id = chk.add_segment(p, layer, a, b, e.net, flags(p));
        set_esc(esc_of, id, ei);
        reg(chk, grid, c.li, id, ei);
        e.items.push(id);
        e.item_nodes.push(vec![c.node]);
        len += seg_len(a, b);
    }
    // maximal straight runs of one profile
    let n = f.nodes.len();
    let mut i = 1;
    while i < n {
        let (ax, ay) = lat.xy_of(f.nodes[i - 1]);
        let (bx, by) = lat.xy_of(f.nodes[i]);
        let d = (bx as i64 - ax as i64, by as i64 - ay as i64);
        let p = f.profs[i];
        let mut j = i;
        while j + 1 < n && j + 1 - i < max_run {
            let (cx, cy) = lat.xy_of(f.nodes[j]);
            let (dx2, dy2) = lat.xy_of(f.nodes[j + 1]);
            if (dx2 as i64 - cx as i64, dy2 as i64 - cy as i64) != d || f.profs[j + 1] != p {
                break;
            }
            j += 1;
        }
        let a = lat.node_pos(f.nodes[i - 1]);
        let b = lat.node_pos(f.nodes[j]);
        // the merged run takes the rule row of its whole shape: re-test, split into unit moves if it became hard
        let merged_ok = j == i || {
            let cf = chk.legal_segment(p, layer, a, b, e.net);
            classify(&cf, esc_of, ei).is_some()
        };
        if merged_ok {
            let id = chk.add_segment(p, layer, a, b, e.net, flags(p));
            set_esc(esc_of, id, ei);
            reg(chk, grid, c.li, id, ei);
            e.items.push(id);
            e.item_nodes.push(f.nodes[i - 1..=j].to_vec());
        } else {
            for t in i..=j {
                let a = lat.node_pos(f.nodes[t - 1]);
                let b = lat.node_pos(f.nodes[t]);
                let id = chk.add_segment(p, layer, a, b, e.net, flags(p));
                set_esc(esc_of, id, ei);
                reg(chk, grid, c.li, id, ei);
                e.items.push(id);
                e.item_nodes.push(vec![f.nodes[t - 1], f.nodes[t]]);
            }
        }
        len += seg_len(a, b);
        i = j + 1;
    }
    let last = *f.nodes.last().unwrap();
    e.path = Some(f.clone());
    e.routed = true;
    e.layer = Some(layer);
    e.end = Some((last, lat.node_pos(last)));
    e.len = len;
}

fn reg(chk: &Checker, grid: &mut NegGrid, li: usize, id: ItemId, ei: u32) {
    if let Some(it) = chk.routed.get(id) {
        if let RoutedGeom::Seg { a, b, .. } = it.geom {
            grid.insert(li, id, ei, a, b, it.r, it.clr);
        }
    }
}

fn ripup(chk: &mut Checker, e: &mut Esc, esc_of: &mut [u32], grid: &mut NegGrid) {
    let li = e.li;
    for id in e.items.drain(..) {
        if let Some(it) = chk.routed.get(id) {
            if let RoutedGeom::Seg { a, b, .. } = it.geom {
                grid.remove(li, id, a, b, it.r);
            }
        }
        chk.remove(id);
        if let Some(x) = esc_of.get_mut(id as usize) {
            *x = NONE;
        }
    }
    e.item_nodes.clear();
    e.path = None;
    e.routed = false;
    e.layer = None;
    e.end = None;
    e.len = 0;
}

/// Other escapes that a committed escape conflicts with, and the indices of its conflicting items.
fn conflicts_of(chk: &Checker, e: &Esc, ei: u32, esc_of: &[u32], reach: i64, buf: &mut Vec<ItemId>) -> (Vec<u32>, Vec<usize>) {
    let mut part = Vec::new();
    let mut bad = Vec::new();
    for (j, &id) in e.items.iter().enumerate() {
        let Some(it) = chk.routed.get(id) else { continue };
        let RoutedGeom::Seg { layer, a, b } = it.geom else { continue };
        // cheap prefilter: any other escape's copper within reach?
        let bb = BBox::of_seg(a, b).inflate(it.r + reach);
        chk.routed.query_overlap(layer, &bb, buf);
        if !buf.iter().any(|&x| {
            let o = esc_of.get(x as usize).copied().unwrap_or(NONE);
            o != NONE && o != ei
        }) {
            continue;
        }
        let pid = if it.pid >= 0 { it.pid as ProfId } else { 0 };
        let cf = chk.legal_segment(pid, layer, a, b, e.net);
        let mut hit = false;
        for c in &cf {
            if let Conflict::Routed(id2, _) = c {
                let o = esc_of.get(*id2 as usize).copied().unwrap_or(NONE);
                if o != NONE && o != ei {
                    if !part.contains(&o) {
                        part.push(o);
                    }
                    hit = true;
                }
            }
        }
        if hit {
            bad.push(j);
        }
    }
    (part, bad)
}

struct Ctx<'a> {
    lat: &'a Lattice,
    layers: &'a [LayerId],
    lcost: &'a [f32],
    /// per local layer: (ring node, owner net or NONE); an owned target sits in front of that net's own copper
    targets: &'a [Vec<(u32, u32)>],
    hist: &'a [f32],
    max_pops: usize,
    grid: &'a NegGrid,
    blocked: &'a [(usize, Pt, Pt, i64, i64)],
    /// escapes this search may not cross (local repair: the pin and the escapes already re-placed around it)
    forbid: &'a [usize],
    /// SIDE (PCBR_S1E_DEST, D3): (array box centre, cost of ending off the facing arc in lattice pitches); None = off
    side: Option<(Pt, f32)>,
}

/// SIDE: is an end at `p` on the arc that faces `t` (angle at the array box centre `c` under 45°)? A target at the
/// centre faces every end.
fn on_arc(c: Pt, t: Pt, p: Pt) -> bool {
    let (ux, uy) = ((p.x - c.x) as f64, (p.y - c.y) as f64);
    let (vx, vy) = ((t.x - c.x) as f64, (t.y - c.y) as f64);
    let (nu, nv) = ((ux * ux + uy * uy).sqrt(), (vx * vx + vy * vy).sqrt());
    if nu == 0.0 || nv == 0.0 {
        return true;
    }
    ux * vx + uy * vy > std::f64::consts::FRAC_1_SQRT_2 * nu * nv
}

#[inline]
fn octile_xy(dx: i64, dy: i64) -> f32 {
    let (a, b) = if dx > dy { (dx, dy) } else { (dy, dx) };
    a as f32 + (std::f32::consts::SQRT_2 - 1.0) * b as f32
}

/// smallest (source cost + octile distance) from the sources to a set of heuristic boxes
fn h_of(lat: &Lattice, sources: &[Endpoint], hb: &[(i64, i64, i64, i64)]) -> f32 {
    let mut best = f32::MAX;
    for s in sources {
        let (x, y) = lat.xy_of(s.node);
        let (x, y) = (x as i64, y as i64);
        for &(x0, y0, x1, y1) in hb {
            let dx = (x0 - x).max(x - x1).max(0);
            let dy = (y0 - y).max(y - y1).max(0);
            best = best.min(s.cost + octile_xy(dx, dy));
        }
    }
    best
}

/// does a conflict list touch one of the forbidden escapes?
fn hits_forbidden(conf: &[Conflict], esc_of: &[u32], forbid: &[usize]) -> bool {
    !forbid.is_empty()
        && conf.iter().any(|c| match c {
            Conflict::Routed(id, _) => {
                let o = esc_of.get(*id as usize).copied().unwrap_or(NONE);
                o != NONE && forbid.contains(&(o as usize))
            }
            _ => false,
        })
}

#[allow(clippy::too_many_arguments)]
fn search_one(chk: &Checker, cx: &Ctx, e: &mut Esc, ei: u32, esc_of: &[u32], astar: &mut Astar, sc: &mut StaticCache, probe: Option<NetId>, pres: f32, strict: bool, exact: &mut u64) -> Option<Found> {
    let bias = 3.0f32;
    let mut sources: Vec<Endpoint> = Vec::with_capacity(e.cands.len());
    'cand: for (i, c) in e.cands.iter().enumerate() {
        // access segments: their conflicts with the other escapes count like those of a lattice move
        let mut ncf = 0u16;
        for &(a, b, p) in &c.segs {
            let cf = chk.legal_segment(p, cx.layers[c.li], a, b, e.net);
            if hits_forbidden(&cf, esc_of, cx.forbid) {
                continue 'cand;
            }
            match classify(&cf, esc_of, ei) {
                None => continue 'cand,
                Some(n) => ncf += n,
            }
        }
        if strict && ncf > 0 {
            continue;
        }
        let cost = c.cost + if c.li == e.pref_li { 0.0 } else { bias } + cx.lcost[c.li] + pres * ncf as f32;
        sources.push(Endpoint { node: c.node, cost, tag: i as u32 });
    }
    if sources.is_empty() {
        return None;
    }
    if let (Some((c, cs)), Some(t)) = (cx.side, e.side_t) {
        if cs > 0.0 {
            return search_side(chk, cx, e, ei, esc_of, astar, sc, probe, pres, strict, exact, &sources, c, t, cs);
        }
    }
    let mut targets = Vec::new();
    let g = cx.lat.pitch as f32;
    let ew = exit_w();
    // heuristic boxes: per side of the lattice, the span of this escape's usable targets (a side without targets,
    // e.g. at the board edge, must not pull the search)
    let (nx, ny) = (cx.lat.nx as i64, cx.lat.ny as i64);
    let mut hb: [(i64, i64, i64, i64); 4] = [(i64::MAX, i64::MAX, i64::MIN, i64::MIN); 4];
    for &li in &e.lis {
        for &(n, owner) in &cx.targets[li] {
            if owner != NONE && owner != e.net {
                continue;
            }
            let (ix, iy) = cx.lat.xy_of(n);
            let (ix, iy) = (ix as i64, iy as i64);
            for (k, on) in [ix == 0, ix == nx - 1, iy == 0, iy == ny - 1].into_iter().enumerate() {
                if on {
                    let b = &mut hb[k];
                    *b = (b.0.min(ix), b.1.min(iy), b.2.max(ix), b.3.max(iy));
                }
            }
            // soft pull toward the exit the planning flow gave this pin (keeps the global assignment feasible)
            let cost = match e.exit {
                Some(x) if ew > 0.0 => {
                    let p = cx.lat.node_pos(n);
                    let (dx, dy) = (((p.x - x.x).abs()) as f32 / g, ((p.y - x.y).abs()) as f32 / g);
                    ew * (dx.max(dy) + 0.414 * dx.min(dy))
                }
                _ => 0.0,
            };
            targets.push(Endpoint { node: n, cost, tag: li as u32 });
        }
    }
    if targets.is_empty() {
        return None;
    }
    let hboxes: Vec<(i64, i64, i64, i64)> = hb.iter().copied().filter(|b| b.0 <= b.2).collect();
    let spec = Spec {
        sources: &sources,
        targets: &targets,
        hboxes: &hboxes,
        strict,
        pres_fac: pres,
        hist: cx.hist,
        via_cost: None,
        via_layers: &[],
        window: (0, 0, cx.lat.nx as i64 - 1, cx.lat.ny as i64 - 1),
        max_pops: cx.max_pops,
        hweight: hweight(),
        guide: None,
        via_chain: false,
    };
    let mut orc = Orc {
        chk,
        lat: cx.lat,
        layers: cx.layers,
        opt: &e.opt,
        net: e.net,
        probe,
        me: ei,
        esc_of,
        sc,
        own: &mut e.own,
        grid: cx.grid,
        blocked: cx.blocked,
        forbid: cx.forbid,
        exact: 0,
        zone: None,
    };
    let f = astar.search(cx.lat, &spec, &mut orc);
    *exact += orc.exact;
    f
}

/// One search of today's realiser over the given targets and heuristic boxes (SIDE's two searches), with an optional
/// length ceiling and an optional bound on the A* key (`Astar::search_bound`).
#[allow(clippy::too_many_arguments)]
fn search_set(
    chk: &Checker,
    cx: &Ctx,
    e: &mut Esc,
    ei: u32,
    esc_of: &[u32],
    astar: &mut Astar,
    sc: &mut StaticCache,
    probe: Option<NetId>,
    pres: f32,
    strict: bool,
    exact: &mut u64,
    sources: &[Endpoint],
    targets: &[Endpoint],
    hboxes: &[(i64, i64, i64, i64)],
    cap: Option<f32>,
    fcap: Option<f32>,
) -> Option<Found> {
    let spec = Spec {
        sources,
        targets,
        hboxes,
        strict,
        pres_fac: pres,
        hist: cx.hist,
        via_cost: None,
        via_layers: &[],
        window: (0, 0, cx.lat.nx as i64 - 1, cx.lat.ny as i64 - 1),
        max_pops: cx.max_pops,
        hweight: hweight(),
        guide: None,
        via_chain: false,
    };
    let mut orc = Orc {
        chk,
        lat: cx.lat,
        layers: cx.layers,
        opt: &e.opt,
        net: e.net,
        probe,
        me: ei,
        esc_of,
        sc,
        own: &mut e.own,
        grid: cx.grid,
        blocked: cx.blocked,
        forbid: cx.forbid,
        exact: 0,
        zone: None,
    };
    let f = astar.search_bound(cx.lat, &spec, &mut orc, cap, fcap);
    *exact += orc.exact;
    f
}

/// the A* key g + h is a lower bound of the path cost (PCBR_ESC_HW unset or <= 1), so SIDE may bound its key
fn side_bound_ok() -> bool {
    hweight() <= 1.0
}

/// SIDE (D3): an end off the facing arc (`on_arc` towards the escape's DSIDE target `t`) costs `cs` lattice pitches; the
/// cheaper of (on-arc cost) and (off-arc cost + cs) is taken, a tie to the arc. No flat target cost inside one search
/// (the A* heuristic does not see a target's cost): two searches. First today's search over every target, the same call
/// as without SIDE; when it ends on the arc that end is the cheapest on-arc end and the answer. Else, when the on-arc
/// targets' lower bound (source cost + octile distance to their boxes) is within its cost + cs, one search over the
/// on-arc targets alone, bounded at that cost: a length ceiling (every move costs at least its length) and, with the
/// A* key a lower bound, a key bound, so it stops at the first state that cannot win instead of flooding.
#[allow(clippy::too_many_arguments)]
fn search_side(
    chk: &Checker,
    cx: &Ctx,
    e: &mut Esc,
    ei: u32,
    esc_of: &[u32],
    astar: &mut Astar,
    sc: &mut StaticCache,
    probe: Option<NetId>,
    pres: f32,
    strict: bool,
    exact: &mut u64,
    sources: &[Endpoint],
    c: Pt,
    t: Pt,
    cs: f32,
) -> Option<Found> {
    let g = cx.lat.pitch as f32;
    let ew = exit_w();
    let (nx, ny) = (cx.lat.nx as i64, cx.lat.ny as i64);
    let empty = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
    // [0] every target with today's boxes (search_one's set, in its order), [1] the on-arc targets with their own boxes
    let mut tset: [Vec<Endpoint>; 2] = [Vec::new(), Vec::new()];
    let mut hb: [[(i64, i64, i64, i64); 4]; 2] = [[empty; 4]; 2];
    for &li in &e.lis {
        for &(n, owner) in &cx.targets[li] {
            if owner != NONE && owner != e.net {
                continue;
            }
            let p = cx.lat.node_pos(n);
            let arc = on_arc(c, t, p);
            let (ix, iy) = cx.lat.xy_of(n);
            let (ix, iy) = (ix as i64, iy as i64);
            for (k, on) in [ix == 0, ix == nx - 1, iy == 0, iy == ny - 1].into_iter().enumerate() {
                if on {
                    for s in if arc { 0..2 } else { 0..1 } {
                        let b = &mut hb[s][k];
                        *b = (b.0.min(ix), b.1.min(iy), b.2.max(ix), b.3.max(iy));
                    }
                }
            }
            let cost = match e.exit {
                Some(x) if ew > 0.0 => {
                    let (dx, dy) = (((p.x - x.x).abs()) as f32 / g, ((p.y - x.y).abs()) as f32 / g);
                    ew * (dx.max(dy) + 0.414 * dx.min(dy))
                }
                _ => 0.0,
            };
            tset[0].push(Endpoint { node: n, cost, tag: li as u32 });
            if arc {
                tset[1].push(Endpoint { node: n, cost, tag: li as u32 });
            }
        }
    }
    if tset[0].is_empty() {
        return None;
    }
    let boxes: [Vec<(i64, i64, i64, i64)>; 2] = [hb[0].iter().copied().filter(|b| b.0 <= b.2).collect(), hb[1].iter().copied().filter(|b| b.0 <= b.2).collect()];
    let fa = search_set(chk, cx, e, ei, esc_of, astar, sc, probe, pres, strict, exact, sources, &tset[0], &boxes[0], None, None)?;
    let end = *fa.nodes.last().unwrap();
    if tset[1].is_empty() || on_arc(c, t, cx.lat.node_pos(end)) {
        return Some(fa);
    }
    let bound = fa.cost + cs;
    if h_of(cx.lat, sources, &boxes[1]) > bound {
        return Some(fa);
    }
    // len16 counts a diagonal as 23/16 > sqrt 2: the ceiling has a margin and never cuts a path that could win
    let cap = Some(bound * 1.02 + 0.5);
    let fcap = if side_bound_ok() { Some(bound) } else { None };
    match search_set(chk, cx, e, ei, esc_of, astar, sc, probe, pres, strict, exact, sources, &tset[1], &boxes[1], cap, fcap) {
        Some(fo) if fo.cost <= bound => Some(fo),
        _ => Some(fa),
    }
}

/// Outward unit direction (lattice steps) of a ring node, or None for an interior node.
fn outward(lat: &Lattice, n: u32) -> Option<(i64, i64)> {
    let (ix, iy) = lat.xy_of(n);
    let dx = if ix == 0 { -1 } else if ix == lat.nx - 1 { 1 } else { 0 };
    let dy = if iy == 0 { -1 } else if iy == lat.ny - 1 { 1 } else { 0 };
    if dx == 0 && dy == 0 {
        None
    } else {
        Some((dx, dy))
    }
}

// ---------------------------------------------------------------------------------------------- pass Z (DEST)

/// Pass Z's end of one routed escape (PCBR_S1E_DEST, D1): an extension to the zone's outer ring (class 1 / 2) or the end
/// of today's ring (class 0, with the reason).
#[derive(Clone, Debug)]
struct ZEnd {
    class: u8,
    why: &'static str,
    /// the end point (a zone end: its lat2 node's)
    pos: Pt,
    /// extension length (nm)
    len: i64,
    side: char,
    audit_ok: bool,
    /// the corridor's centre probe (a zone end: its class length; a ring end: today's 2 g) and its band (half width +
    /// clearance of the board profile)
    corr: (Pt, Pt),
    band: i64,
}

/// Pass Z's result for one array.
struct ZoneOut {
    /// lat2's nodes (0 when pass Z is off)
    lat2_nodes: usize,
    /// zone depth per side W, N, E, S (nm; one pitch = the side as today)
    depth: [i64; 4],
    a1: i64,
    a2: i64,
    p3: i64,
    ends: Vec<Option<ZEnd>>,
    peeled: usize,
    thermal: usize,
    sides_closed: usize,
    work: u64,
    cap: u64,
    stop: bool,
    searches: usize,
    iters: usize,
}

/// One extension being negotiated.
struct ZExt {
    li: usize,
    layer: LayerId,
    net: NetId,
    opt: ProfId,
    src: u32,
    targets: Vec<Endpoint>,
    hboxes: Vec<(i64, i64, i64, i64)>,
    window: (i64, i64, i64, i64),
    max_pops: usize,
    items: Vec<ItemId>,
    item_nodes: Vec<Vec<u32>>,
    path: Option<Found>,
    len: i64,
    own: HashMap<u64, u8>,
    why: &'static str,
}

fn side_char(u: Option<(i64, i64)>) -> char {
    match u {
        Some((_, -1)) => 'N',
        Some((_, 1)) => 'S',
        Some((-1, _)) => 'W',
        Some((1, _)) => 'E',
        _ => '-',
    }
}

/// The corridor probes from `a` along the outward step direction `u` (axis or diagonal), length `len`, at lateral
/// offsets 0 and +-h (S3's lattice pitch / 2: the three probes cover every straight-first S3 stub into the cone).
fn corridor(a: Pt, u: (i64, i64), len: i64, h: i64) -> [(Pt, Pt); 3] {
    let (l, hh) = if u.0 != 0 && u.1 != 0 {
        ((len as f64 * std::f64::consts::FRAC_1_SQRT_2).round() as i64, (h as f64 * std::f64::consts::FRAC_1_SQRT_2).round() as i64)
    } else {
        (len, h)
    };
    let b = Pt::new(a.x + u.0 * l, a.y + u.1 * l);
    let (px, py) = (-u.1 * hh, u.0 * hh);
    [(a, b), (Pt::new(a.x + px, a.y + py), Pt::new(b.x + px, b.y + py)), (Pt::new(a.x - px, a.y - py), Pt::new(b.x - px, b.y - py))]
}

#[allow(clippy::too_many_arguments)]
fn zsearch(
    chk: &Checker,
    lat2: &Lattice,
    zg: &ZoneGeo,
    layers: &[LayerId],
    opt: &[Option<ProfId>],
    x: &mut ZExt,
    ei: u32,
    esc_of2: &[u32],
    astar2: &mut Astar,
    sc2: &mut StaticCache,
    probe: Option<NetId>,
    pres: f32,
    strict: bool,
    hist2: &[f32],
    grid2: &NegGrid,
    blocked: &[(usize, Pt, Pt, i64, i64)],
    exact2: &mut u64,
) -> Option<Found> {
    let sources = [Endpoint { node: x.src, cost: 0.0, tag: 0 }];
    let spec = Spec {
        sources: &sources,
        targets: &x.targets,
        hboxes: &x.hboxes,
        strict,
        pres_fac: pres,
        hist: hist2,
        via_cost: None,
        via_layers: &[],
        window: x.window,
        max_pops: x.max_pops,
        hweight: hweight(),
        guide: None,
        via_chain: false,
    };
    let mut orc = Orc {
        chk,
        lat: lat2,
        layers,
        opt,
        net: x.net,
        probe,
        me: ei,
        esc_of: esc_of2,
        sc: sc2,
        own: &mut x.own,
        grid: grid2,
        blocked,
        forbid: &[],
        exact: 0,
        zone: Some(zg),
    };
    let f = astar2.search(lat2, &spec, &mut orc);
    *exact2 += orc.exact;
    f
}

/// Commit an extension path (maximal straight runs of one profile up to `max_run` moves, as `commit`).
#[allow(clippy::too_many_arguments)]
fn commit_z(chk: &mut Checker, lat2: &Lattice, x: &mut ZExt, ei: u32, f: &Found, esc_of2: &mut Vec<u32>, max_run: usize, grid2: &mut NegGrid) {
    let opt = x.opt;
    let flags = |p: ProfId| if p == opt { "F" } else { "FN" };
    let mut len = 0i64;
    let n = f.nodes.len();
    let mut i = 1;
    while i < n {
        let (ax, ay) = lat2.xy_of(f.nodes[i - 1]);
        let (bx, by) = lat2.xy_of(f.nodes[i]);
        let d = (bx as i64 - ax as i64, by as i64 - ay as i64);
        let p = f.profs[i];
        let mut j = i;
        while j + 1 < n && j + 1 - i < max_run {
            let (cx_, cy_) = lat2.xy_of(f.nodes[j]);
            let (dx2, dy2) = lat2.xy_of(f.nodes[j + 1]);
            if (dx2 as i64 - cx_ as i64, dy2 as i64 - cy_ as i64) != d || f.profs[j + 1] != p {
                break;
            }
            j += 1;
        }
        let a = lat2.node_pos(f.nodes[i - 1]);
        let b = lat2.node_pos(f.nodes[j]);
        let merged_ok = j == i || {
            let cf = chk.legal_segment(p, x.layer, a, b, x.net);
            classify(&cf, esc_of2, ei).is_some()
        };
        if merged_ok {
            let id = chk.add_segment(p, x.layer, a, b, x.net, flags(p));
            set_esc(esc_of2, id, ei);
            reg(chk, grid2, x.li, id, ei);
            x.items.push(id);
            x.item_nodes.push(f.nodes[i - 1..=j].to_vec());
        } else {
            for t in i..=j {
                let a = lat2.node_pos(f.nodes[t - 1]);
                let b = lat2.node_pos(f.nodes[t]);
                let id = chk.add_segment(p, x.layer, a, b, x.net, flags(p));
                set_esc(esc_of2, id, ei);
                reg(chk, grid2, x.li, id, ei);
                x.items.push(id);
                x.item_nodes.push(vec![f.nodes[t - 1], f.nodes[t]]);
            }
        }
        len += seg_len(a, b);
        i = j + 1;
    }
    x.path = Some(f.clone());
    x.len = len;
}

fn ripup_z(chk: &mut Checker, x: &mut ZExt, esc_of2: &mut [u32], grid2: &mut NegGrid) {
    for id in x.items.drain(..) {
        if let Some(it) = chk.routed.get(id) {
            if let RoutedGeom::Seg { a, b, .. } = it.geom {
                grid2.remove(x.li, id, a, b, it.r);
            }
        }
        chk.remove(id);
        if let Some(v) = esc_of2.get_mut(id as usize) {
            *v = NONE;
        }
    }
    x.item_nodes.clear();
    x.path = None;
    x.len = 0;
}

/// Other extensions an extension conflicts with, and its conflicting items (`conflicts_of` for pass Z).
fn conflicts_z(chk: &Checker, x: &ZExt, ei: u32, esc_of2: &[u32], reach: i64, buf: &mut Vec<ItemId>) -> (Vec<u32>, Vec<usize>) {
    let mut part = Vec::new();
    let mut bad = Vec::new();
    for (j, &id) in x.items.iter().enumerate() {
        let Some(it) = chk.routed.get(id) else { continue };
        let RoutedGeom::Seg { layer, a, b } = it.geom else { continue };
        let bb = BBox::of_seg(a, b).inflate(it.r + reach);
        chk.routed.query_overlap(layer, &bb, buf);
        if !buf.iter().any(|&q| {
            let o = esc_of2.get(q as usize).copied().unwrap_or(NONE);
            o != NONE && o != ei
        }) {
            continue;
        }
        let pid = if it.pid >= 0 { it.pid as ProfId } else { 0 };
        let mut hit = false;
        for c in &chk.legal_segment(pid, layer, a, b, x.net) {
            if let Conflict::Routed(id2, _) = c {
                let o = esc_of2.get(*id2 as usize).copied().unwrap_or(NONE);
                if o != NONE && o != ei {
                    if !part.contains(&o) {
                        part.push(o);
                    }
                    hit = true;
                }
            }
        }
        if hit {
            bad.push(j);
        }
    }
    (part, bad)
}

/// Pass Z (PCBR_S1E_DEST, design Part C, D1 / D2 / D5 / D6 / D8 / D9 / D18): after today's negotiation is final, each
/// routed escape is extended from its end on today's ring outward to the zone's outer ring, at board width where the
/// clearance holds, on its own lattice `lat2` (the DZONE box, same origin and pitch) with its own A*, negotiation grid,
/// history and static cache and its own work counter (cap: a tenth of the array's share). Today's copper is fixed copper
/// here (an extension may touch its own escape's copper only). Targets: outer-ring nodes on the side(s) of the source,
/// within two zone depths along the ring, whose three corridor probes (0, +-p3 / 2) are free over a1 (class 1, cost 0) or
/// a2 (class 2, cost 4 pitches); a side whose outer ring has a first-class corridor at under half its nodes is closed on
/// that layer (D8). An extension that cannot be made, or that still conflicts after the strict clean-up, is not made:
/// the escape keeps today's end. Then the peel (D5) and relation 8 again (D6), then the audit of every end's corridor.
/// `a1 = 0` (the mask `side`): no extension, only the audit of today's ends.
#[allow(clippy::too_many_arguments)]
fn zone_pass(
    chk: &mut Checker,
    arr: &PArray,
    z: &PZone,
    lat: &Lattice,
    escs: &[Esc],
    order: &[usize],
    probes: &HashMap<NetId, Option<NetId>>,
    blocked: &[(usize, Pt, Pt, i64, i64)],
    cap: u64,
    deadline: Instant,
    wall_stop: &mut bool,
) -> ZoneOut {
    let g = lat.pitch;
    let nl = lat.nl as usize;
    let on = z.a1 > 0;
    // D9: a2 follows S3's reach (3 S3 pitches), a1 at least twice a2
    let p3 = if on { Lattice::for_board(&chk.board).pitch } else { 0 };
    let a2 = z.a2.max(3 * p3);
    let a1 = z.a1.max(2 * a2);
    // lat2: the DZONE box on today's origin and pitch, never smaller than today's lattice
    let ceil_div = |a: i64, b: i64| -((-a).div_euclid(b));
    let ix_lo = (lat.origin.x - arr.o.x).div_euclid(g);
    let iy_lo = (lat.origin.y - arr.o.y).div_euclid(g);
    let (ix_hi, iy_hi) = (ix_lo + lat.nx as i64 - 1, iy_lo + lat.ny as i64 - 1);
    let (zx0, zy0, zx1, zy1) = z.bx;
    let (jx_lo, jy_lo, jx_hi, jy_hi) = if on {
        (ceil_div(zx0 - arr.o.x, g).min(ix_lo), ceil_div(zy0 - arr.o.y, g).min(iy_lo), (zx1 - arr.o.x).div_euclid(g).max(ix_hi), (zy1 - arr.o.y).div_euclid(g).max(iy_hi))
    } else {
        (ix_lo, iy_lo, ix_hi, iy_hi)
    };
    let lat2 = Lattice { origin: Pt::new(arr.o.x + jx_lo * g, arr.o.y + jy_lo * g), pitch: g, nx: (jx_hi - jx_lo + 1) as u32, ny: (jy_hi - jy_lo + 1) as u32, nl: lat.nl };
    let zg = ZoneGeo { offx: (ix_lo - jx_lo) as u32, offy: (iy_lo - jy_lo) as u32, nx: lat.nx, ny: lat.ny, nx2: lat2.nx, ny2: lat2.ny, near: (200_000 / g.max(1)) as u32 };
    // steps beyond today's ring per side: W, N, E, S
    let dsteps = [zg.offx, zg.offy, lat2.nx - lat.nx - zg.offx, lat2.ny - lat.ny - zg.offy];
    let depth = dsteps.map(|d| (d as i64 + 1) * g);
    let to2 = |n: u32| -> u32 {
        let (ix, iy) = lat.xy_of(n);
        lat2.node(lat.layer_of(n), ix + zg.offx, iy + zg.offy)
    };
    let ne = escs.len();
    let li_of = |e: &Esc| -> usize {
        if e.trivial {
            e.layer.and_then(|l| arr.layers.iter().position(|&x| x == l)).unwrap_or(0)
        } else {
            e.li
        }
    };
    let alive = |i: usize| escs[i].routed && escs[i].failed.is_none() && escs[i].end.is_some();
    let mut zorder: Vec<usize> = order.iter().copied().filter(|&i| alive(i)).collect();
    zorder.extend((0..ne).filter(|&i| escs[i].trivial && alive(i)));
    let mut rank2 = vec![usize::MAX; ne];
    for (r, &i) in zorder.iter().enumerate() {
        rank2[i] = r;
    }
    let mut sc2 = StaticCache::new();
    let mut exact2 = 0u64;
    let work2 = |exact2: u64, sc2: &StaticCache| exact2 + STATIC_WORK * sc2.calls;
    let mut out = ZoneOut { lat2_nodes: if on { lat2.len() } else { 0 }, depth, a1: if on { a1 } else { 0 }, a2: if on { a2 } else { 0 }, p3, ends: vec![None; ne], peeled: 0, thermal: 0, sides_closed: 0, work: 0, cap, stop: false, searches: 0, iters: 0 };
    // today's ends: the 2 g front at board width (the end test of today), clear of all copper before the pass (D5)
    let mut front_clear = vec![false; ne];
    let mut ring_why: Vec<&'static str> = vec![if on { "notarget" } else { "off" }; ne];
    for &i in &zorder {
        let e = &escs[i];
        let li = li_of(e);
        let (Some(opt), Some((n, p))) = (e.opt[li], e.end) else { continue };
        let u = outward(lat, n).unwrap_or((0, 0));
        let b = Pt::new(p.x + u.0 * 2 * g, p.y + u.1 * 2 * g);
        sc2.calls += 1;
        front_clear[i] = chk.legal_segment(opt, arr.layers[li], p, b, e.net).is_empty();
    }
    let mut zx: Vec<Option<ZExt>> = (0..ne).map(|_| None).collect();
    let mut esc_of2: Vec<u32> = vec![NONE; chk.routed.id_bound()];
    let reach = chk.board.max_clr + 2_000;
    if on {
        // ---- targets: per (layer, profile) the class of each outer-ring node of the sides with a zone
        let mut cls_of: HashMap<(u32, ProfId), (u8, u32)> = HashMap::new();
        let mut closed = vec![[false; 4]; nl];
        let side_nodes = |s: usize, li: usize| -> Vec<u32> {
            let l = li as LayerId;
            match s {
                0 => (0..lat2.ny).map(|iy| lat2.node(l, 0, iy)).collect(),
                1 => (0..lat2.nx).map(|ix| lat2.node(l, ix, 0)).collect(),
                2 => (0..lat2.ny).map(|iy| lat2.node(l, lat2.nx - 1, iy)).collect(),
                _ => (0..lat2.nx).map(|ix| lat2.node(l, ix, lat2.ny - 1)).collect(),
            }
        };
        'layers: for li in 0..nl {
            let layer = arr.layers[li];
            let mut profs: Vec<(ProfId, NetId)> = Vec::new();
            for &i in &zorder {
                if li_of(&escs[i]) == li {
                    if let Some(p) = escs[i].opt[li] {
                        if !profs.iter().any(|x| x.0 == p) {
                            profs.push((p, escs[i].net));
                        }
                    }
                }
            }
            if profs.is_empty() {
                continue;
            }
            for s in 0..4 {
                if dsteps[s] == 0 {
                    continue;
                }
                let mut n1 = 0usize;
                let nodes = side_nodes(s, li);
                for &n2 in &nodes {
                    let a = lat2.node_pos(n2);
                    let u = outward(&lat2, n2).unwrap_or((0, 0));
                    let mut first = false;
                    for &(p, net) in &profs {
                        if let Some(&(c, _)) = cls_of.get(&(n2, p)) {
                            first |= c == 1;
                            continue;
                        }
                        let probe = probes.get(&net).copied().flatten().unwrap_or(net);
                        let mut res = (0u8, NONE);
                        for (c, len) in [(1u8, a1), (2u8, a2)] {
                            let mut owner = NONE;
                            let mut ok = true;
                            for (pa, pb) in corridor(a, u, len, p3 / 2) {
                                let st_ = sc2.eval(chk, p, layer, pa, pb, probe, &esc_of2);
                                if st_ == S_HARD {
                                    ok = false;
                                    break;
                                }
                                if st_ != S_FREE {
                                    let o = st_ - 1;
                                    if owner == NONE {
                                        owner = o;
                                    } else if owner != o {
                                        ok = false;
                                        break;
                                    }
                                }
                            }
                            if ok {
                                res = (c, owner);
                                break;
                            }
                        }
                        first |= res.0 == 1;
                        cls_of.insert((n2, p), res);
                    }
                    if first {
                        n1 += 1;
                    }
                }
                // D8: a side with a first-class corridor at under half its outer-ring nodes is closed on this layer
                if 2 * n1 < nodes.len() {
                    closed[li][s] = true;
                    out.sides_closed += 1;
                }
                if work2(exact2, &sc2) > cap {
                    out.stop = true;
                    break 'layers;
                }
            }
        }
        // ---- one extension per routed escape: source = its end, targets on its side(s)
        for &i in &zorder {
            if out.stop {
                ring_why[i] = "cap";
                continue;
            }
            let e = &escs[i];
            let li = li_of(e);
            let (Some(opt), Some((n, _))) = (e.opt[li], e.end) else { continue };
            let (ix, iy) = lat.xy_of(n);
            let (sx, sy) = ((ix + zg.offx) as i64, (iy + zg.offy) as i64);
            let u = outward(lat, n).unwrap_or((0, 0));
            let mut sides: Vec<usize> = Vec::new();
            if u.0 == -1 {
                sides.push(0);
            }
            if u.1 == -1 {
                sides.push(1);
            }
            if u.0 == 1 {
                sides.push(2);
            }
            if u.1 == 1 {
                sides.push(3);
            }
            let (nx2, ny2) = (lat2.nx as i64, lat2.ny as i64);
            let mut targets: Vec<Endpoint> = Vec::new();
            let mut hboxes: Vec<(i64, i64, i64, i64)> = Vec::new();
            let mut win = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
            let (mut n_flat, mut n_closed) = (0usize, 0usize);
            for &s in &sides {
                if dsteps[s] == 0 {
                    n_flat += 1;
                    continue;
                }
                if closed[li][s] {
                    n_closed += 1;
                    continue;
                }
                let span = 2 * (dsteps[s] as i64 + 1);
                // the side's window (outer ring to the source, two depths along the ring) and its outer-ring nodes
                let (w, outer): ((i64, i64, i64, i64), Vec<(i64, i64)>) = match s {
                    0 => ((0, (sy - span).max(0), sx, (sy + span).min(ny2 - 1)), ((sy - span).max(0)..=(sy + span).min(ny2 - 1)).map(|y| (0, y)).collect()),
                    2 => ((sx, (sy - span).max(0), nx2 - 1, (sy + span).min(ny2 - 1)), ((sy - span).max(0)..=(sy + span).min(ny2 - 1)).map(|y| (nx2 - 1, y)).collect()),
                    1 => (((sx - span).max(0), 0, (sx + span).min(nx2 - 1), sy), ((sx - span).max(0)..=(sx + span).min(nx2 - 1)).map(|x| (x, 0)).collect()),
                    _ => (((sx - span).max(0), sy, (sx + span).min(nx2 - 1), ny2 - 1), ((sx - span).max(0)..=(sx + span).min(nx2 - 1)).map(|x| (x, ny2 - 1)).collect()),
                };
                win = (win.0.min(w.0), win.1.min(w.1), win.2.max(w.2), win.3.max(w.3));
                let mut hb = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
                for (ox, oy) in outer {
                    let n2 = lat2.node(li as LayerId, ox as u32, oy as u32);
                    let Some(&(c, owner)) = cls_of.get(&(n2, opt)) else { continue };
                    if c == 0 || (owner != NONE && owner != e.net) {
                        continue;
                    }
                    targets.push(Endpoint { node: n2, cost: if c == 1 { 0.0 } else { 4.0 }, tag: c as u32 });
                    hb = (hb.0.min(ox), hb.1.min(oy), hb.2.max(ox), hb.3.max(oy));
                }
                if hb.0 <= hb.2 {
                    hboxes.push(hb);
                }
            }
            if targets.is_empty() {
                ring_why[i] = if n_flat == sides.len() { "flat" } else if n_flat + n_closed == sides.len() { "closed" } else { "notarget" };
                continue;
            }
            let area = ((win.2 - win.0 + 1) * (win.3 - win.1 + 1)).max(1) as usize;
            zx[i] = Some(ZExt {
                li,
                layer: arr.layers[li],
                net: e.net,
                opt,
                src: to2(n),
                targets,
                hboxes,
                window: win,
                max_pops: (area * 9 + 64).min(400_000),
                items: Vec::new(),
                item_nodes: Vec::new(),
                path: None,
                len: 0,
                own: HashMap::new(),
                why: "-",
            });
        }
        // ---- negotiation (step 4 on lat2: at most 12 iterations, its own work cap), then the strict clean-up
        let ext_ids: Vec<usize> = zorder.iter().copied().filter(|&i| zx[i].is_some()).collect();
        if !ext_ids.is_empty() && !out.stop {
            let mut astar2 = Astar::new(lat2.len(), lat2.len() <= 1_500_000);
            let mut hist2 = vec![0.0f32; lat2.len()];
            let mut grid2 = NegGrid::new(&lat2, reach + 2 * chk.board.max_clr);
            let mut bufv: Vec<ItemId> = Vec::new();
            let mut pres = 0.5f32;
            let hfac = 0.6f32;
            macro_rules! zs {
                ($i:expr, $pres:expr, $strict:expr) => {{
                    let i_ = $i;
                    let x = zx[i_].as_mut().unwrap();
                    let probe = probes.get(&x.net).copied().flatten();
                    out.searches += 1;
                    zsearch(chk, &lat2, &zg, &arr.layers, &escs[i_].opt, x, i_ as u32, &esc_of2, &mut astar2, &mut sc2, probe, $pres, $strict, &hist2, &grid2, blocked, &mut exact2)
                }};
            }
            for &i in &ext_ids {
                if work2(exact2, &sc2) > cap {
                    out.stop = true;
                }
                if !out.stop && Instant::now() > deadline {
                    *wall_stop = true;
                    out.stop = true;
                }
                if out.stop {
                    zx[i].as_mut().unwrap().why = "cap";
                    continue;
                }
                match zs!(i, pres, false) {
                    Some(f) => commit_z(chk, &lat2, zx[i].as_mut().unwrap(), i as u32, &f, &mut esc_of2, NEG_RUN, &mut grid2),
                    None => zx[i].as_mut().unwrap().why = "nopath",
                }
            }
            let soft2 = {
                let w = work2(exact2, &sc2);
                if w >= cap {
                    w
                } else {
                    w + (cap - w) * 3 / 4
                }
            };
            let has = |zx: &Vec<Option<ZExt>>, i: usize| zx[i].as_ref().map(|x| !x.items.is_empty()).unwrap_or(false);
            for it in 0..12usize {
                let mut bad: Vec<usize> = Vec::new();
                for &i in &ext_ids {
                    if !has(&zx, i) {
                        continue;
                    }
                    let x = zx[i].as_ref().unwrap();
                    let (part, items) = conflicts_z(chk, x, i as u32, &esc_of2, reach, &mut bufv);
                    if !part.is_empty() {
                        for j in items {
                            for &nd in &x.item_nodes[j] {
                                hist2[nd as usize] += hfac;
                            }
                        }
                        bad.push(i);
                    }
                }
                out.iters = it + 1;
                if bad.is_empty() || out.stop || work2(exact2, &sc2) > soft2 {
                    break;
                }
                if Instant::now() > deadline {
                    *wall_stop = true;
                    out.stop = true;
                    break;
                }
                pres = (pres * 1.5).min(200.0);
                let mut redo: Vec<usize> = if it % 4 == 3 { ext_ids.iter().copied().filter(|&i| has(&zx, i)).collect() } else { bad };
                redo.sort_by_key(|&i| rank2[i]);
                for &i in &redo {
                    ripup_z(chk, zx[i].as_mut().unwrap(), &mut esc_of2, &mut grid2);
                    match zs!(i, pres, false) {
                        Some(f) => commit_z(chk, &lat2, zx[i].as_mut().unwrap(), i as u32, &f, &mut esc_of2, NEG_RUN, &mut grid2),
                        None => zx[i].as_mut().unwrap().why = "nopath",
                    }
                }
            }
            // strict clean-up: the worst conflicting extension is lifted and searched strictly; past the cap it is removed
            let mut guard = 0usize;
            loop {
                guard += 1;
                if guard > 3 * ext_ids.len() + 10 {
                    break;
                }
                let mut worst: Option<(usize, usize)> = None;
                for &i in &ext_ids {
                    if !has(&zx, i) {
                        continue;
                    }
                    let (part, _) = conflicts_z(chk, zx[i].as_ref().unwrap(), i as u32, &esc_of2, reach, &mut bufv);
                    if !part.is_empty() {
                        let key = (part.len(), rank2[i]);
                        if worst.map(|(a, b)| key > (a, rank2[b])).unwrap_or(true) {
                            worst = Some((part.len(), i));
                        }
                    }
                }
                let Some((_, i)) = worst else { break };
                ripup_z(chk, zx[i].as_mut().unwrap(), &mut esc_of2, &mut grid2);
                if work2(exact2, &sc2) > cap {
                    out.stop = true;
                }
                if out.stop {
                    zx[i].as_mut().unwrap().why = "cap";
                    continue;
                }
                match zs!(i, 0.0, true) {
                    Some(f) => commit_z(chk, &lat2, zx[i].as_mut().unwrap(), i as u32, &f, &mut esc_of2, NEG_RUN, &mut grid2),
                    None => zx[i].as_mut().unwrap().why = "lost",
                }
            }
            for &i in &ext_ids {
                if has(&zx, i) && !conflicts_z(chk, zx[i].as_ref().unwrap(), i as u32, &esc_of2, reach, &mut bufv).0.is_empty() {
                    ripup_z(chk, zx[i].as_mut().unwrap(), &mut esc_of2, &mut grid2);
                    zx[i].as_mut().unwrap().why = "lost";
                }
            }
            // maximal straight runs for the output
            for &i in &ext_ids {
                if !has(&zx, i) {
                    continue;
                }
                let x = zx[i].as_mut().unwrap();
                let f = x.path.clone().unwrap();
                ripup_z(chk, x, &mut esc_of2, &mut grid2);
                commit_z(chk, &lat2, x, i as u32, &f, &mut esc_of2, usize::MAX, &mut grid2);
            }
            // D5: an end left on today's ring whose front was clear before the pass keeps it: an extension that now
            // cuts that front is removed (until nothing changes)
            loop {
                let mut gone: Vec<usize> = Vec::new();
                for &i in &zorder {
                    if !front_clear[i] || has(&zx, i) {
                        continue;
                    }
                    let e = &escs[i];
                    let li = li_of(e);
                    let (Some(opt), Some((n, p))) = (e.opt[li], e.end) else { continue };
                    let u = outward(lat, n).unwrap_or((0, 0));
                    let b = Pt::new(p.x + u.0 * 2 * g, p.y + u.1 * 2 * g);
                    sc2.calls += 1;
                    for c in chk.legal_segment(opt, arr.layers[li], p, b, e.net) {
                        if let Conflict::Routed(id, _) = c {
                            let o = esc_of2.get(id as usize).copied().unwrap_or(NONE);
                            if o != NONE && !gone.contains(&(o as usize)) {
                                gone.push(o as usize);
                            }
                        }
                    }
                }
                if gone.is_empty() {
                    break;
                }
                for j in gone {
                    if has(&zx, j) {
                        ripup_z(chk, zx[j].as_mut().unwrap(), &mut esc_of2, &mut grid2);
                        zx[j].as_mut().unwrap().why = "peeled";
                        out.peeled += 1;
                    }
                }
            }
            // D6: relation 8 again; an extension among the killers of a relief with too few spokes is removed
            if chk.board.rules.sev.thermal && !chk.board.thermals.is_empty() {
                let mut gone: Vec<usize> = Vec::new();
                for st in chk.thermal_status() {
                    let th = &chk.board.thermals[st.idx];
                    if st.fill + st.island == 0 || st.fill >= th.min_spokes {
                        continue;
                    }
                    let mut n = st.fill + st.manual;
                    if n == 0 {
                        n = st.island;
                    }
                    if n >= th.min_spokes {
                        continue;
                    }
                    for &k in &st.killers {
                        let o = esc_of2.get(k as usize).copied().unwrap_or(NONE);
                        if o != NONE && !gone.contains(&(o as usize)) {
                            gone.push(o as usize);
                        }
                    }
                }
                for j in gone {
                    if has(&zx, j) {
                        ripup_z(chk, zx[j].as_mut().unwrap(), &mut esc_of2, &mut grid2);
                        zx[j].as_mut().unwrap().why = "thermal";
                        out.thermal += 1;
                    }
                }
            }
            drop(astar2);
        }
        for &i in &zorder {
            if let Some(x) = &zx[i] {
                if x.items.is_empty() {
                    ring_why[i] = x.why;
                }
            }
        }
    }
    // ---- the ends and the audit of their corridors against everything now in the checker (report only)
    for &i in &zorder {
        let e = &escs[i];
        let li = li_of(e);
        let (Some(opt), Some((n, p))) = (e.opt[li], e.end) else { continue };
        let layer = arr.layers[li];
        let band = {
            let pr = &chk.board.profiles[opt as usize];
            (pr.width + 1) / 2 + pr.clr
        };
        let zend = match zx[i].as_ref() {
            Some(x) if !x.items.is_empty() => {
                let f = x.path.as_ref().unwrap();
                let n2 = *f.nodes.last().unwrap();
                let pos = lat2.node_pos(n2);
                let class = f.tgt_tag as u8;
                let u = outward(&lat2, n2).unwrap_or((0, 0));
                // Z5: the centre probe of its class (a sibling ending beside it at board spacing touches the lateral
                // probes' first steps by design, D9, and is not a cut)
                let pr = corridor(pos, u, if class == 1 { a1 } else { a2 }, p3 / 2);
                sc2.calls += 1;
                let ok = chk.legal_segment(opt, layer, pr[0].0, pr[0].1, e.net).is_empty();
                ZEnd { class, why: "-", pos, len: x.len, side: side_char(Some(u)), audit_ok: ok, corr: pr[0], band }
            }
            _ => {
                let u = outward(lat, n).unwrap_or((0, 0));
                let b = Pt::new(p.x + u.0 * 2 * g, p.y + u.1 * 2 * g);
                sc2.calls += 1;
                let ok = chk.legal_segment(opt, layer, p, b, e.net).is_empty();
                ZEnd { class: 0, why: ring_why[i], pos: p, len: 0, side: side_char(Some(u)), audit_ok: ok, corr: (p, b), band }
            }
        };
        out.ends[i] = Some(zend);
    }
    out.work = work2(exact2, &sc2);
    out
}

pub fn run_array(chk: &mut Checker, arr: &PArray, work_share: u64, deadline: Instant, rep: &mut String, ho: &mut Handover) -> ArrayStat {
    let t0 = Instant::now();
    let n_pre = arr.vias.iter().filter(|v| v.pre).count();
    let mut st = ArrayStat { aid: arr.aid, escapes: arr.escs.len(), vias_planned: arr.vias.len() - n_pre, pre_vias: n_pre, ..Default::default() };
    // ------------------------------------------------------------------ 1. fixed vias and stubs
    let mut via_ok: HashMap<i64, bool> = HashMap::new();
    let mut via_items: HashMap<i64, Vec<ItemId>> = HashMap::new();
    for v in &arr.vias {
        if v.pre {
            // PREVIA: the site is a via of the copper so far; it stands or it does not, nothing is added
            via_ok.insert(v.vid, pre_via_at(chk, v.net, v.p));
            via_items.insert(v.vid, Vec::new());
            continue;
        }
        let mut ids = Vec::new();
        let mut ok = true;
        for &sid in &v.spans {
            // VIPNOFIT: a VIAIN via's through-span object takes the VIPIN padstack (checker's grant: centred on its ball)
            let vp = match v.pad {
                Some((d, h)) if d > 0 && chk.board.spans.get(sid as usize).is_some_and(|s| s.kind == crate::board::SpanKind::Through) => Some((d, h)),
                _ => None,
            };
            let cf = match vp {
                Some((d, h)) => chk.legal_via_pad(sid, v.p, v.net, d, h),
                None => chk.legal_via(0, sid, v.p, v.net),
            };
            if !cf.is_empty() {
                dbg(&format!("via {} net {} span {} at ({}, {}): {:?}", v.vid, v.net, sid, v.p.x, v.p.y, &cf[..cf.len().min(4)]));
                ok = false;
                break;
            }
            let added = match vp {
                Some((d, h)) => chk.add_via_pad(sid, v.p, v.net, d, h, "F"),
                None => chk.add_via(sid, v.p, v.net, "F"),
            };
            match added {
                Some(id) => ids.push(id),
                None => {
                    ok = false;
                    break;
                }
            }
        }
        if !ok {
            for id in ids.drain(..) {
                chk.remove(id);
            }
        }
        via_ok.insert(v.vid, ok);
        via_items.insert(v.vid, ids);
    }
    let mut esc_dead: HashMap<i64, &'static str> = HashMap::new();
    let mut via_used: HashMap<i64, usize> = HashMap::new();
    let mut stub_fail_vid: HashMap<i64, usize> = HashMap::new();
    for s in &arr.stubs {
        if s.vid >= 0 && !via_ok.get(&s.vid).copied().unwrap_or(false) {
            if s.eid >= 0 {
                esc_dead.insert(s.eid, "via");
            }
            continue;
        }
        if s.eid >= 0 && esc_dead.contains_key(&s.eid) {
            continue;
        }
        let opt = chk.board.default_profile(s.net, s.layer);
        let r = match opt {
            Some(opt) if is_octi(s.a, s.b) => seg_eval(chk, s.net, s.layer, opt, s.a, s.b, &[], NONE).map(|(p, _)| (p, opt)),
            _ => None,
        };
        match r {
            Some((pid, opt)) => {
                chk.add_segment(pid, s.layer, s.a, s.b, s.net, if pid == opt { "F" } else { "FN" });
                if s.vid >= 0 {
                    *via_used.entry(s.vid).or_insert(0) += 1;
                }
            }
            None => {
                dbg(&format!("stub vid {} eid {} net {} ({}, {})-({}, {}) failed", s.vid, s.eid, s.net, s.a.x, s.a.y, s.b.x, s.b.y));
                if std::env::var_os("PCBR_ESC_DIAG").is_some() {
                    let cf = opt.map(|o| chk.legal_segment(o, s.layer, s.a, s.b, s.net)).unwrap_or_default();
                    eprintln!("STUBFAIL {} vid {} eid {} net {} layer {} ({}, {})-({}, {}) opt {:?} conflicts {:?}", arr.aid, s.vid, s.eid, s.net, s.layer, s.a.x, s.a.y, s.b.x, s.b.y, opt, &cf[..cf.len().min(4)]);
                }
                st.stubs_failed += 1;
                if s.eid >= 0 {
                    esc_dead.insert(s.eid, "stub");
                }
                if s.vid >= 0 {
                    *stub_fail_vid.entry(s.vid).or_insert(0) += 1;
                }
            }
        }
    }
    // vias whose every stub failed and that no escape starts from are removed again (a PREVIA site has no items of
    // this run: it is only reported failed, the standing via stays)
    let esc_vias: std::collections::HashSet<i64> = arr.escs.iter().filter(|e| !esc_dead.contains_key(&e.eid)).map(|e| e.vid).collect();
    let has_stubs: std::collections::HashSet<i64> = arr.stubs.iter().map(|s| s.vid).collect();
    for v in &arr.vias {
        if via_ok[&v.vid] && has_stubs.contains(&v.vid) && via_used.get(&v.vid).copied().unwrap_or(0) == 0 && !esc_vias.contains(&v.vid) {
            for id in via_items.get_mut(&v.vid).unwrap().drain(..) {
                chk.remove(id);
            }
            via_ok.insert(v.vid, false);
        }
    }
    for v in &arr.vias {
        if v.pad.is_some() {
            st.vip_vias += 1;
        }
        if via_ok[&v.vid] {
            if v.pre {
                st.pre_vias_ok += 1;
            } else {
                st.vias_placed += 1;
                st.via_objects += v.spans.len();
                if v.pad.is_some() {
                    st.vip_vias_ok += 1;
                }
            }
        }
        let _ = writeln!(rep, "VIA {} {} {}", arr.aid, v.vid, if via_ok[&v.vid] { "ok" } else { "fail" });
    }
    for &(vid, pad) in &arr.planes {
        // a plane pin is served when its via stands and its stub went in (stubs of a shared via are per pin)
        if via_ok.get(&vid).copied().unwrap_or(false) && stub_fail_vid.get(&vid).copied().unwrap_or(0) == 0 {
            ho.lines.push(format!("SERVED {}", pad));
        } else {
            ho.lines.push(format!("NOESC {} plane-via", pad));
        }
    }
    // ------------------------------------------------------------------ 2. lattice
    let g = arr.pitch;
    let ceil_div = |a: i64, b: i64| -((-a).div_euclid(b));
    let (x0, y0, x1, y1) = arr.bx;
    let ixa = ceil_div(x0 - arr.o.x, g);
    let ixb = (x1 - arr.o.x).div_euclid(g);
    let iya = ceil_div(y0 - arr.o.y, g);
    let iyb = (y1 - arr.o.y).div_euclid(g);
    let nl = arr.layers.len().max(1);
    let lat = Lattice {
        origin: Pt::new(arr.o.x + (ixa - 1) * g, arr.o.y + (iya - 1) * g),
        pitch: g,
        nx: (ixb - ixa + 3).max(3) as u32,
        ny: (iyb - iya + 3).max(3) as u32,
        nl: nl as u8,
    };
    st.nodes = lat.len();
    let (nx, ny) = (lat.nx, lat.ny);
    let is_ring = |n: u32| outward(&lat, n).is_some();
    let mut lcost = vec![0.0f32; nl];
    for &(l, c) in &arr.lcost {
        if let Some(li) = arr.layers.iter().position(|&x| x == l) {
            lcost[li] = c;
        }
    }
    let reach = chk.board.max_clr + 2_000;
    let mut grid = NegGrid::new(&lat, reach + 2 * chk.board.max_clr);
    let mut blocked: Vec<(usize, Pt, Pt, i64, i64)> = Vec::new();
    // ------------------------------------------------------------------ 3. escapes
    let mut esc_of: Vec<u32> = vec![NONE; chk.routed.id_bound()];
    let mut escs: Vec<Esc> = Vec::with_capacity(arr.escs.len());
    for (pi, pe) in arr.escs.iter().enumerate() {
        let mut e = Esc {
            pi,
            li: 0,
            path: None,
            exit: pe.exit,
            net: pe.net,
            lis: Vec::new(),
            pref_li: usize::MAX,
            cands: Vec::new(),
            opt: vec![None; nl],
            items: Vec::new(),
            item_nodes: Vec::new(),
            routed: false,
            failed: None,
            layer: None,
            end: None,
            len: 0,
            trivial: false,
            own: HashMap::new(),
            side_t: arr.dside.get(&pe.eid).copied(),
        };
        if let Some(r) = esc_dead.get(&pe.eid) {
            e.failed = Some(r);
            escs.push(e);
            continue;
        }
        if pe.vid >= 0 && !via_ok.get(&pe.vid).copied().unwrap_or(false) {
            e.failed = Some("via");
            escs.push(e);
            continue;
        }
        for &l in &pe.layers {
            let Some(li) = arr.layers.iter().position(|&x| x == l) else { continue };
            let Some(opt) = chk.board.default_profile(pe.net, l) else { continue };
            e.opt[li] = Some(opt);
            e.lis.push(li);
            if l == pe.pref {
                e.pref_li = li;
            }
            e.cands.extend(access(chk, &lat, li, l, pe.net, opt, pe.p, &esc_of));
        }
        if e.pref_li == usize::MAX {
            e.pref_li = e.lis.first().copied().unwrap_or(0);
        }
        if e.cands.is_empty() {
            e.failed = Some("access");
        } else if let Some(c) = e.cands.iter().find(|c| is_ring(c.node) && c.segs.is_empty()) {
            e.trivial = true;
            e.routed = true;
            e.layer = Some(arr.layers[c.li]);
            e.end = Some((c.node, lat.node_pos(c.node)));
        }
        escs.push(e);
    }
    // targets: ring nodes from which one outward move of the class profile is legal (statics, fixed copper)
    let mut sc = StaticCache::new();
    let box_bb = BBox { x0, y0, x1, y1 };
    let mut probes: HashMap<NetId, Option<NetId>> = HashMap::new();
    for e in &escs {
        if !probes.contains_key(&e.net) {
            let cls = chk.board.nets[e.net as usize].cls;
            let p = sc.probe_net(chk, cls, &box_bb);
            probes.insert(e.net, p);
        }
    }
    let mut tg: Vec<Vec<(u32, u32)>> = vec![Vec::new(); nl];
    // per layer: the ring nodes whose outward move is statically legal for at least one escape profile of this layer
    for li in 0..nl {
        let layer = arr.layers[li];
        let mut profs: Vec<(ProfId, NetId)> = Vec::new();
        for e in &escs {
            if let Some(p) = e.opt[li] {
                if !profs.iter().any(|x| x.0 == p) {
                    profs.push((p, e.net));
                }
            }
        }
        for iy in 0..ny {
            for ix in 0..nx {
                let n = lat.node(li as LayerId, ix, iy);
                let Some((dx, dy)) = outward(&lat, n) else { continue };
                let a = lat.node_pos(n);
                let b = Pt::new(a.x + dx * 2 * g, a.y + dy * 2 * g);
                // free for every escape, or blocked only by one escape net's own copper (a pad reaching past the
                // box): then a target for that net only
                let mut any = false;
                let mut owner = NONE;
                let mut mixed = false;
                for &(p, net) in &profs {
                    let probe = probes.get(&net).copied().flatten().unwrap_or(net);
                    let s = sc.eval(chk, p, layer, a, b, probe, &esc_of);
                    if s == S_FREE {
                        any = true;
                    } else if s != S_HARD {
                        let o = s - 1;
                        if owner == NONE {
                            owner = o;
                        } else if owner != o {
                            mixed = true;
                        }
                    }
                }
                if any {
                    tg[li].push((n, NONE));
                } else if owner != NONE && !mixed && escs.iter().any(|e| e.net == owner && e.opt[li].is_some()) {
                    tg[li].push((n, owner));
                }
            }
        }
    }
    // order: deepest pins first
    let depth = |p: Pt| (p.x - x0).min(x1 - p.x).min(p.y - y0).min(y1 - p.y);
    let mut order: Vec<usize> = (0..escs.len()).filter(|&i| escs[i].failed.is_none() && !escs[i].trivial).collect();
    order.sort_by_key(|&i| (-depth(arr.escs[i].p), i));
    let mut rank = vec![0usize; escs.len()];
    for (r, &i) in order.iter().enumerate() {
        rank[i] = r;
    }
    dbg(&format!(
        "array {} fixed copper: vias {}/{} stubs_failed={} lattice {}x{}x{} pitch {} escapes {} targets {} t={:.2}s",
        arr.aid,
        via_ok.values().filter(|v| **v).count(),
        arr.vias.len(),
        st.stubs_failed,
        lat.nx,
        lat.ny,
        lat.nl,
        g,
        order.len(),
        tg.iter().map(|v| v.len()).sum::<usize>(),
        t0.elapsed().as_secs_f64()
    ));
    let dir_states = lat.len() <= 1_500_000;
    let mut astar = Astar::new(lat.len(), dir_states);
    let mut hist = vec![0.0f32; lat.len()];
    let max_pops = (40 * (nx as usize + ny as usize) * 4).clamp(20_000, 400_000);
    let mut pres = 0.5f32;
    let hfac = 0.6f32;
    let mut exact = 0u64;
    let mut bufv: Vec<ItemId> = Vec::new();
    // SIDE (PCBR_S1E_DEST, D3): the array box centre and the cost of ending off the facing arc, lattice pitches; only
    // with a DZONE record of cside > 0 (the escapes without a DSIDE record search as today)
    let side_cfg: Option<(Pt, f32)> = match &arr.dzone {
        Some(z) if z.cside > 0 => Some((Pt::new((x0 + x1) / 2, (y0 + y1) / 2), z.cside as f32 / g as f32)),
        _ => None,
    };
    macro_rules! cx {
        () => {
            Ctx { lat: &lat, layers: &arr.layers, lcost: &lcost, targets: &tg, hist: &hist, max_pops, grid: &grid, blocked: &blocked, forbid: &[], side: side_cfg }
        };
        ($mp:expr, $fb:expr) => {
            Ctx { lat: &lat, layers: &arr.layers, lcost: &lcost, targets: &tg, hist: &hist, max_pops: $mp, grid: &grid, blocked: &blocked, forbid: $fb, side: side_cfg }
        };
    }
    // PCBR_ESC_BIGPOPS=1 (off by default): a strict last try or a repair search that finds nothing within the search
    // budget is tried once more with 8x the budget (H18 IC3: a 5.7 mm path needs 100 k pops of 58 k)
    let big_pops = std::env::var("PCBR_ESC_BIGPOPS").map(|v| v == "1").unwrap_or(false);
    let max_pops_big = (max_pops * 8).min(2_000_000);
    // PCBR_ESC_REPAIR2=1 (off by default): the local repair tries up to three paths for the pin, and a displaced
    // escape that finds no strict path may itself displace up to two more (never the pin or the escapes already put
    // back)
    let repair2 = std::env::var("PCBR_ESC_REPAIR2").map(|v| v == "1").unwrap_or(false);
    // ------------------------------------------------------------------ 4. negotiation
    for &i in &order {
        let probe = probes.get(&escs[i].net).copied().flatten();
        let f = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, pres, false, &mut exact);
        st.searches += 1;
        match f {
            Some(f) => commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid),
            None => escs[i].failed = Some("route"),
        }
    }
    let work_of = |exact: u64, sc: &StaticCache| exact + STATIC_WORK * sc.calls;
    let soft_w = {
        let w = work_of(exact, &sc);
        w + work_share.saturating_sub(w) * 3 / 4
    };
    let max_it = 60usize;
    for it in 0..max_it {
        let mut bad: Vec<usize> = Vec::new();
        for &i in &order {
            if !escs[i].routed || escs[i].items.is_empty() {
                continue;
            }
            let (part, items) = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv);
            if !part.is_empty() {
                for j in items {
                    for &n in &escs[i].item_nodes[j] {
                        hist[n as usize] += hfac;
                    }
                }
                bad.push(i);
            }
        }
        st.iters = it + 1;
        if it < 3 || it % 10 == 9 || bad.is_empty() {
            dbg(&format!("array {} iter {}: {} escapes in conflict, pres {:.2}, t={:.2}s", arr.aid, it, bad.len(), pres, t0.elapsed().as_secs_f64()));
        }
        if bad.is_empty() || work_of(exact, &sc) > soft_w {
            break;
        }
        if Instant::now() > deadline {
            st.wall_stop = true;
            break;
        }
        pres = (pres * 1.5).min(200.0);
        // every 4th iteration every routed escape is re-searched (lets uncontested escapes make room)
        let mut redo: Vec<usize> = if it % 4 == 3 { order.iter().copied().filter(|&i| escs[i].routed && !escs[i].items.is_empty()).collect() } else { bad };
        redo.sort_by_key(|&i| rank[i]);
        for &i in &redo {
            ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
            let probe = probes.get(&escs[i].net).copied().flatten();
            let f = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, pres, false, &mut exact);
            st.searches += 1;
            match f {
                Some(f) => commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid),
                None => escs[i].failed = Some("route"),
            }
        }
    }
    // ------------------------------------------------------------------ 5. strict clean-up
    let mut guard = 0usize;
    loop {
        guard += 1;
        if guard > 3 * escs.len() + 10 {
            break;
        }
        let mut worst: Option<(usize, usize)> = None;
        for &i in &order {
            if !escs[i].routed || escs[i].items.is_empty() {
                continue;
            }
            let (part, _) = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv);
            if !part.is_empty() {
                let key = (part.len(), rank[i]);
                if worst.map(|(a, b)| key > (a, rank[b])).unwrap_or(true) {
                    worst = Some((part.len(), i));
                }
            }
        }
        let Some((_, i)) = worst else { break };
        ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
        let probe = probes.get(&escs[i].net).copied().flatten();
        let f = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, 0.0, true, &mut exact);
        st.searches += 1;
        match f {
            Some(f) => commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid),
            None => escs[i].failed = Some("congestion"),
        }
    }
    // whatever still conflicts is ripped up and reported failed
    for &i in &order {
        if !escs[i].routed || escs[i].items.is_empty() {
            continue;
        }
        let (part, _) = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv);
        if !part.is_empty() {
            ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
            escs[i].failed = Some("congestion");
        }
    }
    // a pin that failed gets one strict try against the final copper
    for &i in &order {
        if escs[i].routed || !matches!(escs[i].failed, Some("route") | Some("congestion")) {
            continue;
        }
        let probe = probes.get(&escs[i].net).copied().flatten();
        let mut f = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, 0.0, true, &mut exact);
        st.searches += 1;
        if f.is_none() && big_pops && work_of(exact, &sc) <= work_share {
            f = search_one(chk, &cx!(max_pops_big, &[]), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, 0.0, true, &mut exact);
            st.searches += 1;
        }
        if let Some(f) = f {
            escs[i].failed = None;
            commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid);
        }
    }
    // local repair, version 2 (PCBR_ESC_REPAIR2): a pin still failed takes a path through at most 3 other escapes
    // (presence factor 8, else 2, else 32); those are lifted and re-searched strictly around it. One that finds no
    // strict path takes a path through at most 2 further escapes (the pin and the escapes already put back are
    // hard for it), which are lifted and re-searched in turn; at most 6 lifted in all. If any of this fails,
    // everything goes back as it was.
    let diag = std::env::var_os("PCBR_ESC_DIAG").is_some();
    for &i in if repair2 { &order[..] } else { &order[..0] } {
        if escs[i].routed || !matches!(escs[i].failed, Some("route") | Some("congestion")) {
            continue;
        }
        if work_of(exact, &sc) > work_share {
            break;
        }
        if Instant::now() > deadline {
            st.wall_stop = true;
            break;
        }
        let probe = probes.get(&escs[i].net).copied().flatten();
        for &pf in &[8.0f32, 2.0, 32.0] {
            let mut f = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, pf, false, &mut exact);
            st.searches += 1;
            if f.is_none() && big_pops {
                f = search_one(chk, &cx!(max_pops_big, &[]), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, pf, false, &mut exact);
                st.searches += 1;
            }
            let Some(f) = f else {
                if diag {
                    eprintln!("REPAIR2 {} {} nopath", arr.aid, arr.escs[i].eid);
                }
                break;
            };
            commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid);
            let (part, _) = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv);
            if part.is_empty() {
                escs[i].failed = None;
                break;
            }
            if part.len() > 3 || part.iter().any(|&o| escs[o as usize].path.is_none()) {
                ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
                continue;
            }
            // lifted escapes with their old paths; escapes committed during this attempt
            let mut saved: Vec<(usize, Found)> = part.iter().map(|&o| (o as usize, escs[o as usize].path.clone().unwrap())).collect();
            let mut touched: Vec<usize> = vec![i];
            for &(o, _) in &saved {
                ripup(chk, &mut escs[o], &mut esc_of, &mut grid);
            }
            let mut ok = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv).0.is_empty();
            let mut placed: Vec<usize> = vec![i];
            let mut queue: Vec<usize> = saved.iter().map(|x| x.0).collect();
            let mut qi = 0;
            while ok && qi < queue.len() {
                let o = queue[qi];
                qi += 1;
                let probe_o = probes.get(&escs[o].net).copied().flatten();
                let f2 = search_one(chk, &cx!(), &mut escs[o], o as u32, &esc_of, &mut astar, &mut sc, probe_o, 0.0, true, &mut exact);
                st.searches += 1;
                if let Some(f2) = f2 {
                    commit(chk, &lat, &arr.layers, &mut escs[o], o as u32, &f2, &mut esc_of, NEG_RUN, &mut grid);
                    touched.push(o);
                    placed.push(o);
                    continue;
                }
                // second level: o goes through at most 2 escapes that are neither the pin nor already put back
                let f3 = if saved.len() < 6 {
                    search_one(chk, &cx!(max_pops, &placed), &mut escs[o], o as u32, &esc_of, &mut astar, &mut sc, probe_o, 8.0, false, &mut exact)
                } else {
                    None
                };
                st.searches += 1;
                let Some(f3) = f3 else {
                    ok = false;
                    break;
                };
                commit(chk, &lat, &arr.layers, &mut escs[o], o as u32, &f3, &mut esc_of, NEG_RUN, &mut grid);
                touched.push(o);
                let (p2, _) = conflicts_of(chk, &escs[o], o as u32, &esc_of, reach, &mut bufv);
                if p2.len() > 2
                    || saved.len() + p2.len() > 6
                    || p2.iter().any(|&x| placed.contains(&(x as usize)) || escs[x as usize].path.is_none())
                {
                    ok = false;
                    break;
                }
                for &x in &p2 {
                    let x = x as usize;
                    saved.push((x, escs[x].path.clone().unwrap()));
                    ripup(chk, &mut escs[x], &mut esc_of, &mut grid);
                    queue.push(x);
                }
                if !conflicts_of(chk, &escs[o], o as u32, &esc_of, reach, &mut bufv).0.is_empty() {
                    ok = false;
                    break;
                }
                placed.push(o);
            }
            if diag {
                let ids: Vec<i64> = saved.iter().map(|x| arr.escs[x.0].eid).collect();
                eprintln!("REPAIR2 {} {} pres {} lifted {:?} {}", arr.aid, arr.escs[i].eid, pf, ids, if ok { "ok" } else { "fail" });
            }
            if ok {
                escs[i].failed = None;
                st.repaired += 1;
                break;
            }
            // back as it was: lift everything committed in this attempt, put the lifted escapes' old paths back
            for &o in &touched {
                if escs[o].routed {
                    ripup(chk, &mut escs[o], &mut esc_of, &mut grid);
                }
            }
            for (o, f0) in &saved {
                if escs[*o].routed {
                    ripup(chk, &mut escs[*o], &mut esc_of, &mut grid);
                }
                commit(chk, &lat, &arr.layers, &mut escs[*o], *o as u32, f0, &mut esc_of, NEG_RUN, &mut grid);
            }
            if work_of(exact, &sc) > work_share {
                break;
            }
        }
    }
    // local repair: a pin still failed takes its cheapest path through other escapes (at most 3 of them), those
    // escapes are re-searched strictly around it; if one of them finds no path, everything goes back as it was
    for &i in if repair2 { &order[..0] } else { &order[..] } {
        if escs[i].routed || !matches!(escs[i].failed, Some("route") | Some("congestion")) {
            continue;
        }
        if work_of(exact, &sc) > work_share {
            break;
        }
        if Instant::now() > deadline {
            st.wall_stop = true;
            break;
        }
        let probe = probes.get(&escs[i].net).copied().flatten();
        let diag = std::env::var_os("PCBR_ESC_DIAG").is_some();
        let eid_of = |o: usize| arr.escs[o].eid;   // escs[k].pi == k
        let Some(f) = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, 8.0, false, &mut exact) else {
            if diag {
                eprintln!("REPAIR {} {} nopath", arr.aid, eid_of(i));
            }
            continue;
        };
        st.searches += 1;
        commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid);
        let (part, _) = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv);
        if part.is_empty() {
            escs[i].failed = None;
            continue;
        }
        let saved: Vec<(usize, Found)> = part.iter().filter_map(|&o| escs[o as usize].path.clone().map(|f| (o as usize, f))).collect();
        if diag {
            let ids: Vec<i64> = part.iter().map(|&o| eid_of(o as usize)).collect();
            eprintln!("REPAIR {} {} part {:?} saved {}", arr.aid, eid_of(i), ids, saved.len());
        }
        if part.len() > 3 || saved.len() != part.len() {
            ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
            continue;
        }
        for &(o, _) in &saved {
            ripup(chk, &mut escs[o], &mut esc_of, &mut grid);
        }
        let mut redone: Vec<usize> = Vec::new();
        let mut ok = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv).0.is_empty();
        if ok {
            for &(o, _) in &saved {
                let probe = probes.get(&escs[o].net).copied().flatten();
                let f2 = search_one(chk, &cx!(), &mut escs[o], o as u32, &esc_of, &mut astar, &mut sc, probe, 0.0, true, &mut exact);
                st.searches += 1;
                match f2 {
                    Some(f2) => {
                        commit(chk, &lat, &arr.layers, &mut escs[o], o as u32, &f2, &mut esc_of, NEG_RUN, &mut grid);
                        redone.push(o);
                    }
                    None => {
                        if diag {
                            eprintln!("REPAIR {} {} displaced {} finds no strict path", arr.aid, eid_of(i), eid_of(o));
                        }
                        ok = false;
                        break;
                    }
                }
            }
        } else if diag {
            eprintln!("REPAIR {} {} still conflicts after the displaced are lifted", arr.aid, eid_of(i));
        }
        if ok {
            escs[i].failed = None;
            st.repaired += 1;
        } else {
            for &o in &redone {
                ripup(chk, &mut escs[o], &mut esc_of, &mut grid);
            }
            ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
            for (o, f0) in &saved {
                commit(chk, &lat, &arr.layers, &mut escs[*o], *o as u32, f0, &mut esc_of, NEG_RUN, &mut grid);
            }
        }
    }
    // relation 8: an escape of this array that starves a thermal relief (KiCad 9's starved_thermal: the fill keeps
    // 1..min-1 spokes) is searched again with that relief's spokes as obstacles; failing that it is left out
    if chk.board.rules.sev.thermal && !chk.board.thermals.is_empty() {
        for _round in 0..3 {
            let mut redo: Vec<usize> = Vec::new();
            for st in chk.thermal_status() {
                let th = &chk.board.thermals[st.idx];
                if st.fill + st.island == 0 || st.fill >= th.min_spokes {
                    continue;
                }
                let mut n = st.fill + st.manual;
                if n == 0 {
                    n = st.island;
                }
                if n >= th.min_spokes {
                    continue;
                }
                let mine: Vec<usize> = st.killers.iter().filter_map(|&k| {
                    let o = esc_of.get(k as usize).copied().unwrap_or(NONE);
                    if o == NONE { None } else { Some(o as usize) }
                }).collect();
                if mine.is_empty() {
                    continue;
                }
                let zc = chk.board.zones.get(th.zone as usize).map(|z| z.clr).unwrap_or(0);
                if let Some(li) = arr.layers.iter().position(|&l| l == th.layer) {
                    for sp in &th.spokes {
                        blocked.push((li, sp.c, sp.t, (th.spoke_w + 1) / 2, zc));
                    }
                }
                for o in mine {
                    if !redo.contains(&o) {
                        redo.push(o);
                    }
                }
            }
            if redo.is_empty() {
                break;
            }
            for &i in &redo {
                ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
            }
            for &i in &redo {
                let probe = probes.get(&escs[i].net).copied().flatten();
                let f = search_one(chk, &cx!(), &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, 0.0, true, &mut exact);
                st.searches += 1;
                match f {
                    Some(f) => commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid),
                    None => escs[i].failed = Some("thermal"),
                }
            }
        }
    }
    // diagnostic (PCBR_ESC_DIAG): for each failed escape, is there a path when the other escapes do not count?
    if std::env::var_os("PCBR_ESC_DIAG").is_some() {
        for &i in &order {
            if escs[i].routed || escs[i].failed.is_none() {
                continue;
            }
            let why = escs[i].failed.unwrap_or("-");
            let pe = &arr.escs[escs[i].pi];
            let ncand = escs[i].cands.len();
            let probe = probes.get(&escs[i].net).copied().flatten();
            let mut res = String::new();
            for (k, mp) in [(0, max_pops), (1, 4_000_000usize)] {
                let cxd = Ctx { lat: &lat, layers: &arr.layers, lcost: &lcost, targets: &tg, hist: &hist, max_pops: mp, grid: &grid, blocked: &blocked, forbid: &[], side: side_cfg };
                let f = search_one(chk, &cxd, &mut escs[i], i as u32, &esc_of, &mut astar, &mut sc, probe, 0.001, false, &mut exact);
                match f {
                    Some(f) => {
                        commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, NEG_RUN, &mut grid);
                        let (part, _) = conflicts_of(chk, &escs[i], i as u32, &esc_of, reach, &mut bufv);
                        let li = escs[i].li;
                        let ln = escs[i].len;
                        ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
                        let pe_ids: Vec<i64> = part.iter().map(|&o| arr.escs[escs[o as usize].pi].eid).collect();
                        let _ = write!(res, " pops{}=path ({} pops of {}) layer {} len {} crosses {:?}", k, f.pops, mp, arr.layers[li], ln, pe_ids);
                        break;
                    }
                    None => {
                        let _ = write!(res, " pops{}=none", k);
                    }
                }
            }
            escs[i].failed = Some(why);
            eprintln!("DIAG {} {} net {} pad {} ({}, {}) {} cands {}{}", arr.aid, pe.eid, pe.net, pe.pad, pe.p.x, pe.p.y, why, ncand, res);
        }
    }
    // maximal straight runs for the output (negotiation keeps short pieces: small boxes in the routed index)
    for &i in &order {
        if !escs[i].routed || escs[i].failed.is_some() {
            continue;
        }
        let Some(f) = escs[i].path.clone() else { continue };
        ripup(chk, &mut escs[i], &mut esc_of, &mut grid);
        commit(chk, &lat, &arr.layers, &mut escs[i], i as u32, &f, &mut esc_of, usize::MAX, &mut grid);
    }
    // today's work clock ends here: pass Z counts on its own (D7, `zone_work=`), so `work=` and the shares of the arrays
    // after this one are today's
    st.static_calls = sc.calls;
    st.exact_calls = exact;
    st.work = work_of(exact, &sc);
    st.pops = astar.total_pops;
    // ------------------------------------------------------------------ 5b. pass Z (PCBR_S1E_DEST, D1)
    let zo: Option<ZoneOut> = match &arr.dzone {
        Some(z) => {
            // D18: today's search buffers go before pass Z allocates its own
            drop(astar);
            drop(hist);
            Some(zone_pass(chk, arr, z, &lat, &escs, &order, &probes, &blocked, work_share / 10, deadline, &mut st.wall_stop))
        }
        None => None,
    };
    // ------------------------------------------------------------------ 6. report and hand-over
    let (bpx, bpy) = arr.ball_pitch;
    ho.lines.push(format!("ARRAY {} {} {} {} {} {} {}", arr.fid, x0, y0, x1, y1, bpx, bpy));
    let mut slots: Vec<(char, i64, String)> = Vec::new();
    // DEST counts: [zone1, zone2, ring] per (layer, side); side on / off / none; audit cuts; ring ends by reason
    let mut dsplit: std::collections::BTreeMap<(i64, char), [usize; 3]> = std::collections::BTreeMap::new();
    let (mut side_on, mut side_off, mut side_none, mut audit_cut) = (0usize, 0usize, 0usize, 0usize);
    let mut ring_why: std::collections::BTreeMap<&'static str, usize> = std::collections::BTreeMap::new();
    for (ei, e) in escs.iter().enumerate() {
        let pe = &arr.escs[e.pi];
        if e.routed && e.failed.is_none() {
            st.ok += 1;
            let layer = e.layer.map(|l| l as i64).unwrap_or(-1);
            let zend = zo.as_ref().and_then(|z| z.ends[ei].as_ref());
            let ext = zend.map(|z| z.class > 0).unwrap_or(false);
            let len = e.len + zend.map(|z| z.len).unwrap_or(0);
            let _ = writeln!(rep, "ESC {} {} ok {} {}", arr.aid, pe.eid, layer, len);
            if let Some((n, p)) = e.end {
                let (p, side) = if ext {
                    let z = zend.unwrap();
                    (z.pos, z.side)
                } else {
                    (p, side_char(outward(&lat, n)))
                };
                let along = if side == 'N' || side == 'S' { p.x } else { p.y };
                slots.push((side, along, format!("{} {} {} {} {} {}", pe.pad, pe.net, layer, p.x, p.y, arr.fid)));
                if let Some(z) = zend {
                    let arc = match (side_cfg, e.side_t) {
                        (Some((c, _)), Some(t)) => {
                            if on_arc(c, t, p) {
                                side_on += 1;
                                "on"
                            } else {
                                side_off += 1;
                                "off"
                            }
                        }
                        _ => {
                            side_none += 1;
                            "none"
                        }
                    };
                    if !z.audit_ok {
                        audit_cut += 1;
                    }
                    dsplit.entry((layer, side)).or_insert([0; 3])[if z.class == 0 { 2 } else { z.class as usize - 1 }] += 1;
                    if z.class == 0 {
                        *ring_why.entry(z.why).or_insert(0) += 1;
                    }
                    let _ = writeln!(
                        rep,
                        "DEND {} {} {} {} {} {} {} {} {} {} {} {} {}",
                        arr.aid,
                        pe.eid,
                        pe.pad,
                        match z.class {
                            1 => "zone1",
                            2 => "zone2",
                            _ => "legacy",
                        },
                        side,
                        arc,
                        if z.audit_ok { "ok" } else { "cut" },
                        z.why,
                        p.x,
                        p.y,
                        z.corr.1.x,
                        z.corr.1.y,
                        z.band
                    );
                }
            }
        } else {
            st.failed += 1;
            let why = e.failed.unwrap_or("route");
            let _ = writeln!(rep, "ESC {} {} fail {} 0", arr.aid, pe.eid, why);
            ho.lines.push(format!("NOESC {} {}", pe.pad, why));
        }
    }
    slots.sort();
    let mut order_on_side: HashMap<char, usize> = HashMap::new();
    for (side, _, s) in slots {
        let k = order_on_side.entry(side).or_insert(0);
        ho.lines.push(format!("SLOT {} {} {}", s, side, k));
        *k += 1;
    }
    st.seconds = t0.elapsed().as_secs_f64();
    let _ = write!(
        rep,
        "ARRAY {} escapes={} ok={} failed={} vias_planned={} vias_placed={} via_objects={} stubs_failed={} iters={} searches={} repaired={} static_calls={} exact_calls={} work={} work_share={} wall_stop={} nodes={} seconds={:.3}",
        arr.aid, st.escapes, st.ok, st.failed, st.vias_planned, st.vias_placed, st.via_objects, st.stubs_failed, st.iters, st.searches, st.repaired, st.static_calls, st.exact_calls, st.work, work_share, st.wall_stop as u8, st.nodes, st.seconds
    );
    if st.pre_vias > 0 {
        let _ = write!(rep, " pre_vias={} pre_vias_ok={}", st.pre_vias, st.pre_vias_ok);
    }
    if st.vip_vias > 0 {
        let _ = write!(rep, " vip_vias={} vip_vias_ok={}", st.vip_vias, st.vip_vias_ok);
    }
    if let (Some(z), Some(dz)) = (&zo, &arr.dzone) {
        // DEST (D7: key=value tokens, lists joined by commas, only with a DZONE record)
        let (mut z1, mut z2, mut lg) = (0usize, 0usize, 0usize);
        for v in dsplit.values() {
            z1 += v[0];
            z2 += v[1];
            lg += v[2];
        }
        let split: Vec<String> = dsplit.iter().map(|((l, s), v)| format!("{}{}:{}/{}/{}", l, s, v[0], v[1], v[2])).collect();
        let why: Vec<String> = ring_why.iter().map(|(k, v)| format!("{}:{}", k, v)).collect();
        let _ = write!(
            rep,
            " zone_depth={},{},{},{} zone_nodes={} legacy_nodes={} zone_a1={} zone_a2={} zone_p3={} zone_cside={} zone_ends={} zone2_ends={} legacy_ends={} zone_split={} side_on={} side_off={} side_none={} audit_cut={} zone_peeled={} zone_thermal={} zone_sides_closed={} ring_why={} zone_work={} zone_cap={} zone_stop={} zone_searches={} zone_iters={} pops={}",
            z.depth[0], z.depth[1], z.depth[2], z.depth[3], z.lat2_nodes, st.nodes, z.a1, z.a2, z.p3, dz.cside, z1, z2, lg,
            if split.is_empty() { "-".to_string() } else { split.join(",") },
            side_on, side_off, side_none, audit_cut, z.peeled, z.thermal, z.sides_closed,
            if why.is_empty() { "-".to_string() } else { why.join(",") },
            z.work, z.cap, z.stop as u8, z.searches, z.iters, st.pops
        );
        st.dest = Some([z1, z2, lg, side_on, side_off, side_none, audit_cut, z.peeled, z.thermal]);
        st.zone_work = z.work;
    }
    let _ = writeln!(rep);
    dbg(&format!("array {} done ok={} failed={} t={:.2}s", arr.aid, st.ok, st.failed, st.seconds));
    st
}

// ---------------------------------------------------------------------------------------------- entry points

/// Realise an escape plan on `chk` (pre-routes, if any, already loaded). Writes the report when `report` is given.
/// Returns the routes and the hand-over records (ARRAY / SLOT / SERVED / NOESC lines).
pub fn run_plan_full(chk: &mut Checker, plan_path: &str, report: Option<&str>, opts: &StageOpts) -> Result<(Routes, Handover), String> {
    let t0 = Instant::now();
    let plan = read_plan(plan_path)?;
    dbg(&format!("plan read: {} arrays", plan.arrays.len()));
    if plan.source != 0 && plan.source != chk.board.hash {
        eprintln!("pcbr: warning: escape plan {} was made for another board.pcbr", plan_path);
    }
    apply_viapads(chk, &plan);
    let limit = if opts.time_limit_s > 0.0 { opts.time_limit_s } else { 280.0 };
    let mut rep = String::new();
    let mut ho = Handover::default();
    let total: usize = plan.arrays.iter().map(|a| a.escs.len().max(1)).sum::<usize>().max(1);
    let mut done = 0usize;
    let mut stats = Vec::new();
    // work shares by escape count (deterministic); the wall backstop is twice the stage limit
    let budget = (limit * WORK_PER_S) as u64;
    let mut used_w = 0u64;
    let backstop = t0 + std::time::Duration::from_secs_f64(2.0 * limit);
    for arr in &plan.arrays {
        let left = budget.saturating_sub(used_w).max(WORK_PER_S as u64);
        let share = (left as f64 * arr.escs.len().max(1) as f64 / (total - done).max(1) as f64) as u64;
        let saved = apply_array_viapads(chk, arr);
        let s = run_array(chk, arr, share.max(WORK_PER_S as u64), backstop, &mut rep, &mut ho);
        restore_rows(chk, &saved);
        used_w += s.work;
        done += arr.escs.len().max(1);
        stats.push(s);
    }
    let mut r = chk.to_routes("escape");
    let mut fails: std::collections::BTreeSet<NetId> = std::collections::BTreeSet::new();
    for arr in &plan.arrays {
        for line in rep.lines() {
            let t: Vec<&str> = line.split_whitespace().collect();
            if t.len() >= 4 && t[0] == "ESC" && t[3] == "fail" && t[1].parse::<i64>().ok() == Some(arr.aid) {
                let eid: i64 = t[2].parse().unwrap_or(-1);
                if let Some(e) = arr.escs.iter().find(|e| e.eid == eid) {
                    fails.insert(e.net);
                }
            }
        }
    }
    for n in fails {
        r.open.push((n, "escape-fail".into()));
    }
    let ok: usize = stats.iter().map(|s| s.ok).sum();
    let failed: usize = stats.iter().map(|s| s.failed).sum();
    let secs = t0.elapsed().as_secs_f64();
    r.stats.push(("escapes_ok".into(), ok.to_string()));
    r.stats.push(("escapes_failed".into(), failed.to_string()));
    r.stats.push(("vias".into(), r.vias.len().to_string()));
    r.stats.push(("seconds".into(), format!("{:.3}", secs)));
    let n_pre: usize = stats.iter().map(|s| s.pre_vias).sum();
    if n_pre > 0 {
        r.stats.push(("pre_vias".into(), n_pre.to_string()));
        r.stats.push(("pre_vias_ok".into(), stats.iter().map(|s| s.pre_vias_ok).sum::<usize>().to_string()));
    }
    // VIPNOFIT: only when some array has VIAIN records
    let n_vip: usize = stats.iter().map(|s| s.vip_vias).sum();
    if n_vip > 0 {
        r.stats.push(("vip_nofit_vias_planned".into(), n_vip.to_string()));
        r.stats.push(("vip_nofit_vias".into(), stats.iter().map(|s| s.vip_vias_ok).sum::<usize>().to_string()));
    }
    // DEST: only when some array has a DZONE record
    if stats.iter().any(|s| s.dest.is_some()) {
        let mut t = [0usize; 9];
        for d in stats.iter().filter_map(|s| s.dest) {
            for k in 0..9 {
                t[k] += d[k];
            }
        }
        let names = ["dest_zone_ends", "dest_zone2_ends", "dest_legacy_ends", "dest_side_on", "dest_side_off", "dest_side_none", "dest_audit_cut", "dest_peeled", "dest_thermal"];
        for (k, name) in names.iter().enumerate() {
            r.stats.push((name.to_string(), t[k].to_string()));
        }
        r.stats.push(("dest_zone_work".into(), stats.iter().map(|s| s.zone_work).sum::<u64>().to_string()));
    }
    let _ = writeln!(rep, "RESULT stage=escape arrays={} escapes_ok={} escapes_failed={} vias={} tracks={} seconds={:.3}", stats.len(), ok, failed, r.vias.len(), r.tracks.len(), secs);
    if let Some(p) = report {
        std::fs::write(p, format!("ESCRES 1\n{}END\n", rep)).map_err(|e| format!("{}: {}", p, e))?;
    }
    Ok((r, ho))
}

/// `run_plan_full` without the hand-over records.
pub fn run_plan(chk: &mut Checker, plan_path: &str, report: Option<&str>, opts: &StageOpts) -> Result<Routes, String> {
    run_plan_full(chk, plan_path, report, opts).map(|(r, _)| r)
}

/// Routes text with the hand-over records inserted before `END`.
pub fn routes_text(r: &Routes, ho: &Handover) -> String {
    let mut t = r.to_text();
    if let Some(i) = t.rfind("END") {
        let mut extra = String::new();
        for l in &ho.lines {
            extra.push_str(l);
            extra.push('\n');
        }
        t.insert_str(i, &extra);
    }
    t
}

/// The whole `pcbr escape <board.pcbr> <plan> <out.routes> [--pre f] [--report f] [--time-limit S]` stage:
/// returns the process exit code (0 ok, 1 escapes failed, 3 input error).
pub fn cli(board_path: &str, plan_path: &str, out_path: &str, report: Option<&str>, opts: &StageOpts) -> u8 {
    let t0 = Instant::now();
    let b = match Board::read(board_path) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("pcbr: {}", e);
            return 3;
        }
    };
    let mut chk = Checker::new(b);
    if let Some(p) = &opts.pre {
        match Routes::read(p) {
            Ok(r) => {
                let _ = chk.check_routes(&r);
            }
            Err(e) => {
                eprintln!("pcbr: {}", e);
                return 3;
            }
        }
    }
    match run_plan_full(&mut chk, plan_path, report, opts) {
        Ok((r, ho)) => {
            if let Err(e) = std::fs::write(out_path, routes_text(&r, &ho)) {
                eprintln!("pcbr: {}: {}", out_path, e);
                return 3;
            }
            println!(
                "RESULT stage=escape board={} tracks={} vias={} open={} seconds={:.3}",
                chk.board.name,
                r.tracks.len(),
                r.vias.len(),
                r.open.len(),
                t0.elapsed().as_secs_f64()
            );
            if r.open.is_empty() {
                0
            } else {
                1
            }
        }
        Err(e) => {
            eprintln!("pcbr: {}", e);
            3
        }
    }
}

/// Frozen stage entry (API.md §3): the plan path comes from `PCBR_ESCAPE_PLAN`, the report path from
/// `PCBR_ESCAPE_REPORT` (optional). The CLI arm calls `cli`.
pub fn run(chk: &mut Checker, opts: &StageOpts) -> Result<Routes, String> {
    let plan = std::env::var("PCBR_ESCAPE_PLAN").map_err(|_| "escape: no plan (set PCBR_ESCAPE_PLAN or use `pcbr escape <board> <plan> <out>`)".to_string())?;
    let report = std::env::var("PCBR_ESCAPE_REPORT").ok();
    run_plan(chk, &plan, report.as_deref(), opts)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn plan_parses() {
        let t = "PCBR-ESCPLAN 1\nSOURCE 0000000000000000\nVIAPAD 0 0 400000 200000\nARRAY 0 3 0 0 1000000 1000000 0 0 100000 0,1 800000 800000\nLCOST 0 1 2.5\nVIA 0 0 1 250000 250000 0\nSTUB 0 0 0 1 0 0 0 250000 250000\nPLANE 0 0 9\nESC 0 0 0 1 7 250000 250000 1 1\nEND\n";
        let p = parse_plan(t).unwrap();
        assert_eq!(p.arrays.len(), 1);
        assert_eq!(p.arrays[0].vias[0].spans, vec![0]);
        assert_eq!(p.arrays[0].escs[0].layers, vec![1]);
        assert_eq!(p.arrays[0].ball_pitch, (800000, 800000));
        assert_eq!(p.arrays[0].lcost, vec![(1, 2.5)]);
        assert_eq!(p.arrays[0].planes, vec![(0, 9)]);
        assert!(p.arrays[0].aviapads.is_empty());
        assert!(parse_plan("PCBR-ESCPLAN 1\n").is_err());
        let t2 = t.replace("LCOST 0 1 2.5\n", "LCOST 0 1 2.5\nAVIAPAD 0 4 0 350000 150000\n");
        assert_eq!(parse_plan(&t2).unwrap().arrays[0].aviapads, vec![(4, 0, 350000, 150000)]);
        assert!(p.arrays[0].vias.iter().all(|v| !v.pre));
        // PCBR_S1E_SEE: PREVIA is a site of its own (no spans, pre), in file order with the VIA records
        let t3 = t.replace("PLANE 0 0 9\n", "PREVIA 0 1 1 750000 750000\nPLANE 0 0 9\nPLANE 0 1 10\n");
        let p3 = parse_plan(&t3).unwrap();
        assert_eq!(p3.arrays[0].vias.len(), 2);
        let pv = &p3.arrays[0].vias[1];
        assert!(pv.pre && pv.spans.is_empty() && pv.vid == 1 && pv.net == 1 && pv.p == Pt::new(750000, 750000));
        assert_eq!(p3.arrays[0].planes, vec![(0, 9), (1, 10)]);
        assert!(parse_plan(&t.replace("PLANE 0 0 9\n", "PREVIA 0 1 1 750000\n")).is_err());
    }

    /// One GND ball (pad 0, net 1) at (5, 5) mm on a two-layer board, and a signal net 2.
    fn previa_board() -> Board {
        let t = "PCBR 1\nBOARD previa\nSOURCE hand-written\nRULE min_clearance 100000\nRULE hole_clearance 100000\n\
                 RULE hole_to_hole 150000\nRULE mask_to_copper 0\nRULE via_mask_margin -1\nRULE eps 0\n\
                 LAYER 0 0 F.Cu signal S\nLAYER 1 2 B.Cu signal S\nSPAN 0 0 1 through\nCLASS 0 Default\n\
                 PROFILE 0 0 100000 100000\nTRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1\n\
                 VIARULE 0 0 0 400000 200000 100000 150000 150000 200000\nREGION 0 I * board\n\
                 NET 0 % 0 0 X\nNET 1 GND 0 -1 Z\nNET 2 SIG 0 -1 S\nFP 0 U1 5000000 5000000 0 F 0\n\
                 PAD 0 0 A1 1 5000000 5000000 smd 0\nCU P 0 0 1 100000 150000 C 5000000 5000000 250000\n\
                 OUTLINE 1 4 0 0 10000000 0 10000000 10000000 0 10000000\nEND\n";
        Board::parse(t).unwrap()
    }

    /// Realise a PREVIA plan (one plane ball, its stub to the standing via at (5.5, 5.5) mm) with `pre` as the copper
    /// so far: (report, hand-over lines, items this run added, vias in the copper afterwards).
    fn realise_previa(pre: &[(NetId, Pt)]) -> (String, Vec<String>, usize, usize) {
        let plan = parse_plan(
            "PCBR-ESCPLAN 1\nSOURCE 0000000000000000\nARRAY 0 0 4500000 4500000 5500000 5500000 4500000 4500000 50000 0,1 1000000 1000000\n\
             PREVIA 0 0 1 5500000 5500000\nSTUB 0 0 -1 1 0 5000000 5000000 5500000 5500000\nPLANE 0 0 0\nEND\n",
        )
        .unwrap();
        let mut chk = Checker::new(previa_board());
        let mut r = Routes::new(chk.board.hash, "pre");
        for &(net, p) in pre {
            r.vias.push(crate::routes::Via { net, span: 0, p, dia: 400_000, drill: 200_000, flags: "F".into() });
        }
        assert!(chk.check_routes(&r).is_empty());
        let n0 = chk.routed.len();
        let (mut rep, mut ho) = (String::new(), Handover::default());
        let st = run_array(&mut chk, &plan.arrays[0], 1_000_000_000, Instant::now() + std::time::Duration::from_secs(60), &mut rep, &mut ho);
        assert_eq!((st.pre_vias, st.vias_planned, st.vias_placed), (1, 0, 0));
        let vias = chk.routed.iter().filter(|(_, it)| matches!(it.geom, RoutedGeom::Via { .. })).count();
        (rep, ho.lines, chk.routed.len() - n0, vias)
    }

    /// PCBR_S1E_SEE: a PREVIA site stands only on a via of its net at its centre in the copper so far; then its plane
    /// ball is SERVED through its stub and no via is added; without it (or with another net's via) the ball is NOESC,
    /// the site is reported failed and nothing is added or removed.
    #[test]
    fn previa_reuses_a_standing_via() {
        let at = Pt::new(5_500_000, 5_500_000);
        let (rep, ho, added, vias) = realise_previa(&[(1, at)]);
        assert!(rep.contains("VIA 0 0 ok\n") && rep.contains(" pre_vias=1 pre_vias_ok=1\n"), "{}", rep);
        assert_eq!(ho.iter().filter(|l| l.starts_with("SERVED") || l.starts_with("NOESC")).cloned().collect::<Vec<_>>(), vec!["SERVED 0".to_string()]);
        assert_eq!((added, vias), (1, 1), "one stub added, the standing via is the only via");
        for pre in [vec![], vec![(2, at)], vec![(1, Pt::new(5_500_000, 5_600_000))]] {
            let (rep, ho, added, vias) = realise_previa(&pre);
            assert!(rep.contains("VIA 0 0 fail\n") && rep.contains(" pre_vias=1 pre_vias_ok=0\n"), "{}", rep);
            assert!(ho.contains(&"NOESC 0 plane-via".to_string()) && !ho.iter().any(|l| l.starts_with("SERVED")), "{:?}", ho);
            assert_eq!((added, vias), (0, pre.len()), "nothing added, the copper so far untouched");
        }
    }

    /// Without PREVIA records the ARRAY line has no pre_vias field (switch off: the report as before).
    #[test]
    fn no_previa_no_report_field() {
        let plan = parse_plan(
            "PCBR-ESCPLAN 1\nSOURCE 0000000000000000\nARRAY 0 0 4500000 4500000 5500000 5500000 4500000 4500000 50000 0,1 1000000 1000000\n\
             VIA 0 0 1 5500000 5500000 0\nSTUB 0 0 -1 1 0 5000000 5000000 5500000 5500000\nPLANE 0 0 0\nEND\n",
        )
        .unwrap();
        let mut chk = Checker::new(previa_board());
        let (mut rep, mut ho) = (String::new(), Handover::default());
        let st = run_array(&mut chk, &plan.arrays[0], 1_000_000_000, Instant::now() + std::time::Duration::from_secs(60), &mut rep, &mut ho);
        assert_eq!((st.pre_vias, st.vias_planned, st.vias_placed), (0, 1, 1));
        assert!(rep.contains("VIA 0 0 ok\n") && !rep.contains("pre_vias") && ho.lines.contains(&"SERVED 0".to_string()), "{}", rep);
    }

    // ------------------------------------------------------------------------------------------ VIPNOFIT (VIPIN, VIAIN)

    /// VIPNOFIT fixture: listed U1 (fid 0) with GND ball A1 (pad 0, net 1) at (5, 5) mm and SIG ball A2 (pad 1,
    /// net 2) one 0.65 mm pitch to the right, both 300 um discs; unlisted U2 (fid 1) with a GND pad (pad 2) at (2, 2)
    /// mm. Class via 600 / 300, board minimums 400 / 200 / ring 100. `vipin`: VIPIN lines (before the FP records, as S0
    /// writes them).
    fn vipnofit_board(vipin: &str) -> Board {
        Board::parse(&vipnofit_text(vipin)).unwrap()
    }

    fn vipnofit_text(vipin: &str) -> String {
        format!(
            "PCBR 1\nBOARD vipnofit\nSOURCE hand-written\nRULE min_clearance 100000\nRULE hole_clearance 100000\n\
             RULE hole_to_hole 150000\nRULE mask_to_copper 0\nRULE via_mask_margin -1\nRULE eps 0\n\
             RULE min_via_diameter 400000\nRULE min_through_drill 200000\nRULE min_annular 100000\n\
             LAYER 0 0 F.Cu signal S\nLAYER 1 2 B.Cu signal S\nSPAN 0 0 1 through\nCLASS 0 Default\n\
             PROFILE 0 0 100000 100000\nTRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1\n\
             VIARULE 0 0 0 600000 300000 100000 150000 150000 200000\n{}REGION 0 I * board\n\
             NET 0 % 0 0 X\nNET 1 GND 0 -1 Z\nNET 2 SIG 0 -1 S\nFP 0 U1 5000000 5000000 0 F 0\nFP 1 U2 2000000 2000000 0 F 0\n\
             PAD 0 0 A1 1 5000000 5000000 smd 0\nCU P 0 0 1 100000 150000 C 5000000 5000000 150000\n\
             PAD 1 0 A2 2 5650000 5000000 smd 0\nCU P 1 0 2 100000 150000 C 5650000 5000000 150000\n\
             PAD 2 1 1 1 2000000 2000000 smd 0\nCU P 2 0 1 100000 150000 C 2000000 2000000 150000\n\
             OUTLINE 1 4 0 0 10000000 0 10000000 10000000 0 10000000\nEND\n",
            vipin
        )
    }

    fn has_vip_conflict(cf: &[Conflict]) -> bool {
        cf.iter().any(|c| matches!(c, Conflict::Rule(crate::check::RuleKind::ViaInPad)))
    }

    fn has_size_conflict(cf: &[Conflict]) -> bool {
        cf.iter().any(|c| matches!(c, Conflict::Rule(crate::check::RuleKind::ViaSize)))
    }

    /// The grant (FORMAT.md Change 2026-11-22; ruling 11-22): a via centred on a same-net ball of a footprint with a
    /// VIPIN record, with exactly that padstack, is no via_in_pad; 5 um off centre, another padstack, an unlisted
    /// footprint's pad, or a board without VIPIN records: via_in_pad as before. The size test still applies.
    #[test]
    fn vipin_grant_is_centred_and_padstack_exact() {
        let a1 = Pt::new(5_000_000, 5_000_000);
        let bd = vipnofit_board("VIPIN 0 0 0 400000 200000\n");
        assert_eq!(bd.vip_ins.len(), 1);
        assert_eq!(bd.vip_in(0, 0, 0), Some((400_000, 200_000)));
        assert!(bd.fp_nofit(0) && !bd.fp_nofit(1) && !bd.fps[0].vip);
        let chk = Checker::new(bd);
        let cf = chk.legal_via_pad(0, a1, 1, 400_000, 200_000);
        assert!(cf.is_empty(), "centred, VIPIN padstack: legal {:?}", cf);
        // within the 2 um window (1.5 um off) still granted; 5 um off is via_in_pad
        assert!(chk.legal_via_pad(0, Pt::new(5_001_500, 5_000_000), 1, 400_000, 200_000).is_empty());
        let cf = chk.legal_via_pad(0, Pt::new(5_005_000, 5_000_000), 1, 400_000, 200_000);
        assert!(has_vip_conflict(&cf), "5 um off centre {:?}", cf);
        // the class padstack centred on the ball: not the VIPIN padstack, via_in_pad
        assert!(has_vip_conflict(&chk.legal_via(0, 0, a1, 1)));
        // an unlisted footprint's same-net pad
        assert!(has_vip_conflict(&chk.legal_via_pad(0, Pt::new(2_000_000, 2_000_000), 1, 400_000, 200_000)));
        // the full check of a routes file with the in-pad via
        let mut r = Routes::new(chk.board.hash, "t");
        r.vias.push(crate::routes::Via { net: 1, span: 0, p: a1, dia: 400_000, drill: 200_000, flags: "F".into() });
        let mut chk2 = Checker::new(vipnofit_board("VIPIN 0 0 0 400000 200000\n"));
        assert!(chk2.check_routes(&r).is_empty(), "pcbr check passes the centred VIPIN via");
        // a VIPIN padstack under the board minimum: granted in the pad, still via_size
        let chk3 = Checker::new(vipnofit_board("VIPIN 0 0 0 300000 150000\n"));
        let cf = chk3.legal_via_pad(0, a1, 1, 300_000, 150_000);
        assert!(!has_vip_conflict(&cf) && has_size_conflict(&cf), "{:?}", cf);
        // no VIPIN record: the same via is via_in_pad (as before)
        let chk4 = Checker::new(vipnofit_board(""));
        assert!(chk4.board.vip_ins.is_empty());
        assert!(has_vip_conflict(&chk4.legal_via_pad(0, a1, 1, 400_000, 200_000)));
        // a VIPIN record of an undefined footprint is refused at END
        let e = Board::parse(&vipnofit_text("VIPIN 9 0 0 400000 200000\n")).unwrap_err();
        assert!(e.contains("VIPIN references undefined footprint 9"), "{}", e);
    }

    /// VIAIN: parse_plan attaches the padstack to its VIA; run_array places the through object with it (the routes V
    /// line carries 400 / 200), serves the plane ball without a stub and reports vip_vias; a plan without VIAIN is
    /// realised with the class padstack (here: via_in_pad, so the site fails) and its ARRAY line has no vip field.
    #[test]
    fn viain_realises_the_vipin_padstack() {
        let head = "PCBR-ESCPLAN 1\nSOURCE 0000000000000000\nARRAY 0 0 4500000 4500000 6000000 5500000 4500000 4500000 50000 0,1 650000 650000\n\
                    VIA 0 0 1 5000000 5000000 0\n";
        let tail = "PLANE 0 0 0\nEND\n";
        let plan = parse_plan(&format!("{}VIAIN 0 0 400000 200000\n{}", head, tail)).unwrap();
        assert_eq!(plan.arrays[0].vias[0].pad, Some((400_000, 200_000)));
        assert!(parse_plan(&format!("{}VIAIN 0 7 400000 200000\n{}", head, tail)).is_err(), "VIAIN of an unknown via");
        assert!(parse_plan(&format!("{}VIAIN 0 0 400000 0\n{}", head, tail)).is_err(), "bad padstack");
        let mut chk = Checker::new(vipnofit_board("VIPIN 0 0 0 400000 200000\n"));
        let (mut rep, mut ho) = (String::new(), Handover::default());
        let st = run_array(&mut chk, &plan.arrays[0], 1_000_000_000, Instant::now() + std::time::Duration::from_secs(60), &mut rep, &mut ho);
        assert_eq!((st.vias_planned, st.vias_placed, st.vip_vias, st.vip_vias_ok), (1, 1, 1, 1));
        assert!(rep.contains("VIA 0 0 ok\n") && rep.contains(" vip_vias=1 vip_vias_ok=1\n"), "{}", rep);
        assert!(ho.lines.contains(&"SERVED 0".to_string()), "{:?}", ho.lines);
        let r = chk.to_routes("escape");
        assert_eq!(r.vias.len(), 1);
        assert_eq!((r.vias[0].p, r.vias[0].dia, r.vias[0].drill), (Pt::new(5_000_000, 5_000_000), 400_000, 200_000));
        let mut chk2 = Checker::new(vipnofit_board("VIPIN 0 0 0 400000 200000\n"));
        assert!(chk2.check_routes(&r).is_empty());
        // without VIAIN: the class padstack, refused in the pad; no vip field
        let plan0 = parse_plan(&format!("{}{}", head, tail)).unwrap();
        assert!(plan0.arrays[0].vias[0].pad.is_none());
        let mut chk0 = Checker::new(vipnofit_board("VIPIN 0 0 0 400000 200000\n"));
        let (mut rep0, mut ho0) = (String::new(), Handover::default());
        let st0 = run_array(&mut chk0, &plan0.arrays[0], 1_000_000_000, Instant::now() + std::time::Duration::from_secs(60), &mut rep0, &mut ho0);
        assert_eq!((st0.vias_placed, st0.vip_vias), (0, 0));
        assert!(rep0.contains("VIA 0 0 fail\n") && !rep0.contains("vip_vias"), "{}", rep0);
    }

    // ------------------------------------------------------------------------------------------ DEST (pass Z, SIDE)

    fn mm(v: f64) -> i64 {
        (v * 1e6).round() as i64
    }

    /// DEST fixture: a 20 x 20 mm two-layer board; the array box `bx` (no balls: each escape starts at its own small
    /// pad, net k = escape k-1, with a far pad); board profile 0 = 100 / 100 um, neck profile 1 = 50 / 50 um inside region
    /// 1 (the box grown by 0.5 mm, mode E, as S0's neck region); `cu` = extra copper lines (obstacles), `tail` = lines
    /// after the outline (zones, THERMAL records); `gnd` = extra nets (kind Z) after the signal nets.
    fn dest_board(bx: (i64, i64, i64, i64), starts: &[Pt], fars: &[Pt], gnd: usize, pads: &str, cu: &str, tail: &str) -> String {
        let (x0, y0, x1, y1) = bx;
        let m = 500_000;
        let mut t = String::from(
            "PCBR 1\nBOARD dest\nSOURCE hand-written\nRULE min_clearance 50000\nRULE mask_to_copper 0\nRULE via_mask_margin -1\n\
             RULE eps 0\nLAYER 0 0 F.Cu signal S\nLAYER 1 31 B.Cu signal S\nSPAN 0 0 1 through\nCLASS 0 Default\n\
             PROFILE 0 0 100000 100000\nPROFILE 1 0 50000 50000\nTRACKRULE 0 * 0 100000 100000 100000 100000 100000 0 -1\n\
             TRACKRULE 0 * 1 50000 100000 50000 100000 100000 0 1\nVIARULE 0 0 0 400000 200000 100000 150000 150000 200000\n\
             REGION 0 I * board\nREGION 1 E * courtyard\n",
        );
        t += &format!("RPOLY 1 1 4 {} {} {} {} {} {} {} {}\nNET 0 % 0 0 X\n", x0 - m, y0 - m, x1 + m, y0 - m, x1 + m, y1 + m, x0 - m, y1 + m);
        for k in 1..=starts.len() {
            t += &format!("NET {} S{} 0 -1 S\n", k, k);
        }
        for k in 0..gnd {
            t += &format!("NET {} GND{} 0 -1 Z\n", starts.len() + 1 + k, k);
        }
        t += &format!("FP 0 U1 {} {} 0 F 0\nFP 1 J1 {} {} 0 F 0\n", (x0 + x1) / 2, (y0 + y1) / 2, mm(19.0), mm(10.0));
        let mut cus = String::new();
        for (k, (s, f)) in starts.iter().zip(fars).enumerate() {
            let net = k + 1;
            t += &format!("PAD {} 0 {} {} {} {} smd 0\nPAD {} 1 {} {} {} {} smd 0\n", 2 * k, net, net, s.x, s.y, 2 * k + 1, net, net, f.x, f.y);
            cus += &format!("CU P {} 0 {} 50000 50000 C {} {} 30000\nCU P {} 0 {} 100000 100000 C {} {} 100000\n", 2 * k, net, s.x, s.y, 2 * k + 1, net, f.x, f.y);
        }
        t += pads;
        t += &cus;
        t += cu;
        t += &format!("OUTLINE 1 4 0 0 {} 0 {} {} 0 {}\n", mm(20.0), mm(20.0), mm(20.0), mm(20.0));
        t += tail;
        t += "END\n";
        t
    }

    /// The plan: one array (box `bx`, lattice through the box corner, pitch 50 um, layer 0, ball pitch `bp`), escape k from
    /// starts[k] (pad 2k, net k+1), plus `extra` records (DZONE / DSIDE).
    fn dest_plan(bx: (i64, i64, i64, i64), bp: i64, starts: &[Pt], extra: &str) -> String {
        let (x0, y0, x1, y1) = bx;
        let mut t = format!("PCBR-ESCPLAN 1\nSOURCE 0000000000000000\nARRAY 0 0 {} {} {} {} {} {} 50000 0 {} {}\n{}", x0, y0, x1, y1, x0, y0, bp, bp, extra);
        for (k, s) in starts.iter().enumerate() {
            t += &format!("ESC 0 {} -1 {} {} {} {} 0 0\n", k, k + 1, 2 * k, s.x, s.y);
        }
        t + "END\n"
    }

    fn dzone(bx: (i64, i64, i64, i64), d: [i64; 4], cside: i64) -> String {
        format!("DZONE 0 {} {} {} {} 1000000 300000 {}\n", bx.0 - d[0], bx.1 - d[1], bx.2 + d[2], bx.3 + d[3], cside)
    }

    struct Run {
        rep: String,
        ho: Vec<String>,
        routes: Routes,
        st: ArrayStat,
        board: String,
    }

    fn dest_run(board: &str, plan: &str, share: u64) -> Run {
        let p = parse_plan(plan).unwrap();
        let mut chk = Checker::new(Board::parse(board).unwrap());
        let (mut rep, mut ho) = (String::new(), Handover::default());
        let st = run_array(&mut chk, &p.arrays[0], share, Instant::now() + std::time::Duration::from_secs(120), &mut rep, &mut ho);
        Run { rep, ho: ho.lines, routes: chk.to_routes("escape"), st, board: board.to_string() }
    }

    impl Run {
        fn tok(&self, k: &str) -> String {
            let line = self.rep.lines().find(|l| l.starts_with("ARRAY ")).unwrap();
            line.split_whitespace().find_map(|t| t.strip_prefix(&format!("{}=", k)).map(|v| v.to_string())).unwrap_or_default()
        }
        fn dends(&self) -> Vec<Vec<String>> {
            self.rep.lines().filter(|l| l.starts_with("DEND ")).map(|l| l.split_whitespace().map(|s| s.to_string()).collect()).collect()
        }
        /// SLOT records: (pad, x, y, side)
        fn slots(&self) -> Vec<(i64, i64, i64, String)> {
            self.ho
                .iter()
                .filter(|l| l.starts_with("SLOT "))
                .map(|l| {
                    let t: Vec<&str> = l.split_whitespace().collect();
                    (t[1].parse().unwrap(), t[4].parse().unwrap(), t[5].parse().unwrap(), t[7].to_string())
                })
                .collect()
        }
        fn failed(&self) -> usize {
            self.rep.lines().filter(|l| l.starts_with("ESC ") && l.split_whitespace().nth(3) == Some("fail")).count()
        }
        /// violations of the realised copper on the board (the union check of the stage)
        fn viol(&self) -> Vec<String> {
            let mut chk = Checker::new(Board::parse(&self.board).unwrap());
            chk.check_routes(&self.routes).iter().map(|v| format!("{} {} {}", v.rel, v.a, v.b)).collect()
        }
        /// the report without the wall-time token
        fn rep_bytes(&self) -> String {
            self.rep.lines().map(|l| l.split_whitespace().filter(|t| !t.starts_with("seconds=")).collect::<Vec<_>>().join(" ")).collect::<Vec<_>>().join("\n")
        }
        fn track_keys(&self) -> Vec<(u32, u8, i32, i64, Pt, Pt)> {
            self.routes.tracks.iter().map(|t| (t.net, t.layer, t.pid, t.width, t.a, t.b)).collect()
        }
    }

    /// a box 6 x 6 mm at (5, 5) mm: escapes start 100 um inside the west edge
    fn bx6() -> (i64, i64, i64, i64) {
        (mm(5.0), mm(5.0), mm(11.0), mm(11.0))
    }

    fn west(ys: &[f64]) -> Vec<Pt> {
        ys.iter().map(|&y| Pt::new(mm(5.1), mm(y))).collect()
    }

    fn fars(n: usize) -> Vec<Pt> {
        (0..n).map(|k| Pt::new(mm(1.0), mm(2.0 + 0.5 * k as f64))).collect()
    }

    const D6: [i64; 4] = [600_000; 4];
    const BIG: u64 = 1_000_000_000;

    #[test]
    fn dest_plan_records_parse() {
        let bx = bx6();
        let p = parse_plan(&dest_plan(bx, 500_000, &west(&[8.0]), &(dzone(bx, D6, 2_000_000) + "DSIDE 0 0 15000000 8000000\n"))).unwrap();
        let a = &p.arrays[0];
        assert_eq!(a.dzone, Some(PZone { bx: (mm(4.4), mm(4.4), mm(11.6), mm(11.6)), a1: 1_000_000, a2: 300_000, cside: 2_000_000 }));
        assert_eq!(a.dside.get(&0), Some(&Pt::new(15_000_000, 8_000_000)));
        let p0 = parse_plan(&dest_plan(bx, 500_000, &west(&[8.0]), "")).unwrap();
        assert!(p0.arrays[0].dzone.is_none() && p0.arrays[0].dside.is_empty());
        assert!(parse_plan(&dest_plan(bx, 500_000, &west(&[8.0]), "DZONE 0 1 2 3\n")).is_err());
        assert!(parse_plan(&dest_plan(bx, 500_000, &west(&[8.0]), "DZONE 0 5 5 1 1 1000 300 0\n")).is_err(), "inverted box");
    }

    /// Review §5.1 / D7 at the realiser: the mask `zone` (DZONE, cside 0, no DSIDE) leaves today's copper, σ and every
    /// report line of today's steps as they are; the extensions are added items only. Without DZONE: no DEND line, no
    /// DEST token, no DEST STAT. B8 9: two runs give the same bytes.
    #[test]
    fn dest_zone_mask_keeps_todays_copper() {
        let bx = bx6();
        let s = west(&[7.0, 7.15, 8.0, 9.0]);
        let b = dest_board(bx, &s, &fars(4), 0, "", "", "");
        let off = dest_run(&b, &dest_plan(bx, 500_000, &s, ""), BIG);
        let on = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        let on2 = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        assert!(!off.rep.contains("DEND") && !off.rep.contains("zone_") && !off.rep.contains("side_") && off.routes.stats.is_empty());
        assert_eq!(off.failed(), 0);
        assert_eq!(on.failed(), 0);
        // today's items are all there, in today's relative order; the rest lie in the halo (west of today's ring)
        let (k0, k1) = (off.track_keys(), on.track_keys());
        let mut it = k1.iter().filter(|k| k0.contains(k));
        assert!(k0.iter().all(|k| it.next() == Some(k)), "today's items in today's order");
        let extra: Vec<_> = k1.iter().filter(|k| !k0.contains(k)).collect();
        assert!(!extra.is_empty() && extra.iter().all(|k| k.4.x <= mm(4.95) && k.5.x <= mm(4.95)), "{:?}", extra);
        assert_eq!(k1.len(), k0.len() + extra.len());
        // the report: VIA / ESC fail lines and the ARRAY tokens of today's steps equal (len and seconds aside)
        let strip = |r: &Run| -> Vec<String> {
            r.rep
                .lines()
                .filter(|l| !l.starts_with("DEND"))
                .map(|l| {
                    let t: Vec<&str> = l.split_whitespace().collect();
                    if t[0] == "ESC" {
                        t[..4].join(" ")
                    } else {
                        t.iter().take_while(|x| !x.starts_with("zone_depth=")).filter(|x| !x.starts_with("seconds=")).copied().collect::<Vec<_>>().join(" ")
                    }
                })
                .collect()
        };
        assert_eq!(strip(&off), strip(&on));
        assert_eq!(off.st.work, on.st.work, "work= is today's clock");
        assert_eq!(on.rep_bytes(), on2.rep_bytes(), "B8 9: deterministic report");
        assert_eq!(on.track_keys(), on2.track_keys(), "B8 9: deterministic copper");
        assert_eq!(on.ho, on2.ho);
        assert!(on.viol().is_empty(), "{:?}", on.viol());
        assert_eq!(on.tok("side_none"), "4");
    }

    /// Review §5.2 (D2): two escapes at neck pitch on today's ring (150 um, board spacing 200 um): both end on the outer
    /// ring, at board width, at board spacing or more; inside the neck region the extension may neck down first.
    /// B8 5: the last move of every extension is at board width.
    #[test]
    fn dest_two_at_neck_pitch_end_at_board_spacing() {
        let bx = bx6();
        let s = west(&[8.0, 8.15]);
        let b = dest_board(bx, &s, &fars(2), 0, "", "", "");
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        let off = dest_run(&b, &dest_plan(bx, 500_000, &s, ""), BIG);
        // today: both end on the ring necked, 150 um apart
        let so = off.slots();
        assert_eq!(so.len(), 2);
        assert!(so.iter().all(|x| x.1 == mm(4.95)) && (so[0].2 - so[1].2).abs() == 150_000, "{:?}", so);
        assert!(off.routes.tracks.iter().any(|t| t.width == 50_000), "today's escapes are necked");
        let sl = r.slots();
        assert!(sl.iter().all(|x| x.1 == mm(4.4) && x.3 == "W"), "{:?} {}", sl, r.rep);
        assert!((sl[0].2 - sl[1].2).abs() >= 200_000, "board spacing {:?}", sl);
        let d = r.dends();
        assert!(d.iter().all(|x| x[4] == "zone1" && x[7] == "ok"), "{:?}", d);
        for (pad, x, y, _) in &sl {
            let net = (*pad / 2 + 1) as u32;
            let last = r.routes.tracks.iter().find(|t| t.net == net && (t.a == Pt::new(*x, *y) || t.b == Pt::new(*x, *y))).unwrap();
            assert_eq!((last.width, last.pid), (100_000, 0), "the end at board width");
        }
        assert!(r.viol().is_empty(), "{:?}", r.viol());
        assert_eq!(r.tok("zone_ends"), "2");
        assert_eq!(r.tok("zone_depth"), "600000,600000,600000,600000");
        assert_eq!((r.tok("zone_a1"), r.tok("zone_a2"), r.tok("zone_p3")), ("1000000".into(), "300000".into(), "100000".into()));
    }

    /// Review §5.3 (D1): three at neck pitch, a channel outside with room for two at board width: two zone ends, one end
    /// on today's ring, no escape failed.
    #[test]
    fn dest_three_in_a_channel_of_two() {
        let bx = bx6();
        let s = west(&[7.85, 8.0, 8.15]);
        // two blocks (net 0) from 50 um outside the box to 3 mm out, leaving a 640 um channel around y = 8 mm
        let blk = |ya: f64, yb: f64| format!("CU G -1 0 0 100000 100000 P 0 4 {} {} {} {} {} {} {} {}\n", mm(2.0), mm(ya), mm(4.94), mm(ya), mm(4.94), mm(yb), mm(2.0), mm(yb));
        let cu = blk(8.32, 9.4) + &blk(6.6, 7.68);
        let b = dest_board(bx, &s, &fars(3), 0, "", &cu, "");
        let off = dest_run(&b, &dest_plan(bx, 500_000, &s, ""), BIG);
        assert_eq!(off.failed(), 0, "{}", off.rep);
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        assert_eq!(r.failed(), 0);
        let d = r.dends();
        let n = |c: &str| d.iter().filter(|x| x[4] == c).count();
        assert_eq!((n("zone1") + n("zone2"), n("legacy")), (2, 1), "{:?}\n{}", d, r.rep);
        assert!(r.viol().is_empty(), "{:?}", r.viol());
    }

    /// Review §5.4 (D5): an end left on today's ring with a clear front (its whole window is walled beyond the outer ring)
    /// and a neighbour whose only targets lie past it (owned by its own net): the neighbour's extension crosses the
    /// front, so it is removed (zone_peeled); nothing is left in front of the ring end.
    #[test]
    fn dest_peel_keeps_a_clear_front() {
        let bx = bx6();
        // A (net 1) at 8.0, B (net 2) at 7.75 mm; a net-0 wall beyond the outer ring over 6.0-8.4, B's own copper over 8.4-9.5
        let s = west(&[8.0, 7.75]);
        let wall = format!("CU G -1 0 0 100000 100000 K {} {} {} {} 25000\n", mm(4.15), mm(6.0), mm(4.15), mm(8.4));
        let own = format!("PAD 4 1 9 2 {} {} smd 0\n", mm(4.15), mm(8.9));
        let own_cu = format!("CU P 4 0 2 100000 100000 K {} {} {} {} 25000\n", mm(4.15), mm(8.5), mm(4.15), mm(9.5));
        let b = dest_board(bx, &s, &fars(2), 0, &own, &(wall + &own_cu), "");
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        assert_eq!(r.failed(), 0, "{}", r.rep);
        let d = r.dends();
        assert!(d.iter().all(|x| x[4] == "legacy"), "{:?}\n{}", d, r.rep);
        let a = d.iter().find(|x| x[2] == "0").unwrap();
        let bb = d.iter().find(|x| x[2] == "1").unwrap();
        assert_eq!((a[8].as_str(), a[7].as_str()), ("notarget", "ok"), "A: no target, its front stays clear");
        assert_eq!(bb[8], "peeled", "{:?}", bb);
        assert_eq!(r.tok("zone_peeled"), "1");
        assert!(r.viol().is_empty(), "{:?}", r.viol());
    }

    /// Review §5.5 (D6): a GND thermal pad in the halo in front of an escape: the extension that starves the relief is
    /// removed; the realised copper has no starved relief.
    #[test]
    fn dest_thermal_relief_kept() {
        let bx = bx6();
        let s = west(&[8.0]);
        let (px, py) = (mm(4.6), mm(8.0));
        let pad = format!("PAD 2 1 9 2 {} {} smd 0\n", px, py);
        let cu = format!("CU P 2 0 2 100000 100000 C {} {} 100000\n", px, py);
        let mut tail = format!(
            "ZONE 0 2 0 0 100000 100000 thermal 100000 100000 3\nZPOLY 0 1 4 {} {} {} {} {} {} {} {}\nFILL 0 0 1 4 {} {} {} {} {} {} {} {}\nTHERMAL 2 0 0 100000 100000 3 3",
            mm(0.5), mm(0.5), mm(4.9), mm(0.5), mm(4.9), mm(19.5), mm(0.5), mm(19.5),
            mm(0.5), mm(0.5), mm(4.9), mm(0.5), mm(4.9), mm(19.5), mm(0.5), mm(19.5)
        );
        for (dx, dy) in [(-1.0, 0.0), (0.0, -1.0), (0.0, 1.0)] {
            tail += &format!(" {} {} {} {} {} {} 1", px, py, px + mm(0.15 * dx), py + mm(0.15 * dy), px + mm(0.45 * dx), py + mm(0.45 * dy));
        }
        tail += "\n";
        let b = dest_board(bx, &s, &fars(1), 1, &pad, &cu, &tail);
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        assert_eq!(r.failed(), 0, "{}", r.rep);
        assert!(!r.viol().iter().any(|v| v.starts_with("starved_thermal")), "{:?}", r.viol());
        let d = r.dends();
        assert_eq!(d.len(), 1);
        assert!(d[0][4] != "legacy" || d[0][8] == "thermal" || d[0][8] == "nopath", "{:?}\n{}", d, r.rep);
        if d[0][8] == "thermal" {
            assert_eq!(r.tok("zone_thermal"), "1");
        }
    }

    /// Review §5.6 (D8): a wall along the whole west side 1.0 mm from the box: no node there has a first-class corridor,
    /// the side is closed and its ends are today's; an open side (north) extends.
    #[test]
    fn dest_closed_side_keeps_todays_ends() {
        let bx = bx6();
        let s = vec![Pt::new(mm(5.1), mm(8.0)), Pt::new(mm(8.0), mm(5.1))];
        let wall = format!("CU G -1 0 0 100000 100000 K {} {} {} {} 50000\n", mm(4.0), mm(3.0), mm(4.0), mm(13.0));
        let b = dest_board(bx, &s, &fars(2), 0, "", &wall, "");
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        let off = dest_run(&b, &dest_plan(bx, 500_000, &s, ""), BIG);
        let d = r.dends();
        let w = d.iter().find(|x| x[2] == "0").unwrap();
        let n = d.iter().find(|x| x[2] == "1").unwrap();
        assert_eq!((w[4].as_str(), w[8].as_str()), ("legacy", "closed"), "{:?}", d);
        assert_eq!(n[4], "zone1");
        assert_eq!(r.tok("zone_sides_closed"), "1");
        assert_eq!(r.slots().iter().find(|x| x.0 == 0), off.slots().iter().find(|x| x.0 == 0), "the closed side's end is today's");
    }

    /// B8 6: a short wall 0.6 mm beyond the outer ring in front of an escape: its end is second class; at 0.2 mm (no
    /// corridor of either class in its window) it stays on today's ring.
    #[test]
    fn dest_wall_ahead_second_class_or_ring() {
        let bx = bx6();
        let s = west(&[8.0]);
        for (gap, want) in [(0.6, "zone2"), (0.2, "legacy")] {
            let x = 4.4 - gap;
            let wall = format!("CU G -1 0 0 100000 100000 K {} {} {} {} 25000\n", mm(x), mm(6.7), mm(x), mm(9.3));
            let b = dest_board(bx, &s, &fars(1), 0, "", &wall, "");
            let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
            let d = r.dends();
            assert_eq!(d[0][4], want, "gap {} {:?}\n{}", gap, d, r.rep);
            if want == "legacy" {
                assert_eq!(d[0][8], "notarget");
            }
            assert!(r.viol().is_empty());
        }
    }

    /// D20: a corner node of the outer ring is a target (its corridor runs diagonally); walls beyond the west and north
    /// outer ring near the corner leave only it: the extension ends there, side N by the match order.
    #[test]
    fn dest_corner_node_is_a_target() {
        let bx = bx6();
        let s = vec![Pt::new(mm(5.1), mm(5.15))];
        let wall = format!(
            "CU G -1 0 0 100000 100000 K {} {} {} {} 25000\nCU G -1 0 0 100000 100000 K {} {} {} {} 25000\n",
            mm(4.1), mm(4.6), mm(4.1), mm(7.0), mm(4.6), mm(4.1), mm(7.0), mm(4.1)
        );
        let b = dest_board(bx, &s, &fars(1), 0, "", &wall, "");
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        let sl = r.slots();
        assert_eq!((sl[0].1, sl[0].2, sl[0].3.as_str()), (mm(4.4), mm(4.4), "N"), "{:?}\n{}", sl, r.rep);
        assert!(r.dends()[0][4] != "legacy");
        assert!(r.viol().is_empty());
    }

    /// B8 7 (SIDE, D3): the target is east. A ball 2 ball pitches nearer the north side ends east (on the arc), one 8
    /// pitches nearer ends north; without SIDE both end north (the nearest exit).
    #[test]
    fn dest_side_facing_arc() {
        let bx = bx6();
        let t = Pt::new(mm(18.0), mm(8.0));
        for (x, want) in [(11.0 - 1.75, "E"), (11.0 - 4.75, "N")] {
            let s = vec![Pt::new(mm(x), mm(5.75))];
            let b = dest_board(bx, &s, &[t], 0, "", "", "");
            let side = format!("DZONE 0 {} {} {} {} 0 0 2000000\nDSIDE 0 0 {} {}\n", bx.0 - 50_000, bx.1 - 50_000, bx.2 + 50_000, bx.3 + 50_000, t.x, t.y);
            let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &side), BIG);
            let plain = dest_run(&b, &dest_plan(bx, 500_000, &s, ""), BIG);
            assert_eq!(r.slots()[0].3, want, "x {} {}", x, r.rep);
            assert_eq!(plain.slots()[0].3, "N");
            let d = r.dends();
            assert_eq!((d[0][4].as_str(), d[0][6].as_str(), d[0][8].as_str()), ("legacy", if want == "E" { "on" } else { "off" }, "off"));
            assert_eq!(r.tok(if want == "E" { "side_on" } else { "side_off" }), "1");
            assert_eq!(r.tok("zone_nodes"), "0", "the mask side: no pass Z");
        }
    }

    /// Review §5.7 (D3): a ball deep on the far half (target east, ball near the west edge): SIDE's pops stay within twice
    /// today's.
    #[test]
    fn dest_side_far_ball_pops_bounded() {
        let bx = bx6();
        let t = Pt::new(mm(18.0), mm(8.0));
        let s = vec![Pt::new(mm(5.6), mm(8.0))];
        let b = dest_board(bx, &s, &[t], 0, "", "", "");
        let side = format!("DZONE 0 {} {} {} {} 0 0 2000000\nDSIDE 0 0 {} {}\n", bx.0 - 50_000, bx.1 - 50_000, bx.2 + 50_000, bx.3 + 50_000, t.x, t.y);
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &side), BIG);
        let plain = dest_run(&b, &dest_plan(bx, 500_000, &s, ""), BIG);
        assert_eq!(r.slots()[0].3, "W", "{}", r.rep);
        assert!(r.st.pops <= 2 * plain.st.pops.max(1), "pops {} vs {}", r.st.pops, plain.st.pops);
    }

    /// Review §5.8 (D4): pass Z at its work cap: the rest stays on today's ring (why cap), nothing fails, two runs give the
    /// same bytes.
    #[test]
    fn dest_work_cap() {
        let bx = bx6();
        let ys: Vec<f64> = (0..10).map(|k| 5.5 + 0.5 * k as f64).collect();
        let s = west(&ys);
        let b = dest_board(bx, &s, &fars(10), 0, "", "", "");
        let plan = dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0));
        let full = dest_run(&b, &plan, BIG);
        assert_eq!(full.tok("zone_ends"), "10", "{}", full.rep);
        // shares whose tenth ends pass Z before its end: what is not made stays on today's ring
        let cap_w: u64 = full.tok("zone_work").parse().unwrap();
        let mut mixed = false;
        for pct in (50..100).rev().step_by(5) {
            let share = 10 * cap_w * pct / 100;
            let r = dest_run(&b, &plan, share);
            let r2 = dest_run(&b, &plan, share);
            assert_eq!(r.failed(), 0);
            let d = r.dends();
            let ring = d.iter().filter(|x| x[4] == "legacy").count();
            if r.tok("zone_stop") == "1" {
                assert!(d.iter().filter(|x| x[4] == "legacy").all(|x| x[8] == "cap"), "{:?}", d);
                mixed |= ring > 0 && ring < d.len();
            } else {
                assert_eq!(ring, 0);
            }
            assert_eq!(r.rep_bytes(), r2.rep_bytes(), "two runs, same bytes");
            assert_eq!(r.track_keys(), r2.track_keys());
            assert!(r.viol().is_empty());
        }
        assert!(mixed, "some share ends pass Z with part of the extensions made");
    }

    /// Review §5.9 (GIVEBACK, §4.4): an escape with an extension is one item path from its start to its slot, so taking
    /// an escape back by connectivity from the ball's copper to the slot leaves no item of it behind.
    #[test]
    fn dest_extension_is_on_the_escape_path() {
        let bx = bx6();
        let s = west(&[7.0, 8.0, 8.15]);
        let b = dest_board(bx, &s, &fars(3), 0, "", "", "");
        let r = dest_run(&b, &dest_plan(bx, 500_000, &s, &dzone(bx, D6, 0)), BIG);
        for (pad, x, y, _) in r.slots() {
            let net = (pad / 2 + 1) as u32;
            let items: Vec<_> = r.routes.tracks.iter().filter(|t| t.net == net).collect();
            // walk from the start pad's point along shared end points
            let mut at = vec![s[(pad / 2) as usize]];
            let mut seen = vec![false; items.len()];
            let mut grew = true;
            while grew {
                grew = false;
                for (k, t) in items.iter().enumerate() {
                    if !seen[k] && (at.contains(&t.a) || at.contains(&t.b)) {
                        seen[k] = true;
                        at.push(t.a);
                        at.push(t.b);
                        grew = true;
                    }
                }
            }
            assert!(seen.iter().all(|v| *v), "net {}: every item on the path", net);
            assert!(at.contains(&Pt::new(x, y)), "the slot is the path's end");
        }
    }
}
